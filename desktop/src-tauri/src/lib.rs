mod audio_preview;
mod installer;
mod project_io;
mod python_runner;
mod timing_diagnostics;
use timing_diagnostics::{DiagnosticReport, DiagnosticSegmentInput};

use std::path::{Path, PathBuf};
use std::process::Command;
use tauri::{AppHandle, Manager};

use audio_preview::WaveformPayload;
use project_io::{LyricProject, MediaStatusResult, OpenProjectResult};
use python_runner::{
    AlignRunnerState, DoctorResult, LyricsPreviewResult, RealignLineRequest, RealignLineResult,
    RuntimeInfo, StartAlignRequest, StopAlignResult,
};

#[tauri::command]
fn open_project(path: String) -> Result<OpenProjectResult, String> {
    let p = Path::new(&path);
    let project = project_io::load_project(p)?;
    let media_path = project.paths.media.trim();
    let media_exists = !media_path.is_empty() && project_io::resolve_clean_path(media_path).is_file();
    let reuse_error = project_io::reuse_error(&project);
    Ok(OpenProjectResult {
        path,
        project: project.into_web(),
        media_exists,
        reuse_error,
    })
}

#[tauri::command]
fn project_reuse_error(project: LyricProject) -> String {
    project_io::reuse_error(&project)
}

#[tauri::command]
fn save_project(path: String, project: LyricProject) -> Result<(), String> {
    project_io::save_project(&project, Path::new(&path))
}

#[tauri::command]
fn check_export_conflicts(project: LyricProject) -> Result<Vec<String>, String> {
    project_io::check_export_conflicts(&project)
}

#[tauri::command]
fn export_project(project: LyricProject) -> Result<Vec<String>, String> {
    project_io::export_project(&project)
}

#[tauri::command]
fn import_track_file(path: String) -> Result<Vec<String>, String> {
    project_io::read_track_lines(Path::new(&path))
}

#[tauri::command]
fn check_media_status(path: String) -> MediaStatusResult {
    let resolved = project_io::resolve_clean_path(&path);
    let exists = !path.trim().is_empty() && resolved.is_file();
    let identity = project_io::web_identity(project_io::media_identity(&path));
    MediaStatusResult { exists, identity }
}

#[tauri::command]
async fn diagnose_project_timing(
    app: AppHandle,
    segments: Vec<DiagnosticSegmentInput>,
    media_path: Option<String>,
) -> Result<DiagnosticReport, String> {
    let cache = app.path().app_cache_dir().map_err(|e| format!("无法获取缓存目录: {e}"))?;
    tokio_free_spawn(move || {
        Ok(timing_diagnostics::diagnose(
            &segments, media_path.as_deref(), &cache, &Default::default(),
        ))
    }).await
}

#[tauri::command]
async fn prepare_waveform(app: AppHandle, media_path: String) -> Result<WaveformPayload, String> {
    let cache_dir = app
        .path()
        .app_cache_dir()
        .map_err(|e| format!("无法获取缓存目录: {e}"))?;
    let settings = python_runner::load_desktop_settings(&app);
    let (repo, _) = python_runner::find_repo_root_for_app(Some(&app), &settings.repo_root_override);
    let (python, _) = python_runner::find_python(&settings.python_path_override, repo.as_deref());
    let env = python_runner::find_env_file(Some(&app), &settings, repo.as_deref());
    let ffmpeg = python_runner::desktop_ffmpeg(env.as_deref(), python.as_deref());
    let payload =
        tokio_free_spawn(move || audio_preview::prepare_preview_audio(&media_path, &cache_dir, &ffmpeg))
            .await?;
    app.asset_protocol_scope()
        .allow_file(Path::new(&payload.wav_path))
        .map_err(|e| format!("授权音频预览路径失败: {e}"))?;
    Ok(payload)
}

#[tauri::command]
fn detect_runtime(app: AppHandle) -> RuntimeInfo {
    python_runner::detect_runtime(&app)
}

#[tauri::command]
fn save_runtime_settings(
    app: AppHandle,
    python_path: String,
    env_file_path: Option<String>,
) -> Result<RuntimeInfo, String> {
    python_runner::save_runtime_settings_impl(&app, python_path, env_file_path)
}

#[tauri::command]
async fn install_resources(app: AppHandle, directory: String, profile: String, keys: Vec<String>, mms_consent: bool) -> Result<(), String> {
    tokio_free_spawn(move || installer::install(&app, directory, profile, keys, mms_consent)).await
}

#[tauri::command]
fn cancel_setup(setup: tauri::State<'_, installer::Setup>) {
    setup.cancel();
}

#[tauri::command]
async fn inspect_models(
    app: AppHandle,
    paths: std::collections::BTreeMap<String, String>,
    save: bool,
) -> Result<serde_json::Value, String> {
    tokio_free_spawn(move || python_runner::inspect_models(&app, paths, save)).await
}

#[tauri::command]
async fn run_doctor(app: AppHandle) -> Result<DoctorResult, String> {
    tokio_free_spawn(move || python_runner::run_doctor_sync(&app)).await
}

#[tauri::command]
fn preview_lyrics_file(path: String) -> Result<LyricsPreviewResult, String> {
    python_runner::preview_lyrics_file(&path)
}

#[tauri::command]
async fn realign_line(
    app: AppHandle,
    runner: tauri::State<'_, AlignRunnerState>,
    request: RealignLineRequest,
) -> Result<RealignLineResult, String> {
    let runner = runner.inner().clone();
    tokio_free_spawn(move || python_runner::realign_line_sync(&app, &runner, request)).await
}

