"""Unit tests for ASS \\kf karaoke export (kass) across caption_out, project, and CLI."""
from __future__ import annotations

import json
from pathlib import Path

from allegro_lyric_sync.caption_out import FORMATS, CaptionBlock, to_karaoke_ass
from allegro_lyric_sync.cli import main as cli_main
from allegro_lyric_sync.pipeline import SyncOutcome
from allegro_lyric_sync.project import LyricProject, export_project


def test_to_karaoke_ass_formats_words_gaps_and_static_translation() -> None:
    blocks = [
        CaptionBlock(index=1, start=1.0, end=2.5, ja="あか", romaji="aka", zh="红", en="red"),
    ]
    outcome = SyncOutcome(
        segments=[
            {
                "text": "あか",
                "start": 1.0,
                "end": 2.5,
                "words": [
                    {"word": "あ", "start": 1.20, "end": 1.70},
                    {"word": "か", "start": 1.80, "end": 2.50},
                ],
                "pron_segs": {
                    "romaji": [
                        {"text": "a", "start": 1.20, "end": 1.70},
                        {"text": "ka", "start": 1.80, "end": 2.50},
                    ]
                },
            }
        ],
        depth="heavy",
        engine="owsm",
        alignment_text="heavy-2pass",
    )

    ass = to_karaoke_ass(blocks, ("ja", "romaji", "zh"), outcome)
    assert FORMATS["kass"][1] == "karaoke.ass"
    assert "&H0066E0FF,&H00FFFFFF" in ass
    dialogue = next(line for line in ass.splitlines() if line.startswith("Dialogue:"))
    assert r"{\kf20}{\kf50}あ{\kf10}{\kf70}か" in dialogue
    assert r"{\kf20}{\kf50}a{\kf10}{\kf70}ka" in dialogue
    assert r"\N{\k0}红" in dialogue


def test_to_karaoke_ass_falls_back_without_outcome_and_preserves_manual_romaji() -> None:
    blocks = [
        CaptionBlock(index=1, start=0.0, end=1.25, ja="星", romaji="hoshi-manually-edited"),
    ]
    # Without outcome: full-line \kf sweep
    plain_ass = to_karaoke_ass(blocks, ("ja", "romaji"), outcome=None)
    assert r"{\kf125}星\N{\kf125}hoshi-manually-edited" not in plain_ass
    assert r"{\kf125}星\N{\k0}hoshi-manually-edited" in plain_ass

    # With mismatched romaji override: ja uses spans, manual romaji stays verbatim under \k0
    outcome = {
        "segments": [
            {
                "text": "星",
                "start": 0.0,
                "end": 1.25,
                "words": [{"word": "星", "start": 0.0, "end": 1.25}],
                "pron_segs": {"romaji": [{"text": "hoshi", "start": 0.0, "end": 1.25}]},
            }
        ]
    }
    manual_ass = to_karaoke_ass(blocks, ("ja", "romaji"), outcome=outcome)
    assert r"{\kf125}星\N{\k0}hoshi-manually-edited" in manual_ass


def test_export_project_writes_ass_and_kass_without_collision(tmp_path: Path) -> None:
    media = tmp_path / "song.mp4"
    media.write_bytes(b"mp4")
    project = LyricProject(
        paths={"media": str(media), "romaji": "", "zh": "", "en": ""},
        texts={"ja": ["あか"], "romaji": None, "zh": ["红"], "en": None},
        tracks="日中",
        formats=["ass", "kass"],
        outdir=str(tmp_path),
        depth="heavy",
        open_when_done=False,
    )
    project.accept_alignment(
        SyncOutcome(
            segments=[
                {
                    "text": "あか",
                    "start": 0.5,
                    "end": 1.5,
                    "words": [
                        {"word": "あ", "start": 0.5, "end": 1.0},
                        {"word": "か", "start": 1.0, "end": 1.5},
                    ],
                }
            ],
            depth="heavy",
            engine="owsm",
            alignment_text="heavy-2pass",
        )
    )

    written = export_project(project)
    assert [p.name for p in written] == ["song.ass", "song.karaoke.ass"]
    assert r"{\kf50}あ{\kf50}か" in written[1].read_text(encoding="utf-8")


def test_cli_inspect_exports_kass_from_json(tmp_path: Path) -> None:
    src = tmp_path / "demo.json"
    src.write_text(
        json.dumps(
            {
                "blocks": [{"index": 1, "start": 0.0, "end": 1.0, "ja": "あか", "zh": "红"}],
                "segments": [
                    {
                        "text": "あか",
                        "start": 0.0,
                        "end": 1.0,
                        "words": [
                            {"word": "あ", "start": 0.0, "end": 0.4},
                            {"word": "か", "start": 0.4, "end": 1.0},
                        ],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    code = cli_main(["inspect", str(src), "-f", "kass", "--tracks", "日中"])
    assert code == 0
    out_file = tmp_path / "demo.karaoke.ass"
    assert out_file.is_file()
    content = out_file.read_text(encoding="utf-8")
    assert r"{\kf40}あ{\kf60}か\N{\k0}红" in content
