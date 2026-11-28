"""守住 ``FieldRow.value()`` —— 这个类出错会**静默地把产物写到错误的目录**。

背景（真实故障，不是假想）：初版 ``FieldRow`` 用 ``_placeholder_shown`` 标志位让
``value()`` 在「占位显示中」返回空串。占位只跟随 ``<FocusIn>/<FocusOut>`` 切换，
而界面里所有预填路径都是 ``var.set(...)`` 直接赋值 —— **不产生任何焦点事件**，
标志位留在 True，于是 ``value()`` 永远返回空。

表现：用户明明在「输出目录」里选了 ``D:\\123\\歌词分配\\遗传``，产物却写到了视频
旁边的 ``遗传\\遗传\\遗传.srt``（空值时回落到「与视频同目录」）。整个流程不报错。

所以这里钉两条不变式：

1. ``value()`` 只认真实变量，**任何时刻都不看占位状态**；
2. 任意 ``var.set`` 序列之后，Entry 的显示内容与变量一致（占位永远不会被追加到真值里）。
"""
from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter", reason="无 tkinter 环境（如无头 CI）跳过 GUI 测试")

from allegro_lyric_sync.ui_theme import Theme  # noqa: E402
from allegro_lyric_sync.ui_widgets import FieldRow  # noqa: E402

PLACEHOLDER = "留空则与视频同目录"


@pytest.fixture()
def row():
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # 无显示环境
        pytest.skip(f"无法创建 Tk 根窗口：{exc}")
    root.withdraw()  # 不弹窗
    theme = Theme(root)
    var = tk.StringVar(master=root, value="")
    widget = FieldRow(root, theme, label="输出目录", textvariable=var, placeholder=PLACEHOLDER)
    widget.pack()
    root.update_idletasks()
    try:
        yield widget, var
    finally:
        root.destroy()


class TestFieldRowValue:
    def test_empty_reads_empty(self, row):
        widget, _ = row
        assert widget.value() == ""

    def test_programmatic_set_is_read_back(self, row):
        """核心回归：``var.set`` 不触发焦点事件，也必须能被读出来。"""
        widget, var = row
        var.set(r"D:\some\outdir")
        assert widget.value() == r"D:\some\outdir"

    def test_set_then_clear_then_set_again(self, row):
        """回归的原始形态：清空一次之后，占位插入，第二次赋值曾被吃掉。"""
        widget, var = row
        var.set(r"D:\some\outdir")
        assert widget.value() == r"D:\some\outdir"

        var.set("")
        assert widget.value() == ""

        var.set(r"D:\another")
        assert widget.value() == r"D:\another", "占位文本被当成了真值的一部分"

    def test_placeholder_never_leaks_into_value(self, row):
        """占位文字只存在于 Entry 里，任何情况下都不得进入变量或 ``value()``。"""
        widget, var = row
        widget._sync_placeholder()
        assert var.get() == ""
        assert widget.value() == ""
        assert PLACEHOLDER not in widget.value()

    def test_entry_display_tracks_variable(self, row):
        """Entry 显示必须等于变量（占位显示时例外，此时变量为空）。"""
        widget, var = row
        for value in (r"D:\a", "", r"D:\b", r"D:\c\d"):
            var.set(value)
            if value:
                assert widget.entry.get() == value, f"Entry 显示与变量不一致：{value!r}"
            else:
                assert widget.entry.get() in ("", PLACEHOLDER)

    def test_value_is_stripped(self, row):
        widget, var = row
        var.set("  D:\\pad  ")
        assert widget.value() == "D:\\pad"

    def test_focus_events_do_not_change_value(self, row):
        """焦点进出只是显示层行为，不能影响读出的值。"""
        widget, var = row
        var.set(r"D:\keep")
        widget._sync_placeholder()
        assert widget.value() == r"D:\keep"
        assert var.get() == r"D:\keep"

    def test_placeholder_never_written_into_variable(self, row):
        """最强的一条：把变量清空、强制刷新占位之后，变量必须是**空串**。

        第二版实现把占位 ``insert`` 进 Entry，而 Entry 与 textvariable 双向绑定，
        占位串会被写回变量 —— ``value()`` 于是读出「留空则与视频同目录」当路径。
        """
        widget, var = row
        var.set(r"D:\x")
        var.set("")
        widget._sync_placeholder()
        assert var.get() == "", f"占位串污染了变量：{var.get()!r}"
        assert widget.value() == ""
