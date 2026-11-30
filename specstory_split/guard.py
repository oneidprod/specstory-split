"""Could any Claude process be using this project's sessions? An open file handle is not
the test: an idle Claude may hold none."""
import os
from pathlib import Path


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _link(path: Path) -> str | None:
    try:
        return os.readlink(path)
    except OSError:
        return None


def blocking(env, proc_root: Path = Path("/proc")) -> list[str]:
    """Reasons not to modify sessions. Empty means safe; "cannot tell" is a reason."""
    try:
        entries = [p for p in Path(proc_root).iterdir() if p.name.isdigit()]
    except OSError:
        return [f"cannot list processes in {proc_root}"]
    project = os.path.realpath(env.project)
    reasons = []
    for p in entries:
        comm = _read(p / "comm").strip()
        argv0 = _read(p / "cmdline").split(b"\0")[0]
        exe = _link(p / "exe") or ""
        if not (comm == b"claude" or os.path.basename(argv0) == b"claude" or "/claude/versions/" in exe):
            continue
        cwd = _link(p / "cwd")
        if cwd is None:
            if (p / "comm").exists():
                reasons.append(f"Claude process {p.name}: cannot read its working directory")
        elif os.path.realpath(cwd) == project or os.path.realpath(cwd).startswith(project + os.sep):
            reasons.append(f"Claude process {p.name} is running in this project")
    return reasons
