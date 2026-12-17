import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "reviewer"))
import related  # noqa: E402

PLANS = {"database": {"resource_changes": [
    {"mode": "managed", "address": "aws_db_instance.orders",
     "change": {"actions": ["no-op"], "before": {"identifier": "shop-orders"}, "after": {}}}]}}


class Select(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repos = Path(folder.name)
        for name, code in {"shop-api": "DB = 'shop-orders'", "blog": "print('hello')",
                           "sandbox-api": "DB = 'shop-orders'"}.items():
            (self.repos / name).mkdir()
            (self.repos / name / "app.py").write_text(code)

    def select(self, **settings):
        return related.select(PLANS, self.repos, {**related.DEFAULTS, **settings})

    def test_only_apps_with_a_link_are_picked(self):
        picked, left_out = self.select(exclude=["sandbox-*"])
        self.assertEqual(list(picked), ["shop-api"])
        self.assertEqual(left_out, ["blog"])

    def test_include_limits_what_is_opened(self):
        picked, left_out = self.select(include=["blog"])
        self.assertEqual((picked, left_out), ({}, ["blog"]))

    def test_always_adds_an_app_without_a_link(self):
        picked, _ = self.select(always=["blog"])
        self.assertEqual(picked["blog"], "listed under always")

    def test_a_wrong_name_or_setting_is_an_error(self):
        with self.assertRaises(ValueError):
            self.select(always=["no-such-app"])
        config = self.repos / "reviewer.yml"
        config.write_text("exlude: [x]\n")
        with self.assertRaises(ValueError):
            related.load_config(config)
