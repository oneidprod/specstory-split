"""check, split, auto and run. Prints ids, sizes and reasons; never transcript contents."""
import argparse
import sys
from pathlib import Path

from . import Refused, sizes, split, synclog, transcript
from .config import load_config
from .paths import Env, resolve_session
from .specstory import Specstory

CONFIRMED = ("uploaded", "skipped")


class Tool:
    def __init__(self, env, ss, cfg, allow_unknown, proc_root):
        self.env, self.ss, self.cfg = env, ss, cfg
        self.allow_unknown, self.proc_root = allow_unknown, proc_root
        self.kept = []  # (ids, backup) of every split that is now in place

    def whole_log(self):
        return synclog.parse(synclog.read_since(self.env.debug_log, 0))

    def row(self, sid, entry):
        """(state, text) for one session."""
        try:
            size = sizes.measure(self.env, sid, entry, self.ss)
        except (Refused, OSError) as e:
            return "error", f"{sid[:8]}  cannot measure: {e}"
        if entry and entry.outcome == "too_large":
            state = "rejected"
        elif size.total >= self.cfg.split_bytes:
            state = "split"
        elif size.total >= self.cfg.warn_bytes:
            state = "warn"
        else:
            state = "ok"
        kind = "actual" if size.actual else "estimate"
        return state, f"{sid[:8]}  {size.total / 1e6:6.1f} MB  {kind:8}  {state}"

    def check(self, only_problems=False) -> int:
        try:
            version = self.ss.version()
        except Refused as e:
            version = None
            print(f"warning: {e}")
        log, states = self.whole_log(), []
        for sid in self.env.sessions():
            state, text = self.row(sid, log.get(sid))
            states.append(state)
            if not (only_problems and state == "ok"):
                print(text)
            if version and state != "error":
                try:
                    odd = split.unknown_versions(transcript.load(self.env.transcript(sid)), version)
                except (Refused, OSError):
                    continue
                if odd and not (only_problems and state == "ok"):
                    print(f"          warning: not tested with {', '.join(odd)}")
        if not states:
            print(f"no sessions in {self.env.claude_dir}")
        if "error" in states:
            return 2
        return 1 if any(s != "ok" for s in states) else 0

    def split_one(self, sid, cfg, confirm=None):
        try:
            result = split.execute(self.env, sid, cfg, self.ss, allow_unknown=self.allow_unknown,
                                   confirm=confirm, proc_root=self.proc_root,
                                   installed=lambda ids, saved: self.kept.append((ids, saved)))
        except (Refused, OSError) as e:
            print(f"{sid[:8]}: not split: {e}")
            return None
        print(f"{sid[:8]}: split into {len(result.ids)} parts: {', '.join(result.ids)}")
        print(f"  backup (verified): {result.backup}")
        for note in result.notes:
            print(f"  {note}")
        print(f"  resume with: specstory-split run --resume {result.resume_id}")
        return result

    def split_and_sync(self, candidates, cfg) -> bool:
        """Split each candidate, sync, and confirm every new part. True if all went well."""
        results = [self.split_one(sid, cfg) for sid in candidates]
        good = all(results)
        done = [r for r in results if r]
        if not done:
            return good
        try:
            after = synclog.parse(self.ss.sync(self.env))
        except Refused as e:
            print(f"the split is kept, but the sync failed: {e}")
            for r in done:
                print(f"  backup: {r.backup}")
            return False
        for r in done:
            bad = [(i, after.get(i)) for i in r.ids if not (after.get(i) and after[i].outcome in CONFIRMED)]
            for sid, entry in bad:
                why = entry.error if entry and entry.error else "upload not confirmed in the log"
                print(f"{sid[:8]}: the split is kept, but the upload failed: {why}")
            if bad:
                print(f"  backup: {r.backup}")
                good = False
            else:
                print(f"{r.ids[0][:8]}: sync OK for all parts")
        return good

    def config_for(self, entries) -> object:
        limits = [e.limit for e in entries if e.limit]
        if limits and min(limits) < self.cfg.limit_bytes:
            cfg = self.cfg.scaled(min(limits))
            print(f"the server reports a lower limit, {min(limits)}; splitting under {cfg.split_bytes / 1e6:.1f} MB")
            return cfg
        return self.cfg

    def report_rest(self, handled) -> None:
        log = self.whole_log()
        for sid in self.env.sessions():
            if sid not in handled:
                state, text = self.row(sid, log.get(sid))
                if state != "ok":
                    print(f"{text}  (not split automatically)")

    def auto(self) -> int:
        new = synclog.parse(self.ss.sync(self.env))
        candidates = [s for s in self.env.sessions() if s in new and new[s].outcome == "too_large"]
        failed = [s for s in self.env.sessions() if s in new and new[s].outcome == "error"]
        for sid in failed:
            print(f"{sid[:8]}: upload failed: {new[sid].error}")
        before = set(self.env.sessions())
        silent = [s for s in self.env.sessions() if not (s in new and new[s].outcome)]
        for sid in silent:
            print(f"{sid[:8]}: upload not confirmed: sync reported no result for it")
        if silent and len(silent) == len(before):
            print("no upload was confirmed; is SpecStory signed in and cloud sync on?")
        cfg = self.config_for([new[s] for s in candidates])
        good = self.split_and_sync(candidates, cfg)
        if not candidates and not silent:
            print("nothing was rejected as too large")
        self.report_rest(set(candidates) | (set(self.env.sessions()) - before))
        return 0 if good and not failed and not silent else 2

    def fingerprint(self, sid):
        files = [self.env.transcript(sid), *sizes.subagent_files(self.env, sid)]
        return tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files)

    def run(self, resume) -> int:
        try:
            self.check(only_problems=True)
        except Exception as e:  # a broken check must not stop the agent from starting
            print(f"warning: the check before launch failed ({type(e).__name__})")
        before = {s: self.fingerprint(s) for s in self.env.sessions()}
        offset = self.env.debug_log.stat().st_size if self.env.debug_log.exists() else 0
        code = self.ss.run(self.env, resume)
        try:
            self.ss.sync(self.env)
            new = synclog.parse(synclog.read_since(self.env.debug_log, offset))
            changed = [s for s in self.env.sessions() if self.fingerprint(s) != before.get(s)]
            log = self.whole_log()
            candidates, good = [], True
            for sid in changed:
                entry = new.get(sid)
                if entry and entry.outcome == "error":
                    print(f"{sid[:8]}: upload failed: {entry.error}")
                    good = False
                state, text = self.row(sid, log.get(sid))
                if state == "error":
                    print(text)
                    good = False
                elif state == "split" or (entry and entry.outcome == "too_large"):
                    print(text)
                    candidates.append(sid)
                    continue
                elif state == "warn":
                    print(f"{text}  (consider starting a fresh session)")
                if not (entry and entry.outcome in (*CONFIRMED, "error", "too_large")):
                    print(f"{sid[:8]}: upload not confirmed: the log has no result for it")
                    good = False
            cfg = self.config_for([new[s] for s in candidates if s in new])
            good = self.split_and_sync(candidates, cfg) and good
        except (Refused, OSError) as e:
            print(f"after the session, specstory-split failed: {e}")
            return 2
        return code if good else 2


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", type=Path, help="project directory (default: current)")
    common.add_argument("--config", type=Path, help="config file (TOML)")
    common.add_argument("--allow-unknown", action="store_true", help="split even with untested tool versions")
    parser = argparse.ArgumentParser(prog="specstory-split",
                                     description="Keep Claude Code sessions under SpecStory Cloud's upload limit.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", parents=[common], help="report upload sizes; changes nothing")
    one = commands.add_parser("split", parents=[common], help="split one session, after asking")
    one.add_argument("session", help="session id or unique prefix")
    commands.add_parser("auto", parents=[common], help="sync, split what was rejected as too large, sync")
    run = commands.add_parser("run", parents=[common], help="check, run Claude under SpecStory, then split if needed")
    run.add_argument("--resume", help="session id to resume")
    return parser


