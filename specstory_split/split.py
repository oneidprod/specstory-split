"""The split itself: backup, build in staging, verify, install; restore on any failure."""
import bisect
import contextlib
import dataclasses
import filecmp
import hashlib
import json
import os
import re
import shutil
import signal
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from . import Refused, backup, guard, planner, sizes, synclog, transcript
from .paths import Env

KNOWN = {"Claude Code": "2.1", "SpecStory": "2.17"}  # major.minor
LAYOUT = {"subagents", "tool-results", "custom-title.json"}
AGENT_FILE = re.compile(r"agent-([A-Za-z0-9_-]+?)(\.jsonl|\.meta\.json)")
PRESERVED = ("preservedSegment", "preservedMessages")
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

# the only operations that change live files (named so tests can make each one fail)
_replace, _rename, _unlink = os.replace, os.rename, os.unlink


class Interrupted(BaseException):
    """A termination signal arrived during install."""


@dataclasses.dataclass
class Part:
    sid: str
    lines: list[bytes]
    subagents: list[str]


@dataclasses.dataclass
class Result:
    ids: list[str]
    backup: Path
    resume_id: str
    notes: list[str]


def unknown_versions(t, specstory_version: str) -> list[str]:
    def known(tool, v):
        return v.split(".")[:2] == KNOWN[tool].split(".")

    found = [("Claude Code", v) for v in sorted(transcript.versions(t))] or [("Claude Code", "(none recorded)")]
    found.append(("SpecStory", specstory_version))
    return [f"{tool} {v}" for tool, v in found if not known(tool, v)]


def _changed(line: bytes, record: dict, old: str, new: str, first: bool) -> bytes:
    if record.get("sessionId") != old and not first:
        return line
    r = json.loads(line)
    if r.get("sessionId") == old:
        r["sessionId"] = new
    if first:
        r["logicalParentUuid"] = None
        for key in PRESERVED:
            r.get("compactMetadata", {}).pop(key, None)
    text = json.dumps(r, ensure_ascii=False, separators=(",", ":"))
    try:
        return text.encode()
    except UnicodeEncodeError:  # lone surrogates: escape everything rather than write bad UTF-8
        return json.dumps(r, separators=(",", ":")).encode()


def build(t, cuts: list[int], owners: dict[str, int], new_ids: list[str]) -> list[Part]:
    edges = [0, *cuts, len(t.lines)]
    parts = []
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        sid = t.sid if n == 0 else new_ids[n - 1]
        lines = t.lines[a:b] if n == 0 else [
            _changed(t.lines[i], t.records[i], t.sid, sid, i == a) for i in range(a, b)]
        agents = sorted(x for x, line in owners.items() if bisect.bisect_right(cuts, line) == n)
        parts.append(Part(sid, lines, agents))
    return parts


def _reverted(got: dict, old: dict, old_sid: str, new_sid: str, first: bool) -> bool:
    """True if `got` differs from `old` only in the fields we are allowed to change."""
    got = dict(got)
    if old.get("sessionId") == old_sid:
        if got.get("sessionId") != new_sid:
            return False
        got["sessionId"] = old_sid
    if first:
        if got.get("logicalParentUuid") is not None:
            return False
        got.pop("logicalParentUuid", None)
        old = {k: v for k, v in old.items() if k != "logicalParentUuid"}
        if "compactMetadata" in old:
            meta = got.get("compactMetadata", {})
            if any(k in meta for k in PRESERVED):
                return False
            old["compactMetadata"] = {k: v for k, v in old["compactMetadata"].items() if k not in PRESERVED}
    return got == old


def verify(t, parts: list[Part], staged: Env, original_dir: Path) -> None:
    """Check the staged files on disk against the originals."""
    def fail(what):
        raise Refused(f"verification failed: {what}")

    written = [transcript.read_records(staged.transcript(p.sid))[0] for p in parts]
    if sum(map(len, written)) != len(t.lines):
        fail("line count differs from the original")
    if written[0] != t.lines[:len(written[0])]:
        fail("part 1 is not an exact prefix")
    n = len(written[0])
    for p, lines in zip(parts[1:], written[1:]):
        for k, line in enumerate(lines):
            if not _reverted(json.loads(line), t.records[n + k], t.sid, p.sid, k == 0):
                fail(f"unexpected change at original line {n + k + 1}")
        n += len(lines)
    seen = []
    for p in parts:
        for agent in p.subagents:
            seen.append(agent)
            for suffix in (".jsonl", ".meta.json"):
                old = original_dir / "subagents" / f"agent-{agent}{suffix}"
                new = staged.session_dir(p.sid) / "subagents" / old.name
                if not old.exists():
                    continue
                if suffix == ".meta.json" or p.sid == t.sid:
                    if not filecmp.cmp(old, new, shallow=False):
                        fail(f"subagent file {old.name} differs")
                    continue
                before, after = transcript.read_records(old)[1], transcript.read_records(new)[1]
                if len(before) != len(after) or not all(
                        _reverted(a, b, t.sid, p.sid, False) for a, b in zip(after, before)):
                    fail(f"subagent file {old.name} has an unexpected change")
    present = [m[1] for f in (original_dir / "subagents").glob("*") if (m := AGENT_FILE.fullmatch(f.name)) and m[2] == ".jsonl"]
    if sorted(seen) != sorted(present):
        fail("not every subagent ended up in exactly one part")


