"""Verified copies made before any change. Never overwritten, never deleted."""
import filecmp
import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from . import Refused


def _files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return [p for p in path.rglob("*") if p.is_file()] if path.is_dir() else []


def _sources(env, sid):
    return [(env.transcript(sid), f"{sid}.jsonl"), (env.session_dir(sid), "session-dir"),
            (env.file_history(sid), "file-history"), (env.history_dir, "specstory-history"),
            (env.debug_log, "debug.log")]


def make(env, sid: str, cfg, now: datetime) -> Path:
    sources = [(src, name) for src, name in _sources(env, sid) if src.exists()]
    needed = 2 * sum(f.stat().st_size for src, _ in sources for f in _files(src))
    probe = cfg.backup_root
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if free < needed:
        raise Refused(f"not enough free space for the backup and new parts: need {needed / 1e6:.0f} MB, have {free / 1e6:.0f} MB")

    cfg.backup_root.mkdir(parents=True, exist_ok=True)
    base = f"claude-session-{sid}"
    names = [base, f"{base}-{now:%Y%m%d-%H%M%S}"]
    names += [f"{names[1]}-{n}" for n in range(2, 100)]
    for name in names:
        dest = cfg.backup_root / name
        try:
            dest.mkdir(mode=0o700)
            break
        except FileExistsError:
            continue
    else:
        raise Refused(f"cannot pick a free backup directory under {cfg.backup_root}")
    dest.chmod(0o700)

    for src, name in sources:
        if src.is_dir():
            shutil.copytree(src, dest / name, symlinks=True, copy_function=shutil.copy2)
        else:
            shutil.copy2(src, dest / name)
        for f in _files(src):
            copy = dest / name if src.is_file() else dest / name / f.relative_to(src)
            # the debug log can grow while we copy it; it is context, not session history
            if name != "debug.log" and not (copy.is_file() and filecmp.cmp(f, copy, shallow=False)):
                raise Refused(f"backup copy differs from the original: {f}")
    digest = hashlib.sha256((dest / f"{sid}.jsonl").read_bytes()).hexdigest()
    (dest / "SHA256").write_text(f"{digest}  {sid}.jsonl\n")
    return dest


def restore(env, sid: str, backup: Path, new_ids: list[str]) -> None:
    """Put the original session back and remove the new parts. Safe to run again."""
    for new in new_ids:
        if new != sid:
            env.transcript(new).unlink(missing_ok=True)
            shutil.rmtree(env.session_dir(new), ignore_errors=True)
    tmp = env.claude_dir / f".restore-{sid}.tmp"
    shutil.copy2(backup / f"{sid}.jsonl", tmp)
    os.replace(tmp, env.transcript(sid))
    saved, live = backup / "session-dir", env.session_dir(sid)
    staged = env.claude_dir / f".restore-{sid}.dir"
    shutil.rmtree(staged, ignore_errors=True)
    if saved.exists():
        shutil.copytree(saved, staged, symlinks=True)
    shutil.rmtree(live, ignore_errors=True)
    if saved.exists():
        os.rename(staged, live)
