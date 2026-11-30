import tempfile, unittest
from pathlib import Path

from specstory_split.synclog import parse, read_since
from tests import loglines as L

S = "bbbb1111-0000-4000-8000-000000000001"


class SyncLogTest(unittest.TestCase):
    def test_too_large(self):
        e = parse(L.checking(S) + L.too_large(S))[S]
        self.assertEqual((e.outcome, e.limit, e.server_md), ("too_large", 22020096, 2477425))

    def test_skip_gives_server_size(self):
        e = parse(L.skip(S))[S]
        self.assertEqual((e.outcome, e.server_md), ("skipped", 2477425))

    def test_sizes_and_success(self):
        e = parse(L.api_call(S) + L.ok(S))[S]
        self.assertEqual((e.total, e.md, e.outcome), (15258021, 1948492, "uploaded"))
        self.assertGreater(e.outcome_time, e.sizes_time)

    def test_latest_wins_and_other_errors(self):
        e = parse(L.too_large(S) + L.server_error(S, time="2026-12-01T00:00:00.000Z"))[S]
        self.assertEqual(e.outcome, "error")

    def test_user_text_quoting_the_log_changes_nothing(self):
        quoted = L.too_large(S).strip().replace("\\", "\\\\").replace('"', '\\"')
        line = f'time=2026-11-30T18:00:00.000Z level=DEBUG msg="FileSlugFromRootRecord: First user message" sessionId={S} message="{quoted}"\n'
        self.assertIsNone(parse(line + quoted + "\n").get(S, parse("").get(S)))

    def test_read_since(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log"
            self.assertEqual(read_since(p, 0), "")
            p.write_text("abcdef")
            self.assertEqual(read_since(p, 3), "def")
            self.assertEqual(read_since(p, 100), "abcdef")  # shorter than before: restarted
