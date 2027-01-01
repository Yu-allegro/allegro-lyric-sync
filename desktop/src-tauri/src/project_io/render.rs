//! In-memory subtitle rendering. No filesystem, GUI or inference dependencies.
use super::{CaptionBlock, SyncOutcome};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::{collections::HashMap, sync::LazyLock};

#[derive(Deserialize)]
pub(super) struct Contract {
    pub tracks: Vec<String>,
    pub aliases: HashMap<String, String>,
    pub extensions: HashMap<String, String>,
    font: String,
    colors: HashMap<String, String>,
    header: Vec<String>,
}

pub(super) static CONTRACT: LazyLock<Contract> = LazyLock::new(|| {
    serde_json::from_str(include_str!(
        "../../../../allegro_lyric_sync/subtitle_contract.json"
    ))
    .expect("invalid bundled subtitle contract")
});

fn ass_header(style: &str) -> String {
    CONTRACT
        .header
        .join("\n")
        .replace("{colors}", &CONTRACT.colors[style])
        .replace("{font}", &CONTRACT.font)
        + "\n"
}

pub(super) fn render(
    fmt: &str,
    blocks: &[CaptionBlock],
    want: &[String],
    outcome: Option<&SyncOutcome>,
) -> Result<String, String> {
    match fmt {
        "srt" => Ok(to_srt(blocks, want)),
        "ass" => Ok(to_ass(blocks, want)),
        "kass" => Ok(to_karaoke_ass(blocks, want, outcome)),
        "lrc" => Ok(to_lrc(blocks, want)),
        "elrc" => Ok(to_enhanced_lrc(blocks, want, outcome)),
        "json" => to_json(blocks, outcome),
        _ => Err("请选择有效的输出格式".into()),
    }
}

fn srt_ts(t: f64) -> String {
    let mut ms = (t.max(0.0) * 1000.0).round_ties_even() as i64;
    let h = ms / 3_600_000;
    ms %= 3_600_000;
    let m = ms / 60_000;
    ms %= 60_000;
    let s = ms / 1000;
    ms %= 1000;
    format!("{h:02}:{m:02}:{s:02},{ms:03}")
}

fn ass_ts(t: f64) -> String {
    let mut cs = (t.max(0.0) * 100.0).round_ties_even() as i64;
    let h = cs / 360_000;
    cs %= 360_000;
    let m = cs / 6_000;
    cs %= 6_000;
    let s = cs / 100;
    cs %= 100;
    format!("{h}:{m:02}:{s:02}.{cs:02}")
}

pub(super) fn lrc_ts(t: f64) -> String {
    let cs = (t.max(0.0) * 100.0).round_ties_even() as u64;
    format!("[{:02}:{:02}.{:02}]", cs / 6000, cs / 100 % 60, cs % 100)
}

pub(super) fn single_line(text: &str) -> String {
    text.replace("\r\n", " ").replace(['\r', '\n'], " ")
}

pub(super) fn ass_escape(text: &str) -> String {
    single_line(text).replace('{', "(").replace('}', ")")
}

fn to_srt(blocks: &[CaptionBlock], want: &[String]) -> String {
    let mut out = Vec::new();
    for b in blocks {
        let body = b.lines(want);
        if body.is_empty() {
            continue;
        }
        out.push(format!(
            "{}\n{} --> {}\n{}\n",
            b.index,
            srt_ts(b.start),
            srt_ts(b.end),
            body.join("\n")
        ));
    }
    out.join("\n")
}

fn to_ass(blocks: &[CaptionBlock], want: &[String]) -> String {
    let header = ass_header("ass");
    let mut lines = vec![header];
    for b in blocks {
        let body = b.lines(want);
        if body.is_empty() {
            continue;
        }
        let text = ass_escape(&body.join("\\N"));
        lines.push(format!(
            "Dialogue: 0,{},{},Default,,0,0,0,,{}",
            ass_ts(b.start),
            ass_ts(b.end),
            text
        ));
    }
    format!("{}\n", lines.join("\n"))
}

