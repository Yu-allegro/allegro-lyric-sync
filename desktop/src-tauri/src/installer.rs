//! Windows-only managed setup. No shell, system PATH edits, or writes into linked environments.
use crate::python_runner::{self, DesktopSettings};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{BufRead, BufReader},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::Mutex,
};
use tauri::{AppHandle, Emitter, Manager};

const WHEEL: &str = "https://files.pythonhosted.org/packages/11/0b/50e13ebc1eedb36d88524b7740f78351be33213073e3faf81ac8925d0c6e/uv-0.9.18-py3-none-win_amd64.whl";
const UV_SHA: &str = "c2a8945544a94b91f5e9e2aee1515719db6460197f7a6f02ac3d238464e94159";
const WHEEL_SHA: &str = "c82b0e2e36b33e2146fba5f0ae6906b9679b3b5fe6a712e5d624e45e441e58e9";

#[derive(Default)]
struct Active {
    running: bool,
    cancelled: bool,
    pid: Option<u32>,
}

#[derive(Default)]
pub struct Setup(Mutex<Active>);

struct ResetGuard<'a>(&'a Setup);

impl Drop for ResetGuard<'_> {
    fn drop(&mut self) {
        let setup = self.0;
        *setup.0.lock().unwrap_or_else(|e| e.into_inner()) = Active::default();
    }
}

impl Setup {
    pub fn cancel(&self) {
        let pid = {
            let mut state = self.0.lock().unwrap_or_else(|e| e.into_inner());
            state.cancelled = true;
            state.pid
        };
        if let Some(pid) = pid {
            python_runner::kill_process_tree(pid);
        }
    }
}

fn err(e: impl std::fmt::Display) -> String {
    e.to_string()
}

fn command(exe: &Path, root: &Path) -> Command {
    let mut c = Command::new(exe);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x08000000);
    }
    c.current_dir(root)
        .env("UV_CACHE_DIR", root.join("cache"))
        .env("UV_PYTHON_INSTALL_DIR", root.join("python"))
        .env("UV_PYTHON_BIN_DIR", root.join("bin"))
        .env("UV_PYTHON_NO_REGISTRY", "1")
        .env("UV_NO_CONFIG", "1")
        .env("UV_NO_PROGRESS", "1")
        .env("TEMP", root)
        .env("TMP", root)
        .stdin(Stdio::null());
    c
}

fn drain_progress_stream<R: BufRead>(
    mut reader: R,
    mut on_event: impl FnMut(Value),
) -> std::io::Result<()> {
    let mut buf = Vec::new();
    loop {
        buf.clear();
        if reader.read_until(b'\n', &mut buf)? == 0 {
            return Ok(());
        }
        if let Ok(event) = serde_json::from_str::<Value>(&String::from_utf8_lossy(&buf)) {
            if event["label"].is_string() {
                on_event(event);
            }
        }
    }
}

fn run(app: &AppHandle, root: &Path, cmd: &mut Command) -> Result<(), String> {
    let setup = app.state::<Setup>();
    let log = root.join("setup.log");
    if setup.0.lock().unwrap_or_else(|e| e.into_inner()).cancelled {
        return Err("已停止安装".into());
    }
    let mut child = cmd
        .stdout(Stdio::piped())
        .stderr(fs::File::create(&log).map_err(err)?)
        .spawn()
        .map_err(err)?;
    let cancelled = {
        let mut state = setup.0.lock().unwrap_or_else(|e| e.into_inner());
        state.pid = Some(child.id());
        state.cancelled
    };
    if cancelled {
        python_runner::kill_process_tree(child.id());
    }
    let output = BufReader::new(child.stdout.take().unwrap());
    let drained = drain_progress_stream(output, |event| {
        let _ = app.emit("setup-progress", event);
    });
    let status = child.wait();
    let mut state = setup.0.lock().unwrap_or_else(|e| e.into_inner());
    state.pid = None;
    if state.cancelled {
        return Err("已停止安装，重新选择同一目录可续传模型".into());
    }
    drop(state);
    drained.map_err(err)?;
    if !status.map_err(err)?.success() {
        let reason = fs::read_to_string(&log).unwrap_or_default();
        return Err(format!(
            "安装失败：{}。日志：{}",
            reason.lines().rev().take(4).collect::<Vec<_>>().join(" "),
            log.display()
        ));
    }
    Ok(())
}

