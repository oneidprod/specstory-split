# specstory-split: design

Date: 2026-11-30. Size: a project.

## Intent
SpecStory Cloud re-uploads a whole session on every sync and rejects a request over a
size limit. A long Claude Code session then stops syncing. It was repaired by hand twice
(2026-11-15 and 2026-11-30). This tool does that repair, warns
before it is needed, and works for any project on the machine.

## Goals
- `check`: report each session's upload size in the current project. Changes nothing.
- `split <id>`: show the planned cuts, ask, then split.
- `auto`: check, split where needed without asking, sync.
- `run [--resume <id>]`: check, launch `specstory run claude`, and after it exits run `auto`.

## Non-goals
Other agents than Claude Code; a scheduler or Claude Code hook (a scheduled warning may
come later); changing SpecStory or its server; deleting or merging cloud sessions;
printing into a running Claude screen.

## Anti-goals (failure even if it "works")
Losing or corrupting history; rewriting a session that may be open; rewriting sessions
that do not need it; a silent gap in the cloud copy.

## Approaches (trigger for the automatic check)
- **A. Launch wrapper (chosen by the user).** Knows when its own session ended, nothing in
  the background. Misses sessions started another way and may not run after a dropped
  connection; `check` and `split` cover those by hand.
- **B. Claude Code hook.** Keeps the usual command; timing against Claude's and SpecStory's
  last writes is untested.
- **C. Scheduled scan.** Covers every launch method; delayed, and "is it closed?" is harder.

The user also chose all three levels: warn, on demand, automatic.

## Observed facts (from these two repairs; not a documented format)
SpecStory 2.17.0, Claude Code 2.1.332.
- Transcripts: `~/.claude/projects/<project dir with / and _ turned into ->/<id>.jsonl`;
  beside it `<id>/subagents/*.jsonl` + `*.meta.json`, `<id>/tool-results/`, `<id>/custom-title.json`.
  Check the directory name rule against a real directory.
- SpecStory groups records by the `sessionId` inside them, not by file name.
- Error: HTTP 413 "Request body exceeds N-byte limit for text with characters past U+00FF".
  N was 29360128 on 2026-11-15 and 22020096 on 2026-11-30.
- With `--log --debug`, the log has "Cloud sync making API call" lines with `jsonlSize`,
  `mdSize`, `sessionDataSize`, and sync-check lines with `localSize`, `serverSize` (markdown bytes).
- A session is skipped when local markdown is not larger than the server's.
- On 2026-11-15 uploads failed with a three-part total slightly under the limit, so the
  server counts somewhat more than the total.
- `specstory sync claude -s <id> --print --no-cloud-sync` renders markdown locally.
- Transcript size on disk does NOT predict upload size (ratio of the three-part total to
  disk size seen between about 0.36 and 1.41).

## Sizes
- Limit 22,020,096; warn at 16 MB, split at 19 MB (decimal MB of the three-part total).
  All configurable. A 413 naming another limit is reported, and the configured thresholds
  are scaled down to match if it is lower.
- Use actual logged sizes when they match the current transcript; otherwise estimate and
  label it an estimate. The estimate must err high and be tested against logged actuals.

## What gets split automatically
- `run`: only sessions whose transcript changed during that run and are at or over the
  split line, or whose upload got a 413.
- `auto` on its own: it syncs first, then splits only sessions that got a 413.
- Every other large session (for example an old one already uploaded) is only reported.
  `split <id>` can still split it by hand.

## Closed-session rule
Never modify a session unless no Claude process on this machine could be using this
project's sessions (at least: no running `claude` process whose working directory is the
project). An open file handle is not enough: an idle Claude may hold none. If this cannot
be determined, warn only. Re-check right before installing, and confirm the transcript
still equals the backup.

## Splitting
- Cut only at compaction records (`type=system`, `subtype=compact_boundary`, null
  `parentUuid`). No tool call may be separated from its result, and no later record may
  refer to an earlier one except through the boundary record's own links.
- Use the fewest parts, as even as possible, each under the warn line; if that is not
  possible, each under the split line. No safe cut: change nothing and explain.
- Part 1 keeps the original id and is an exact prefix of the original lines. Each later
  part gets a new UUID in the `sessionId` field only (text mentioning the old id stays).
  On its first record, null `logicalParentUuid` and remove `compactMetadata.preservedSegment`
  and `compactMetadata.preservedMessages`.
- A subagent file goes to the part that contains the records that launched it, with its
  `sessionId` rewritten; its meta file goes with it. `tool-results/` stays with the
  original id (records use absolute paths). `custom-title.json` is copied to every part.
  File history is left under the original id (rewinding from later parts may not work).
- Cloud: part 1 is expected to be skipped when its markdown is not larger than the cloud
  copy, which then covers it (overlap with part 2 is accepted). If it is larger it must
  upload and so must fit. Report any case where the cloud would lack content.
- Print the id to resume: the last part.

## Safety
- Before any change, back up to `/root/backups/claude-session-<id>[-<timestamp>]/` (never
  overwrite; location configurable): transcript, session directory, file history,
  `.specstory/history`, debug log. Verify byte for byte; store a SHA-256. Never delete backups.
  Stop if free disk space is too low for the backup and the new parts.
- Build in a staging directory; verify (all lines present, only the listed fields changed,
  every part renders locally) before and after install. If the split or a local check fails,
  restore the originals. If only the upload fails, keep the verified split and report it.
- Stop without changes on anything unexpected: unknown layout, invalid JSON line, mixed
  session ids, a tool version not seen before (warn in `check`, require `--allow-unknown`
  to split).
- Never print transcript contents (they can hold secrets).

## `run` behaviour
Warnings appear only before launch and after exit. It passes `--resume` through and adds
`--log --debug` so real sizes are recorded. It returns the agent's exit code unless its own
step failed. After a split it prints the command to resume the last part.

## Testing
Python 3 standard library only, tests with `unittest`. Use made-up transcripts, or copies
in temporary directories with a temporary home; cloud sync always disabled in tests. A
mocked `specstory` covers sync results (success, skip, 413). The first real upload by the
tool needs the user's OK.

## Choices made by the writer (change any)
Name `specstory-split`, repo `/root/specstory-split`, local only (no remote); Python;
the 16/19 MB lines; the automatic-split rule above; the version check.

## Left to the builder
Code layout, config file format, install method, output wording, the size estimator.
