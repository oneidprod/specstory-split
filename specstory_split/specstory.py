"""The only module that starts external processes."""
import os
import signal
import subprocess

from . import Refused
from .synclog import read_since


class Specstory:
    def __init__(self, exe: str = "specstory"):
        self.exe = exe

    def _capture(self, args, **kw):
        try:
            return subprocess.run([self.exe, *args], capture_output=True, **kw)
        except OSError as e:
            raise Refused(f"cannot run {self.exe}: {e.strerror}")

    def version(self) -> str:
        done = self._capture(["version"])
        words = done.stdout.decode(errors="replace").split()
        if done.returncode or not words:
            raise Refused("`specstory version` failed")
        return words[0]

    def render(self, env, sid: str) -> bytes:
        """Markdown rendered locally. Cloud sync is always off."""
        done = self._capture(
            ["sync", "claude", "-s", sid, "--print", "--no-cloud-sync", "--no-stats",
             "--no-usage-analytics", "--no-version-check"],
            cwd=env.project, env={**os.environ, "HOME": str(env.home)}, stdin=subprocess.DEVNULL)
        if done.returncode or not done.stdout.strip():
            raise Refused(f"specstory could not render session {sid}")
        return done.stdout

    def sync(self, env) -> str:
        """Sync every session of the project and return what it added to the debug log.
        The log, not the exit code, says what happened to each session."""
        offset = env.debug_log.stat().st_size if env.debug_log.exists() else 0
        self._capture(["sync", "claude", "--log", "--debug"], cwd=env.project, stdin=subprocess.DEVNULL)
        text = read_since(env.debug_log, offset)
        if not text:
            raise Refused("specstory sync wrote nothing to the debug log, so its result is unknown")
        return text

    def run(self, env, resume: str | None) -> int:
        args = [self.exe, "run", "claude", "--log", "--debug"] + (["--resume", resume] if resume else [])
        # A no-op handler (not SIG_IGN, which the child would inherit): Ctrl-C belongs to the agent.
        previous = signal.signal(signal.SIGINT, lambda *_: None)
        try:
            return subprocess.run(args, cwd=env.project).returncode
        except OSError as e:
            raise Refused(f"cannot run {self.exe}: {e.strerror}")
        finally:
            signal.signal(signal.SIGINT, previous)