fn verified(path: &Path, sha: &str) -> bool {
    fs::read(path).is_ok_and(|bytes| format!("{:x}", Sha256::digest(bytes)) == sha)
}

fn bootstrap(app: &AppHandle, root: &Path) -> Result<PathBuf, String> {
    let uv = root.join("uv.exe");
    if !verified(&uv, UV_SHA) {
        let _ = app.emit("setup-progress", json!({"label":"下载并验证 uv 安装工具"}));
        let system =
            PathBuf::from(std::env::var_os("SystemRoot").ok_or("仅支持 Windows")?).join("System32");
        let wheel = root.join("uv.whl");
        run(
            app,
            root,
            command(&system.join("curl.exe"), root)
                .args([
                    "-q",
                    "-L",
                    "--proto-redir",
                    "=https",
                    "--proto",
                    "=https",
                    "--fail",
                    "--silent",
                    "--show-error",
                    "--retry",
                    "2",
                    "--max-time",
                    "240",
                    "-o",
                ])
                .arg(&wheel)
                .arg(WHEEL),
        )?;
        if !verified(&wheel, WHEEL_SHA) {
            fs::remove_file(&wheel).map_err(err)?;
            return Err("uv 下载校验失败".into());
        }
        run(
            app,
            root,
            command(&system.join("tar.exe"), root).args([
                "-xf",
                "uv.whl",
                "--strip-components",
                "2",
                "uv-0.9.18.data/scripts/uv.exe",
            ]),
        )?;
        if !verified(&uv, UV_SHA) {
            fs::remove_file(&uv).map_err(err)?;
            return Err("uv 程序校验失败".into());
        }
        let _ = fs::remove_file(&wheel);
    }
    let python = root.join("bootstrap/Scripts/python.exe");
    if !python.is_file() {
        let _ = app.emit("setup-progress", json!({"label":"准备独立 Python 3.13"}));
        run(
            app,
            root,
            command(&uv, root).args(["venv", "--managed-python", "--python", "3.13", "bootstrap"]),
        )?;
    }
    Ok(python)
}

fn commit_install(
    root: &Path,
    profile: &str,
    save: impl FnOnce() -> Result<(), String>,
) -> Result<(), String> {
    save()?;
    if profile == "cuda" {
        let _ = fs::remove_dir_all(root.join("runtime-cuda/worker"));
    }
    Ok(())
}

fn configure(settings: &mut DesktopSettings, root: &Path, profile: &str, keys: &[String]) {
    if profile != "models" {
        let runtime = root.join(format!("runtime-{profile}"));
        settings.python_path_override = runtime
            .join("main/Scripts/python.exe")
            .display()
            .to_string();
        if profile == "cuda" {
            settings.model_paths.insert(
                "worker".into(),
                runtime
                    .join("main/Scripts/python.exe")
                    .display()
                    .to_string(),
            );
        }
    }
    for key in keys {
        let (setting, relative) = match key.as_str() {
            "omni" | "owsm" => (key.as_str(), "hub"),
            "pitch" => ("pitch", "pitch/rmvpe.pt"),
            name => (name, name),
        };
        settings.model_paths.insert(
            setting.into(),
            root.join("models").join(relative).display().to_string(),
        );
    }
}

