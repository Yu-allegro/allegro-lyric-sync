//! Versioned on-disk project checks, shared by open, save and export.
use super::{lyric_digest, parse_tracks, valid_format, LyricProject};
use serde::Deserialize;
use serde_json::Value;
use std::{collections::HashSet, sync::LazyLock};

#[derive(Deserialize)]
pub(super) struct Rules {
    pub kind: String,
    pub version: i64,
    legacy_kind: String,
    depths: Vec<String>,
    paths: Vec<String>,
    tracks: Vec<String>,
    single_line: Vec<String>,
}

pub fn validate_align_options(depth: &str, formats: &[String]) -> Result<(), String> {
    if !RULES.depths.iter().any(|d| d == depth) {
        return Err("对齐深度无效".into());
    }
    let mut seen = HashSet::new();
    for format in formats {
        if !valid_format(format) {
            return Err("输出格式无效".into());
        }
        if !seen.insert(format) {
            return Err("输出格式重复".into());
        }
    }
    Ok(())
}

pub(super) static RULES: LazyLock<Rules> = LazyLock::new(|| {
    serde_json::from_str(include_str!(
        "../../../../allegro_lyric_sync/project_contract.json"
    ))
    .expect("invalid bundled project contract")
});

fn check_keys(value: &Value, keys: &[String], label: &str) -> Result<(), String> {
    if value
        .as_object()
        .is_some_and(|obj| obj.len() == keys.len() && keys.iter().all(|key| obj.contains_key(key)))
    {
        Ok(())
    } else {
        Err(format!("{label}字段不完整或包含未知字段"))
    }
}

pub(super) fn has_break(value: &Value) -> bool {
    match value {
        Value::String(s) => s.contains(['\n', '\r']),
        Value::Array(items) => items.iter().any(has_break),
        Value::Object(fields) => fields.values().any(has_break),
        _ => false,
    }
}

pub fn validate_project(project: &LyricProject) -> Result<(), String> {
    if project
        .texts
        .ja
        .iter()
        .any(|line| line.contains('\n') || line.contains('\r') || line.trim().is_empty())
    {
        return Err("日文歌词不能包含空行或换行符".to_string());
    }
    for opt in [&project.texts.romaji, &project.texts.zh, &project.texts.en] {
        if let Some(lines) = opt {
            if lines.iter().any(|l| l.contains('\n') || l.contains('\r')) {
                return Err("轨道必须是逐行文本".to_string());
            }
        }
    }
    if !project.aligned_media.is_object() {
        return Err("时间轴来源无效".into());
    }
    validate_align_options(&project.depth, &project.formats)?;
    parse_tracks(&project.tracks)?;

    if let Some(outcome) = &project.outcome {
        if outcome.segments.is_empty() {
            return Err("时间轴为空".to_string());
        }
        let mut seg_texts = Vec::with_capacity(outcome.segments.len());
        for seg in &outcome.segments {
            let obj = seg
                .as_object()
                .ok_or_else(|| "时间轴格式无效".to_string())?;
            if RULES
                .single_line
                .iter()
                .any(|key| obj.get(key).is_some_and(has_break))
            {
                return Err("时间轴文本不能包含换行符".to_string());
            }
            let text = obj
                .get("text")
                .and_then(|v| v.as_str())
                .ok_or_else(|| "时间轴文本无效".to_string())?;
            let start = obj
                .get("start")
                .and_then(|v| v.as_f64())
                .ok_or_else(|| "时间轴含有无效时间".to_string())?;
            let end = obj
                .get("end")
                .and_then(|v| v.as_f64())
                .ok_or_else(|| "时间轴含有无效时间".to_string())?;
            if !start.is_finite() || !end.is_finite() {
                return Err("时间轴含有无效时间".to_string());
            }
            if !(0.0 <= start && start <= end) {
                return Err("时间轴起止顺序无效".to_string());
            }
            if let Some(conf) = obj.get("confidence") {
                if !conf.is_null() {
                    let c = conf.as_f64().ok_or_else(|| "置信度无效".to_string())?;
                    if !c.is_finite() {
                        return Err("置信度无效".to_string());
                    }
                }
            }
            if let Some(pron) = obj.get("pron") {
                if !pron.is_null() {
                    let pmap = pron
                        .as_object()
                        .ok_or_else(|| "时间轴读音格式无效".to_string())?;
                    if !pmap.values().all(|v| v.is_string()) {
                        return Err("时间轴读音格式无效".to_string());
                    }
                }
            }
            seg_texts.push(text.trim().to_string());
        }
        if lyric_digest(&seg_texts) != project.aligned_lyrics {
            return Err("时间轴与来源歌词不一致".to_string());
        }
    }
    Ok(())
}

pub fn decode_project_str(raw_json: &str) -> Result<LyricProject, String> {
    let stripped = raw_json.strip_prefix('\u{FEFF}').unwrap_or(raw_json);
    let parsed: Value = serde_json::from_str(stripped).map_err(|_| "工程内容损坏".to_string())?;
    let obj = parsed.as_object().ok_or_else(|| {
        "这不是歌词打轴工程文件，请选择 .lyric.json 或 .pjsk.json 文件".to_string()
    })?;
    let kind = obj.get("kind").and_then(|v| v.as_str()).unwrap_or("");
    if kind != RULES.kind && kind != RULES.legacy_kind {
        return Err("这不是歌词打轴工程文件，请选择 .lyric.json 或 .pjsk.json 文件".to_string());
    }
    let version = obj.get("version").and_then(|v| v.as_i64());
    if version != Some(RULES.version) {
        return Err("工程版本不受支持，请使用创建它的版本打开".to_string());
    }
    let proj_val = obj
        .get("project")
        .ok_or_else(|| "工程内容损坏".to_string())?;
    // Check raw keys before serde drops unknown fields or fills missing Options.
    check_keys(&proj_val["paths"], &RULES.paths, "素材路径")?;
    check_keys(&proj_val["texts"], &RULES.tracks, "轨道内容")?;
    let project: LyricProject =
        serde_json::from_value(proj_val.clone()).map_err(|_| "工程数据格式错误".to_string())?;
    validate_project(&project)?;
    Ok(project)
}
