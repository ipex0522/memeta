"""Memeta - Salesforce メタデータ取得・世代バックアップ GUI。"""
from __future__ import annotations

import datetime as dt
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Any

import config_manager
import metadata_fetcher
import package_generator
from power_management import prevent_idle_sleep
from ui_helpers import (DialogProgress, LOG_COLORS, LOG_LABELS, UNKNOWN_USERNAME, combo_width_chars,
                        configure_log_tags, insert_details, log_level, org_label, org_label_map)

FONT_FAMILY = "BIZ UDPGothic"
BLUE = "#1589EE"
RED = "#D83A3A"
LOG_BG = "#F8FAFC"


def split_types(value: str) -> list[str]:
    """改行・カンマ区切り入力を、重複のないタイプ一覧にする。"""
    return list(dict.fromkeys(item.strip() for item in value.replace(",", "\n").splitlines() if item.strip()))


class MemetaApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Memeta - Salesforce 資材管理ツール")
        self.geometry("820x620")
        self.minsize(750, 500)
        self.app_config = config_manager.load_config()
        self.cancel_event = threading.Event()
        self.retrieve_running = False
        self.package_running = False
        config_manager.clean_temp_dir()
        self._build_widgets()
        self.reload_config()
        self.log("Memeta を起動しました。")
        self.refresh_usernames()
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_widgets(self) -> None:
        style = ttk.Style(self)
        style.configure(".", font=(FONT_FAMILY, 10))
        style.configure("Action.TButton", font=(FONT_FAMILY, 10, "bold"), padding=8)
        style.configure("Danger.TButton", font=(FONT_FAMILY, 10, "bold"), padding=6)
        style.configure("TLabelframe.Label", font=(FONT_FAMILY, 10, "bold"))

        main = ttk.Frame(self, padding=15)
        main.pack(fill="both", expand=True)
        ttk.Label(main, text="Memeta", font=(FONT_FAMILY, 24, "bold"), foreground=BLUE).pack(pady=(0, 0))
        ttk.Label(main, text="Salesforce 資材管理ツール", font=(FONT_FAMILY, 10, "italic")).pack(pady=(0, 10))

        ttk.Label(main, text="対象環境は package.xml 作成・メタデータ取得の各画面で選択します。",
                  foreground="#64748B").pack(pady=(0, 10))

        actions = ttk.Frame(main)
        actions.pack(fill="x", pady=(0, 10))
        for column in range(3):
            actions.columnconfigure(column, weight=1)
        self.config_button = ttk.Button(actions, text="⚙ 設定・接続環境の管理",
                                        command=self.open_config_window, style="Action.TButton")
        self.config_button.grid(row=0, column=0, padx=4, sticky="ew")
        self.package_button = ttk.Button(actions, text="📄 package.xml 作成",
                                         command=self.open_package_window, style="Action.TButton")
        self.package_button.grid(row=0, column=1, padx=4, sticky="ew")
        self.retrieve_button = ttk.Button(actions, text="📥 メタデータ取得",
                                          command=self.open_retrieve_window, style="Action.TButton")
        self.retrieve_button.grid(row=0, column=2, padx=4, sticky="ew")

        self.progress_frame = ttk.Frame(main)
        self.progress_label = ttk.Label(self.progress_frame, text="処理中...", foreground=BLUE,
                                        font=(FONT_FAMILY, 10, "bold"))
        self.progress_label.pack(fill="x", pady=(2, 2))
        self.progress = ttk.Progressbar(self.progress_frame, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 4))
        self.cancel_button = ttk.Button(self.progress_frame, text="🛑 処理の中止 (temp を清掃)",
                                        command=self.cancel_current_task, style="Danger.TButton")
        self.cancel_button.pack(pady=(2, 6))

        self.log_frame = ttk.LabelFrame(main, text=" 実行ログ（選択してコピー可能） ", padding=10)
        self.log_frame.pack(fill="both", expand=True)
        log_toolbar = ttk.Frame(self.log_frame)
        log_toolbar.pack(fill="x", pady=(0, 6))
        for level in ("info", "progress", "success", "warning", "error"):
            ttk.Label(log_toolbar, text=LOG_LABELS[level], foreground=LOG_COLORS[level]).pack(side="left", padx=(0, 12))
        self.auto_scroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(log_toolbar, text="自動スクロール", variable=self.auto_scroll).pack(side="right")
        self.log_area = ScrolledText(self.log_frame, wrap="word", font=(FONT_FAMILY, 10), bg=LOG_BG,
                                     fg=LOG_COLORS["info"], insertbackground="#334155", state="disabled",
                                     padx=10, pady=8, spacing1=3, spacing3=7)
        self.log_area.pack(fill="both", expand=True)
        configure_log_tags(self.log_area, FONT_FAMILY)
        menu = tk.Menu(self.log_area, tearoff=0, font=(FONT_FAMILY, 10))
        menu.add_command(label="コピー", command=self.copy_log_selection)
        menu.add_command(label="すべて選択", command=self.select_all_log)
        self.log_context_menu = menu
        self.log_area.bind("<Button-3>", self.show_context_menu)
        self.log_area.bind("<Button-2>", self.show_context_menu)

    # ---- 共通 UI ----
    def log(self, message: str, level: str | None = None) -> None:
        if threading.current_thread() is not threading.main_thread():
            self.after(0, self.log, message, level)
            return
        level = level if level in LOG_COLORS else log_level(message)
        timestamp = dt.datetime.now().strftime("[%Y-%m-%d %H:%M:%S] ")
        self.log_area.configure(state="normal")
        self.log_area.insert("end", timestamp, ("timestamp",))
        self.log_area.insert("end", f"[{LOG_LABELS[level]}] ", (level, "heading"))
        self.log_area.insert("end", f"{message}\n", (level,))
        self.log_area.configure(state="disabled")
        if self.auto_scroll.get():
            self.log_area.see("end")

    def show_context_menu(self, event: tk.Event) -> None:
        self.log_context_menu.tk_popup(event.x_root, event.y_root)

    def copy_log_selection(self) -> None:
        try:
            selected = self.log_area.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            return
        self.clipboard_clear()
        self.clipboard_append(selected)

    def select_all_log(self) -> None:
        self.log_area.tag_add(tk.SEL, "1.0", "end")
        self.log_area.focus_set()

    def reload_config(self) -> None:
        self.app_config = config_manager.load_config()

    def org_display(self, alias: str) -> str:
        username = str(self.app_config.get("orgs", {}).get(alias, {}).get("username", ""))
        return org_label(alias, username)

    def refresh_usernames(self) -> None:
        """sf CLI の起動は数秒かかるため、ユーザー名の更新はバックグラウンドで行う。"""
        def worker() -> None:
            usernames = config_manager.fetch_alias_usernames()
            if usernames is None:
                return
            try:
                self.after(0, self.apply_usernames, usernames)
            except (RuntimeError, tk.TclError):
                pass  # 取得中にアプリが閉じられた。

        threading.Thread(target=worker, daemon=True).start()

    def apply_usernames(self, usernames: dict[str, str]) -> None:
        try:
            self.app_config = config_manager.sync_usernames(usernames)
        except OSError as error:
            self.log(f"【注意】ユーザー名を設定へ保存できませんでした: {error}")

    def fit_combo(self, combo: ttk.Combobox, labels) -> None:
        """入力欄は画面に収まる幅まで広げ、それでも収まらない長いユーザー名は一覧側だけ広げて全文を表示する。"""
        style = ttk.Style(self)
        try:
            font = tkfont.Font(font=style.lookup("TCombobox", "font") or (FONT_FAMILY, 10))
        except tk.TclError:
            font = tkfont.nametofont("TkDefaultFont")
        combo.configure(width=combo_width_chars(font, labels, maximum=70))
        style_name = f"Org{id(combo)}.TCombobox"
        combo.configure(style=style_name)

        def widen_popdown() -> None:
            values = combo.cget("values")
            widest = max((font.measure(str(value)) for value in values), default=0) + 40  # 余白とスクロールバー
            room = combo.winfo_screenwidth() - combo.winfo_rootx() - 10
            extra = max(0, min(widest, room) - combo.winfo_width())
            style.configure(style_name, postoffset=(0, 0, extra, 0))

        combo.configure(postcommand=widen_popdown)

    @staticmethod
    def fit_dialog_width(dialog: tk.Toplevel) -> None:
        """中身の要求幅が初期サイズを超える場合だけ横幅を広げる。"""
        dialog.update_idletasks()
        needed = dialog.winfo_reqwidth()
        width, height = dialog.winfo_width(), dialog.winfo_height()
        if width <= 1:
            width, height = (int(v) for v in dialog.geometry().split("+")[0].split("x"))
        if needed > width:
            limit = dialog.winfo_screenwidth() - 40
            dialog.geometry(f"{min(needed, limit)}x{height}")
            dialog.minsize(min(needed, limit), dialog.minsize()[1])

    def set_main_actions_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.config_button.configure(state=state)
        self.package_button.configure(state=state)
        self.retrieve_button.configure(state=state)

    def show_progress(self, text: str, *, indeterminate: bool = True) -> None:
        self.progress_label.configure(text=text)
        self.progress.configure(mode="indeterminate" if indeterminate else "determinate", maximum=100, value=0)
        self.progress_frame.pack(fill="x", pady=(2, 8), before=self.log_frame)
        if indeterminate:
            self.progress.start(10)

    def set_progress(self, percent: int, text: str) -> None:
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=100, value=max(0, min(100, percent)))
        self.progress_label.configure(text=text)

    def hide_progress(self) -> None:
        self.progress.stop()
        self.progress_frame.pack_forget()

    # ---- 設定・OAuth ----
    def open_config_window(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title("設定・接続環境の管理")
        dialog.geometry("660x600")
        dialog.minsize(600, 570)
        dialog.transient(self)
        dialog.grab_set()
        auth_in_progress = False

        def close_dialog() -> None:
            if auth_in_progress:
                messagebox.showinfo("OAuth 認証中", "OAuth 認証が完了または失敗するまで、この画面は閉じられません。", parent=dialog)
                return
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", close_dialog)
        frame = ttk.Frame(dialog, padding=15)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="接続環境の設定・登録", font=(FONT_FAMILY, 14, "bold")).pack(pady=(0, 10))

        existing = ttk.LabelFrame(frame, text=" 登録済み環境の設定変更 ", padding=12)
        existing.pack(fill="x", pady=(0, 12))
        ttk.Label(existing, text="対象環境").grid(row=0, column=0, sticky="w", pady=3)
        existing_alias = tk.StringVar(value=self.app_config.get("current_org", ""))
        existing_label = tk.StringVar()
        existing_labels: dict[str, str] = {}
        existing_combo = ttk.Combobox(existing, textvariable=existing_label, state="readonly")
        existing_combo.grid(row=0, column=1, sticky="ew", padx=(10, 0), pady=3)
        existing.columnconfigure(1, weight=1)
        ttk.Label(existing, text="ログインユーザー").grid(row=1, column=0, sticky="w", pady=3)
        existing_user = tk.StringVar()
        # 長いユーザー名も全体を確認・コピーできるよう、読み取り専用の入力欄で表示する。
        ttk.Entry(existing, textvariable=existing_user, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=(10, 0), pady=3)
        ttk.Label(existing, text="API バージョン").grid(row=2, column=0, sticky="w", pady=3)
        existing_api = ttk.Entry(existing)
        existing_api.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=3)
        ttk.Label(existing, text="取得するメタデータタイプは package.xml 作成画面で指定します。",
                  foreground="#64748B").grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def refresh_existing_choices() -> None:
            existing_labels.clear()
            existing_labels.update(org_label_map(self.app_config.get("orgs", {})))
            existing_combo.configure(values=list(existing_labels))
            self.fit_combo(existing_combo, existing_labels)
            alias = existing_alias.get()
            existing_label.set(self.org_display(alias) if alias in self.app_config.get("orgs", {}) else "")

        def load_existing(_event: tk.Event | None = None) -> None:
            if _event is not None:
                existing_alias.set(existing_labels.get(existing_label.get(), ""))
            alias = existing_alias.get()
            org = self.app_config.get("orgs", {}).get(alias)
            existing_api.configure(state="normal")
            existing_api.delete(0, "end")
            existing_user.set("")
            if not org:
                return
            existing_user.set(org.get("username") or f"{UNKNOWN_USERNAME}（再認証すると取得されます）")
            existing_api.insert(0, org.get("api_version", "60.0"))

        def save_existing() -> None:
            alias = existing_alias.get()
            if not alias:
                return
            try:
                self.app_config = config_manager.update_org_settings(
                    alias, api_version=existing_api.get(),
                )
                self.reload_config()
                self.log(f"環境 '{alias}' の設定を保存しました。")
                messagebox.showinfo("設定保存", f"環境 '{alias}' の設定を保存しました。", parent=dialog)
            except (OSError, ValueError) as error:
                messagebox.showerror("設定エラー", str(error), parent=dialog)

        def delete_existing() -> None:
            alias = existing_alias.get()
            if not alias:
                return
            if not messagebox.askyesno("環境の削除確認", f"設定から '{alias}' を削除しますか？\n認証情報とバックアップは残ります。", parent=dialog):
                return
            try:
                self.app_config = config_manager.delete_org(alias)
                self.reload_config()
                self.log(f"環境 '{alias}' の設定を削除しました。")
                existing_alias.set(self.app_config.get("current_org", ""))
                refresh_existing_choices()
                load_existing()
            except OSError as error:
                messagebox.showerror("設定エラー", str(error), parent=dialog)

        existing_combo.bind("<<ComboboxSelected>>", load_existing)
        actions = ttk.Frame(existing)
        actions.grid(row=4, column=0, columnspan=2, pady=(8, 0), sticky="ew")
        existing_save_button = ttk.Button(actions, text="設定を保存", command=save_existing)
        existing_save_button.pack(side="left", padx=(0, 5))
        existing_delete_button = ttk.Button(actions, text="❌ 選択した環境の設定を削除", command=delete_existing)
        existing_delete_button.pack(side="left")
        refresh_existing_choices()
        load_existing()

        new = ttk.LabelFrame(frame, text=" ＋ 新規環境の追加・OAuth 認証 ", padding=12)
        new.pack(fill="x", pady=(0, 12))
        new.columnconfigure(1, weight=1)
        ttk.Label(new, text="組織エイリアス").grid(row=0, column=0, sticky="w", pady=3)
        new_alias = ttk.Entry(new)
        new_alias.grid(row=0, column=1, sticky="ew", padx=(10, 0), pady=3)
        ttk.Label(new, text="API バージョン").grid(row=1, column=0, sticky="w", pady=3)
        new_api = ttk.Entry(new)
        new_api.insert(0, "60.0")
        new_api.grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=3)
        sandbox = tk.BooleanVar(value=True)
        sandbox_checkbox = ttk.Checkbutton(new, text="Sandbox 環境として接続する", variable=sandbox)
        sandbox_checkbox.grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(new, text="ログイン URL（任意）").grid(row=3, column=0, sticky="w", pady=3)
        new_url = ttk.Entry(new)
        new_url.grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=3)
        ttk.Label(new, text="空欄なら Sandbox は test.salesforce.com、本番は login.salesforce.com", foreground="#555555", font=(FONT_FAMILY, 8)).grid(row=4, column=1, sticky="w", pady=(0, 4))
        auth_status = ttk.Label(new, text="", foreground=BLUE)
        auth_progress = ttk.Progressbar(new, mode="indeterminate")

        def set_auth_controls(enabled: bool) -> None:
            state = "normal" if enabled else "disabled"
            for widget in (new_alias, new_api, new_url, existing_combo, existing_api,
                           sandbox_checkbox, existing_save_button, existing_delete_button):
                widget.configure(state=state if widget is not existing_combo else ("readonly" if enabled else "disabled"))
            login_button.configure(state=state)

        def start_auth() -> None:
            nonlocal auth_in_progress
            alias = new_alias.get().strip()
            api_version = new_api.get().strip() or "60.0"
            is_sandbox = bool(sandbox.get())
            url = new_url.get().strip() or None
            if not alias:
                messagebox.showerror("入力エラー", "新規組織エイリアスを入力してください。", parent=dialog)
                return
            if alias in self.app_config.get("orgs", {}) and not messagebox.askyesno(
                "再認証の確認", f"'{alias}' は既に登録されています。認証成功後に設定を更新しますか？", parent=dialog
            ):
                return
            # 設定は成功時まで保存しない。OAuth は CLI が既定ブラウザを開く。
            self.log(f"Salesforce 組織 '{alias}' の OAuth 認証を開始します。既定ブラウザが開きます。")
            auth_in_progress = True
            set_auth_controls(False)
            auth_status.configure(text="OAuth 認証を実行中です。ブラウザで Salesforce にログインしてください。")
            auth_status.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 2))
            auth_progress.grid(row=6, column=0, columnspan=2, sticky="ew")
            auth_progress.start(10)

            def worker() -> None:
                try:
                    result = config_manager.authenticate_org(alias, is_sandbox=is_sandbox, instance_url=url)
                except Exception as error:  # UI を必ず復帰させる。
                    result = (False, f"OAuth 認証の実行中に例外が発生しました: {error}")
                username = None
                if result[0]:
                    usernames = config_manager.fetch_alias_usernames()
                    username = (usernames or {}).get(alias) or None
                self.after(0, complete_auth, alias, api_version, is_sandbox, result, username)

            threading.Thread(target=worker, daemon=True).start()

        def complete_auth(alias: str, api_version: str, is_sandbox: bool, result: tuple[bool, str],
                          username: str | None = None) -> None:
            nonlocal auth_in_progress
            success, detail = result
            auth_in_progress = False
            auth_progress.stop()
            auth_progress.grid_remove()
            auth_status.grid_remove()
            set_auth_controls(True)
            if not success:
                self.log(f"【OAuth エラー】{detail}")
                messagebox.showerror("OAuth 認証に失敗しました", detail, parent=dialog)
                return
            try:
                existing_org = self.app_config.get("orgs", {}).get(alias, {})
                self.app_config = config_manager.upsert_org(
                    alias, is_sandbox=is_sandbox, api_version=api_version,
                    include_types=existing_org.get("include_types", []),
                    exclude_types=existing_org.get("exclude_types", []),
                    username=username,
                )
            except (OSError, ValueError) as error:
                self.log(f"【設定保存エラー】{error}")
                messagebox.showerror("設定保存エラー", str(error), parent=dialog)
                return
            self.reload_config()
            existing_alias.set(alias)
            refresh_existing_choices()
            load_existing()
            self.fit_dialog_width(dialog)
            new_alias.delete(0, "end")
            self.log(f"【OAuth 成功】組織 '{self.org_display(alias)}' を認証し、設定に追加しました。\n{detail}")
            messagebox.showinfo("OAuth 認証成功", f"組織 '{alias}' の認証に成功しました。", parent=dialog)

        login_button = ttk.Button(new, text="新規環境としてログイン認証を実行", command=start_auth, style="Action.TButton")
        login_button.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(frame, text="閉じる", command=close_dialog).pack(fill="x", pady=(2, 0))
        self.fit_dialog_width(dialog)

    # ---- package.xml ----
    def open_package_window(self) -> None:
        orgs = self.app_config.get("orgs", {})
        if not orgs:
            messagebox.showerror("環境未設定", "先に設定画面から接続環境を OAuth 認証してください。")
            return
        dialog = tk.Toplevel(self)
        dialog.title("Package.xml の作成")
        dialog.geometry("780x720")
        dialog.minsize(680, 640)
        dialog.transient(self)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=15)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Package.xml の構成と作成", font=(FONT_FAMILY, 12, "bold"), foreground=BLUE).pack(anchor="w", pady=(0, 8))
        top = ttk.Frame(frame)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="対象接続環境:", font=(FONT_FAMILY, 10, "bold")).pack(side="left", padx=(0, 8))
        selected_org = tk.StringVar(value=self.app_config.get("current_org", ""))
        package_labels = org_label_map(orgs)
        selected_label = tk.StringVar(value=self.org_display(selected_org.get()) if selected_org.get() in orgs else "")
        fetch_button = ttk.Button(top, text="🔍 メタデータタイプ一覧を取得")
        fetch_button.pack(side="right", padx=(10, 0))
        # ボタンを右端に固定し、残りの横幅を環境（ユーザー名つき）の表示に使う。
        org_combo = ttk.Combobox(top, textvariable=selected_label, state="readonly", values=list(package_labels))
        self.fit_combo(org_combo, package_labels)
        org_combo.pack(side="left", fill="x", expand=True)
        status = ttk.Label(frame, text="タイプを取得するか、直接編集して Package.xml を作成してください。",
                           foreground="#555555", wraplength=730)
        status.pack(anchor="w", pady=(0, 8))
        busy_frame = ttk.Frame(frame)
        busy_label = ttk.Label(busy_frame, foreground=BLUE, wraplength=720)
        busy_label.pack(fill="x", pady=(0, 3))
        busy_bar = ttk.Progressbar(busy_frame, mode="indeterminate")
        busy_bar.pack(fill="x")
        columns = ttk.Frame(frame)
        columns.pack(fill="both", expand=True, pady=(0, 8))
        columns.columnconfigure(0, weight=1)
        columns.columnconfigure(1, weight=1)
        columns.rowconfigure(0, weight=1)
        wildcard_box = ttk.LabelFrame(columns, text=" ✅ ワイルドカード (*) で取得するタイプ ", padding=8)
        wildcard_box.grid(row=0, column=0, padx=(0, 5), sticky="nsew")
        wildcard_text = ScrolledText(wildcard_box, height=10, width=32, font=(FONT_FAMILY, 9))
        wildcard_text.pack(fill="both", expand=True)
        wildcard_text.insert("1.0", "\n".join(package_generator.DEFAULT_WILDCARD_TYPES))
        individual_box = ttk.LabelFrame(columns, text=" ⚠️ 固有名をスキャンするタイプ ", padding=8)
        individual_box.grid(row=0, column=1, padx=(5, 0), sticky="nsew")
        individual_text = ScrolledText(individual_box, height=10, width=32, font=(FONT_FAMILY, 9))
        individual_text.pack(fill="both", expand=True)
        individual_text.insert("1.0", "\n".join(package_generator.DEFAULT_INDIVIDUAL_TYPES))
        compatibility_box = ttk.LabelFrame(frame, text=" 🔒 Salesforce CLI 互換性検査 ", padding=8)
        compatibility_box.pack(fill="x", pady=(0, 8))
        compatibility_text = ScrolledText(compatibility_box, height=4, wrap="word", font=(FONT_FAMILY, 9))
        compatibility_text.pack(fill="x")
        compatibility_text.insert(
            "1.0", "タイプ一覧の取得時に、現在の Salesforce CLI で source 形式へ取得できない型を検出します。\n"
                   "Package.xml 作成時と Retrieve 直前にも同じ検査を実行します。"
        )
        compatibility_text.configure(state="disabled")
        map_holder: dict[str, Any] = {"official": {}}

        def show_compatibility(unsupported: list[str], message: str = "") -> None:
            compatibility_text.configure(state="normal")
            compatibility_text.delete("1.0", "end")
            if unsupported:
                compatibility_text.insert(
                    "1.0", "次の型は現在の Salesforce CLI で source 形式に取得できないため、"
                           "Package.xml から除外します。\n" + "\n".join(unsupported)
                )
            elif message:
                compatibility_text.insert("1.0", message)
            else:
                compatibility_text.insert("1.0", "CLI未対応のメタデータ型は検出されませんでした。")
            compatibility_text.configure(state="disabled")

        def fetch_types() -> None:
            if loading.busy:
                return
            alias = selected_org.get()
            if not alias:
                messagebox.showerror("入力エラー", "対象環境を選択してください。", parent=dialog)
                return
            api_version = self.app_config["orgs"][alias].get("api_version", "60.0")
            loading.start(f"【{alias}】タイプ一覧と CLI 互換性を確認中...")
            status.configure(text=f"【{alias}】からメタデータタイプ一覧を取得中...", foreground=BLUE)
            self.log(f"【タイプ一覧取得開始】{alias}")

            def worker() -> None:
                try:
                    success, data = package_generator.fetch_org_metadata_types(alias, api_version)
                except Exception as error:
                    success, data = False, {
                        "wildcard_types": package_generator.DEFAULT_WILDCARD_TYPES.copy(),
                        "individual_types": package_generator.DEFAULT_INDIVIDUAL_TYPES.copy(),
                        "official_map": {},
                        "unsupported_types": [],
                        "message": f"タイプ一覧の取得中に例外が発生しました: {error}",
                    }
                self.after(0, complete_fetch, alias, success, data)

            try:
                threading.Thread(target=worker, daemon=True).start()
            except RuntimeError as error:
                loading.stop()
                status.configure(text="一覧取得を開始できませんでした。", foreground=RED)
                messagebox.showerror("実行エラー", str(error), parent=dialog)

        def complete_fetch(alias: str, success: bool, data: dict[str, Any]) -> None:
            loading.stop()
            wildcard, individual = data.get("wildcard_types", []), data.get("individual_types", [])
            wildcard_text.delete("1.0", "end")
            individual_text.delete("1.0", "end")
            wildcard_text.insert("1.0", "\n".join(wildcard))
            individual_text.insert("1.0", "\n".join(individual))
            map_holder["official"] = data.get("official_map", {})
            unsupported = list(data.get("unsupported_types", []))
            message = data.get("message", "")
            if success:
                discovered = data.get("discovered_count", len(wildcard) + len(individual))
                compatible = data.get("compatible_count", len(wildcard) + len(individual))
                status.configure(
                    text=f"【完了】{alias}: 組織検出 {discovered} 種 / CLI互換 {compatible} 種 / 除外 {len(unsupported)} 種",
                    foreground="#008800",
                )
                show_compatibility(unsupported)
                self.log(
                    f"【CLI互換性】{alias}: 組織検出 {discovered} 種 / "
                    f"CLI互換 {compatible} 種 / 除外 {len(unsupported)} 種"
                )
                if unsupported:
                    self.log(f"【CLI未対応のため除外】{', '.join(unsupported)}")
            else:
                status.configure(text="互換性を確認できなかったため、既定一覧を表示しています。", foreground=RED)
                show_compatibility([], message)
                self.log(f"【タイプ一覧の警告】{message}")

        def generate() -> None:
            if loading.busy:
                return
            alias = selected_org.get()
            wildcard = split_types(wildcard_text.get("1.0", "end"))
            individual = split_types(individual_text.get("1.0", "end"))
            if not alias or not (wildcard or individual):
                messagebox.showerror("入力エラー", "対象環境とメタデータタイプを指定してください。", parent=dialog)
                return
            api_version = self.app_config["orgs"][alias].get("api_version", "60.0")
            official_map = dict(map_holder["official"])
            loading.start(f"【{alias}】Package.xml の作成を準備中...")
            status.configure(text=f"【{alias}】の Package.xml を生成中（固有名スキャンを含む）...", foreground=BLUE)
            self.log(f"【Package.xml 作成開始】{alias}")

            def worker() -> None:
                try:
                    result = package_generator.generate_custom_package_xml(
                        alias, wildcard, individual, api_version=api_version, official_map=official_map,
                        progress_callback=lambda phase: self.after(0, loading.set_phase, f"【{alias}】{phase}"),
                    )
                except Exception as error:
                    result = False, f"Package.xml の生成中に例外が発生しました: {error}"
                self.after(0, complete_generate, result)

            try:
                threading.Thread(target=worker, daemon=True).start()
            except RuntimeError as error:
                loading.stop()
                status.configure(text="Package.xml 作成を開始できませんでした。", foreground=RED)
                messagebox.showerror("実行エラー", str(error), parent=dialog)

        def complete_generate(result: tuple[bool, str]) -> None:
            success, message = result
            loading.stop()
            if success:
                status.configure(text="【成功】Package.xml を作成しました。", foreground="#008800")
                self.log(message, level="warning" if "\n注意:" in message else "success")
                messagebox.showinfo("Package.xml 作成完了", message, parent=dialog)
            else:
                status.configure(text="【エラー】Package.xml の作成に失敗しました。", foreground=RED)
                self.log(f"【Package.xml エラー】{message}")
                messagebox.showerror("Package.xml 作成エラー", message, parent=dialog)

        fetch_button.configure(command=fetch_types)
        generate_button = ttk.Button(frame, text="📄 Package.xml を作成する", command=generate, style="Action.TButton")
        generate_button.pack(fill="x")

        def set_package_busy(busy: bool) -> None:
            self.package_running = busy
            self.set_main_actions_enabled(not busy)

        loading = DialogProgress(dialog, busy_frame, busy_label, busy_bar, columns,
            [(org_combo, "readonly"), (fetch_button, "normal"), (generate_button, "normal"),
             (wildcard_text, "normal"), (individual_text, "normal")], set_package_busy)

        def close_package() -> None:
            if loading.busy:
                messagebox.showinfo("処理中", "一覧取得・Package.xml 作成が完了するまでお待ちください。", parent=dialog)
                return
            dialog.destroy()

        def change_package_org(_event=None) -> None:
            if loading.busy:
                return
            selected_org.set(package_labels.get(selected_label.get(), ""))
            map_holder["official"] = {}
            status.configure(text="対象環境を変更しました。入力中のタイプは維持しています。この環境の一覧も再取得できます。",
                             foreground="#555555")
            show_compatibility([], "対象環境の互換性は未確認です。一覧取得または作成時に検査します。")

        org_combo.bind("<<ComboboxSelected>>", change_package_org)
        dialog.protocol("WM_DELETE_WINDOW", close_package)
        self.fit_dialog_width(dialog)

    # ---- Retrieve ----
    def open_retrieve_window(self) -> None:
        orgs = self.app_config.get("orgs", {})
        if not orgs:
            messagebox.showerror("環境未設定", "先に設定画面から接続環境を OAuth 認証してください。")
            return
        dialog = tk.Toplevel(self)
        dialog.title("メタデータ取得 (Retrieve)")
        dialog.minsize(540, 300)
        dialog.transient(self)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="メタデータ取得の一括実行", font=(FONT_FAMILY, 12, "bold"), foreground=BLUE).pack(pady=(0, 15))
        choices = ttk.LabelFrame(frame, text=" 取得対象環境（複数選択可） ", padding=12)
        choices.pack(fill="x", pady=(0, 15))
        variables: dict[str, tk.BooleanVar] = {}
        current = self.app_config.get("current_org", "")
        # ユーザー名は長いので 1 行 1 環境にし、環境名とユーザー名を列でそろえる。
        choices.columnconfigure(1, weight=1)
        for index, alias in enumerate(sorted(orgs)):
            variable = tk.BooleanVar(value=alias == current)
            variables[alias] = variable
            ttk.Checkbutton(choices, text=alias, variable=variable).grid(row=index, column=0, sticky="w", padx=(5, 15), pady=4)
            username = str(orgs[alias].get("username", "")) or UNKNOWN_USERNAME
            user_label = ttk.Label(choices, text=username, foreground="#64748B", cursor="hand2")
            user_label.grid(row=index, column=1, sticky="w", pady=4)
            user_label.bind("<Button-1>", lambda _event, v=variable: v.set(not v.get()))
        ttk.Label(frame, text="各環境の data/<環境名>/package.xml を使い、取得結果を世代バックアップします。", foreground="#555555").pack(anchor="w", pady=(0, 15))

        def start() -> None:
            selected = [alias for alias, variable in variables.items() if variable.get()]
            if not selected:
                messagebox.showerror("入力エラー", "取得対象の環境を1つ以上選択してください。", parent=dialog)
                return
            dialog.destroy()
            self.start_retrieve_batch(selected)

        ttk.Button(frame, text="🚀 メタデータ取得を開始する", command=start, style="Action.TButton").pack(fill="x")
        dialog.update_idletasks()
        dialog.geometry(f"{max(540, dialog.winfo_reqwidth())}x{dialog.winfo_reqheight()}")

    def start_retrieve_batch(self, selected_orgs: list[str]) -> None:
        if self.retrieve_running:
            return
        self.retrieve_running = True
        self.cancel_event.clear()
        self.set_main_actions_enabled(False)
        self.show_progress(f"[0/{len(selected_orgs)}] メタデータ取得を準備中...")
        self.log(f"【一括メタデータ取得開始】対象環境: {', '.join(self.org_display(alias) for alias in selected_orgs)}")
        threading.Thread(target=self.retrieve_worker_wrapper, args=(selected_orgs,), daemon=True).start()

    def retrieve_worker_wrapper(self, selected_orgs: list[str]) -> None:
        try:
            # One worker owns the power request across all orgs and final file work.
            with prevent_idle_sleep(self.log):
                self.run_retrieve_batch(selected_orgs)
        except Exception as error:
            self.log(f"【予期しない Retrieve エラー】{error}")
            self.after(0, self.finish_retrieve_batch, 0, len(selected_orgs), self.cancel_event.is_set())

    def run_retrieve_batch(self, selected_orgs: list[str]) -> None:
        success_count = 0
        warning_count = 0
        empty_count = 0
        details: list[str] = []
        total = len(selected_orgs)
        for index, alias in enumerate(selected_orgs, start=1):
            if self.cancel_event.is_set():
                break
            org = self.app_config.get("orgs", {}).get(alias, {})
            api_version = org.get("api_version", "60.0")
            manifest = Path(__file__).resolve().parent / "data" / alias / "package.xml"
            self.log(f"--- 【環境 {index}/{total}: {self.org_display(alias)}】メタデータ取得を開始します ---")
            if not manifest.exists():
                self.log(f"【エラー】{alias} の package.xml が見つかりません: {manifest}")
                details.append(f"【エラー: {alias}】package.xml が見つかりません: {manifest}")
                continue
            self.after(0, self.show_progress, f"[{index}/{total}] 【{alias}】メタデータを取得中...")
            result: tuple[str, Any] | None = None
            warnings: list[str] = []
            empty_notice: str | None = None
            for event_type, payload in metadata_fetcher.retrieve_metadata_stream(
                alias, manifest_path=manifest, cancel_event=self.cancel_event, api_version=api_version
            ):
                if event_type == "log":
                    self.log(f"[{alias}] {payload}")
                elif event_type == "status":
                    self.after(0, self.update_retrieve_status, f"[{index}/{total}] 【{alias}】{payload}")
                elif event_type == "warnings":
                    warnings.extend(payload)
                elif event_type == "diff":
                    details.append(f"【バックアップ差分: {alias}】\n{payload}")
                elif event_type == "empty":
                    empty_notice = payload
                elif event_type == "progress":
                    text = (f"[{index}/{total}] 【{alias}】取得中... {payload['percent']}% "
                            f"({payload['current']}/{payload['total']}) [{payload['meta_type']}]")
                    self.after(0, self.set_progress, int(payload["percent"]), text)
                elif event_type in {"success", "error"}:
                    result = (event_type, payload)
            if self.cancel_event.is_set() and (not result or result[0] != "success"):
                break
            if not result or result[0] != "success":
                detail = result[1] if result else "結果を取得できませんでした。"
                self.log(f"【エラー】{alias} のメタデータ取得に失敗しました。\n{detail}")
                details.append(f"【エラー: {alias}】\n{detail}")
                continue
            destination, _transcript = result[1]
            if empty_notice is not None:
                empty_count += 1
                label = "取得対象0件（警告あり）" if warnings else "取得対象0件"
                detail = f"【{label}: {alias}】\n{empty_notice}\n空の世代フォルダ: {destination}"
                if warnings:
                    detail += "\n\n【警告の詳細】\n" + "\n".join(warnings)
                details.append(detail)
                self.log(detail)
            elif warnings:
                warning_count += 1
                detail = (f"【警告あり完了: {alias}】\n保存先: {destination}\n"
                          "取得できた資材は保存済みです。以下の対象・理由を確認してください。\n"
                          + "\n".join(warnings))
                details.append(detail)
                self.log(detail)
            else:
                success_count += 1
                self.log(f"【成功】{alias} のメタデータ取得が完了しました。\n保存先: {destination}")
        cancelled = self.cancel_event.is_set()
        self.after(0, self.finish_retrieve_batch, success_count, total, cancelled, warning_count, details, empty_count)

    def update_retrieve_status(self, text: str) -> None:
        if self.retrieve_running and not self.cancel_event.is_set():
            self.progress_label.configure(text=text)

    def finish_retrieve_batch(self, success_count: int, total: int, cancelled: bool,
                              warning_count: int = 0, details: list[str] | None = None,
                              empty_count: int = 0) -> None:
        self.retrieve_running = False
        self.hide_progress()
        self.set_main_actions_enabled(True)
        if cancelled:
            summary = (f"メタデータ取得を中止しました。対象: {total} 環境\n"
                       f"中止までの正常完了: {success_count} / 警告あり完了: {warning_count}\n"
                       f"取得対象0件: {empty_count}\n"
                       "一時領域の清掃結果は計測ログを確認してください。")
        else:
            summary = (f"対象: {total} 環境\n正常完了: {success_count}\n"
                       f"警告あり完了: {warning_count}\n取得対象0件: {empty_count}\n"
                       f"エラー: {total - success_count - warning_count - empty_count}")
        title = "中止完了" if cancelled else "一括取得完了"
        level = ("info" if cancelled else "error" if total - success_count - warning_count - empty_count > 0
                 else "warning" if warning_count else "success" if success_count else "info")
        self.log(f"【{title}】\n{summary}", level=level)
        if details:
            self.show_retrieve_details(title, summary, details)
        else:
            messagebox.showinfo(title, summary)

    def show_retrieve_details(self, title: str, summary: str, details: list[str]) -> None:
        dialog = tk.Toplevel(self)
        dialog.title(title)
        dialog.geometry("850x550")
        dialog.transient(self)
        ttk.Label(dialog, text=summary, padding=12).pack(anchor="w")
        ttk.Label(dialog, text="バックアップ差分・警告・エラーの詳細（選択してコピーできます）", padding=8).pack(anchor="w")
        text = ScrolledText(dialog, wrap="word", padx=10, pady=10, bg=LOG_BG, fg=LOG_COLORS["info"],
                            font=(FONT_FAMILY, 10), spacing1=2, spacing3=4)
        text.pack(fill="both", expand=True, padx=12)
        configure_log_tags(text, FONT_FAMILY)
        insert_details(text, details)
        text.configure(state="disabled")
        ttk.Button(dialog, text="閉じる", command=dialog.destroy).pack(pady=10)

    def cancel_current_task(self) -> None:
        if not self.retrieve_running:
            return
        if not messagebox.askyesno("処理の中止確認", "実行中の処理を停止し、一時フォルダを清掃しますか？"):
            return
        self.cancel_event.set()
        config_manager.cancel_active_process()
        self.progress_label.configure(text="中止要求を送信しています。プロセス終了を待機中...")
        self.log("【中止要求】ユーザーによって処理の中止が要求されました。")

    def on_close(self) -> None:
        if self.package_running:
            messagebox.showinfo("処理中", "一覧取得・Package.xml 作成が完了してから終了してください。")
            return
        if self.retrieve_running:
            if not messagebox.askyesno("終了確認", "取得処理を中止してアプリケーションを終了しますか？"):
                return
            self.cancel_event.set()
            config_manager.cancel_active_process()
        else:
            config_manager.clean_temp_dir()
        self.destroy()


if __name__ == "__main__":
    MemetaApp().mainloop()