pub fn install(
    app: &AppHandle,
    directory: String,
    profile: String,
    keys: Vec<String>,
    mms_consent: bool,
) -> Result<(), String> {
    let setup = app.state::<Setup>();
    {
        let mut state = setup.0.lock().unwrap_or_else(|e| e.into_inner());
        if state.running {
            return Err("已有安装任务".into());
        }
        *state = Active {
            running: true,
            ..Default::default()
        };
    }
    let _reset = ResetGuard(&setup);
    {
        if !matches!(profile.as_str(), "models" | "cpu" | "cuda")
            || (profile == "models" && keys.is_empty())
            || keys.iter().any(|k| {
                !matches!(
                    k.as_str(),
                    "omni" | "owsm" | "separator" | "qwen" | "pitch" | "mms"
                )
            })
        {
            return Err("无效的安装选项".into());
        }
        if !mms_consent && keys.iter().any(|k| k == "mms") {
            return Err("请先确认 MMS 非商业使用条件".into());
        }
        let parent = PathBuf::from(directory);
        if !parent.is_absolute() || !parent.is_dir() {
            return Err("请选择可写的本地目录".into());
        }
        let root = parent.join("Allegro-Managed-v1");
        if !root.exists() {
            fs::create_dir(&root).map_err(err)?;
            if let Err(error) = fs::write(root.join(".allegro-managed"), b"1") {
                fs::remove_dir(&root).map_err(err)?;
                return Err(err(error));
            }
        }
        if fs::read(root.join(".allegro-managed")).ok().as_deref() != Some(b"1") {
            return Err("目标不是本应用创建的目录，请另选位置".into());
        }
        let settings = python_runner::load_desktop_settings(app);
        let (repo, _) =
            python_runner::find_repo_root_for_app(Some(app), &settings.repo_root_override);
        let repo = repo.ok_or("找不到打轴源码")?;
        let python = if profile == "models" {
            python_runner::find_python(&settings.python_path_override, Some(&repo))
                .0
                .ok_or("尚无可用 Python，请同时选择安装环境")?
        } else {
            bootstrap(app, &root)?
        };
        run(
            app,
            &root,
            command(&python, &root)
                .args(["-I", "-X", "utf8"])
                .arg(repo.join("allegro_lyric_sync/managed_setup.py"))
                .arg(&root)
                .arg(&profile)
                .args(&keys),
        )?;
        if setup.0.lock().unwrap_or_else(|e| e.into_inner()).cancelled {
            return Err("已停止安装，未更改设置".into());
        }
        let mut settings = python_runner::load_desktop_settings(app);
        configure(&mut settings, &root, &profile, &keys);
        commit_install(&root, &profile, || {
            python_runner::save_desktop_settings(app, &settings)
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn progress_survives_invalid_utf8_until_eof() {
        let mut input = &b"\x81\n{\"label\":\"ok\"}\r\n\xff\n{\"label\":\"done\"}\n\xfe"[..];
        let mut events = Vec::new();
        drain_progress_stream(&mut input, |event| events.push(event)).unwrap();
        assert!(input.is_empty());
        assert_eq!(events, [json!({"label":"ok"}), json!({"label":"done"})]);
    }

    #[test]
    fn only_committed_cuda_install_removes_legacy_worker() {
        let root = tempfile::tempdir().unwrap();
        let worker = root.path().join("runtime-cuda/worker/Scripts");
        fs::create_dir_all(&worker).unwrap();
        assert!(commit_install(root.path(), "cuda", || Err("disk full".into())).is_err());
        for profile in ["cpu", "models"] {
            commit_install(root.path(), profile, || Ok(())).unwrap();
        }
        commit_install(root.path(), "cuda", || {
            assert!(worker.exists());
            Ok(())
        })
        .unwrap();
        assert!(!worker.exists());
    }

    #[test]
    fn models_only_keeps_interpreter_and_other_paths() {
        let mut s = DesktopSettings {
            python_path_override: "existing".into(),
            ..Default::default()
        };
        s.model_paths.insert("worker".into(), "old".into());
        configure(
            &mut s,
            Path::new("root"),
            "models",
            &["pitch".into(), "omni".into()],
        );
        assert_eq!(s.python_path_override, "existing");
        assert_eq!(s.model_paths["worker"], "old");
        assert!(Path::new(&s.model_paths["pitch"]).ends_with("pitch/rmvpe.pt"));
        assert!(Path::new(&s.model_paths["omni"]).ends_with("models/hub"));
    }

    #[test]
    fn cuda_profile_uses_single_main_interpreter_for_worker() {
        let mut s = DesktopSettings::default();
        configure(&mut s, Path::new("root"), "cuda", &["owsm".into()]);
        let expected = Path::new("root").join("runtime-cuda/main/Scripts/python.exe");
        assert_eq!(Path::new(&s.python_path_override), expected);
        assert_eq!(Path::new(&s.model_paths["worker"]), expected);
    }
}
