"""A stand-in `specstory` executable. Behaviour comes from a JSON file; calls are recorded."""
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class Fake:
    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.cfg = self.tmp / "fake.json"
        self.calls_file = self.tmp / "calls.jsonl"
        self.exe = self.tmp / "specstory"
        self.exe.write_text(
            f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(REPO)!r})\n"
            f"from tests.fake_specstory import main\nsys.exit(main({str(self.tmp)!r}))\n")
        self.exe.chmod(0o755)
        self.set()

    def set(self, **cfg):
        self.cfg.write_text(json.dumps(cfg))

    def calls(self) -> list:
        if not self.calls_file.exists():
            return []
        return [json.loads(l) for l in self.calls_file.read_text().splitlines()]


def main(tmp) -> int:
    from specstory_split.paths import encode
    tmp = Path(tmp)
    cfg = json.loads((tmp / "fake.json").read_text())
    args = sys.argv[1:]
    with open(tmp / "calls.jsonl", "a") as f:
        f.write(json.dumps({"args": args, "home": os.environ.get("HOME"), "cwd": os.getcwd()}) + "\n")
    if args == ["version"]:
        print(cfg.get("version", "2.17.0 (SpecStory)"))
        return 0
    if "--print" in args:
        sid = args[args.index("-s") + 1]
        path = Path(os.environ["HOME"]) / ".claude" / "projects" / encode(Path.cwd()) / f"{sid}.jsonl"
        if not path.exists() or cfg.get("render_fail"):
            return 1
        md = cfg.get("md", {}).get(sid)
        sys.stdout.write("m" * (md if md is not None else max(1, path.stat().st_size // 10)))
        return 0
    key = "run" if args[0] == "run" else "sync"
    queue = cfg.get(f"{key}_logs", [])  # one block of log text per call
    done = sum(1 for c in map(json.loads, (tmp / "calls.jsonl").read_text().splitlines())
               if c["args"][0] == key and "--print" not in c["args"])
    if key == "run":
        for path, text in cfg.get("run_append", {}).items():
            with open(path, "a") as f:
                f.write(text)
    if done <= len(queue):
        log = Path.cwd() / ".specstory" / "debug" / "debug.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a") as f:
            f.write(queue[done - 1])
    return cfg.get(f"{key}_exit", 0)
