"""Made-up Claude Code sessions in a temporary HOME and project."""
import json
import uuid
from pathlib import Path

from specstory_split.paths import Env


def make_env(tmp) -> Env:
    tmp = Path(tmp)
    env = Env(home=tmp / "home", project=tmp / "my_proj.x")
    env.claude_dir.mkdir(parents=True)
    env.project.mkdir(parents=True)
    (env.project / ".specstory" / "history").mkdir(parents=True)
    return env


def new_sid() -> str:
    return str(uuid.uuid4())


def dumps(r) -> str:
    return json.dumps(r, separators=(",", ":"))


def write_jsonl(path: Path, records) -> None:
    path.write_text("".join(dumps(r) + "\n" for r in records))


def session_records(sid, segments, subagents=None, version="2.1.332"):
    subagents = subagents or {}
    out, prev = [], None

    def add(type_, extra, with_uuid=True):
        nonlocal prev
        r = {"type": type_, "sessionId": sid, "version": version,
             "timestamp": f"2026-11-01T00:{len(out) // 60:02d}:{len(out) % 60:02d}.000Z", **extra}
        if with_uuid:
            r["uuid"] = str(uuid.uuid4())
            r["parentUuid"] = prev
            prev = r["uuid"]
        out.append(r)
        return r

    for n, size in enumerate(segments):
        if n:
            tail = prev
            b = add("system", {"subtype": "compact_boundary", "compactMetadata": {
                "trigger": "manual",
                "preservedSegment": {"headUuid": tail, "tailUuid": tail},
                "preservedMessages": {"uuids": [tail], "allUuids": [tail]}}})
            b["parentUuid"] = None
            b["logicalParentUuid"] = tail
        add("user", {"message": {"role": "user", "content": f"SECRET-SENTINEL segment {n} mentions {sid}"}})
        tool = f"toolu_{n}_{sid[:8]}"
        add("assistant", {"message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tool, "name": "Bash", "input": {}}]}})
        agents = [a for a, s in subagents.items() if s == n]
        add("user", {"message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool, "content": "x" * size + "".join(f" agentId: {a}" for a in agents)}]}})
        add("mode", {"mode": "normal"}, with_uuid=False)
        out.append({"type": "file-history-snapshot", "snapshot": {"n": n}})  # no sessionId, no uuid
    return out


def make_session(env, sid, segments, subagents=None, version="2.1.332") -> Path:
    subagents = subagents or {}
    path = env.transcript(sid)
    write_jsonl(path, session_records(sid, segments, subagents, version))
    sdir = env.session_dir(sid)
    (sdir / "subagents").mkdir(parents=True)
    (sdir / "tool-results").mkdir()
    (sdir / "tool-results" / "r1.txt").write_text("result")
    (sdir / "custom-title.json").write_text('{"title":"t"}')
    for a in subagents:
        write_jsonl(sdir / "subagents" / f"agent-{a}.jsonl", [
            {"type": "user", "sessionId": sid, "uuid": str(uuid.uuid4()), "parentUuid": None, "isSidechain": True},
            {"type": "assistant", "sessionId": sid, "uuid": str(uuid.uuid4()), "parentUuid": None, "isSidechain": True}])
        (sdir / "subagents" / f"agent-{a}.meta.json").write_text('{"agentType":"x"}')
    return path


def tree_hash(*roots) -> dict:
    import hashlib
    out = {}
    for root in roots:
        for p in sorted(Path(root).rglob("*")):
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir"
    return out


def fake_proc(root, pid, comm, cwd, argv0=None, exe="/usr/bin/x"):
    d = Path(root) / str(pid)
    d.mkdir(parents=True)
    (d / "comm").write_text(comm + "\n")
    (d / "cmdline").write_bytes((argv0 or comm).encode() + b"\0")
    (d / "exe").symlink_to(exe)
    if cwd is not None:
        (d / "cwd").symlink_to(cwd)
    return d
