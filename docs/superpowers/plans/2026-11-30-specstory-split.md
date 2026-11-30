# specstory-split Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a command that warns when a Claude Code session nears SpecStory Cloud's upload limit and splits it safely, on demand or after a wrapped run.

**Architecture:** small stdlib modules: read-only facts (paths, transcript, sync log, sizes), pure decisions (cut planner, process guard), then one transaction (backup, build in staging, verify, install, restore). Only `specstory.py` starts external processes.

**Tech Stack:** Python 3.11 standard library only (`tomllib`, `unittest`).

**Spec:** `docs/superpowers/specs/2026-11-30-specstory-split-design.md`

## Global Constraints
- Standard library only. Test command: `python3 -m unittest discover -s tests -v`.
- Tests use a temporary HOME, project, backup root and `/proc` root, and a fake `specstory` executable. They never touch `/root/.claude` and never enable cloud sync.
- Limit `22_020_096`; warn `16_000_000`; split `19_000_000` bytes of the three-part total.
- Never print transcript contents, including in errors and test failures on real data (report line numbers).
- A refusal or failed local check leaves the originals byte-identical. Backups are never overwritten or deleted.
- Real-data checks work on copies only. No real upload without the user's OK.
- Plan's choice: a "known version" means major.minor, Claude Code `2.1` and SpecStory `2.17`.
- Commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. No remote, no push.

## Review Focus
1. A session id that is missing, an ambiguous prefix, or a project with no sessions: clear message, nothing changed (Task 1).
2. A transcript with a partial or invalid last line after a crash: refused with the line number (Task 2).
3. A failure, Ctrl-C or SIGTERM midway through install: originals restored, no new part files left (Task 6).
4. Claude starting in the project after the first check: caught by the re-check right before install (Task 6).
5. Splitting a part produced by an earlier split (its first line is a boundary): never an empty part, works again (Task 4).

## Files
| File (under `specstory_split/`) | Job |
|-|-|
| `config.py`, `paths.py` | thresholds; where things live |
| `transcript.py` | parse, validate, cut safety, subagent ownership |
| `synclog.py`, `sizes.py`, `specstory.py` | log facts; upload size; external commands |
| `planner.py` | choose cuts |
| `guard.py` | is it safe to modify? |
| `backup.py`, `split.py` | backup/restore; build, verify, install |
| `cli.py`, `__main__.py` | `check`, `split`, `auto`, `run` |

Also `bin/specstory-split`, `README.md`, `tests/fixtures.py` and one test file per module.

---

### Task 1: Scaffold, config, paths
**Files:** `config.py`, `paths.py`, `__init__.py`, `tests/fixtures.py`, `tests/test_config.py`, `tests/test_paths.py`, `.gitignore`

**Produces:**
- `Config(limit_bytes, warn_bytes, split_bytes, backup_root: Path)`; `load_config(path: Path|None) -> Config` (TOML, same key names; default file `~/.config/specstory-split/config.toml`, may be absent; require `0 < warn < split < limit`, unknown key is an error); `Config.scaled(new_limit: int) -> Config` (lower limit scales warn and split by `new/limit`; otherwise unchanged).
- `Refused(Exception)` in `__init__.py`: every deliberate stop.
- `encode(project: Path) -> str`: each non-alphanumeric character of the absolute path becomes `-`.
- `Env(home, project)` with `claude_dir`, `transcript(sid)`, `session_dir(sid)`, `file_history(sid)` (`home/.claude/file-history/<sid>`), `history_dir`, `debug_log` (`project/.specstory/debug/debug.log`), `sessions() -> list[str]` (top-level UUID `.jsonl` files only); `resolve_session(env, text) -> str` (full id or unique prefix).
- `fixtures.make_env(tmp) -> Env`; `fixtures.make_session(env, sid, segments: list[int], subagents: dict[str,int] = {}, version="2.1.332") -> Path`: `segments[i]` is the approximate uuid-record bytes between boundaries; `subagents` maps agent id to the segment that launches it. Records include user/assistant with a matched tool_use/tool_result pair per segment, some records without `uuid` or `sessionId`, and boundaries shaped as in the spec (`logicalParentUuid`, `preservedSegment`, `preservedMessages` pointing back).

