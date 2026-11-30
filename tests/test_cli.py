import contextlib, io, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from specstory_split.cli import main
from specstory_split.specstory import Specstory
from tests import loglines as L
from tests.fake_specstory import Fake, REPO
from tests.fixtures import make_env, make_session, new_sid, tree_hash, fake_proc


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env = make_env(self.tmp)
        self.proc = self.tmp / "proc"
        self.proc.mkdir()
        self.fake = Fake(self.tmp)
        self.ss = Specstory(str(self.fake.exe))
        self.config = self.tmp / "c.toml"
        self.config.write_text(f'limit_bytes = 1600000\nwarn_bytes = 1200000\nsplit_bytes = 1400000\n'
                               f'backup_root = "{self.tmp / "backups"}"\n')

    def big(self, segments=(700_000,) * 3):  # about 2.7 MB estimated: over the split line
        sid = new_sid()
        make_session(self.env, sid, list(segments))
        return sid

    def small(self):
        sid = new_sid()
        make_session(self.env, sid, [1000, 1000])
        return sid

    def cli(self, *args, answers=""):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch("sys.stdin", io.StringIO(answers)):
            code = main([*args, "--config", str(self.config)], env=self.env, ss=self.ss, proc_root=self.proc)
        self.assertNotIn("SECRET", out.getvalue())
        return code, out.getvalue()

    def split_happened(self, before=1):
        return len(self.env.sessions()) > before

    def test_check_changes_nothing_and_sets_exit_code(self):
        sid = self.small()
        before = tree_hash(self.env.claude_dir)
        code, out = self.cli("check")
        self.assertEqual((code, tree_hash(self.env.claude_dir)), (0, before))
        self.assertIn(sid[:8], out)
        self.assertIn("estimate", out)
        big = self.big()
        code, out = self.cli("check")
        self.assertEqual(code, 1)
        self.assertRegex(out, f"{big[:8]}.*split")

    def test_check_shows_rejected_and_versions(self):
        sid = self.small()
        self.env.debug_log.parent.mkdir(parents=True)
        self.env.debug_log.write_text(L.too_large(sid))
        self.fake.set(version="3.0.0 (SpecStory)")
        code, out = self.cli("check")
        self.assertEqual(code, 1)
        self.assertRegex(out, f"{sid[:8]}.*rejected")
        self.assertIn("SpecStory 3.0.0", out)

    def test_check_lists_unmeasurable_session_and_continues(self):
        bad, good = self.small(), self.small()
        with open(self.env.transcript(bad), "a") as f:
            f.write("{broken")
        code, out = self.cli("check")
        self.assertEqual(code, 2)
        self.assertRegex(out, f"{bad[:8]}.*newline")
        self.assertRegex(out, f"{good[:8]}.*ok")

    def test_split_asks_first(self):
        sid = self.big()
        for answers in ("n\n", ""):
            code, out = self.cli("split", sid[:8], answers=answers)
            self.assertEqual(code, 2)
            self.assertIn("[y/N]", out)
            self.assertFalse(self.split_happened())
        code, out = self.cli("split", sid[:8], answers="y\n")
        self.assertEqual(code, 0)
        self.assertTrue(self.split_happened())
        self.assertIn("specstory-split run --resume ", out)
        self.assertIn(str(self.tmp / "backups"), out)

    def test_split_unknown_id(self):
        code, out = self.cli("split", "nope")
        self.assertEqual(code, 2)
        self.assertIn("'nope'", out)

    def test_auto_splits_only_the_rejected_session(self):
        rejected, uploaded, skipped = self.big(), self.big(), self.big()

        def after(sid_list):
            return "".join(L.ok(s) for s in sid_list)

        self.fake.set(sync_logs=[L.too_large(rejected, limit=1_600_000) + L.api_call(uploaded) + L.ok(uploaded) + L.skip(skipped)])
        new = []
        real = self.ss.sync
        def sync(env):
            ids = set(env.sessions()) - {rejected, uploaded, skipped}
            if ids:
                new.extend(ids)
                return after([rejected, *ids])
            return real(env)
        with mock.patch.object(self.ss, "sync", sync):
            code, out = self.cli("auto")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(new), 2)
        for sid in (uploaded, skipped):
            self.assertRegex(out, f"{sid[:8]}.*not split automatically")
        self.assertEqual(len(list((self.tmp / "backups").iterdir())), 1)

    def test_auto_uses_lower_reported_limit(self):
        sid = self.big()
        self.config.write_text(self.config.read_text().replace("1600000", "3200000")
                               .replace("1200000", "2400000").replace("1400000", "2800000"))
        self.fake.set(sync_logs=[L.too_large(sid, limit=1_600_000), L.ok(sid)])
        code, out = self.cli("auto")
        self.assertIn("1600000", out)
        self.assertTrue(self.split_happened(), out)

    def test_upload_failure_keeps_the_split(self):
        sid = self.big()
        self.fake.set(sync_logs=[L.too_large(sid, limit=1_600_000), L.server_error(sid)])
        code, out = self.cli("auto")
        self.assertEqual(code, 2)
        self.assertTrue(self.split_happened())
        self.assertIn("HTTP 500", out)
        self.assertIn(str(self.tmp / "backups"), out)
        self.assertIn("not confirmed", out)  # the new parts got no result line

    def test_one_refusal_does_not_stop_the_others(self):
        stuck, fine = self.big((2_000_000,)), self.big()
        self.fake.set(sync_logs=[L.too_large(stuck, limit=1_600_000) + L.too_large(fine, limit=1_600_000)])
        code, out = self.cli("auto")
        self.assertEqual(code, 2)
        self.assertIn("no safe cut", out)
        self.assertTrue(self.split_happened(2), out)

    def test_blocked_guard_only_warns(self):
        sid = self.big()
        fake_proc(self.proc, 4, "claude", self.env.project)
        self.fake.set(sync_logs=[L.too_large(sid, limit=1_600_000)])
        code, out = self.cli("auto")
        self.assertEqual(code, 2)
        self.assertIn("Claude process 4", out)
        self.assertFalse(self.split_happened())

    def test_run_splits_only_changed_large_sessions(self):
        changed, unchanged = self.big(), self.big()
        small = self.small()
        extra = '{"type":"mode"}\n'
        self.fake.set(run_exit=3, run_append={str(self.env.transcript(changed)): extra,
                                              str(self.env.transcript(small)): extra},
                      sync_logs=[L.skip(unchanged)])
        code, out = self.cli("run", "--resume", changed)
        self.assertEqual(code, 2, out)  # the sync after the split wrote nothing
        self.assertIn("sync failed", out)
        self.assertEqual([c["args"][-2:] for c in self.fake.calls() if c["args"][0] == "run"], [["--resume", changed]])
        self.assertTrue(self.split_happened(3), out)
        self.assertEqual(len(list((self.tmp / "backups").iterdir())), 1)
        self.assertEqual(next((self.tmp / "backups").iterdir()).name, f"claude-session-{changed}")

    def test_run_with_a_successful_split_returns_the_agents_code(self):
        changed = self.big()
        self.fake.set(run_exit=3, run_append={str(self.env.transcript(changed)): '{"type":"mode"}\n'})
        calls = []

        def sync(env):
            calls.append(1)
            if len(calls) == 1:
                return "nothing relevant\n"
            return "".join(L.ok(s) for s in env.sessions())

        with mock.patch.object(self.ss, "sync", sync):
            code, out = self.cli("run")
        self.assertEqual(code, 3, out)
        self.assertIn("sync OK", out)
        self.assertIn("specstory-split run --resume ", out)

    def test_run_returns_the_agents_code(self):
        self.small()
        self.fake.set(run_exit=7, sync_logs=["time=2026-01-01T00:00:00.000Z level=INFO msg=\"x\"\n"])
        code, out = self.cli("run")
        self.assertEqual(code, 7, out)

    def test_run_reports_its_own_failure(self):
        self.small()
        code, out = self.cli("run")  # sync writes nothing: result unknown
        self.assertEqual(code, 2)
        self.assertIn("unknown", out)

    def test_interrupt_after_a_finished_split_says_it_is_kept(self):
        sid = self.big()
        calls = []

        def sync(env):
            calls.append(1)
            if len(calls) == 1:
                return L.too_large(sid, limit=1_600_000)
            raise KeyboardInterrupt

        with mock.patch.object(self.ss, "sync", sync):
            code, out = self.cli("auto")
        self.assertEqual(code, 130)
        last = out[out.index("interrupted"):]
        self.assertIn("is kept", last)
        self.assertTrue(any(f"--resume {i}" in last for i in self.env.sessions() if i != sid))
        self.assertIn(str(self.tmp / "backups"), last)
        self.assertNotIn("restored", last.split("\n")[0])

    def test_interrupt_during_install_says_nothing_was_split(self):
        sid = self.big()
        from specstory_split import split
        with mock.patch.object(split, "_rename", side_effect=KeyboardInterrupt):
            code, out = self.cli("split", sid, answers="y\n")
        self.assertEqual((code, self.env.sessions()), (130, [sid]))
        self.assertIn("no split was completed", out)
        self.assertNotIn("is kept", out)

    def test_auto_without_any_sync_result_is_not_success(self):
        self.small()
        self.fake.set(sync_logs=['time=2026-01-01T00:00:00.000Z level=INFO msg="x"\n'])
        code, out = self.cli("auto")
        self.assertEqual(code, 2, out)
        self.assertIn("not confirmed", out)
        self.assertNotIn("nothing was rejected", out)

    def test_auto_with_one_session_unconfirmed(self):
        done, silent = self.small(), self.small()
        self.fake.set(sync_logs=[L.skip(done)])
        code, out = self.cli("auto")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, f"{silent[:8]}.*not confirmed")
        self.assertNotRegex(out, f"{done[:8]}.*not confirmed")

    def test_run_warns_when_a_changed_session_has_no_result(self):
        sid = self.small()
        self.fake.set(run_append={str(self.env.transcript(sid)): '{"type":"mode"}\n'},
                      sync_logs=['time=2026-01-01T00:00:00.000Z level=INFO msg="x"\n'])
        code, out = self.cli("run")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, f"{sid[:8]}.*not confirmed")

    def test_unexpected_error_hides_details(self):
        self.small()
        with mock.patch("specstory_split.sizes.measure", side_effect=KeyError("SECRET")):
            code, out = self.cli("check")
        self.assertEqual(code, 2)
        self.assertIn("KeyError", out)

    def test_entry_points_start(self):
        for cmd in ([sys.executable, str(REPO / "bin" / "specstory-split")], [sys.executable, "-m", "specstory_split"]):
            done = subprocess.run([*cmd, "--help"], capture_output=True, text=True, cwd=REPO)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("auto", done.stdout)
