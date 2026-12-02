# Allegro Lyric Sync (`allegro-lyric-sync`)

> by **Y.M.Z** ([Yu-allegro](https://github.com/Yu-allegro))

把本地视频/音频和日文歌词，对齐为可直接用于剪辑和汉化排轴的**四轨字幕工作台**（日文原文 / 罗马音 / 中文 / 英文）。

```text
输入：mp4 / mkv / wav / m4a ... + 日文歌词（一行一句，可选手工罗马音 / 中文 / 英文）
输出：SRT / ASS / LRC / JSON —— 支持四轨任意组合与顺序
用途：日系歌曲歌词视频、汉化组日轴、翻唱 / Vocaloid / 音游曲歌词排轴
```

本项目基于 [Everyric2](https://github.com/onpe5679/Everyric2) 的对齐算法核心重构：保留强制对齐、人声分离、两遍音节细化与读音推导链路，剥离了浏览器扩展、Web 服务与在线翻译，专注打造轻量的**本地桌面工作台 + 命令行工具**。

> **为什么不内置机器翻译？** 汉化组和歌词视频的译文需要人工润色与校对，机翻产物难以直接用于成片。本项目只负责「哪一句在什么时刻」，中文、英文及手工罗马音均支持以独立 `.txt` 导入并在工作台内逐行微调。

---

## 核心特性

- **四轨字幕输出**：支持 `SRT`、`ASS`、`K-ASS`（带 `\kf` 逐字卡拉 OK 走字标签，可直接进 Aegisub）、`LRC`、`JSON`，可通过 `--tracks`（如 `日罗中英`、`日中`、`罗中`）自由裁剪轨道与排列顺序。
- **低置信自动兜底与声谱微调**：默认启用 **Qwen3-ForcedAligner-0.6B**，在主流程结束后自动接管低置信行或 2-pass 回退行；另提供可选的纯 NumPy **字级声谱吸附**（`--spectral-snap` / GUI 复选框），按人声频段能量谷与频谱突变收紧逐字边界。
- **独立手工轨道覆盖**：除日文原文（必填、用于声学对齐）外，手工罗马音、中文、英文各占一个 `.txt`，按行号一一对应；手工罗马音优先于自动读音推导，适合连读、变音或 Vocaloid 实际演唱读音。
- **工程化与免重跑导出**：支持保存为 `.lyric.json`（兼容旧版 `.pjsk.json`）工程文件。在「逐行核对」页双击任意行即可编辑中文、英文与罗马音；修改译文、轨道或输出格式后点「重新导出」，**直接复用已有时间轴，无需重新加载模型**。
- **独立子进程与显存隔离**：GUI 每次打轴都在一次性子进程中执行，任务完成、失败或取消后进程退出，CUDA 上下文与模型内存立即归还操作系统；人声分离与对齐分阶段释放模型。
- **两段式停止与音频缓存**：运行中点击「停止」可等待当前步骤安全结束，再次点击「立即强制中止」可立即终止推理子进程树；视频抽取的 24kHz WAV 按文件指纹短时缓存，同一首歌反复调试无需重复转码。
- **Windows 原生拖放与轻量启动器**：支持将视频、各语言 `.txt` 及输出目录直接拖入对应输入框；提供独立打包脚本生成约 10 MB 的单文件 Windows 启动器 `allegro-lyric-sync.exe`。

---

## 环境要求与安装

- **Python**：3.10+
- **系统依赖**：`ffmpeg`（放入系统 `PATH`，或在 `.env` 中通过 `EVERYRIC_AUDIO_FFMPEG_PATH` 指定）
- **硬件建议**：推荐配备 NVIDIA CUDA GPU（用于人声分离与深度对齐）

### 1. 安装项目依赖

```bash
git clone https://github.com/Yu-allegro/allegro-lyric-sync.git
cd allegro-lyric-sync
pip install -e .
```

> **注意**：`torchaudio` 需锁定 `<2.9`（项目强制对齐依赖 `torchaudio.functional.forced_align`），已在 `pyproject.toml` 中声明。

### 2. 配置模型与 `.env`

将仓库根目录的 `.env.example` 复制为 `.env`，填入本地模型与 OWSM 隔离环境路径（如果你本机已安装过 Everyric2，直接指向原有模型目录即可，无需重复下载）：

```ini
HF_HOME=/path/to/models/huggingface
TORCH_HOME=/path/to/models/torch
EVERYRIC_AUDIO_SEPARATOR_MODEL_DIR=/path/to/models/separator
EVERYRIC_MELODY_RMVPE_MODEL_PATH=/path/to/models/rmvpe/rmvpe.pt
EVERYRIC_ALIGNMENT_OWSM_PYTHON_PATH=/path/to/.venv-owsm/Scripts/python.exe
```

所需模型资产说明：

| 资产 | 大致体积 | 缺失影响 |
|---|---|---|
| omniASR-CTC-300M（HF 缓存） | ~1.2 GB | 快速路径与两遍细化不可用 |
| OWSM CTC v4 1B（HF 缓存） | ~3.9 GB | 深栈不可用 |
| bs-polarformer-fp16 分离器 | ~98 MB | 深栈不可用 |
| Qwen3-ForcedAligner-0.6B（可选，`.models/` 或 HF 缓存） | ~1.7 GB | 跳过低置信行自动兜底（需同时安装 `qwen-asr`） |
| RMVPE 权重（可选） | ~173 MB | 自动回落 FCPE，音高标注略逊 |
| OWSM 隔离 Python 环境 | ~8.3 GB | OWSM 深栈无法运行 |

配置完成后，可运行自检命令确认环境就绪：

```bash
python -m allegro_lyric_sync.cli doctor
```

---

## 快速开始

### 方式一：图形界面（推荐）

直接启动工作台：

```bash
python -m allegro_lyric_sync.gui
```

如果需要在 Windows 上**双击直接打开**，可先构建约 10 MB 的轻量启动器（只打包启动器本身，不把十几 GB 依赖打进 exe）：

```bash
python tools/build_exe.py
```

构建后会在根目录生成 `allegro-lyric-sync.exe`。若将它放到其他环境使用，只需在 exe 同级目录新建 `python-path.txt`，第一行写入可用的 `python.exe` 完整路径即可，无需重新打包。

**使用流程**：
1. 选择或拖入视频/音频文件（mp4 / mkv / mov / wav / m4a 等）和日文歌词 `.txt`
2. 按需导入手工罗马音、中文、英文 `.txt`（一行对应一句）
3. 选择字幕轨道（默认 `日罗中英`）、对齐深度和输出格式，在「逐行核对」页确认文本后点击「开始打轴」
4. 完成后可在工作台内筛选低置信行、双击微调译文/罗马音，并保存为 `.lyric.json` 随时重新导出

### 方式二：命令行

```bash
# 仅输出日文 + 自动罗马音（适合先看轴）
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --tracks 日罗

# 完整深栈 + 独立手工轨道，输出 SRT、ASS 与 K-ASS（走字卡拉 OK）
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --romaji romaji.txt --zh zh.txt --en en.txt --depth heavy -f srt,ass,kass -o out

# 开启实验性字级声谱吸附（需要更贴合起音的走字轴时）
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --depth heavy --spectral-snap -f kass,json -o out

# 关闭 Qwen3 低置信行自动兜底
python -m allegro_lyric_sync.cli run "song.mp4" lyrics.txt --no-qwen-rescue -f srt,ass

# 已有对齐结果 JSON 时，直接切换轨道或格式重新导出（不重新对齐）
python -m allegro_lyric_sync.cli inspect out/song.json -f srt,ass,kass,lrc --tracks 日中
```

> 命令行同时保留 `-t/--translation`（支持 `原文|中文|英文` 或 CSV/TSV）以兼容旧脚本；新项目推荐使用 `--romaji` / `--zh` / `--en` 独立轨道。

---

## 输入格式、轨道与对齐深度

### 歌词与手工轨道

所有纯文本 `.txt` 均支持 **UTF-8 / CP932 / GBK** 编码，按「一行一句」顺序对应（多一段或少一段会导致后续歌词整体错位）。上传任意可选轨道后，程序会在开始前校验有效行数是否与日文歌词完全一致。

```text
# lyrics.txt（日文歌词，必填）
百三十五番目のステージに
立っていた。僕は、今。

# romaji.txt（手工罗马音，可选）
hyaku sanjuu go banme no suteeji ni
tatte ita. boku wa, ima.

# zh.txt（中文字幕，可选）
在第一百三十五个舞台之上
此刻的我，就立于此处。
```

### 字幕轨道标识（`--tracks`）

| 标识 | 含义 |
|---|---|
| `日` / `ja` | 日文原文 |
| `罗` / `romaji` | 罗马音（优先手工轨道，否则自动推导） |
| `中` / `zh` | 中文 |
| `英` / `en` | 英文 |

### 对齐深度（`--depth`）

| 选项 | 说明 |
|---|---|
| `heavy`（推荐成品使用） | 人声分离（bs-polarformer-fp16）→ OWSM 锚点对齐 → omniASR 两遍音节细化 |
| `fast` | 不分离人声，快速预览用 |
| `auto` | 先跑快速路径，按行置信度中位数 `-11.0` 阈值决定是否升级到深栈 |

> **实测建议**：Vocaloid / 合成音歌曲常出现快速路径置信度达标但实际时间轴质量较差的情况（同曲对比中，`fast` 质量分 `0.0003`、26/29 行低置信；`heavy` 质量分 `0.0405`、6/29 行低置信，且与人工轴中位差仅 `0.060 秒`）。做成品时建议直接选择 **`完整（heavy）`**。

---

## 工程保存与快捷键

- **快捷键**：`Ctrl+S` 保存工程、`Ctrl+O` 打开工程、`Ctrl+Enter` 开始打轴或重新导出、`Esc` 请求停止。逐行编辑弹窗内 `Ctrl+Enter` 应用当前行、`Esc` 放弃修改。
- 详细规则见 [工程与逐行校对说明](docs/project-workflow.md) 与 [内存优化说明](docs/memory-optimization.md)。

---

## 实测精度与已知边界

同一首真歌在同一 `heavy` 路线上与人工轴对照：

```text
                      |引擎 − 人工| 中位    命中 ±0.15 秒
allegro-lyric-sync          0.060 秒          21/29 行
Everyric2 原版              0.060 秒          21/29 行
两者逐行差异                0.000 秒（最大 0.080 秒）
```

**已知算法边界**：
- 歌词必须与实际演唱顺序一致，漏句或多句会导致整体串位。
- 同一句内多人同时唱不同歌词时容易对不准。
- CTC 对齐倾向在尾音起始处截断，本项目通过 VAD 句尾长音延展（`extend_phrase_final_tails`）自动补全发声尾音；如需严格贴合下一句开头的剪辑风格，可结合低置信提示人工微调。

---

## 目录结构

```text
allegro-lyric-sync/
├── allegro_lyric_sync/
│   ├── cli.py                 命令行入口（doctor / run / inspect）
│   ├── gui.py                 桌面工作台主窗口（标准库 tkinter）
│   ├── job_process.py         独立推理子进程与强杀树管理
│   ├── pipeline.py            对齐编排、音轨抽取缓存与阶段释放
│   ├── project.py             .lyric.json 工程模型、指纹校验与原子导出
│   ├── project_actions.py     工程保存/打开/导出/校对交互控制
│   ├── project_view.py        逐行核对表格与行编辑弹窗
│   ├── caption_out.py         SRT / ASS / K-ASS / LRC / JSON 四轨格式化
│   ├── qwen_rescue.py         Qwen3-ForcedAligner 低置信/回退行自动兜底
│   ├── ui_theme.py            主题色彩、字体解析与对比度体系
│   ├── ui_widgets.py          自定义控件（BrandHeader / FieldRow / FormatChip / LogView）
│   ├── env.py                 入口 .env 环境变量加载
│   ├── alignment/             强制对齐引擎、两遍细化与句尾延展
│   ├── audio/                 音频加载、人声分离、VAD、分块与字级声谱吸附（spectral_snap）
│   ├── melody/                音高提取
│   ├── text/                  日/英/韩读音推导与音节切分（含 cmudict）
│   └── config/                路径与 pydantic-settings 配置
├── assets/                    应用图标（allegro-lyric-sync.ico / allegro-lyric-sync.png）
├── docs/                      工作流与内存优化文档
├── examples/                  示例歌词与译文
├── tests/                     单元测试与回归测试
├── tools/                     UI 自检、精度对照与 exe 打包脚本
├── launcher.py                Windows 轻量启动器入口
├── pyproject.toml             项目元数据、依赖与 ruff/pytest 配置
└── .env.example               环境变量配置模板
```

---

## 开发与测试

```bash
# 运行全部单元测试与回归测试（无需 GPU / 模型）
pytest -q

# 界面自动检查（对比度、布局几何、控件状态与消息契约）
python tools/ui/check_gui.py

# 重新打包 Windows 启动器 exe
python tools/build_exe.py
```

---

## 开源协议与致谢

- 作者：**Y.M.Z**（[Yu-allegro](https://github.com/Yu-allegro)）
- 本项目基于 [Everyric2](https://github.com/onpe5679/Everyric2)（Apache-2.0）提取并重构，核心对齐算法与阈值设计归原作者所有。
- Windows 文件拖放内置 [TkinterDnD2](https://github.com/Eliav2/tkinterdnd2) / tkdnd Windows x64 组件（MIT，见 `allegro_lyric_sync/_vendor/tkinterdnd2/LICENSE`）。
- 读音词典（CMUdict）与各类预训练声学模型（MMS wav2vec2 / OWSM / bs-polarformer / RMVPE）各自遵循其上游独立协议，商用前请分别确认。
