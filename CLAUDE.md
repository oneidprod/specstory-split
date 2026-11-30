# specstory-split -- CLAUDE.md

**This repository is public.** Keep this file and every commit free of hostnames, private
project names, session ids, keys and chat content.

## Project
Warns before a Claude Code session gets too big for SpecStory Cloud's upload limit, and
splits it into smaller sessions. Python 3.11+, standard library only. Usage: `README.md`.
Design: `docs/superpowers/specs/2026-11-30-specstory-split-design.md`.
Plan: `docs/superpowers/plans/2026-11-30-specstory-split.md`.
`GEMINI.md` is a symlink to this file.

Tests: `python3 -m unittest discover -s tests -v` (99 passed on 2026-11-30).

## Safety rules (the tool rewrites chat history)
- Test only on made-up transcripts or copies, under a temporary HOME. Never develop against
  live sessions.
- Cloud sync stays off in tests. Rendering uses `--print --no-cloud-sync`.
- No real upload (`specstory sync` or `run`, or this tool's `auto` or `run`) and no split
  of a real session without the user's explicit OK.
- Never print transcript contents; they can hold secrets. Report line numbers.
- A refusal or failed check leaves the originals byte-identical. Never delete backups.
- The file layout, record fields and log lines are observed, not documented. Recheck them
  when Claude Code or SpecStory changes series (known: 2.1.x and 2.17.x).

## Git
`main` is the long-lived branch. New features go on a short branch; small changes go to
`main`. Test before committing code. Push only with the user's OK.

## Backlog
**Not yet tried for real**
- Splitting a live session with the tool.
- Resuming a part the tool created.
- A real upload through `auto` or `run`.

**Open questions**
- The size estimate can be far above what some older sessions would need: `check` marked
  two as needing a split although sync skipped them as already up to date. How far off it
  is has not been measured.
- A session SpecStory ignores without logging would make `auto` or `run` report "upload not
  confirmed" every time. Not observed.

**Minor issues from the final review**
- `cut_problem` does not check references to earlier tool-call ids in
  `attachment.shell.toolUseId` or `data-flow-records`, though the design says no later
  record may refer back. A hand-split session with such references resumed without trouble.
- Stopping the tool during rendering or staging (SIGTERM, SIGHUP, SIGKILL) can leave a
  `~/.claude/specstory-split-staging-*` directory holding a transcript copy.
- `synclog` keeps an old 413 limit and error after a later skip. Nothing uses them.
- No automated end-to-end test splits an already split part (checked once by hand).

**Release**
- Choose a license (none yet, so reuse is not permitted by default). MIT was suggested.
- Add an "early version" note to the README until the three untried items above are done.
- Optional: install with a symlink (see README).
- Later idea: a scheduled warning, for sessions not started through `run`.

## Session Log

### Session 2 - next

### Session 1 - 2026-11-30 - complete
- Designed and built the tool (wrapper trigger chosen over a hook or a scheduled scan), after
  two manual repairs of oversized sessions.
- Independent review: "ready with fixes". Fixed, tests first: changes made before the backup
  could be dropped from the live session; Ctrl-C after a finished split said it was restored;
  `auto` and `run` could report success with no confirmed upload. The fixes were not re-reviewed.
- On a copy of a real oversized session the tool made the same cut as the manual repair.
- Published publicly with donation addresses in the README.
