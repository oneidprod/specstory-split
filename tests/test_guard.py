import tempfile, unittest
from pathlib import Path

from specstory_split.guard import blocking
from tests.fixtures import make_env, fake_proc


class GuardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)
        self.proc = Path(tmp.name) / "proc"
        self.proc.mkdir()
        (self.proc / "self-not-a-pid").mkdir()
        self.other = Path(tmp.name) / "elsewhere"
        self.other.mkdir()

    def test_nothing_running(self):
        self.assertEqual(blocking(self.env, self.proc), [])

    def test_each_way_of_spotting_claude(self):
        fake_proc(self.proc, 11, "claude", self.env.project)
        fake_proc(self.proc, 12, "node", self.env.project, argv0="/usr/local/bin/claude")
        fake_proc(self.proc, 13, "2.1.332", self.env.project, argv0="x", exe="/root/.local/share/claude/versions/2.1.332")
        reasons = blocking(self.env, self.proc)
        self.assertEqual(len(reasons), 3)
        self.assertIn("11", " ".join(reasons))

    def test_subdirectory_blocks(self):
        sub = self.env.project / "a" / "b"
        sub.mkdir(parents=True)
        fake_proc(self.proc, 11, "claude", sub)
        self.assertTrue(blocking(self.env, self.proc))

    def test_other_project_and_non_claude_do_not_block(self):
        sibling = Path(str(self.env.project) + "-sibling")
        sibling.mkdir()
        fake_proc(self.proc, 11, "claude", self.other)
        fake_proc(self.proc, 12, "claude", sibling)
        fake_proc(self.proc, 13, "bash", self.env.project)
        self.assertEqual(blocking(self.env, self.proc), [])

    def test_unreadable_cwd_blocks(self):
        fake_proc(self.proc, 11, "claude", None)
        self.assertTrue(blocking(self.env, self.proc))

    def test_unreadable_proc_blocks(self):
        self.assertTrue(blocking(self.env, self.proc / "missing"))

    def test_vanished_process_skipped(self):
        (self.proc / "11").mkdir()  # no files left
        self.assertEqual(blocking(self.env, self.proc), [])
