# CLI reference

> Scope: every command and option, the JSON output contract and every error code.
> Audience: humans and agents looking up a command.
> Language: **English** · [中文](../zh/cli-reference.md)

## Conventions

- Commands are `loopspec <resource> <verb>`, with singular resources: `change`, `plan`, `node`, `gate`, `state`, `fragment`, `profile`. Only `version`, `update`, `init` and `graph` stand alone; the `hook` group is called by AI-tool hooks.
- `-c/--change` names a Change, `-p/--plan` a three-digit Plan number, `-n/--node` a leaf node or Gate path, `-f/--file` a request file relative to the workflow home, `--digest` the digest a human confirmed, `--note` an optional note. `change` commands take the Change name as an argument.
- Every command except `version`, `update`, `init` and `hook` accepts `--home` (default `./loopspec`) and prints a plain-text report by default, or JSON with `--json` (`hook pre-tool-use` speaks the hook protocol and prints JSON only). The CLI is mostly called by an LLM, so the text report is laid out for one to read: sections start with a `=== SECTION ===` line at column zero followed by a prompt paragraph, fields are `key: value` lines that keep the JSON field names (such as `digest`, `archiveId`, `roundId`), and multi-line content such as instructions, templates, state and memory is quoted verbatim as a bounded block: N lines between `--- begin <name> (N lines) ---` and `--- end <name> ---`, every one indented by four spaces, so an end line inside the text only ever appears indented. There is no Markdown and no colour, the bytes do not depend on the terminal, and no untrusted value can open a section or a next step at column zero. When there are commands to run next, the last section is `NEXT STEPS`. `--json` prints the same data as the text report; each command below lists its fields. On failure the text mode prints an `=== ERROR ===` report (`error`, `message`, `fix`) and `--json` prints `{"error": <code>, "message": <text>, "fix": <next action>}`; both exit with status 1, and usage errors exit with status 2. If the text report cannot be rendered (the command has already taken effect), the JSON payload is printed instead with `loopspec: text report unavailable` on stderr, and the exit status is unchanged. `graph` prints plain text for people by default.
- **Skill sync.** Before running, every command that accepts `--home` brings the loopspec skill and command files of the project's configured AI tools in line with this CLI's built-in content (the project root is the workflow home's parent, as `init` uses by default): files with different content are rewritten and missing ones are added; tools without loopspec skills get nothing; only files inside the project root are written, so Codex's global prompts are never touched; a symlink on the way is not followed and only reported. The sync reports on stderr only (`loopspec: synced N skill file(s) …`); the command's output and exit status are unaffected, and a failed sync never breaks the command. These files are managed by the CLI, so hand edits are overwritten. Projects initialised with another root through `init --project-root` are not synced.
- Execution commands (`node`, `gate`, `plan rollback`) act only on the active Plan. Without one they fail with `plan_not_active` and a `fix` naming the next planning step. Every command takes effect in a single write, so an interrupted command leaves the Change as before or as after; rework files still to be archived are moved first by the next writing command.

## loopspec version

Prints the installed version. `--json` prints `{"version": "..."}`.

## loopspec update

```bash
loopspec update [--version <X.Y.Z|X.Y.Z-beta>] [--beta] [--check] [--json]
```

Updates the loopspec CLI itself, the same way `install.sh` does. Which release it targets depends on the options. By default it tracks stable releases only: it downloads the latest release's `checksums.txt` from `https://github.com/mingyuans/LoopSpec/releases/latest/download/checksums.txt` and reads the version from its wheel line. With `--beta` it also considers betas: it reads the tags from the repository's `https://github.com/mingyuans/LoopSpec/releases.atom` feed, ignores any tag that is not `vX.Y.Z` or `vX.Y.Z-beta`, and picks the highest version, beta or stable; if that tag's release answers HTTP 404 (not published yet), up to 3 tags are tried, newest first, while any other failure stops the update; the feed lists only recent releases, and `api.github.com` is never called. With `--version` it targets exactly that release; it accepts `X.Y.Z`, `X.Y.Z-beta` or the package form `X.Y.Zb0`, and maps a beta to its `vX.Y.Z-beta` tag. `--beta` and `--version` cannot be combined (`update_invalid_version`). For a chosen tag it downloads that tag's `checksums.txt` and requires the version in it to match the tag. Without `--version` it compares versions in order, a beta (`1.1.4b0`) sorting below its stable (`1.1.4`), and installs only when the target is newer than the installed version, so it never downgrades: an installed beta newer than the latest stable stays until a newer stable is out. `--version` always installs the given release, even the installed one, and can move to an older release. To install, it downloads the wheel from the release's tag (`v1.2.0`, or `v1.1.4-beta` for package `1.1.4b0`), requires exactly one `checksums.txt` line naming that exact file and a matching SHA256, and installs the verified local file with `uv tool install --force` (or `pipx install --force` when uv is missing). A standalone install (the CLI runs from the PyInstaller build that `install.sh` unpacks) is updated without uv, pipx or Python: it downloads `loopspec-<version>-<platform>.tar.gz` for its own platform (`linux-x64`, `linux-arm64`, `macos-arm64` or `macos-x64`; up to 200 MiB), requires exactly one `checksums.txt` line for that file and a matching SHA256, unpacks it beside the running version, switches the `loopspec` link atomically and keeps only the previous version; only regular files, directories and symlinks that stay inside the archive's `loopspec/` directory are unpacked. A release without that asset fails with `update_verify_failed`, and a failure at any step leaves the working install untouched. There is no option to skip the check. `--check` only reports whether a newer release exists and downloads no wheel; it works with `--beta`. Versions, from the option, the feed or `checksums.txt`, must pass the version check before they are used. Downloads are https only, redirects included, time out after 30 seconds and are capped at 64 KiB for `checksums.txt`, 512 KiB for the feed and 50 MiB for the wheel. The installer runs without a shell. The check guards against corrupted or swapped downloads, not against a compromised release, as with `install.sh`. Prints a human-readable line by default; `--json` prints `{"status", "current", "latest", "installer"}`, where `status` is `up_to_date`, `available` (with `--check`) or `updated`, and `installer` is `uv`, `pipx`, `binary` (a standalone install) or `null` when nothing was installed; the installer's own output then goes to stderr. Options: `--version`, `--beta`, `--check`, `--json`.

## loopspec init

```bash
loopspec init [PATH] [--tools all|none|<ids>] [--project-root <dir>] [--update-resources] [--json]
```

Creates the workflow home at `PATH` (default `./loopspec`): `config.yaml` (`artifacts_dir: changes` and an empty `workflow`), `changes/`, and the built-in `fragments/` and `profiles/`, copying only files that are missing. When `fragments/` or `profiles/` already holds anything, init leaves both alone unless you agree: an interactive terminal asks `[y/N]` (only `y` or `yes` copies), while `--json` and non-interactive runs skip without asking; `--update-resources` copies without asking. Skills, commands and hooks are refreshed either way. `--tools` writes agent Skills and `/lpsx:*` commands for the listed tools; without it, an interactive terminal shows a picker and anything else configures none. `--project-root` sets where tool directories go (default: the parent of the home). When `claude` or `codex` is selected it also merges `loopspec hook pre-tool-use` as a PreToolUse hook into the project config: `.claude/settings.json` for Claude Code (matcher `Edit|MultiEdit|Write|NotebookEdit|Bash`) and `.codex/hooks.json` for Codex (matcher `^apply_patch$|^Bash$`). It only merges: existing keys and hooks stay, the same command is never added twice, and a file that is not a regular file, not valid JSON, or has a malformed `hooks` value is left alone. Codex runs project hooks only after you review and trust them with `/hooks`. Output is a human summary unless `--json` is given; the JSON `resourcesUpdate` field is `installed` or `skipped`, and the `hooks` field gives `{path, status, reason?}` per tool, with `status` one of `created`, `updated`, `unchanged` or `skipped`. It also creates an empty `memory/` directory for cross-Change memory topics; existing topics are never touched and no topic is created.

## loopspec hook pre-tool-use

```bash
loopspec hook pre-tool-use < <hook input JSON>
```

The PreToolUse hook for Claude Code and Codex, configured by `loopspec init`; you do not run it yourself. It reads the hook input (`tool_name`, `tool_input`, `cwd`) from stdin and denies direct LLM writes to an approved Plan's `plan.yaml`:

- Protected file: after resolving symlinks and `..`, a path shaped `<Change>/plans/<NNN>/plan.yaml` whose Change root has `.workflow.yaml` and whose current `meta.status` is `approved`.
- `Edit`, `MultiEdit`, `Write` and `NotebookEdit` are denied on a protected file, and also when the written result has `meta.status: approved` (a new approved plan.yaml, or a draft edited into approved).
- Codex `apply_patch`: denied when an Add, Update, Delete or Move touches a protected file, or when added lines write `status: approved` into a plan.yaml.
- `Bash`: denied when a protected file is a redirection target or appears in a command other than a read-only one (`cat`, `grep`, `head`, `git diff/log/show`, `yq` without `-i`, `loopspec`, ...; `sed` never counts as read-only, nor do `git --output` or `rg --pre`). It follows `cd`, expands globs (including ones without the text `plan.yaml`, such as `pl?n.yaml` or `*`), and treats unbalanced quotes by the paths they mention. This is a heuristic guardrail, not a security boundary; the `plan.yaml` digest check stays the second line of defence.

A denial prints `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": ...}}` on stdout; the reason points to a revision with `plan validate` + `plan approve -f`, or `plan archive` and replanning with the human's consent. Otherwise it prints nothing and exits 0, including on input that is not valid JSON or a tool it does not guard. The rule is to deny what it can detect and let through what it cannot, so normal tool calls are never blocked: input over 64 MiB, analysis over 10 seconds, an analysis error, or a plan.yaml that cannot be read or parsed all let the call through; `bash -c` scripts nested more than 8 deep are not unpacked further, and the rest of the command is still checked. Draft and archived Plans, `request.yaml`, `state.md` and artifacts are not restricted, and the CLI's own writes to `plan.yaml` never pass through the hook. No options.

## loopspec change new

```bash
loopspec change new <change> [--json]
```

Creates an unplanned Change: `.workflow.yaml` (format 4, no Plan, no baseline), a sectioned `state.md` template (background, goals and boundaries, decisions, open questions, references and, at the end, the engine's Plan records) and `plans/`. Nothing is compiled or executable. Re-running on an existing Change returns it with `reusedChange: true`. Options: `--json`, `--home`.

## loopspec change status

```bash
loopspec change status <change> [--json]
```

By default prints a plain-text report for an LLM to read: sections start with a `=== SECTION ===` line at column zero, with no Markdown, no colour and the same bytes on every terminal. The section order is fixed: `OVERVIEW`, `STATE RECORDS`, `MEMORY`, `PLANS`, `NODES` (with an active Plan), `GATE FAILURES` (when a Gate failed), `PENDING ROLLBACK` (when a rollback is due) and `NEXT STEPS`, each opening with a short explanation. `STATE RECORDS` quotes the change-level `state.md` and the current Plan's (the active Plan, or the draft while planning) verbatim, each file as a bounded block (`--- begin <change|plan NNN (status)>: <path> (N lines) ---` to `--- end … ---`, every line indented by four spaces) marked as untrusted data; archived Plans' `state.md` is left out, while `PLANS` still lists every Plan. On failure it prints an `=== ERROR ===` report and exits with status 1. `MEMORY` quotes `memory/core.md` and indexes the other topics, marked as untrusted reference data: whole `## ` entries of core up to 8 KiB are quoted (an entry that does not fit is left out, never cut in half), and a truncated core carries an explicit notice to read the rest with `loopspec memory show core`; up to 20 topics are listed with path, hint and size, followed by the `loopspec memory list --offset` entrance when there are more; with no memory the section says `(no memory)`. The `--json` payload carries the same data under `memory`.

With `--json` it returns `status` (`unplanned`, `planning`, `active`, `complete`), `baseline`, `repository`, `activePlan`, `openPlan`, a summary of every Plan, `nextSteps` with every command that can run next, and `parallel`: `true` when `nextSteps` holds two or more independent `node instructions` commands that may run in parallel, otherwise `false`. With an active Plan it adds `plan`, `revision`, `digest`, `nodes` (each with `status`, output paths, `reason` for stale evidence, `gate` details for failures and `taskProgress` for tracked nodes), `instances` (reference summaries) and `pendingRollback`, plus `warnings` when the diff was computed to recheck evidence and ignored paths are not excluded. In every state it also returns `state` (the change-level `state.md`), `planState` (the current Plan's `state.md` with its `plan` number, `null` when unplanned) and `untrustedData` (an untrusted-data notice). `state` and `planState` look like `{path, content, truncated}`: `content` is `null` when the file is missing, an unreadable file (symlink, not a regular file) adds `error: "unreadable"`, and a file over 64 KiB keeps its first and last 32 KiB with `truncated: true`. Options: `--json`, `--home`.

## loopspec change next

```bash
loopspec change next <change> [--json]
```

Same logic as `change status`, returning only `status`, `isComplete`, `node` (the first node to work on), `nodes` (every node behind `nextSteps`: the rollback Gate, the exhausted Gates, or all ready leaves), `parallel` and `nextSteps`. Options: `--json`, `--home`.

## loopspec change history

```bash
loopspec change history <change> [-p <NNN>] [--json]
```

Lists the rework records in `.attempts/` of the active Plan, or of the open or latest Plan, or of the Plan given with `--plan`: `seq`, `kind`, `gate`, `reset`, archived `files`, and for revisions the target digest and revision. Options: `--plan`, `--json`, `--home`.

## loopspec change artifacts

```bash
loopspec change artifacts <change> [--json]
```

Lists every artifact the Change owns, grouped by location (the active Change and any archived copies) and by Plan, archived Plans included. Read-only. Options: `--json`, `--home`.

## loopspec change note

```bash
loopspec change note -c <change> --problem <text> --solution <text> --by <who> [--link <url>] [--json]
```

Records know-how that was settled outside LoopSpec (in a chat channel or a meeting) as one single-line record in the `External conclusions` section of the Change-level `state.md`, under the Change's write lock. A record has the problem that was met and the solution a human gave, who gave it and an optional link, and the date of the day it was written; the dated bullet is `- YYYY-MM-DD [source: <who> (<link>)] problem: ... solution: ...`. Write the solution with its basis, where it applies and what to do next time, and say that a basis was not stated rather than guess it. It is append only: a correction is a new record that refers to the earlier one. Record a distilled summary, never the raw conversation, and never customer sensitive data such as emails, phone numbers, order numbers or tokens; the engine does not inspect the content. The archive memory review reads these records and writes the reusable ones into the project memory.

`--problem` and `--solution` are at most 500 characters each, `--by` at most 64; all are folded to one line and may not contain HTML comment delimiters. `--link` must be an `http(s)` address without spaces, at most 512 characters. A `state.md` from an older template without the section gets it created just before the engine's Plan records; nothing else in the file moves. A Change that does not exist fails with `change_not_found`, an archived one with `change_archived`. Prints `changeName`, `scope`, `plan` (always `null`), `section` (`external`), `path` and the appended `line`. Options: `--change`, `--problem`, `--solution`, `--by`, `--link`, `--json`, `--home`.

## loopspec change archive

```bash
loopspec change archive <change> [--force] [--json]
loopspec change archive --all [--older-than <days>] [--json]
loopspec change archive --confirm <archiveId> --memory updated|none --note <text> [--json]
```

Archiving takes two steps, and the memory review is part of the protocol.

**Step one** (`<change>` or `--all`) re-derives the status, including code evidence and assurance; only a `complete` Change is accepted, and `--force` archives an unfinished Change when the human explicitly abandons it (the result says `forced: true` and that it is archived unfinished). This step archives and deletes nothing (it only finishes rework moves an earlier command left behind). It writes a ticket under `<home>/.cache/archive/` (which ignores itself), bound to each Change directory's content digest and to the memory topics at that moment, and returns: `archiveId`; `changes` (each with `changeName`, `status`, `complete`, `forced`, `source`, `destination`, the `dropped` paths to be deleted, and `inputs`: `stateFiles`, `artifacts`, `artifactsTruncated`, `willBeDeleted`); `memoryReview` (`instructions`, the review guidance plus the memory maintenance procedure, and `memoryIndex`, the current topic index); `nextSteps`. The content digest leaves out directories declared in [`workflow.excluded_paths`](configuration.md): their content is neither read nor counted towards the 20000 entry limit. They still move into the archive with the Change, unchecked, so each such Change lists them in `excluded`; remove them first if they should not be archived. `plans/`, `state.md` and every file outside an excluded directory are always checked. `--all` issues one ticket for every complete Change and lists the others in `skipped` with a reason; with nothing to archive, `archiveId` is `null`. `--older-than` only takes Changes created at least that many days ago.

**Step two** (`--confirm`) requires both `--memory updated|none` and `--note` (one line, not empty, at most 1000 characters, no HTML comment markers), and cannot be combined with a Change name, `--all`, `--force` or `--older-than`. Under the write locks of every Change involved it re-derives the status and compares the content digests (`archive_ticket_stale` if anything changed since step one; run step one again), then checks memory: `updated` needs at least one memory topic changed since step one, `none` needs none changed. When everything passes it first records the review outcome (choice, changed topics, note) as an event in each Change's `state.md`, then moves the Change directory to `archive/<YYYY-MM>/<change>`, and finally deletes the ticket. It returns `archiveId`, `memoryReview` (`memory`, `note`, `changedTopics`) and `archived` (each with `changeName`, `forced`, `moved`, `destination`, `dropped`, and `notDropped` when a deletion failed). If a batch stops part way, the ticket keeps the progress and the same command resumes, skipping Changes already archived.

After a successful move it deletes, for every Plan (archived Plans included), the files that only serve a running Plan instead of keeping them in the archive: the rework records `.attempts/`, the Gate evidence `.gates/`, the round records `.gate-rounds/`, and the PASS/FAIL reports each Gate declares in `plan.yaml` (only under `artifacts/`; other files in the same directory stay and emptied directories are removed). Requirements, design, implementation and other non-Gate outputs are kept. A failed deletion does not undo the archive; a refused or failed move deletes nothing, and a symlinked `.attempts` is refused with `unsafe_path` while the status is re-derived. Options: `--all`, `--older-than`, `--force`, `--confirm`, `--memory`, `--note`, `--json`, `--home`.

## loopspec plan validate

```bash
loopspec plan validate -c <change> -f <request> [--json]
```

Read-only. Without an approved Plan it compiles the request and checks project constraints, returning `spec` and `digest`. With an approved Plan it treats the request as a revision: checks `base_revision` and the freeze rules and returns the new `digest`, `addedInstances` and `rerunNodes` to show the human. Options: `--change`, `--file`, `--json`, `--home`.

## loopspec plan create

```bash
loopspec plan create -c <change> -f <request> [--note <text>] [--json]
```

Compiles the request against the current Fragments and `config.yaml`. With no open Plan it creates the next numbered draft Plan and, the first time, fixes the Change baseline and repository. With an open draft it replaces that draft's `spec` (and `note` when given). With an approved Plan it fails with `plan_active`. A new draft gets a sectioned Plan-level `state.md` template. After a draft is created or replaced it appends one event line to the Plan-level `state.md` (see the [overview](overview.md)); a failed append does not change the result and only adds `warnings: ["state_append_failed: <path>"]` to the output. Options: `--change`, `--file`, `--note`, `--json`, `--home`.

## loopspec plan show

```bash
loopspec plan show -c <change> [-p <NNN>] [--json]
```

Returns `meta`, `spec`, `baseline` and `repository` of the open Plan, or of the Plan given with `--plan`. This is what a human reviews before approval. Options: `--change`, `--plan`, `--json`, `--home`.

## loopspec plan list

```bash
loopspec plan list -c <change> [--json]
```

Lists every Plan with its number, status, revision, note and timestamps. Options: `--change`, `--json`, `--home`.

## loopspec plan approve

```bash
loopspec plan approve -c <change> -p <NNN> --digest <digest> [--json]
loopspec plan approve -c <change> -p <NNN> -f <revision-request> --digest <digest> [--json]
```

Run only after a human explicitly confirmed what they were shown. Without `--file` it approves the draft: it recompiles the draft's flow, requires both the stored and the recompiled digest to equal `--digest`, checks the repository, sets `revision: 1` and makes the Plan active. With `--file` it applies a revision of the active Plan: recompiles the request, requires its digest to equal `--digest`, checks `base_revision` and the freeze rules, archives the re-run nodes' files and replaces `spec`. Repeating an approval that already took effect returns `alreadyApproved: true` and appends nothing. After an approval or revision takes effect it appends one event line to the Plan-level `state.md` (see the [overview](overview.md)); a failed append does not change the result and only adds `warnings: ["state_append_failed: <path>"]` to the output. Options: `--change`, `--plan`, `--digest`, `--file`, `--json`, `--home`.

## loopspec plan archive

```bash
loopspec plan archive -c <change> -p <NNN> [--note <text>] [--json]
```

Marks the open draft or approved Plan `archived` and clears the Change's pointers; the Change becomes `unplanned`. The Plan directory and business code are left untouched. Archiving an approved Plan requires the human's explicit consent first. After it takes effect it appends one event line to both the Plan-level and the change-level `state.md` (see the [overview](overview.md)); a failed append does not change the result and only adds `warnings: ["state_append_failed: <path>"]` to the output. Options: `--change`, `--plan`, `--note`, `--json`, `--home`.

## loopspec plan rollback

```bash
loopspec plan rollback -c <change> -p <NNN> [--json]
```

For an effective FAIL in the active Plan, applies that Gate's own `on_fail`: archives the artifacts, reports and evidence of its `reset` nodes, the Gate and everything downstream into `.attempts/<NNN>/` (`kind: rollback`). Business code is not reverted. Fails with `retries_exhausted` when the Gate has no `on_fail` or no retries left, and `no_failed_gate` when nothing failed. After it takes effect it appends one event line to the Plan-level `state.md` (see the [overview](overview.md)); a failed append does not change the result and only adds `warnings: ["state_append_failed: <path>"]` to the output. Options: `--change`, `--plan`, `--json`, `--home`.

## loopspec node instructions

```bash
loopspec node instructions -c <change> -n <node> [--json]
```

Returns what an agent needs to execute one ready (or done) leaf node of the active Plan: the live `instruction`, `template` or Gate `templates`, `outputPath` and `resolvedOutputPath`, `dependencies`, and `priorAttempts` (earlier rework records and FAIL reports, marked untrusted). It also locates the node's Fragment so relative references in the instruction resolve: `fragmentName` (the Fragment that defines the node; for a nested Fragment the one that actually defines it, while `fragment` stays the Plan's instance id), `fragmentDir` (the absolute path of that Fragment's directory: the verified global snapshot for registry definitions, `fragments/<name>` under the workflow home for local ones; `null` when it cannot be determined), and `instructionPath`, `templatePath` or a Gate's `templatePaths.pass/fail` (absolute paths of those files, whose contents equal `instruction`, `template` and `templates`). Code Gates add `gateProtocol` with the `gate begin` and `gate record` commands; the assurance node adds its `gate record` command. Every leaf also gets a `stateProtocol`: the `state add` commands that fit the node, generated from the same section registry as the templates, with `when`, `contentBoundary`, `format`, `required`, `optional` and `command` for each. Change-level commands carry only the Change; Plan-level commands are pinned to the actual Change, Plan and node; a Gate node also gets `rework`. When effective rework records still have files to archive, it first finishes those moves under the Change's write lock, so new outputs never overwrite files still to be archived; otherwise it only reads, so parallel agents can fetch their nodes at the same time. Options: `--change`, `--node`, `--json`, `--home`. It also carries `memory`: the same bounded topic summary as `change status` (`topics`, `total`, `omitted`, `listCommand`) and, for `core`, only `present`, `bytes` and `showCommand`, never the text.

## loopspec gate begin

```bash
loopspec gate begin -c <change> -n <gate> [--json]
```

Only for a ready code Gate. Pins the content of its `evidence.paths` relative to the baseline and returns a one-time `roundId` and the files in scope (paths, kinds and digests, never content). When paths ignored by Git are not listed in `workflow.excluded_paths`, it also returns `warnings` (`ignoredPaths`, at most 20, and `ignoredTotal`); reviewers should record them in the report summary. Options: `--change`, `--node`, `--json`, `--home`.

## loopspec gate record

```bash
loopspec gate record -c <change> -n <gate> --round <roundId> --report <artifacts/...> [--json]
loopspec gate record -c <change> -n <assurance-node> [--json]
```

For a code Gate, `--round` and `--report` are required. The report lives under the Plan's `artifacts/` and its header holds only `verdict` and `summary`. The round must be unused and the pinned code unchanged; then the PASS or FAIL report and evidence bound to the Plan digest are written, and the same `warnings` are returned. For the assurance node both options are refused: the CLI checks the full diff against the assurance rules and writes the system PASS or FAIL with diagnostics. Warnings never change the verdict; they go into the system report's `summary` and the diagnostics' `warnings`. With `unknown_paths: warn` in the assurance rules, changed paths matching no rule are reported there as warnings too. Ignored files never count toward the diff or evidence digests. Options: `--change`, `--node`, `--round`, `--report`, `--json`, `--home`.

## loopspec state add

```bash
loopspec state add -c <change> --section <key> --text <content> [--scope change|plan] [-p <plan>] [-n <node>] [--actor HUMAN|MODEL --by <who>] [--json]
```

Appends one single-line record to the matching section of the Change-level or the Plan-level `state.md`, under the Change's write lock. It is the only state write operation: resolving a question, replacing a decision, verifying an assumption or correcting a record is done by adding a new record that refers to the earlier one, and no entry ids are assigned. Prints `changeName`, `scope`, `plan` (`null` at the change level), `section`, `path` and the appended `line`. Options: `--change`, `--section`, `--text`, `--scope`, `--plan`, `--node`, `--actor`, `--by`, `--json`, `--home`.

| Section | Layer | Required | Entry |
| --- | --- | --- | --- |
| `background`, `goals`, `reference` | change | `--text` | `- YYYY-MM-DD text` |
| `decision` | change | `--text`, `--actor`, `--by` | `- YYYY-MM-DD [HUMAN: who] text` or `- YYYY-MM-DD [MODEL: Agent role] text` |
| `open-question` | change or plan | `--scope`, `--text` | `- YYYY-MM-DD text`; at the plan level with `--node`: `- YYYY-MM-DD [node] text` |
| `assumption`, `deviation` | plan | `--text`, `--node` | `- YYYY-MM-DD [node] text` |
| `rework` | plan | `--text`, `--node` (a Gate) | `- YYYY-MM-DD [Gate] attempt N (rollback #S): text` |

- **Layer and plan.** A section that exists in one layer needs no `--scope`; an explicit `--scope` must match. `open-question` exists in both layers and always needs an explicit `--scope`. Change-level records reject `-p` and `-n`. Plan-level records use `-p`, or the open Plan (draft or approved) when it is omitted, and writing a record never approves or advances a Plan. An archived Plan is refused with `plan_archived`; a missing one with `plan_not_found`.
- **Who decided.** `--actor` is `HUMAN` or `MODEL` and `--by` names the user or the Agent role that actually made the decision, not who typed it. Both are required for `decision` and rejected elsewhere. The tag is a statement of source, not a verified identity or a formal approval; never guess an identity.
- **Text.** `--text` and `--by` are folded to one line (newlines and control characters are normalised) and must be non-empty after that; `--text` is at most 1000 characters, `--by` at most 64. Any `<!--` or `-->` is rejected. Every entry is written as a `- ` bullet, so content such as a heading never becomes a heading. Invalid input fails with `workflow_invalid` and writes nothing.
- **Node.** `--node` must be a leaf node of the selected Plan; for `rework` it must be a Gate. It is data only and never part of a file path.
- **Rework round.** `N` is the number of committed rollbacks of that Gate and `S` is the global sequence number of its latest rollback (the number of the `.attempts/` directory and of the `attempt` that `plan rollback` returns). They differ in general, you cannot pass either, and a Gate without a committed rollback fails with `state_rework_no_rollback`.
- **Safe append.** The command reads the whole file (links, special files and files over the 2 MiB read limit are refused), finds the exact `## <heading>` line, inserts the entry after the last non-blank line of that section by splicing raw bytes, and writes the file back atomically. Every other byte, including CRLF line endings, a missing final newline and the engine-written tail, stays as it was. A missing file or heading fails with `state_section_missing`, a repeated heading with `state_section_ambiguous`; nothing is created or guessed.
- **Locking.** It takes the same write lock as the lifecycle commands. When the lock is held it fails with `concurrent_write` and writes nothing; retry the same command unchanged. The CLI never retries by itself, and hand edits are not covered by the lock.

## loopspec fragment list

Lists the Fragments in the workflow home. In registry mode this is the registry definitions pinned by the lock plus the project's local ones. Each entry carries `source` (`registry` or `local`) and `registry`: `{syncedTag, syncedCommit}` for a registry definition, `null` for a local one. In registry mode a missing or malformed lock, or a local definition with a registry name, fails with the matching error. Options: `--json`, `--home`.

## loopspec fragment show

`loopspec fragment show <name>` returns one Fragment definition. Options: `--json`, `--home`.

## loopspec fragment validate

`loopspec fragment validate <name>` expands the Fragment and checks dependencies, resources, outputs and `on_fail` (including `on_fail_conflict`). Options: `--json`, `--home`.

## loopspec profile list

Lists the Profiles in the workflow home. In registry mode this is the registry definitions pinned by the lock plus the project's local ones. Each entry carries `source` (`registry` or `local`) and `registry`: `{syncedTag, syncedCommit}` for a registry definition, `null` for a local one. In registry mode a missing or malformed lock, or a local definition with a registry name, fails with the matching error. Options: `--json`, `--home`.

## loopspec profile show

`loopspec profile show <name>` returns one Profile. Options: `--json`, `--home`.

## loopspec profile validate

`loopspec profile validate <name>` compiles its flow and returns the build order, instances and each Gate's resulting `on_fail`. Options: `--json`, `--home`.

## loopspec profile save

```bash
loopspec profile save <name> -c <change> [--json]
```

Saves the active Plan's `spec.flow`, `on_fail` included, as `profiles/<name>.yaml`. No execution state is saved and an existing Profile is never overwritten; in registry mode a name used by a registry Profile is `profile_exists`. Options: `--change`, `--json`, `--home`.

## loopspec graph

```bash
loopspec graph --profile <name> [--output <file>] [--no-open] [--json]
loopspec graph -c <change> [--plan <id>] [--output <file>] [--no-open] [--json]
```

Draws a Profile, or a Change's Plan, as a dependency graph in one self-contained HTML file (inline SVG, CSS and a little JS; no network resources) for reviewing the whole flow. Exactly one of `--profile` and `--change` is required, and `--plan` only goes with `--change`; anything else fails with `option_conflict`. A Profile is first expanded to its leaf nodes the way `plan validate` does; a Plan is drawn from its `spec.nodes`. Without `--plan` the open Plan (draft or approved) is drawn, and with none it fails with `plan_not_found`; `--plan` may also name an archived Plan. The graph is layered from left to right by dependency (`L1`, `L2`, ...): every dependency strictly raises the layer, so the nodes of one layer never depend on each other and may run in parallel, and a layer with two or more nodes is marked `parallel`. Solid lines are `requires`, red dashed arcs are `on_fail` rework (labelled with `max_retries`), and dashed boxes are top-level Fragment instances; nodes are coloured as artifact, Gate, code Gate or Assurance. The active Plan also shows every leaf's status (`done`, `ready`, `blocked`, `failed`, `exhausted`); drafts and archived Plans do not. Selecting a node shows its `requires`, output paths and `on_fail`.

The file goes to `<home>/.cache/graph/profile-<name>.html` or `<home>/.cache/graph/plan-<change>-<plan>.html` by default (`.cache` is never part of the delivery diff); `--output` writes the given file instead (a relative path is resolved against the current directory, not `--home`), creating its parent directories and replacing the file atomically, failing with `output_invalid` when it is a directory or cannot be written. The file is then opened in the default browser, except with `--no-open`, in an SSH session (`SSH_CONNECTION` or `SSH_TTY` set), on Linux with neither `DISPLAY` nor `WAYLAND_DISPLAY`, or when the browser cannot be started: then only the file path and its `file://` link are printed, so a remote user can copy it to a local machine. Like `change status` it prints plain text for people by default; with `--json` it returns `kind` (`profile` or `plan`), `target`, `path`, `url`, `opened`, `reason` (why it was not opened, `null` when it was), `nodes`, `layers` and `parallelLayers` (the numbers of layers with two or more nodes). Options: `--profile`, `--change`, `--plan`, `--output`, `--no-open`, `--json`, `--home`.

## loopspec registry update

```bash
loopspec registry update [--full] [--json]
```

Plans an update of `registry.lock.yaml` from the `registry` in `config.yaml`. It never writes the lock; inside the project it writes only `<home>/.cache/registry/`. It first resolves the target (`latest` or a pinned tag) with `git ls-remote`: when a new-format lock already pins the target commit and tag it returns `upToDate: true`, and a pinned tag that is already locked runs no git at all. Otherwise it reads the target commit's definitions from git (a private bare repository, never checked out), publishes them as a snapshot in the global store, and compares them with the current lock file by file: each file gets a `status` of `added`, `modified` or `deleted`. An old-format lock always produces a plan (`migration: true`). Returns `registry`, `upToDate`, `baseCommit`, `baseTag`, `upstreamCommit`, `upstreamTag`, `baseAvailable` (whether the current version's contents could be provided), `migration`, `sourceChanged` and `previousRegistry` (the lock's old source when it differs from the config; confirm the switch separately), `planId`, `definitions` (each with `kind`, `name`, `change`), `files` (each with `path`, `status`, `upstreamPath`, `basePath`, pointing at verified files in the global store for reviewing the diff), `localConflicts` (project paths that share a name with the target version), `brokenReferences` (always empty, kept for compatibility: running Changes are pinned to their own version), `warnings` and `nextSteps`. `--full` skips the version pre-check and always plans. Requires `git` on `PATH`. Options: `--full`, `--json`, `--home`.

## loopspec registry apply

```bash
loopspec registry apply --plan <planId> [--json]
```

Applies the latest `registry update` plan after the human confirmed it, writing only `registry.lock.yaml`. Refused with `registry_plan_stale` when the plan id differs, the registry in `config.yaml` or the lock changed since the plan, or the plan was tampered with. Before writing it checks, in order: project definitions sharing a name with the target version (`registry_local_conflict`); that every target and local definition loads (local definitions that were already broken do not block); that `workflow.required_fragments` and `workflow.assurance_rules` can still be satisfied (`project_constraint` and the like). Any failure leaves the lock untouched. Before writing the lock it pins every Change that has no registry version yet to the lock being replaced, so applying never affects Changes created earlier. Returns `applied`, `upstreamCommit`, `upstreamTag`, `migration`, `added`, `modified`, `deleted`, `pinnedChanges`, `unpinnedChanges` (Changes that could not be pinned because the old lock has no single version) and `lock`. Applying takes effect for Changes created afterwards; Changes keep resolving their Fragments from the registry version recorded in `.workflow.yaml`. It shares a project-level write lock with `registry update` and registry-mode `profile save`. Options: `--plan`, `--json`, `--home`.

## loopspec memory list

```bash
loopspec memory list [--offset <n>] [--limit <n>] [--all] [--json]
```

Prints the index of cross-Change memory topics, which are plain Markdown files at `<home>/memory/{topic}.md`: `topics` (one page sorted by name, each with `topic`, `path`, `title`, `hint`, `bytes` and `status` of `ok`, `too_large` or `unreadable`), `total`, `offset` and `nextOffset` (`null` on the last page). `title` and `hint` are at most 120 characters; `hint` is the first `When to use:` line or else the first body line. Topics are sorted by topic name. `--offset` skips that many topics and `--limit` sets the page size (default 200, at most 500), so every topic stays reachable page by page. `--all` also lists the entries of `memory/` that are not topics as `ignored` (the first `--limit` of them by name, with `ignoredTotal` giving how many there are), each with a `reason` of `symlink`, `not_a_file`, `not_markdown` or `invalid_name`. A topic name is lower-case letters, digits and hyphens, at most 64 characters. A missing `memory/` directory is an empty index; a symlinked directory fails with `unsafe_path`, and more than 5000 topics, or more than 20000 entries of any kind in `memory/`, fail with `memory_too_many` instead of being cut. An entry that disappears during the scan is skipped. A negative `--offset` or a `--limit` below 1 fails with `memory_bad_range`. The engine only reads: it never creates, edits or deletes a topic. Options: `--json`, `--home`.

## loopspec memory show

```bash
loopspec memory show <topic> [--json]
```

Prints one topic in full as JSON (`topic`, `path`, `content`, `untrustedData`); `core` is read the same way. The content is untrusted reference data. An invalid name, a symlink or a hard-linked file fails with `unsafe_path`, an unknown topic with `memory_not_found`, and a file above 2 MiB with `memory_too_large` (never truncated silently). Options: `--json`, `--home`.

## Error codes

| Code | Meaning |
| --- | --- |
| `error` | Generic failure without a more specific code. |
| `config_invalid` | `config.yaml` is malformed or still has removed fields. |
| `builtin_skill_invalid` | A bundled Skill file is broken; reinstall LoopSpec. |
| `workflow_invalid` | A Fragment, Profile, request or record does not match its schema. |
| `invalid_change_name` | The Change name is not letters, digits, `_` and `-`. |
| `invalid_plan` | The Plan number is not three digits. |
| `change_not_found` | No such Change. |
| `unsupported_format` | A Change from LoopSpec 1.x or an older format; finish it with 1.x or recreate it. |
| `plan_not_found` | No such Plan, or no open Plan to show. |
| `plan_not_open` | The Plan is not the Change's open Plan. |
| `plan_not_active` | No active Plan, or the given Plan is not the active one. |
| `plan_active` | An approved Plan exists, so a new Plan cannot be created. |
| `plan_archived` | The Plan is archived. |
| `plan_changed` | The digest does not match what would take effect; show the Plan again. |
| `plan_integrity` | `plan.yaml` was edited by hand or is malformed. |
| `stale_revision` | `base_revision` does not match, or is set where no Plan is approved. |
| `node_frozen` | A revision removes, renames or rewrites a frozen node, or drops its `requires`. |
| `failure_pending` | A revision leaves an effective FAIL outside the re-run set. |
| `project_constraint` | The Plan misses required Fragments or the required assurance node. |
| `history_integrity` | A rework record or archived file does not match; a human must inspect `.attempts/`. |
| `no_failed_gate` | Nothing to roll back. |
| `retries_exhausted` | The failed Gate has no `on_fail` or no retries left. |
| `node_not_found` | The node is not a leaf of the active Plan. |
| `node_not_ready` | The node is not ready; follow `nextSteps`. |
| `reference_not_executable` | A reference node was named; execute its leaves. |
| `not_code_gate` | `gate begin` or `gate record` on a node without `evidence`. |
| `option_required` | A code Gate record without `--round` and `--report`. |
| `option_conflict` | Options that cannot be combined. |
| `output_invalid` | `graph --output` is a directory or cannot be written. |
| `round_stale` | The review round is used, missing or belongs to other input. |
| `review_input_changed` | The pinned code changed during review; begin again. |
| `invalid_verdict` | A report header is not exactly `verdict` and `summary`, or is empty. |
| `verdict_conflict` | A Gate has both a PASS and a FAIL report. |
| `unsafe_report` | The report is outside the active Plan's `artifacts/`. |
| `assurance_missing` | No assurance rules are configured for the assurance node. |
| `invalid_assurance` | The assurance node is missing, duplicated, or does not follow every branch and code review. |
| `rule_conflict` | Two assurance rules share an id with different content. |
| `on_fail_conflict` | One Gate would receive two `on_fail` policies. |
| `invalid_reset` | An `on_fail` target is not upstream of the Gates it covers. |
| `invalid_tracks` | `tracks` does not name an upstream artifact of the same instance. |
| `missing_dependency` | `requires` names a node or instance that does not exist. |
| `dependency_cycle` | The dependency graph has a cycle. |
| `fragment_cycle` | Fragments reference each other in a cycle. |
| `duplicate_instance` | Two instances share an id. |
| `output_conflict` | Two outputs overlap. |
| `unsafe_output` | An output points into a control path. |
| `unsafe_path` | A path is absolute, escapes its root, or is a link or special file. |
| `resource_limit` | A size, depth or count limit was exceeded. |
| `memory_not_found` | There is no memory topic with that name. |
| `memory_too_large` | A memory topic is larger than the read limit (2 MiB). |
| `memory_too_many` | `memory/` holds more than 5000 topics or 20000 entries; tidy and merge them. |
| `memory_bad_range` | `--offset` is negative or `--limit` is below 1. |
| `profile_exists` | `profile save` would overwrite an existing Profile. |
| `archive_unsafe` | The Change is not complete; finish it or use `--force` on explicit request. |
| `archive_ticket_not_found` | The `--confirm` ticket does not exist or is malformed; run step one again. |
| `archive_ticket_invalid` | The archive ticket is corrupted or was edited; run step one again. |
| `archive_ticket_stale` | The Change content or status changed after step one; run step one and review again. |
| `memory_review_required` | `--confirm` is missing `--memory` or `--note`. |
| `memory_review_missing` | `--memory updated` was chosen but no memory topic changed. |
| `memory_review_mismatch` | `--memory none` was chosen but memory topics changed. |
| `archive_conflict` | The archive destination already exists. |
| `baseline_required` | Code Gates or assurance need a Git repository and a fixed baseline. |
| `invalid_baseline` | The baseline is not a full commit hash. |
| `repository_changed` | The Git repository is not the one fixed for the Change. |
| `git_input_error` | Git returned output that could not be parsed safely. |
| `unsupported_input` | The diff contains an unsupported path, mode, submodule or conflict. |
| `index_worktree_mismatch` | Staged content matches neither HEAD nor the working tree (partial staging); decide which one to deliver. |
| `concurrent_input_change` | Code changed while it was being read. |
| `concurrent_source_change` | A file changed while it was being read. |
| `concurrent_path_change` | A directory was replaced during an operation. |
| `concurrent_write` | Another command holds the Change's write lock; nothing was written, retry unchanged. |
| `change_archived` | `change note` for a Change that was already archived; nothing was written. |
| `state_section_missing` | `state add` found no `state.md`, or no such heading; nothing was written or guessed. |
| `state_section_ambiguous` | The heading occurs more than once in `state.md`; a human must merge the sections. |
| `state_rework_no_rollback` | `state add --section rework` for a Gate without a committed rollback. |
| `registry_not_configured` | `config.yaml` has no `registry`. |
| `registry_unavailable` | `git` is not installed or not on `PATH`. |
| `registry_fetch_failed` | `ls-remote` or fetch failed, timed out, the tag does not exist, or the registry moved between check and fetch. |
| `registry_invalid` | The registry tree is unreadable, `path` is missing, or a size or count limit was exceeded. |
| `registry_plan_stale` | No current plan, the plan id differs, the plan was tampered with, or the registry in `config.yaml` or `registry.lock.yaml` changed since `registry update`. |
| `registry_not_synced` | A registry-mode project has no `registry.lock.yaml`. |
| `registry_lock_outdated` | An old-format `registry.lock.yaml` holds skipped definitions and matches no single registry version. |
| `registry_lock_mismatch` | The lock's source differs from `config.yaml`, the lock's tag does not point at its commit in the registry, or the registry's content at that commit differs from the hashes in the lock. |
| `registry_local_conflict` | The project holds a Fragment or Profile with a registry definition's name. |
| `registry_store_corrupt` | A snapshot in the global store does not match the lock (modified or incomplete). |
| `update_invalid_version` | A version given to or read by `update` is not a release version, or `--beta` was combined with `--version`. |
| `update_fetch_failed` | `update` could not download a release file: network error, timeout, size limit, non-https URL, a `checksums.txt` without a wheel, or (with `--beta`) a `releases.atom` feed without a valid release tag. |
| `update_verify_failed` | The wheel has no single `checksums.txt` line, its SHA256 differs, or the version in a tag's `checksums.txt` does not match the tag; nothing was installed. |
| `update_installer_missing` | Neither `uv` nor `pipx` is on `PATH`. |
| `update_install_failed` | The installer exited with a non-zero status. |