- [ ] **Step 1:** tests: `test_encode`: `/root/a_b/c.d` -> `-root-a-b-c-d`. `test_scaled`: `scaled(11_010_048)` gives warn 8_000_000, split 9_500_000; `scaled(30_000_000)` equals the original. `test_bad_order_rejected`. `test_resolve`: full id and unique prefix resolve; missing, ambiguous and empty project each raise `Refused` naming the text.
- [ ] **Step 2:** run, expect FAIL (import error).
- [ ] **Step 3:** implement.
- [ ] **Step 4:** run, expect PASS. **Step 5:** commit `feat: config and paths`.

### Task 2: Transcript reading and cut safety
**Files:** `transcript.py`, `tests/test_transcript.py`

**Produces:**
- `Transcript(sid, lines: list[bytes], records: list[dict])`; `load(path) -> Transcript` (lines exclude the newline). Refuses: missing final newline, invalid or non-object line, any `sessionId` other than the file's.
- `versions(t) -> set[str]`; `boundaries(t) -> list[int]` (spec's boundary definition, index > 0, with a `uuid` record before it).
- `cut_problem(t, i) -> str|None`: reason cutting before line `i` is unsafe: (a) a `tool_result` at or after `i` whose `tool_use` is before, or a `tool_use` before `i` answered at or after it; (b) any string value, at any depth, in records `>= i` equal to a uuid that exists only before `i`, except on record `i` the paths `logicalParentUuid`, `compactMetadata.preservedSegment.*`, `compactMetadata.preservedMessages.*`.
- `uuid_bytes(lines, records) -> int` (length + 1 of lines whose record has `uuid`).
- `owner_line(t, agent_id: str) -> int`: first line containing the id (file `agent-<id>.jsonl`); none -> `Refused`.

- [ ] **Step 1:** tests, one per rule: `test_partial_last_line_refused` and `test_invalid_json_refused` (message has the line number, not the content); `test_mixed_session_ids_refused`; `test_boundaries_skip_index_zero`; `test_clean_boundary_has_no_problem`; `test_split_tool_pair_blocks`; `test_back_reference_blocks` (a later `parentUuid`, and a nested one); `test_boundary_own_links_allowed`; `test_owner_line` and its refusal.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat: transcript parsing and cut safety`.

### Task 3: Sync log, sizes, external commands
**Files:** `synclog.py`, `sizes.py`, `specstory.py`, `tests/test_synclog.py`, `tests/test_sizes.py`, `tests/test_specstory.py`, `tests/fake_specstory.py`

**Produces:**
- `parse(text) -> dict[str, SessionLog]`; `SessionLog(total: int|None, md: int|None, sizes_time: float|None, server_md: int|None, outcome: str|None, outcome_time: float|None, limit: int|None)`; `outcome` in `uploaded|skipped|too_large|error`, latest wins. Keys on these `msg` values: `Cloud sync making API call` (`jsonlSize`+`mdSize`+`sessionDataSize`), `Cloud sync completed successfully`, `Session already up-to-date on server (using preloaded sizes), skipping sync` (`serverSize`), `Using preloaded size for sync check: local is larger or no SessionData blob` (`serverSize`), `Cloud sync API returned error` (`status=413` -> `too_large`, limit from `exceeds (\d+)-byte limit`). Ignore every other line (user text appears in the log). `read_since(path, offset) -> str`: whole file if it is now shorter than offset.
- `Size(total: int, md: int, actual: bool)`; `raw_bytes(env, t) -> int` = `uuid_bytes` of the transcript plus the full size of every subagent `.jsonl`; `estimate(raw: int, md: int) -> Size` = `raw + md + ceil(2.1*md)`; `measure(env, sid, log, ss) -> Size`: logged total if `sizes_time >=` the newest mtime of transcript and subagents, else estimate from a local render.
- `Specstory(exe="specstory")`: `version() -> str`; `render(env, sid) -> bytes` (`sync claude -s SID --print --no-cloud-sync --no-stats --no-usage-analytics --no-version-check`, cwd project, `HOME=env.home`; nonzero or empty -> `Refused`); `sync(env) -> str` (`sync claude --log --debug`, returns new log text; success is judged from the log, not the exit code); `run(env, resume: str|None) -> int` (`run claude --log --debug [--resume ID]`, inherited terminal; wrapper ignores SIGINT while waiting).

- [ ] **Step 1:** tests: parse sanitized copies of the real lines: 413 gives `too_large`, limit 22020096; skip gives `server_md` 2477425; API call 9347074+1948492+3962455 gives total 15258021. A user message quoting "413" changes nothing. `test_estimate_errs_high_on_observed`: `estimate(raw, md).total >= logged` for (raw, md, logged) = (9615692, 1948492, 15258021) and (19688121, 3722557, 30618555). Stale log falls back to estimate (`actual=False`). `test_render_never_enables_cloud` asserts the fake's argv has `--no-cloud-sync`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS.
- [ ] **Step 5:** manual check, no upload: render one real session from a temporary HOME holding only a copy of it. Expect markdown on stdout, no cloud line, and no change under `/root/.claude` or `.specstory`. If it fails, stop and report: Task 6's pre-install render depends on it.
- [ ] **Step 6:** commit `feat: sync log, size estimate, specstory commands`.

### Task 4: Cut planner
**Files:** `planner.py`, `tests/test_planner.py`

**Consumes:** `transcript.boundaries`, `cut_problem`, `uuid_bytes`, `owner_line`.
**Produces:** `plan_cuts(t, subagent_sizes: dict[str,int], total: int, cfg) -> list[int]` (sorted cut line indices). A segment's size is `total * (its uuid bytes + subagent bytes it owns) / (all of both)`. Only boundaries with no `cut_problem` qualify. Take the smallest part count (at least 2) whose parts can all be `< warn`, minimizing the largest part; if no count achieves that, the same with `< split`; else raise `Refused` giving the smallest achievable largest part. A small dynamic program over candidates, not brute force.

- [ ] **Step 1:** tests (segment sizes in MB, no subagents, total = sum): `[8,4,4,8]`, total 24 -> one cut in the middle; `[7,7,7,7,7]`, total 35 -> exactly 3 parts, each `< 16`; `[17,5]` -> falls back to the split line; `[20,5]` -> `Refused`; unsafe middle boundary is not chosen; subagent weight moves the cut; `test_resplit_of_a_later_part` (first line is a boundary) yields no empty part.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat: cut planner`.

### Task 5: Guard and backup
**Files:** `guard.py`, `backup.py`, `tests/test_guard.py`, `tests/test_backup.py`

**Produces:**
- `blocking(env, proc_root=Path("/proc")) -> list[str]`; empty means safe. A Claude process: `comm == "claude"`, or `argv[0]` basename `claude`, or `exe` under `/claude/versions/`. It blocks if its real cwd is the project or inside it. Unreadable cwd of a Claude process, or unreadable `proc_root`, also returns a reason. A process that vanished is skipped.
- `make(env, sid, cfg, now: datetime) -> Path`: `<backup_root>/claude-session-<sid>`, adding `-YYYYmmdd-HHMMSS` if taken; mode 0700; contents `<sid>.jsonl`, `session-dir/`, `file-history/`, `specstory-history/`, `debug.log` (optional ones when present), `SHA256`; verified byte for byte. Refuses first if free space is below twice the bytes to copy.
- `restore(env, sid, backup: Path, new_ids: list[str])`: remove new parts' transcripts and directories, restore the transcript and session directory atomically.

- [ ] **Step 1:** tests with a fake proc tree: same cwd blocks; subdirectory blocks; other project does not; unreadable cwd blocks; non-Claude ignored. Backup: copies identical and hash correct; second backup gets a new directory and leaves the first; low space (patched `shutil.disk_usage`) refuses and creates nothing; `restore` after mangling gives identical bytes.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat: closed-session guard and backups`.

### Task 6: The split transaction
**Files:** `split.py`, `tests/test_split.py`

**Consumes:** everything above.
**Produces:**
- `Part(sid, lines: list[bytes], subagents: list[str])`; `build(t, cuts, owners, new_ids) -> list[Part]` with exactly the spec's changes; unchanged records keep their original bytes; changed ones use `json.dumps(ensure_ascii=False, separators=(",", ":"))` encoded with `surrogatepass`.
- `verify(t, parts)`: line count equals the original; part 1 is its exact prefix; reverting the allowed fields gives records equal to the originals; same for subagent files; every subagent in exactly one part.
- `execute(env, sid, cfg, ss, *, allow_unknown=False, confirm: Callable[[str], bool]|None=None, proc_root=Path("/proc"), now=None) -> Result(ids: list[str], backup: Path, resume_id: str, notes: list[str])`.

Order: known versions (else need `allow_unknown`) -> guard -> load -> measure -> plan -> `confirm(preview)` (preview: line, timestamp, estimated MB per part) -> backup -> build + verify into a staging HOME -> render each staged part and require `estimate < split` -> guard again and live files equal backup -> install -> verify installed files and render each. Any exception from the start of install, including `KeyboardInterrupt` and SIGTERM (mapped to an exception for this span), calls `restore` and re-raises. New parts are installed before part 1 is replaced (`os.replace`). Staging is always removed. A note says whether part 1 will be skipped (`md <= server_md`; the cloud copy covers it, with overlap) or must upload.

- [ ] **Step 1:** tests: `test_changes_are_only_the_allowed_ones` (3 parts, subagents in parts 1 and 3); ids: new ones only in `sessionId`, text mentioning the old id kept; `custom-title.json` in every part, `tool-results` only in the original. `test_refusals_change_nothing` (guard, unknown version, declined confirm, no safe cut, staged render fails, part still too big): tree hash unchanged. `test_failure_at_each_install_step_restores` (inject `OSError`, `KeyboardInterrupt` at each `os.replace`/move and at the post-install render): tree hash unchanged and no new ids left. `test_claude_started_midway_refused` (confirm callback adds a fake process). `test_live_change_after_backup_refused`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat: split transaction with restore`.

### Task 7: Commands
**Files:** `cli.py`, `__main__.py`, `bin/specstory-split`, `tests/test_cli.py`

**Produces:** `main(argv: list[str], *, env=None, ss=None, proc_root=Path("/proc")) -> int`. Options `--project` (default cwd), `--config`, `--allow-unknown`.
- `check`: one row per session: short id, MB, `actual|estimate`, `ok|warn|split|rejected`, plus version warnings. Exit 0 all ok, 1 any other state, 2 error. A session that cannot be measured is listed with the reason; the others are still shown.
- `split <id>`: `execute` with a `[y/N]` prompt (EOF means no).
- `auto`: `ss.sync`; split only sessions whose outcome in that new log is `too_large`, using the scaled config when it names a lower limit (and report it); sync again after any split; report other sessions at or over warn.
- `run [--resume ID]`: record each transcript's and subagent's (mtime, size); run `check` output; `ss.run`; candidates are changed sessions that are `>= split` or got a 413 in the new log; split them, sync, report. Return the agent's exit code, or 2 if the tool's own step failed. Print `specstory-split run --resume <last part id>`.
- A failed upload after a verified split keeps the split, exits 2, and prints the error and backup path. One session's refusal does not stop the others.

- [ ] **Step 1:** tests with the fake: `check` changes nothing (tree hash) and exit codes; `auto` leaves a large uploaded or skipped session alone and splits the 413 one; `run` splits only a changed large session and leaves an unchanged one; `run` returns the child's code; upload failure keeps the split; blocked guard only warns; a sentinel string placed in a transcript never appears in output.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** PASS. **Step 5:** commit `feat: check, split, auto and run commands`.

### Task 8: Real-data check and README
**Files:** `README.md`

- [ ] **Step 1:** in a temporary HOME and project, copy the backup of a hand-repaired session (transcript, `session-dir/`) into the Claude layout. Run `split` with a temporary backup root and an empty fake proc root, real `specstory` render, never `sync`. Expected: 2 parts, each estimate under 19 MB; compare the cut with the hand repair (line index 5260) and report any difference and why. Confirm by SHA-256 that the source backup is unchanged.
- [ ] **Step 2:** run `check` on a real project (read-only); report how estimates compare with logged sizes.
- [ ] **Step 3:** README: commands, thresholds, what blocks a split, how to restore by hand, observed-format caveat, `ln -s /root/specstory-split/bin/specstory-split /usr/local/bin/` (run only with the user's OK).
- [ ] **Step 4:** full test run, expect PASS. **Step 5:** commit `docs: README`.
