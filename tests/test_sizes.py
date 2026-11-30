import os, tempfile, unittest

from specstory_split import sizes, transcript
from specstory_split.specstory import Specstory
from specstory_split.synclog import SessionLog
from tests.fake_specstory import Fake
from tests.fixtures import make_env, make_session, new_sid


class SizesTest(unittest.TestCase):
    def test_estimate_errs_high_on_observed(self):
        for raw, md, logged in ((9615692, 1948492, 15258021), (19688121, 3722557, 30618555)):
            e = sizes.estimate(raw, md)
            self.assertGreaterEqual(e.total, logged)
            self.assertLess(e.total, logged * 1.05)
            self.assertFalse(e.actual)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)
        self.sid = new_sid()
        self.path = make_session(self.env, self.sid, [100, 100], {"abc123def": 1})
        self.fake = Fake(tmp.name)
        self.fake.set(md={self.sid: 1000})
        self.ss = Specstory(str(self.fake.exe))

    def test_raw_includes_whole_subagent_files(self):
        t = transcript.load(self.path)
        sub = (self.env.session_dir(self.sid) / "subagents" / "agent-abc123def.jsonl").stat().st_size
        self.assertEqual(sizes.raw_bytes(self.env, t), transcript.uuid_bytes(t.lines, t.records) + sub)

    def test_fresh_log_gives_actual_and_stale_log_estimates(self):
        os.utime(self.path, (1000, 1000))
        for f in (self.env.session_dir(self.sid) / "subagents").iterdir():
            os.utime(f, (1000, 1000))
        fresh = SessionLog(total=555, md=5, sizes_time=2000.0)
        self.assertEqual(sizes.measure(self.env, self.sid, fresh, self.ss), sizes.Size(555, 5, True))
        os.utime(self.env.session_dir(self.sid) / "subagents" / "agent-abc123def.jsonl", (3000, 3000))
        got = sizes.measure(self.env, self.sid, fresh, self.ss)
        self.assertEqual((got.md, got.actual), (1000, False))
        self.assertEqual(sizes.measure(self.env, self.sid, None, self.ss), got)
