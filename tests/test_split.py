import json, os, shutil, signal, tempfile, unittest
from pathlib import Path
from unittest import mock

from specstory_split import Refused, split, transcript
from specstory_split.config import Config
from specstory_split.paths import encode
from specstory_split.specstory import Specstory
from tests import loglines as L
from tests.fake_specstory import Fake
from tests.fixtures import make_env, make_session, new_sid, tree_hash, fake_proc

AGENTS = {"aaa111aaa": 0, "ccc333ccc": 2}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env = make_env(self.tmp)
        self.sid = new_sid()
        make_session(self.env, self.sid, [700_000, 700_000, 700_000], AGENTS)
        self.proc = self.tmp / "proc"
        self.proc.mkdir()
        self.fake = Fake(self.tmp)  # renders transcript size // 10 bytes of markdown
        self.ss = Specstory(str(self.fake.exe))
        # about 2.7 MB estimated: three parts of about 0.9 MB under a 1.2 MB warn line
        self.cfg = Config(limit_bytes=1_600_000, warn_bytes=1_200_000, split_bytes=1_400_000,
                          backup_root=self.tmp / "backups")
        self.original = transcript.load(self.env.transcript(self.sid))
        self.before = tree_hash(self.env.claude_dir)

    def run_split(self, **kw):
        return split.execute(self.env, self.sid, self.cfg, self.ss, proc_root=self.proc, **kw)

    def assert_untouched(self):
        self.assertEqual(tree_hash(self.env.claude_dir), self.before)
        self.assertEqual(list((self.env.home / ".claude").glob("*staging*")), [])


class SplitTest(Base):
    def test_changes_are_only_the_allowed_ones(self):
        sdir = self.env.session_dir(self.sid)
        subs = {p.name: p.read_bytes() for p in (sdir / "subagents").iterdir()}
        result = self.run_split()
        self.assertEqual(len(result.ids), 3)
        self.assertEqual(result.ids[0], self.sid)
        self.assertEqual(result.resume_id, result.ids[-1])
        lines = [self.env.transcript(i).read_bytes().split(b"\n")[:-1] for i in result.ids]
        self.assertEqual(lines[0], self.original.lines[:len(lines[0])])  # exact prefix
        self.assertEqual(sum(map(len, lines)), len(self.original.lines))
        n = len(lines[0])
        for new, part in zip(result.ids[1:], lines[1:]):
            for k, (got_line, old_line) in enumerate(zip(part, self.original.lines[n:])):
                got, old = json.loads(got_line), json.loads(old_line)
                if "sessionId" in old:
                    self.assertEqual(got["sessionId"], new)
                    got["sessionId"] = self.sid
                else:
                    self.assertEqual(got_line, old_line)  # untouched records keep their bytes
                if k == 0:
                    self.assertIsNone(got["logicalParentUuid"])
                    self.assertEqual(set(got["compactMetadata"]), {"trigger"})
                    got["logicalParentUuid"] = old["logicalParentUuid"]
                    got["compactMetadata"] = old["compactMetadata"]
                self.assertEqual(got, old)
            n += len(part)
            self.assertIn(self.sid.encode(), b"\n".join(part))  # text mentioning the old id stays

        first, middle, last = (self.env.session_dir(i) for i in result.ids)
        self.assertEqual(sorted(p.name for p in (first / "subagents").iterdir()),
                         ["agent-aaa111aaa.jsonl", "agent-aaa111aaa.meta.json"])
        self.assertEqual(sorted(p.name for p in (last / "subagents").iterdir()),
                         ["agent-ccc333ccc.jsonl", "agent-ccc333ccc.meta.json"])
        for line, old in zip((last / "subagents" / "agent-ccc333ccc.jsonl").read_bytes().splitlines(),
                             subs["agent-ccc333ccc.jsonl"].splitlines()):
            got = json.loads(line)
            self.assertEqual(got["sessionId"], result.ids[2])
            self.assertEqual({**got, "sessionId": self.sid}, json.loads(old))
        self.assertEqual((last / "subagents" / "agent-ccc333ccc.meta.json").read_bytes(), subs["agent-ccc333ccc.meta.json"])
        for d in (first, middle, last):
            self.assertTrue((d / "custom-title.json").is_file())
        self.assertTrue((first / "tool-results" / "r1.txt").is_file())
        self.assertFalse((middle / "tool-results").exists() or (last / "tool-results").exists())
        self.assertEqual((result.backup / f"{self.sid}.jsonl").read_bytes(), b"\n".join(self.original.lines) + b"\n")
        self.assertEqual(list((self.env.home / ".claude").glob("*staging*")), [])

    def test_surrogates_survive(self):
        path = self.env.transcript(self.sid)
        b = transcript.boundaries(self.original)[1]
        lines = list(self.original.lines)
        lines[b + 1] = lines[b + 1].replace(b"segment 2", b"segment 2 \\ud800 \xc3\xa9")
        path.write_bytes(b"\n".join(lines) + b"\n")
        want = json.loads(lines[b + 1])["message"]
        result = self.run_split()
        found = [json.loads(l) for i in result.ids for l in self.env.transcript(i).read_bytes().splitlines()]
        self.assertIn(want, [r.get("message") for r in found])

    def test_staged_renders_never_enable_cloud(self):
        self.run_split()
        renders = [c for c in self.fake.calls() if "--print" in c["args"]]
        self.assertTrue(all("--no-cloud-sync" in c["args"] for c in renders))
        self.assertEqual(len(renders), 1 + 3 + 3)  # whole, staged, installed
        self.assertTrue(all(c["args"][0] != "run" and "--log" not in c["args"] for c in self.fake.calls()))

    def test_notes_say_what_the_cloud_will_do(self):
        self.env.debug_log.parent.mkdir(parents=True)
        self.env.debug_log.write_text(L.skip(self.sid, server=10_000_000))
        self.assertTrue(any("skipped" in n for n in self.run_split().notes))

    def test_note_when_part_one_must_upload(self):
        self.assertTrue(any("must upload" in n for n in self.run_split().notes))


