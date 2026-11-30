"""Where Claude Code and SpecStory keep things (observed layout, not a documented one)."""
import dataclasses
import re
from pathlib import Path

from . import Refused

UUID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def encode(project: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(Path(project).absolute()))


@dataclasses.dataclass(frozen=True)
class Env:
    home: Path
    project: Path

    @property
    def claude_dir(self) -> Path:
        return self.home / ".claude" / "projects" / encode(self.project)

    def transcript(self, sid: str) -> Path:
        return self.claude_dir / f"{sid}.jsonl"

    def session_dir(self, sid: str) -> Path:
        return self.claude_dir / sid

    def file_history(self, sid: str) -> Path:
        return self.home / ".claude" / "file-history" / sid

    @property
    def history_dir(self) -> Path:
        return self.project / ".specstory" / "history"

    @property
    def debug_log(self) -> Path:
        return self.project / ".specstory" / "debug" / "debug.log"

    def sessions(self) -> list[str]:
        return sorted(p.stem for p in self.claude_dir.glob("*.jsonl") if UUID_RE.fullmatch(p.stem))


def resolve_session(env: Env, text: str) -> str:
    found = [s for s in env.sessions() if text and s.startswith(text)]
    if len(found) == 1:
        return found[0]
    if found:
        raise Refused(f"'{text}' matches {len(found)} sessions; give more characters")
    raise Refused(f"no session matches '{text}' in {env.claude_dir}")
