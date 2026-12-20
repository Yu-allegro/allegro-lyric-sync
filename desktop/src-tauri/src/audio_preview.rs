use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::UNIX_EPOCH;
use tempfile::NamedTempFile;

use crate::project_io::resolve_clean_path;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct WaveformPayload {
    pub wav_path: String,
    pub duration: f64,
    pub bin_sec: f64,
    pub peaks: Vec<f32>,
    pub vocals: Option<Box<WaveformPayload>>,
}

fn read_ffmpeg_from_env_file(env_file: &Path) -> Option<String> {
    let content = fs::read_to_string(env_file).ok()?;
    for line in content.lines() {
        let t = line.trim();
        if let Some(rest) = t.strip_prefix("EVERYRIC_AUDIO_FFMPEG_PATH=") {
            let clean = rest.trim().trim_matches('"').trim_matches('\'');
            if !clean.is_empty() && Path::new(clean).is_file() {
                return Some(clean.to_string());
            }
        }
    }
    None
}

pub fn find_ffmpeg() -> String {
    if let Ok(val) = std::env::var("EVERYRIC_AUDIO_FFMPEG_PATH") {
        let trimmed = val.trim();
        if !trimmed.is_empty() && Path::new(trimmed).is_file() {
            return trimmed.to_string();
        }
    }
    if let Ok(env_override) = std::env::var("ALLEGRO_SYNC_ENV") {
        if let Some(found) = read_ffmpeg_from_env_file(Path::new(env_override.trim())) {
            return found;
        }
    }
    if let Ok(cwd) = std::env::current_dir() {
        for ancestor in [cwd.as_path(), cwd.parent().unwrap_or(&cwd)] {
            if let Some(found) = read_ffmpeg_from_env_file(&ancestor.join(".env")) {
                return found;
            }
        }
    }
    #[cfg(windows)]
    if let Some(found) = read_ffmpeg_from_env_file(Path::new(r"D:\视频\pjsk-lyric-sync\.env")) {
        return found;
    }
    "ffmpeg".to_string()
}

fn is_pcm16_wav(path: &Path) -> bool {
    let Ok(data) = fs::read(path) else {
        return false;
    };
    parse_pcm16_wav_info(&data).is_some()
}

struct WavInfo {
    sample_rate: u32,
    channels: u16,
    data_offset: usize,
    data_len: usize,
}

fn parse_pcm16_wav_info(bytes: &[u8]) -> Option<WavInfo> {
    if bytes.len() < 44 || &bytes[0..4] != b"RIFF" || &bytes[8..12] != b"WAVE" {
        return None;
    }
    let mut pos = 12;
    let mut audio_format: Option<u16> = None;
    let mut channels: Option<u16> = None;
    let mut sample_rate: Option<u32> = None;
    let mut bits_per_sample: Option<u16> = None;
    let mut data_chunk: Option<(usize, usize)> = None;

    while pos + 8 <= bytes.len() {
        let chunk_id = &bytes[pos..pos + 4];
        let chunk_size = u32::from_le_bytes(bytes[pos + 4..pos + 8].try_into().ok()?) as usize;
        let payload_start = pos + 8;
        let payload_end = payload_start.saturating_add(chunk_size).min(bytes.len());

        if chunk_id == b"fmt " && payload_end - payload_start >= 16 {
            let fmt = &bytes[payload_start..payload_end];
            audio_format = Some(u16::from_le_bytes([fmt[0], fmt[1]]));
            channels = Some(u16::from_le_bytes([fmt[2], fmt[3]]));
            sample_rate = Some(u32::from_le_bytes([fmt[4], fmt[5], fmt[6], fmt[7]]));
            bits_per_sample = Some(u16::from_le_bytes([fmt[14], fmt[15]]));
        } else if chunk_id == b"data" {
            data_chunk = Some((payload_start, payload_end - payload_start));
        }
        // Chunks are word-aligned
        let padded = chunk_size + (chunk_size & 1);
        pos = payload_start.saturating_add(padded);
    }

    if audio_format != Some(1) || bits_per_sample != Some(16) {
        return None;
    }
    let (data_offset, data_len) = data_chunk?;
    let sr = sample_rate?;
    let ch = channels?;
    if sr == 0 || ch == 0 || data_len == 0 {
        return None;
    }
    Some(WavInfo {
        sample_rate: sr,
        channels: ch,
        data_offset,
        data_len,
    })
}