class RefusalTest(Base):
    def refused(self, pattern, **kw):
        with self.assertRaisesRegex(Refused, pattern) as c:
            self.run_split(**kw)
        self.assertNotIn("SECRET", str(c.exception))
        self.assert_untouched()

    def test_guard(self):
        fake_proc(self.proc, 5, "claude", self.env.project)
        self.refused("Claude process 5")

    def test_unknown_versions(self):
        self.fake.set(version="2.18.0 (SpecStory)")
        self.refused("SpecStory 2.18.0")
        self.assertEqual(len(self.run_split(allow_unknown=True).ids), 3)

    def test_unknown_claude_version(self):
        path = self.env.transcript(self.sid)
        path.write_bytes(path.read_bytes().replace(b'"2.1.332"', b'"3.0.0"'))
        self.before = tree_hash(self.env.claude_dir)
        self.refused("Claude Code 3.0.0")

    def test_declined(self):
        seen = []
        self.refused("declined", confirm=lambda text: seen.append(text) or False)
        self.assertEqual(seen[0].count("MB"), 3)
        self.assertNotIn("SECRET", seen[0])
        self.assertFalse(self.cfg.backup_root.exists())

    def test_no_safe_cut(self):
        self.cfg = Config(limit_bytes=300, warn_bytes=100, split_bytes=200, backup_root=self.cfg.backup_root)
        self.refused("no safe cut")

    def test_staged_render_fails(self):
        real = self.ss.render
        def render(env, sid):
            if env.home != self.env.home:
                raise Refused("could not render")
            return real(env, sid)
        with mock.patch.object(self.ss, "render", render):
            self.refused("could not render")

    def test_part_still_too_big_after_staging(self):
        real = self.ss.render
        def render(env, sid):
            return b"m" * 600_000 if env.home != self.env.home else real(env, sid)
        with mock.patch.object(self.ss, "render", render):
            self.refused("split line")

    def test_unknown_layout(self):
        for rel in ("surprise.bin", "subagents/notes.txt"):
            with self.subTest(rel):
                extra = self.env.session_dir(self.sid) / rel
                extra.write_text("?")
                self.before = tree_hash(self.env.claude_dir)
                self.refused("unexpected")
                extra.unlink()

    def test_foreign_session_id_in_subagent(self):
        p = self.env.session_dir(self.sid) / "subagents" / "agent-ccc333ccc.jsonl"
        p.write_bytes(p.read_bytes().replace(self.sid.encode(), new_sid().encode()))
        self.before = tree_hash(self.env.claude_dir)
        self.refused("different session")

    def test_claude_started_midway_refused(self):
        def confirm(_):
            fake_proc(self.proc, 9, "claude", self.env.project)
            return True
        self.refused("Claude process 9", confirm=confirm)

    def test_change_before_backup_refused(self):
        sdir = self.env.session_dir(self.sid)
        for target, extra in ((self.env.transcript(self.sid), b'{"type":"mode","late":1}\n'),
                              (sdir / "subagents" / "agent-ccc333ccc.jsonl", b'{"type":"user"}\n'),
                              (sdir / "subagents" / "agent-ddd444ddd.jsonl", b'{"type":"user"}\n'),
                              (sdir / "tool-results" / "late.txt", b"late")):
            with self.subTest(target.name):
                saved = target.read_bytes() if target.exists() else None

                def confirm(_):  # the session was resumed and closed while the prompt waited
                    with open(target, "ab") as f:
                        f.write(extra)
                    return True

                with self.assertRaisesRegex(Refused, "changed"):
                    self.run_split(confirm=confirm)
                self.assertTrue(target.read_bytes().endswith(extra))  # the new data is still live
                target.write_bytes(saved) if saved is not None else target.unlink()
                self.assert_untouched()

    def test_live_change_after_backup_refused(self):
        for target in (self.env.transcript(self.sid), self.env.session_dir(self.sid) / "tool-results" / "r2.txt"):
            with self.subTest(target.name):
                saved = target.read_bytes() if target.exists() else None
                from specstory_split import backup
                real = backup.make
                def make(*a):
                    out = real(*a)
                    with open(target, "ab") as f:
                        f.write(b'{"type":"mode"}\n')
                    return out
                with mock.patch.object(backup, "make", make):
                    with self.assertRaisesRegex(Refused, "changed"):
                        self.run_split()
                target.write_bytes(saved) if saved is not None else target.unlink()
                self.assert_untouched()


