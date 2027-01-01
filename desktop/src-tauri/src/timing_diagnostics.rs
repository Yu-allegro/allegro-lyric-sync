use crate::audio_preview::{parse_pcm16_wav_info, vocal_path};
use crate::project_io::resolve_clean_path;
use serde::{Deserialize, Serialize};
use std::{fs, path::Path};

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DiagnosticSegmentInput {
    start: f64,
    end: f64,
    confidence: Option<f64>,
    words: Option<Vec<Word>>,
}

#[derive(Deserialize)]
struct Word {
    start: f64,
    end: f64,
}

#[derive(Serialize, PartialEq, Debug)]
#[serde(rename_all = "camelCase")]
pub enum DiagnosticSeverity {
    Error,
    Warning,
    #[allow(dead_code)]
    Info,
}

#[derive(Serialize, PartialEq, Debug)]
#[serde(rename_all = "camelCase")]
pub enum DiagnosticKind {
    ReversedBounds,
    CollapsedDuration,
    Overlap,
    OutsideLine,
    UnusuallyLongWord,
    LowConfidence,
    VocalSilence,
    LateVocalOnset,
}

#[derive(Serialize, PartialEq, Debug)]
#[serde(rename_all = "camelCase")]
pub enum AcousticStatus {
    VocalCacheChecked,
    UnavailableNoAudio,
    UnavailableNoVocals,
    UnavailableUnreadable,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DiagnosticFinding {
    id: String,
    line_index: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    word_index: Option<usize>,
    kind: DiagnosticKind,
    severity: DiagnosticSeverity,
    title: String,
    detail: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    measured_ms: Option<i64>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DiagnosticSummary {
    total_findings: usize,
    error_count: usize,
    warning_count: usize,
    affected_line_count: usize,
    flagged_line_indices: Vec<usize>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DiagnosticReport {
    acoustic_status: AcousticStatus,
    acoustic_note: String,
    summary: DiagnosticSummary,
    findings: Vec<DiagnosticFinding>,
}

pub struct DiagnosticThresholds {
    pub collapsed_ms: f64,
    pub overlap_ms: f64,
    pub outside_ms: f64,
    pub short_ms: f64,
    pub long_ms: f64,
    pub confidence: f64,
    pub onset_span_ms: f64,
    pub late_ms: f64,
}

impl Default for DiagnosticThresholds {
    fn default() -> Self {
        Self {
            collapsed_ms: 1.,
            overlap_ms: 1.,
            outside_ms: 2.,
            short_ms: 45.,
            long_ms: 2600.,
            confidence: 0.25,
            onset_span_ms: 800.,
            late_ms: 280.,
        }
    }
}

struct Vocals {
    rms: Vec<f64>,
    threshold: f64,
}

impl Vocals {
    fn load(media: Option<&str>, cache: &Path) -> Result<Self, AcousticStatus> {
        use AcousticStatus::*;
        let source = resolve_clean_path(
            media
                .filter(|s| !s.trim().is_empty())
                .ok_or(UnavailableNoAudio)?,
        );
        if !source.is_file() {
            return Err(UnavailableNoAudio);
        }
        let bytes = fs::read(vocal_path(&source, cache)).map_err(|e| match e.kind() {
            std::io::ErrorKind::NotFound => UnavailableNoVocals,
            _ => UnavailableUnreadable,
        })?;
        Self::parse(&bytes).ok_or(UnavailableUnreadable)
    }

    fn parse(bytes: &[u8]) -> Option<Self> {
        let info = parse_pcm16_wav_info(bytes)?;
        let width = 2 * info.channels as usize;
        let rate = info.sample_rate as usize;
        let pcm = &bytes[info.data_offset..info.data_offset + info.data_len];
        if pcm.len() % width != 0 || rate < 100 {
            return None;
        }
        // Absolute sample offsets avoid drift at rates such as 22050 Hz.
        let mut rms = Vec::new();
        let mut start = 0;
        while start < pcm.len() {
            let end = (((rms.len() + 1) * rate / 100) * width).min(pcm.len());
            let sum: f64 = pcm[start..end]
                .chunks_exact(2)
                .map(|b| {
                    let v = i16::from_le_bytes([b[0], b[1]]) as f64 / 32768.;
                    v * v
                })
                .sum();
            rms.push((sum / ((end - start) / 2) as f64).sqrt());
            start = end;
        }
        let mut positive: Vec<_> = rms.iter().copied().filter(|v| *v > 0.).collect();
        let p90 = if positive.is_empty() {
            0.
        } else {
            let index = (positive.len() - 1) * 9 / 10;
            *positive.select_nth_unstable_by(index, f64::total_cmp).1
        };
        Some(Self {
            rms,
            threshold: (p90 * 0.08).clamp(0.008, 0.05),
        })
    }
}

// Compare in milliseconds, removing floating point noise at exact boundaries.
fn ms(seconds: f64) -> f64 {
    (seconds * 1e9).round() / 1e6
}

pub fn diagnose(
    segments: &[DiagnosticSegmentInput],
    media: Option<&str>,
    cache: &Path,
    t: &DiagnosticThresholds,
) -> DiagnosticReport {
    use AcousticStatus::*;
    use DiagnosticKind::*;
    use DiagnosticSeverity::*;
    let vocals = Vocals::load(media, cache);
    let (acoustic_status, acoustic_note) = match &vocals {
        Ok(v) => (
            VocalCacheChecked,
            format!(
                "已每隔 10 毫秒检查一次缓存人声，低于满幅的 {:.2}% 视为静音。",
                v.threshold * 100.
            ),
        ),
        Err(UnavailableNoAudio) => (
            UnavailableNoAudio,
            "未找到原音视频，仅检查字幕时间和置信度。".into(),
        ),
        Err(UnavailableNoVocals) => (
            UnavailableNoVocals,
            "未找到分离人声缓存，仅检查字幕时间和置信度。".into(),
        ),
        Err(UnavailableUnreadable) => (
            UnavailableUnreadable,
            "无法读取缓存人声或音频为空，请检查 16 位人声文件。".into(),
        ),
        Err(VocalCacheChecked) => unreachable!(),
    };
    let mut findings = Vec::new();
    for (line_index, line) in segments.iter().enumerate() {
        let words = line.words.as_deref().unwrap_or_default();
        let use_line = !words.iter().any(|w| ms(w.end - w.start) > t.collapsed_ms);
        let mut check = |word_index: Option<usize>, start: f64, end: f64, previous: Option<f64>| {
            let label = if word_index.is_some() {
                "字词"
            } else {
                "歌词行"
            };
            let scope = word_index.map_or_else(|| "line".into(), |i| i.to_string());
            let mut add = |kind, severity, title: &str, detail, measured_ms| {
                findings.push(DiagnosticFinding {
                    id: format!("{line_index}:{scope}:{kind:?}"),
                    line_index,
                    word_index,
                    kind,
                    severity,
                    title: title.into(),
                    detail,
                    measured_ms,
                });
            };
            let duration = ms(end - start);
            let d = duration.round() as i64;
            if end < start {
                add(
                    ReversedBounds,
                    Error,
                    &format!("{label}时间倒置"),
                    format!("结束时间比开始时间早 {} 毫秒。", d.unsigned_abs()),
                    Some(d),
                );
            } else if duration <= t.collapsed_ms {
                add(
                    CollapsedDuration,
                    Error,
                    &format!("{label}时长不足"),
                    format!("时长仅 {d} 毫秒，请检查起止时间。"),
                    Some(d),
                );
            } else if word_index.is_some() {
                if duration < t.short_ms {
                    add(
                        CollapsedDuration,
                        Warning,
                        "字词过短",
                        format!("时长为 {d} 毫秒，短于 {} 毫秒。", t.short_ms),
                        Some(d),
                    );
                } else if duration > t.long_ms {
                    add(
                        UnusuallyLongWord,
                        Warning,
                        "字词过长",
                        format!(
                            "时长为 {d} 毫秒，超过 {} 毫秒，请确认是否为长音。",
                            t.long_ms
                        ),
                        Some(d),
                    );
                }
            }
            if let Some(overlap) = previous
                .map(|p| ms(p - start))
                .filter(|v| *v > t.overlap_ms)
            {
                let n = overlap.round() as i64;
                add(
                    Overlap,
                    Warning,
                    &format!("{label}重叠"),
                    format!("与前一个{label}重叠 {n} 毫秒。"),
                    Some(n),
                );
            }
            if word_index.is_some() {
                let outside = ms((line.start - start).max(end - line.end));
                if outside > t.outside_ms {
                    let n = outside.round() as i64;
                    add(
                        OutsideLine,
                        Warning,
                        "字词超出本行",
                        format!("字词起止时间最多超出本行 {n} 毫秒。"),
                        Some(n),
                    );
                }
            } else if let Some(c) = line.confidence.filter(|c| *c < t.confidence) {
                add(
                    LowConfidence,
                    Warning,
                    "本行置信度较低",
                    format!("置信度为 {c}，低于 {}，请试听核对。", t.confidence),
                    None,
                );
            }
            let Ok(v) = &vocals else { return };
            if duration <= t.collapsed_ms || (word_index.is_none() && !use_line) {
                return;
            }
            let first = (ms(start) / 10.).floor() as usize;
            let last = ((ms(end) / 10.).ceil() as usize).min(v.rms.len());
            if first >= last {
                return;
            }
            let frames = &v.rms[first..last];
            if let Some(i) = frames.iter().position(|r| *r >= v.threshold) {
                let delay = ((first + i) * 10) as f64 - ms(start);
                if duration >= t.onset_span_ms && delay >= t.late_ms {
                    let n = delay.round() as i64;
                    add(
                        LateVocalOnset,
                        Warning,
                        "人声进入较晚",
                        format!("开始后 {n} 毫秒才听到人声，请核对起点。"),
                        Some(n),
                    );
                }
            } else {
                let peak = frames.iter().copied().fold(0., f64::max);
                add(
                    VocalSilence,
                    Error,
                    "未检测到明显人声",
                    format!(
                        "这段 {d} 毫秒内人声强度最高为满幅的 {:.2}%，低于静音阈值 {:.2}%。",
                        peak * 100.,
                        v.threshold * 100.
                    ),
                    Some(d),
                );
            }
        };
        check(
            None,
            line.start,
            line.end,
            line_index.checked_sub(1).map(|i| segments[i].end),
        );
        for (i, w) in words.iter().enumerate() {
            check(
                Some(i),
                w.start,
                w.end,
                i.checked_sub(1).map(|j| words[j].end),
            );
        }
    }
    let mut flagged_line_indices: Vec<_> = findings.iter().map(|f| f.line_index).collect();
    flagged_line_indices.dedup();
    let summary = DiagnosticSummary {
        total_findings: findings.len(),
        error_count: findings.iter().filter(|f| f.severity == Error).count(),
        warning_count: findings.iter().filter(|f| f.severity == Warning).count(),
        affected_line_count: flagged_line_indices.len(),
        flagged_line_indices,
    };
    DiagnosticReport {
        acoustic_status,
        acoustic_note,
        summary,
        findings,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use AcousticStatus::*;
    use DiagnosticKind::*;

    #[test]
    fn structure_and_wire_format() {
        let lines: Vec<DiagnosticSegmentInput> = serde_json::from_value(json!([
            {"start":1,"end":0},
            {"start":0,"end":4,"confidence":0.24,"words":[
                {"start":0.2,"end":0.1},{"start":0.3,"end":0.3},
                {"start":0.4,"end":0.44},{"start":0.43,"end":4.1}
            ]},
            {"start":3.9,"end":3.901}
        ]))
        .unwrap();
        let report = diagnose(&lines, None, Path::new("."), &Default::default());
        assert_eq!(report.acoustic_status, UnavailableNoAudio);
        assert_eq!(
            report.findings.iter().map(|f| &f.kind).collect::<Vec<_>>(),
            [
                &ReversedBounds,
                &LowConfidence,
                &ReversedBounds,
                &CollapsedDuration,
                &CollapsedDuration,
                &UnusuallyLongWord,
                &Overlap,
                &OutsideLine,
                &CollapsedDuration,
                &Overlap
            ]
        );
        assert_eq!(report.summary.error_count, 4);
        assert_eq!(report.summary.warning_count, 6);
        let data = serde_json::to_value(report).unwrap();
        assert_eq!(data["summary"]["flaggedLineIndices"], json!([0, 1, 2]));
        assert_eq!(data["findings"][3]["measuredMs"], 0);
        assert_eq!(data["findings"][4]["severity"], "warning");
        assert_eq!(data["findings"][4]["wordIndex"], 2);
    }

    fn wav(silent_ms: usize) -> Vec<u8> {
        let mut bytes = b"RIFF".to_vec();
        bytes.extend(4036u32.to_le_bytes());
        bytes.extend(b"WAVEfmt ");
        bytes.extend(16u32.to_le_bytes());
        bytes.extend([1, 0, 2, 0]);
        bytes.extend(1000u32.to_le_bytes());
        bytes.extend(4000u32.to_le_bytes());
        bytes.extend([4, 0, 16, 0]);
        bytes.extend(b"data");
        bytes.extend(4000u32.to_le_bytes());
        for i in 0..1000 {
            let sample: i16 = if i < silent_ms { 0 } else { 8192 };
            bytes.extend(sample.to_le_bytes());
            bytes.extend((-sample).to_le_bytes());
        }
        bytes
    }

    #[test]
    fn only_separated_vocals_are_checked() {
        let temp = tempfile::tempdir().unwrap();
        let cache = temp.path();
        let media = cache.join("mix.wav");
        let mut line = DiagnosticSegmentInput {
            start: 0.,
            end: 1.,
            confidence: None,
            words: Some(vec![Word { start: 0., end: 1. }]),
        };
        let run = |s: &DiagnosticSegmentInput| {
            diagnose(
                std::slice::from_ref(s),
                media.to_str(),
                cache,
                &Default::default(),
            )
        };
        assert_eq!(run(&line).acoustic_status, UnavailableNoAudio);
        fs::write(&media, wav(1000)).unwrap();
        let report = run(&line);
        assert_eq!(report.acoustic_status, UnavailableNoVocals);
        assert!(report.findings.is_empty());
        let path = vocal_path(&resolve_clean_path(media.to_str().unwrap()), cache);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, b"broken").unwrap();
        assert_eq!(run(&line).acoustic_status, UnavailableUnreadable);
        fs::write(&path, wav(1000)).unwrap();
        let report = run(&line);
        assert_eq!(report.acoustic_status, VocalCacheChecked);
        assert_eq!(report.findings.len(), 1);
        assert_eq!(report.findings[0].kind, VocalSilence);
        assert_eq!(report.findings[0].word_index, Some(0));
        fs::write(&path, wav(280)).unwrap();
        let report = run(&line);
        assert_eq!(report.findings[0].kind, LateVocalOnset);
        assert_eq!(report.findings[0].measured_ms, Some(280));
        line.words = None;
        assert_eq!(run(&line).findings[0].word_index, None);
        fs::write(&path, wav(0)).unwrap();
        assert!(run(&line).findings.is_empty());
        assert_eq!(Vocals::parse(&wav(0)).unwrap().rms[0], 0.25);
    }
}
