import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import config_manager
import main
import package_generator
from ui_helpers import DialogProgress, configure_log_tags, insert_details, log_level


class UiHelperTests(unittest.TestCase):
    def test_log_classification_uses_heading_not_body(self):
        for message, expected in (
            ("【エラー】失敗", "error"), ("【警告あり完了: org】", "warning"),
            ("【取得対象0件: org】", "info"), ("【成功】保存済み", "success"),
            ("【取得開始】", "progress"), ("【一括取得完了】\nエラー: 0", "success"),
            ("【バックアップ差分: org】\n注意: 条件の違い", "info")):
            with self.subTest(message=message):
                self.assertEqual(log_level(message), expected)

    def test_log_preserves_text_adds_labels_and_respects_auto_scroll(self):
        app = Mock()
        app.auto_scroll.get.return_value = False
        main.MemetaApp.log(app, "本文\n2行目", level="warning")
        rendered = "".join(call.args[1] for call in app.log_area.insert.call_args_list)
        self.assertIn("[注意] 本文\n2行目", rendered)
        app.log_area.see.assert_not_called()
        app.log_area.configure.assert_called_with(state="disabled")

    def test_worker_log_is_dispatched_without_touching_widgets(self):
        app = Mock()
        with patch.object(main.threading, "current_thread", return_value=object()):
            main.MemetaApp.log(app, "message", "error")
        app.after.assert_called_once_with(0, app.log, "message", "error")
        app.log_area.insert.assert_not_called()

    def test_details_have_color_tags_and_original_labels(self):
        widget = Mock()
        configure_log_tags(widget, "Arial")
        insert_details(widget, ["【バックアップ差分: org】\n【追加: 1件】\nnew.cls\n【削除: 1件】\nold.cls\n【変更: 1件】\nchange.cls"])
        calls = widget.insert.call_args_list
        self.assertTrue(any(call.args[1] == "new.cls\n" and "success" in call.args[2] for call in calls))
        self.assertTrue(any(call.args[1] == "old.cls\n" and "error" in call.args[2] for call in calls))
        self.assertTrue(any(call.args[1] == "change.cls\n" and "warning" in call.args[2] for call in calls))

    def test_progress_lifecycle_and_double_start(self):
        scheduler, frame, label, bar, combo, button, busy = [Mock() for _ in range(7)]
        scheduler.after.return_value = "timer1"
        progress = DialogProgress(scheduler, frame, label, bar, Mock(), [(combo, "readonly"), (button, "normal")], busy)
        with patch("ui_helpers.time.monotonic", return_value=10):
            self.assertTrue(progress.start("一覧取得中"))
            self.assertFalse(progress.start("二重実行"))
        combo.configure.assert_called_with(state="disabled")
        bar.start.assert_called_once_with(10)
        with patch("ui_helpers.time.monotonic", return_value=75):
            progress.set_phase("固有名スキャン中")
        self.assertIn("経過 1分05秒", label.configure.call_args.kwargs["text"])
        progress.stop()
        scheduler.after_cancel.assert_called_once_with("timer1")
        combo.configure.assert_called_with(state="readonly")
        button.configure.assert_called_with(state="normal")
        busy.assert_called_with(False)
        label.reset_mock()
        progress.set_phase("遅延通知")
        progress._tick()
        label.configure.assert_not_called()
        progress.stop()
        bar.stop.assert_called_once()

    def test_legacy_type_settings_survive_api_only_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            raw = {"current_org": "org", "orgs": {"org": {"api_version": "60.0",
                   "include_types": ["ApexClass"], "exclude_types": ["Report"]}}}
            path.write_text(json.dumps(raw), encoding="utf-8")
            with patch.object(config_manager, "CONFIG_PATH", path):
                updated = config_manager.update_org_settings("org", api_version="61.0")
            self.assertEqual(updated["orgs"]["org"]["include_types"], ["ApexClass"])
            self.assertEqual(updated["orgs"]["org"]["exclude_types"], ["Report"])
            self.assertEqual(updated["orgs"]["org"]["api_version"], "61.0")

    def test_generation_reports_phases_without_changing_manifest(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(package_generator, "validate_retrieve_metadata_types", return_value=(True, ["ApexClass", "Report"], [], [], "ok")), \
             patch.object(package_generator, "fetch_individual_metadata_items", return_value=(True, ["folder/Report1"], "ok")):
            path = Path(directory) / "package.xml"
            phases = []
            success, _ = package_generator.generate_custom_package_xml("org", ["ApexClass"], ["Report"],
                output_path=path, progress_callback=phases.append)
            self.assertTrue(success)
            original = path.read_bytes()
            self.assertEqual(phases, ["Salesforce CLI 互換性を検査中...", "固有名をスキャン中 (1/1): Report", "package.xml を保存中..."])
            package_generator.generate_custom_package_xml("org", ["ApexClass"], ["Report"], output_path=path)
            self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