class InterruptedInstallTest(Base):
    def count_calls(self):
        """How many file operations an install makes, per function."""
        counts = {}
        with tempfile.TemporaryDirectory():
            for name in ("replace", "rename", "unlink"):
                real = getattr(split, "_" + name)
                def spy(*a, _real=real, _n=name):
                    counts[_n] = counts.get(_n, 0) + 1
                    return _real(*a)
                patcher = mock.patch.object(split, "_" + name, spy)
                patcher.start()
                self.addCleanup(patcher.stop)
            self.run_split()
            mock.patch.stopall()
        return counts

    def test_failure_at_each_install_step_restores(self):
        counts = self.count_calls()
        self.assertEqual(set(counts), {"replace", "rename", "unlink"})
        for name, total in counts.items():
            for k in range(total):
                for error in (OSError("disk full"), KeyboardInterrupt(), "sigterm", "sighup"):
                    with self.subTest(name=name, k=k, error=repr(error)):
                        self.setUp()
                        real, seen = getattr(split, "_" + name), []
                        def fail(*a, _real=real, _e=error, _k=k):
                            seen.append(1)
                            if len(seen) == _k + 1:
                                if isinstance(_e, str):
                                    os.kill(os.getpid(), getattr(signal, _e.upper()))
                                else:
                                    raise _e
                            return _real(*a)
                        expected = split.Interrupted if isinstance(error, str) else type(error)
                        with mock.patch.object(split, "_" + name, fail):
                            with self.assertRaises(expected):
                                self.run_split()
                        self.assert_untouched()

    def test_post_install_render_failure_restores(self):
        real, calls = self.ss.render, []
        def render(env, sid):
            calls.append(1)
            if len(calls) == 6:  # second installed part
                raise Refused("could not render")
            return real(env, sid)
        with mock.patch.object(self.ss, "render", render):
            with self.assertRaisesRegex(Refused, "could not render"):
                self.run_split()
        self.assert_untouched()

    def test_signal_handlers_are_put_back(self):
        before = [signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)]
        self.run_split()
        self.assertEqual([signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)], before)
