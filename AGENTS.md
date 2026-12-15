# AGENTS.md — Allegro Lyric Sync (`allegro-lyric-sync`)

## Project Overview

Local Windows desktop workbench (`tkinter`) and CLI (`doctor` / `run` / `inspect`) for Japanese lyric forced alignment.
Core pipeline: vocal separation (`bs-polarformer-fp16`) → OWSM CTC v4 1B anchor alignment → omniASR-CTC-300M 2-pass refinement → 4-track `SRT`/`ASS`/`LRC`/`JSON` export and `.lyric.json` project workflow.

Read before non-trivial changes:
- `README.md` — CLI/GUI entry points, environment variables, model assets, and known boundaries.
- `docs/project-workflow.md` — `.lyric.json` schema, atomic save/export, and no-inference re-export behavior.
- `docs/memory-optimization.md` — one-shot subprocess isolation, stage-wise cleanup, and memory benchmarks.

## Pre-Approved Commands

Run in the repo root (`d:\视频\pjsk-lyric-sync`) using the project's Python environment (on this machine: `D:\Everyric2-master\.venv\Scripts\python.exe`):
- Fast unit & contract tests: `D:\Everyric2-master\.venv\Scripts\python.exe -m pytest -m "not slow"`
- Lint (changed Python files only; repo-wide `ruff check .` has 64 pre-existing findings in `_vendor/`, `alignment/`, and `tools/`): `D:\Everyric2-master\.venv\Scripts\python.exe -m ruff check <changed-python-files>`
- Environment & model self-check: `D:\Everyric2-master\.venv\Scripts\python.exe -m allegro_lyric_sync.cli doctor`
- Memory profiling (when touching memory or subprocess lifecycle): `D:\Everyric2-master\.venv\Scripts\python.exe tools/profile_memory.py`

## Ownership & Protected Paths

| Path | Scope / Rules |
|---|---|
| `allegro_lyric_sync/alignment/` | **Protected core**: forced alignment & refinement algorithms. Preserve parity with Everyric2; do not make casual edits without regression checks. |
| `allegro_lyric_sync/_vendor/` | **Read-only**: vendored `tkinterdnd2` binaries/wrappers. Never edit. |
| `allegro_lyric_sync/audio/`, `allegro_lyric_sync/melody/` | Audio loading, vocal separation (`bs-polarformer-fp16`), VAD, chunking, RMVPE/FCPE pitch extraction. |
| `allegro_lyric_sync/text/` | Japanese/English/Chinese reading & G2P (includes BSD CMU dictionary under `text/data/cmudict/`). |
| `allegro_lyric_sync/pipeline.py`, `allegro_lyric_sync/job_process.py`, `allegro_lyric_sync/memory.py` | Pipeline orchestration, one-shot subprocess isolation, CUDA/RAM cleanup, and two-stage stop. |
| `allegro_lyric_sync/project.py`, `allegro_lyric_sync/project_actions.py`, `allegro_lyric_sync/project_view.py`, `allegro_lyric_sync/caption_out.py`, `allegro_lyric_sync/lyric_tracks.py`, `allegro_lyric_sync/text_io.py` | `.lyric.json` project model, atomic export, 4-track subtitle formatting. **Invariant**: `project.py` and the no-inference re-export path must NOT import `torch` or GUI modules. |
| `allegro_lyric_sync/gui.py`, `allegro_lyric_sync/ui_theme.py`, `allegro_lyric_sync/ui_widgets.py`, `allegro_lyric_sync/dragdrop.py` | Standard-library `tkinter` desktop UI. |
| `tests/` | `pytest` test suite (`slow` marker reserved for real-model/long regression tests). |

## Done Means

1. `pytest -m "not slow"` passes and `ruff check <changed-python-files>` reports 0 errors on all modified Python files.
2. Every changed file and symbol is cited with repo-relative paths and 1-based line numbers.
3. In `/swarm` hand-offs, send `@verifier [done]` in at most 15 lines covering changed paths, verification commands run, and observed pass counts.

## Never

- Never edit `.env` or modify external 17 GB model directories / `.venv-owsm`.
- Never bump `torchaudio` to `>=2.9` in `pyproject.toml` (2.9 removes `torchaudio.functional.forced_align`).
- Never modify `allegro_lyric_sync/_vendor/`.
- Never import `torch` in `allegro_lyric_sync/project.py` or the no-inference re-export path.
- Never fabricate alignment accuracy, timing, or memory numbers.
- Never run `git push` or destructive git commands unless explicitly requested by the user.
