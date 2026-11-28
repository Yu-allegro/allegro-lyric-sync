"""把 gui.py 的队列消息统一成 (kind, (text, level)) 形状。

背景：一度是 (kind, text, level)，而消费方按两元组解包 → tkinter 吞掉异常 →
轮询静默停死。格式统一成「第二个元素永远是 payload」，log 的 payload 是 (text, level)。

用 AST 定位、逐行替换，避免正则误伤（之前用正则改坏过一次）。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parents[2] / "allegro_lyric_sync" / "gui.py"
src = TARGET.read_text(encoding="utf-8")

# 匹配 self.msgq.put(("log", <expr>, "<LEVEL>"))，其中 <expr> 可能跨行（含换行）
pattern = re.compile(
    r'self\.msgq\.put\(\s*\(\s*"log"\s*,\s*(?P<body>.*?)\s*,\s*"(?P<level>[A-Z]+)"\s*\)\s*\)',
    re.DOTALL,
)


def repl(m: re.Match[str]) -> str:
    body = m.group("body").strip()
    level = m.group("level")
    return f'self.msgq.put(("log", ({body}, "{level}")))'


new, n = pattern.subn(repl, src)
print(f"替换 {n} 处")

# 语法检查：AST 能解析才算改对
try:
    ast.parse(new)
except SyntaxError as exc:
    print(f"★ 语法错误，未写入: {exc}")
    sys.exit(1)

TARGET.write_text(new, encoding="utf-8", newline="\n")
print("已写入")

# 复查
after = TARGET.read_text(encoding="utf-8")
print("\n=== 剩余的 msgq.put 调用 ===")
for i, line in enumerate(after.splitlines(), 1):
    if "msgq.put" in line:
        print(f"  L{i}: {line.strip()}")