def _agents(env: Env, sid: str) -> list[str]:
    """Subagent ids, after checking the session directory holds only what we understand."""
    sdir = env.session_dir(sid)
    if not sdir.exists():
        return []
    for entry in sdir.iterdir():
        if entry.name not in LAYOUT:
            raise Refused(f"unexpected entry in the session directory: {entry.name}")
    names = []
    for f in sorted((sdir / "subagents").glob("*")):
        if not (f.is_file() and AGENT_FILE.fullmatch(f.name)):
            raise Refused(f"unexpected entry in subagents/: {f.name}")
        names.append(AGENT_FILE.fullmatch(f.name).groups())
    agents = [a for a, suffix in names if suffix == ".jsonl"]
    orphans = {a for a, _ in names} - set(agents)
    if orphans:
        raise Refused(f"unexpected subagent file without a transcript: {sorted(orphans)[0]}")
    for a in agents:
        for r in transcript.read_records(sdir / "subagents" / f"agent-{a}.jsonl")[1]:
            if r.get("sessionId", sid) != sid:
                raise Refused(f"subagent {a} belongs to a different session id")
    return agents


def _stage(env: Env, t, parts: list[Part], staged: Env) -> None:
    original = env.session_dir(t.sid)
    mode = env.transcript(t.sid).stat().st_mode & 0o777
    staged.claude_dir.mkdir(parents=True)
    for p in parts:
        path = staged.transcript(p.sid)
        path.write_bytes(b"\n".join(p.lines) + b"\n")
        path.chmod(mode)
        if p.sid == t.sid or not original.exists():
            if original.exists():  # staged copy of part 1's directory, for rendering and checks
                shutil.copytree(original, staged.session_dir(p.sid))
                moved = {a for other in parts[1:] for a in other.subagents}
                for a in moved:
                    for suffix in (".jsonl", ".meta.json"):
                        (staged.session_dir(p.sid) / "subagents" / f"agent-{a}{suffix}").unlink(missing_ok=True)
            continue
        target = staged.session_dir(p.sid)
        target.mkdir()
        if (original / "custom-title.json").exists():
            shutil.copy2(original / "custom-title.json", target)
        for a in p.subagents:
            (target / "subagents").mkdir(exist_ok=True)
            source = original / "subagents" / f"agent-{a}.jsonl"
            lines, records = transcript.read_records(source)
            (target / "subagents" / source.name).write_bytes(
                b"".join(_changed(l, r, t.sid, p.sid, False) + b"\n" for l, r in zip(lines, records)))
            meta = source.with_name(f"agent-{a}.meta.json")
            if meta.exists():
                shutil.copy2(meta, target / "subagents")


def _same_tree(a: Path, b: Path) -> bool:
    def files(root):
        return {p.relative_to(root) for p in root.rglob("*") if p.is_file()}

    if a.exists() != b.exists():
        return False
    return files(a) == files(b) and all(filecmp.cmp(a / f, b / f, shallow=False) for f in files(a))


