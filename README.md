# specstory-split

SpecStory Cloud re-uploads a whole session on every sync and rejects a request over a size
limit. This warns before a Claude Code session gets there, and splits it into smaller
sessions when needed. Python 3.11+, standard library only.

## Commands
Run from the project directory (or pass `--project DIR`). Outside any Claude session of
that project: the tool will not modify sessions while one is running there.

| Command | What it does |
|-|-|
| `specstory-split run [--resume ID]` | Check, run `specstory run claude`, and after you exit: sync, split changed sessions that are too big, sync again |
| `specstory-split check` | Report each session's upload size. Changes nothing. Exit 0 all ok, 1 something to look at, 2 error |
| `specstory-split split ID` | Show the cuts, ask, then split. Does not sync |
| `specstory-split auto` | Sync, split only sessions rejected as too large (413), sync again |

`check`, `auto` and `run` render sessions locally with cloud sync off. `auto` and `run`
also run `specstory sync claude`, which **uploads every session of the project that
SpecStory finds out of date**.

After a split, the **last part** is the one to resume; the command is printed. Part 1
keeps the old id and is no longer the latest.

## Sizes
Upload size = raw transcript + markdown + session data. Limit 22,020,096 bytes (it was
29,360,128 before; if the server reports a lower one, the lines scale down). Warn at
16,000,000, split at 19,000,000. Change them in `~/.config/specstory-split/config.toml`:

    limit_bytes = 22020096
    warn_bytes = 16000000
    split_bytes = 19000000
    backup_root = "/root/backups"

`actual` comes from SpecStory's log. `estimate` is meant to err high: 2 to 3% over on two
large sessions, but far over on some older ones, so `check` can say `split` for a session
that uploads fine. `run` and `auto` do not split a session just because it is large;
only one changed during the run (`run`) or rejected with a 413 (`run`, `auto`).

## What stops a split (nothing is changed)
- A Claude process is running in the project, or that cannot be determined. This includes
  another terminal or SSH login. Only this machine is checked.
- Claude Code outside 2.1.x or SpecStory outside 2.17.x: `--allow-unknown` overrides.
- No compaction point gives parts under the split line. Running `/compact` now and then
  gives the tool places to cut.
- An unexpected file in the session directory, a damaged line, mixed session ids, a
  subagent whose launch cannot be found, or too little disk space.

## Backups and restoring by hand
Every split first copies the session to `<backup_root>/claude-session-<id>/` and checks
the copy. Backups are never deleted: remove old ones yourself.

A failed or interrupted split is restored automatically. `kill -9` or a power cut during
install cannot be caught. To restore: close Claude, then

    P=~/.claude/projects/<project path with every non-alphanumeric character as ->
    B=/root/backups/claude-session-<id>
    cp $B/<id>.jsonl $P/<id>.jsonl
    cp -a $B/session-dir/. $P/<id>/

and delete the new parts' `.jsonl` files and directories if any exist. A leftover
`~/.claude/specstory-split-staging-*` directory can be deleted.

## What this depends on
The file layout, record fields and log lines were observed with Claude Code 2.1.x and
SpecStory 2.17.0. Neither documents them. A change inside those version series would not
be caught by the version check, only by the other checks, which may not catch everything.
File history stays with the first part, so rewinding may not work in later parts.

## Install (optional)
    ln -s /root/specstory-split/bin/specstory-split /usr/local/bin/

## Tests
    python3 -m unittest discover -s tests -v

## Donate
If you find this useful, tips are appreciated:

| Coin | Address |
|-|-|
| LTC | `LWpuHQUGw3qZg8MCHYGgTPRZ3a1i8jc5u3` |
| BTC | `bc1qw0t40dunylgtz9kgfylwxac3a8vwp70cgrga5r` |
| SOL | `up9YvW6ewNati5fmmDjGHzFbq8UkSbHPccoDNzijk3G` |
| POL | `0x5198f52fA768294ae66f0cB75A98DCc895a36F2E` |
| DOGE | `DJAg2fTzS5vN3yXDPn5gGPz9JSmzJn3cXD` |
