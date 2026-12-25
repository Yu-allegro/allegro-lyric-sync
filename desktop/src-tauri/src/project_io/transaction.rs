//! Stage and back up the whole batch before changing any destination.
use super::write_atomic_utf8;
use std::{
    collections::HashSet,
    fs, io,
    path::{Path, PathBuf},
};

struct Entry {
    target: PathBuf,
    staged: PathBuf,
    backup: Option<PathBuf>,
}

fn prepare(work: &Path, index: usize, target: PathBuf, content: String) -> Result<Entry, String> {
    let backup = match target.symlink_metadata() {
        Ok(meta) if meta.is_file() => {
            let backup = work.join(target.file_name().ok_or("文件名无效")?);
            fs::copy(&target, &backup).map_err(|e| e.to_string())?;
            Some(backup)
        }
        Ok(_) => return Err("目标不是普通文件".into()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => None,
        Err(e) => return Err(e.to_string()),
    };
    let staged = work.join(format!("{index}.tmp"));
    write_atomic_utf8(&staged, &content)?;
    Ok(Entry {
        target,
        staged,
        backup,
    })
}

fn rollback(entries: &[Entry]) -> Vec<String> {
    let mut errors = Vec::new();
    for entry in entries.iter().rev() {
        let result = match &entry.backup {
            Some(original) => fs::rename(original, &entry.target),
            None => fs::remove_file(&entry.target),
        };
        if let Err(e) = result {
            errors.push(format!("{} — {e}", entry.target.display()));
        }
    }
    errors
}

fn output_dir(target: &Path) -> &Path {
    target
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or(Path::new("."))
}

pub(super) fn publish(rendered: Vec<(PathBuf, String)>) -> Result<Vec<String>, String> {
    let (first, _) = rendered.first().ok_or("请选择输出格式")?;
    let directory = output_dir(first);
    let mut names = HashSet::new();
    for (target, _) in &rendered {
        if output_dir(target) != directory {
            return Err("同一批导出文件必须位于同一目录".into());
        }
        let name = target.file_name().ok_or("文件名无效")?;
        #[cfg(windows)]
        let name = name.to_string_lossy().to_lowercase();
        if !names.insert(name) {
            return Err(format!("导出文件名重复：{}", target.display()));
        }
    }
    let failed = |e: io::Error| format!("准备导出失败：{} — {e}", directory.display());
    fs::create_dir_all(directory).map_err(failed)?;
    let work = tempfile::Builder::new()
        .prefix(".allegro-export-")
        .tempdir_in(directory)
        .map_err(failed)?;
    let mut entries = Vec::with_capacity(rendered.len());
    for (index, (target, content)) in rendered.into_iter().enumerate() {
        let entry = prepare(work.path(), index, target.clone(), content).map_err(|e| {
            format!(
                "准备导出失败：{} — {e}。本批未生效，请检查文件占用和目录权限",
                target.display()
            )
        })?;
        entries.push(entry);
    }
    for (index, entry) in entries.iter().enumerate() {
        if let Err(e) = fs::rename(&entry.staged, &entry.target) {
            let failed = format!("写入字幕失败：{} — {e}", entry.target.display());
            let errors = rollback(&entries[..index]);
            if errors.is_empty() {
                return Err(format!("{failed}。本批未生效，请检查文件占用和目录权限"));
            }
            return Err(format!(
                "{failed}。回滚未完成，备份目录：{}。{}",
                work.keep().display(),
                errors.join("；")
            ));
        }
    }
    Ok(entries
        .into_iter()
        .map(|entry| entry.target.to_string_lossy().into_owned())
        .collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(windows)]
    use std::os::windows::fs::OpenOptionsExt;

    #[test]
    fn bare_filename_uses_current_directory() {
        assert_eq!(output_dir(Path::new("song.srt")), Path::new("."));
    }

    #[test]
    fn duplicate_and_mixed_directories_fail_before_staging() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("first/song.srt");
        for other in [file.clone(), dir.path().join("second/song.ass")] {
            assert!(publish(vec![(file.clone(), "a".into()), (other, "b".into())]).is_err());
            assert!(!file.parent().unwrap().exists());
        }
        #[cfg(windows)]
        assert!(publish(vec![
            (file.clone(), "a".into()),
            (file.with_extension("SRT"), "b".into())
        ])
        .is_err());
    }

    #[cfg(windows)]
    #[test]
    fn locked_last_file_rolls_back_overwrite_and_creation() {
        let dir = tempfile::tempdir().unwrap();
        let paths = ["a.srt", "a.lrc", "a.ass"].map(|file| dir.path().join(file));
        fs::write(&paths[0], b"old").unwrap();
        fs::write(&paths[2], b"locked").unwrap();
        let _lock = fs::OpenOptions::new()
            .read(true)
            .share_mode(1)
            .open(&paths[2])
            .unwrap();
        let batch = paths
            .iter()
            .map(|path| (path.clone(), "new".into()))
            .collect();
        let error = publish(batch).unwrap_err();
        assert!(
            error.contains("写入字幕失败") && error.contains("a.ass"),
            "{error}"
        );
        assert_eq!(fs::read(&paths[0]).unwrap(), b"old");
        assert!(!paths[1].exists());
        assert_eq!(fs::read(&paths[2]).unwrap(), b"locked");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 2);
    }
}
