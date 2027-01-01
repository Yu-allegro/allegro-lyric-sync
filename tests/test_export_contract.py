"""Shared snapshots for the CLI and native offline exporter, without model dependencies."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from allegro_lyric_sync.caption_out import CaptionBlock, to_enhanced_lrc
from allegro_lyric_sync.project import export_project, load_project, save_project

FIXTURES = Path(__file__).parent / "fixtures" / "export"
SAMPLE = FIXTURES / "sample.lyric.json"


class ExportContract(unittest.TestCase):
    def test_enhanced_lrc_spans(self):
        blocks = [CaptionBlock(1, 0.42, 1.5, "夜空")]
        for start, end, expected in [
            (0.8, 1.1, "<00:00.42>夜<00:00.80>空<00:01.10>"),
            (1.2, 1.5, "<00:00.42>夜<00:00.80><00:01.20>空<00:01.50>"),
            (0.7, 2, "<00:00.42>夜<00:00.80>空<00:01.50>"),
            (0.7, 0.6, "<00:00.42>夜<00:00.80>空"),
        ]:
            words = [
                {"word": "夜", "start": 0.42, "end": 0.8},
                None, {"word": ""},
                {"text": "空", "start": start, "end": end},
            ]
            actual = to_enhanced_lrc(blocks, ["ja"], [{"words": words}])
            self.assertEqual(actual, f"[00:00.42]{expected}\n")
        self.assertEqual(to_enhanced_lrc(blocks, ["ja"]), "[00:00.42]夜空\n")
        self.assertEqual(to_enhanced_lrc(blocks, ["en"]), "")

    def test_enhanced_lrc_tracks_and_paths(self):
        project = load_project(SAMPLE)
        project.formats = ["lrc", "elrc"]
        expected = (
            "[00:00.12]<00:00.12>朝<00:00.70><00:00.80>の色<00:02.00>\n"
            "[00:00.12]<00:00.12>asa <00:00.70><00:00.80>no iro<00:02.00>\n"
            "[00:00.12]晨色\n"
            "[00:00.12]Morning\n"
            "[01:00.00]青い{空}\n"
            "[01:00.00]aoi sora\n"
            "[01:00.00]蓝天\n"
            "[01:00.00]Blue {sky}\n"
            "[60:00.00]また明日\n"
            "[60:00.00]mata ashita\n"
            "[60:00.00]明天见\n"
            "[60:00.00]See you tomorrow\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            project.outdir = tmp
            plain, enhanced = export_project(project)
            self.assertEqual((plain.name, enhanced.name), ("字幕.lrc", "字幕.enhanced.lrc"))
            self.assertEqual(enhanced.read_bytes(), expected.replace("\n", os.linesep).encode())
            self.assertTrue(plain.read_text(encoding="utf8").startswith("[00:00.12]朝の色 / asa no iro"))
            project.texts["romaji"] = ["manual", "aoi sora", "mata ashita"]
            export_project(project)
            self.assertEqual(enhanced.read_text(encoding="utf8").splitlines()[1], "[00:00.12]manual")

    def test_validation_contract(self):
        cases = json.loads((FIXTURES / "validation.json").read_text(encoding="utf8"))
        for case in cases:
            with self.subTest(case["name"]), tempfile.TemporaryDirectory() as tmp:
                data = json.loads(SAMPLE.read_text(encoding="utf8"))
                target = data
                *keys, leaf = case["path"].lstrip("/").split("/")
                for key in keys:
                    target = target[int(key)] if isinstance(target, list) else target[key]
                target[int(leaf) if isinstance(target, list) else leaf] = case["value"]
                path = Path(tmp) / "sample.lyric.json"
                path.write_text(json.dumps(data), encoding="utf-8-sig")
                if case["expect"] == "reject":
                    with self.assertRaises(ValueError):
                        load_project(path)
                    continue
                project = load_project(path)
                project.outdir = tmp
                save_project(project, path)
                restored = load_project(path)
                if case["expect"] == "draft":
                    with self.assertRaises(ValueError):
                        export_project(restored)
                    self.assertEqual(list(Path(tmp).iterdir()), [path])
                else:
                    self.assertEqual(len(export_project(restored)), 5)

    def test_saved_project_and_exports(self):
        cases = json.loads((FIXTURES / "expected.json").read_text(encoding="utf8"))
        self.assertTrue(cases)
        for case in cases:
            with self.subTest(tracks=case["tracks"]), tempfile.TemporaryDirectory() as tmp:
                project = load_project(SAMPLE)
                project.tracks = case["tracks"]
                project.texts["romaji"] = case["romaji"]
                project.outdir = tmp
                path = Path(tmp) / "roundtrip.lyric.json"
                save_project(project, path)
                restored = load_project(path)
                self.assertEqual(project, restored)
                files = export_project(restored)
                self.assertEqual({f.name for f in files}, set(case["files"]))
                for file in files:
                    expected = case["files"][file.name]
                    if file.suffix == ".json":
                        self.assertEqual(json.loads(file.read_bytes()), json.loads(expected))
                    else:
                        self.assertEqual(file.read_bytes(), expected.replace("\n", os.linesep).encode())

    @unittest.skipUnless(os.name == "nt", "Windows file sharing semantics")
    def test_locked_target_restores_earlier_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = load_project(SAMPLE)
            project.outdir = tmp
            project.formats = ["srt", "lrc", "ass"]
            first, new, locked = project.export_paths()
            first.write_bytes(b"old")
            locked.write_bytes(b"locked")
            with locked.open("rb"), self.assertRaisesRegex(OSError, r"写入字幕失败.*\.ass.*本批未生效"):
                export_project(project)
            self.assertEqual(first.read_bytes(), b"old")
            self.assertEqual(locked.read_bytes(), b"locked")
            self.assertFalse(new.exists())
            self.assertEqual(set(Path(tmp).iterdir()), {first, locked})

    def test_cancel_after_first_replacement(self):
        from allegro_lyric_sync.pipeline import SyncCancelled

        with tempfile.TemporaryDirectory() as tmp:
            project = load_project(SAMPLE)
            project.outdir = tmp
            first = project.export_paths()[0]
            first.write_bytes(b"old")
            with self.assertRaises(SyncCancelled):
                export_project(project, lambda: first.read_bytes() != b"old")
            self.assertEqual(first.read_bytes(), b"old")
            self.assertEqual(list(Path(tmp).iterdir()), [first])

    def test_export_needs_no_ml_or_gui(self):
        code = """
import sys
from pathlib import Path
from allegro_lyric_sync.project import export_project, load_project
p = load_project(Path(sys.argv[1]))
p.outdir = sys.argv[2]
assert len(export_project(p)) == 5
p.formats = ["elrc"]
assert len(export_project(p)) == 1
assert not {'torch', 'tkinter', 'allegro_lyric_sync.gui'}.intersection(sys.modules)
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, "-S", "-c", code, str(SAMPLE.resolve()), tmp],
                cwd=Path(__file__).resolve().parents[1], check=True, timeout=20,
            )
