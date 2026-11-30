import tempfile, unittest
from pathlib import Path

from specstory_split import Refused
from specstory_split.paths import encode, resolve_session
from tests.fixtures import make_env, make_session

A = "aaaa1111-0000-4000-8000-000000000001"
B = "aaaa2222-0000-4000-8000-000000000002"


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = make_env(self.tmp.name)

    def test_encode(self):
        self.assertEqual(encode(Path("/root/a_b/c.d")), "-root-a-b-c-d")

    def test_sessions_only_top_level_uuid_files(self):
        make_session(self.env, A, [10])
        (self.env.claude_dir / "notes.jsonl").write_text("")
        self.assertEqual(self.env.sessions(), [A])

    def test_resolve(self):
        make_session(self.env, A, [10])
        make_session(self.env, B, [10])
        self.assertEqual(resolve_session(self.env, A), A)
        self.assertEqual(resolve_session(self.env, "aaaa2"), B)
        for bad in ("zzzz", "aaaa", ""):
            with self.assertRaisesRegex(Refused, f"'{bad}'"):
                resolve_session(self.env, bad)

    def test_project_without_sessions(self):
        env = make_env(Path(self.tmp.name) / "other")
        env.claude_dir.rmdir()
        self.assertEqual(env.sessions(), [])
        with self.assertRaisesRegex(Refused, "'abc'"):
            resolve_session(env, "abc")
