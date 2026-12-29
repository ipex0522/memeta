"""GUI のログ表現と、ダイアログの実行中表示。外部接続は行わない。"""
from __future__ import annotations

import re
import time


LOG_COLORS = {"info": "#334155", "success": "#166534", "warning": "#92400E",
              "error": "#B42318", "progress": "#1D4ED8"}
LOG_LABELS = {"info": "情報", "success": "成功", "warning": "注意", "error": "エラー", "progress": "進行"}


def log_level(message: str) -> str:
    # 本文中の「エラー: 0」や手順説明を失敗と誤認しないよう、見出しだけを使う。
    first_line = message.splitlines()[0] if message else ""
    if re.search(r"エラー|失敗|\bERROR\b", first_line, re.I):
        return "error"
    if re.search(r"警告|注意|未対応.*除外|\bWARN(?:ING)?\b", first_line, re.I):
        return "warning"
    if "取得対象0件" in first_line or "中止" in first_line:
        return "info"
    if re.search(r"成功|完了|保存しました", first_line):
        return "success"
    if re.search(r"開始|中\.\.\.|中…|フェーズ:", first_line):
        return "progress"
    return "info"


def configure_log_tags(widget, font_family: str) -> None:
    widget.tag_configure("timestamp", foreground="#64748B")
    widget.tag_configure("heading", font=(font_family, 10, "bold"))
    for level, color in LOG_COLORS.items():
        widget.tag_configure(level, foreground=color)


def insert_details(widget, details: list[str]) -> None:
    """見出し・差分カテゴリを色分け。文字ラベルも残して色だけに依存しない。"""
    for index, block in enumerate(details):
        if index:
            widget.insert("end", "\n\n")
        level = log_level(block)
        for line in block.splitlines():
            if line.startswith("【追加:"):
                level = "success"
            elif line.startswith("【削除:"):
                level = "error"
            elif line.startswith("【変更:"):
                level = "warning"
            elif line.startswith("注意:") or line.startswith("【警告"):
                level = "warning"
            tags = (level, "heading") if line.startswith("【") else (level,)
            widget.insert("end", line + "\n", tags)


class DialogProgress:
    """メインスレッドから使用する。動作中は二重実行と編集を防ぎ、経過時間を表示。"""

    def __init__(self, scheduler, frame, label, bar, before, controls, on_busy):
        self.scheduler, self.frame, self.label, self.bar = scheduler, frame, label, bar
        self.before, self.controls, self.on_busy = before, controls, on_busy
        self.busy = False
        self.timer = None
        self.phase = ""
        self.started = 0.0

    def start(self, phase: str) -> bool:
        if self.busy:
            return False
        self.busy = True
        self.phase = phase
        self.started = time.monotonic()
        for widget, _state in self.controls:
            widget.configure(state="disabled")
        self.frame.pack(fill="x", pady=(0, 8), before=self.before)
        self.bar.start(10)
        self.on_busy(True)
        self._tick()
        return True

    def set_phase(self, phase: str) -> None:
        if self.busy:
            self.phase = phase
            self._render()

    def _render(self) -> None:
        elapsed = max(0, int(time.monotonic() - self.started))
        self.label.configure(text=f"{self.phase}  ｜ 経過 {elapsed // 60}分{elapsed % 60:02d}秒")

    def _tick(self) -> None:
        if not self.busy:
            return
        self._render()
        self.timer = self.scheduler.after(1000, self._tick)

    def stop(self) -> None:
        if not self.busy:
            return
        self.busy = False
        if self.timer is not None:
            self.scheduler.after_cancel(self.timer)
            self.timer = None
        self.bar.stop()
        self.frame.pack_forget()
        for widget, state in self.controls:
            widget.configure(state=state)
        self.on_busy(False)


UNKNOWN_USERNAME = "ユーザー名不明"


def org_label(alias: str, username: str = "") -> str:
    """環境名とログインユーザー名を、プルダウン・チェック欄・ログ共通の表記にする。"""
    return f"{alias} ｜ {username or UNKNOWN_USERNAME}"


def org_label_map(orgs: dict) -> dict[str, str]:
    """表示用ラベル → 環境名。環境名順に並べ、内部処理では環境名だけを使う。"""
    return {org_label(alias, str((orgs.get(alias) or {}).get("username", ""))): alias for alias in sorted(orgs)}


def combo_width_chars(font, labels, minimum: int = 24, maximum: int = 90) -> int:
    """長いユーザー名でも欠けないよう、実フォントで測った文字幅を Combobox の width に換算する。"""
    unit = max(1, font.measure("0"))
    widest = max((font.measure(label) for label in labels), default=0)
    return max(minimum, min(maximum, -(-widest // unit) + 3))
