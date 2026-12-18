use encoding_rs::{GBK, SHIFT_JIS};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;
use tempfile::NamedTempFile;

pub const DEFAULT_TRACKS: [&str; 4] = ["ja", "romaji", "zh", "en"];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectPaths {
    pub media: String,
    pub lyrics: String,
    pub romaji: String,
    pub zh: String,
    pub en: String,
}

impl Default for ProjectPaths {
    fn default() -> Self {
        Self {
            media: String::new(),
            lyrics: String::new(),
            romaji: String::new(),
            zh: String::new(),
            en: String::new(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectTexts {
    pub ja: Vec<String>,
    pub romaji: Option<Vec<String>>,
    pub zh: Option<Vec<String>>,
    pub en: Option<Vec<String>>,
}

impl Default for ProjectTexts {
    fn default() -> Self {
        Self {
            ja: Vec::new(),
            romaji: None,
            zh: None,
            en: None,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SyncOutcome {
    pub segments: Vec<Value>,
    pub depth: String,
    pub engine: String,
    pub alignment_text: String,
    #[serde(default)]
    pub quality_score: Option<f64>,
    #[serde(default)]
    pub key: Option<Value>,
    #[serde(default)]
    pub tempo: Option<Value>,
    #[serde(default)]
    pub vad_regions: Option<Value>,
    #[serde(default)]
    pub routing: Map<String, Value>,
    #[serde(flatten)]
    pub extra: Map<String, Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LyricProject {
    pub paths: ProjectPaths,
    pub texts: ProjectTexts,
    pub tracks: String,
    pub formats: Vec<String>,
    pub depth: String,
    pub outdir: String,
    pub open_when_done: bool,
    pub outcome: Option<SyncOutcome>,
    #[serde(deserialize_with = "read_identity")]
    pub aligned_media: Value,
    pub aligned_lyrics: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProjectFile {
    pub kind: String,
    pub version: i64,
    pub project: LyricProject,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct OpenProjectResult {
    pub path: String,
    pub project: LyricProject,
    pub media_exists: bool,
    pub reuse_error: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct MediaStatusResult {
    pub exists: bool,
    pub identity: Value,
}

#[derive(Debug, Clone)]
pub struct CaptionBlock {
    pub index: usize,
    pub start: f64,
    pub end: f64,
    pub ja: String,
    pub romaji: String,
    pub zh: String,
    pub en: String,
}

impl CaptionBlock {
    pub fn lines(&self, want: &[String]) -> Vec<String> {
        let mut out = Vec::new();
        for key in want {
            let val = match key.as_str() {
                "ja" => &self.ja,
                "romaji" => &self.romaji,
                "zh" => &self.zh,
                "en" => &self.en,
                _ => continue,
            };
            if !val.is_empty() {
                out.push(single_line(val));
            }
        }
        out
    }
}

fn expand_user_path(raw: &str) -> PathBuf {
    let trimmed = raw.trim();
    if trimmed == "~" {
        if let Some(home) = home_dir() {
            return home;
        }
    } else if let Some(rest) = trimmed.strip_prefix("~/").or_else(|| trimmed.strip_prefix("~\\")) {
        if let Some(home) = home_dir() {
            return home.join(rest);
        }
    }
    PathBuf::from(trimmed)
}

fn home_dir() -> Option<PathBuf> {
    std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(PathBuf::from)
}

fn strip_windows_verbatim(path: PathBuf) -> String {
    let s = path.to_string_lossy().into_owned();
    if let Some(stripped) = s.strip_prefix(r"\\?\UNC\") {
        format!(r"\\{}", stripped)
    } else if let Some(stripped) = s.strip_prefix(r"\\?\") {
        stripped.to_string()
    } else {
        s
    }
}

fn normcase_path(path_str: &str) -> String {
    if cfg!(windows) {
        path_str.replace('/', "\\").to_lowercase()
    } else {
        path_str.to_string()
    }
}

pub fn resolve_clean_path(raw: &str) -> PathBuf {
    let expanded = expand_user_path(raw);
    match fs::canonicalize(&expanded) {
        Ok(canon) => PathBuf::from(strip_windows_verbatim(canon)),
        Err(_) => {
            if expanded.is_absolute() {
                expanded
            } else if let Ok(cwd) = std::env::current_dir() {
                cwd.join(expanded)
            } else {
                expanded
            }
        }
    }
}

// Nanosecond timestamps exceed JavaScript's safe integer range. Only IPC uses strings.
pub fn web_identity(mut identity: Value) -> Value {
    if let Some(ns) = identity.get("mtime_ns").and_then(Value::as_u64) {
        identity["mtime_ns"] = Value::String(ns.to_string());
    }
    identity
}

fn read_identity<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Value, D::Error> {
    let mut identity = Value::deserialize(d)?;
    if let Some(ns) = identity.get("mtime_ns").and_then(Value::as_str) {
        identity["mtime_ns"] = Value::from(ns.parse::<u64>().map_err(serde::de::Error::custom)?);
    }
    Ok(identity)
}

impl LyricProject {
    pub fn into_web(mut self) -> Self {
        self.aligned_media = web_identity(self.aligned_media);
        self
    }
}

pub fn media_identity(raw_path: &str) -> Value {
    if raw_path.trim().is_empty() {
        let mut map = Map::new();
        map.insert("path".to_string(), Value::String(String::new()));
        return Value::Object(map);
    }
    let resolved = resolve_clean_path(raw_path);
    let norm = normcase_path(&resolved.to_string_lossy());
    let mut map = Map::new();
    map.insert("path".to_string(), Value::String(norm));
    if let Ok(meta) = fs::metadata(&resolved) {
        map.insert("size".to_string(), Value::Number(meta.len().into()));
        if let Ok(modified) = meta.modified() {
            if let Ok(dur) = modified.duration_since(UNIX_EPOCH) {
                let ns = dur.as_nanos();
                if let Ok(ns_u64) = u64::try_from(ns) {
                    map.insert("mtime_ns".to_string(), Value::Number(ns_u64.into()));
                } else if let Some(num) = serde_json::Number::from_u128(ns) {
                    map.insert("mtime_ns".to_string(), Value::Number(num));
                }
            }
        }
    }
    Value::Object(map)
}

fn escape_python_json_string(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str(r#"\""#),
            '\\' => out.push_str(r#"\\"#),
            '\u{0008}' => out.push_str(r"\b"),
            '\u{000c}' => out.push_str(r"\f"),
            '\n' => out.push_str(r"\n"),
            '\r' => out.push_str(r"\r"),
            '\t' => out.push_str(r"\t"),
            c if (c as u32) < 0x20 => {
                use std::fmt::Write as _;
                let _ = write!(out, "\\u{:04x}", c as u32);
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

/// Match Python `hashlib.sha256(json.dumps(lines, ensure_ascii=False).encode("utf-8")).hexdigest()`.
pub fn lyric_digest(lines: &[String]) -> String {
    let mut serialized = String::with_capacity(lines.len() * 24 + 2);
    serialized.push('[');
    for (idx, line) in lines.iter().enumerate() {
        if idx > 0 {
            serialized.push_str(", ");
        }
        escape_python_json_string(line, &mut serialized);
    }
    serialized.push(']');
    let mut hasher = Sha256::new();
    hasher.update(serialized.as_bytes());
    let digest = hasher.finalize();
    digest.iter().map(|b| format!("{b:02x}")).collect()
}

fn legacy_text_quality(text: &str) -> f64 {
    let mut score = 0.0_f64;
    for ch in text.chars() {
        let code = ch as u32;
        if matches!(ch, '\r' | '\n' | '\t') {
            continue;
        }
        if ch.is_control() {
            score -= 12.0;
        } else if (0x3040..=0x30FF).contains(&code) {
            score += 2.0;
        } else if (0xFF61..=0xFF9F).contains(&code) {
            score -= 2.5;
        } else if (0xE000..=0xF8FF).contains(&code) {
            score -= 5.0;
        } else if !ch.is_control() {
            score += 0.05;
        }
    }
    score
}

fn split_python_lines(text: &str) -> Vec<String> {
    if text.is_empty() {
        return Vec::new();
    }
    text.split('\n')
        .map(|l| l.strip_suffix('\r').unwrap_or(l).to_string())
        .collect::<Vec<_>>()
        .into_iter()
        .collect()
}

/// Exact port of Python `str.splitlines()` stripped of `\r\n` for lyric files.
fn split_lines_exact(text: &str) -> Vec<String> {
    let mut out = Vec::new();
    let bytes = text.as_bytes();
    let mut start = 0;
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'\r' {
            out.push(text[start..i].to_string());
            if i + 1 < bytes.len() && bytes[i + 1] == b'\n' {
                i += 2;
            } else {
                i += 1;
            }
            start = i;
        } else if bytes[i] == b'\n' {
            out.push(text[start..i].to_string());
            i += 1;
            start = i;
        } else {
            i += 1;
        }
    }
    if start < bytes.len() {
        out.push(text[start..].to_string());
    }
    out
}

pub fn read_lyrics_file(path: &Path) -> Result<Vec<String>, String> {
    if !path.is_file() {
        return Err(format!("歌词文件不存在: {}", path.display()));
    }
    let raw = fs::read(path).map_err(|e| format!("读取歌词文件失败: {e}"))?;
    if let Ok(utf8) = std::str::from_utf8(&raw) {
        let stripped = utf8.strip_prefix('\u{FEFF}').unwrap_or(utf8);
        return Ok(split_lines_exact(stripped));
    }

    let mut best: Option<(f64, i32, String)> = None;
    for (priority, encoding) in [(0_i32, SHIFT_JIS), (-1_i32, GBK)] {
        let (cow, _, had_errors) = encoding.decode(&raw);
        if had_errors {
            continue;
        }
        let decoded = cow.into_owned();
        let score = legacy_text_quality(&decoded);
        let replace = match &best {
            None => true,
            Some((b_score, b_prio, _)) => (score, priority) > (*b_score, *b_prio),
        };
        if replace {
            best = Some((score, priority, decoded));
        }
    }
    if let Some((_, _, text)) = best {
        return Ok(split_lines_exact(&text));
    }
    let _ = split_python_lines;
    Err(format!(
        "歌词文件编码无法识别: {}（试过 utf-8-sig / utf-8 / cp932 / gbk）",
        path.display()
    ))
}

pub fn read_track_lines(path: &Path) -> Result<Vec<String>, String> {
    let lines = read_lyrics_file(path)?;
    Ok(lines
        .into_iter()
        .map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty())
        .collect())
}

pub fn parse_tracks(spec: &str) -> Result<Vec<String>, String> {
    if spec.is_empty() {
        return Ok(DEFAULT_TRACKS.iter().map(|s| (*s).to_string()).collect());
    }
    let aliases: HashMap<&'static str, &'static str> = HashMap::from([
        ("j", "ja"),
        ("jp", "ja"),
        ("ja", "ja"),
        ("原", "ja"),
        ("日", "ja"),
        ("r", "romaji"),
        ("ro", "romaji"),
        ("romaji", "romaji"),
        ("罗", "romaji"),
        ("z", "zh"),
        ("cn", "zh"),
        ("zh", "zh"),
        ("中", "zh"),
        ("e", "en"),
        ("en", "en"),
        ("英", "en"),
    ]);

    let mut multi: Vec<&str> = aliases.keys().copied().filter(|k| k.chars().count() > 1).collect();
    multi.sort_by(|a, b| b.len().cmp(&a.len()));
    let single: Vec<&str> = aliases.keys().copied().filter(|k| k.chars().count() == 1).collect();

    let mut out: Vec<String> = Vec::new();
    for chunk in spec.split(|c: char| {
        c == ','
            || c.is_whitespace()
            || c == '，'
            || c == '、'
            || c == '|'
            || c == '/'
    }) {
        if chunk.is_empty() {
            continue;
        }
        let lower = chunk.to_lowercase();
        let mut pos = 0;
        while pos < lower.len() {
            let rest = &lower[pos..];
            let matched = multi
                .iter()
                .chain(single.iter())
                .find(|&&alias| rest.starts_with(alias));
            match matched {
                Some(&alias) => {
                    let key = aliases[alias].to_string();
                    if !out.contains(&key) {
                        out.push(key);
                    }
                    pos += alias.len();
                }
                None => {
                    let bad = &chunk[pos.min(chunk.len())..];
                    return Err(format!(
                        "未知轨道: {:?}（可用: ja/romaji/zh/en 或 日/罗/中/英）",
                        bad
                    ));
                }
            }
        }
    }
    if out.is_empty() {
        return Err("字幕轨道不能为空".to_string());
    }
    Ok(out)
}

pub fn validate_track_lines(
    ja: &[String],
    romaji: Option<&[String]>,
    zh: Option<&[String]>,
    en: Option<&[String]>,
) -> Vec<String> {
    let expected = ja.len();
    let mut errors = Vec::new();
    for (label, opt) in [("手工罗马音", romaji), ("中文字幕", zh), ("英文字幕", en)] {
        if let Some(lines) = opt {
            if lines.len() != expected {
                errors.push(format!(
                    "{label} {} 行，日文歌词 {} 行；请逐行对应后再开始",
                    lines.len(),
                    expected
                ));
            }
        }
    }
    errors
}

pub fn reuse_error(project: &LyricProject) -> String {
    if project.outcome.is_none() {
        return "还没有时间轴，请先开始打轴".to_string();
    }
    if project.aligned_lyrics != lyric_digest(&project.texts.ja) {
        return "日文歌词已改变，请重新打轴".to_string();
    }
    let current = media_identity(&project.paths.media);
    let current_path = current.get("path").and_then(|v| v.as_str()).unwrap_or("");
    let aligned_path = project
        .aligned_media
        .get("path")
        .and_then(|v| v.as_str())
        .unwrap_or("");
    if current_path != aligned_path {
        return "视频已更换，请重新打轴".to_string();
    }
    if current.get("size").is_some() {
        let same_size = current.get("size") == project.aligned_media.get("size");
        let same_mtime = current.get("mtime_ns") == project.aligned_media.get("mtime_ns");
        if !same_size || !same_mtime {
            return "视频文件已改变，请重新打轴".to_string();
        }
    }
    String::new()
}

fn valid_format(fmt: &str) -> bool {
    matches!(fmt, "srt" | "ass" | "kass" | "lrc" | "json")
}

fn format_ext(fmt: &str) -> Option<&'static str> {
    match fmt {
        "srt" => Some("srt"),
        "ass" => Some("ass"),
        "kass" => Some("karaoke.ass"),
        "lrc" => Some("lrc"),
        "json" => Some("json"),
        _ => None,
    }
}

fn has_break(value: &Value) -> bool {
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
    if !matches!(
        project.depth.as_str(),
        "heavy" | "fast" | "auto" | "medium"
    ) {
        return Err("对齐深度无效".to_string());
    }
    if project.formats.iter().any(|f| !valid_format(f)) {
        return Err("输出格式无效".to_string());
    }
    let uniq: HashSet<&str> = project.formats.iter().map(String::as_str).collect();
    if uniq.len() != project.formats.len() {
        return Err("输出格式重复".to_string());
    }
    parse_tracks(&project.tracks)?;

    if let Some(outcome) = &project.outcome {
        if outcome.segments.is_empty() {
            return Err("时间轴为空".to_string());
        }
        let mut seg_texts = Vec::with_capacity(outcome.segments.len());
        for seg in &outcome.segments {
            let obj = seg.as_object().ok_or_else(|| "时间轴格式无效".to_string())?;
            if ["text", "pron", "words", "pron_segments", "pron_segs"]
                .iter().any(|key| obj.get(*key).is_some_and(has_break))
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
                    let c = conf
                        .as_f64()
                        .ok_or_else(|| "置信度无效".to_string())?;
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
    let obj = parsed
        .as_object()
        .ok_or_else(|| "这不是歌词打轴工程文件，请选择 .lyric.json 或 .pjsk.json 文件".to_string())?;
    let kind = obj.get("kind").and_then(|v| v.as_str()).unwrap_or("");
    if kind != "allegro-lyric-project" && kind != "pjsk-lyric-project" {
        return Err("这不是歌词打轴工程文件，请选择 .lyric.json 或 .pjsk.json 文件".to_string());
    }
    let version = obj.get("version").and_then(|v| v.as_i64());
    if version != Some(1) {
        return Err("工程版本不受支持，请使用创建它的版本打开".to_string());
    }
    let proj_val = obj
        .get("project")
        .ok_or_else(|| "工程内容损坏".to_string())?;
    let project: LyricProject =
        serde_json::from_value(proj_val.clone()).map_err(|_| "工程数据格式错误".to_string())?;
    validate_project(&project)?;
    Ok(project)
}

pub fn load_project(path: &Path) -> Result<LyricProject, String> {
    let raw = fs::read_to_string(path).map_err(|e| format!("读取工程失败: {e}"))?;
    decode_project_str(&raw)
}

pub(crate) fn write_atomic_utf8(target: &Path, content: &str) -> Result<(), String> {
    let parent = target
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent).map_err(|e| format!("创建目录失败: {e}"))?;
    #[cfg(windows)]
    let out = content.replace("\r\n", "\n").replace('\n', "\r\n");
    #[cfg(not(windows))]
    let out = content;
    let mut tmp = NamedTempFile::new_in(parent).map_err(|e| format!("创建临时文件失败: {e}"))?;
    tmp.write_all(out.as_bytes())
        .and_then(|_| tmp.flush())
        .and_then(|_| tmp.as_file().sync_all())
        .map_err(|e| format!("写入文件失败: {e}"))?;
    tmp.persist(target)
        .map_err(|e| format!("保存文件失败: {}", e.error))?;
    Ok(())
}

pub fn save_project(project: &LyricProject, target: &Path) -> Result<(), String> {
    validate_project(project)?;
    let wrapper = ProjectFile {
        kind: "allegro-lyric-project".to_string(),
        version: 1,
        project: project.clone(),
    };
    let content =
        serde_json::to_string_pretty(&wrapper).map_err(|e| format!("序列化工程失败: {e}"))?;
    write_atomic_utf8(target, &content)
}

pub fn build_blocks(project: &LyricProject) -> Result<Vec<CaptionBlock>, String> {
    if project.texts.ja.is_empty() {
        return Err("请导入日文歌词".to_string());
    }
    let errs = validate_track_lines(
        &project.texts.ja,
        project.texts.romaji.as_deref(),
        project.texts.zh.as_deref(),
        project.texts.en.as_deref(),
    );
    if !errs.is_empty() {
        return Err(errs.join("；"));
    }
    let r_err = reuse_error(project);
    if !r_err.is_empty() {
        return Err(r_err);
    }

    let outcome = project
        .outcome
        .as_ref()
        .ok_or_else(|| "还没有时间轴，请先开始打轴".to_string())?;
    let segments = &outcome.segments;

    for (label, opt) in [
        ("手工罗马音", project.texts.romaji.as_deref()),
        ("中文字幕", project.texts.zh.as_deref()),
        ("英文字幕", project.texts.en.as_deref()),
    ] {
        if let Some(lines) = opt {
            if lines.len() != segments.len() {
                return Err(format!(
                    "{label} {} 行 vs 对齐 {} 行 —— 多余的行被忽略，缺失的行留空",
                    lines.len(),
                    segments.len()
                ));
            }
        }
    }

    let mut blocks = Vec::with_capacity(segments.len());
    for (i, seg) in segments.iter().enumerate() {
        let obj = seg.as_object().ok_or_else(|| "时间轴格式无效".to_string())?;
        let auto_romaji = obj
            .get("pron")
            .and_then(|v| v.as_object())
            .and_then(|p| p.get("romaji"))
            .and_then(|v| v.as_str())
            .unwrap_or("");
        let ja = obj
            .get("text")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .trim()
            .to_string();
        let start = obj.get("start").and_then(|v| v.as_f64()).unwrap_or(0.0);
        let end = obj.get("end").and_then(|v| v.as_f64()).unwrap_or(start);

        let manual_romaji = project
            .texts
            .romaji
            .as_deref()
            .and_then(|l| l.get(i))
            .map(|s| s.trim())
            .unwrap_or("");
        let manual_zh = project
            .texts
            .zh
            .as_deref()
            .and_then(|l| l.get(i))
            .map(|s| s.trim())
            .unwrap_or("");
        let manual_en = project
            .texts
            .en
            .as_deref()
            .and_then(|l| l.get(i))
            .map(|s| s.trim())
            .unwrap_or("");

        blocks.push(CaptionBlock {
            index: i + 1,
            start,
            end,
            ja,
            romaji: if !manual_romaji.is_empty() {
                manual_romaji.to_string()
            } else {
                auto_romaji.to_string()
            },
            zh: manual_zh.to_string(),
            en: manual_en.to_string(),
        });
    }
    Ok(blocks)
}

pub fn srt_ts(t: f64) -> String {
    let mut ms = (t.max(0.0) * 1000.0).round_ties_even() as i64;
    let h = ms / 3_600_000;
    ms %= 3_600_000;
    let m = ms / 60_000;
    ms %= 60_000;
    let s = ms / 1000;
    ms %= 1000;
    format!("{h:02}:{m:02}:{s:02},{ms:03}")
}

pub fn ass_ts(t: f64) -> String {
    let mut cs = (t.max(0.0) * 100.0).round_ties_even() as i64;
    let h = cs / 360_000;
    cs %= 360_000;
    let m = cs / 6_000;
    cs %= 6_000;
    let s = cs / 100;
    cs %= 100;
    format!("{h}:{m:02}:{s:02}.{cs:02}")
}

pub fn lrc_ts(t: f64) -> String {
    let cs = (t.max(0.0) * 100.0).round_ties_even() as u64;
    format!("[{:02}:{:02}.{:02}]", cs / 6000, cs / 100 % 60, cs % 100)
}

fn single_line(text: &str) -> String {
    text.replace("\r\n", " ").replace(['\r', '\n'], " ")
}

fn ass_escape(text: &str) -> String {
    single_line(text).replace('{', "(").replace('}', ")")
}

pub fn to_srt(blocks: &[CaptionBlock], want: &[String]) -> String {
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

pub fn to_ass(blocks: &[CaptionBlock], want: &[String]) -> String {
    let font = "Noto Sans CJK SC";
    let header = format!(
        "[Script Info]\n\
ScriptType: v4.00+\n\
PlayResX: 1920\n\
PlayResY: 1080\n\
WrapStyle: 0\n\
ScaledBorderAndShadow: yes\n\
\n\
[V4+ Styles]\n\
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n\
Style: Default,{font},54,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,40,40,50,1\n\
\n\
[Events]\n\
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    );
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
        let s_cs = line_end_cs.min(cursor_cs.max((raw_s.max(0.0) * 100.0).round_ties_even() as i64));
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

pub fn to_karaoke_ass(
    blocks: &[CaptionBlock],
    want: &[String],
    outcome: Option<&SyncOutcome>,
) -> String {
    let font = "Noto Sans CJK SC";
    let segments = outcome.map(|o| o.segments.as_slice()).unwrap_or(&[]);
    let header = format!(
        "[Script Info]\n\
ScriptType: v4.00+\n\
PlayResX: 1920\n\
PlayResY: 1080\n\
WrapStyle: 0\n\
ScaledBorderAndShadow: yes\n\
\n\
[V4+ Styles]\n\
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n\
Style: Default,{font},54,&H0066E0FF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,40,40,50,1\n\
\n\
[Events]\n\
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    );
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
                if same_romaji {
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

pub fn to_lrc(blocks: &[CaptionBlock], want: &[String]) -> String {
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

pub fn to_json(blocks: &[CaptionBlock], outcome: Option<&SyncOutcome>) -> Result<String, String> {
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
        meta.insert(
            "key".to_string(),
            out.key.clone().unwrap_or(Value::Null),
        );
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

pub fn project_stem(project: &LyricProject) -> String {
    let media = project.paths.media.trim();
    let base = if media.is_empty() { "字幕" } else { media };
    Path::new(base)
        .file_stem()
        .and_then(|s| s.to_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("字幕")
        .to_string()
}

pub fn export_paths(project: &LyricProject) -> Result<Vec<(String, PathBuf)>, String> {
    if project.formats.is_empty() || project.formats.iter().any(|f| !valid_format(f)) {
        return Err("请选择有效的输出格式".to_string());
    }
    let dir = if !project.outdir.trim().is_empty() {
        PathBuf::from(project.outdir.trim())
    } else if !project.paths.media.trim().is_empty() {
        Path::new(project.paths.media.trim())
            .parent()
            .filter(|p| !p.as_os_str().is_empty())
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("."))
    } else {
        return Err("请先选择导出目录".to_string());
    };
    let stem = project_stem(project);
    let mut targets = Vec::with_capacity(project.formats.len());
    for fmt in &project.formats {
        let ext = format_ext(fmt).ok_or_else(|| "请选择有效的输出格式".to_string())?;
        targets.push((fmt.clone(), dir.join(format!("{stem}.{ext}"))));
    }
    Ok(targets)
}

pub fn check_export_conflicts(project: &LyricProject) -> Result<Vec<String>, String> {
    let targets = export_paths(project)?;
    Ok(targets
        .into_iter()
        .filter(|(_, p)| p.exists())
        .map(|(_, p)| p.to_string_lossy().into_owned())
        .collect())
}

pub fn export_project(project: &LyricProject) -> Result<Vec<String>, String> {
    validate_project(project)?;
    let blocks = build_blocks(project)?;
    let want = parse_tracks(&project.tracks)?;
    let targets = export_paths(project)?;

    let mut rendered: Vec<(PathBuf, String)> = Vec::with_capacity(targets.len());
    for (fmt, target) in targets {
        let content = match fmt.as_str() {
            "srt" => to_srt(&blocks, &want),
            "ass" => to_ass(&blocks, &want),
            "kass" => to_karaoke_ass(&blocks, &want, project.outcome.as_ref()),
            "lrc" => to_lrc(&blocks, &want),
            "json" => to_json(&blocks, project.outcome.as_ref())?,
            _ => return Err("请选择有效的输出格式".to_string()),
        };
        rendered.push((target, content));
    }

    let mut written = Vec::with_capacity(rendered.len());
    for (target, content) in rendered {
        write_atomic_utf8(&target, &content)?;
        written.push(target.to_string_lossy().into_owned());
    }
    Ok(written)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reliable_subtitles_and_identity() {
        assert_eq!(lrc_ts(59.999), "[01:00.00]");
        assert_eq!(lrc_ts(3599.999), "[60:00.00]");
        assert_eq!(ass_escape("A\r\nB\nC"), "A B C");
        assert!(has_break(&serde_json::json!({"ja": [{"word": "a\rb"}]})));
        let id = serde_json::json!({"mtime_ns": 1765432100123456700_u64});
        let wire = web_identity(id.clone());
        assert!(wire["mtime_ns"].is_string());
        assert_eq!(read_identity(wire).unwrap(), id);
    }

    #[test]
    fn lyric_digest_matches_sample_project() {
        let sample = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("..")
            .join("tmp")
            .join("project-workflow")
            .join("星を探して.pjsk.json");
        if !sample.is_file() {
            return;
        }
        let proj = load_project(&sample).expect("load sample project");
        assert_eq!(lyric_digest(&proj.texts.ja), proj.aligned_lyrics);
        assert_eq!(
            proj.aligned_lyrics,
            "8d0fe74072dec863ff8f1f02c81450e839e65cb157c5b1b0912eef87c775baef"
        );
    }

    #[test]
    fn roundtrip_save_preserves_segments_and_metadata() {
        let sample = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("..")
            .join("tmp")
            .join("project-workflow")
            .join("星を探して.pjsk.json");
        if !sample.is_file() {
            return;
        }
        let proj = load_project(&sample).expect("load sample");
        let dir = tempfile::tempdir().expect("temp dir");
        let target = dir.path().join("roundtrip.lyric.json");
        save_project(&proj, &target).expect("save");
        let reloaded = load_project(&target).expect("reload");
        assert_eq!(reloaded.texts.ja, proj.texts.ja);
        assert_eq!(reloaded.aligned_lyrics, proj.aligned_lyrics);
        let segs_a = &proj.outcome.as_ref().unwrap().segments;
        let segs_b = &reloaded.outcome.as_ref().unwrap().segments;
        assert_eq!(segs_a.len(), segs_b.len());
        assert_eq!(segs_a[0].get("words"), segs_b[0].get("words"));
        assert_eq!(segs_a[0].get("pron_segs"), segs_b[0].get("pron_segs"));
    }

    #[test]
    fn parse_tracks_aliases() {
        assert_eq!(
            parse_tracks("日罗中英").unwrap(),
            vec!["ja", "romaji", "zh", "en"]
        );
        assert_eq!(parse_tracks("ja,zh").unwrap(), vec!["ja", "zh"]);
        assert_eq!(parse_tracks("日ja中").unwrap(), vec!["ja", "zh"]);
        assert!(parse_tracks("xyz").is_err());
    }

    #[test]
    fn legacy_encoding_distinguishes_gbk_and_cp932() {
        let dir = tempfile::tempdir().unwrap();
        let gbk_path = dir.path().join("zh_gbk.txt");
        let (gbk_bytes, _, _) = GBK.encode("歌词测试中文翻译\n第二行测试\n");
        fs::write(&gbk_path, gbk_bytes).unwrap();
        let lines = read_track_lines(&gbk_path).unwrap();
        assert_eq!(lines, vec!["歌词测试中文翻译", "第二行测试"]);

        let sjis_path = dir.path().join("ja_cp932.txt");
        let (sjis_bytes, _, _) = SHIFT_JIS.encode("見つめた影は居ない\n約束ってさ\n");
        fs::write(&sjis_path, sjis_bytes).unwrap();
        let jlines = read_track_lines(&sjis_path).unwrap();
        assert_eq!(jlines, vec!["見つめた影は居ない", "約束ってさ"]);
    }

    #[test]
    fn export_matches_python_byte_for_byte() {
        let sample = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("..")
            .join("..")
            .join("tmp")
            .join("project-workflow")
            .join("星を探して.pjsk.json");
        if !sample.is_file() {
            return;
        }
        let py_exe = Path::new(r"D:\Everyric2-master\.venv\Scripts\python.exe");
        if !py_exe.is_file() {
            return;
        }
        let mut proj = load_project(&sample).expect("load sample");
        // Set aligned_media path to match current media_identity without changing media file requirement
        proj.paths.media = String::new();
        proj.aligned_media = media_identity("");
        proj.texts.zh = Some((1..=proj.texts.ja.len()).map(|i| format!("中文第{i}行")).collect());
        proj.formats = vec![
            "srt".to_string(),
            "ass".to_string(),
            "kass".to_string(),
            "lrc".to_string(),
        ];

        let rust_dir = tempfile::tempdir().unwrap();
        let py_dir = tempfile::tempdir().unwrap();

        let mut rust_proj = proj.clone();
        rust_proj.outdir = rust_dir.path().to_string_lossy().into_owned();
        export_project(&rust_proj).expect("rust export");

        let mut py_proj = proj.clone();
        py_proj.outdir = py_dir.path().to_string_lossy().into_owned();
        let py_proj_file = py_dir.path().join("test.lyric.json");
        save_project(&py_proj, &py_proj_file).expect("save py proj");

        let repo_root = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
        let status = std::process::Command::new(py_exe)
            .current_dir(&repo_root)
            .args([
                "-c",
                "import sys; from pathlib import Path; from allegro_lyric_sync.project import load_project, export_project; export_project(load_project(Path(sys.argv[1])))",
                &py_proj_file.to_string_lossy(),
            ])
            .status()
            .expect("run python");
        assert!(status.success(), "python export failed");

        for ext in ["srt", "ass", "karaoke.ass", "lrc"] {
            let r_bytes = fs::read(rust_dir.path().join(format!("字幕.{ext}"))).unwrap();
            let p_bytes = fs::read(py_dir.path().join(format!("字幕.{ext}"))).unwrap();
            assert_eq!(
                r_bytes, p_bytes,
                "byte-for-byte mismatch for format .{ext}"
            );
        }
    }
}
