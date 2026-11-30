import hashlib, os, shutil, tempfile, unittest
from collections import namedtuple
from datetime import datetime
from pathlib import Path
from unittest import mock

from specstory_split import Refused, backup
from specstory_split.config import Config
from tests.fixtures import make_env, make_session, new_sid, tree_hash

NOW = datetime(2026, 11, 30, 12, 0, 0)


class BackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)
        self.sid = new_sid()
        make_session(self.env, self.sid, [100, 100], {"abc123def": 1})
        self.env.file_history(self.sid).mkdir(parents=True)
        (self.env.file_history(self.sid) / "f@v1").write_text("v")
        (self.env.history_dir / "h.md").write_text("md")
        self.env.debug_log.parent.mkdir(parents=True)
        self.env.debug_log.write_text("log")
        self.cfg = Config(backup_root=Path(tmp.name) / "backups")

    def test_copies_everything_and_hashes(self):
        b = backup.make(self.env, self.sid, self.cfg, NOW)
        self.assertEqual(b.name, f"claude-session-{self.sid}")
        self.assertEqual(b.stat().st_mode & 0o777, 0o700)
        data = self.env.transcript(self.sid).read_bytes()
        self.assertEqual((b / f"{self.sid}.jsonl").read_bytes(), data)
        self.assertTrue((b / "SHA256").read_text().startswith(hashlib.sha256(data).hexdigest()))
        for rel in ("session-dir/subagents/agent-abc123def.jsonl", "file-history/f@v1", "specstory-history/h.md", "debug.log"):
            self.assertTrue((b / rel).is_file(), rel)

    def test_never_overwrites(self):
        first = backup.make(self.env, self.sid, self.cfg, NOW)
        before = tree_hash(first)
        second = backup.make(self.env, self.sid, self.cfg, NOW)
        third = backup.make(self.env, self.sid, self.cfg, NOW)
        self.assertEqual(len({first, second, third}), 3)
        self.assertEqual(tree_hash(first), before)

    def test_optional_pieces_may_be_absent(self):
        shutil.rmtree(self.env.session_dir(self.sid))
        shutil.rmtree(self.env.file_history(self.sid))
        self.env.debug_log.unlink()
        b = backup.make(self.env, self.sid, self.cfg, NOW)
        self.assertFalse((b / "session-dir").exists())

    def test_low_space_creates_nothing(self):
        usage = namedtuple("u", "total used free")(100, 99, 1)
        with mock.patch("shutil.disk_usage", return_value=usage):
            with self.assertRaisesRegex(Refused, "space"):
                backup.make(self.env, self.sid, self.cfg, NOW)
        self.assertFalse(self.cfg.backup_root.exists())

    def test_bad_copy_refused(self):
        real = shutil.copy2
        def corrupt(src, dst, **kw):
            real(src, dst, **kw)
            if os.fspath(src).endswith("h.md"):
                Path(dst).write_text("xx")
        with mock.patch("shutil.copy2", corrupt):
            with self.assertRaisesRegex(Refused, "differs"):
                backup.make(self.env, self.sid, self.cfg, NOW)

    def test_restore_gives_identical_bytes(self):
        before = tree_hash(self.env.claude_dir)
        b = backup.make(self.env, self.sid, self.cfg, NOW)
        new = new_sid()
        self.env.transcript(self.sid).write_text("mangled\n")
        shutil.rmtree(self.env.session_dir(self.sid) / "subagents")
        self.env.transcript(new).write_text("part\n")
        self.env.session_dir(new).mkdir()
        backup.restore(self.env, self.sid, b, [new])
        self.assertEqual(tree_hash(self.env.claude_dir), before)

    def test_restore_removes_a_session_dir_that_did_not_exist(self):
        shutil.rmtree(self.env.session_dir(self.sid))
        before = tree_hash(self.env.claude_dir)
        b = backup.make(self.env, self.sid, self.cfg, NOW)
        self.env.session_dir(self.sid).mkdir()
        backup.restore(self.env, self.sid, b, [])
        self.assertEqual(tree_hash(self.env.claude_dir), before)