#[tauri::command]
fn start_align(
    app: AppHandle,
    runner: tauri::State<'_, AlignRunnerState>,
    request: StartAlignRequest,
) -> Result<(), String> {
    python_runner::start_align_impl(&app, &runner, request)
}

#[tauri::command]
fn stop_align(
    runner: tauri::State<'_, AlignRunnerState>,
    force: bool,
) -> Result<StopAlignResult, String> {
    python_runner::stop_align_impl(&runner, force)
}

async fn tokio_free_spawn<F, T>(f: F) -> Result<T, String>
where
    F: FnOnce() -> Result<T, String> + Send + 'static,
    T: Send + 'static,
{
    tauri::async_runtime::spawn_blocking(f)
        .await
        .map_err(|e| format!("后台任务执行失败: {e}"))?
}

fn is_network_path(path: &Path) -> bool {
    #[cfg(windows)]
    if let Some(std::path::Component::Prefix(prefix)) = path.components().next() {
        use std::path::Prefix;
        if matches!(prefix.kind(), Prefix::UNC(..) | Prefix::VerbatimUNC(..)) {
            return true;
        }
    }
    let raw = path.to_string_lossy();
    raw.starts_with(r"\\") || raw.starts_with("//")
}

fn resolve_open_folder_target(path: &str) -> Result<PathBuf, String> {
    let invalid = "无法打开：目标不是有效的本地目录";
    if path.trim().is_empty() || is_network_path(Path::new(path.trim())) {
        return Err(invalid.into());
    }
    let resolved = project_io::resolve_clean_path(path);
    if is_network_path(&resolved) {
        return Err(invalid.into());
    }
    let folder = if resolved.is_file() {
        resolved.parent().ok_or(invalid)?
    } else {
        &resolved
    };
    if !folder.is_absolute() || !folder.is_dir() {
        return Err(invalid.into());
    }
    Ok(folder.to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn open_folder_accepts_local_files_and_directories() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("song.txt");
        std::fs::write(&file, "").unwrap();
        for target in [dir.path(), file.as_path()] {
            assert_eq!(resolve_open_folder_target(target.to_str().unwrap()).unwrap(), dir.path());
        }
        assert!(resolve_open_folder_target(dir.path().join("missing").to_str().unwrap()).is_err());
    }

    #[test]
    fn open_folder_rejects_invalid_targets() {
        for path in ["", "  ", "https://example.org", "calc.exe", r"/select,C:\Windows",
                     r" \\attacker\share", "//attacker/share", r"\\?\UNC\attacker\share"] {
            assert!(resolve_open_folder_target(path).is_err(), "{path}");
        }
    }
}

pub fn open_folder_path(path: &str) -> Result<(), String> {
    let folder = resolve_open_folder_target(path)?;
    #[cfg(windows)]
    {
        let explorer = std::env::var_os("SystemRoot")
            .map(|root| PathBuf::from(root).join("explorer.exe"))
            .unwrap_or_else(|| PathBuf::from("explorer.exe"));
        Command::new(explorer)
            .arg(folder)
            .spawn()
            .map_err(|e| format!("无法打开文件夹: {e}"))?;
    }
    #[cfg(not(windows))]
    {
        let _ = folder;
    }
    Ok(())
}

#[tauri::command]
fn open_credit(key: &str) -> Result<(), String> {
    let url = match key {
        "project" => "https://github.com/Yu-allegro/allegro-lyric-sync",
        "everyric" => "https://github.com/onpe5679/Everyric2",
        "omni" => "https://huggingface.co/facebook/omniASR-CTC-300M/tree/8e35f0cc28fa6099e0c14d56db85ce0423baa691",
        "owsm" => "https://huggingface.co/espnet/owsm_ctc_v4_1B/tree/6075bf3d42e6037d1ef7abd7c5558ade886e6eaa",
        "separator" => "https://huggingface.co/hunterhogan/bs_polarformer/tree/57fcf4573ede69b802cce14bf6475267675c44b5",
        "pitch" => "https://huggingface.co/lj1995/VoiceConversionWebUI/tree/e6d0c1a17da07c33557852f9dfa2bd44cc75737d",
        "qwen" => "https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/c7cbfc2048c462b0d63a45797104fc9db3ad62b7",
        "mms" => "https://huggingface.co/NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn/tree/2ab2b5f46539ee284703c281f286b01d2410ee12",
        "fcpe" => "https://github.com/CNChTu/FCPE",
        _ => return Err("未知项目链接".into()),
    };
    Command::new("explorer.exe").arg(url).spawn()
        .map(|_| ()).map_err(|e| format!("无法打开链接: {e}"))
}

#[tauri::command]
fn open_folder(path: String) -> Result<(), String> {
    open_folder_path(&path)
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_process::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(AlignRunnerState::default())
        .manage(installer::Setup::default())
        .invoke_handler(tauri::generate_handler![
            open_project,
            project_reuse_error,
            save_project,
            check_export_conflicts,
            export_project,
            import_track_file,
            check_media_status,
            prepare_waveform,
            diagnose_project_timing,
            open_folder,
            open_credit,
            detect_runtime,
            save_runtime_settings,
            run_doctor,
            inspect_models,
            install_resources,
            cancel_setup,
            preview_lyrics_file,
            realign_line,
            start_align,
            stop_align,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            app_handle.state::<installer::Setup>().cancel();
            app_handle.state::<AlignRunnerState>().kill_active_if_any();
        }
    });
}
