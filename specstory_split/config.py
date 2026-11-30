import dataclasses
import tomllib
from pathlib import Path

from . import Refused

DEFAULT_FILE = Path("~/.config/specstory-split/config.toml")


@dataclasses.dataclass(frozen=True)
class Config:
    limit_bytes: int = 22_020_096
    warn_bytes: int = 16_000_000
    split_bytes: int = 19_000_000
    backup_root: Path = Path("/root/backups")

    def scaled(self, new_limit: int) -> "Config":
        """A lower server limit pulls the warn and split lines down with it."""
        if new_limit >= self.limit_bytes:
            return self
        return dataclasses.replace(
            self, limit_bytes=new_limit,
            warn_bytes=self.warn_bytes * new_limit // self.limit_bytes,
            split_bytes=self.split_bytes * new_limit // self.limit_bytes)


def load_config(path: Path | None) -> Config:
    explicit = path is not None
    path = Path(path) if explicit else DEFAULT_FILE.expanduser()
    if not path.exists():
        if explicit:
            raise Refused(f"config file not found: {path}")
        return Config()
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"config file {path} is not valid TOML: {e}")
    unknown = set(data) - {f.name for f in dataclasses.fields(Config)}
    if unknown:
        raise Refused(f"unknown config keys: {', '.join(sorted(unknown))}")
    if "backup_root" in data:
        data["backup_root"] = Path(data["backup_root"]).expanduser()
    c = Config(**data)
    sizes = (c.warn_bytes, c.split_bytes, c.limit_bytes)
    if not all(type(n) is int for n in sizes) or not 0 < sizes[0] < sizes[1] < sizes[2]:
        raise Refused("config needs whole numbers with 0 < warn_bytes < split_bytes < limit_bytes")
    return c
