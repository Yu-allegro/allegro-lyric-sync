use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeMap;
use std::fs::{self, OpenOptions};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use tauri::{path::BaseDirectory, AppHandle, Emitter, Manager};
use tempfile::Builder;

use crate::audio_preview;
use crate::project_io::{
    self, LyricProject, ProjectPaths, ProjectTexts, SyncOutcome,
};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

const STAGE_HINTS: &[(&str, &str, u8)] = &[
    ("抽取音轨", "提取音频", 6),
    ("快速对齐歌词", "快速对齐", 16),
    ("分离人声", "分离人声", 24),
    ("separator backend used", "分离人声", 34),
    ("OWSM 对齐歌词", "OWSM 锚点对齐", 45),
    ("VAD:", "分析人声区间", 58),
    ("细化音节时间", "omniASR 细化音节", 70),
    ("warm model reuse", "omniASR 细化音节", 70),
    ("Qwen3", "Qwen3 低置信兜底", 82),
    ("MMS 日文歌唱时间校准", "MMS 日文歌唱时间校准", 85),
    ("声谱吸附", "字级声谱吸附", 88),
    ("문장 끝 꼬리", "修正句尾", 91),
    ("멜로디 주석", "分析音高与调性", 95),
];

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopSettings {
    #[serde(default)]
    pub python_path_override: String,
    #[serde(default)]
    pub repo_root_override: String,
    #[serde(default)]
    pub env_file_override: String,
    #[serde(default)]
    pub model_paths: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeInfo {
    pub model_paths: BTreeMap<String, String>,
    pub mms_status: String,
    pub python_path: String,
    pub repo_root: String,
    pub env_file_exists: bool,
    pub env_file_path: String,
    pub env_override: String,
    pub bundled_source: bool,
    pub ffmpeg_path: String,
    pub ready: bool,
    pub notes: Vec<String>,
    pub python_override: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct DoctorResult {
    pub exit_code: i32,
    pub output: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LyricsPreviewResult {
    pub line_count: usize,
    pub preview: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct StartAlignRequest {
    pub media_path: String,
    pub lyrics_path: String,
    #[serde(default)]
    pub romaji_path: String,
    #[serde(default)]
    pub zh_path: String,
    #[serde(default)]
    pub en_path: String,
    pub depth: String,
    pub tracks: String,
    pub formats: Vec<String>,
    #[serde(default)]
    pub outdir: String,
    #[serde(default)]
    pub spectral_snap: bool,
    #[serde(default = "default_true")]
    pub qwen_rescue: bool,
    #[serde(default = "default_true")]
    pub mms_enabled: bool,
    #[serde(default = "default_true")]
    pub auto_export: bool,
    #[serde(default = "default_true")]
    pub open_when_done: bool,
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AlignProgressEvent {
    pub stage: String,
    pub percent: u8,
    pub elapsed_sec: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AlignLogEvent {
    pub level: String,
    pub message: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AlignFinishedEvent {
    pub status: String,
    pub message: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub project: Option<LyricProject>,
    #[serde(default)]
    pub exported_files: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub export_error: Option<String>,
    pub elapsed_sec: u64,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StopAlignResult {
    pub state: String,
    pub message: String,
}

#[derive(Default)]
struct ActiveJob {
    pid: Option<u32>,
    cancel_file: Option<PathBuf>,
    stop_requested: bool,
    force_requested: bool,
}

#[derive(Clone, Default)]
pub struct AlignRunnerState(Arc<Mutex<Option<ActiveJob>>>);

struct StartGuard<'a> {
    runner: &'a AlignRunnerState,
    handed_off: bool,
}

impl Drop for StartGuard<'_> {
    fn drop(&mut self) {
        if !self.handed_off {
            let job = self.runner.0.lock().unwrap_or_else(|e| e.into_inner()).take();
            if let Some(pid) = job.and_then(|j| j.pid) {
                kill_process_tree(pid);
            }
        }
    }
}

impl AlignRunnerState {
    fn reserve_realign(&self) -> Result<StartGuard<'_>, String> {
        self.reserve().map_err(|_| {
            "正在执行整曲打轴，请等待完成或停止后再使用单句重算。".into()
        })
    }

    fn reserve(&self) -> Result<StartGuard<'_>, String> {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if slot.is_some() {
            return Err("当前已有打轴任务正在运行，请等待完成或先停止".into());
        }
        *slot = Some(ActiveJob::default());
        Ok(StartGuard { runner: self, handed_off: false })
    }

    fn started(&self, pid: u32, cancel_file: PathBuf) -> Result<(), String> {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let job = slot.as_mut().expect("reserved job");
        job.pid = Some(pid);
        job.cancel_file = Some(cancel_file.clone());
        let (force, stop) = (job.force_requested, job.stop_requested);
        drop(slot);
        if force {
            kill_process_tree(pid);
        } else if stop {
            request_stop(&cancel_file)?;
        }
        Ok(())
    }

    pub fn kill_active_if_any(&self) {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(job) = slot.as_mut() {
            job.force_requested = true;
            let pid = job.pid;
            let cancel = job.cancel_file.clone();
            drop(slot);
            if let Some(path) = cancel {
                let _ = request_stop(&path);
            }
            if let Some(pid) = pid {
                kill_process_tree(pid);
            }
        }
    }
}

fn request_stop(path: &Path) -> Result<(), String> {
    fs::write(path, b"stop").map_err(|e| format!("写入停止标记失败: {e}"))
}

pub fn map_min_depth(depth: &str) -> Option<String> {
    match depth.trim() {
        "" | "auto" => None,
        other => Some(other.to_string()),
    }
}

pub fn match_stage_hint(line: &str) -> Option<(&'static str, u8)> {
    for &(needle, stage, pct) in STAGE_HINTS {
        if line.contains(needle) {
            return Some((stage, pct));
        }
    }
    None
}

fn parse_log_line(raw: &str) -> (String, String) {
    let trimmed = raw.trim_end_matches(['\r', '\n']);
    let stripped = trimmed.trim_start();
    for prefix in ["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] {
        if let Some(rest) = stripped.strip_prefix(prefix) {
            if rest.is_empty() || rest.starts_with(char::is_whitespace) {
                return (prefix.to_string(), rest.trim_start().to_string());
            }
        }
    }
    ("INFO".to_string(), trimmed.to_string())
}

fn settings_file_path(app: &AppHandle) -> Option<PathBuf> {
    app.path()
        .app_config_dir()
        .ok()
        .map(|d| d.join("desktop-settings.json"))
}

pub fn load_desktop_settings(app: &AppHandle) -> DesktopSettings {
    let Some(path) = settings_file_path(app) else {
        return DesktopSettings::default();
    };
    let Ok(raw) = fs::read_to_string(path) else {
        return DesktopSettings::default();
    };
    serde_json::from_str(&raw).unwrap_or_default()
}

pub fn save_desktop_settings(app: &AppHandle, settings: &DesktopSettings) -> Result<(), String> {
    let Some(path) = settings_file_path(app) else {
        return Err("无法确定应用配置目录".to_string());
    };
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("创建配置目录失败: {e}"))?;
    }
    let content =
        serde_json::to_string_pretty(settings).map_err(|e| format!("序列化配置失败: {e}"))?;
    project_io::write_atomic_utf8(&path, &content)
}

fn is_source_root(dir: &Path) -> bool {
    dir.join("allegro_lyric_sync")
        .join("job_process.py")
        .is_file()
}

fn find_bundled_source_root(app: &AppHandle) -> Option<PathBuf> {
    if let Ok(resolved) = app
        .path()
        .resolve("resources/py-runtime", BaseDirectory::Resource)
    {
        if is_source_root(&resolved) {
            return Some(resolved);
        }
    }
    if let Ok(res_dir) = app.path().resource_dir() {
        for cand in [
            res_dir.join("resources").join("py-runtime"),
            res_dir.join("py-runtime"),
        ] {
            if is_source_root(&cand) {
                return Some(cand);
            }
        }
    }
    None
}

pub fn find_repo_root(override_path: &str) -> Option<PathBuf> {
    if !override_path.trim().is_empty() {
        let candidate = project_io::resolve_clean_path(override_path);
        if is_source_root(&candidate) {
            return Some(candidate);
        }
    }
    let mut seeds = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(p) = exe.parent() {
            seeds.push(p.to_path_buf());
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        seeds.push(cwd);
    }
    for seed in seeds {
        let mut cur: Option<&Path> = Some(seed.as_path());
        for _ in 0..7 {
            let Some(dir) = cur else {
                break;
            };
            if is_source_root(dir) {
                return Some(dir.to_path_buf());
            }
            cur = dir.parent();
        }
    }
    None
}

pub fn find_repo_root_for_app(app: Option<&AppHandle>, override_path: &str) -> (Option<PathBuf>, bool) {
    if !override_path.trim().is_empty() {
        let candidate = project_io::resolve_clean_path(override_path);
        if is_source_root(&candidate) {
            return (Some(candidate), false);
        }
    }
    #[cfg(not(debug_assertions))]
    if let Some(handle) = app {
        if let Some(bundled) = find_bundled_source_root(handle) {
            return (Some(bundled), true);
        }
    }
    if let Some(ws) = find_repo_root("") {
        return (Some(ws), false);
    }
    if let Some(handle) = app {
        if let Some(bundled) = find_bundled_source_root(handle) {
            return (Some(bundled), true);
        }
    }
    (None, false)
}

pub fn find_env_file(
    app: Option<&AppHandle>,
    settings: &DesktopSettings,
    repo_root: Option<&Path>,
) -> Option<PathBuf> {
    if !settings.env_file_override.trim().is_empty() {
        let cand = project_io::resolve_clean_path(&settings.env_file_override);
        if cand.is_file() {
            return Some(cand);
        }
    }
    if let Some(handle) = app {
        if let Ok(cfg) = handle.path().app_config_dir() {
            let cand = cfg.join(".env");
            if cand.is_file() {
                return Some(cand);
            }
        }
    }
    if let Some(root) = repo_root {
        let cand = root.join(".env");
        if cand.is_file() {
            return Some(cand);
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut cur = exe.parent();
        for _ in 0..5 {
            let Some(dir) = cur else {
                break;
            };
            let cand = dir.join(".env");
            if cand.is_file() {
                return Some(cand);
            }
            cur = dir.parent();
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        for anc in [cwd.as_path(), cwd.parent().unwrap_or(&cwd)] {
            let cand = anc.join(".env");
            if cand.is_file() {
                return Some(cand);
            }
        }
    }
    #[cfg(all(windows, debug_assertions))]
    {
        let fallback = Path::new(r"D:\视频\pjsk-lyric-sync\.env");
        if fallback.is_file() {
            return Some(fallback.to_path_buf());
        }
    }
    None
}

fn read_python_override_file(path: &Path) -> Option<PathBuf> {
    let Ok(raw) = fs::read_to_string(path) else {
        return None;
    };
    let stripped = raw.strip_prefix('\u{FEFF}').unwrap_or(&raw);
    for line in stripped.lines() {
        let t = line.trim();
        if !t.is_empty() && !t.starts_with('#') {
            return Some(PathBuf::from(t));
        }
    }
    None
}

fn find_in_path(names: &[&str]) -> Option<PathBuf> {
    let path_var = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path_var) {
        for name in names {
            let cand = dir.join(name);
            if cand.is_file() {
                return Some(cand);
            }
        }
    }
    None
}

pub fn find_python(override_path: &str, repo_root: Option<&Path>) -> (Option<PathBuf>, Vec<String>) {
    let mut notes = Vec::new();
    let mut candidates: Vec<(String, PathBuf)> = Vec::new();

    if !override_path.trim().is_empty() {
        candidates.push((
            "自定义设置".to_string(),
            project_io::resolve_clean_path(override_path),
        ));
    }
    if let Some(root) = repo_root {
        if let Some(p) = read_python_override_file(&root.join("python-path.txt")) {
            candidates.push(("仓库 python-path.txt".to_string(), p));
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            if let Some(p) = read_python_override_file(&dir.join("python-path.txt")) {
                candidates.push(("程序同级 python-path.txt".to_string(), p));
            }
        }
    }
    if let Some(root) = repo_root {
        if cfg!(windows) {
            candidates.push((
                "仓库 .venv".to_string(),
                root.join(".venv").join("Scripts").join("python.exe"),
            ));
        } else {
            candidates.push((
                "仓库 .venv".to_string(),
                root.join(".venv").join("bin").join("python"),
            ));
        }
    }
    if cfg!(windows) {
        if let Some(p) = find_in_path(&["python.exe"]) {
            candidates.push(("系统 PATH".to_string(), p));
        }
    } else if let Some(p) = find_in_path(&["python3", "python"]) {
        candidates.push(("系统 PATH".to_string(), p));
    }

    for (source, cand) in candidates {
        if cand.is_file() {
            notes.push(format!("已定位 Python（{source}）：{}", cand.display()));
            return (Some(cand), notes);
        }
        notes.push(format!("未找到（{source}）：{}", cand.display()));
    }
    #[cfg(all(windows, debug_assertions))]
    {
        let fallback = PathBuf::from(r"D:\Everyric2-master\.venv\Scripts\python.exe");
        if fallback.is_file() {
            notes.push(format!("已定位 Python（默认 Everyric2 环境）：{}", fallback.display()));
            return (Some(fallback), notes);
        }
    }
    (None, notes)
}

fn check_ffmpeg_available(ffmpeg_cmd: &str) -> bool {
    let p = Path::new(ffmpeg_cmd);
    if p.components().count() > 1 {
        return p.is_file();
    }
    if cfg!(windows) {
        find_in_path(&["ffmpeg.exe", "ffmpeg"]).is_some()
    } else {
        find_in_path(&["ffmpeg"]).is_some()
    }
}

fn mms_status(root: &Path, env_file: Option<&Path>, override_dir: Option<String>) -> &'static str {
    let configured = override_dir.or_else(|| {
        env_file.into_iter().chain([root.join(".env").as_path()]).find_map(|file| {
            fs::read_to_string(file).ok()?.lines().rev().find_map(|line| {
                let (name, value) = line.trim().trim_start_matches("export ").split_once('=')?;
                (name.trim() == "ALLEGRO_MMS_MODEL_DIR").then(|| {
                    value.split(" #").next().unwrap_or_default().trim()
                        .trim_matches(['"', '\'']).to_owned()
                })
            })
        })
    });
    let complete = |dir: &Path| {
        ["config.json", "vocab.json", "model.safetensors"].iter().all(|f| dir.join(f).is_file())
    };
    let path = configured.as_deref().unwrap_or_default().trim();
    if path.eq_ignore_ascii_case("off") || path == "0" {
        return "disabled";
    }
    let found = if path.is_empty() {
        env_file.and_then(Path::parent).into_iter().chain([root])
            .any(|base| complete(&base.join(".models/mms-karaoke")))
    } else {
        complete(&root.join(path))
    };
    if found { "ready" } else { "missing" }
}

fn managed_ffmpeg(python: &Path) -> Option<PathBuf> {
    let scripts = python.parent()?;
    let binary = scripts.join("ffmpeg.exe");
    (scripts.ancestors().any(|dir| dir.join(".allegro-managed").is_file()) && binary.is_file()).then_some(binary)
}

pub fn desktop_ffmpeg(env_file: Option<&Path>, python: Option<&Path>) -> String {
    python.and_then(managed_ffmpeg)
        .map(|path| path.display().to_string())
        .unwrap_or_else(|| match env_file {
            Some(file) => audio_preview::find_ffmpeg_with_env(Some(file)),
            None => audio_preview::find_ffmpeg(),
        })
}

pub fn build_runtime_info(app: Option<&AppHandle>, settings: &DesktopSettings) -> RuntimeInfo {
    let (repo_root, bundled_source) = find_repo_root_for_app(app, &settings.repo_root_override);
    let (python_opt, mut notes) = find_python(&settings.python_path_override, repo_root.as_deref());
    let env_file = find_env_file(app, settings, repo_root.as_deref());
    let env_file_exists = env_file.is_some();
    let ffmpeg_cmd = desktop_ffmpeg(env_file.as_deref(), python_opt.as_deref());
    let ffmpeg_ok = check_ffmpeg_available(&ffmpeg_cmd);

    if repo_root.is_none() {
        notes.push("未定位到 allegro_lyric_sync 代码目录".to_string());
    }
    if !env_file_exists {
        notes.push("未检测到 .env 模型路径配置文件（可在下方指定，或仅使用系统环境变量）".to_string());
    }
    if !ffmpeg_ok {
        notes.push("未检测到 ffmpeg，无法抽取视频音轨".to_string());
    }

    let ready = python_opt.is_some() && repo_root.is_some() && ffmpeg_ok;
    RuntimeInfo {
        model_paths: settings.model_paths.clone(),
        mms_status: repo_root.as_deref().map_or("missing", |root| {
            mms_status(root, env_file.as_deref(), settings.model_paths.get("mms").cloned()
                .or_else(|| std::env::var("ALLEGRO_MMS_MODEL_DIR").ok()))
        }).to_owned(),
        python_path: python_opt
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default(),
        repo_root: repo_root
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default(),
        env_file_exists,
        env_file_path: env_file
            .map(|p| p.to_string_lossy().into_owned())
            .unwrap_or_default(),
        env_override: settings.env_file_override.clone(),
        bundled_source,
        ffmpeg_path: if ffmpeg_ok { ffmpeg_cmd } else { String::new() },
        ready,
        notes,
        python_override: settings.python_path_override.clone(),
    }
}

pub fn detect_runtime(app: &AppHandle) -> RuntimeInfo {
    let settings = load_desktop_settings(app);
    build_runtime_info(Some(app), &settings)
}

pub fn save_runtime_settings_impl(
    app: &AppHandle,
    python_path: String,
    env_file_path: Option<String>,
) -> Result<RuntimeInfo, String> {
    let trimmed_py = python_path.trim().to_string();
    if !trimmed_py.is_empty() && !project_io::resolve_clean_path(&trimmed_py).is_file() {
        return Err(format!("指定的 Python 解释器不存在：{}", trimmed_py));
    }
    let mut settings = load_desktop_settings(app);
    settings.python_path_override = trimmed_py;
    if let Some(raw_env) = env_file_path {
        let trimmed_env = raw_env.trim().to_string();
        if !trimmed_env.is_empty() && !project_io::resolve_clean_path(&trimmed_env).is_file() {
            return Err(format!("指定的 .env 配置文件不存在：{}", trimmed_env));
        }
        settings.env_file_override = trimmed_env;
    }
    save_desktop_settings(app, &settings)?;
    Ok(build_runtime_info(Some(app), &settings))
}

fn configure_python_command(
    python_exe: &Path,
    repo_root: &Path,
    env_file: Option<&Path>,
) -> Command {
    let mut cmd = Command::new(python_exe);
    cmd.current_dir(repo_root);
    if let Some(ffmpeg) = managed_ffmpeg(python_exe) {
        let path = std::env::var_os("PATH").unwrap_or_default();
        let dirs = std::iter::once(ffmpeg.parent().unwrap().to_owned()).chain(std::env::split_paths(&path));
        if let Ok(joined) = std::env::join_paths(dirs) { cmd.env("PATH", joined); }
        cmd.env("EVERYRIC_AUDIO_FFMPEG_PATH", ffmpeg);
    }
    cmd.env("PYTHONUTF8", "1");
    cmd.env("PYTHONIOENCODING", "utf-8");
    if let Some(env_path) = env_file {
        cmd.env("ALLEGRO_SYNC_ENV", env_path);
    }

    let root_str = repo_root.to_string_lossy().into_owned();
    let existing = std::env::var_os("PYTHONPATH").unwrap_or_default();
    let combined = if existing.is_empty() {
        root_str
    } else {
        let sep = if cfg!(windows) { ";" } else { ":" };
        format!("{root_str}{sep}{}", existing.to_string_lossy())
    };
    cmd.env("PYTHONPATH", combined);
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}

fn model_env(key: &str) -> Option<&'static str> {
    match key {
        "hub" => Some("TRANSFORMERS_CACHE"),
        "omni" => Some("ALLEGRO_OMNI_HUB"),
        "owsm" => Some("ALLEGRO_OWSM_HUB"),
        "worker" => Some("EVERYRIC_ALIGNMENT_OWSM_PYTHON_PATH"),
        "separator" => Some("EVERYRIC_AUDIO_SEPARATOR_MODEL_DIR"),
        "pitch" => Some("EVERYRIC_MELODY_RMVPE_MODEL_PATH"),
        "qwen" => Some("ALLEGRO_QWEN_ALIGNER_DIR"),
        "mms" => Some("ALLEGRO_MMS_MODEL_DIR"),
        _ => None,
    }
}

