# AGENTS.md — Allegro Lyric Sync

## Goal

Align Japanese lyrics locally on Windows. Preserve four-track SRT/ASS/LRC/JSON export and editable `.lyric.json` projects.

## Layout and commands

Consult the relevant guide for each task. Python paths below are relative to `allegro_lyric_sync/`.

- [README](README.md) covers setup, models, CLI (`doctor`, `run`, `inspect`), Tkinter (`gui.py`, `ui_theme.py`, `ui_widgets.py`, `dragdrop.py`) and Tauri (repo `desktop/`).
- `audio/` handles separation (bs-polarformer-fp16), VAD and chunking. `melody/` extracts RMVPE/FCPE pitch. `text/` handles Japanese, English and Chinese readings and G2P, including BSD CMU data.
- `alignment/` uses OWSM CTC v4 1B anchors and two-pass omniASR-CTC-300M refinement.
- [Project workflow](docs/project-workflow.md) covers schema, atomic saves and re-export in `project.py`, `project_actions.py`, `project_view.py`, `caption_out.py`, `lyric_tracks.py` and `text_io.py`.
- [Memory](docs/memory-optimization.md) covers one-shot workers, two-stage stop and CUDA/RAM cleanup in `pipeline.py`, `job_process.py` and `memory.py`.
- [Desktop design](desktop/DESIGN.md) covers the Allegro Studio Glass visual rules, Fluent 2 + IBM Carbon spacing/density tokens (`desktop/src/styles/tokens.css`), and timeline vertical space budgets.

Pre-approved PowerShell commands from the repo root on this machine. Replace the lint placeholder with changed Python paths only.

```powershell
$py = 'D:\Everyric2-master\.venv\Scripts\python.exe'
& $py -m pytest -m "not slow"
& $py -m ruff check <changed-python-files>
& $py -m allegro_lyric_sync.cli doctor
& $py tools/profile_memory.py
```

For Tauri, run `pnpm test`, `pnpm tauri dev` or `pnpm tauri build --bundles nsis` from `desktop/`. For desktop UI edits, follow `.agents/skills/desktop-ui-review/SKILL.md` and run `node desktop/scripts/ui-review-capture.mjs --view edit` from the repo root.

## Constraints

- Preserve Everyric2 parity in `alignment/`. Regression-check changes there.
- Keep `project.py` and inference-free re-export free of both `torch` and GUI imports.
- Never edit `_vendor/`, `.env`, external model directories or `.venv-owsm`.
- Keep `torchaudio<2.9` in `pyproject.toml` for `torchaudio.functional.forced_align`.
- Never invent accuracy, timing or memory measurements. No pushes or destructive Git commands without an explicit user request.
- If blocked, change approach within scope and sandbox permissions. Finish independent work, report remaining blockers and ask before changing the deliverable.

## Done when

- Fast tests pass and Ruff reports zero errors on changed Python files. Reserve `slow` in `tests/` for real models or long regressions.
- For desktop UI changes, pass `pnpm --dir desktop test` and `pnpm --dir desktop exec vue-tsc --noEmit`, and review screenshots across 1024×700, 1280×800 and 1440×900 in both Liquid Glass and 轻量渲染 (`perf-mode`) with zero horizontal overflow.
- For memory or subprocess lifecycle changes, run the profiler above.
- Cite each changed file and symbol with repo-relative paths and 1-based lines.
- For `/swarm`, send `@verifier [done]` in at most 15 lines with paths, commands run and observed pass counts.
