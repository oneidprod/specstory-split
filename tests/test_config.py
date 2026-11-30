import tempfile, unittest
from pathlib import Path

from specstory_split import Refused
from specstory_split.config import Config, load_config


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        c = load_config(Path("/nonexistent/x.toml")) if False else Config()
        self.assertEqual((c.limit_bytes, c.warn_bytes, c.split_bytes), (22_020_096, 16_000_000, 19_000_000))
        self.assertEqual(c.backup_root, Path("/root/backups"))

    def test_scaled(self):
        c = Config().scaled(11_010_048)
        self.assertEqual((c.limit_bytes, c.warn_bytes, c.split_bytes), (11_010_048, 8_000_000, 9_500_000))
        self.assertEqual(Config().scaled(30_000_000), Config())

    def _load(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text(text)
            return load_config(p)

    def test_file_overrides(self):
        c = self._load('warn_bytes = 1000\nbackup_root = "/tmp/b"\n')
        self.assertEqual((c.warn_bytes, c.backup_root), (1000, Path("/tmp/b")))

    def test_bad_order_rejected(self):
        for text in ("warn_bytes = 19500000\n", "split_bytes = 30000000\n", "warn_bytes = 0\n"):
            with self.assertRaises(Refused):
                self._load(text)

    def test_unknown_key_and_bad_toml_rejected(self):
        for text in ("warn = 1\n", "= nope\n"):
            with self.assertRaises(Refused):
                self._load(text)

    def test_explicit_missing_file_is_an_error(self):
        with self.assertRaises(Refused):
            load_config(Path("/nonexistent/x.toml"))
