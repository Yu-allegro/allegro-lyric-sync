# Allegro Lyric Sync

本地日文歌词声学对齐与四轨精调工作台 — 从原始音视频直接产出可进剪辑软件的成品字幕。

`by Y.M.Z` ([Yu-allegro](https://github.com/Yu-allegro)) · Based on [Everyric2](https://github.com/onpe5679/Everyric2) · `Apache-2.0`

```text
输入   mp4 / mkv / wav / m4a + 日文歌词（可选独立罗马音 / 中文 / 英文 .txt）
管线   人声分离 → 强制对齐 → 两遍细化 → 波形精调与空隙填充
输出   SRT / ASS / K-ASS (\kf) / LRC / JSON · 四轨自由组合
```

不内置机器翻译，只解决时间轴精度与站内精调；译文与实际演唱读音交由独立 `.txt` 与手工校对。

---

## 能力

- **深度对齐管线**：`bs-polarformer-fp16` 人声分离 → OWSM CTC v4 锚点 → omniASR 两遍音节细化；默认启用 `Qwen3-ForcedAligner-0.6B` 低置信兜底，可选纯 NumPy 字级声谱吸附（`--spectral-snap`）。
- **站内精调与空隙填充**：波形与字幕轨可视化拖动、Windows 毫秒级试听、`±50ms` 微调与整体偏移；支持列表多选或轨道框选多句，一键填充句间空隙（剪映同款），同时提供整曲阈值填补与 `Ctrl+Z` / `Ctrl+Y` 撤销重做。
- **四轨与多格式输出**：`日 / 罗 / 中 / 英` 自由裁剪与排序，手工罗马音优先覆盖自动读音；支持 `SRT`、`ASS`、`K-ASS`（`\kf` 走字）、`LRC`、`JSON`。
- **工程复用**：保存为 `.lyric.json`（兼容 `.pjsk.json`）；二次调轴、改译文或切换格式直接免推理重新导出。
- **资源隔离**：每次推理运行在独立子进程，结束即归还显存；支持两段式安全停止与 24kHz 音轨指纹缓存。

---

## 安装与环境

要求：`Python 3.10+` · `ffmpeg`（`PATH` 或 `.env` 中 `EVERYRIC_AUDIO_FFMPEG_PATH`）· 推荐 NVIDIA CUDA GPU（`torchaudio` 锁定 `<2.9`）。

```bash
git clone https://github.com/Yu-allegro/allegro-lyric-sync.git
cd allegro-lyric-sync
pip install -e .
```

复制 `.env.example` 为 `.env`，指向本地模型目录（已安装 Everyric2 可直接复用原有资产）：

```ini
HF_HOME=/path/to/models/huggingface
TORCH_HOME=/path/to/models/torch
EVERYRIC_AUDIO_SEPARATOR_MODEL_DIR=/path/to/models/separator
EVERYRIC_MELODY_RMVPE_MODEL_PATH=/path/to/models/rmvpe/rmvpe.pt
EVERYRIC_ALIGNMENT_OWSM_PYTHON_PATH=/path/to/.venv-owsm/Scripts/python.exe
```

| 模型资产 | 大致体积 | 缺失影响 |
|---|---|---|
| `omniASR-CTC-300M` | ~1.2 GB | 快速路径与两遍细化不可用 |
| `OWSM CTC v4 1B` + 隔离环境 | ~12.2 GB | 深栈不可用 |
| `bs-polarformer-fp16` | ~98 MB | 深栈不可用 |
| `Qwen3-ForcedAligner-0.6B`（可选） | ~1.7 GB | 跳过低置信兜底（需 `qwen-asr`） |
| `RMVPE`（可选） | ~173 MB | 自动回落 FCPE |

环境自检：

```bash
python -m allegro_lyric_sync.cli doctor
```

---

## 使用

**新版桌面工作台（Tauri 2 + Vue 3，支持免推理毫秒级调轴、内置源码打包与 OTA 自动更新）**：

```bash
cd desktop
pnpm install
pnpm tauri dev
# 打包带签名的 Windows 安装包（需 Rust / Node / pnpm）
pnpm tauri build --bundles nsis
```

**经典 Tkinter 桌面工作台**：

```bash
python -m allegro_lyric_sync.gui
```

可选打包约 10 MB 的 Windows 轻量启动器（`allegro-lyric-sync.exe`，同级放 `python-path.txt` 第一行写解释器路径即可迁移使用）：

```bash
python tools/build_exe.py
```

**命令行**：

```bash
# 完整深栈 + 独立轨道，输出 SRT / ASS / K-ASS
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --romaji romaji.txt --zh zh.txt --depth heavy -f srt,ass,kass -o out

# 开启字级声谱吸附并关闭 Qwen3 兜底
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --spectral-snap --no-qwen-rescue -f kass,json -o out

# 已有对齐 JSON 时直接换轨或换格式重导出（不重新推理）
python -m allegro_lyric_sync.cli inspect out/song.json -f srt,ass --tracks 日中
```

**工作台常用快捷键**：`Space` 试听本句 · `[` / `]` 对齐开始/结束到播放指针 · `Shift` / `Ctrl` / `Ctrl+A` 或轨道框选多句后一键「填充选中空隙」 · `Ctrl+Z` / `Ctrl+Y` 撤销重做 · `Ctrl+S` 保存工程 · `Ctrl+O` 打开工程 · `Ctrl+Enter` 开始打轴或重导出 · `Esc` 停止。

---

## 实测精度与边界

同曲在 `heavy` 路线上与人工轴盲测对照：

```text
                      |引擎 − 人工| 中位    命中 ±0.15 秒
allegro-lyric-sync          0.060 秒          21 / 29 行
Everyric2 原版              0.060 秒          21 / 29 行
```

- Vocaloid / 合成音歌曲在 `fast` 路径下偶现虚高置信度，成品建议直接使用 `完整（heavy）`。
- 歌词需与实际演唱顺序一致；多声部同时唱不同词的段落仍建议在工作台内结合波形微调。

---

## 文档、测试与协议

- 详细文档：[工程与调轴工作流](docs/project-workflow.md) · [内存优化说明](docs/memory-optimization.md)
- 运行单元测试（无需 GPU / 模型）：`pytest -m "not slow"`
- 开源协议与致谢：本项目基于 [Everyric2](https://github.com/onpe5679/Everyric2)（Apache-2.0）重构；Windows 拖放内置 [TkinterDnD2](https://github.com/Eliav2/tkinterdnd2)（MIT，见 `allegro_lyric_sync/_vendor/tkinterdnd2/LICENSE`）；CMUdict 与各预训练声学模型各自遵循其上游独立协议。

### 日文歌曲的本地 MMS 校准

权重来自 [NextFire MMS Karaoke](https://huggingface.co/NextFire/mms-300m-ForcedAligner-karaoke-ja-Latn)（CC BY-NC-SA 4.0）。仅用于本地非商业场景，程序不下载或分发权重。需要 CUDA 和额外显存。

在项目根目录或桌面版指定的环境文件旁创建 `.models/mms-karaoke/`，放入 `config.json`、`vocab.json` 和 `model.safetensors`。也可以用环境变量指定其他目录。设置 `ALLEGRO_MMS_MODEL_DIR=off` 可关闭。显式指定的路径优先，无效时不再查找其他目录。

```powershell
$env:ALLEGRO_MMS_MODEL_DIR = 'D:\models\mms-karaoke'
python -m allegro_lyric_sync.cli run song.mp4 lyrics.txt -f json,srt
Remove-Item Env:ALLEGRO_MMS_MODEL_DIR
```

检测到完整权重、语言为 `ja` 且歌词含日文假名时，自动模式直接进入完整流程。显式选择 `fast` 会跳过 MMS。纯汉字、纯拉丁字母歌词和未安装权重的环境沿用原有路由。

程序在 Qwen 之后、声谱吸附之前结合分离人声、罗马音和 OWSM 锚点选择行首。遇到部分汉字多读音时，只有备选读音及后续音与声学输出匹配才调整起点，不改写用户文本。句尾参考末音并受下一行限制。逐字时间通常按比例映射，严重错位或时长塌缩时尝试按 MMS 音拍重新投影，必要时插值。整行按字数插值会标记 `mms_interpolated`，请人工复核。

检查 JSON 的 `meta.routing.mms_karaoke`。成功为 `applied`，加载或对齐失败为 `fallback`，保留原时间轴。未进入 MMS 时该字段缺省。长曲、叠唱和特殊读音仍可能需要手动校对。
