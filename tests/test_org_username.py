import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import config_manager
from ui_helpers import UNKNOWN_USERNAME, combo_width_chars, org_label, org_label_map


class AliasListTests(unittest.TestCase):
    def test_parse_alias_list_reads_alias_and_username(self):
        output = json.dumps({"status": 0, "result": [
            {"alias": "dev", "value": "very.long.user.name+sandbox@example.com.devsandbox"},
            {"alias": "", "value": "ignored@example.com"},
            {"alias": "broken"},
        ]})
        self.assertEqual(config_manager.parse_alias_list(output),
                         {"dev": "very.long.user.name+sandbox@example.com.devsandbox"})

    def test_parse_alias_list_returns_none_for_unusable_output(self):
        for output in ("", "not json", json.dumps({"status": 1}), json.dumps([1])):
            with self.subTest(output=output):
                self.assertIsNone(config_manager.parse_alias_list(output))

    def test_fetch_returns_none_without_cli(self):
        with patch.object(config_manager.shutil, "which", return_value=None):
            self.assertIsNone(config_manager.fetch_alias_usernames())


class UsernameConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(config_manager, "CONFIG_PATH", Path(self.temp.name) / "memeta_config.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_old_config_without_username_loads_as_empty(self):
        config_manager.CONFIG_PATH.write_text(json.dumps({"orgs": {"dev": {"org_alias": "dev"}}}), encoding="utf-8")
        self.assertEqual(config_manager.load_config()["orgs"]["dev"]["username"], "")

    def test_upsert_keeps_existing_username_when_not_given(self):
        config_manager.upsert_org("dev", is_sandbox=True, api_version="60.0", username="a@example.com")
        config = config_manager.upsert_org("dev", is_sandbox=True, api_version="61.0")
        self.assertEqual(config["orgs"]["dev"]["username"], "a@example.com")

    def test_sync_updates_known_aliases_and_keeps_others(self):
        config_manager.upsert_org("dev", is_sandbox=True, api_version="60.0", username="old@example.com")
        config_manager.upsert_org("prod", is_sandbox=False, api_version="60.0", username="prod@example.com")
        config = config_manager.sync_usernames({"dev": "new@example.com", "other": "x@example.com"})
        self.assertEqual(config["orgs"]["dev"]["username"], "new@example.com")
        self.assertEqual(config["orgs"]["prod"]["username"], "prod@example.com")
        self.assertNotIn("other", config["orgs"])
        self.assertEqual(config_manager.load_config()["orgs"]["dev"]["username"], "new@example.com")


class OrgLabelTests(unittest.TestCase):
    def test_label_includes_username_or_unknown(self):
        self.assertEqual(org_label("dev", "a@example.com"), "dev ｜ a@example.com")
        self.assertEqual(org_label("dev", ""), f"dev ｜ {UNKNOWN_USERNAME}")

    def test_label_map_is_sorted_and_maps_back_to_alias(self):
        labels = org_label_map({"b": {"username": "b@example.com"}, "a": {}})
        self.assertEqual(list(labels.values()), ["a", "b"])
        self.assertEqual(labels["b ｜ b@example.com"], "b")

    def test_combo_width_grows_for_long_usernames_within_limits(self):
        class FakeFont:
            def measure(self, text):
                return len(text) * 7

        short = combo_width_chars(FakeFont(), ["dev ｜ a@b.c"])
        long = combo_width_chars(FakeFont(), ["dev ｜ " + "x" * 60 + "@example.com"])
        self.assertEqual(short, 24)
        self.assertGreater(long, 70)
        self.assertEqual(combo_width_chars(FakeFont(), ["x" * 500]), 90)


if __name__ == "__main__":
    unittest.main()
