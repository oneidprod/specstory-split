"""Facts from SpecStory's debug log. Only exact message names at the start of a line count,
because the log also quotes the user's own text."""
import dataclasses
import re
from datetime import datetime
from pathlib import Path

LINE = re.compile(r'^time=(\S+) level=\w+ msg="([^"\\]+)" sessionId=([0-9a-f-]{36}) (.*)$')
API_CALL = "Cloud sync making API call"
SUCCESS = "Cloud sync completed successfully"
SKIPPED = "Session already up-to-date on server (using preloaded sizes), skipping sync"
CHECKING = "Using preloaded size for sync check: local is larger or no SessionData blob"
ERROR = "Cloud sync API returned error"


@dataclasses.dataclass
class SessionLog:
    total: int | None = None
    md: int | None = None
    sizes_time: float | None = None
    server_md: int | None = None
    outcome: str | None = None  # uploaded | skipped | too_large | error
    outcome_time: float | None = None
    limit: int | None = None
    error: str | None = None


def parse(text: str) -> dict[str, SessionLog]:
    out: dict[str, SessionLog] = {}
    for line in text.splitlines():
        m = LINE.match(line)
        if not m or m[2] not in (API_CALL, SUCCESS, SKIPPED, CHECKING, ERROR):
            continue
        when = datetime.fromisoformat(m[1].replace("Z", "+00:00")).timestamp()
        msg, rest = m[2], m[4]
        entry = out.setdefault(m[3], SessionLog())

        def number(key):
            found = re.search(rf"(?:^| ){key}=(\d+)", rest)
            return int(found[1]) if found else None

        if msg == API_CALL:
            # the three sizes come after the free-text fields, so take them from the end
            tail = re.search(r" jsonlSize=(\d+) mdSize=(\d+) sessionDataSize=(\d+) compressedSize=\d+ deviceId=\S+$", " " + rest)
            if tail:
                jsonl, md, data = map(int, tail.groups())
                entry.total, entry.md, entry.sizes_time = jsonl + md + data, md, when
            continue
        if msg in (SKIPPED, CHECKING):
            entry.server_md = number("serverSize")
            if msg == CHECKING:
                continue
            entry.outcome = "skipped"
        elif msg == SUCCESS:
            entry.outcome, entry.error = "uploaded", None
        else:
            status = number("status")
            limit = re.search(r"exceeds (\d+)-byte limit", rest)
            entry.outcome = "too_large" if status == 413 else "error"
            entry.limit = int(limit[1]) if status == 413 and limit else None
            entry.error = f"HTTP {status}"
        entry.outcome_time = when
    return out


def read_since(path: Path, offset: int) -> str:
    path = Path(path)
    if not path.exists():
        return ""
    with open(path, "rb") as f:
        if path.stat().st_size >= offset:
            f.seek(offset)
        return f.read().decode("utf-8", "replace")