def _digests(root: Path) -> dict:
    return {p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def _check_backup(t, session_files: dict, saved: Path) -> None:
    """The parts are built from what was read before the prompt and the render. The backup
    must hold exactly that, or something was added meanwhile and a split would drop it."""
    if ((saved / f"{t.sid}.jsonl").read_bytes() != b"\n".join(t.lines) + b"\n"
            or _digests(saved / "session-dir") != session_files):
        raise Refused("the session changed while the split was being prepared; nothing was modified")


def _check_live(env: Env, sid: str, saved: Path) -> None:
    if not (filecmp.cmp(env.transcript(sid), saved / f"{sid}.jsonl", shallow=False)
            and _same_tree(env.session_dir(sid), saved / "session-dir")):
        raise Refused("the session changed while it was being split; nothing was modified")


def _check_guard(env: Env, proc_root: Path) -> None:
    reasons = guard.blocking(env, proc_root)
    if reasons:
        raise Refused("the session may be open: " + "; ".join(reasons))


@contextlib.contextmanager
def _signals(handler):
    previous = [signal.signal(s, handler) for s in SIGNALS]
    try:
        yield
    finally:
        for s, old in zip(SIGNALS, previous):
            signal.signal(s, old)


def _raise_interrupted(number, frame):
    raise Interrupted(signal.Signals(number).name)


def _install(env: Env, parts: list[Part], staged: Env) -> None:
    old = parts[0].sid
    for p in parts[1:]:  # new parts first: until part 1 is replaced the original is whole
        if env.transcript(p.sid).exists() or env.session_dir(p.sid).exists():
            raise Refused(f"new session id {p.sid} already exists")
        if staged.session_dir(p.sid).exists():
            _rename(staged.session_dir(p.sid), env.session_dir(p.sid))
        _replace(staged.transcript(p.sid), env.transcript(p.sid))
    _replace(staged.transcript(old), env.transcript(old))
    for p in parts[1:]:
        for a in p.subagents:
            for suffix in (".jsonl", ".meta.json"):
                path = env.session_dir(old) / "subagents" / f"agent-{a}{suffix}"
                if path.exists():
                    _unlink(path)


def execute(env: Env, sid: str, cfg, ss, *, allow_unknown: bool = False, confirm=None,
            proc_root: Path = Path("/proc"), now: datetime | None = None, installed=None) -> Result:
    """`installed(ids, backup)` is called once the new parts are in place and verified;
    from then on the split is kept, whatever else happens."""
    t = transcript.load(env.transcript(sid))
    session_files = _digests(env.session_dir(sid))
    unknown = unknown_versions(t, ss.version())
    if unknown and not allow_unknown:
        raise Refused(f"not tested with {', '.join(unknown)}; use --allow-unknown to split anyway")
    _check_guard(env, proc_root)

    agents = _agents(env, sid)
    agent_sizes = {a: (env.session_dir(sid) / "subagents" / f"agent-{a}.jsonl").stat().st_size for a in agents}
    total = sizes.estimated(env, t, ss).total
    cuts = planner.plan_cuts(t, agent_sizes, total, cfg)
    owners = {a: transcript.owner_line(t, a) for a in agents}
    if confirm:
        shares = planner.part_sizes(t, agent_sizes, total, cuts)
        rows = [f"  part {n + 1}: from line {a + 1} ({t.records[a].get('timestamp', 'no time')}), about {s / 1e6:.1f} MB"
                for n, (a, s) in enumerate(zip([0, *cuts], shares))]
        if not confirm("\n".join([f"{sid} would become {len(rows)} parts:", *rows])):
            raise Refused("split declined; nothing changed")

    saved = backup.make(env, sid, cfg, now or datetime.now())
    _check_backup(t, session_files, saved)
    new_ids = [str(uuid.uuid4()) for _ in cuts]
    parts = build(t, cuts, owners, new_ids)
    # same filesystem as the live files, so install is made of renames
    staging = Path(tempfile.mkdtemp(prefix="specstory-split-staging-", dir=env.home / ".claude"))
    try:
        staged = Env(home=staging, project=env.project)
        _stage(env, t, parts, staged)
        verify(t, parts, staged, saved / "session-dir")
        rendered = []
        for n, p in enumerate(parts):
            md = len(ss.render(staged, p.sid))
            size = sizes.estimate(sizes.raw_bytes(staged, transcript.load(staged.transcript(p.sid))), md)
            if size.total >= cfg.split_bytes:
                raise Refused(f"part {n + 1} would still be {size.total / 1e6:.1f} MB, at or over the split line")
            rendered.append(md)
        expected = [staged.transcript(p.sid).read_bytes() for p in parts]

        _check_guard(env, proc_root)
        _check_live(env, sid, saved)
        with _signals(_raise_interrupted):
            try:
                _install(env, parts, staged)
                for p, data in zip(parts, expected):
                    if env.transcript(p.sid).read_bytes() != data:
                        raise Refused("verification failed: an installed transcript differs")
                    ss.render(env, p.sid)
            except BaseException:
                with _signals(signal.SIG_IGN):  # a second Ctrl-C must not stop the restore
                    try:
                        backup.restore(env, sid, saved, new_ids)
                    except BaseException as e:
                        raise Refused(f"RESTORE FAILED ({type(e).__name__}); the originals are in {saved}") from e
                raise
            if installed:
                installed([p.sid for p in parts], saved)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    entry = synclog.parse(synclog.read_since(env.debug_log, 0)).get(sid)
    server = entry.server_md if entry else None
    if server is not None and rendered[0] <= server:
        note = ("part 1 should be skipped by sync: the cloud already holds a longer copy that covers it "
                "(some text will appear in both it and part 2)")
    else:
        note = "part 1 must upload: no longer cloud copy of it is known"
    notes = [note, "file history stays with the first part, so rewinding may not work in later parts"]
    return Result([p.sid for p in parts], saved, parts[-1].sid, notes)
