"""Shared snapshots for the CLI and native offline exporter, without model dependencies."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from allegro_lyric_sync.project import export_project, load_project, save_project

FIXTURES = Path(__file__).parent / "fixtures" / "export"
SAMPLE = FIXTURES / "sample.lyric.json"


class ExportContract(unittest.TestCase):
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
assert not {'torch', 'tkinter', 'allegro_lyric_sync.gui'}.intersection(sys.modules)
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, "-S", "-c", code, str(SAMPLE.resolve()), tmp],
                cwd=Path(__file__).resolve().parents[1], check=True, timeout=20,
            )
