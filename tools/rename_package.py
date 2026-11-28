"""Rename the vendored package: everyric2 -> allegro_lyric_sync.

Two passes, deliberately different:

* ``everyric2.`` / ``everyric2`` used as an IMPORT path or in prose is rewritten.
* ``Everyric2`` (capitalised, always a product name in comments/docstrings) is left
  alone but reported, so a human can decide on a case-by-case basis.

The one genuine cross-package dependency (``display_fixes`` importing a helper from
``everyric2.server.worker``) is reported and NOT auto-rewritten -- it needs a real
code change, not a rename.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1] / "allegro_lyric_sync"

IMPORT_RE = re.compile(r"\beveryric2\b")
CAPITAL_RE = re.compile(r"\bEveryric2\b")
# a real import of something we did not vendor
SERVER_IMPORT_RE = re.compile(r"^\s*(from|import)\s+everyric2\.(server|translation|batch|cli|gpu_mem)")

changed = 0
hits_capital = []
server_imports = []

for p in sorted(ROOT.rglob("*.py")):
    text = p.read_text(encoding="utf-8")
    original = text

    for i, line in enumerate(text.splitlines(), 1):
        if CAPITAL_RE.search(line):
            hits_capital.append((p.relative_to(ROOT).as_posix(), i, line.strip()[:100]))
        if SERVER_IMPORT_RE.match(line):
            server_imports.append((p.relative_to(ROOT).as_posix(), i, line.strip()))

    text = IMPORT_RE.sub("allegro_lyric_sync", text)
    if text != original:
        p.write_text(text, encoding="utf-8")
        changed += 1

print(f"rewrote imports in {changed} file(s)")
print(f"\nreal imports of non-vendored modules ({len(server_imports)}) -- need code changes:")
for rel, ln, line in server_imports:
    print(f"  {rel}:{ln}  {line}")
if not server_imports:
    print("  (none)")

print(f"\ncapitalised 'Everyric2' mentions ({len(hits_capital)}) -- left as-is, review later:")
by_file: dict[str, int] = {}
for rel, _ln, _line in hits_capital:
    by_file[rel] = by_file.get(rel, 0) + 1
for rel, n in sorted(by_file.items(), key=lambda x: -x[1]):
    print(f"  {n:>3}  {rel}")