def _ask(preview: str) -> bool:
    print(preview)
    print("split? [y/N] ", end="", flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def _report_interrupt(kept) -> None:
    def say(text):
        print(text, file=sys.stderr)

    if not kept:
        say("specstory-split: interrupted; no split was completed (an unfinished one is restored from its backup)")
        return
    say("specstory-split: interrupted. A completed split is kept; its upload may not be confirmed.")
    for ids, saved in kept:
        say(f"  {ids[0][:8]} is kept as {len(ids)} parts; backup: {saved}")
        say(f"  resume with: specstory-split run --resume {ids[-1]}")
    say("  any other, unfinished split was restored from its backup")


def main(argv=None, *, env=None, ss=None, proc_root: Path = Path("/proc")) -> int:
    args = _parser().parse_args(argv)
    tool = None
    try:
        env = env or Env(Path.home(), (args.project or Path.cwd()).resolve())
        tool = Tool(env, ss or Specstory(), load_config(args.config), args.allow_unknown, proc_root)
        if args.command == "check":
            return tool.check()
        if args.command == "auto":
            return tool.auto()
        if args.command == "run":
            return tool.run(args.resume)
        result = tool.split_one(resolve_session(env, args.session), tool.cfg, confirm=_ask)
        if result:
            print("not synced yet; run `specstory sync claude` when ready")
        return 0 if result else 2
    except Refused as e:
        print(f"specstory-split: {e}", file=sys.stderr)
        return 2
    except (KeyboardInterrupt, split.Interrupted):
        _report_interrupt(tool.kept if tool else [])
        return 130
    except Exception as e:  # the message could quote transcript contents, so give the type only
        print(f"specstory-split: unexpected error: {type(e).__name__}", file=sys.stderr)
        return 2