fn apply_models(cmd: &mut Command, settings: &DesktopSettings) {
    for (key, path) in &settings.model_paths {
        if let Some(name) = model_env(key) {
            cmd.env(name, path);
            if key == "hub" {
                cmd.env("HF_HOME", path);
            }
        }
    }
}

pub fn inspect_models(app: &AppHandle, paths: BTreeMap<String, String>, save: bool) -> Result<Value, String> {
    let mut settings = load_desktop_settings(app);
    for (key, path) in &paths {
        if model_env(key).is_none() {
            return Err("未知模型类型".into());
        }
        if settings.model_paths.get(key) == Some(path) { continue; }
        let p = Path::new(path);
        let valid = match key.as_str() {
            "worker" => p.is_file() && p.file_name().is_some_and(|s| s.eq_ignore_ascii_case("python.exe")),
            "pitch" => p.is_file(),
            _ => p.is_dir(),
        };
        if !p.is_absolute() || !valid {
            return Err(format!("请检查模型路径：{path}"));
        }
    }
    let previous = settings.model_paths.clone();
    settings.model_paths = paths;
    let (root, _) = find_repo_root_for_app(Some(app), &settings.repo_root_override);
    let root = root.ok_or("请先在环境体检中配置源码路径")?;
    let (python, _) = find_python(&settings.python_path_override, Some(&root));
    let python = python.ok_or("请先在环境体检中选择 Python 解释器")?;
    let env_file = find_env_file(Some(app), &settings, Some(&root));
    let mut cmd = configure_python_command(&python, &root, env_file.as_deref());
    apply_models(&mut cmd, &settings);
    let output = cmd.args(["-m", "allegro_lyric_sync.runtime_probe"]).output()
        .map_err(|e| format!("无法启动检测：{e}"))?;
    let raw = String::from_utf8_lossy(&output.stdout);
    let line = raw.lines().rev().find_map(|s| s.strip_prefix("@@PROBE@@"))
        .ok_or_else(|| String::from_utf8_lossy(&output.stderr).lines().last()
            .unwrap_or("未收到模型检测结果，请检查 Python 环境").to_owned())?;
    let report: Value = serde_json::from_str(line).map_err(|e| e.to_string())?;
    if save {
        let rows = report["rows"].as_array().ok_or("无效的模型清单")?;
        for (key, path) in &settings.model_paths {
            if previous.get(key) == Some(path) { continue; }
            let valid = rows.iter().any(|row| {
                let id = row["key"].as_str().unwrap_or_default();
                (id == key || (key == "hub" && matches!(id, "omni" | "owsm"))) && row["ok"] == true
            });
            if !valid { return Err(format!("所选路径没有通过检测，未保存：{path}")); }
        }
        let mut current = load_desktop_settings(app);
        current.model_paths = settings.model_paths;
        save_desktop_settings(app, &current)?;
    }
    Ok(report)
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RealignLineRequest {
    segment: Value,
    media_path: String,
    floor_sec: f64,
    ceil_sec: Option<f64>,
    language: Option<String>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RealignLineResult {
    status: String,
    message: String,
    candidate: Option<Value>,
    audio_source: Option<String>,
    old_start: Option<f64>,
    old_end: Option<f64>,
    new_start: Option<f64>,
    new_end: Option<f64>,
    window_start: Option<f64>,
    window_end: Option<f64>,
    word_count: Option<usize>,
    pron_preserved: Option<bool>,
}

fn parse_realign_result(stdout: &[u8], stderr: &[u8]) -> Result<RealignLineResult, String> {
    let raw = String::from_utf8_lossy(stdout);
    let line = raw.lines().rev().find_map(|s| s.strip_prefix("@@REALIGN@@"))
        .ok_or_else(|| String::from_utf8_lossy(stderr).lines().last()
            .unwrap_or("未收到单句重算结果，请检查 Python 环境").to_owned())?;
    serde_json::from_str(line).map_err(|e| format!("单句重算结果无效：{e}"))
}

pub fn realign_line_sync(
    app: &AppHandle,
    runner: &AlignRunnerState,
    request: RealignLineRequest,
) -> Result<RealignLineResult, String> {
    let _reservation = runner.reserve_realign()?;
    let settings = load_desktop_settings(app);
    let (root, _) = find_repo_root_for_app(Some(app), &settings.repo_root_override);
    let root = root.ok_or("请先在环境体检中配置源码路径")?;
    let (python, _) = find_python(&settings.python_path_override, Some(&root));
    let python = python.ok_or("请先在环境体检中选择 Python 解释器")?;
    let env_file = find_env_file(Some(app), &settings, Some(&root));
    let ffmpeg = desktop_ffmpeg(env_file.as_deref(), Some(&python));
    let cache = app.path().app_cache_dir().map_err(|e| format!("无法获取缓存目录: {e}"))?;
    let (wav, source) = audio_preview::resolve_realign_wav(&request.media_path, &cache, &ffmpeg)?;
    let input = serde_json::json!({
        "segment": request.segment,
        "audioPath": wav,
        "audioSource": source,
        "floorSec": request.floor_sec,
        "ceilSec": request.ceil_sec,
        "language": request.language,
    });
    let mut cmd = configure_python_command(&python, &root, env_file.as_deref());
    apply_models(&mut cmd, &settings);
    let mut child = cmd.args(["-u", "-m", "allegro_lyric_sync.line_realign"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().map_err(|e| format!("无法启动单句重算：{e}"))?;
    let written = serde_json::to_writer(child.stdin.take().expect("piped stdin"), &input);
    let output = child.wait_with_output().map_err(|e| format!("单句重算进程失败：{e}"))?;
    written.map_err(|e| format!("写入单句重算请求失败：{e}"))?;
    parse_realign_result(&output.stdout, &output.stderr)
}

pub fn run_doctor_sync(app: &AppHandle) -> Result<DoctorResult, String> {
    let settings = load_desktop_settings(app);
    let (repo_opt, _) = find_repo_root_for_app(Some(app), &settings.repo_root_override);
    let repo_root = repo_opt.ok_or_else(|| "未能定位 allegro_lyric_sync 源码目录".to_string())?;
    let (python_opt, _) = find_python(&settings.python_path_override, Some(&repo_root));
    let python_exe =
        python_opt.ok_or_else(|| "未能找到可用的 Python 解释器，请先在环境设置中指定".to_string())?;
    let env_file = find_env_file(Some(app), &settings, Some(&repo_root));

    let mut cmd = configure_python_command(&python_exe, &repo_root, env_file.as_deref());
    apply_models(&mut cmd, &settings);
    cmd.args(["-u", "-m", "allegro_lyric_sync.cli", "doctor"]);
    let output = cmd
        .output()
        .map_err(|e| format!("无法启动环境自检进程: {e}"))?;
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    let combined = if stderr.trim().is_empty() {
        stdout.into_owned()
    } else if stdout.trim().is_empty() {
        stderr.into_owned()
    } else {
        format!("{stdout}\n{stderr}")
    };
    Ok(DoctorResult {
        exit_code: output.status.code().unwrap_or(-1),
        output: combined.trim().to_string(),
    })
}

pub fn preview_lyrics_file(path: &str) -> Result<LyricsPreviewResult, String> {
    let resolved = project_io::resolve_clean_path(path);
    let lines = project_io::read_track_lines(&resolved)?;
    let preview = lines.iter().take(2).cloned().collect();
    Ok(LyricsPreviewResult {
        line_count: lines.len(),
        preview,
    })
}

pub fn kill_process_tree(pid: u32) {
    #[cfg(windows)]
    {
        let taskkill = std::env::var_os("SystemRoot")
            .map(|root| PathBuf::from(root).join("System32/taskkill.exe"))
            .unwrap_or_else(|| PathBuf::from("taskkill"));
        let mut cmd = Command::new(taskkill);
        cmd.args(["/PID", &pid.to_string(), "/T", "/F"]);
        cmd.stdout(Stdio::null());
        cmd.stderr(Stdio::null());
        cmd.creation_flags(CREATE_NO_WINDOW);
        let _ = cmd.status();
    }
    #[cfg(not(windows))]
    {
        let _ = Command::new("kill")
            .args(["-KILL", &pid.to_string()])
            .status();
    }
}

pub fn start_align_impl(
    app: &AppHandle,
    runner: &AlignRunnerState,
    req: StartAlignRequest,
) -> Result<(), String> {
    let mut reservation = runner.reserve()?;
    project_io::validate_align_options(&req.depth, &req.formats)?;

    let settings = load_desktop_settings(app);
    let (repo_opt, _) = find_repo_root_for_app(Some(app), &settings.repo_root_override);
    let repo_root =
        repo_opt.ok_or_else(|| "未能定位 allegro_lyric_sync 源码目录，请检查工作区或安装包资源".to_string())?;
    let (python_opt, _) = find_python(&settings.python_path_override, Some(&repo_root));
    let python_exe = python_opt
        .ok_or_else(|| "未能找到可用的 Python 解释器，请点击右上角「环境体检」配置路径".to_string())?;
    let env_file = find_env_file(Some(app), &settings, Some(&repo_root));

    let media_resolved = project_io::resolve_clean_path(&req.media_path);
    if req.media_path.trim().is_empty() || !media_resolved.is_file() {
        return Err("请选择有效的音频或视频文件".to_string());
    }
    if req.lyrics_path.trim().is_empty() {
        return Err("请选择日文歌词文件".to_string());
    }

    let lyrics_resolved = project_io::resolve_clean_path(&req.lyrics_path);
    let ja_lines = project_io::read_track_lines(&lyrics_resolved)?;
    if ja_lines.is_empty() {
        return Err("日文歌词文件为空，请检查内容后重试".to_string());
    }

    let romaji_lines = if req.romaji_path.trim().is_empty() {
        None
    } else {
        Some(project_io::read_track_lines(&project_io::resolve_clean_path(
            &req.romaji_path,
        ))?)
    };
    let zh_lines = if req.zh_path.trim().is_empty() {
        None
    } else {
        Some(project_io::read_track_lines(&project_io::resolve_clean_path(
            &req.zh_path,
        ))?)
    };
    let en_lines = if req.en_path.trim().is_empty() {
        None
    } else {
        Some(project_io::read_track_lines(&project_io::resolve_clean_path(
            &req.en_path,
        ))?)
    };

    let track_errors = project_io::validate_track_lines(
        &ja_lines,
        romaji_lines.as_deref(),
        zh_lines.as_deref(),
        en_lines.as_deref(),
    );
    if !track_errors.is_empty() {
        return Err(track_errors.join("；"));
    }

    project_io::parse_tracks(&req.tracks)?;
    if req.formats.is_empty() {
        return Err("请至少选择一种输出字幕格式".to_string());
    }

    let original_media = project_io::media_identity(&req.media_path);
    let aligned_lyrics = project_io::lyric_digest(&ja_lines);

    let work_dir = Builder::new()
        .prefix("allegro_tauri_job_")
        .tempdir()
        .map_err(|e| format!("创建临时工作目录失败: {e}"))?;

    let request_path = work_dir.path().join("request.json");
    let response_path = work_dir.path().join("response.json");
    let cancel_path = work_dir.path().join("cancel");
    let log_path = work_dir.path().join("worker.log");

    let request_payload = serde_json::json!({
        "media_path": media_resolved.to_string_lossy(),
        "lyric_texts": ja_lines,
        "language": "ja",
        "min_depth": map_min_depth(&req.depth),
        "with_melody": true,
        "vocal_preview": true,
        "spectral_snap": req.spectral_snap,
        "qwen_rescue": req.qwen_rescue,
        "mms_enabled": req.mms_enabled,
    });
    fs::write(
        &request_path,
        serde_json::to_string(&request_payload).map_err(|e| format!("生成任务参数失败: {e}"))?,
    )
    .map_err(|e| format!("写入任务参数失败: {e}"))?;

    let log_writer = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(&log_path)
        .map_err(|e| format!("创建日志文件失败: {e}"))?;
    let log_err = log_writer
        .try_clone()
        .map_err(|e| format!("复制日志句柄失败: {e}"))?;

    let mut cmd = configure_python_command(&python_exe, &repo_root, env_file.as_deref());
    apply_models(&mut cmd, &settings);
    cmd.env("ALLEGRO_JOB_EVENTS", "1");
    cmd.args([
        "-u",
        "-m",
        "allegro_lyric_sync.job_process",
        &work_dir.path().to_string_lossy(),
    ]);
    cmd.stdout(Stdio::from(log_writer));
    cmd.stderr(Stdio::from(log_err));

    let child = cmd
        .spawn()
        .map_err(|e| format!("启动 Python 打轴进程失败: {e}"))?;
    let pid = child.id();

    runner.started(pid, cancel_path)?;

    let state_arc = Arc::clone(&runner.0);
    let app_handle = app.clone();

    thread::Builder::new().spawn(move || {
        // Keep TempDir alive for the full lifetime of the job thread.
        let _keep_dir = work_dir;
        run_job_monitor(
            app_handle,
            state_arc,
            child,
            pid,
            log_path,
            response_path,
            req,
            ja_lines,
            romaji_lines,
            zh_lines,
            en_lines,
            original_media,
            aligned_lyrics,
        );
    }).map_err(|e| format!("启动打轴监控线程失败: {e}"))?;
    reservation.handed_off = true;

    Ok(())
}

#[derive(Deserialize)]
#[serde(tag = "event", rename_all = "lowercase")]
enum WorkerEvent {
    Stage { key: String, percent: u8, label: String },
    Gpu { used: u64, total: u64 },
}

struct Progress {
    percent: u8,
    structured: bool,
}

impl Progress {
    fn consume(&mut self, text: &str) -> Option<WorkerEvent> {
        let raw = text.strip_prefix("@@ALS@@")?;
        let event = serde_json::from_str(raw).ok()?;
        match &event {
            WorkerEvent::Stage { key, percent, label } => {
                if key.is_empty() || label.is_empty() || *percent > 99 { return None; }
                self.structured = true;
                self.percent = self.percent.max(*percent);
            }
            WorkerEvent::Gpu { used, total } if *total == 0 || used > total => return None,
            _ => {}
        }
        Some(event)
    }
}

fn drain_log_updates(
    reader: &mut fs::File,
    offset: &mut u64,
    pending: &mut Vec<u8>,
    app: &AppHandle,
    progress: &mut Progress,
    current_stage: &mut String,
    started: Instant,
    final_flush: bool,
) {
    if reader.seek(SeekFrom::Start(*offset)).is_err() {
        return;
    }
    let mut chunk = Vec::new();
    if reader.read_to_end(&mut chunk).is_err() {
        return;
    }
    if !chunk.is_empty() {
        *offset += chunk.len() as u64;
        pending.extend_from_slice(&chunk);
    }

    let mut start = 0;
    for i in 0..pending.len() {
        if pending[i] == b'\n' {
            let line_bytes = &pending[start..i];
            emit_log_bytes(
                line_bytes,
                app,
                progress,
                current_stage,
                started.elapsed().as_secs(),
            );
            start = i + 1;
        }
    }
    if start > 0 {
        pending.drain(0..start);
    }
    if final_flush && !pending.is_empty() {
        emit_log_bytes(
            pending,
            app,
            progress,
            current_stage,
            started.elapsed().as_secs(),
        );
        pending.clear();
    }
}

fn emit_log_bytes(
    bytes: &[u8],
    app: &AppHandle,
    progress: &mut Progress,
    current_stage: &mut String,
    elapsed_sec: u64,
) {
    let text = String::from_utf8_lossy(bytes);
    if text.trim().is_empty() {
        return;
    }
    match progress.consume(text.trim()) {
        Some(WorkerEvent::Gpu { used, total }) => {
            let _ = app.emit("align://gpu", [used, total]);
            return;
        }
        Some(WorkerEvent::Stage { label, .. }) => *current_stage = label,
        None => {
            let (level, message) = parse_log_line(&text);
            if !message.is_empty() {
                let _ = app.emit("align://log", AlignLogEvent { level, message });
            }
            if progress.structured { return; }
            let Some((stage, pct)) = match_stage_hint(&text) else { return };
            if pct < progress.percent { return; }
            progress.percent = pct;
            *current_stage = stage.to_owned();
        }
    }
    let _ = app.emit("align://progress", AlignProgressEvent {
        stage: current_stage.clone(), percent: progress.percent, elapsed_sec,
    });
}

#[allow(clippy::too_many_arguments)]
fn run_job_monitor(
    app: AppHandle,
    state: Arc<Mutex<Option<ActiveJob>>>,
    mut child: Child,
    pid: u32,
    log_path: PathBuf,
    response_path: PathBuf,
    req: StartAlignRequest,
    ja_lines: Vec<String>,
    romaji_lines: Option<Vec<String>>,
    zh_lines: Option<Vec<String>>,
    en_lines: Option<Vec<String>>,
    original_media: Value,
    aligned_lyrics: String,
) {
    let started = Instant::now();
    let mut progress = Progress { percent: 2, structured: false };
    let mut current_stage = "启动推理环境".to_string();
    let _ = app.emit(
        "align://progress",
        AlignProgressEvent {
            stage: current_stage.clone(),
            percent: progress.percent,
            elapsed_sec: 0,
        },
    );

    let mut log_reader = fs::File::open(&log_path).ok();
    let mut offset: u64 = 0;
    let mut pending: Vec<u8> = Vec::new();
    let mut last_tick_emit = Instant::now();
    let mut exit_code: Option<i32> = None;

    loop {
        if let Some(ref mut r) = log_reader {
            drain_log_updates(
                r,
                &mut offset,
                &mut pending,
                &app,
                &mut progress,
                &mut current_stage,
                started,
                false,
            );
        }

        match child.try_wait() {
            Ok(Some(status)) => {
                exit_code = status.code();
                break;
            }
            Ok(None) => {
                if last_tick_emit.elapsed() >= Duration::from_secs(1) {
                    last_tick_emit = Instant::now();
                    let _ = app.emit(
                        "align://progress",
                        AlignProgressEvent {
                            stage: current_stage.clone(),
                            percent: progress.percent,
                            elapsed_sec: started.elapsed().as_secs(),
                        },
                    );
                }
                thread::sleep(Duration::from_millis(120));
            }
            Err(_) => break,
        }
    }

    if let Some(ref mut r) = log_reader {
        drain_log_updates(
            r,
            &mut offset,
            &mut pending,
            &app,
            &mut progress,
            &mut current_stage,
            started,
            true,
        );
    }

    let (force_requested, stop_requested) = {
        let mut guard = state.lock().unwrap_or_else(|e| e.into_inner());
        match guard.as_ref() {
            Some(job) if job.pid == Some(pid) => {
                let flags = (job.force_requested, job.stop_requested);
                *guard = None;
                flags
            }
            _ => return,
        }
    };

    // Ensure no child ffmpeg/OWSM subprocess survived.
    if force_requested {
        kill_process_tree(pid);
    }

    let elapsed_sec = started.elapsed().as_secs();

    if force_requested {
        let _ = app.emit(
            "align://finished",
            AlignFinishedEvent {
                status: "cancelled".to_string(),
                message: "已强制终止打轴进程并清理资源".to_string(),
                error: None,
                project: None,
                exported_files: Vec::new(),
                export_error: None,
                elapsed_sec,
            },
        );
        return;
    }

    if !response_path.is_file() {
        let msg = if stop_requested {
            "已在停止请求后退出打轴流程".to_string()
        } else {
            format!(
                "打轴进程异常退出（退出码 {}），请展开下方日志查看详情",
                exit_code.unwrap_or(-1)
            )
        };
        let _ = app.emit(
            "align://finished",
            AlignFinishedEvent {
                status: if stop_requested { "cancelled" } else { "error" }.to_string(),
                message: msg.clone(),
                error: if stop_requested { None } else { Some(msg) },
                project: None,
                exported_files: Vec::new(),
                export_error: None,
                elapsed_sec,
            },
        );
        return;
    }

    let raw_resp = match fs::read_to_string(&response_path) {
        Ok(s) => s,
        Err(e) => {
            let msg = format!("读取打轴结果失败: {e}");
            let _ = app.emit(
                "align://finished",
                AlignFinishedEvent {
                    status: "error".to_string(),
                    message: msg.clone(),
                    error: Some(msg),
                    project: None,
                    exported_files: Vec::new(),
                    export_error: None,
                    elapsed_sec,
                },
            );
            return;
        }
    };

    let resp_json: Value = match serde_json::from_str(&raw_resp) {
        Ok(v) => v,
        Err(e) => {
            let msg = format!("解析打轴结果 JSON 失败: {e}");
            let _ = app.emit(
                "align://finished",
                AlignFinishedEvent {
                    status: "error".to_string(),
                    message: msg.clone(),
                    error: Some(msg),
                    project: None,
                    exported_files: Vec::new(),
                    export_error: None,
                    elapsed_sec,
                },
            );
            return;
        }
    };

    let resp_status = resp_json
        .get("status")
        .and_then(|v| v.as_str())
        .unwrap_or("error");

    if resp_status == "cancelled" {
        let _ = app.emit(
            "align://finished",
            AlignFinishedEvent {
                status: "cancelled".to_string(),
                message: "已在安全阶段边界停止打轴并释放显存".to_string(),
                error: None,
                project: None,
                exported_files: Vec::new(),
                export_error: None,
                elapsed_sec,
            },
        );
        return;
    }

    if resp_status != "ok" || exit_code != Some(0) {
        let err_text = resp_json
            .get("error")
            .and_then(|v| v.as_str())
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| format!("打轴失败（退出码 {}）", exit_code.unwrap_or(-1)));
        let _ = app.emit(
            "align://finished",
            AlignFinishedEvent {
                status: "error".to_string(),
                message: err_text.clone(),
                error: Some(err_text),
                project: None,
                exported_files: Vec::new(),
                export_error: None,
                elapsed_sec,
            },
        );
        return;
    }

    let outcome: SyncOutcome = match resp_json
        .get("outcome")
        .cloned()
        .ok_or_else(|| "缺少对齐结果".to_string())
        .and_then(|v| serde_json::from_value(v).map_err(|e| format!("对齐结果结构无效: {e}")))
    {
        Ok(o) => o,
        Err(err_text) => {
            let _ = app.emit(
                "align://finished",
                AlignFinishedEvent {
                    status: "error".to_string(),
                    message: err_text.clone(),
                    error: Some(err_text),
                    project: None,
                    exported_files: Vec::new(),
                    export_error: None,
                    elapsed_sec,
                },
            );
            return;
        }
    };

    let preview = response_path.with_file_name("vocals.wav");
    if preview.is_file() && project_io::media_identity(&req.media_path) == original_media {
        if let Ok(cache) = app.path().app_cache_dir() {
            let source = project_io::resolve_clean_path(&req.media_path);
            if let Err(err) = crate::audio_preview::cache_vocals(&source, &preview, &cache) {
                eprintln!("无法缓存人声: {err}");
            }
        }
    }
    let project = LyricProject {
        paths: ProjectPaths {
            media: req.media_path.clone(),
            lyrics: req.lyrics_path.clone(),
            romaji: req.romaji_path.clone(),
            zh: req.zh_path.clone(),
            en: req.en_path.clone(),
        },
        texts: ProjectTexts {
            ja: ja_lines,
            romaji: romaji_lines,
            zh: zh_lines,
            en: en_lines,
        },
        tracks: req.tracks.clone(),
        formats: req.formats.clone(),
        depth: req.depth.clone(),
        outdir: req.outdir.clone(),
        open_when_done: req.open_when_done,
        outcome: Some(outcome),
        aligned_media: original_media,
        aligned_lyrics,
    };

    if let Err(err_text) = project_io::validate_project(&project) {
        let _ = app.emit(
            "align://finished",
            AlignFinishedEvent {
                status: "error".to_string(),
                message: err_text.clone(),
                error: Some(err_text),
                project: None,
                exported_files: Vec::new(),
                export_error: None,
                elapsed_sec,
            },
        );
        return;
    }

    let _ = app.emit(
        "align://progress",
        AlignProgressEvent {
            stage: "打轴完成".to_string(),
            percent: 100,
            elapsed_sec,
        },
    );

    let mut exported_files = Vec::new();
    let mut export_error = None;
    if req.auto_export {
        match project_io::export_project(&project) {
            Ok(files) => {
                exported_files = files;
                if req.open_when_done {
                    if let Some(first) = exported_files.first() {
                        let _ = crate::open_folder_path(first);
                    }
                }
            }
            Err(err) => {
                export_error = Some(err);
            }
        }
    }

    let seg_count = project
        .outcome
        .as_ref()
        .map(|o| o.segments.len())
        .unwrap_or(0);
    let summary = if let Some(ref e) = export_error {
        format!("打轴完成（共 {seg_count} 句），但自动导出字幕失败：{e}")
    } else if !exported_files.is_empty() {
        format!(
            "打轴完成（共 {seg_count} 句），已导出 {} 个字幕文件",
            exported_files.len()
        )
    } else {
        format!("打轴完成（共 {seg_count} 句），已自动载入校对工作台")
    };

    let _ = app.emit(
        "align://finished",
        AlignFinishedEvent {
            status: "ok".to_string(),
            message: summary,
            error: None,
            project: Some(project.into_web()),
            exported_files,
            export_error,
            elapsed_sec,
        },
    );
}

pub fn stop_align_impl(runner: &AlignRunnerState, force: bool) -> Result<StopAlignResult, String> {
    let mut guard = runner.0.lock().unwrap_or_else(|e| e.into_inner());
    let Some(job) = guard.as_mut() else {
        return Ok(StopAlignResult {
            state: "idle".to_string(),
            message: "当前没有正在运行的打轴任务".to_string(),
        });
    };

    if force || job.stop_requested || job.force_requested {
        job.force_requested = true;
        let pid = job.pid;
        drop(guard);
        if let Some(pid) = pid {
            kill_process_tree(pid);
        }
        return Ok(StopAlignResult {
            state: "forced".to_string(),
            message: "已请求强制终止打轴进程树".to_string(),
        });
    }

    job.stop_requested = true;
    let cancel = job.cancel_file.clone();
    drop(guard);
    if let Some(path) = cancel {
        request_stop(&path)?;
    }
    Ok(StopAlignResult {
        state: "graceful".to_string(),
        message: "已请求安全停止，正在等待当前阶段结束并释放显存（再点一次可强制终止）".to_string(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn realign_reads_last_marker_and_rejects_invalid_output() {
        let stdout = r#"@@REALIGN@@{"status":"failed","message":"first"}
log
@@REALIGN@@{"status":"ok","message":"候选","candidate":{"text":"光"},"audioSource":"vocals","wordCount":1,"pronPreserved":true}
done"#;
        let result = parse_realign_result(stdout.as_bytes(), b"").unwrap();
        assert_eq!(result.status, "ok");
        assert_eq!(result.candidate.unwrap()["text"], "光");
        assert_eq!(result.audio_source.as_deref(), Some("vocals"));
        assert_eq!(result.word_count, Some(1));
        assert_eq!(result.pron_preserved, Some(true));
        assert!(parse_realign_result(b"@@REALIGN@@{}", b"").is_err());
        assert_eq!(parse_realign_result(b"log", b"error").err().as_deref(), Some("error"));
    }

    #[test]
    fn realign_rejects_busy_runner_and_releases_slot() {
        let runner = AlignRunnerState::default();
        let job = runner.reserve().unwrap();
        assert_eq!(
            runner.clone().reserve_realign().err().as_deref(),
            Some("正在执行整曲打轴，请等待完成或停止后再使用单句重算。")
        );
        drop(job);
        let preview = runner.reserve_realign().unwrap();
        assert!(runner.reserve().is_err());
        drop(preview);
        assert!(runner.reserve().is_ok());
    }

    #[test]
    fn managed_ffmpeg_follows_python_path_file() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let python = root.join("python.exe");
        let ffmpeg = root.join("ffmpeg.exe");
        fs::write(root.join(".allegro-managed"), "1").unwrap();
        fs::write(&python, "").unwrap();
        fs::write(&ffmpeg, "").unwrap();
        fs::write(root.join("python-path.txt"), python.to_str().unwrap()).unwrap();
        let (resolved, _) = find_python("", Some(root));
        assert_eq!(desktop_ffmpeg(None, resolved.as_deref()), ffmpeg.to_string_lossy());
    }

    #[test]
    fn align_options_match_project_contract() {
        let validate = project_io::validate_align_options;
        assert!(validate("auto", &["srt".into()]).is_ok());
        assert!(validate("bad", &["srt".into()]).is_err());
        assert!(validate("auto", &["srt".into(), "srt".into()]).is_err());
        assert!(validate("fast", &["bad".into()]).is_err());
    }

    #[test]
    fn starting_reserves_slot_and_remembers_shutdown() {
        let runner = AlignRunnerState::default();
        assert_eq!(stop_align_impl(&runner, false).unwrap().state, "idle");
        let guard = runner.reserve().unwrap();
        assert!(runner.reserve().is_err());
        runner.kill_active_if_any();
        assert!(runner.0.lock().unwrap().as_ref().unwrap().force_requested);
        drop(guard);
        let _next = runner.reserve().unwrap();
        assert_eq!(stop_align_impl(&runner, false).unwrap().state, "graceful");
        assert_eq!(stop_align_impl(&runner, false).unwrap().state, "forced");
    }

    #[test]
    fn graceful_stop_before_and_after_pid_writes_marker() {
        for early in [true, false] {
            let tmp = tempfile::tempdir().unwrap();
            let cancel = tmp.path().join("cancel");
            let runner = AlignRunnerState::default();
            let mut guard = runner.reserve().unwrap();
            if early {
                assert_eq!(stop_align_impl(&runner, false).unwrap().state, "graceful");
            }
            guard.handed_off = true;
            runner.started(42, cancel.clone()).unwrap();
            if !early {
                assert_eq!(stop_align_impl(&runner, false).unwrap().state, "graceful");
            }
            assert_eq!(fs::read(cancel).unwrap(), b"stop");
            assert!(runner.reserve().is_err());
        }
    }

    #[test]
    fn min_depth_maps_auto_to_none() {
        assert_eq!(map_min_depth("auto"), None);
        assert_eq!(map_min_depth(""), None);
        assert_eq!(map_min_depth("heavy"), Some("heavy".to_string()));
        assert_eq!(map_min_depth("fast"), Some("fast".to_string()));
    }

    #[test]
    fn structured_progress_ignores_bad_events_and_never_rewinds() {
        let mut p = Progress { percent: 2, structured: false };
        assert!(p.consume("@@ALS@@bad").is_none());
        assert!(!p.structured);
        assert!(p.consume(r#"@@ALS@@{"event":"stage","key":"refine","label":"细化","percent":70}"#).is_some());
        assert!(p.structured);
        p.consume(r#"@@ALS@@{"event":"stage","key":"anchor","label":"重试","percent":45}"#);
        assert_eq!(p.percent, 70);
        assert!(p.consume(r#"@@ALS@@{"event":"gpu","used":8,"total":7}"#).is_none());
    }

    #[test]
    fn stage_hints_advance_monotonically() {
        let lines = [
            "INFO 抽取音轨 24kHz",
            "INFO 分离人声中...",
            "INFO OWSM 对齐歌词 41 行",
            "INFO 细化音节时间...",
            "INFO Qwen3 兜底 2 行",
            "INFO MMS 日文歌唱时间校准",
            "INFO 멜로디 주석 완료",
        ];
        let mut prev = 0;
        for line in lines {
            let (_stage, pct) = match_stage_hint(line).expect("stage match");
            assert!(pct > prev, "expected {pct} > {prev} for {line}");
            prev = pct;
        }
    }

    #[test]
    fn mms_files_and_overrides() {
        let tmp = Builder::new().tempdir().unwrap();
        let root = tmp.path();
        let env = root.join("desktop/.env");
        let model = env.parent().unwrap().join(".models/mms-karaoke");
        fs::create_dir_all(&model).unwrap();
        for name in ["config.json", "vocab.json"] {
            fs::write(model.join(name), "").unwrap();
        }
        assert_eq!(mms_status(root, Some(&env), None), "missing");
        fs::write(model.join("model.safetensors"), "").unwrap();
        assert_eq!(mms_status(root, Some(&env), None), "ready");
        fs::write(&env, "ALLEGRO_MMS_MODEL_DIR=off").unwrap();
        assert_eq!(mms_status(root, Some(&env), None), "disabled");
        assert_eq!(mms_status(root, Some(&env), Some("bad".into())), "missing");
        assert_eq!(mms_status(root, Some(&env), Some("desktop/.models/mms-karaoke".into())), "ready");
    }

    #[test]
    fn mms_request_defaults_on_and_accepts_opt_out() {
        let mut payload = serde_json::json!({
            "mediaPath": "song.wav", "lyricsPath": "lyrics.txt", "depth": "auto",
            "tracks": "日", "formats": ["srt"]
        });
        let legacy: StartAlignRequest = serde_json::from_value(payload.clone()).unwrap();
        assert!(legacy.mms_enabled);
        payload["mmsEnabled"] = false.into();
        let request: StartAlignRequest = serde_json::from_value(payload).unwrap();
        assert!(!request.mms_enabled);
        assert!(request.qwen_rescue);
    }

    #[test]
    fn detect_runtime_finds_repo_and_python() {
        let repo = find_repo_root("").expect("find repo root");
        assert!(repo.join("allegro_lyric_sync").join("job_process.py").is_file());
        let (py, _notes) = find_python("", Some(&repo));
        assert!(py.is_some(), "expected a usable python interpreter");
    }

    #[test]
    fn process_runner_handles_cancel_file_and_response() {
        let repo = find_repo_root("").expect("repo");
        let (py_opt, _) = find_python("", Some(&repo));
        let py = py_opt.expect("python");

        let dir = Builder::new().prefix("allegro_test_job_").tempdir().unwrap();
        let cancel_file = dir.path().join("cancel");
        let response_file = dir.path().join("response.json");
        let log_file = dir.path().join("worker.log");

        let log_w = OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&log_file)
            .unwrap();
        let log_e = log_w.try_clone().unwrap();

        let script = r#"
import json, pathlib, sys, time
work = pathlib.Path(sys.argv[1])
print("INFO 抽取音轨", flush=True)
for _ in range(40):
    if (work / "cancel").exists():
        (work / "response.json").write_text(json.dumps({"status": "cancelled"}), encoding="utf-8")
        raise SystemExit(0)
    time.sleep(0.05)
(work / "response.json").write_text(json.dumps({"status": "timeout"}), encoding="utf-8")
"#;

        let mut cmd = configure_python_command(&py, &repo, None);
        cmd.args(["-u", "-c", script, &dir.path().to_string_lossy()]);
        cmd.stdout(Stdio::from(log_w));
        cmd.stderr(Stdio::from(log_e));

        let mut child = cmd.spawn().expect("spawn test python");
        thread::sleep(Duration::from_millis(120));
        fs::write(&cancel_file, b"stop").unwrap();
        let status = child.wait().expect("wait");
        assert!(status.success());

        let resp: Value =
            serde_json::from_str(&fs::read_to_string(&response_file).unwrap()).unwrap();
        assert_eq!(resp.get("status").and_then(|v| v.as_str()), Some("cancelled"));
        let log_txt = fs::read_to_string(&log_file).unwrap();
        assert!(log_txt.contains("抽取音轨"));
    }

    #[test]
    fn find_env_file_locates_repo_env_or_override() {
        let dir = tempfile::tempdir().unwrap();
        let fake_env = dir.path().join("custom.env");
        fs::write(&fake_env, "HF_HOME=D:/models\n").unwrap();
        let settings = DesktopSettings {
            env_file_override: fake_env.to_string_lossy().into_owned(),
            ..Default::default()
        };
        let found = find_env_file(None, &settings, None);
        assert_eq!(found.as_deref(), Some(fake_env.as_path()));
    }
}
