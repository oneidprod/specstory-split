import tempfile, unittest

from specstory_split import Refused
from specstory_split.specstory import Specstory
from tests import loglines as L
from tests.fake_specstory import Fake
from tests.fixtures import make_env, make_session, new_sid


class SpecstoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.env = make_env(tmp.name)
        self.sid = new_sid()
        make_session(self.env, self.sid, [100])
        self.fake = Fake(tmp.name)
        self.ss = Specstory(str(self.fake.exe))

    def test_version(self):
        self.assertEqual(self.ss.version(), "2.17.0")

    def test_missing_executable_refused(self):
        with self.assertRaises(Refused):
            Specstory("/nonexistent/specstory").version()

    def test_render_never_enables_cloud(self):
        self.fake.set(md={self.sid: 42})
        self.assertEqual(self.ss.render(self.env, self.sid), b"m" * 42)
        call = self.fake.calls()[-1]
        self.assertIn("--no-cloud-sync", call["args"])
        self.assertIn("--print", call["args"])
        self.assertEqual((call["home"], call["cwd"]), (str(self.env.home), str(self.env.project)))

    def test_render_failure_and_empty_refused(self):
        for cfg in ({"render_fail": True}, {"md": {self.sid: 0}}):
            self.fake.set(**cfg)
            with self.assertRaises(Refused):
                self.ss.render(self.env, self.sid)

    def test_sync_returns_only_new_log_text(self):
        self.env.debug_log.parent.mkdir(parents=True)
        self.env.debug_log.write_text("old\n")
        self.fake.set(sync_logs=[L.ok(self.sid)], sync_exit=1)  # exit code is not the verdict
        self.assertEqual(self.ss.sync(self.env), L.ok(self.sid))
        self.assertEqual(self.fake.calls()[-1]["args"], ["sync", "claude", "--log", "--debug"])

    def test_run_passes_resume_and_returns_code(self):
        self.fake.set(run_exit=7)
        self.assertEqual(self.ss.run(self.env, "abc"), 7)
        self.assertEqual(self.fake.calls()[-1]["args"], ["run", "claude", "--log", "--debug", "--resume", "abc"])
        self.ss.run(self.env, None)
        self.assertNotIn("--resume", self.fake.calls()[-1]["args"])