fn preview_cache_wav_path(source: &Path, cache_dir: &Path) -> PathBuf {
    let norm = source.to_string_lossy().to_lowercase();
    let (size, mtime_ns) = match fs::metadata(source) {
        Ok(m) => {
            let mt = m
                .modified()
                .ok()
                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                .map(|d| d.as_nanos())
                .unwrap_or(0);
            (m.len(), mt)
        }
        Err(_) => (0, 0),
    };
    let mut hasher = Sha256::new();
    hasher.update(format!("{norm}|{size}|{mtime_ns}").as_bytes());
    let hex: String = hasher.finalize().iter().take(8).map(|b| format!("{b:02x}")).collect();
    let stem = source
        .file_stem()
        .and_then(|s| s.to_str())
        .filter(|s| !s.is_empty())
        .unwrap_or("audio");
    let safe_stem: String = stem
        .chars()
        .map(|c| if c.is_control() || matches!(c, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*') { '_' } else { c })
        .take(40)
        .collect();
    cache_dir.join("audio-preview").join(format!("{safe_stem}.{hex}.wav"))
}

pub fn compute_waveform_peaks(wav_path: &Path, bin_sec: f64) -> Result<WaveformPayload, String> {
    let bytes = fs::read(wav_path).map_err(|e| format!("读取缓存音频失败: {e}"))?;
    let info = parse_pcm16_wav_info(&bytes)
        .ok_or_else(|| "音频不是有效的 16-bit PCM WAV".to_string())?;

    let frame_bytes = (info.channels as usize) * 2;
    let total_frames = info.data_len / frame_bytes;
    let duration = total_frames as f64 / info.sample_rate as f64;
    let frames_per_bin = ((info.sample_rate as f64) * bin_sec).round().max(1.0) as usize;
    let bin_count = (total_frames + frames_per_bin - 1) / frames_per_bin;
    let mut peaks = Vec::with_capacity(bin_count);

    let pcm = &bytes[info.data_offset..info.data_offset + total_frames * frame_bytes];
    let ch = info.channels as usize;

    for bin_idx in 0..bin_count {
        let start_frame = bin_idx * frames_per_bin;
        let end_frame = ((bin_idx + 1) * frames_per_bin).min(total_frames);
        let mut max_abs: i32 = 0;
        for f in start_frame..end_frame {
            let base = f * frame_bytes;
            let mut sum: i32 = 0;
            for c in 0..ch {
                let off = base + c * 2;
                let s = i16::from_le_bytes([pcm[off], pcm[off + 1]]) as i32;
                sum += s;
            }
            let mono_abs = (sum / ch as i32).abs();
            if mono_abs > max_abs {
                max_abs = mono_abs;
            }
        }
        peaks.push((max_abs as f32 / 32768.0).min(1.0));
    }

    Ok(WaveformPayload {
        wav_path: wav_path.to_string_lossy().into_owned(),
        duration,
        bin_sec,
        peaks,
        vocals: None,
    })
}

fn vocal_path(source: &Path, cache: &Path) -> PathBuf {
    preview_cache_wav_path(source, &cache.join("vocals-v1"))
}

pub fn cache_vocals(source: &Path, preview: &Path, cache: &Path) -> std::io::Result<()> {
    let path = vocal_path(source, cache);
    let dir = path.parent().unwrap();
    fs::create_dir_all(dir)?;
    let mut tmp = NamedTempFile::new_in(dir)?;
    std::io::copy(&mut fs::File::open(preview)?, &mut tmp)?;
    tmp.persist(&path)?;
    let mut files = Vec::new();
    for entry in fs::read_dir(dir)?.flatten() {
        if entry.path() != path && entry.path().extension().is_some_and(|ext| ext == "wav") {
            if let Ok(meta) = entry.metadata() {
                files.push((meta.modified().unwrap_or(UNIX_EPOCH), entry.path()));
            }
        }
    }
    files.sort_unstable();
    let expired = files.len().saturating_sub(19);
    for (_, old) in files.into_iter().take(expired) {
        let _ = fs::remove_file(old);
    }
    Ok(())
}

pub fn prepare_preview_audio(media_path: &str, cache_dir: &Path, ffmpeg: &str) -> Result<WaveformPayload, String> {
    let mut mix = prepare_mix(media_path, cache_dir, ffmpeg)?;
    let path = vocal_path(&resolve_clean_path(media_path), cache_dir);
    if path.is_file() {
        mix.vocals = compute_waveform_peaks(&path, mix.bin_sec)
            .ok()
            .filter(|track| (track.duration - mix.duration).abs() < 0.1)
            .map(Box::new);
    }
    Ok(mix)
}

fn prepare_mix(media_path: &str, cache_dir: &Path, ffmpeg: &str) -> Result<WaveformPayload, String> {
    let source = resolve_clean_path(media_path);
    if !source.is_file() {
        return Err(format!("找不到音频或视频文件: {}", source.display()));
    }

    let bin_sec = 0.01;
    if source
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|ext| ext.eq_ignore_ascii_case("wav"))
        && is_pcm16_wav(&source)
    {
        return compute_waveform_peaks(&source, bin_sec);
    }

    let cached = preview_cache_wav_path(&source, cache_dir);
    if cached.is_file()
        && fs::metadata(&cached).map(|m| m.len() > 44).unwrap_or(false)
        && is_pcm16_wav(&cached)
    {
        return compute_waveform_peaks(&cached, bin_sec);
    }

    let parent = cached.parent().ok_or_else(|| "缓存目录无效".to_string())?;
    fs::create_dir_all(parent).map_err(|e| format!("创建波形缓存目录失败: {e}"))?;

    let tmp_file =
        NamedTempFile::new_in(parent).map_err(|e| format!("创建临时音频文件失败: {e}"))?;
    let tmp_path = tmp_file.into_temp_path();
    let tmp_str = tmp_path.to_string_lossy().into_owned();

    let mut cmd = Command::new(ffmpeg);
    cmd.args([
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        "-i",
        &source.to_string_lossy(),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "24000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        &tmp_str,
    ]);
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let output = cmd.output().map_err(|e| {
        format!("无法调用 ffmpeg 抽取试听音频（请检查环境变量或 PATH）: {e}")
    })?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("抽取预览音频失败: {}", stderr.trim()));
    }

    tmp_path
        .persist(&cached)
        .map_err(|e| format!("保存波形缓存失败: {}", e.error))?;

    compute_waveform_peaks(&cached, bin_sec)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preview_transcodes_mkv_and_reuses_cached_wav() {
        let tmp = tempfile::tempdir().unwrap();
        let source = tmp.path().join("试听.mkv");
        let ffmpeg = find_ffmpeg();
        assert!(Command::new(&ffmpeg)
            .args(["-v", "error", "-f", "lavfi", "-i", "sine=duration=0.2", "-c:a", "pcm_s16le"])
            .arg(&source)
            .status().unwrap().success());
        let media = source.to_str().unwrap();
        let preview = prepare_preview_audio(media, tmp.path(), &ffmpeg).unwrap();
        assert!(preview.peaks.iter().any(|&peak| peak > 0.0));
        let wav = fs::read(&preview.wav_path).unwrap();
        let info = parse_pcm16_wav_info(&wav).unwrap();
        assert_eq!((info.sample_rate, info.channels), (24000, 1));
        let cached = prepare_preview_audio(media, tmp.path(), "missing-ffmpeg").unwrap();
        assert_eq!(cached.peaks, preview.peaks);
    }

    #[test]
    fn vocal_cache_tracks_media_and_limits_history() {
        let tmp = tempfile::tempdir().unwrap();
        let cache = tmp.path();
        let source = cache.join("song.wav");
        let wav = b"RIFF&\0\0\0WAVEfmt \x10\0\0\0\x01\0\x01\0\x80>\0\0\0}\0\0\x02\0\x10\0data\x02\0\0\0\0@";
        fs::write(&source, wav).unwrap();
        let media = source.to_str().unwrap();
        assert!(prepare_preview_audio(media, cache, "ffmpeg").unwrap().vocals.is_none());
        cache_vocals(&resolve_clean_path(media), &source, cache).unwrap();
        let track = prepare_preview_audio(media, cache, "ffmpeg").unwrap().vocals.unwrap();
        assert_eq!(track.peaks, vec![0.5]);
        fs::write(&source, [wav.as_slice(), &[0, 0]].concat()).unwrap();
        assert!(prepare_preview_audio(media, cache, "ffmpeg").unwrap().vocals.is_none());
        for n in 0..22 {
            cache_vocals(&cache.join(format!("song{n}.wav")), &source, cache).unwrap();
        }
        let dir = vocal_path(&source, cache);
        assert_eq!(fs::read_dir(dir.parent().unwrap()).unwrap().count(), 20);
    }
}
