"""Upload size = raw transcript + markdown + session data. Estimates are meant to err high."""
import dataclasses
import math

from . import transcript
from .paths import Env

SESSION_DATA_PER_MD = 2.1  # observed 1.96 to 2.04


@dataclasses.dataclass(frozen=True)
class Size:
    total: int
    md: int
    actual: bool


def subagent_files(env: Env, sid: str) -> list:
    return sorted((env.session_dir(sid) / "subagents").glob("agent-*.jsonl"))


def raw_bytes(env: Env, t) -> int:
    return transcript.uuid_bytes(t.lines, t.records) + sum(p.stat().st_size for p in subagent_files(env, t.sid))


def estimate(raw: int, md: int) -> Size:
    return Size(raw + md + math.ceil(SESSION_DATA_PER_MD * md), md, False)


def estimated(env: Env, t, ss) -> Size:
    return estimate(raw_bytes(env, t), len(ss.render(env, t.sid)))


def newest_mtime(env: Env, sid: str) -> float:
    return max(p.stat().st_mtime for p in [env.transcript(sid), *subagent_files(env, sid)])


def measure(env: Env, sid: str, log, ss) -> Size:
    if log and log.total is not None and log.sizes_time >= newest_mtime(env, sid):
        return Size(log.total, log.md, True)
    return estimated(env, transcript.load(env.transcript(sid)), ss)
