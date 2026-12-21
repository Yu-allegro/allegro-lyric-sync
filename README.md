# Allegro Lyric Sync

在 Windows 上为日文歌曲自动打轴。导入音视频和歌词，在波形上试听、调轴，再把日文、罗马音、中文和英文自由组合成字幕。推理在本地完成。

[下载 Windows 桌面版](https://github.com/Yu-allegro/allegro-lyric-sync/releases/latest) · [更新日志](https://github.com/Yu-allegro/allegro-lyric-sync/releases) · [调轴指南](docs/project-workflow.md)

## 从歌词到字幕

1. **准备歌词**　日文原文每行一句，按实际演唱顺序排列，重复的副歌也要写全。罗马音可自动生成或手动覆盖。中英文译文请分别提供行数对应的 `.txt`，程序不自动翻译。
2. **自动打轴**　导入 MP4、MKV、WAV 或 M4A 和歌词，首次使用建议选择自动模式。装好 MMS 后，含假名的日文歌词会直接进入完整流程，校准起唱和逐字时间。
3. **试听微调**　在波形上拖动字幕边缘，或以 50 ms 为单位微调。多选相邻句子可以一键填补空隙。叠唱、特殊读音和长间奏后的第一句值得重点试听。
4. **保存与导出**　自由选择四轨的组合和顺序，导出 SRT、ASS、逐字高亮 ASS（K-ASS）、LRC 或 JSON。保存为 `.lyric.json` 工程后，改译文、调时间或换格式都无需重新推理，也可打开旧版 `.pjsk.json`。

## 首次配置

桌面版支持应用内更新。**本地打轴仍需 Python 3.10+、FFmpeg 和模型文件**，推荐使用 NVIDIA CUDA 显卡。已有 Everyric2 环境可复用解释器和模型。

### 安装环境与模型（Windows x64，v0.3.4 起）

1. 打开「新建打轴 → 模型管理与向导 → 安装环境与下载模型」。已有解释器可选「仅下载模型」。首次安装可选 CPU 快速预览，或为兼容 CUDA 12.8 的 NVIDIA 显卡选择完整环境。显卡驱动需自行准备。
2. 按需勾选资源。完整模式默认选择 omniASR、OWSM 和分离器。MMS 需要单独确认使用条件。选择可信的本地目录，程序会在其下创建 `Allegro-Managed-v1`，保存独立 Python、依赖、FFmpeg、模型和缓存。环境安装需要 Windows 自带的 curl.exe 与 tar.exe。
3. 确认空间后点击「安装并启用」。模型按[固定版本清单](allegro_lyric_sync/model_catalog.json)下载，SHA-256 校验成功后替换目标文件。停止或断网后，重新选择相同位置与资源即可继续下载。环境安装利用 uv 缓存，进度按阶段显示。
4. 安装完成后检查检测结果，点击「使用快速预览」或「使用完整模式」。如需切回原环境，在环境设置中重新选择原 Python，在模型管理中恢复对应路径并保存。不会删除已下载的文件。安装错误可查看安装目录中的 `setup.log`。

发生 CUDA 显存不足时，桌面版和 CLI 会跳过失败的可选增强，保留原时间轴。主流程因显存不足失败时，在独立 CPU 进程中以快速模式重试一次，不运行人声分离、完整校准或音高分析。结果的 `routing.cuda_fallback` 或 `routing.cuda_skipped` 记录降级情况。导出前请试听校对。

### 复用已有环境

打开工作台的环境自检，确认 Python 和 FFmpeg 已识别。自动探测失败时，手动选择 Python 解释器和模型配置文件。可参照 [`.env.example`](.env.example) 创建 `.env`，填入本机路径。FFmpeg 可加入 `PATH` 或通过 `EVERYRIC_AUDIO_FFMPEG_PATH` 指定。

| 使用场景 | 所需模型 | 说明 |
| --- | --- | --- |
| 快速预览 `fast` | omniASR-CTC-300M（约 1.2 GB） | 直接对齐原音频，跳过人声分离和 MMS |
| 完整打轴 `heavy` | 在 omniASR 基础上增加 bs-polarformer-fp16（约 98 MB）和 OWSM CTC v4 1B。自 v0.3.8 起，桌面托管的 NVIDIA 环境共用 Python 依赖，OWSM 转换时需同时容纳原始和 BF16 权重 | 分离人声、定位行首，再做两遍细化。合成歌声建议选此模式 |
| 日文演唱校准 | MMS Karaoke（可选） | 在完整流程中结合人声、罗马音和行首锚点修正时间 |
| 低置信度复核 | Qwen3-ForcedAligner-0.6B（可选，约 1.7 GB） | 需安装 `qwen-asr`，模型不可用时跳过 |
| 旋律分析 | RMVPE（可选，约 173 MB） | 缺失时回退到 FCPE |

### 启用 MMS 校准（可选）

从 [NextFire MMS Karaoke](https://huggingface.co/NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn/tree/2ab2b5f46539ee284703c281f286b01d2410ee12) 手动下载以下文件。桌面版把目录建在所选 `.env` 旁，源码版也可放在项目根目录。模型需要 CUDA 和额外显存，遵循 **CC BY-NC-SA 4.0**，仅限非商业使用。

```text
.models/mms-karaoke/
├── config.json
├── vocab.json
└── model.safetensors
```

语言为 `ja` 且歌词含假名时，自动模式会使用已安装的 MMS。纯汉字、纯拉丁字母歌词或未安装权重时，沿用常规流程。也可设置环境变量 `ALLEGRO_MMS_MODEL_DIR` 指定模型目录，或设为 `off` 关闭。显式路径无效时不会再搜索默认目录。

<details>
<summary>如何确认 MMS 生效？</summary>

查看导出 JSON 中的 `meta.routing.mms_karaoke`。值为 `applied` 表示已校准，`fallback` 表示加载或对齐失败、保留原时间轴，字段缺省表示未进入 MMS。没有可对齐字母的行会保留原时间。标有 `mms_interpolated` 的行使用了整行插值，建议人工复核。

</details>

## 源码与命令行

在 Python 虚拟环境中安装依赖，保留项目对 `torchaudio<2.9` 的限制。按上文配置好模型后运行自检。

```powershell
git clone https://github.com/Yu-allegro/allegro-lyric-sync.git
cd allegro-lyric-sync
python -m pip install -e .
python -m allegro_lyric_sync.cli doctor
```

```powershell
# 完整打轴，导出普通字幕、逐字高亮字幕和可重导出的 JSON
python -m allegro_lyric_sync.cli run song.mp4 lyrics.txt --zh zh.txt --depth heavy -f srt,kass,json -o out

# 从上一步的 JSON 导出日中双语 ASS，无需重新对齐
python -m allegro_lyric_sync.cli inspect out/song.json -f ass --tracks 日中
```

<details>
<summary>开发、测试与打包</summary>

- 经典 Tkinter 工作台运行 `python -m allegro_lyric_sync.gui`。轻量启动器使用 `python tools/build_exe.py` 打包，同目录的 `python-path.txt` 首行填写解释器路径。
- Python 快速测试运行 `python -m pytest -m "not slow"`。另见[内存优化与复测](docs/memory-optimization.md)。
- Tauri 桌面端需要 Rust、Node.js 和 pnpm。在仓库根目录执行以下命令。

```powershell
cd desktop
pnpm install
pnpm test
pnpm tauri dev
# 构建 Windows 安装包
pnpm tauri build --bundles nsis
```

</details>

## 许可与致谢

由 [Y.M.Z](https://github.com/Yu-allegro) 基于 [Everyric2](https://github.com/onpe5679/Everyric2) 开发，采用 [Apache-2.0](LICENSE)。Windows 拖放使用 [TkinterDnD2](allegro_lyric_sync/_vendor/tkinterdnd2/LICENSE)（MIT）。CMUdict 和预训练模型遵循各自的上游许可。

桌面安装包不含模型权重。下表按下载清单锁定的模型卡或来源仓库标注。自行关联的文件请核对实际来源，代码仓库的许可不一定覆盖单独提供的权重。

| 模型与来源 | 上游标注 | 用途与说明 |
|---|---|---|
| [omniASR-CTC-300M](https://huggingface.co/facebook/omniASR-CTC-300M/tree/8e35f0cc28fa6099e0c14d56db85ce0423baa691) | Apache-2.0 | Meta · 所有模式的歌词对齐 |
| [OWSM CTC v4 1B](https://huggingface.co/espnet/owsm_ctc_v4_1B/tree/6075bf3d42e6037d1ef7abd7c5558ade886e6eaa) | CC BY 4.0 | ESPnet · 完整模式的锚点定位，分享时请注明来源 |
| [BS-PolarFormer](https://huggingface.co/hunterhogan/bs_polarformer/tree/57fcf4573ede69b802cce14bf6475267675c44b5) | MIT | 人声分离 · 含 MSST 源码，权重来自 hunterhogan 仓库 |
| [RMVPE](https://huggingface.co/lj1995/VoiceConversionWebUI/tree/e6d0c1a17da07c33557852f9dfa2bd44cc75737d) | MIT | 可选音高分析 · 按 lj1995 权重仓库标注 |
| [Qwen3-ForcedAligner-0.6B](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/c7cbfc2048c462b0d63a45797104fc9db3ad62b7) | Apache-2.0 | Qwen · 可选的低置信行校准 |
| [MMS Karaoke](https://huggingface.co/NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn/tree/2ab2b5f46539ee284703c281f286b01d2410ee12) | CC BY-NC-SA 4.0 | NextFire · 日语歌唱校准，仅限非商业使用，分享改编需相同方式共享 |
| [FCPE](https://github.com/CNChTu/FCPE) | MIT | 备用音高分析，按 torchfcpe 项目标注 |

BS-PolarFormer 的 [配置](https://huggingface.co/bgkb/bs_polarformer/tree/9158719ee2173edd480a735764627526506fe4af) 与 [MSST 源码](https://github.com/ZFTurbo/Music-Source-Separation-Training/tree/e247dfe4abc1f17c69dff719207fe045dc04413a) 均标注 MIT。