fn format_kf_spans(spans: &[Value], line_start: f64, line_end: f64) -> String {
    let line_start_cs = (line_start.max(0.0) * 100.0).round_ties_even() as i64;
    let line_end_cs = line_start_cs.max((line_end.max(0.0) * 100.0).round_ties_even() as i64);
    let mut cursor_cs = line_start_cs;
    let mut parts = String::new();

    for span in spans {
        let Some(obj) = span.as_object() else {
            continue;
        };
        let tok = match obj.get("word") {
            Some(v) if !v.is_null() => value_to_py_str(v),
            _ => match obj.get("text") {
                Some(v) if !v.is_null() => value_to_py_str(v),
                _ => String::new(),
            },
        };
        if tok.is_empty() {
            continue;
        }
        let raw_s = obj
            .get("start")
            .and_then(|v| v.as_f64())
            .unwrap_or(line_start);
        let raw_e = obj.get("end").and_then(|v| v.as_f64()).unwrap_or(raw_s);
        let s_cs =
            line_end_cs.min(cursor_cs.max((raw_s.max(0.0) * 100.0).round_ties_even() as i64));
        let e_cs = line_end_cs.min(s_cs.max((raw_e.max(0.0) * 100.0).round_ties_even() as i64));
        if s_cs > cursor_cs {
            parts.push_str(&format!("{{\\kf{}}}", s_cs - cursor_cs));
        }
        parts.push_str(&format!("{{\\kf{}}}{}", e_cs - s_cs, ass_escape(&tok)));
        cursor_cs = e_cs;
    }
    parts
}

fn value_to_py_str(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

fn strip_ws_lower(s: &str) -> String {
    s.chars()
        .filter(|c| !c.is_whitespace())
        .collect::<String>()
        .to_lowercase()
}

fn matching_romaji<'a>(seg_obj: Option<&'a Map<String, Value>>, val: &str) -> &'a [Value] {
    let r_spans = seg_obj
        .and_then(|o| o.get("pron_segs"))
        .and_then(|v| v.as_object())
        .and_then(|p| p.get("romaji"))
        .and_then(|v| v.as_array())
        .map(Vec::as_slice)
        .unwrap_or(&[]);
    let mut joined = String::new();
    for s in r_spans {
        if let Some(obj) = s.as_object() {
            if let Some(t) = obj.get("text").filter(|v| !v.is_null()) {
                joined.push_str(&value_to_py_str(t));
            } else if let Some(w) = obj.get("word").filter(|v| !v.is_null()) {
                joined.push_str(&value_to_py_str(w));
            }
        }
    }
    let same_romaji =
        !r_spans.is_empty() && strip_ws_lower(&joined) == strip_ws_lower(val);
    if same_romaji { r_spans } else { &[] }
}

fn to_karaoke_ass(
    blocks: &[CaptionBlock],
    want: &[String],
    outcome: Option<&SyncOutcome>,
) -> String {
    let segments = outcome.map(|o| o.segments.as_slice()).unwrap_or(&[]);
    let header = ass_header("kass");
    let mut lines = vec![header];
    for (i, b) in blocks.iter().enumerate() {
        let seg_obj = segments.get(i).and_then(|v| v.as_object());
        let line_dur_cs = 1_i64.max(((b.end - b.start).max(0.0) * 100.0).round_ties_even() as i64);
        let mut track_texts: Vec<String> = Vec::new();
        for key in want {
            let val = match key.as_str() {
                "ja" => b.ja.as_str(),
                "romaji" => b.romaji.as_str(),
                "zh" => b.zh.as_str(),
                "en" => b.en.as_str(),
                _ => "",
            };
            if val.is_empty() {
                continue;
            }
            if key == "ja" {
                let words = seg_obj
                    .and_then(|o| o.get("words"))
                    .and_then(|v| v.as_array())
                    .map(Vec::as_slice)
                    .unwrap_or(&[]);
                let kf = if !words.is_empty() {
                    format_kf_spans(words, b.start, b.end)
                } else {
                    String::new()
                };
                if !kf.is_empty() {
                    track_texts.push(kf);
                } else {
                    track_texts.push(format!("{{\\kf{line_dur_cs}}}{}", ass_escape(val)));
                }
            } else if key == "romaji" {
                let r_spans = matching_romaji(seg_obj, val);
                if !r_spans.is_empty() {
                    let kf = format_kf_spans(r_spans, b.start, b.end);
                    if !kf.is_empty() {
                        track_texts.push(kf);
                    } else {
                        track_texts.push(format!("{{\\k0}}{}", ass_escape(val)));
                    }
                } else {
                    track_texts.push(format!("{{\\k0}}{}", ass_escape(val)));
                }
            } else {
                track_texts.push(format!("{{\\k0}}{}", ass_escape(val)));
            }
        }
        if track_texts.is_empty() {
            continue;
        }
        lines.push(format!(
            "Dialogue: 0,{},{},Default,,0,0,0,,{}",
            ass_ts(b.start),
            ass_ts(b.end),
            track_texts.join("\\N")
        ));
    }
    format!("{}\n", lines.join("\n"))
}

fn to_lrc(blocks: &[CaptionBlock], want: &[String]) -> String {
    let mut out = Vec::new();
    for b in blocks {
        let body = b.lines(want);
        if body.is_empty() {
            continue;
        }
        out.push(format!("{}{}", lrc_ts(b.start), body.join(" / ")));
    }
    if out.is_empty() {
        String::new()
    } else {
        format!("{}\n", out.join("\n"))
    }
}

