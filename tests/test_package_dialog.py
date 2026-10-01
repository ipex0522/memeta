"""ウィジェットの代替を使い、画面のコールバックと非同期完了経路を検証する。"""
import contextlib
import unittest
from unittest.mock import Mock, patch

import main


class Variable:
    def __init__(self, value=None, **kwargs):
        self.value = value
    def get(self):
        return self.value
    def set(self, value):
        self.value = value


class Widget:
    def __init__(self, *args, **kwargs):
        self.options = kwargs
        self.content = ""
        self.bindings = {}
        self.protocols = {}
        self.packed = False
        self.animating = False
        self.destroyed = False
    def configure(self, **kwargs):
        self.options.update(kwargs)
    def pack(self, **kwargs):
        self.packed = True
    def pack_forget(self):
        self.packed = False
    def grid(self, **kwargs):
        pass
    def columnconfigure(self, *args, **kwargs):
        pass
    rowconfigure = columnconfigure
    title = columnconfigure
    geometry = columnconfigure
    minsize = columnconfigure
    transient = columnconfigure
    grab_set = columnconfigure
    def bind(self, event, callback):
        self.bindings[event] = callback
    def protocol(self, event, callback):
        self.protocols[event] = callback
    def delete(self, *args):
        self.content = ""
    def insert(self, index, value):
        self.content += value
    def get(self, *args):
        return self.content
    def start(self, *args):
        self.animating = True
    def stop(self):
        self.animating = False
    def after(self, *args):
        return "timer"
    def after_cancel(self, *args):
        pass
    def destroy(self):
        self.destroyed = True


class PackageDialogTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.widgets = []
        self.workers = []
        self.app = Mock()
        self.app.app_config = {"current_org": "org1", "orgs": {
            "org1": {"include_types": ["ApexClass"], "exclude_types": ["Report"]}, "org2": {}}}
        self.app.package_running = False
        self.app.after.side_effect = lambda _delay, callback, *args: callback(*args)
        def factory(*args, **kwargs):
            widget = Widget(*args, **kwargs)
            self.widgets.append(widget)
            return widget
        for name in ("Toplevel",):
            self.stack.enter_context(patch.object(main.tk, name, side_effect=factory))
        self.stack.enter_context(patch.object(main.tk, "StringVar", Variable))
        for name in ("Frame", "Label", "Combobox", "Button", "LabelFrame", "Progressbar"):
            self.stack.enter_context(patch.object(main.ttk, name, side_effect=factory))
        self.text_widgets = []
        def text_factory(*args, **kwargs):
            widget = factory(*args, **kwargs)
            self.text_widgets.append(widget)
            return widget
        self.stack.enter_context(patch.object(main, "ScrolledText", side_effect=text_factory))
        def thread_factory(*args, **kwargs):
            self.workers.append(kwargs["target"])
            return Mock()
        self.thread = self.stack.enter_context(patch.object(main.threading, "Thread", side_effect=thread_factory))
        self.info = self.stack.enter_context(patch.object(main.messagebox, "showinfo"))
        self.error = self.stack.enter_context(patch.object(main.messagebox, "showerror"))
        main.MemetaApp.open_package_window(self.app)
        self.dialog = self.widgets[0]
        self.fetch = next(w for w in self.widgets if w.options.get("text") == "🔍 メタデータタイプ一覧を取得")
        self.generate = next(w for w in self.widgets if w.options.get("text") == "📄 Package.xml を作成する")
        self.bar = next(w for w in self.widgets if w.options.get("mode") == "indeterminate")
        self.combo = next(w for w in self.widgets if "textvariable" in w.options)

    def test_fetch_disables_controls_and_does_not_apply_legacy_type_filters(self):
        with patch.object(main.package_generator, "fetch_org_metadata_types", return_value=(True, {
            "wildcard_types": ["ApexClass", "CustomObject"], "individual_types": ["Report"]})):
            self.fetch.options["command"]()
            self.assertTrue(self.bar.animating)
            self.assertTrue(self.app.package_running)
            self.assertEqual(self.generate.options["state"], "disabled")
            self.assertEqual(self.combo.options["state"], "disabled")
            self.generate.options["command"]()  # callback が直接呼ばれても二重実行しない
            self.assertEqual(len(self.workers), 1)
            self.dialog.protocols["WM_DELETE_WINDOW"]()
            self.assertFalse(self.dialog.destroyed)
            self.workers.pop()()
        self.assertFalse(self.bar.animating)
        self.assertFalse(self.app.package_running)
        self.assertEqual(self.generate.options["state"], "normal")
        self.assertEqual(self.combo.options["state"], "readonly")
        self.assertIn("CustomObject", self.text_widgets[0].content)
        self.assertEqual(self.text_widgets[1].content, "Report")

    def test_fetch_exception_restores_controls(self):
        with patch.object(main.package_generator, "fetch_org_metadata_types", side_effect=RuntimeError("network")):
            self.fetch.options["command"]()
            self.workers.pop()()
        self.assertFalse(self.bar.animating)
        self.assertFalse(self.app.package_running)
        self.assertEqual(self.fetch.options["state"], "normal")
        self.assertIn("network", self.text_widgets[2].content)

    def test_generate_success_and_exception_restore_controls(self):
        for result in ((True, "created"), (False, "failed"), RuntimeError("unexpected")):
            with self.subTest(result=result):
                kwargs = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}
                with patch.object(main.package_generator, "generate_custom_package_xml", **kwargs) as generate:
                    self.generate.options["command"]()
                    self.assertTrue(self.bar.animating)
                    self.workers.pop()()
                    self.assertIn("progress_callback", generate.call_args.kwargs)
                self.assertFalse(self.bar.animating)
                self.assertFalse(self.app.package_running)
                self.assertEqual(self.fetch.options["state"], "normal")
                self.assertEqual(self.text_widgets[0].options["state"], "normal")

    def test_thread_start_failure_restores_controls(self):
        self.thread.side_effect = RuntimeError("cannot start")
        self.generate.options["command"]()
        self.assertFalse(self.bar.animating)
        self.assertFalse(self.app.package_running)
        self.error.assert_called_once()

    def test_switch_org_preserves_edited_selection(self):
        self.text_widgets[0].content = "ApexClass"
        self.combo.options["textvariable"].set("org2")
        self.combo.bindings["<<ComboboxSelected>>"]()
        self.assertEqual(self.text_widgets[0].content, "ApexClass")
        self.assertIn("未確認", self.text_widgets[2].content)

    def test_close_when_idle_and_root_close_guard(self):
        self.dialog.protocols["WM_DELETE_WINDOW"]()
        self.assertTrue(self.dialog.destroyed)
        self.app.package_running = True
        main.MemetaApp.on_close(self.app)
        self.app.destroy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
