"""Reading a transcript and deciding where it can safely be cut. Messages never quote content."""
import dataclasses
import json
from pathlib import Path

from . import Refused


@dataclasses.dataclass
class Transcript:
    sid: str
    lines: list[bytes]
    records: list[dict]


def read_records(path: Path) -> tuple[list[bytes], list[dict]]:
    data = Path(path).read_bytes()
    if not data:
        raise Refused(f"{path.name} is empty")
    lines = data.split(b"\n")
    if lines[-1] != b"":
        raise Refused(f"{path.name} line {len(lines)}: no final newline (cut off mid-write?)")
    lines.pop()
    records = []
    for n, line in enumerate(lines, 1):
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            raise Refused(f"{path.name} line {n}: not a JSON object")
        records.append(record)
    return lines, records


def load(path: Path) -> Transcript:
    path = Path(path)
    lines, records = read_records(path)
    sid = path.stem
    for n, r in enumerate(records, 1):
        if r.get("sessionId", sid) != sid:
            raise Refused(f"{path.name} line {n}: belongs to a different session id")
    return Transcript(sid, lines, records)


def versions(t: Transcript) -> set[str]:
    return {r["version"] for r in t.records if r.get("version")}


def is_boundary(r: dict) -> bool:
    return (r.get("type") == "system" and r.get("subtype") == "compact_boundary"
            and r.get("parentUuid") is None)


def boundaries(t: Transcript) -> list[int]:
    out, seen_uuid = [], False
    for i, r in enumerate(t.records):
        if i and seen_uuid and is_boundary(r):
            out.append(i)
        seen_uuid = seen_uuid or bool(r.get("uuid"))
    return out


def _blocks(records, kind: str, key: str) -> set:
    found = set()
    for r in records:
        message = r.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            found.update(b.get(key) for b in content if isinstance(b, dict) and b.get("type") == kind)
    return found


def _strings(value, path=()):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, path + (k,))
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, path)
    elif isinstance(value, str):
        yield path, value


def _own_link(path) -> bool:
    return path == ("logicalParentUuid",) or (
        path[:1] == ("compactMetadata",) and path[1:2] in (("preservedSegment",), ("preservedMessages",)))


def cut_problem(t: Transcript, i: int) -> str | None:
    """Why cutting before line index i would be unsafe, or None."""
    before, after = t.records[:i], t.records[i:]
    calls_before = _blocks(before, "tool_use", "id")
    if calls_before & _blocks(after, "tool_result", "tool_use_id"):
        return "a tool call would be separated from its result"
    only_before = {r["uuid"] for r in before if r.get("uuid")} - {r.get("uuid") for r in after}
    for n, r in enumerate(after):
        for path, value in _strings(r):
            if value in only_before and not (n == 0 and _own_link(path)):
                return f"line {i + n + 1} refers back across the cut"
    return None


def uuid_bytes(lines, records) -> int:
    return sum(len(line) + 1 for line, r in zip(lines, records) if r.get("uuid"))


def owner_line(t: Transcript, agent_id: str) -> int:
    needle = agent_id.encode()
    for i, line in enumerate(t.lines):
        if needle in line:
            return i
    raise Refused(f"cannot tell which part launched subagent {agent_id}")