fn elrc_ts(t: f64) -> String {
    let cs = (t.max(0.0) * 100.0).round_ties_even() as u64;
    format!("<{:02}:{:02}.{:02}>", cs / 6000, cs / 100 % 60, cs % 100)
}

fn format_elrc_spans(spans: &[Value], line_start: f64, line_end: f64) -> String {
    let round_cs = |t: f64| (t.max(0.0) * 100.0).round_ties_even() as u64;
    let mut cursor = round_cs(line_start);
    let limit = cursor.max(round_cs(line_end));
    let mut last_start = cursor;
    let mut parts = String::new();
    for span in spans {
        let Some(token) = span["word"].as_str().filter(|s| !s.is_empty())
            .or_else(|| span["text"].as_str()).filter(|s| !s.is_empty())
        else {
            continue;
        };
        let raw_start = span["start"].as_f64().unwrap_or(line_start);
        let raw_end = span["end"].as_f64().unwrap_or(raw_start);
        let start = round_cs(raw_start).clamp(cursor, limit);
        let end = round_cs(raw_end).clamp(start, limit);
        if !parts.is_empty() && start > cursor {
            parts.push_str(&elrc_ts(cursor as f64 / 100.0));
        }
        parts.push_str(&elrc_ts(start as f64 / 100.0));
        parts.push_str(&single_line(token));
        last_start = start;
        cursor = end;
    }
    if cursor > last_start {
        parts.push_str(&elrc_ts(cursor as f64 / 100.0));
    }
    parts
}

fn to_enhanced_lrc(
    blocks: &[CaptionBlock],
    want: &[String],
    outcome: Option<&SyncOutcome>,
) -> String {
    let segments = outcome.map(|o| o.segments.as_slice()).unwrap_or(&[]);
    let mut out = String::new();
    for (i, b) in blocks.iter().enumerate() {
        let seg = segments.get(i).and_then(Value::as_object);
        let prefix = lrc_ts(b.start);
        for key in want {
            let val = match key.as_str() {
                "ja" => &b.ja,
                "romaji" => &b.romaji,
                "zh" => &b.zh,
                "en" => &b.en,
                _ => continue,
            };
            if val.is_empty() {
                continue;
            }
            let spans = match key.as_str() {
                "ja" => seg.and_then(|o| o.get("words")).and_then(Value::as_array)
                    .map(Vec::as_slice).unwrap_or(&[]),
                "romaji" => matching_romaji(seg, val),
                _ => &[],
            };
            let timed = format_elrc_spans(spans, b.start, b.end);
            out.push_str(&prefix);
            out.push_str(&if timed.is_empty() { single_line(val) } else { timed });
            out.push('\n');
        }
    }
    out
}

fn to_json(blocks: &[CaptionBlock], outcome: Option<&SyncOutcome>) -> Result<String, String> {
    let mut payload = Map::new();
    let json_blocks: Vec<Value> = blocks
        .iter()
        .map(|b| {
            let mut m = Map::new();
            m.insert("index".to_string(), Value::Number(b.index.into()));
            m.insert("start".to_string(), serde_json::json!(b.start));
            m.insert("end".to_string(), serde_json::json!(b.end));
            m.insert("ja".to_string(), Value::String(b.ja.clone()));
            m.insert("romaji".to_string(), Value::String(b.romaji.clone()));
            m.insert("zh".to_string(), Value::String(b.zh.clone()));
            m.insert("en".to_string(), Value::String(b.en.clone()));
            Value::Object(m)
        })
        .collect();
    payload.insert("blocks".to_string(), Value::Array(json_blocks));

    if let Some(out) = outcome {
        let mut meta = Map::new();
        meta.insert("depth".to_string(), Value::String(out.depth.clone()));
        meta.insert("engine".to_string(), Value::String(out.engine.clone()));
        meta.insert(
            "alignment_text".to_string(),
            Value::String(out.alignment_text.clone()),
        );
        meta.insert(
            "quality_score".to_string(),
            match out.quality_score {
                Some(q) => serde_json::json!(q),
                None => Value::Null,
            },
        );
        meta.insert("key".to_string(), out.key.clone().unwrap_or(Value::Null));
        meta.insert("routing".to_string(), Value::Object(out.routing.clone()));
        payload.insert("meta".to_string(), Value::Object(meta));
        payload.insert("segments".to_string(), Value::Array(out.segments.clone()));
    }

    let mut buf = Vec::new();
    let formatter = serde_json::ser::PrettyFormatter::with_indent(b" ");
    let mut ser = serde_json::Serializer::with_formatter(&mut buf, formatter);
    Value::Object(payload)
        .serialize(&mut ser)
        .map_err(|e| format!("序列化 JSON 失败: {e}"))?;
    String::from_utf8(buf).map_err(|e| format!("UTF-8 编码失败: {e}"))
}
