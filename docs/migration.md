# Upgrade, migration and rollback

## Trusted merge publishers

Before resyncing scripts and restarting drivers, set `agents.merge_publishers` on the repository's default branch, preferably `["app:bureau-reviewer"]` for a dedicated Bureau App. Personal publishers use `["user:review-publisher"]`; Actions uses `["app:github-actions"]` and trusts all suitably permitted workflows acting as that bot. Compare installed script drift, then resync the complete scripts scope. Missing, invalid or empty policy now holds merges with `25`; doctor reports missing or invalid configuration. There is no environment or runtime-login fallback. The policy is pinned once per merge-stage run, so stop the merger for emergency revocation.

Review comments must carry the exact issue heading and an unambiguous reserved header. Edited reviews require fresh Build Review (`20`); incomplete or unreadable snapshots retry with `2`. Publication failures are explicit and stop review with `18`. Existing head/target binding remains in force. The guarantee authenticates the newest visible review in complete snapshots: deletion without trace is undetectable, and everyone acting as a shared human login is trusted. See [merge approval binding](configuration.md#merge-approval-binding).


An upgrade that refreshes installed assets has two steps: update the **Bureau source skill**, then resync its assets into **each adopting repository**. Updating the source clone alone leaves installed scripts and commands unchanged. `/bureau-init --update` edits configuration; it does not upgrade installed assets.

This guide upgrades installations from the official [KaiaK808/bureau](https://github.com/KaiaK808/bureau) source: legacy untagged installations, v2.0.0 installations, the v3 release candidates, v3.0.0, v3.0.1, v3.0.2, the v3.1 release candidates, v3.1.0, the v3.2 release candidate, v3.2.0, v3.2.1, the v3.3 release candidates, v3.3.0, v3.4.0, v3.4.1, v3.5.0, v3.5.1, v3.6.0, v3.7.0, v3.8.0, v3.9.0, v3.9.2, v3.10.0, v3.11.0, v3.12.0, v3.12.1, v3.12.2, v3.12.3 and v3.13.0 to **Bureau v3.13.1**, published on 2026-12-19 as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.1). The commands below require the selected release's source skill. See the [v3.13.1 release notes](release-notes.md), the previous stable [v3.13.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.0) and its [release notes](release-notes-v3.13.0.md), the earlier [v3.12.3 release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.3) and its [release notes](release-notes-v3.12.3.md), the earlier [v3.12.2 release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.2) and its [release notes](release-notes-v3.12.2.md), the earlier [v3.12.1 release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.1) and its [release notes](release-notes-v3.12.1.md), the earlier [v3.12.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.0) and its [release notes](release-notes-v3.12.0.md), the earlier [v3.11.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.11.0) and its [release notes](release-notes-v3.11.0.md), the earlier [v3.10.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.10.0) and its [release notes](release-notes-v3.10.0.md), the earlier [v3.9.2 release](https://github.com/KaiaK808/bureau/releases/tag/v3.9.2) and its [release notes](release-notes-v3.9.2.md), the earlier [v3.9.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.9.0) and its [release notes](release-notes-v3.9.0.md), the earlier [v3.8.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.8.0) and its [release notes](release-notes-v3.8.0.md), the earlier [v3.7.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.7.0) and its [release notes](release-notes-v3.7.0.md), the earlier [v3.6.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.6.0) and its [release notes](release-notes-v3.6.0.md), the earlier [v3.5.1 release](https://github.com/KaiaK808/bureau/releases/tag/v3.5.1) and its [release notes](release-notes-v3.5.1.md), the earlier [v3.5.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.5.0) and its [release notes](release-notes-v3.5.0.md), the earlier [v3.4.1 release](https://github.com/KaiaK808/bureau/releases/tag/v3.4.1) and its [release notes](release-notes-v3.4.1.md), the earlier [v3.4.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.4.0) and its [release notes](release-notes-v3.4.0.md), the [v3.3.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.3.0) and its [release notes](release-notes-v3.3.0.md) (the candidates: [v3.3.0-rc.2](release-notes-v3.3.0-rc.2.md), [v3.3.0-rc.1](release-notes-v3.3.0-rc.1.md)), the [v3.2.1 release](https://github.com/KaiaK808/bureau/releases/tag/v3.2.1) and its [release notes](release-notes-v3.2.1.md), the [v3.2.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.2.0) and its [release notes](release-notes-v3.2.0.md) (the candidate: [v3.2.0-rc.1](release-notes-v3.2.0-rc.1.md)), the [v3.1.0 release](https://github.com/KaiaK808/bureau/releases/tag/v3.1.0) and its [release notes](release-notes-v3.1.0.md) (the candidates: [v3.1.0-rc.2](release-notes-v3.1.0-rc.2.md), [v3.1.0-rc.1](release-notes-v3.1.0-rc.1.md)), the [v3.0.2 release](https://github.com/KaiaK808/bureau/releases/tag/v3.0.2) and its [release notes](release-notes-v3.0.2.md), the [v3.0.1 release notes](release-notes-v3.0.1.md), the [v3.0.0 release notes](release-notes-v3.0.0.md) (the candidates: [v3.0.0-rc.2](release-notes-v3.0.0-rc.2.md), [v3.0.0-rc.1](release-notes-v3.0.0-rc.1.md)), the previous major [v2.0.0 release](https://github.com/KaiaK808/bureau/releases/tag/v2.0.0) and its [release notes](release-notes-v2.0.0.md), the [changelog](../CHANGELOG.md) and the [release process](releases.md). A Bureau major version marks operational changes (v2.0.0: explicit worker ownership; v3: the exit-code contract, see [Upgrade to v3](#upgrade-to-v3)); it does not require configuration schema v2. v3.1 through v3.4 keep that contract; v3.5 adds quiet waits 28/29 and v3.7 adds human holds 30/31, requiring coordinated consumers; see [Upgrade to v3.1](#upgrade-to-v31), [Upgrade to v3.2](#upgrade-to-v32), [Upgrade to v3.3](#upgrade-to-v33), [Upgrade to v3.4](#upgrade-to-v34), [Upgrade to v3.4.1](#upgrade-to-v341), [Upgrade to v3.5](#upgrade-to-v35), [Upgrade to v3.5.1](#upgrade-to-v351), [Upgrade to v3.6](#upgrade-to-v36), [Upgrade to v3.7](#upgrade-to-v37), [Upgrade to v3.8](#upgrade-to-v38), [Upgrade to v3.9](#upgrade-to-v39), [Upgrade to v3.9.2](#upgrade-to-v392), [Upgrade from v3.9.2](#upgrade-from-v392), [Upgrade from v3.10.0](#upgrade-from-v3100), [Upgrade from v3.11.0](#upgrade-from-v3110), [Upgrade from v3.12.0](#upgrade-from-v3120), [Upgrade from v3.12.1](#upgrade-from-v3121), [Upgrade from v3.12.2](#upgrade-from-v3122), [Upgrade from v3.12.3](#upgrade-from-v3123) and [Upgrade from v3.13.0](#upgrade-from-v3130).

## Implementation decision holds

Drain old drivers and preserve unfinished work. Compare installed script drift before resyncing the complete scripts scope together with interfaces; `/bureau-init --update` changes configuration only. Do not mix old drivers, the new hold reader, posting helpers and app interfaces. No configuration keys or defaults change.

Before re-enabling dispatch, reissue each open implementation decision hold with a fresh runtime ID and its still-open questions, including tickets whose `needs-human` label was already removed. Keep these tickets held during reissue, with drivers stopped and `needs-human` applied. Completed holds stay as they are.

Run this recipe from the adopting repository root after resyncing scripts and interfaces. Replace the three input assignments first: `ISSUE` is the ticket identifier, `QUESTIONS` contains its still-open questions, and `PUBLICATION_KEY` is a fresh key chosen for this reissue. Save these inputs privately before the first attempt. The command starts Bash, sources the installed library and loads the resolved `BUREAU_ENV_FILE`; the library resolves this path from an existing override, `repo.env_file`, or `.env` beside the selected `.bureau.json`. The secrets file must be readable and supply a valid `LINEAR_API_KEY`. The recipe copies that key as the stage scripts do, checks Linear access and resolves the canonical branch through `get_issue_branch`.

```sh
bash <<'BASH'
set -euo pipefail
source scripts/bureau-config.sh
bureau_load_env --export "$BUREAU_ENV_FILE"
bureau_secret_copy API_KEY LINEAR_API_KEY
precondition_linear

ISSUE='<issue-identifier>'
QUESTIONS='Replace with the still-open questions.'
PUBLICATION_KEY='<unique-reissue-key>'
BRANCH=$(get_issue_branch "$ISSUE")
if [ -z "$BRANCH" ] || [[ "$BRANCH" == *" "* ]] || [[ ${#BRANCH} -gt 200 ]]; then
  printf '%s\n' 'Canonical branch unavailable; keep the ticket held.' >&2
  exit 12
fi
post_implementation_hold "$ISSUE" "$BRANCH" "$QUESTIONS" "$PUBLICATION_KEY"
BASH
```

The helper reserves the fresh hold ID and body before posting and prints the published comment on success. For a failed or uncertain post, retry with the same `ISSUE`, `BRANCH`, `QUESTIONS` and `PUBLICATION_KEY`, preserving the shared hold record. The same publication key and branch reuse the reserved ID and body; changed questions require a new reissue with a fresh key. If branch resolution changes, stop and reconcile the hold before starting a new reissue. Keep the ticket held until publication succeeds. Ask humans to repost earlier decisions as a new comment beginning with the exact copyable `Answer: <hold-id>` line from the published comment and a nonblank body below it, then remove `needs-human` and restart Build. Earlier prose and completion footers leave the new hold unanswered.

Answered decisions remain visible through retries and QA rework until a new hold or branch supersedes them. Unanswered holds return `25` before ownership or state changes; incomplete history, pending publication, a changed prompt snapshot or unusable answer context returns `24`. Local validation uses fake Linear and providers; the Linear editor round-trip and live adopters remain unqualified.

## Select the source release

First update the actual source clone that supplies `/bureau-init`. Its usual location is `~/.claude/skills/bureau-init`, but it may be a symlink or installed elsewhere. Check the loaded skill location; do not pull the adopting project's repository by mistake.

In a terminal, inspect the source checkout:

```sh
BUREAU_SOURCE="$HOME/.claude/skills/bureau-init" # replace with the actual loaded skill path
git -C "$BUREAU_SOURCE" status --short --branch
git -C "$BUREAU_SOURCE" remote -v
git -C "$BUREAU_SOURCE" describe --tags --always --dirty
git -C "$BUREAU_SOURCE" rev-parse HEAD
```

For a Codex-only install, the entry point may be `~/.agents/skills/bureau-init` or a configured skill directory. Follow its link to the actual source clone. Record the previous commit and branch/tag privately for rollback; `describe` alone may name a nearby tag instead of the installed commit.

Confirm that `origin` identifies the official `KaiaK808/bureau` repository (HTTPS or SSH). Preserve local source changes before continuing; do not reset the skill clone. Use a clean checkout to select the published release's exact tag (`v3.13.1` for this release, `v3.13.0` for the previous stable release, `v3.12.3`, `v3.12.2`, `v3.12.1`, `v3.12.0`, `v3.11.0`, `v3.10.0`, `v3.9.2`, `v3.9.0`, `v3.8.0`, `v3.7.0`, `v3.6.0`, `v3.5.1`, `v3.5.0`, `v3.4.1`, `v3.4.0`, `v3.3.0`, `v3.2.1`, `v3.2.0`, `v3.1.0`, `v3.0.2`, `v3.0.1`, `v3.0.0` or `v2.0.0` for an earlier one):

```sh
BUREAU_RELEASE=v3.13.1 # or v3.13.0, v3.12.3, v3.12.2, v3.12.1, v3.12.0, v3.11.0, v3.10.0, v3.9.2, v3.9.0, v3.8.0, v3.7.0, v3.6.0, v3.5.1, v3.5.0, v3.4.1, v3.4.0, v3.3.0, v3.2.1, v3.2.0, v3.1.0, v3.0.2, v3.0.1, v3.0.0, v2.0.0
git -C "$BUREAU_SOURCE" fetch origin tag "$BUREAU_RELEASE" &&
git -C "$BUREAU_SOURCE" switch --detach "refs/tags/$BUREAU_RELEASE" &&
git -C "$BUREAU_SOURCE" rev-parse HEAD
```

Stop if fetching fails, especially if an existing local tag conflicts with the remote; do not force-replace it. Compare the resulting commit with the commit recorded in the GitHub Release and record it for rollback. This leaves the source on a detached release checkout. A later release upgrade repeats these steps with that release's tag; it does not use `git pull`.

An intentionally `main`-tracking installation can instead use `git pull --ff-only` when its checkout is clean and its upstream is the official `origin/main`. This follows ongoing development rather than pinning a release. If the source is an archive-origin checkout, an unrelated history or a plain copied directory, keep it intact and install a separate official clone from the [installation guide](../README.md#install); review how the loaded skill entry point should move before replacing any link. Do not merge unrelated histories or change the old checkout's remote as an upgrade shortcut.

## Upgrade from v3.13.0

**v3.13.1** is a patch release on v3.13.0, published on **2026-12-19** as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.1). Its [release notes](release-notes.md) describe compatible fixes only. No Bureau configuration key, default, protocol value or dependency changes. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain unchanged.

**From v3.12.x or earlier.** Follow the [v3.13.0 upgrade](#upgrade-from-v3123) and its cumulative prerequisites first. You can resync once to v3.13.1 without installing v3.13.0 separately if you complete every v3.13.0 step. For that combined upgrade, select v3.13.1 for the drift comparison. Move custom agent `gh` calls to trusted shell steps, review open PRs and check history requirements before the resync. Use the complete v3.13.1 scripts for step 6 of the v3.13.0 procedure, apply the Git guidance below and finish that procedure's diagnostics, recovery, qualification and restart with fresh sessions.

1. **Pause, drain and preserve work.** From each adopting repository root, pause dispatch and inspect active owners.

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again and confirm that all workers and providers exited. Follow the [private inventory and backup recipe](#before-changing-an-adopting-repository). Preserve unfinished work, untracked and ignored files, local commits, customized scripts, installer records, user instructions, Spec Kit assets and constitution, shared holds and evidence. Keep drivers stopped until step 5.

2. **Select the source and compare installed script drift first.** Follow [source selection](#select-the-source-release) to record the previous source commit, select published `v3.13.1` in the actual loaded source skill and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, run the comparison from the adopting repository root before any resync.

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   A diff exit of 1 means there are differences to review. Reconcile installation-specific fixes before replacement and preserve them in the upgraded scripts. The [v3.13.0 publication record](release-notes-v3.13.0.md) itself needs only the source checkout update, with no separate adopter resync or compatibility change.

3. **Preview and apply the complete scripts scope as one set.** Use `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex). For an explicit preview, set `BUREAU_TARGET` to the installed target (`claude`, `codex` or `both`).

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the drift comparison and private backup. For each individually approved replacement, add its path-specific option, such as `--overwrite scripts/bureau-boundary.py`, to both preview and apply. Preview again with the exact selected options and resolve every conflict before applying.

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-boundary.py` and `bureau-review-config.py` together with the rest of the scripts. No interfaces, CI or workflows resync is required. `/bureau-init --update` remains configuration-only and cannot install this fix.

4. **Keep the Bureau configuration and check the Git environment.** No `.bureau.json` change or dependency installation is required. Existing optional features remain opt-in. Move any `http.extraHeader` set only via `GIT_CONFIG` to global or repository configuration. Only `git config` honors that file override. Preparation ignores it when resolving the destination, pinning the transport configuration and inspecting askpass.

   **Exit 24 during preparation.** Filtering GitHub tokens and copies of their values must preserve repository discovery. If filtering changes which repository Git finds, correct the launch environment so the local read and publication use the same repository. Preparation also stops with 24 if the two configurations differ in either direction for any of the seven protected settings (`core.ignoreCase`, `core.precomposeUnicode`, `core.sparseCheckout`, `core.sparseCheckoutCone`, `core.bare`, `core.excludesFile` and `core.worktree`). Both configurations must list these settings in the same order, with the same origin and literal value for each occurrence and the same number of occurrences. Even an overridden entry counts.

   `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` or `GIT_CONFIG_GLOBAL` can add a setting only the publication environment sees. A header-only `GIT_CONFIG_GLOBAL` can hide a global setting the local read still sees. Make both configurations agree by moving the setting into repository configuration or including the original global configuration from the header file. Then prepare a fresh stage because retries of the same stage still return 24.

   Run diagnostics for the mode you use from the trusted launch environment. Keep the output private and remove credentials before sharing it. These checks do not prove live GitHub authentication.

   ```sh
   bash scripts/bureau-status.sh --config
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   ```

5. **Qualify one ticket before restarting dispatch.** Resolve holds through their owning recovery procedures and confirm every old driver and provider has stopped. Keep schedulers and recurring automation stopped. Select one representative ticket and use a fresh session for the installed mode. Never reuse a pre-upgrade stage pin.

   **Background.** Set `ISSUE` to an eligible ticket that still needs review. The shepherd checks the pause flag on each loop and exits 25 if set. With all schedulers stopped, unpause only for this foreground run, then pause again before inspection. `--respect-config` honors the same stage settings as normal dispatch.

   Run the block from the repository root. Keep other Bureau runs stopped across all worktrees sharing the Git common directory. The command creates a private marker and waits one second before launch so the run has a later timestamp even on filesystems with one-second resolution. After the run it lists the boundary files modified since the marker and flags invalidations. Keep these records private.

   ```sh
   (
     set -e
     : "${ISSUE:?Set the representative eligible ticket identifier}"
     marker=$(mktemp)
     trap 'rm -f "$marker"' EXIT
     sleep 1
     python3 -B scripts/bureau-runtime.py unpause
     BUREAU_QUALIFY_RC=0
     bash scripts/shepherd.sh --no-tmux --no-merge --respect-config "$ISSUE" || BUREAU_QUALIFY_RC=$?
     python3 -B scripts/bureau-runtime.py pause
     python3 -B scripts/bureau-runtime.py status
     printf 'Representative run exit: %s\n' "$BUREAU_QUALIFY_RC"
     common=$(git rev-parse --git-common-dir)
     python3 -I -B - "$marker" "$common/bureau/agent-boundaries" <<'PY'
   import json, sys
   from pathlib import Path

   def strict(pairs):
       value = {}
       for key, item in pairs:
           if key in value:
               raise ValueError("duplicate field")
           value[key] = item
       return value

   def constant(name):
       raise ValueError("non-standard constant " + name)

   def classify(path):
       text = path.read_text(encoding="utf-8")
       if path.name.endswith(".events.jsonl"):
           for line in text.splitlines():
               event = json.loads(line, object_pairs_hook=strict, parse_constant=constant)
               if type(event) is not dict or type(event.get("operation", "")) is not str:
                   return "incomplete"
               if event.get("operation") == "remote_changed":
                   return "invalidated"
           return ""
       state = json.loads(text, object_pairs_hook=strict, parse_constant=constant)
       blocked = state.get("blocked") if type(state) is dict else None
       if type(blocked) is not int:
           return "incomplete"
       return {0: "", 20: "invalidated", 25: "held"}.get(blocked, "incomplete")

   marker, root = map(Path, sys.argv[1:])
   saw_state = False
   kinds = set()
   try:
       start = marker.stat().st_mtime_ns
       paths = sorted(root.iterdir())
   except OSError:
       sys.exit("Qualification incomplete; prepare a fresh stage and qualify again")
   for path in paths:
       try:
           if not path.name.endswith((".json", ".events.jsonl")) or path.stat().st_mtime_ns <= start:
               continue
           saw_state = saw_state or path.suffix == ".json"
           kind = classify(path)
       except (OSError, UnicodeDecodeError, ValueError, RecursionError):
           kind = "incomplete"
       print(path, kind or "ok")
       kinds.add(kind)
   if "held" in kinds:
       sys.exit("Reject run because the boundary holds for a human")
   if "invalidated" in kinds:
       sys.exit("Reject run because preparation was invalidated")
   if "incomplete" in kinds or not saw_state:
       sys.exit("Qualification incomplete; prepare a fresh stage and qualify again")
   PY
   )
   ```

   **Check the review stop.** Exit 20 alone is ambiguous. Require both exit 20 and a fresh `APPROVE` from this run for the open PR's current head and target. In automatic merge mode, the ticket stays in `Build Review` and the review prints `Review complete; stopped before merge.` In manual merge mode, approval moves the ticket to `Merge` and the shepherd reports `halting per --no-merge`. Inspect the GitHub and ref snapshots, verify the intended destination and protected-path result, and match the [trusted publication proof](configuration.md#protected-publication-validation) to the exact PR head.

   **Invalidated preparation.** If the configured repository base advances during shadow verification, the PR head and target can stay unchanged. Review can still produce a fresh `APPROVE` and exit 20. Require the boundary check above to succeed. Under `<git common dir>/bureau/agent-boundaries/`, accept the run only if every changed `<key>.json` state has the integer `"blocked": 0` and no event in a changed `<key>.events.jsonl` has `"operation": "remote_changed"`. A state with `"blocked": 20` or a `remote_changed` event means invalidated preparation. A state with `"blocked": 25` is a hold for a human and takes precedence; resolve it through its recovery procedure before anything else. Any other value, such as 18 after a failed remote or GitHub read, duplicate fields, `NaN` or `Infinity`, an event operation that is not a string, missing fresh state, a missing boundary directory or unreadable records leave qualification incomplete; prepare a fresh stage and qualify again. The check reads the run outcome from these records and does not repeat Bureau's full validation of the state; private-state tampering stays outside the boundary, as the [known limitations](release-notes.md#known-limitations) state. Session cleanup and holds preserve both files when present. A clean run may have no event file.

   **Additional diagnostics.** Watch stderr and the temporary merge gate report (`bureau-merge-gate.*`) during the run. The shepherd deletes the report on exit. The review pipeline redirects stderr to `correctness.stderr`, `security.stderr`, `performance.stderr`, `*.late.stderr`, `merge.stderr` and `verifier-*.prompt.stderr` in its temporary directory (`$REVIEW_TMP`). On review exit 20, look for the path after `Specialist outputs preserved at`. On review exits 0, 2 and 29, the pipeline removes that directory. Also reject the run if any stderr contains `Remote base changed independently during the agent stage; publication stopped` or the report starts with `preparation-invalidated`. After invalidation, prepare a fresh stage against the current base and qualify again.

   **Disabled stage.** A disabled stage hands off with exit 20 and leaves review qualification incomplete. Its dispatch message starts with `[shepherd] $STAGE is disabled` and ends with `handing off (exit 20)`. Starting in `Build` with `implement` disabled or reaching `Spec` with `spec` disabled returns 20 without that message. Follow the configured handoff and qualify again through review. Keep dispatch paused while investigating any other stop.

   **App only.** Leave dispatch paused and recurring automation stopped. In a fresh stage session, follow the [app prepare/finish recipe](stage-protocol.md#app-stages) for the selected ticket through `code_review` without `--allow-merge`. Confirm that `finish` recorded `complete` and `APPROVE` at the prepared HEAD and that the ticket remains in `Build Review`.

   **Restart only after accepting the result.** Resolve outstanding holds and record what you observed separately from the [v3.13.1 release validation](release-notes.md#validation). While dispatch is paused, restart the existing launcher or scheduler with the complete script set and fresh sessions. Use `bash scripts/start-agents.sh` for the standard background launcher. For app-only operation, resume the existing automation with a fresh stage session.

   After a successful restart, run `python3 -B scripts/bureau-runtime.py unpause` and `python3 -B scripts/bureau-runtime.py status`.

   The [v3.13.1 release validation](release-notes.md#validation) records both full gate suites and the available CI results. Adopter qualification remains pending. The maintained adopter is resyncing directly from v3.12.3 to v3.13.1, skipping v3.13.0. It will use the qualification procedure above on its next eligible ticket. A second adopting repository will stay on an earlier release until its next change.

**Source-repository maintainers only.** This publication record follows the tag on main. The manual was regenerated with `python3 -B scripts/render_docs.py --ref v3.13.1` to keep repository links pinned to the release tag. The Pages [run 50535158618](https://github.com/KaiaK808/bureau/actions/runs/50535158618) on `dcea9db` succeeded. Adopters need no Pages or workflow action. The publication record itself requires only a source checkout update. The scripts resync in step 3 applies to the release.

**Maintainer-only published-text pre-flight.** See the [v3.13.1 validation record](releases.md#v3131-validation-record) for the status of `scripts/release_preflight.py` and [pre-flight scope and limits](releases.md#pre-flight-the-published-text) for the procedure. Adopters have no pre-flight action.

**Rollback to v3.13.0.** Pause dispatch, drain and stop drivers as in step 1. Follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) with the recorded previous source commit, complete asset set and installer records. Preserve later work, shared holds and evidence. No Bureau configuration reversal or dependency downgrade is required. Reconcile ownership and remote refs, run the restored diagnostics and restart with fresh sessions before resuming dispatch. Returning to v3.13.0 can expose GitHub tokens to local Git filters again. Rollback cannot undo a credential disclosure or remote write.

## Upgrade from v3.12.3

**v3.13.0** is a minor release on v3.12.3, published on **2026-12-18** as a [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.13.0). The GitHub CLI boundary, protected-path validation and exact-head publication-proof merge gate become mandatory after scripts resync. Only `repo.boundary_history` adds optional configuration overrides; no other configuration change or new dependency is required. Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. See the [release notes](release-notes-v3.13.0.md) for change-level validation limits.

Operators still on v3.12.0, v3.12.1 or v3.12.2 first follow the existing [v3.12.1 upgrade](#upgrade-from-v3120), [v3.12.2 upgrade](#upgrade-from-v3121) and [v3.12.3 upgrade](#upgrade-from-v3122) sections as applicable, then this procedure.

1. **Pause, drain and preserve work.** From each adopting repository root, stop new dispatch and inspect active owners:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again and confirm that all workers/providers exited; a stopped launcher is insufficient. Follow the [private inventory and backup recipe](#before-changing-an-adopting-repository), preserving unfinished work, untracked and ignored files, local commits, customized scripts, installer records, user instructions, Spec Kit assets/constitution and shared holds/evidence. Keep drivers stopped until step 8.

2. **Select the source and compare installed script drift first.** Follow [source selection](#select-the-source-release): record the previous source commit, select published `v3.13.0` in the actual loaded source skill, including through symlinks, and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, inspect from the adopting root before resync:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   Diff exit 1 means differences to review. Reconcile installation-specific incident fixes before replacement and preserve them in a coherent upgraded set; do not copy old whole scripts back over new helpers. Recovery reporting, GitHub/PR boundaries, protected paths/history, alternate-reference hardening and process inspection all require the scripts scope. The privacy fixture and publication records require only a source checkout update, with no separate adopter resync.

3. **Move custom agent GitHub CLI calls into trusted shell steps.** Locate direct calls and inspect indirect wrappers and prompt instructions too:

   ```sh
   rg -n 'gh[[:space:]]|GH_CONFIG_DIR|run_stage_for|bureau_publish_stage' scripts
   ```

   Every mediated agent `gh` call, including reads, now holds with 25 for both providers, with no exemption. Supply required context through trusted shell reads before launch. Adapt this recipe inside an existing registered stage after its normal configuration, authentication and ownership setup, with its canonical branch already resolved:

   ```sh
   : "${PR_NUMBER:?Set the known PR number}"
   : "${STAGE_PROMPT:?Set the local-work stage prompt}"
   PR_CONTEXT=$(gh pr view "$PR_NUMBER" \
     --json number,state,headRefOid,headRefName,baseRefName) || exit 18
   STAGE_PROMPT=$(printf '%s\nTrusted shell PR context:\n%s\n' "$STAGE_PROMPT" "$PR_CONTEXT")
   bureau_publication_prepare || exit $?
   run_stage_for implement "$STAGE_PROMPT" || exit $?
   ```

   Replace `implement` with the owning stage's supported key and preserve normal gates, exit handling and cleanup. Keep GitHub mutations in explicitly designed trusted shell steps after successful stage validation and the relevant gates; retain `bureau_publish_stage` for Git publication and the existing merge pipeline for merges. Do not hand login files/tokens or a raw command broker to the agent. No logout, credential migration, remote URL change or operator Git configuration mutation is required. Required agent commit-hook checks still belong in trusted shell checks or CI.

4. **Inspect open PRs before resuming automation.** From the trusted operator shell, inventory PRs, then set `PR_NUMBER` for each candidate and review its final diff and every commit:

   ```sh
   gh pr list --state open --json number,headRefName,baseRefName,headRefOid
   : "${PR_NUMBER:?Set one open PR number}"
   gh pr diff "$PR_NUMBER" --name-only
   gh pr diff "$PR_NUMBER"
   gh pr view "$PR_NUMBER" --json commits,headRefOid,headRefName,baseRefName
   ```

   Inspect intermediate commit changes as well as the final diff using the commit IDs from the last command; an edit followed by a restore still holds. Apply the [protected set and trusted imports](configuration.md#protected-publication-validation), including instruction/configuration/runtime paths, caches and root `.env`. Open PRs with protected changes require human inspection and merge through the repository's human process, with no grandfathering or exception flag. Clean existing PRs without exact-head trusted publication proof also need human merge or a fresh validated publication by the owning Bureau stage after upgrade. Keep those PRs out of automatic merge until that choice is complete; resync never fabricates proof and reusing a provider receipt is insufficient. For a fresh publication, preserve the branch/work, resolve existing holds and rerun its owning stage in a fresh session in step 8, then obtain fresh review at the published head. Both automatic merge gate evaluations independently enforce this rule regardless of charter enrollment.

5. **Choose optional history deadlines and check prerequisites.** Leave `repo.boundary_history` absent to use defaults. To inspect the current block and the trusted launch environment:

   ```sh
   jq '.repo.boundary_history // {}' .bureau.json
   git --version
   bash --version
   python3 --version
   jq --version
   curl --version
   node --version
   gh auth status
   BUREAU_COMMON_DIR=$(git rev-parse --git-common-dir)
   df -h "$BUREAU_COMMON_DIR"
   du -sh "$BUREAU_COMMON_DIR/objects"
   git rev-parse --is-shallow-repository
   ```

   **Current Git requirements.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+. Upgrade Git on older hosts before restarting the drivers.

   Other dependencies remain Bash 3.2+, Python 3.9+, jq and curl. The shared scheduler needs Node 18+. Existing authenticated provider/GitHub CLI requirements remain. No package installation is added. Disk commands only report available space and current object size, not the eventual store size. The first history fetch must obtain complete unfiltered remote history with the pinned credentials and enough private disk space in the Git common directory; local shallow metadata/objects cannot substitute for that remote history. For a self-hosted shallow remote, its operator must supply complete history first; check with `git -C "$BUREAU_REMOTE_CHECKOUT" rev-parse --is-shallow-repository` at the actual remote checkout. Hosted-remote access and large-repository cost need installation qualification. Later fetches negotiate only validated tips; remote ref reads retain their existing 25-second deadline.

   To override deadlines, use `: "${EDITOR:?Set a trusted editor executable}"` then `"$EDITOR" .bureau.json` in the trusted maintainer checkout, merging this optional object under `repo` while preserving other keys:

   ```json
   {
     "boundary_history": {
       "initial_fetch_seconds": 600,
       "incremental_fetch_seconds": 120,
       "read_seconds": 120
     }
   }
   ```

   Values are exact integer seconds: `initial_fetch_seconds` defaults to 600, range 30 to 7200; `incremental_fetch_seconds` and `read_seconds` each default to 120, range 10 to 1800. Unknown keys, invalid types, nulls and out-of-range values refuse preparation with 24. Omitted settings use defaults. Review any configuration PR under the human protected-path procedure in step 4, then make the trusted launch configuration available before fresh preparation. Settings are pinned once from the initial trusted configuration alongside the remote hook policy; later candidate edits cannot change them mid-session. There is no other configuration change. Semgrep, Trivy, merge-charter enrollment, acceptance declarations and local log scan/export stay opt-in; test-wrapper stage routing stays dormant. `agents.merge_mode` remains `auto` by default and the unattended Claude advisor remains off unless opted in. Bureau now forces `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` for its background Claude children; no new configuration key is added. The new boundary enforcement and automatic merge proof checks have no opt-out.

6. **Preview and apply the complete scripts scope as one set.** Request the scope in the assistant you use:

   ```text
   /bureau-init --resync-scripts
   ```

   In Codex:

   ```text
   $bureau-init --resync-scripts
   ```

   For an explicit preview/apply, set `BUREAU_TARGET` to the target already installed (`claude`, `codex` or `both`) and run:

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the drift comparison and backup. For each individually approved replacement, add its path-specific option, for example `--overwrite scripts/bureau-boundary.py`, to both preview and apply. Preview again with those exact options and resolve every conflict before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install the boundary, configuration, provider, review-policy, process, runtime, conflict, stage and upstream publication helpers with the rest of the scripts scope together. No interfaces, CI or workflows resync is needed from v3.12.3. `/bureau-init --update` remains configuration-only. Frozen validators, private checksums and session history stores must use the same version; do not resume pre-upgrade stage sessions or reuse their pins.

   After the scripts resync, the optional manual `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` step from the [v3.12.3 upgrade guide](#upgrade-from-v3122) is no longer needed, and leaving it set is harmless.

7. **Diagnose and reconcile killed-stage leftovers while writers stay stopped.** Diagnose the mode actually used; for any selected ticket with leftovers, set `ISSUE` to its identifier and run the new explicit report:

   ```sh
   bash scripts/bureau-status.sh --config
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative:
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   : "${ISSUE:?Set the selected ticket identifier}"
   python3 -B scripts/bureau-runtime.py recovery-report --repo "$PWD" --ticket "$ISSUE"
   ```

   Treat diagnostic output as private and redact credentials before sharing. The optional report takes no lock and adds no startup gate. In a partial clone with a promisor remote, read-only recovery requires Git 2.45 or later. Older Git versions ignore `GIT_NO_LAZY_FETCH` and may fetch missing objects lazily. A printed report returns 0 even with leftovers; usage/repository errors return nonzero. Save partial work, including untracked and ignored files, confirm all writers stopped and inspect the report in hold, lease, merge commit, worktree order. It never signals a process or clears ownership and prints no command that moves, removes or resets a folder. Split-index checkouts skip status, so check uncommitted, untracked and ignored files by hand. Malformed/unreadable records and uncertain owners require inspection. Follow [recovery guidance](troubleshooting.md#sigkill-left-a-process-hold-at-restart), preserve evidence and resolve holds through their owning procedure before releasing or reusing anything; resync does not clear holds. Stricter state validation now rejects malformed/unknown fields and missing pins, with 24 for establishment and 18 for unusable remote/PR state; known human holds stay 25. Narrow legacy no-PR snapshot normalization does not authorize stale-session reuse.

8. **Qualify one ticket before restarting dispatch.** Confirm every old driver and provider has stopped and the complete script set is installed. Keep schedulers and recurring automation stopped. Select one representative ticket and use a fresh session so frozen validators, private checksums and history stores agree.

   **Background.** Set `ISSUE` to an eligible ticket that still needs review. The shepherd checks the pause flag on each loop and exits 25 if set. With all schedulers stopped, unpause only for this foreground run, then pause again before inspection. `--respect-config` honors the same stage settings as normal dispatch.

   Run the block from the repository root. Keep other Bureau runs stopped across all worktrees sharing the Git common directory. The command creates a private marker and waits one second before launch so the run has a later timestamp even on filesystems with one-second resolution. After the run it lists the boundary files modified since the marker and flags invalidations. Keep these records private.

   ```sh
   (
     set -e
     : "${ISSUE:?Set the representative eligible ticket identifier}"
     marker=$(mktemp)
     trap 'rm -f "$marker"' EXIT
     sleep 1
     python3 -B scripts/bureau-runtime.py unpause
     BUREAU_QUALIFY_RC=0
     bash scripts/shepherd.sh --no-tmux --no-merge --respect-config "$ISSUE" || BUREAU_QUALIFY_RC=$?
     python3 -B scripts/bureau-runtime.py pause
     python3 -B scripts/bureau-runtime.py status
     printf 'Representative run exit: %s\n' "$BUREAU_QUALIFY_RC"
     common=$(git rev-parse --git-common-dir)
     python3 -I -B - "$marker" "$common/bureau/agent-boundaries" <<'PY'
   import json, sys
   from pathlib import Path

   def strict(pairs):
       value = {}
       for key, item in pairs:
           if key in value:
               raise ValueError("duplicate field")
           value[key] = item
       return value

   def constant(name):
       raise ValueError("non-standard constant " + name)

   def classify(path):
       text = path.read_text(encoding="utf-8")
       if path.name.endswith(".events.jsonl"):
           for line in text.splitlines():
               event = json.loads(line, object_pairs_hook=strict, parse_constant=constant)
               if type(event) is not dict or type(event.get("operation", "")) is not str:
                   return "incomplete"
               if event.get("operation") == "remote_changed":
                   return "invalidated"
           return ""
       state = json.loads(text, object_pairs_hook=strict, parse_constant=constant)
       blocked = state.get("blocked") if type(state) is dict else None
       if type(blocked) is not int:
           return "incomplete"
       return {0: "", 20: "invalidated", 25: "held"}.get(blocked, "incomplete")

   marker, root = map(Path, sys.argv[1:])
   saw_state = False
   kinds = set()
   try:
       start = marker.stat().st_mtime_ns
       paths = sorted(root.iterdir())
   except OSError:
       sys.exit("Qualification incomplete; prepare a fresh stage and qualify again")
   for path in paths:
       try:
           if not path.name.endswith((".json", ".events.jsonl")) or path.stat().st_mtime_ns <= start:
               continue
           saw_state = saw_state or path.suffix == ".json"
           kind = classify(path)
       except (OSError, UnicodeDecodeError, ValueError, RecursionError):
           kind = "incomplete"
       print(path, kind or "ok")
       kinds.add(kind)
   if "held" in kinds:
       sys.exit("Reject run because the boundary holds for a human")
   if "invalidated" in kinds:
       sys.exit("Reject run because preparation was invalidated")
   if "incomplete" in kinds or not saw_state:
       sys.exit("Qualification incomplete; prepare a fresh stage and qualify again")
   PY
   )
   ```

   **Check the review stop.** Exit 20 alone is ambiguous. Require both exit 20 and a fresh `APPROVE` from this run for the open PR's current head and target. In automatic merge mode, the ticket stays in `Build Review` and the review prints `Review complete; stopped before merge.` In manual merge mode, approval moves the ticket to `Merge` and the shepherd reports `halting per --no-merge`. Inspect the GitHub and ref snapshots, verify the intended destination and protected-path result, and match the [trusted publication proof](configuration.md#protected-publication-validation) to the exact PR head.

   **Invalidated preparation.** If the configured repository base advances during shadow verification, the PR head and target can stay unchanged. Review can still produce a fresh `APPROVE` and exit 20. Require the boundary check above to succeed. Under `<git common dir>/bureau/agent-boundaries/`, accept the run only if every changed `<key>.json` state has the integer `"blocked": 0` and no event in a changed `<key>.events.jsonl` has `"operation": "remote_changed"`. A state with `"blocked": 20` or a `remote_changed` event means invalidated preparation. A state with `"blocked": 25` is a hold for a human and takes precedence; resolve it through its recovery procedure before anything else. Any other value, such as 18 after a failed remote or GitHub read, duplicate fields, `NaN` or `Infinity`, an event operation that is not a string, missing fresh state, a missing boundary directory or unreadable records leave qualification incomplete; prepare a fresh stage and qualify again. The check reads the run outcome from these records and does not repeat Bureau's full validation of the state; private-state tampering stays outside the boundary, as the [known limitations](release-notes.md#known-limitations) state. Session cleanup and holds preserve both files when present. A clean run may have no event file.

   **Additional diagnostics.** Watch stderr and the temporary merge gate report (`bureau-merge-gate.*`) during the run. The shepherd deletes the report on exit. The review pipeline redirects stderr to `correctness.stderr`, `security.stderr`, `performance.stderr`, `*.late.stderr`, `merge.stderr` and `verifier-*.prompt.stderr` in its temporary directory (`$REVIEW_TMP`). On review exit 20, look for the path after `Specialist outputs preserved at`. On review exits 0, 2 and 29, the pipeline removes that directory. Also reject the run if any stderr contains `Remote base changed independently during the agent stage; publication stopped` or the report starts with `preparation-invalidated`. After invalidation, prepare a fresh stage against the current base and qualify again.

   **Disabled stage.** A disabled stage hands off with exit 20 and leaves review qualification incomplete. Its dispatch message starts with `[shepherd] $STAGE is disabled` and ends with `handing off (exit 20)`. Starting in `Build` with `implement` disabled or reaching `Spec` with `spec` disabled returns 20 without that message. Follow the configured handoff and qualify again through review. Keep dispatch paused while investigating any other stop.

   **App only.** Leave dispatch paused and recurring automation stopped. In a fresh stage session, follow the [app prepare/finish recipe](stage-protocol.md#app-stages) for the selected ticket through `code_review` without `--allow-merge`. Confirm that `finish` recorded `complete` and `APPROVE` at the prepared HEAD and that the ticket remains in `Build Review`.

   **Restart only after accepting the result.** Resolve outstanding holds and record what you observed separately from diagnostics and the [v3.13.0 release validation](release-notes-v3.13.0.md#validation). While dispatch is paused, restart the existing launcher or scheduler with the complete script set and fresh sessions. For the standard background launcher, run the following commands.

   ```sh
   bash scripts/start-agents.sh &&
     python3 -B scripts/bureau-runtime.py unpause &&
     python3 -B scripts/bureau-runtime.py status
   ```

   For app-only operation, resume the existing automation with a fresh stage session instead of starting background agents, then run `python3 -B scripts/bureau-runtime.py unpause` and `python3 -B scripts/bureau-runtime.py status`. Running loops source helpers at startup; resync alone cannot refresh them. Preserve held checkouts in full. Session history is removed on holds and after the last publication/confirmation, including EXIT preservation; dead-owner stores older than 24 hours are pruned on later preparation. Abnormal termination, removal failures, locked stores and live/reused owner PIDs may delay cleanup; do not delete private state to grant permission.

   The [v3.13.0 release validation](release-notes-v3.13.0.md#validation) records both full gate suites and the available CI results. At publication, no adopting repository had resynced to v3.13.0. The maintained adopter is skipping v3.13.0 and following the [combined upgrade to v3.13.1](#upgrade-from-v3130).

**Source-repository maintainers only.** This publication record follows the tag on main. The manual was regenerated with `python3 -B scripts/render_docs.py`, which defaults to `--ref main` for repository links. The Pages [run 50301720817](https://github.com/KaiaK808/bureau/actions/runs/50301720817) on `90eb18f` succeeded. Adopters need no Pages or workflow action. The publication record itself requires only a source checkout update. The scripts resync in step 6 applies to the release.

**Maintainer-only published-text pre-flight.** See the [v3.13.0 validation record](releases.md#v3130-validation-record) for the status of `scripts/release_preflight.py` and [pre-flight scope and limits](releases.md#pre-flight-the-published-text) for the procedure. Adopters have no pre-flight action.

**Rollback.** Pause/drain/stop as in step 1, then follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) with the recorded previous source commit, complete asset set and installer records. If you added `repo.boundary_history`, remove that block using the trusted editor recipe in step 5 before returning to a release that does not support it. Preserve subsequent work and shared holds/evidence, reconcile ownership and remote refs, run the restored diagnostics from step 7, restart fresh sessions and unpause using step 8. Returning to v3.12.3 removes the new GitHub/protected-path guards; rollback cannot undo merges, comments or other remote effects.

## Upgrade from v3.12.2

**v3.12.3**, dated **2026-12-15**, is a patch release on v3.12.2, published on **2026-12-15** as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.3). Its [release notes](release-notes-v3.12.3.md) describe compatible fixes only. No configuration key, default, protocol value or dependency changes. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. Apply the following ordered procedure.

1. **Pause, drain and preserve work.** From each adopting repository root, stop new dispatch and inspect active owners:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again and confirm that workers exited. Follow the [private inventory and backup recipe](#before-changing-an-adopting-repository), preserving unfinished work, local commits, customized scripts, installer records, user instructions, Spec Kit assets/constitution and shared holds/evidence. Keep drivers stopped until step 6.

2. **Select the source and compare installed script drift first.** Follow [source selection](#select-the-source-release): record the previous source commit, select published `v3.12.3` in the actual loaded source skill and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, inspect from the adopting root before any resync:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   Diff exit 1 means differences to review. Reconcile installation-specific incident fixes before replacement and preserve them in a coherent upgraded set. The fix is in `bureau-boundary.py`, but installation drift must be reviewed before installing the complete scripts scope. The v3.12.2 publication record itself needs only this source checkout update, with no separate adopter resync.

3. **Preview and apply the complete scripts scope as one set.** This is the scope selected by `/bureau-init --resync-scripts` (`$bureau-init --resync-scripts` in Codex). Set `BUREAU_TARGET` to the target already installed (`claude`, `codex` or `both`) and preview:

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the drift comparison and private backup. For each individually approved replacement, add its path-specific option, for example `--overwrite scripts/bureau-boundary.py`, to both preview and apply. Preview again with the exact selected options and resolve every conflict before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-boundary.py`, `bureau-config.sh`, the provider/admission helpers and the rest of the scripts scope together. No interfaces, CI or workflows resync is required. `/bureau-init --update` remains configuration-only and cannot install this fix.

4. **Keep the configuration and run diagnostics.** No configuration change or dependency installation is required. Existing optional features remain opt-in. Diagnose the mode actually used from the trusted launch environment:

   ```sh
   bash scripts/bureau-status.sh --config
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative:
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   ```

   Treat status output as private and remove credentials before sharing it. These checks do not prove live provider access. The boundary now refuses every `git fsmonitor--daemon` subcommand with exit 1 and a stderr line, runs no daemon and writes no denial evidence. Every other unknown operation still fails closed with denial evidence and exit 25. Agent publication remains denied.

5. **Optional: stop Claude Code's background plugin sync.** In headless runs, Claude Code calls Git (`ls-remote`, `clone`, `fetch` in its own plugin directory) about two minutes after start. Those calls still reach the wrapper and can hold the stage. To stop that sync, set the exact variable in the environment that starts the Claude stage:

   ```sh
   export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
   ```

   For background drivers, export it in the trusted launch shell before restarting them in step 6 so their Claude stage children inherit it. The standard launcher starts its windows in tmux, and a tmux server that is already running keeps its own environment, so also set the value on that server before the restart:

   ```sh
   tmux set-environment -g CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC 1
   ```

   For app-only operation, set it in the environment used to start the fresh Claude stage. This step is optional and changes no Bureau configuration or default. Bureau's own Claude provider is planned to set it in the next minor release; no date is promised.

6. **Resolve existing holds, restart drivers with fresh stage sessions, then resume dispatch.** A repository that held a Claude stage under v3.12.2 resolves that hold as usual before retrying the stage. Preserve the hold/evidence and local work, follow its owning recovery procedure, and confirm every old driver/provider has stopped. Resync does not clear a hold. Restart the installation's existing launcher/scheduler with the complete script set. For the standard background launcher:

   ```sh
   bash scripts/start-agents.sh
   python3 -B scripts/bureau-runtime.py unpause
   python3 -B scripts/bureau-runtime.py status
   ```

   Running loops source helpers at startup, so resync alone does not update them. For app-only operation, resume the existing automation with a fresh stage session instead of starting background agents, then run `python3 -B scripts/bureau-runtime.py unpause` and `python3 -B scripts/bureau-runtime.py status`. Qualify one representative Claude stage before leaving dispatch unattended and inspect its boundary evidence for false attempt events. The [v3.12.3 release validation](release-notes-v3.12.3.md#validation) records both full gate suites and release CI; full-stage live provider behavior and adopter qualification remain unverified. No adopting repository has resynced to v3.12.3 yet; the maintained adopter has the resync steps and plans one resync after its current change merges. Record the observed result separately from diagnostics. The optional switch in step 5 stops plugin sync; the watcher refusal alone does not address those Git calls.

**Source-repository maintainers only: Pages.** Adopters need no Pages or workflow action. The tag-bound manual uses `--ref v3.12.3`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again. The ref must be a URL-safe single component; link validation uses exact local Git index entries, including staged additions but excluding intent-to-add, rather than a remote release tree. Pages/environment settings and deployment remain separate maintainer checks. The publication record itself requires only the source checkout update, with no adopting-repository resync.

**Maintainer-only published-text pre-flight.** For v3.12.3, `scripts/release_preflight.py` with generic rules: 0 hits on `6596d1b` and 0 on tag `v3.12.3` (633 text files). The private-terms list was not used for this release. A generic pass does not establish absence of private terms; see [pre-flight scope and limits](releases.md#pre-flight-the-published-text) and the [release validation](release-notes-v3.12.3.md#validation). Adopters have no pre-flight action.

**From v3.12.1 or earlier.** Follow the [v3.12.2 upgrade](#upgrade-from-v3121) and its cumulative prerequisites first, then this patch procedure. Preserve its publication-boundary, askpass and advisor actions; select the new source release when carrying out the combined upgrade. The [v3.12.2 archive](release-notes-v3.12.2.md), [v3.12.1 archive](release-notes-v3.12.1.md) and [v3.12.0 archive](release-notes-v3.12.0.md) preserve earlier compatibility and validation limits.

**Rollback.** Pause dispatch, drain/stop all drivers as in step 1 and follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve later work and shared holds/evidence; no configuration reversal or dependency downgrade is required for this patch. Reconcile ownership and remote refs, run the restored diagnostics in step 4, restart fresh stages and unpause. Returning to v3.12.2 restores the watcher false-hold defect. Rollback cannot undo comments, merges or other remote effects.

## Upgrade from v3.12.1

**v3.12.2**, dated **2026-12-14**, is a patch release on v3.12.1, published on **2026-12-14** as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.2). Its [release notes](release-notes-v3.12.2.md) describe compatible fixes only. No configuration key, default, protocol value or dependency changes. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. Apply the following ordered procedure.

1. **Pause, drain and preserve work.** From each adopting repository root, stop new dispatch and inspect active owners:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again and confirm that workers exited. Follow the [private inventory and backup recipe](#before-changing-an-adopting-repository), preserving unfinished work, local commits, customized scripts, installer records, user instructions, Spec Kit assets/constitution and shared holds/evidence. Keep drivers stopped until step 5.

2. **Select the source and compare installed script drift first.** Follow [source selection](#select-the-source-release): record the previous source commit, select published `v3.12.2` in the actual loaded source skill and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, inspect from the adopting root before any resync:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   Diff exit 1 means differences to review. Reconcile installation-specific incident fixes before replacement and preserve them in a coherent upgraded set. The fix is in `bureau-boundary.py`, but installation drift must be reviewed before installing the complete scripts scope. The v3.12.1 publication record itself needs only this source checkout update, with no separate adopter resync.

3. **Preview and apply the complete scripts scope as one set.** Set `BUREAU_TARGET` to the target already installed (`claude`, `codex` or `both`) and preview:

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the drift comparison and private backup. For each individually approved replacement, add its path-specific option, for example `--overwrite scripts/bureau-boundary.py`, to both preview and apply. Preview again with the exact selected options and resolve every conflict before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-boundary.py`, `bureau-config.sh`, the provider/admission helpers and the rest of the scripts scope together. No interfaces, CI or workflows resync is required. `/bureau-init --update` remains configuration-only and cannot install this fix.

4. **Keep the configuration and run diagnostics.** No configuration change or dependency installation is required. Existing optional features remain opt-in. Diagnose the mode actually used from the trusted launch environment:

   ```sh
   bash scripts/bureau-status.sh --config
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative:
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   ```

   Treat status output as private and remove credentials before sharing it. These checks do not prove live provider access. The boundary now admits exactly `GIT_SSH_COMMAND=false` and an empty `GIT_PROXY_COMMAND` unchanged; every other `GIT_SSH*` or `GIT_PROXY_COMMAND` value still fails closed. Agent publication remains denied. The exception has no provider condition, so a Git call from any provider stage that carries exactly these values passes as well; the false hold was reported for Claude-provider stages.

5. **Resolve existing holds, restart drivers with fresh stage sessions, then resume dispatch.** A repository that held a Claude stage under v3.12.0 or v3.12.1 resolves that hold as usual before retrying the stage. Preserve the hold/evidence and local work, follow its owning recovery procedure, and confirm every old driver/provider has stopped. Resync does not clear a hold. Restart the installation's existing launcher/scheduler with the complete script set. For the standard background launcher:

   ```sh
   bash scripts/start-agents.sh
   python3 -B scripts/bureau-runtime.py unpause
   python3 -B scripts/bureau-runtime.py status
   ```

   Running loops source helpers at startup, so resync alone does not update them. For app-only operation, resume the existing automation with a fresh stage session instead of starting background agents, then run `python3 -B scripts/bureau-runtime.py unpause` and `python3 -B scripts/bureau-runtime.py status`. Qualify one representative Claude stage before leaving dispatch unattended and inspect its boundary evidence for false attempt events. The [v3.12.2 release validation](release-notes-v3.12.2.md#validation) records both full gate suites and release CI; full-stage live provider behavior and adopter qualification remain unverified. No adopting repository has resynced to v3.12.2 yet; the maintained adopter has the resync steps and plans one resync after its current change merges. Record the observed result separately from diagnostics.

**Source-repository maintainers only: Pages.** Adopters need no Pages or workflow action. The tag-bound manual uses `--ref v3.12.2`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again. The ref must be a URL-safe single component; link validation uses exact local Git index entries, including staged additions but excluding intent-to-add, rather than a remote release tree. Pages/environment settings and deployment remain separate maintainer checks. This publication record itself requires only the source checkout update, with no adopting-repository resync.

**Maintainer-only published-text pre-flight.** For v3.12.2, `scripts/release_preflight.py` with generic rules: 0 hits on `c80f8c4` and on tag `v3.12.2` (631 text files, run after the tag on identical trees). The private-terms list was not recreated for this release. A generic pass does not establish absence of private terms; see [pre-flight scope and limits](releases.md#pre-flight-the-published-text) and the [release validation](release-notes-v3.12.2.md#validation). Adopters have no pre-flight action.

**From v3.12.0.** Include the [v3.12.1 upgrade](#upgrade-from-v3120) before this procedure. **Rolled back to v3.11.0 because of this defect:** follow the [v3.12.0 upgrade](#upgrade-from-v3110) and its cumulative prerequisites first, then this patch procedure. **Still on v3.11.0 or earlier:** follow the same v3.12.0 upgrade first, then this procedure. Preserve its publication-boundary, askpass and advisor actions; select the new source release when carrying out the combined upgrade. The [v3.12.1 archive](release-notes-v3.12.1.md) and [v3.12.0 archive](release-notes-v3.12.0.md) preserve earlier compatibility and validation limits.

**Rollback.** Pause dispatch, drain/stop all drivers as in step 1 and follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve later work and shared holds/evidence; no configuration reversal or dependency downgrade is required for this patch. Reconcile ownership and remote refs, run the restored diagnostics in step 4, restart fresh stages and unpause. Returning to v3.12.0 or v3.12.1 restores the Claude false-hold defect. Rollback cannot undo comments, merges or other remote effects.

## Upgrade from v3.12.0

**v3.12.1**, dated **2026-12-12**, is a patch release on v3.12.0, published on **2026-12-12** as a [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.1). Its [release notes](release-notes-v3.12.1.md) describe compatible fixes only. No configuration key, default, protocol value or dependency changes. Configuration schema versions 1 and 2, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain. Apply the following ordered procedure.

1. **Pause, drain and preserve work.** From each adopting repository root, stop new dispatch and inspect active owners:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again and confirm that workers exited; stopping a launcher alone does not establish that. Follow the [private inventory and backup recipe](#before-changing-an-adopting-repository), preserving unfinished work, local commits, customized scripts, `.bureau-install.json`, `.gitignore`, user instructions, Spec Kit assets/constitution and shared holds/evidence. Keep drivers stopped until step 5.

2. **Select the source and compare installed script drift before resync.** Follow [source selection](#select-the-source-release): record the previous source commit, select published `v3.12.1` in the actual loaded source skill and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, inspect from the adopting root:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   Diff exit 1 means differences to review. Reconcile installation-specific incident fixes before replacement; preserve them in a coherent upgraded set rather than restoring old whole scripts over new helpers. The acceptance-gap fragment requires both `bureau-config.sh` and `code-review-pipeline.sh` together. The merge-authority fragment requires the corrected acceptance and reviewer helpers. Both use the complete scripts scope in step 3. The v3.12.0 publication record itself needs only this source checkout update, with no separate adopter resync.

3. **Preview and apply the complete scripts scope as one set.** Set `BUREAU_TARGET` to the target already installed (`claude`, `codex` or `both`) and preview:

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the drift comparison and private backup. For each individually approved replacement, add its path-specific option, for example `--overwrite scripts/code-review-pipeline.sh`, to both preview and apply. Preview again with the exact selected options and resolve every conflict before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-config.sh` and `code-review-pipeline.sh` together, with `bureau-acceptance.py`, `bureau-review-context.py`, `bureau-review.py` and the rest of the scripts scope. Do not copy only one changed file. No interfaces, CI or workflows resync is required. `/bureau-init --update` remains configuration-only and cannot install these fixes.

4. **Keep the existing configuration and run diagnostics.** No new/changed key or dependency needs an installation command, and no default changes in this patch. `agents.merge_mode` continues to default to `auto`; choosing `manual` still requires an explicit setting and a Merge state. Semgrep, Trivy and merge-charter enrollment remain opt-in; log scan/export and acceptance declarations remain optional, wrapper stage routing stays dormant, and unattended Claude's advisor remains off unless its existing trusted per-stage setting enables it. Inspect the existing effective settings and diagnose from the trusted launch environment:

   ```sh
   bash scripts/bureau-status.sh --config
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative:
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   ```

   Treat status output as private and remove credentials before sharing it. Diagnose the mode actually used; these checks do not prove live provider access. Existing external secrets files and the adjacent `.env` fallback retain their resolution order, with no key relocation required. If a Linear key is missing, use the [resolved-file append recipe](troubleshooting.md#linear_api_key-not-set). Already frozen acceptance briefs keep their bodies; the patch does not rewrite them.

5. **Restart drivers with fresh stage sessions, then resume dispatch.** Resolve holds through their owning recovery procedures and confirm every old driver/provider has stopped. Restart the installation's existing launcher/scheduler with the complete script set. For the standard background launcher:

   ```sh
   bash scripts/start-agents.sh
   python3 -B scripts/bureau-runtime.py unpause
   python3 -B scripts/bureau-runtime.py status
   ```

   Running loops source helpers at startup, so resync alone does not update them. For app-only operation, resume the existing automation with a new stage session instead of starting background agents, then run `python3 -B scripts/bureau-runtime.py unpause` and `python3 -B scripts/bureau-runtime.py status`. Qualify one representative ticket through its intended path before leaving dispatch unattended: inspect that pipeline-only pending checks are not acceptance gaps, failed checks/unmet criteria still count, convergence names its actual reason, and a newly generated brief names `agents.merge_mode`. For agent configuration findings, inspect the proposed diff before any merge under the existing merge policy. The [release validation](release-notes-v3.12.1.md#validation) records both full gate suites and release CI; live reviewer compliance and adopter qualification remain unverified. No adopting repository has resynced to v3.12.1 yet; the maintained adopter has the resync steps and plans one resync after its current run. Record the observed result separately from diagnostics.

**Source-repository maintainers only: Pages.** Adopters need no Pages or workflow action. The tag-bound manual uses `--ref v3.12.1`; this publication record lands on main after the tag and regenerates the manual with `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again. The ref must be a URL-safe single component; link validation uses exact local Git index entries, including staged additions but excluding intent-to-add, rather than a remote release tree. Pages/environment settings and deployment remain separate maintainer checks. This publication record itself requires only the source checkout update, with no adopting-repository resync.

**Maintainer-only published-text pre-flight.** For v3.12.1, `scripts/release_preflight.py` with generic rules: 0 hits on `a8aa508` and on tag `v3.12.1`. A run with the same recreated private-terms list as for v3.12.0 found 43 hits on `a8aa508` and on the tag, the same hit set as v3.12.0 once line numbers are ignored: all in text already published (archived notes and validation records) or in license and decision-record author lines, so none is new in v3.12.1. A generic pass does not establish absence of private terms; see [pre-flight scope and limits](releases.md#pre-flight-the-published-text) and the [release validation](release-notes-v3.12.1.md#validation). Adopters have no pre-flight action.

**From v3.11.0 or earlier.** Follow the [v3.12.0 upgrade](#upgrade-from-v3110) and its cumulative prerequisites first, including its boundary, askpass and advisor actions, then this patch procedure. The [v3.12.0 archive](release-notes-v3.12.0.md) preserves those compatibility and validation limits.

**Rollback to v3.12.0.** Run `python3 -B scripts/bureau-runtime.py pause`, drain/stop all drivers as in step 1 and follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve later work and shared holds/evidence; no configuration reversal or dependency downgrade is required for this patch. Reconcile ownership and remote refs, run the restored diagnostics in step 4, restart fresh stages and run `python3 -B scripts/bureau-runtime.py unpause`. Rollback restores the earlier prompt/output wording and cannot undo comments, merges or other remote effects.

## Upgrade from v3.11.0

**v3.12.0**, dated **2026-12-11**, is a minor release on v3.11.0, published on **2026-12-11** as a [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.12.0). The new trusted Claude-only boolean `agents.<stage>.advisor_enabled` defaults to false; no other configuration change is required. Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. See the [release notes](release-notes-v3.12.0.md) for change-level validation limits.

**Current Git requirements.** Scoped askpass discovery uses `git config --show-scope`, available since Git 2.26. Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+.

1. **Pause, drain and preserve work.** From each adopting repository root, stop new dispatch and inspect owners:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to the actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Run runtime status again; stopping the launcher does not prove workers exited. Preserve unfinished work, local commits, interrupted leases, process holds and shared evidence. Follow the [private inventory/backup recipe](#before-changing-an-adopting-repository), including customized scripts, `.bureau-install.json`, `.gitignore`, user instructions and the Spec Kit constitution. Keep drivers stopped through step 6.

2. **Select the source and compare installed drift.** Follow [source selection](#select-the-source-release) to record the previous commit, select published `v3.12.0` in the actual loaded source skill and refresh assistant discovery. With `BUREAU_SOURCE` set to that clone, inspect from the adopting root:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   Diff exit 1 means differences to review. Preserve installation-specific fixes in the coherent upgraded set; do not restore old whole scripts over new helpers. The boundary, pinned askpass, admission, advisor and CI-cause fragments all require scripts resync; the test/documentation corrections, helper-test note and v3.11.0 publication record need no additional resync of their own.

3. **Adapt custom stages and required commit checks.** Find custom publication and hook assumptions before resync:

   ```sh
   rg -n 'git[[:space:]]+(push|send-pack)|pre-commit|post-commit|run_stage_for' scripts
   ```

   Inspect indirect calls too; this search is only a starting point. Agent Git pushes are now denied for both providers with no opt-out, and agent commit hooks are skipped independently of `repo.remote_git_runs_hooks`. Retain local edits/commits where the stage permits them. Remove publication from the agent prompt and put it after successful agent completion in the owning trusted shell. Move required pre-commit/post-commit validation into explicit trusted shell checks or CI. Adapt this sequence inside the existing registered stage after its normal configuration, authentication and ownership setup; set `STAGE_PROMPT` to its local-work-only prompt and `REQUIRED_COMMIT_CHECK` to the trusted required validation script:

   ```sh
   : "${STAGE_PROMPT:?Set the stage prompt; publication belongs to the shell}"
   : "${REQUIRED_COMMIT_CHECK:?Set the trusted required validation script}"
   bureau_publication_prepare || exit $?
   run_stage_for implement "$STAGE_PROMPT" || exit $?
   bash "$REQUIRED_COMMIT_CHECK" || exit 14
   PUBLISH_SHA=$(git rev-parse --verify 'HEAD^{commit}') || exit 24
   bureau_publish_stage "$PUBLISH_SHA" || exit $?
   ```

   Replace `implement` with the owning stage's supported key and preserve its normal gates, exit handling and cleanup. The canonical ticket branch must already be resolved in `BRANCH`/`FEATURE_BRANCH`; do not publish a protected base. Use the existing expected-old-head lease for a rebase. Shell commits and remote publication retain their existing hook policies. Do not substitute a raw `git push` or a provider subprocess for `bureau_publish_stage`. See [the boundary contract](configuration.md#agent-git-publication-boundary) for pinning and reconciliation behavior.

4. **Prepare trusted askpass selection and check dependencies.** In the same trusted environment that launches drivers, inspect versions and direct helper selection privately:

   ```sh
   git --version
   git config --no-includes --show-scope --get-all core.askPass
   bash --version
   python3 --version
   jq --version
   node --version
   gh auth status
   ```

   **Current Git requirements.** Scoped askpass discovery uses `git config --show-scope`, available since Git 2.26. Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+. A missing `core.askPass` returns 1 and is normal if none is selected. Other dependencies remain Bash 3.2+, Python 3.9+, jq, Node 18+ for the shared scheduler and authenticated `gh` for GitHub stages. No new package, scanner or provider is needed. The admission fix's empty `--refmap=` is accepted by supported Git versions; its recorded execution was on Git 2.50.1, and askpass execution on Git 2.26 remains unverified.

   Askpass-based push authentication keeps working through trusted-shell `GIT_ASKPASS`, `SSH_ASKPASS` or a direct system/global `core.askPass`. Helpers must resolve to absolute executables outside the checkout, primary worktree, Git administrative directories and temporary roots, including the system temporary directory and inherited `TMPDIR`/`TEMP`/`TMP`. Symlink/case aliases into refused roots also fail with 24. If a helper is in one of those locations, set `OLD_ASKPASS` to its current executable and `TRUSTED_ASKPASS` to a new absolute destination in a private persistent directory outside all those roots, then relocate and select it in the launch environment:

   ```sh
   : "${OLD_ASKPASS:?Set the existing trusted executable}"
   : "${TRUSTED_ASKPASS:?Set a new absolute path outside worktrees and temp roots}"
   mkdir -p "$(dirname "$TRUSTED_ASKPASS")"
   install -m 700 "$OLD_ASKPASS" "$TRUSTED_ASKPASS"
   export GIT_ASKPASS="$TRUSTED_ASKPASS"
   # For an SSH helper instead, export SSH_ASKPASS to its trusted path.
   # Preserve a needed SSH_ASKPASS_REQUIRE as never, prefer or force.
   ```

   Preserve any helper-relative resources when relocating it. Already valid helpers need no move. For a trusted selection currently loaded through a system/global include, move that selection into the direct global file, or use the environment recipe above. For the direct global option, run `git config --global core.askPass "$TRUSTED_ASKPASS"` after setting its trusted executable path. Review precedence privately with `git config --no-includes --show-scope --get-all core.askPass`; system/global values are eligible, with the last global value winning, including XDG discovery. Repository/command/worktree askpass settings and all `include`/`includeIf` selections are ignored; includes produce a diagnostic while direct settings remain available. No existing remote URL needs changing, and repository `credential.helper` and `core.sshCommand` retain their existing behavior.

   Helpers are pinned by resolved path without a hash or owner check. Pins require an `askpass_env` mapping with string helper paths; `SSH_ASKPASS_REQUIRE`, when present, must be `never`, `prefer` or `force`. An empty mapping is valid when no helper is selected. Older pins without the mapping, non-mapping records and wrongly typed values latch 24 during preparation, confirmation, publication, completion and status reads. Do not edit or reuse those pins; preserve their evidence and start fresh stage sessions in step 7 after resolving holds.

5. **Preview and apply the complete scripts scope.** Use the existing installed target (`claude`, `codex` or `both`):

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Resolve conflicts against the private backup and drift review. Add path-specific `--overwrite` options only for individually approved replacements, for example `--overwrite scripts/bureau-config.sh`, to both preview and apply. Preview again with those exact options and resolve all remaining conflicts before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-boundary.py`, `bureau-config.sh`, `bureau-provider.py`, `bureau-admission.py`, `bureau-acceptance.py`, `bureau-conflicts.py`, `bureau-stage.md`, `codex-stage-runner.sh` and every stage/publication caller together with the rest of the scripts scope. Partial helper updates or a running old driver are unsupported. No adopter interfaces, CI or workflows resync is required; `/bureau-init --update` remains configuration-only. If adopter tests extract single helpers, inspect them with `rg -l 'bureau-config[.]sh' tests` and apply the [three-redaction-helper recipe](#adopting-repository-tests-that-copy-single-helpers), including the complete scripts directory and `python3`; tests sourcing the whole library need no change.

6. **Keep the advisor default or explicitly opt in, then diagnose.** No configuration edit is needed to keep unattended Claude's advisor off. To opt in for a selected Claude stage, edit the actual trusted configuration passed to the provider, preserving unrelated keys, and set the JSON boolean `agents.<stage>.advisor_enabled` to `true`. For example, merge `"advisor_enabled": true` into the existing `agents.implement` object for implementation; do not replace the rest of that object. Set false or remove the key to keep the default. Inspect only that key and describe the selected stage from the trusted launch environment:

   ```sh
   BUREAU_STAGE=implement # replace with the selected stage
   : "${BUREAU_CONFIG:?Set the actual trusted configuration file}"
   export BUREAU_CONFIG
   jq --arg stage "$BUREAU_STAGE" '.agents[$stage].advisor_enabled' "$BUREAU_CONFIG"
   python3 -B scripts/bureau-provider.py --config "$BUREAU_CONFIG" --stage "$BUREAU_STAGE" --describe
   python3 -B scripts/bureau-doctor.py --mode background
   # App-only alternative:
   python3 -B scripts/bureau-doctor.py --mode app
   python3 -B scripts/bureau-runtime.py status
   ```

   Only JSON true/false are accepted; a present null, string or number fails with 22. Absence or false forces `CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1`; true removes it, including an inherited value, and permits Claude's configured advisor without selecting a model. Codex ignores this key. There is no other configuration change. CI-cause evidence reuses `agents.merge_ci_queued_grace_seconds`; existing frozen briefs keep their bodies. Semgrep, Trivy, merge-charter enrollment and log scan/export remain opt-in; acceptance declarations remain optional and test-wrapper stage routing stays dormant. Doctor/describe are diagnostics, not live qualification, and do not load the secrets file themselves.

7. **Restart with fresh stage sessions and resume dispatch.** Resolve inaccessible state, failed publications and interrupted-run/process holds through their owning recovery procedures. For a boundary hold, inspect the preserved `publication-boundary.json` provider event and `<git common dir>/bureau/agent-boundaries/` state privately, reconcile the observed remote refs and local work, and resolve its human hold before preparing a fresh stage. Initial remote-read failures remain latched even after connectivity recovers. Never delete leases, edit pins to clear a failure or reset user-owned worktrees. Confirm every old driver/provider has stopped; restart the installation's original launcher/scheduler on the complete script set. For the standard background launcher:

   ```sh
   bash scripts/start-agents.sh
   python3 -B scripts/bureau-runtime.py unpause
   python3 -B scripts/bureau-runtime.py status
   ```

   Running loops source helpers at startup, so a resync alone does not update them. For app-only operation, resume the existing automation with a new stage session instead of starting background agents, and run `unpause` if paused. Qualify one representative ticket through its intended path before leaving dispatch unattended. The [release validation](release-notes-v3.12.0.md#validation) records both full gate suites and release CI; live authentication, advisor behavior, Actions cause attribution and adopter qualification remain unverified. No adopting repository has resynced to v3.12.0; the maintained adopter plans one resync to the next patch release.

**Source-repository maintainers only: Pages.** Adopters need no Pages or workflow action. In this repository's GitHub settings, open **Settings → Pages → Build and deployment**, select **GitHub Actions** as the source, then open **Settings → Environments → github-pages → Deployment branches and tags**, select **Selected branches and tags** and allow only the `main` branch. The workflow accepts only main and explicitly checks it out. The tag-bound manual was regenerated in `ffab0dc` with `python3 -B scripts/render_docs.py --ref v3.12.0`; this publication record lands on main after the tag and uses `python3 -B scripts/render_docs.py --ref main`, so main's manual repository links follow main again. The ref must be a URL-safe single component; link validation uses exact local Git index entries, including staged additions but excluding intent-to-add, rather than a remote release tree. Pages/environment settings and deployment remain separate maintainer checks. The v3.11.0 publication record and helper-test note require only the source update themselves.

**Maintainer-only published-text pre-flight.** For v3.12.0, `scripts/release_preflight.py` with generic rules found 0 hits on `ffab0dc`, on merge commit `b273fc1` and on tag `v3.12.0`. A recreated private-terms list found 43 hits on `a3bddee`, all in text already published with v3.11.0 (its archived notes and validation record) or in license and decision-record author lines; none is new in v3.12.0. The v3.11.0 private-terms list was not available. A generic pass does not establish absence of private terms; see [pre-flight scope and limits](releases.md#pre-flight-the-published-text) and the [release validation](release-notes-v3.12.0.md#validation). Adopters have no pre-flight action.

**From earlier versions.** Apply the cumulative [v3.11.0 steps](#upgrade-from-v3100), then this ordered procedure.

**Rollback to v3.11.0.** Run `python3 -B scripts/bureau-runtime.py pause`, drain/stop all drivers as in step 1 and follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete previous assets and installer records. Preserve later work and shared holds/evidence; remove any newly added advisor opt-in from the trusted configuration if returning to the earlier configuration. Reconcile remote refs and ownership, run the restored diagnostics and start fresh stages before `python3 -B scripts/bureau-runtime.py unpause`. Rolling back removes publication-boundary safeguards and restores inherited unattended advisor behavior; it cannot reverse a remote write or retract published text.

## Upgrade from v3.10.0

**v3.11.0**, dated **2026-12-02**, is a minor release on v3.10.0, published on **2026-12-02** as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.11.0). No `.bureau.json` key is added, changed or given a new default; no configuration migration is required. Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. See the [release notes](release-notes-v3.11.0.md) for change-level validation limits.

### Drain drivers and install the complete scripts scope

1. Stop new dispatch and inspect active owners from the adopting repository root:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the installation's launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal controls. For the standard tmux launcher, run `tmux list-sessions`, set `BUREAU_SESSION` to its actual session and run `tmux kill-session -t "$BUREAU_SESSION"`. Inspect runtime status again; stopping a launcher does not prove all workers exited. Preserve unfinished work, interrupted leases, process holds and shared evidence.

2. Follow [source selection](#select-the-source-release): record the previous commit, select published `v3.11.0` in the actual source skill and refresh assistant discovery. Follow the [inventory and private backup recipe](#before-changing-an-adopting-repository), including `.bureau-install.json`, `.gitignore`, customized scripts, user instructions, Spec Kit assets/constitution, local commits and shared runtime records. Compare installed drift before applying anything; from the adopting root with `BUREAU_SOURCE` set to the actual selected source clone, inspect:

   ```sh
   git -C "$BUREAU_SOURCE" describe --tags --always --dirty
   diff -ru "$BUREAU_SOURCE/templates/scripts" scripts
   ```

   A diff exit of 1 means differences to review. Preserve local incident fixes in the coherent upgraded set; do not copy old whole files back over the new helpers.

3. Preview the **complete scripts scope** with the existing installed target (`claude`, `codex` or `both`):

   ```sh
   BUREAU_TARGET=claude # replace with the installed target
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Resolve conflicts against the private backup. For each individually approved replacement, add its path-specific `--overwrite`, for example `--overwrite scripts/bureau-config.sh`, to both preview and apply. Preview again with those exact options; resolve all remaining conflicts before applying:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Install `bureau-redact.py`, `bureau-provider.py`, `bureau-secrets.py`, `bureau-scan.py`, `bureau-acceptance.py`, `bureau-review-context.py`, `bureau-hold-context.py`, `bureau-config.sh` and `code-review-pipeline.sh` together with the rest of the scripts scope, including the implementation, merge and upstream publication callers. The provider-log, outbound-redaction and scan-bound fragments require this full scope; the locator-anchor fragment's `code-review-pipeline.sh` resync is included. Mixed helper/parser or notice/body formats are not a supported upgrade. No interfaces, CI or workflows resync is required from v3.10.0. `/bureau-init --update` remains configuration-only. Keep drivers stopped until diagnostics and restart below.

### Defaults, dependencies and publication refusals

No `.bureau.json` edits or new dependencies are needed. Keep the existing Bash 3.2+, Python 3.9+, git and jq, Node 18+ for the shared scheduler and authenticated `gh` for background GitHub stages. Redaction uses local Python standard-library helpers and needs no external scanner, database or provider call. To inspect the launch environment before restart:

```sh
bash --version
python3 --version
git --version
jq --version
node --version
gh auth status
```

Outbound publication redaction now runs by default for generated Linear, GitHub and Telegram prose without an enable switch. **CR (including CRLF), NUL, other C0 controls except HT/tab and LF, DEL and C1 controls (U+007F through U+009F) refuse with scanner exit 2 and no stdout.** The helper withholds the publication and logs `Secret scanner failed; publication stopped.` Required review reservation/verdict, PR creation and merge-message failures keep stage exit 18; required implementation holds keep 24 and name the failed step without printing body text. Diagnostic comments and alerts stay best effort and do not replace selected hold/exit decisions; acceptance delivery stays pending for retry. A failed review reservation stops before paid specialist calls; an unavailable secret check retains local `not_measured`, `REQUEST_CHANGES` and `SECRET FLOOR` output. Scanner exit 2 does not turn a required publication failure into a top-level queue-empty result.

When publication refuses, keep the work held, inspect its private local source and regenerate CRLF text with LF. Correct any other forbidden control at the source rather than deleting arbitrary bytes that could join credential fragments. Set `OUTBOUND_TEXT_FILE` to that private source, `OUTBOUND_LF_FILE` to a new private file and `PUBLICATION_PREVIEW` to a private preview file, all outside repository trees. This local recipe converts only CRLF, then exercises the same publication scanner without contacting a transport:

```sh
: "${OUTBOUND_TEXT_FILE:?Set the private publication source file}"
: "${OUTBOUND_LF_FILE:?Set a new private LF-only output file}"
: "${PUBLICATION_PREVIEW:?Set a private preview output file}"
python3 -B - "$OUTBOUND_TEXT_FILE" "$OUTBOUND_LF_FILE" <<'LF'
from pathlib import Path
import os
import sys
body = Path(sys.argv[1]).read_bytes().replace(b'\r\n', b'\n')
with os.fdopen(os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as output:
    output.write(body)
LF
(umask 077; python3 -B scripts/bureau-redact.py publish < "$OUTBOUND_LF_FILE" > "$PUBLICATION_PREVIEW")
```

Proceed only when the scanner exits 0 and the private preview is reviewed. Standalone CR or another forbidden control still refuses; correct the generator and repeat with a fresh output file. This preview sees only inherited exported credentials; real shell helpers also snapshot matching unexported credentials. Resume the original publication through its owning stage/helper, retaining the same attempt/hold reservation for a retry; do not post raw text manually to bypass refusal. The scanner's notice contains counts and rule IDs; an exact caller-credential hit also warns to rotate that credential through its issuer. Keep raw logs and any `bash -x` output private because stage tracing can include input before redaction. See [publication and export behavior](configuration.md#secret-scanning-and-provider-log-exports).

The committed-secret review floor remains always on, independent of optional Semgrep/Trivy. It now measures one sorted pass of at most 5,000 surviving changed files. Above that bound review remains blocking `not_measured` with the distinct reason `changed files exceed the secret scan limit`; no flag, environment or configuration override is supported. Malformed or newline-suffixed locator/rule IDs and malformed head OIDs remain held as unmeasured. To inspect a held range locally, set the exact base/head from its review evidence and run:

```sh
: "${BUREAU_REVIEW_BASE:?Set the review base commit}"
: "${BUREAU_REVIEW_HEAD:?Set the review head commit}"
python3 -B scripts/bureau-secrets.py --repo . \
  --base "$BUREAU_REVIEW_BASE" --head "$BUREAU_REVIEW_HEAD"
```

For the distinct file-limit reason, keep the hold and divide the work into independently reviewable ranges within the bound through the normal branch/PR workflow, then request fresh review at the resulting heads. Do not suppress the limit or reuse approval from an unmeasured range. The 1 MiB per-version blob bound, 15-second Git command timeout, per-file patch validation, global 20-finding cap and existing base-only exception policy remain.

Semgrep, Trivy and merge-charter enrollment remain opt-in with their existing configuration. Existing enrolled policy remains active; acceptance declarations remain optional and test-wrapper stage routing stays dormant. There is no design-foundation key or command to enable: that merge contains specification documents only.

### Adopting-repository tests that copy single helpers

Generated comments, Telegram alerts, implementation holds and the acceptance brief now pass through `bureau_redact` in `scripts/bureau-config.sh`. Tests that source the whole file need no change. A test that copies single functions out of that file, for example `post_comment`, `comment_on_branch_pr`, `alert_telegram` or `post_implementation_hold` with `sed -n '/^post_comment() {/,/^}/p'`, must now also copy `bureau_redact`, `_bureau_redact_snapshot` and `_bureau_redact_python`. It must set `_BUREAU_SCRIPTS_DIR` to the complete installed scripts directory, whose `bureau-redact.py` loads `bureau-secrets.py`, `bureau-scan.py` and `bureau-provider.py`, and keep `python3` on `PATH`. The copied callers keep needing their other existing helpers as before. Without the three redaction helpers, the directory or `python3`, a copied caller stops with a missing-command error or withholds the publication with `Secret scanner failed; publication stopped.`, so tests that expect a comment or alert fail after the resync. To find such tests, list the test files that name `bureau-config.sh`, then inspect each for function copies; a copy can span several lines, and a path held in a variable or built at run time does not match:

```sh
grep -rl 'bureau-config[.]sh' tests
```

Bureau's own test harness copies the three helpers the same way in `tests/lib/harness.sh`.

### Optional local provider-log scan and export

The scripts resync installs `bureau-redact.py` and its sibling rule/scanner/provider helpers. Operators can use the commands explicitly; they do not upload logs or alter originals. Set `RUN_LOG_DIR` to the actual private provider-run directory and `EXPORT_DIR` to an existing directory outside all repository worktrees, choosing a new export destination:

```sh
: "${RUN_LOG_DIR:?Set the original provider-run directory}"
: "${EXPORT_DIR:?Set an existing private directory outside worktrees}"
python3 -B scripts/bureau-redact.py scan "$RUN_LOG_DIR"
python3 -B scripts/bureau-redact.py export "$RUN_LOG_DIR" "$EXPORT_DIR/redacted-run"
```

`scan` returns 0 for clean, 1 for hits and 2 for errors. Review `REDACTION.txt` and the exported copy privately before sharing; export can return 2 after writing safe files and omitting unsafe ones. Consumers must accept omitted streaming payload subtrees (even harmless text), marker strings in place of payload objects, opaque fragment references, masked invalid indices/event names and `fragment_payloads_omitted` totals counted by subtree rather than nested strings. Keep raw logs for stream analysis. Use `scan` for fragment-concatenated detections; assembly beyond 16,777,216 characters or 262,144 relevant records adds `stream-limit` and can leave counts incomplete. Other encodings, cross-file secrets and arbitrary private prose remain outside coverage. There is no configuration migration.

### Maintainer-only source changes

The v3.10.0 publication record and design foundation specification need only the source update above; they require no adopter resync or configuration change themselves. The offline release pre-flight is a maintainer release step with no adopter action. From the selected Bureau source checkout, a maintainer sets the exact candidate ref before tag authorization, then repeats against the tag before publication:

```sh
: "${BUREAU_RELEASE_REF:?Set the exact candidate commit or release tag}"
python3 -B scripts/release_preflight.py --ref "$BUREAU_RELEASE_REF"
# With an external UTF-8 private-terms file, outside repository trees:
: "${BUREAU_PRIVATE_TERMS:?Set the external private-terms file}"
python3 -B scripts/release_preflight.py --ref "$BUREAU_RELEASE_REF" \
  --private-terms "$BUREAU_PRIVATE_TERMS"
```

Exit 1 holds the candidate for findings; exit 2 blocks for usage/Git/input failures, including release blobs above 256 MiB, which require separate review before a candidate can pass. Neither means permission to bypass the scan. A generic pass without private terms cannot establish their absence. Follow [pre-flight scope, term format and limits](releases.md#pre-flight-the-published-text); this is not a history/binary audit and scans only full-line `#` comments under tests. For v3.11.0 the maintainer ran them with private terms after the publication go and before the merge, with 0 hits on the release head and on the tag; see the [release validation](release-notes-v3.11.0.md#validation).

### Diagnose, restart drivers and resume dispatch

Run diagnostics in the trusted launch environment, selecting the mode actually used by the installation:

```sh
python3 -B scripts/bureau-doctor.py --mode background
# App-only alternative:
python3 -B scripts/bureau-doctor.py --mode app
python3 -B scripts/bureau-runtime.py status
```

Resolve inaccessible state, publication failures and interrupted-run/process holds without deleting leases or resetting user-owned worktrees. Confirm all old drivers stopped, then restart the original launcher/scheduler on the complete script set. A loop sources helpers at startup, so a file resync alone does not update a running driver. For the standard background launcher:

```sh
bash scripts/start-agents.sh
python3 -B scripts/bureau-runtime.py unpause
python3 -B scripts/bureau-runtime.py status
```

For app-only use, resume its existing automation instead of starting background agents; run `unpause` if paused. Qualify a representative ticket through the intended path before leaving dispatch unattended. No full release suite or live adopter qualification is claimed here.

**From earlier versions.** Apply the cumulative [v3.10.0 steps](#upgrade-from-v392), then this upgrade.

**Rollback to v3.10.0.** Pause with `python3 -B scripts/bureau-runtime.py pause`, stop all drivers as above and follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete v3.10.0 assets and installer records from the private backup. Preserve subsequent work, compatible configuration and shared evidence/holds; no schema migration needs reversal. Rolling back removes publication redaction/refusal safeguards and cannot retract published text or undo credential exposure. Rotate exposed credentials through their issuer before reuse. Re-run the restored diagnostics and reconcile ownership before restarting.

## Upgrade from v3.9.2

**v3.10.0**, dated **2026-11-28**, is a minor release on v3.9.2, published on **2026-11-28** as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.10.0). Configuration schema versions 1 and 2, Spec Kit 1.2.2, the v3 exit vocabulary and current-workspace prepare/finish protocol remain. See the [release notes](release-notes-v3.10.0.md) for change-level validation limits.

### Drain, select the source and resync

1. Stop new dispatch and inspect owners from the adopting repository root:

   ```sh
   python3 -B scripts/bureau-runtime.py pause
   python3 -B scripts/bureau-runtime.py status
   git worktree list
   ```

   Let active stages finish, then stop the existing launcher, scheduler, shepherds, queue loops, dispatchers and supervisors through their normal stop controls. For the standard tmux launcher, identify its session with `tmux list-sessions`, then run `tmux kill-session -t "$BUREAU_SESSION"` after setting that variable to the installation's session. A stopped launcher does not prove all workers have exited; inspect runtime status again. Preserve interrupted leases and process holds rather than deleting them.

2. Follow [source selection](#select-the-source-release): record the previous commit, select published `v3.10.0` in the actual source skill and refresh discovery. Follow the [inventory and private backup recipe](#before-changing-an-adopting-repository), including `.bureau-install.json`, `.gitignore`, customized assets, user instructions, Spec Kit assets/constitution, local commits and shared runtime records. Compare installed-script drift before applying upstream files; retain local incident fixes in the coherent upgraded set.

3. **Before scripts resync or restart**, follow [Publish sanitized default-branch policy](#publish-sanitized-default-branch-policy) to back up the local configuration, explicitly stage only the sanitized `.bureau.json`, obtain human review/merge and verify the committed policy. The reader requires this default-branch file; changing the normally ignored local configuration alone is insufficient.

   Prefer a dedicated App and its real slug, such as `app:bureau-reviewer`. A human publisher uses `user:review-publisher`; Actions uses `app:github-actions`. Run `gh api user --jq .login` under the review publisher's credentials to identify a human login; App publishers must use the App's slug. See [trusted merge publishers](#trusted-merge-publishers). Missing/invalid policy holds automatic merges with 25. Manual mode warns on absence and rejects present invalid policy. Shared identities trust everyone using that principal. Stop the merger before emergency revocation because policy is pinned per run.

4. Preview the **complete scripts scope** from each adopting repository root, with its existing installed target (`claude`, `codex` or `both`):

   ```sh
   BUREAU_TARGET=claude
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Review conflicts against the private backup. For each approved replacement, add a path-specific `--overwrite`, such as `--overwrite scripts/merge-pipeline.sh`, and preview again. Preserve intentional drift and resolve all remaining conflicts before applying the same approved options:

   ```sh
   python3 -B "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

   Include `bureau-charter.py`, `bureau-env.sh`, `bureau-merge-review.py`, `bureau-secrets.py`, the review parser/pipeline, provider/doctor, dispatcher/runtime, process helper and wrapper as one set. Mixed secret helper/parser formats remain blocking not-measured results. This release requires no interfaces, CI or workflows resync from v3.9.2; `--update` changes configuration only. Restart every driver on this complete set after the remaining steps.

### Publish sanitized default-branch policy

Run from the adopting repository root with dispatch stopped and authenticated `gh`. Use the selected, trusted `BUREAU_SOURCE` from [source selection](#select-the-source-release); its template reader is available before scripts resync. Replace `owner/repository` with the GitHub repository that `origin` actually identifies, and confirm that with `git remote -v`. Run each block only after the preceding block succeeds; stop on any error. Keep the variables in the same shell.

Back up the resolved local configuration privately **before** publication. Doctor uses `runtime.config_for(runtime.root_for(repo))`: an existing `BUREAU_CONFIG` override wins, then the worktree's `.bureau.json`, then `.bureau.json` beside the shared Git directory. Use the selected source's resolver in the same adopting repository root and environment that will run doctor. Create a separate worktree from the actual default branch so the local configuration, branch and index remain intact. Use an unused publication branch name if this one already exists:

```sh
BUREAU_ADOPTER=$(git rev-parse --show-toplevel) &&
BUREAU_LOCAL_CONFIG=$(python3 -B - "$BUREAU_SOURCE" "$BUREAU_ADOPTER" <<'PYTHON'
import importlib.util
from pathlib import Path
import sys
path = Path(sys.argv[1]) / 'templates/scripts/bureau-runtime.py'
spec = importlib.util.spec_from_file_location('bureau_runtime', path)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
print(runtime.config_for(runtime.root_for(sys.argv[2])).resolve())
PYTHON
) &&
BUREAU_GITHUB=owner/repository &&
BUREAU_DEFAULT=$(gh api "repos/$BUREAU_GITHUB" --jq .default_branch) &&
BUREAU_POLICY_DIR=$(umask 077 && mktemp -d "${TMPDIR:-/tmp}/bureau-policy.XXXXXX") &&
cp -p "$BUREAU_LOCAL_CONFIG" "$BUREAU_POLICY_DIR/local.bureau.json" &&
git fetch origin "$BUREAU_DEFAULT" &&
git worktree add -b bureau/publish-merge-policy "$BUREAU_POLICY_DIR/worktree" "origin/$BUREAU_DEFAULT"
```

Write only the sanitized policy keys needed by the readers; never copy the local backup into the publication worktree. Inspect any existing committed policy first:

```sh
if [ -f "$BUREAU_POLICY_DIR/worktree/.bureau.json" ]; then
  cat "$BUREAU_POLICY_DIR/worktree/.bureau.json"
fi
```

Replace the example publisher with the real typed identity. If policy is already committed, retain its other required, reviewed policy keys in the JSON below, including any `agents.merge_charter` and `agents.merge_approvers`. For charter publication, use the [charter example](#optional-merge-charter-enrollment) instead, retaining `agents.merge_publishers`. Exclude credentials, local repository paths and machine-specific settings; keep secrets in the external secrets file.

```sh
cat > "$BUREAU_POLICY_DIR/worktree/.bureau.json" <<'JSON'
{"agents":{"merge_publishers":["app:bureau-reviewer"]}}
JSON
git -C "$BUREAU_POLICY_DIR/worktree" add -f -- .bureau.json &&
git -C "$BUREAU_POLICY_DIR/worktree" diff --cached --check &&
git -C "$BUREAU_POLICY_DIR/worktree" diff --cached -- .bureau.json
```

The explicit `git add -f -- .bureau.json` stages that one file even when ignored. Inspect the complete staged diff for secrets and unintended policy removal before committing. Then publish a PR for human review:

```sh
git -C "$BUREAU_POLICY_DIR/worktree" commit -m "chore: publish trusted merge policy" &&
git -C "$BUREAU_POLICY_DIR/worktree" push -u origin bureau/publish-merge-policy &&
gh pr create --repo "$BUREAU_GITHUB" --base "$BUREAU_DEFAULT" --head bureau/publish-merge-policy \
  --title "Publish trusted merge policy" --body "Publish sanitized default-branch policy for human review and merge before Bureau resync."
```

A human must review and merge this PR into the actual default branch; do not route the policy change through automatic merge. After that merge, verify the remote file and run the trusted reader's read-only policy check **before resync**:

```sh
BUREAU_DEFAULT=$(gh api "repos/$BUREAU_GITHUB" --jq .default_branch) &&
git -C "$BUREAU_ADOPTER" fetch origin "$BUREAU_DEFAULT" &&
git -C "$BUREAU_ADOPTER" show "origin/$BUREAU_DEFAULT:.bureau.json" &&
BUREAU_PUBLISHER_POLICY=$(python3 -B "$BUREAU_SOURCE/templates/scripts/bureau-merge-review.py" policy "$BUREAU_GITHUB") &&
printf '%s\n' "$BUREAU_PUBLISHER_POLICY" | jq -e \
  --arg expected "$(git -C "$BUREAU_ADOPTER" rev-parse "origin/$BUREAU_DEFAULT")" \
  '.kind == "ok" and .commit == $expected and (.entries | length > 0)'
```

Require `true` and a successful exit from `jq`; inspect the committed publisher identities against the approved diff. The reader can exit successfully with a `policy` or `read` error result, so exit status alone is insufficient. If the default branch moved between reads, fetch and verify again. The read-only check accepts publisher policy; charter validation and enrollment remain the separate steps below. Next update the **resolved local configuration** that doctor reads, before resync and diagnostics. Keep the same shell, repository root and environment so `$BUREAU_LOCAL_CONFIG` still selects the file backed up above:

```sh
BUREAU_LOCAL_TMP=$(umask 077 && mktemp "$(dirname "$BUREAU_LOCAL_CONFIG")/.bureau-publishers.XXXXXX") &&
jq -e --argjson policy "$BUREAU_PUBLISHER_POLICY" \
  'if $policy.kind == "ok" and ($policy.entries | type == "array" and length > 0)
   then .agents.merge_publishers = $policy.entries
   else error("Publisher policy has not passed verification") end' \
  "$BUREAU_LOCAL_CONFIG" > "$BUREAU_LOCAL_TMP" &&
mv -- "$BUREAU_LOCAL_TMP" "$BUREAU_LOCAL_CONFIG" &&
jq .agents.merge_publishers "$BUREAU_LOCAL_CONFIG"
```

This copies the approved entries into the local configuration, preserving every other setting. Retain the resolved-file backup through the upgrade. On failure, stop and remove only the unused `$BUREAU_LOCAL_TMP` if it was created; do not replace the configuration with partial output. Return to the [scripts resync step](#drain-select-the-source-and-resync) only after remote verification and this local update succeed.

### Review defaults and optional configuration

The committed-secret review floor is always active when review runs, including approval reuse. No scanner binary, database, Trivy setup or enable switch is required. Inspect synthetic credential fixtures and use narrowly reviewed base exceptions if needed; a branch-only exception cannot suppress itself. Create or edit the pinned base's `.bureau/secret-exceptions.json` through normal human review using this format, replacing selectors, owner, reason and expiry with approved values:

```json
[{"id":"aws-access-key-id","file":"fixtures/credentials.txt","owner":"security-team","reason":"Approved synthetic fixture","expires":"2027-01-01"}]
```

Use a future ISO date or timezone-aware timestamp; expired or malformed exceptions do not grant a pass. See [committed secrets](configuration.md#committed-secrets) for bounds and locator resolution. The scan covers added committed physical lines, not intermediate commits, decoded content or all possible secrets. Findings and unmeasured scans prevent approval; BLOCK and review caps remain in force.

Every background Claude child now forces `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, including when the parent sets 0; interactive sessions outside Bureau remain unchanged. Doctor lists inherited user MCP/plugin names and reports unreadable files, without persisting drift. Existing `agents.providers.claude.config_dir` or overriding `BUREAU_CLAUDE_CONFIG_DIR` can select an optional lean profile. To use one, create an operator-owned directory and authenticate it separately:

```sh
BUREAU_CLAUDE_CONFIG_DIR="$HOME/.bureau-claude"
mkdir -p "$BUREAU_CLAUDE_CONFIG_DIR"
CLAUDE_CONFIG_DIR="$BUREAU_CLAUDE_CONFIG_DIR" claude
export BUREAU_CLAUDE_CONFIG_DIR
python3 -B scripts/bureau-provider.py --stage implement --describe
```

Keep the same export in the trusted launch environment, or set `agents.providers.claude.config_dir` to that existing absolute directory (or a `~/` path) in `.bureau.json`. Environment selection wins. The configured profile needs its own login and silences the inheritance warning; leaving it unset retains inheritance with auto-memory disabled. Provider description reports selection without a model call. See [profile resolution and inventory limits](provider-runtime.md#claude-configuration-directory).

The new `repo.test_wrapper` stays disabled when absent or `[]`. `repo.test_wrapper_start_timeout_seconds` defaults to 21600 and must be finite, greater than 0 and at most 86400 even when disabled. After scripts resync, a future wrapper declaration would be a literal argv array beginning with an absolute executable outside tested checkouts, for example `["/opt/bureau/bin/test-slot", "--project", "sample"]`. **Stage routing remains dormant**: configuring this primitive changes no current launch, timer, build key or evidence format. Leave both keys absent for current stage behavior, and run doctor below to inspect any existing declaration without invoking it or acquiring a slot.

No new runtime dependency is required. Keep Bash 3.2+, Python 3.9+, git and jq, Node 18+ for the shared scheduler, and authenticated `gh` for background GitHub stages. Optional charter activation uses the existing GitHub and Linear access; the secret scanner and acceptance validator use only local Git/Python standard-library capabilities. No scanner pin or configuration schema migration is introduced.

### Optional merge charter enrollment

`agents.merge_charter` is new and opt-in. An absent or disabled declaration does not enroll. An unenrolled merge still performs exactly one local Git common-directory read, with hooks off and inherited `GIT_*` overrides removed only for that call, without additional service calls. Run merges from a work tree; repair failed lookups or inaccessible enrollment before retrying. Existing enrollment remains active across resync and cannot be disabled by changing a checkout flag.

To opt in, follow the same [sanitized policy publication recipe](#publish-sanitized-default-branch-policy), using the JSON below while retaining the real `agents.merge_publishers` and other required policy. Complete its backup, explicit staging, human review/merge and default-branch verification before resync or enrollment. Configure a local Merge state for human handoff. A label queue and exception example is:

```json
{
  "agents": {
    "merge_publishers": ["app:bureau-reviewer"],
    "merge_charter": {
      "enabled": true,
      "approved_queue": {"label": "approved-for-merge"},
      "exceptions": [{"class": "security", "paths": ["auth/**"], "labels": ["security-sensitive"]}],
      "suite": null,
      "red_main": null,
      "report": false
    }
  }
}
```

Replace the queue object with `{"cycle_id":"12345678-1234-1234-1234-123456789abc"}` using a real Linear cycle UUID for cycle selection, or `null` for no queue requirement. Review exception classes and path/label selectors with their owners; `exceptions: []` retains the mandatory policy-change exception. See [strict schema and selectors](configuration.md#merge-charter-foundation). Suite, red-main and report fields are declarations only; receipts, reports, main-CI latches and concurrency are not implemented.

From the adopting repository with trusted installed scripts, authenticated `gh` and a matching origin, a maintainer explicitly enrolls after publication. Replace `owner/repository` with the actual GitHub repository:

```sh
python3 -I -B scripts/bureau-charter.py --repo . --github owner/repository enroll
python3 -I -B scripts/bureau-charter.py --repo . --github owner/repository policy
python3 -I -B scripts/bureau-charter.py --repo . status
```

Enrollment pins and validates actual default-branch policy and writes private shared-Git state; linked worktrees share it, separate clones require their own enrollment. After an intentional policy update, repeat `enroll` to acknowledge its digest. Replace obsolete `status --local` callers with `status`, or pass a Git-resolved common directory explicitly:

```sh
BUREAU_COMMON=$(python3 -I -B scripts/bureau-charter.py --repo . merge-common-dir) &&
python3 -I -B scripts/bureau-charter.py --repo . status --common-dir "$BUREAU_COMMON"
```

For enrolled merge worktrees, inspect and restore full ancestry before retrying classification:

```sh
git rev-parse --is-shallow-repository
# Only when the preceding result is true:
git fetch --unshallow origin
```

Run this from the relevant worktree and verify both target and head histories are available; failed fetches, missing objects or ambiguous ancestry remain a human hold. Publish queue/exception policy on the default branch before dispatch; create the named Linear label or choose the real cycle, then apply that approval to eligible tickets in Linear. Missing approval waits with 2. Exceptions, `.bureau.json` edits and indeterminate classification take priority with 25 and need human inspection/merge. Final target movement retries with 2, independently of scanner and base-freshness toggles; the final read and merge remain separate GitHub operations.

### Optional offline tools and local suite wrappers

Acceptance contracts require no adopter action unless the standalone CLI is wanted; the scripts resync already installs it. Place optional `acceptance.json` beside the feature's `spec.md` and `tasks.md`. Run from the adopting repository root, setting `FEATURE_DIR` to the feature directory relative to that root:

```sh
FEATURE_DIR=specs/001-example # replace with the actual feature directory
python3 -B scripts/bureau-acceptance-contract.py validate "$FEATURE_DIR/acceptance.json" \
  --spec "$FEATURE_DIR/spec.md" --tasks "$FEATURE_DIR/tasks.md"
```

Use the [format and synthetic examples](../references/acceptance-contracts.md) to author inputs. No stage enforcement, verifier execution or enablement key exists. A well formed declaration does not prove completeness or product acceptance.

The local suite orchestrator is repository-only: hosted CI and installed runtime assets need no change. A maintainer adapting a local wrapper must keep exclusive suite/worktree admission until receipt publication, start from a clean source checkout, choose a fresh run tag and external output plus stable state/project identity, then use this recipe in the shared test slot:

```sh
SUITE_OUTPUT="$HOME/bureau-suite-results/v3100"
SUITE_STATE="$HOME/.local/state/bureau/suites/bureau"
SUITE_TAG=v3100
SUITE_PROJECT=bureau
SUITE_SHARDS=2
python3 -B tests/run_suite.py --out "$SUITE_OUTPUT" --tag "$SUITE_TAG" \
  --project "$SUITE_PROJECT" --state-dir "$SUITE_STATE" --shards "$SUITE_SHARDS"
```

These commands are for scheduled local validation by maintainers. The runner refuses hosted CI, shard, manifest and Git repository overrides even when the variables are empty. It rejects an incomplete checkout (sparse checkout or missing tracked test files). A partial clone with all current files present is allowed.

The runner and verifier use the same checkout check at the root and up to 32 levels of initialized submodules. They compare raw file bytes, owner execute bits, file types and symlink targets with the commit tree. Every integrity query uses `--no-optional-locks -c core.fsmonitor=false -c core.untrackedCache=false` to bypass cached changes without rewriting the index. The runner rejects deeper nesting, populated submodule directories without usable Git metadata, `core.worktree` redirects to a different directory and index entries marked assume-unchanged or skip-worktree. It rejects untracked files and other Git status changes except for the exact deletion and parent modification rows caused by absent gitlinks.

An uninitialized submodule may have an empty directory or no directory. The suite can pass in either case, but its receipt cannot be inherited. A run is invalid if a checkpoint finds a previously initialized submodule absent or empty. The verifier below requires all submodules initialized, including nested ones, both during the run and at verification. If `submodules.complete` is false, initialize the paths in `submodules.uninitialized` and rerun with a fresh tag.

Inheritance trusts the receipt as the runner wrote it, and the checks detect only malformed or inconsistent receipts. Never use a receipt edited by hand or copied from an untrusted checkout.

After the suite exits 0, keep exclusive admission and run this read-only verifier from the same clean source repository root in the same shell. The helper checks the receipt against the tested commit, its tracked tests and the candidate tree. The wrapper also checks the expected run identity, shard count, on-disk selection and proposal outbox. Stop on a missing receipt, any error or a nonzero exit.

```sh
export SUITE_OUTPUT SUITE_STATE SUITE_TAG SUITE_PROJECT SUITE_SHARDS
bash <<'BASH'
set -eu
SUITE_RECEIPT="$SUITE_OUTPUT/suite-$SUITE_TAG-result.json"
SUITE_SHA=$(git --no-optional-locks --no-replace-objects -c core.fsmonitor=false -c core.untrackedCache=false rev-parse HEAD)
verify_suite_checkout() {
  python3 -B - "$SUITE_SHA" <<'PYTHON'
import sys
sys.path.insert(0, 'tests')
from run_suite import ROOT, Submodules, check_checkout, check_git_environment
check_git_environment()
modules = Submodules()
check_checkout(ROOT, sys.argv[1], submodules=modules)
if modules.uninitialized:
    sys.exit(f'uninitialized submodules: {sorted(modules.uninitialized)!r}')
PYTHON
}
verify_suite_checkout
if ! SUITE_INHERIT=$(python3 -B scripts/suite_inherit.py "$SUITE_RECEIPT" HEAD); then
  printf '%s\n' "$SUITE_INHERIT" >&2
  exit 1
fi
SUITE_FILES=$(python3 -B - <<'PYTHON'
import json
from pathlib import Path
print(json.dumps(sorted(p.name for p in Path('tests').glob('test_*.sh') if p.is_file())))
PYTHON
)
jq -e --arg sha "$SUITE_SHA" --arg tag "$SUITE_TAG" --arg project "$SUITE_PROJECT" \
  --argjson files "$SUITE_FILES" --argjson shards "$SUITE_SHARDS" '
  .sha == $sha and .tag == $tag and .project == $project and
  (.shards | length == $shards) and (.attempts | keys) == $files
' "$SUITE_RECEIPT" > /dev/null

# Check every outbox record before consuming or acknowledging any proposal.
for proposal in "$SUITE_STATE"/proposals/*.json; do
  [ -f "$proposal" ] || continue
  id=${proposal##*/}
  id=${id%.json}
  jq -e --arg id "$id" '
    def timestamp: type == "string" and
      (sub("\\.[0-9]+"; "") | sub("\\+00:00$"; "Z") | fromdateiso8601 | type == "number");
    .id == $id and (.id | test("^[a-f0-9]{32}$")) and
    (.file | type == "string" and length > 0) and
    (.status == "open" or .status == "resolved") and
    all(.shas, .run_tags; type == "array" and length > 0 and all(.[]; type == "string" and length > 0)) and
    (.created_at | timestamp) and
    (if .status == "open" then (has("resolved_at") | not) else (.resolved_at | timestamp) end)
  ' "$proposal" > /dev/null
done

# Every receipt reference must exist and identify a recovered file.
for id in $(jq -r '.proposal_ids // [] | .[]' "$SUITE_RECEIPT"); do
  jq -e --slurpfile receipt "$SUITE_RECEIPT" --arg id "$id" '
    .id == $id and (.file as $f | $receipt[0].recovered | has($f))
  ' "$SUITE_STATE/proposals/$id.json" > /dev/null
done
verify_suite_checkout
printf '%s\n' true
BASH
```

Accept local green **only when the entire verifier prints `true` and exits 0**, as well as the suite command exiting 0. Missing, invalid, failed or cancelled receipts never qualify. `schema_version` belongs to the suite receipt; proposals have no schema/version, project or cleanup field. Their `shas` and `run_tags` describe a multi-run episode, and an existing open proposal can be reused without adding the current SHA/tag, so do not require current-run identity in those lists. The receipt links proposals via `proposal_ids`. Cleanup evidence is per attempt (`cleanup_ok`), not a suite-wide cleanup field; it does not track detached processes or persistent fixtures. The runner enforces the 3600-expected-second rerun budget; that estimate is not a receipt field.

Only after verification succeeds, inspect and handle each open proposal, then acknowledge it with its real ID:

```sh
python3 -B tests/run_suite.py --state-dir "$SUITE_STATE" --project "$SUITE_PROJECT" --resolve-proposal ID
```

To check a later `HEAD` against the verified receipt, run `python3 -B scripts/suite_inherit.py "$SUITE_OUTPUT/suite-$SUITE_TAG-result.json" HEAD` in the same repository. Success exits 0 and prints `suite inherited from <sha>, tree <tree>, candidate <resolved-candidate-sha>`. Bind approval to the printed candidate commit. The helper exits 1 with a `refused:` reason for ambiguous refs, incomplete or contradictory results, older version 1 receipts missing `tree` or `submodules`, or any tree difference, including documentation edits.

See the [complete receipt/proposal contract](../tests/README.md#local-full-suite-and-serial-reruns). Recovered green is an observed file-level flake, not a cause; hosted CI and direct `tests/run.sh` never retry.

Security/reporting documentation and the v3.9.2 publication record need only the source update above, with no adopter configuration or resync for those documentation changes themselves. Dispatcher settlement and process diagnostics need the complete scripts resync and dispatcher/runtime-wrapper restart, with no store/data migration. The two `BUREAU_TEST_*` timeout overrides are test-only; leave them unset in production.

### Diagnose, restart and resume dispatch

Run diagnostics in the same trusted environment that will launch workers; use app mode instead for an app-only installation:

```sh
python3 -B scripts/bureau-doctor.py --mode background
# App-only alternative:
python3 -B scripts/bureau-doctor.py --mode app
python3 -B scripts/bureau-runtime.py status
```

Resolve invalid publisher/charter policy, inaccessible state, inherited-profile warnings as appropriate and any interrupted-run holds. Do not reset unregistered or user-owned worktrees. After confirming old drivers have stopped and the complete asset set is installed, restart the installation's original launcher/scheduler. For the standard background launcher, use:

```sh
bash scripts/start-agents.sh
python3 -B scripts/bureau-runtime.py unpause
python3 -B scripts/bureau-runtime.py status
```

For an app-only installation, resume its existing automation instead of starting background agents, and run `unpause` if the upgrade paused dispatch. Qualify a representative ticket through the intended path before leaving dispatch unattended. Full release suites, live provider behavior and adopting-installation qualification remain maintainer work.

**From earlier versions.** Apply [Upgrade to v3.9.2](#upgrade-to-v392) and its cumulative steps first, then this upgrade.

**Rollback to v3.9.2.** Pause dispatch, stop all drivers and preserve later work and shared evidence. If enrolled, inspect and privately preserve the enrollment record, then explicitly unenroll with the trusted new helper before restoring a runtime without charter enforcement:

```sh
python3 -I -B scripts/bureau-charter.py --repo . unenroll
```

Follow [restore the pre-upgrade installation](#restore-the-pre-upgrade-installation) to select the recorded previous source commit and restore the complete v3.9.2 asset/configuration/installer set from the private backup. Reconcile local commits and holds before restart. Keep runtime/scanner records; never delete leases as a rollback shortcut. Rollback does not undo commits, pushes, comments, labels or state moves.

## Upgrade to v3.9.2

**v3.9.2**, dated **2026-11-24**, is a patch release on v3.9.0, published on **2026-11-24** as a [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.9.2). Its [release notes](release-notes-v3.9.2.md) cover the merged changes, configuration, validation and limitations. Configuration schema versions, keys and defaults, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain.

### From v3.9.0

Apply these steps to upgrade from v3.9.0.

1. Drain old drivers and stop all shepherds, queue loops, dispatchers and supervisors. Preserve unfinished work, local commits, customized assets, user instructions, Spec Kit assets and constitution, and shared runtime records.
2. Compare installed drift, reconcile local incident fixes and record the previous source commit for rollback. Select the published `v3.9.2` tag using [the source-update steps](#select-the-source-release) and refresh skill discovery.
3. Follow the [pre-upgrade inventory and backup steps](#before-changing-an-adopting-repository), including `.bureau-install.json` and `.gitignore`. Preview the **complete scripts scope together with interfaces** from each adopting repository root. Set `BUREAU_TARGET` to the target already installed: `claude`, `codex` or `both`.

   ```sh
   BUREAU_TARGET=claude
   python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --scope interfaces
   ```

   Review every conflict and preserve customizations. For each approved replacement, add a path-specific option such as `--overwrite scripts/merge-pipeline.sh` and preview again. Apply once there are no unresolved conflicts, including the same approved `--overwrite` options on apply. `--update` edits configuration only.

   ```sh
   python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --scope interfaces --apply
   ```

4. Resync evidence writers and readers together. Older readers do not understand the new optional `reviewed_head` round field; legacy records still use matching receipts. Older approvals without the new binding lines need one fresh review. Target validation remains observational: a retarget after the final read can change the merge destination, and the post-merge check detects it.
5. Before re-enabling dispatch, reissue each open implementation hold with a fresh runtime ID and its still-open questions, including tickets whose label was already removed. Keep each ticket held during reissue and ask humans to repost earlier decisions as a later reply beginning with the exact `Answer: <hold-id>` line and a nonblank body. This changes what counts as an answer. Completed holds stay as they are. Follow the [Bash hold-reissue recipe](#implementation-decision-holds), including its publication-key retry rule and restart procedure.
6. Expect earlier Trivy receipts to be remeasured once because parser and neutralization identities change. Unrecognised inline-ignore shapes and unsupported Yarn plain values reduce coverage. Configuration, commands, evidence format and exits for Trivy remain unchanged.
7. Run `python3 scripts/bureau-doctor.py --mode background` for a background installation or `python3 scripts/bureau-doctor.py --mode app` for an app-only installation. Reconcile holds, then restart all drivers together. If dispatch was paused for the upgrade, run `python3 scripts/bureau-runtime.py unpause` after restart and hold reissue. Qualify a representative ticket before leaving dispatch unattended; live adopter qualification remains pending.

**From earlier versions.** Apply [Upgrade to v3.9](#upgrade-to-v39) and the cumulative steps it references first, then this upgrade. The v3.9.0 publication record itself needs only a source checkout update.

**Rollback to v3.9.0.** Stop drivers and reconcile unfinished writers, local commits and holds. Follow the [restore procedure](#restore-the-pre-upgrade-installation) to restore the complete v3.9.0 asset set, compatible configuration and installer records from the private backup. Use the saved inventory to identify upgrade additions and preserve later work. Keep runtime and scan records for inspection. Prior commits, pushes, comments, labels and state moves persist through rollback.

## Upgrade to v3.9

**v3.9.0**, dated **2026-11-20**, is a minor release on v3.8.0, published on **2026-11-21** as a [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.9.0). Its [release notes](release-notes-v3.9.0.md) cover the merged changes, configuration, validation and limitations. This upgrade uses the existing configuration schema versions, v3 exit vocabulary, Spec Kit 1.2.2 and current-workspace prepare/finish protocol.

### From v3.8.0

Apply these steps to upgrade from v3.8.0.

1. Stop all shepherds, queue loops, dispatchers and supervisors. Preserve unfinished work, local commits, customized assets, user instructions, Spec Kit assets and constitution, and shared runtime records.
2. Compare installed script drift, reconcile local incident fixes and record the previous source commit for rollback. Select the published `v3.9.0` tag using [the source-update steps](#select-the-source-release) and refresh skill discovery.
3. Follow the [pre-upgrade inventory and backup steps](#before-changing-an-adopting-repository) and use this preview for the **complete scripts scope**. Run it from the root of each adopting repository, with `BUREAU_TARGET` set to the target already installed: `claude`, `codex` or `both`.

   ```sh
   BUREAU_TARGET=claude
   python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts
   ```

   Include `.bureau-install.json` and `.gitignore` in the private backup. Review each conflict and preserve customizations. For each approved replacement, add a path-specific option such as `--overwrite scripts/qa-pipeline.sh` and review the scripts-only preview again. Apply once the preview has no unresolved conflicts. Include the same `--overwrite` options on apply.

   ```sh
   python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
     --repo "$PWD" --target "$BUREAU_TARGET" --scope scripts --apply
   ```

4. Remove `qa.trivy.image_archive_command` from existing configurations, including entries set to `null`. Runtime and doctor reject the key even when Trivy is disabled. Semgrep and Trivy stay off until enabled.
5. Complete any optional scanner setup before restarting drivers. Semgrep runs in the background review pipeline and Trivy runs in the background QA pipeline. The app's `prepare`/`finish` flow runs neither scanner.

   **Optional Semgrep CE.** Install **1.183.0** from the shipped wheel-only hash lock in a standard-library venv. The manifests cover macOS arm64 with CPython 3.14 and Linux x86_64 with CPython 3.12. Set `BUREAU_SEMGREP_VENV` or use the shared-state fallback. Qualify host network isolation, then set `review.semgrep.enabled` to `true` and `review.semgrep.mode` to `advisory`. Opt into blocking separately. See [Semgrep configuration](configuration.md#reviewsemgrep).

   **Optional Trivy.** Supply the verified **0.76.1** binary for Linux x86_64 or macOS arm64. For a custom location, export `BUREAU_TRIVY_BIN` with the verified binary's absolute path in the refresh shell and in the stage launcher's environment before restarting drivers. Bureau's `.env` loader ignores this key. With the variable unset, Bureau uses the shared-state fallback. Set `qa.trivy.cache_dir` to an absolute path outside the repository. Set `BUREAU_TRIVY_CACHE` in your shell to that same path and pass `--cache-dir "$BUREAU_TRIVY_CACHE"` when refreshing the empty or Bureau-managed cache separately. Qualify host network isolation, then set `qa.trivy.enabled` to `true` and `qa.trivy.mode` to `advisory`. Opt into blocking separately. This release covers dependencies and configuration and excludes image scanning. See [Trivy configuration and refresh](configuration.md#qatrivy).

6. Run `python3 scripts/bureau-doctor.py --mode background` for a background installation or `python3 scripts/bureau-doctor.py --mode app` for an app-only installation. Reconcile holds. If doctor reports a tracked `scripts/__pycache__/`, run its cleanup command for the matched literal directories once and commit that removal. A stage refuses a pre-staged Bureau cache with exit 24 and leaves the index untouched. See [tracked Python bytecode](troubleshooting.md#tracked-python-bytecode).
7. Restart all drivers together so they load the resynced scripts. If you paused dispatch for the upgrade, run `python3 scripts/bureau-runtime.py unpause` in the adopting repository after the restart. Qualify a representative ticket before leaving dispatch unattended.

**From earlier versions.** Apply [Upgrade to v3.8](#upgrade-to-v38) and the cumulative steps it references first, then apply this upgrade.

**Rollback to v3.8.0.** Stop drivers and reconcile unfinished writers, local commits and holds. Follow the [restore procedure](#restore-the-pre-upgrade-installation) to restore the complete v3.8.0 asset set and compatible configuration. Use the saved pre-upgrade inventory to identify v3.9.0 scanner additions absent from the old baseline. Remove only those that contain no later work. Restore `.bureau-install.json` and `.gitignore` from the private backup. Keep the runtime and scan records for inspection. Prior commits, pushes, comments, labels and state moves persist through rollback.

## Upgrade to v3.8

**v3.8.0**, dated **2026-11-14**, is a minor release on v3.7.0, published as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.8.0). Its [release notes](release-notes-v3.8.0.md) cover the merged changes, configuration, validation and limitations. Configuration schema versions, the v3 exit vocabulary, Spec Kit 1.2.2 and the current-workspace prepare/finish protocol remain.

### From v3.7.0

Apply these steps to upgrade from v3.7.0.

1. Stop all shepherds, queue loops, dispatchers and supervisors. Preserve unfinished work/local commits, customized scripts/interfaces, user instructions, Spec Kit assets/constitution and shared ownership, admission, checkpoint, evidence, accounting, witness and process-hold records.
2. Compare installed-script drift, reconcile incident fixes and keep a private backup with the previous source commit for rollback. Select the published `v3.8.0` tag using [the source-update steps](#select-the-source-release) and refresh skill discovery.
3. Preview and resolve conflicts, then resync the **complete scripts and interfaces scopes together** in each adopting repository. Keep the existing target selection. In Claude use the command below; in Codex use `$bureau-init` with the same arguments. `--update` changes configuration only, and running shells retain loaded code.
4. Upgrade evidence readers with the pipelines for QA flake metadata. Keep the three new QA checks off unless deliberately enabled on the trusted base: `repo.changed_test_command`, boolean `repo.test_integrity_check: true` and boolean `repo.task_completion_check: true`. All three are opt-in and advisory and never change QA's result; mandatory cancellation, timeout and ownership holds still apply.
5. Review the settings and optional migration below, run `python3 scripts/bureau-doctor.py --mode background`, reconcile holds, then restart all drivers together. Qualify a representative ticket before unattended dispatch. No evidence or configuration schema migration is needed.

```text
/bureau-init --resync-interfaces --resync-scripts --target both
```

**Optional human approval:** configure `agents.merge_approvers`, install the separate `approval` scope after scripts resync, and commit the decision script, workflow and policy to the default branch. Require `bureau/human-approval` in branch protection. The scope is separate from existing default scopes; preview, then apply using the actual loaded source skill root:

```sh
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets --repo "$PWD" --scope approval
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets --repo "$PWD" --scope approval --apply
```

The approval status is an exact-commit accident guard. Only created comments trigger it; edited comments do not count, a new push has no status, and refused commands leave statuses untouched. Doctor does not inspect or change branch protection, and Bureau adds no context-specific merge check. Other workflows can write the status, and an agent sharing an allowed login can self-approve; use a separate account or token. An unforgeable form requires a separate Bureau identity.

**Stored Git credentials:** the default disables stored Git credential helpers and terminal prompting for branch-controlled agents, test gates, post-implement commands, review build checks, conflict commands and changed-test measurements in both environment modes. Bureau's own git and gh calls retain their credential behavior. If a test gate or post-implement command fetches private dependencies with a stored credential, set `repo.untrusted_git_credentials: "keep"` to restore the old behavior or supply another authentication method before restarting. `GIT_ASKPASS`, `SSH_ASKPASS` and configured `core.askPass` remain available and can still supply a password. Invalid settings exit 24. Resync scripts together; remove the setting if rolling back to v3.7.0.

**Impeccable enabled:** separately install skill **4.9.0** and engine **0.1.23**, then set `design.impeccable.skill_version` to `"4.9.0"` and `design.impeccable.engine_version` to `"0.1.23"` in `.bureau.json`, or remove both version keys to follow the pins, together with the scripts resync. Until tooling and configuration match, Bureau reports it as unavailable and stages continue without it. Use [the installation guidance](configuration.md#designimpeccable), including `--no-hooks` and removing or disabling installed agents. Upstream skill **4.9.1** and engine **0.1.24** are unsupported. With Impeccable off, only the resync is needed; old version values are harmless while it stays disabled.

**Secrets file:** new installations use `~/.config/bureau/<repository directory name>.env`; existing files keep working. Follow [the move steps](#move-the-secrets-file-outside-the-checkout) after resync, update `repo.env_file` and any process override, then restart. This blocks only the conventional checkout path.

**From earlier versions:** apply [Upgrade to v3.7](#upgrade-to-v37) and the cumulative sections it references first, then these steps. Contributor-only test, changelog and release-record changes need a source update without asset resync.

**Rollback:** stop drivers and reconcile unfinished writers, local commits and holds. Restore v3.7.0 scripts/interfaces and compatible configuration together, or restore the private backup. Remove new advisory QA, approval and Git credential settings; review the installed approval workflow and required status separately. Older runtimes do not resolve `repo.env_file`: preserve the external file and use a supported `BUREAU_ENV_FILE` override, or restore the prior secrets-file arrangement. If Impeccable is enabled, restore v3.7.0's skill 4.8.0 / engine 0.1.18 and matching configuration, or disable it. Keep runtime records. Rollback cannot undo commits, pushes, comments, labels or state moves.

### Move the secrets file outside the checkout

Existing installations keep working with `.env` next to `.bureau.json`; nothing moves automatically. New setup uses `~/.config/bureau/<repository directory name>.env` outside the checkout. Moving blocks the conventional checkout `.env` path only: an agent with the user's permissions can still discover the file through a search, `.bureau.json` or Bureau's processes and read it. This release has no operating-system sandbox to prevent that.

1. Stop queue loops, shepherds and supervisors, and compare installed-script drift before resyncing the complete scripts scope. Running shells retain loaded code.
2. Create `~/.config/bureau` if needed and set its mode to 0700. Create `<repository directory name>.env` there with mode 0600, exclusively; if it already exists for another checkout of the same name, choose a distinct filename or explicitly agree to reuse it before changing anything. Move the old `.env` content, including the bureau-managed block and optional Telegram entries, into the selected file without printing credentials, then remove the old secrets from the checkout. Keep `.env.example` there.
3. Set `repo.env_file` in `.bureau.json` to the chosen `~/.config/bureau/<repository directory name>.env` path. Absolute paths also work. Remove or update any launch-time `BUREAU_ENV_FILE` override: a non-empty override wins; a relative override still counts from `.bureau.json`'s directory.
4. Restart loops and supervisors with the new configuration, then run `python3 scripts/bureau-doctor.py --mode background`. Doctor warns about a secrets file inside the main checkout or readable by group or others; an outside file with mode 0600 triggers neither warning. Invalid `repo.env_file` settings or missing selected files are errors (stages exit 24), with no fallback to the checkout's `.env`.

The v3.8.0 notes record the untested stored `gh` login caveat. See [Known limitations](release-notes-v3.8.0.md#known-limitations).

## Upgrade to v3.7

**v3.7.0**, dated **2026-11-09**, is a minor release on v3.6.0, published as the latest [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.7.0). Its [release notes](release-notes-v3.7.0.md) cover changes, configuration, validation and limitations. Exits 30 and 31 extend the v3 protocol; configuration schema versions, Spec Kit 1.2.2 and the app prepare/finish protocol remain.

**From v3.6.0:**

1. Stop all shepherds, queue loops, dispatchers and supervisors. Preserve unfinished work, local commits, custom scripts/interfaces, user instructions, Spec Kit assets and the constitution. Keep shared ownership, admission, checkpoint, evidence, accounting, witness and process-hold records.
2. Compare installed-script drift before replacing assets; reconcile incident fixes and customizations with the templates. Preserve a private backup and the previous source commit for rollback.
3. Select tag `v3.7.0` using [the source-update steps](#select-the-source-release), and refresh skill discovery. Preview and resolve asset conflicts in each adopting repository.
4. Resync the **complete scripts and interfaces scopes together**, including the Impeccable helpers and pin file even when the integration stays off. Keep the installation's existing target selection. In Claude use the command below; in Codex use `$bureau-init` with the same arguments. `--update` changes configuration only. Running shells retain loaded code; partial resync is incompatible.
5. Update custom exit-code consumers for 30/31, inspect local commits and unfinished holds, and make the optional configuration choices below. Run `python3 scripts/bureau-doctor.py --mode background`, then restart all drivers together. Qualify a representative ticket before unattended dispatch.

```text
/bureau-init --resync-interfaces --resync-scripts --target both
```

**Exit 30 (`local-commits-held`):** a stage checkout or disposable-worker reset would discard commits reachable only from the target branch or its attached/detached HEAD. Other local branches and remote refs count as retained reachability. Inspect the named commits and push work that must survive. Only after explicitly deciding to discard it, rerun once with `BUREAU_DROP_LOCAL_COMMITS=1`; never put that override in persistent configuration or driver environments. The override prints discarded full SHAs and records them in the existing event stream. Clean held workers can be recovered only with ownership and a preservation record matching the issue, target branch and worktree identity; older exit-30 records without that identity need explicit recovery. Exact recorded Bureau review checkpoints and successful worker-stage heads retain their established resume/stop behavior; author or commit-message resemblance is insufficient. See [exit-30 recovery](troubleshooting.md#exit-30-local-commits-held--unpublished-commits-before-a-reset).

**Exit 31 (`open-pr-required`):** shepherd starts at QA, Build Review, Merge or Done require the ticket branch on origin and an open PR before any claim, label, state move or stage work. Push the branch if needed, use the printed PR creation command with `repo.base_branch` (default `main`), then rerun the exact printed restart command. This is a human hold, never an automatic retry. Lookup failures use 18; direct review retains 15 for a confirmed missing PR. Build and earlier starts keep their existing behavior. See [exit-31 recovery](troubleshooting.md#exit-31-open-pr-required--restart-after-a-build-gate-failure).

**Configuration:** `repo.commit_prefix` was unused and can be deleted from `.bureau.json`; no replacement or migration is needed. `design.impeccable.enabled` defaults to `false`, with `skill_version: "4.9.0"` and `engine_version: "0.1.23"`; optional `skill_path` selects the local skill directory. Bureau never installs or downloads Impeccable, its hooks or its agents. Operators supply and verify the pinned tooling separately, with hooks disabled, and remove or disable any separately installed agents before enabling the integration. Omission keeps existing prompts/checks. Unavailable or failed detector measurements are never clean; adopting-repository pilots have not run. See [Impeccable configuration](configuration.md#designimpeccable) for paths, pins, ignores and evidence behavior.

**Contributors:** pull requests run all Linux tests and the focused 56-entry macOS manifest in `tests/macos-manifest.txt`; main, release-branch and tag pushes, weekly schedules and manual dispatch keep the full macOS suite. Add platform-sensitive tests to the manifest with a reason; do not infer full macOS coverage from focused PR CI. `BUREAU_TEST_MANIFEST` filters before sharding, and deadlines/timing records are described in the [test harness](../tests/README.md). The baseline report and release verifier run from the source checkout and need no asset resync. Use the [release verification check](releases.md#verify-the-tested-release-trees) before tagging.

**From v3.5.1:** apply [Upgrade to v3.6](#upgrade-to-v36), including pinned review/QA instructions, complete helper/schema resync, Spec Kit helper-mode repair, dependency caches and accounting/process-hold preservation, before the v3.7 steps. From v3.5.0 first apply [Upgrade to v3.5.1](#upgrade-to-v351); keep the earlier cumulative upgrade path for older installations.

**Rollback:** stop every driver and reconcile unfinished writers, local commits and holds. Select tag `v3.6.0` and restore its scripts and interfaces together, or restore the private backup ([rollback](#rollback)). Disable/remove `design.impeccable` for the older runtime and restore compatible customizations and exit consumers. Retain preservation/evidence records for inspection; the older runtime cannot enforce exits 30/31. Rollback cannot undo commits, pushes, comments, labels or state moves.

## Upgrade to v3.6

**v3.6.0**, dated **2026-11-03** (prepared 2026-11-02), is a minor release on v3.5.1, published as a stable [GitHub Release](https://github.com/KaiaK808/bureau/releases/tag/v3.6.0). Its [release notes](release-notes-v3.6.0.md) list themes, new files, settings, validation and limits. The v3.5 exit vocabulary, configuration schema versions, Spec Kit 1.2.2 pin and app prepare/finish protocol remain.

**From v3.5.1:** stop all shepherds, queue loops, dispatchers and supervisors. Preserve unfinished work, custom scripts/interfaces, user instruction text, Spec Kit assets and the constitution. Compare installed-script drift before replacing assets. Select tag `v3.6.0` using [the source-update steps](#select-the-source-release) and refresh discovery. Preview and resync the **complete scripts and interfaces scopes together** in every adopting repository through [preview and resolve](#preview-and-resolve-asset-conflicts):

```text
/bureau-init --resync-interfaces --resync-scripts --target both
```

Use `$bureau-init` for the same scopes in Codex and keep the installation's existing target selection. Include `bureau-review-config.py`, `bureau-review.py`, `bureau-review-context.py`, `bureau-adr.py`, `bureau-ticket.py`, `bureau-process.py`, `bureau-worktree-deps.py`, every result schema, provider/evidence helpers and pipelines as one set. Partial resync is incompatible. `--update` changes configuration only; running shells retain loaded code, so restart every driver together after the checks below.

**Default behavior:** review/QA provider calls and their validation conflict repair exclude project/local configuration and read trusted instructions/imports from pinned base blobs in system text. Claude retains the operator's user layer. A protected agent-configuration change, including one in a resync PR, produces an advisory `AGENT_CONFIG` finding for the human merge; it never changes the verdict or becomes an implementation fix. QA requires successful PR lookup and base fetch: it pins an open PR's target, or fetched `origin/main` only after lookup confirms no open PR; lookup/metadata/fetch errors stop with 18. Direct review/QA adapter calls require a full `BUREAU_PROVIDER_CONFIG_BASE` pin or stop with 24. Check custom callers, prompts and imported base instructions against [provider runtime](provider-runtime.md).

Structured specialist merge and conservative model fallback apply by default, and older reusable approvals require a fresh review. Complete merged feedback supplements a matching published review comment when evidence qualifies; legacy comments keep comment-only fallback. Human-boundary evidence packets and default advisory risk rules need no enable switch; existing frozen briefs receive no backfill. Process holds now prevent publication, cleanup and dispatcher restart when termination remains uncertain. Inspect writers and preserved work and explicitly remove resolved holds before restart; keep existing `dispatch-termination.json` holds effective.

**Optional policies:** ticket budgets and trusted progress default off, source grounding defaults `off`, and finding verification, ADR context and Codex outside-gate delegation default false. Configure and qualify them explicitly. Update custom QA/review gate wrappers to `bureau_run_gate` before enabling trusted progress; caller-supplied records prove no progress. Preserve ticket ledgers, sibling admitted-attempt histories and `ticket-witnesses/` across cleanup; use only the documented [operator reset](configuration.md#ticket-run-budgets-and-trusted-progress) after stopping drivers and reconciling ownership. Evidence pruning or ledger deletion cannot renew a witnessed allowance. Review [all new defaults](release-notes-v3.6.0.md#new-configuration-keys-and-defaults), including mandatory sensitive-path rules in the advisory risk tier.

**Dependencies and Spec Kit:** provision pnpm/Yarn Classic and their offline caches in trusted setup before using those worker paths, and remove `node_modules` from `repo.worktree_links`. Ambiguous lockfiles, conflicting manager declarations, modern Yarn and PnP refuse with 24. npm retains its current path. Run `/bureau-init --resync-speckit` (or `$bureau-init` with that scope in Codex) for execute-bit repair after Spec Kit writes/restoration, retaining the pinned 1.2.2 content guard and active integration. Resync the complete scripts scope for the updated doctor. Preview consumers must replace `helper_mode_fixes` with `existing_helper_mode_drift`. See [Spec Kit resync](#resync-in-claude-code-or-codex).

Keep the shared admission, numbering, checkpoint, evidence, dispatcher, repair and new process/accounting records. Resolve customizations, run `python3 scripts/bureau-doctor.py --mode background`, restart drivers together and qualify a representative ticket before unattended dispatch. Live CLI/provider, package-manager/cache and adopting-runner qualification remains an operator check; the PR, integrated-suite and main CI results are in the [release notes](release-notes-v3.6.0.md#validation).

**From v3.4.1:** follow [Upgrade to v3.5](#upgrade-to-v35) and the [v3.5.0 notes](release-notes-v3.5.0.md#upgrade-an-existing-installation), then [Upgrade to v3.5.1](#upgrade-to-v351) and its [notes](release-notes-v3.5.1.md#upgrade-an-existing-installation), before the v3.6.0 steps. Carry forward Spec Kit 1.2.2, coordinated exits 28/29, launcher overlap opt-in, manual-Merge capacity/review choices, governance and state retention. The v3.5.1 schemas and validated-readiness contract remain; old waiting Spec Review/UX records require one fresh provider call. From earlier releases follow [Upgrade to v3.4.1](#upgrade-to-v341) and its earlier sections first.

**Rollback:** stop every driver, reconcile unfinished writers and holds, select tag `v3.5.1` and restore its scripts and interfaces together or the private backup ([rollback](#rollback)). Restore compatible configuration/customizations and retain new accounting, witnesses, process holds and evidence for inspection; an older runtime cannot enforce the new policies. Restart only after reconciliation. Rollback cannot undo commits, pushes, comments, labels or state moves already made.

## Upgrade to v3.5.1

The stable release **v3.5.1**, dated **2026-10-29** (prepared 2026-10-28), is a patch release on v3.5.0 containing only [#98](https://github.com/KaiaK808/bureau/pull/98). Spec Review and UX fail closed on invalid results, and their overlap readiness is bound to a validated passing status and the installed schema digest. All changes are on by default after resync under the existing overlap configuration. No configuration keys or exit codes are new; the existing exit 22 widens to invalid Spec Review/UX results. See the [archived release notes](release-notes-v3.5.1.md) for validation and the macOS cancellation-test limitation recorded for v3.5.1; v3.6.0 addresses the cancellation-exit loss.

**From v3.5.0:** stop all shepherds, queue loops, dispatchers and supervisors, preserve unfinished work and customized assets, compare installed-script drift, select tag `v3.5.1` using [the source-update steps](#select-the-source-release), and refresh skill discovery. Preview and resync the **complete scripts and interfaces scopes together** (`--resync-interfaces --resync-scripts`) in each adopting repository using [preview and resolve](#preview-and-resolve-asset-conflicts), as for v3.5.0. The scripts scope must install both new files, `scripts/bureau-spec-review.schema.json` and `scripts/bureau-ux.schema.json`, together with the updated pipelines, adapter and admission helpers. Restart all drivers together after resync; running shells retain their loaded code. `--update` changes configuration only.

**Readiness upgrade:** a pending Spec Review/UX overlap readiness record from v3.5.0 is deleted on resume and causes one fresh provider call after resync, including when its original result was PASS. New records require `validated_status` (`PASS`/`COMPLETE`) and `result_contract_sha256`, the installed schema's SHA-256 digest, alongside the existing input identity. An invalid fresh result holds with 22; a fresh passing record still resumes quiet overlap waits (29) without another provider call. Copy readiness and admission rules stay unchanged. No manual readiness migration is needed.

**Result routing:** missing, unknown, wrongly typed or schema-invalid Spec Review/UX results now exit 22, preserve edits and hold the current ticket with `needs-human`; a failed label write leaves a durable local hold. They publish no success comment, ordinary push or Build/Design move. Valid statuses retain their existing routes, the governance check can still force Spec Review FAIL, and ticket withdrawal retains precedence. Check customized prompts against the [declared fields](stage-protocol.md#spec-review-and-ux-results). Legacy `ui_work_needed` strings `true`, `TRUE`, `yes`, `YES`, `false`, `FALSE`, `no`, `NO` stay accepted alongside booleans, and the v3.5.0 optional result fields remain accepted. No configuration migration or Spec Kit version change is needed. Run doctor and qualify a representative ticket before unattended dispatch.

**From earlier versions:** follow [Upgrade to v3.5](#upgrade-to-v35) and its earlier sections first, then follow the v3.5.1 steps above.

**Rollback:** stop every driver, select tag `v3.5.0` and restore its scripts and interfaces together, or restore the private backup ([rollback](#rollback)), then restart drivers together. Preserve unfinished work and common-Git admission state for reconciliation. Rollback restores v3.5.0's result handling and cannot undo commits, pushes or Linear/GitHub changes made in between.

## Upgrade to v3.5

The stable release **v3.5.0**, dated **2026-10-28** (prepared 2026-10-27), is a minor release on v3.4.1. Its [release notes](release-notes-v3.5.0.md) list every new setting, file/state location and changed default. New exits 28/29 extend the v3 vocabulary. No configuration schema migration is needed. There is no release candidate, and no installation has run v3.5.0 before release.

**From v3.4.1:** select tag `v3.5.0` using [the source-update steps](#select-the-source-release), and refresh skill discovery. **From earlier versions:** follow [Upgrade to v3.4.1](#upgrade-to-v341) and its earlier sections first, then the steps below.

**Stop all shepherds, queue loops, dispatchers and supervisors before resyncing.** Inspect ownership and preserve unfinished work, local commits, customized scripts/interfaces, Spec Kit assets and the constitution. Compare installed-script drift with the new source; do not overwrite installation hardening without review. Install `uv tool install specify-cli==1.2.2`, resolve modified helpers before running Spec Kit upgrade commands, and refresh every installed integration while retaining the active host. Follow [Spec Kit resync](#resync-in-claude-code-or-codex) for the full content-check/backup procedure.

Preview and resync the **complete scripts and interfaces scopes together** in each adopting repository, using [preview and resolve](#preview-and-resolve-asset-conflicts):

```text
/bureau-init --resync-interfaces --resync-scripts --target both
```

Use the existing target selection, or `$bureau-init` in Codex. Include all new `bureau-*.py` helpers, `bureau-insights.sh`, result schemas, stage prompts, commands and managed instructions; partial resync is incompatible. Updating the source clone or `--update` alone does not refresh assets. No adopter CI resync is required for this repository's sharded CI. Commit the resolved adopting-repository assets before its workers read them.

**Mixed consumers are incompatible.** A v3.4.1 shepherd meeting a v3.5 spec stage alerts and exits on 28; an old exit-2 spec stage with a new shepherd can still give 13 plus `needs-human`. The updated set treats full capacity as 28 and enabled overlap as 29, with quiet cancellable waits. Restart every driver only after the coordinated resync; a running shell keeps its loaded case statements.

Before restarting, check these default changes and optional features:

- **Launcher dispatch and overlap:** both tmux launchers now start one supervised continuous dispatcher. It requires literal `agents.file_overlap_gate: true`, even with one lane or dry-run, and otherwise refuses with 24. Update every writer before enabling it. Standalone operations keep overlap off by default. Dispatch uses two process lanes by default; `agents.parallel_lanes`, existing `BUREAU_MAX_CONCURRENT` and `--max-concurrent` can override, independently of the ticket cap. Batch execution retains three when the shared setting is absent/null. Human/unknown/terminal/handoff skip records persist; stop dispatch and reconcile the ticket's skip entry and holds before retrying.
- **Spec capacity and numbering:** manual Merge no longer counts against `agents.max_concurrent_issues`; auto still includes it, and Build Review always counts. Set `agents.max_concurrent_include_merge: true` before restart to retain previous manual single-flight behavior. The ticket-cap default stays 0. Shared reservations prevent duplicate local spec numbers; the allocator lock defaults to 300 seconds (`BUREAU_SPEC_LOCK_TIMEOUT`, process environment, whole seconds 1–86400). Timeout returns 124 and routes back to Triage; Git scanning after lock acquisition has no new timeout. Spec moves now serialize count/reservation/move for all updated drivers in the common Git directory.
- **Merge CI gate:** only the newest check run per name and app counts, and only `success` results meet `agents.merge_min_required_checks` (default 1). Heads whose checks are all skipped or neutral, for example drafts in a workflow that skips draft pull requests, now wait. Arrange a successful check, or set the minimum to `0`.
- **Review policy:** default `agents.review_min_severity: "BUG"` defers validated MINOR/SKIP findings; choose `"MINOR"` for stricter review. Total `agents.max_review_rounds` defaults to `max_review_cycles + 1`, normally four. Unresolved work at the limit ends BLOCK/25; genuine approval may finish. Changed policy or legacy approval evidence requires a fresh paid review. Failed/interrupted fresh attempts consume their reserved round; gate polling and unchanged approval reuse do not.
- **Ticket withdrawal:** configured active workflow IDs now govern background work by default. `agents.ticket_active_states` can replace the triage-through-Merge set; `[]` stops all tickets. Configure cancelled/canceled/duplicate IDs for 26; other inactive IDs use 25 and Done uses 0. Current provider calls finish; subsequent ordinary publication stops. Implement may still preservation-push commits already made. App prepare/finish retains its existing stale-result protocol. Additional refresh failures warn once and fail open; mandatory reads stay strict.
- **Recovery and evidence:** successful specify/plan/tasks phases commit locally and reuse verified checkpoints by default. Ordinary registered retries discard unfinished edits; withdrawal preserves them for inspection. Add/move the governance section as described below. Sandbox gate claims now require exact failed-execution and receipt proof; keep `repo.test_command` configured. Successful provider receipts require durable storage, so inspect full protected evidence stores. Human merge boundaries automatically publish acceptance briefs; local insights/outcomes/dispositions and bounded lessons need no new enable switch. Existing `LESSONS.md` becomes one bounded general set; per-stage `agents.lessons_budget_bytes` defaults to 8192 and 0 disables it.
- **Dependencies and optional repair:** the shell filter needs Python 3.9+ on the system default PATH from `/usr/bin/getconf PATH`, plus `/usr/bin/env -0`; custom-PATH Python alone is insufficient. Check out-of-range numeric settings and supervisor JSON values that now take effect. **Current Git requirements.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+. Generated/append-only conflict strategies default to empty, model repair defaults off with one attempt when enabled, and provider silence defaults to 0/off. Review their full [configuration](configuration.md) and qualify them before opting in. Unresolved rebase conflicts now hold and exit 17 even with model repair off. Configured repair needs explicit outside tests and external snapshot space for the full checkout.

Preserve `<git common dir>/bureau/spec-numbers.json`, checkpoint commits/metadata, admission reservations, spec-admission records, dispatcher skips/journals and the conflict-resolver allowance ledger. These are shared only within one Git directory. They have different retention rules; deleting evidence cannot grant admission, release a lease or replenish repair. Older issue-directory associations are not imported into numbering, and the new dispatch journal cannot reconstruct outcomes of pre-upgrade lanes. Inspect any pre-fix development evidence or unsafe historical insights/comments separately; resync does not scrub private bytes or backfill history. See [the state inventory](release-notes-v3.5.0.md#new-files-and-state-locations).

Run `python3 scripts/bureau-doctor.py --mode background`, restart the chosen drivers together and qualify a representative live ticket before unattended dispatch. The release validation record uses fake providers; it supplies no v3.5 installation acceptance.

**Rollback:** stop every driver, select `v3.4.1` and restore its scripts/interfaces and compatible Spec Kit 0.7.5 assets together, using the backup and [rollback procedure](#rollback). Preserve v3.5 state separately for inspection, restore earlier configuration and reconcile unfinished work/leases before restarting older pollers. Older consumers cannot coordinate v3.5 stores or waits. Commits, pushes, published briefs and Linear/GitHub changes remain.

### Spec resume and governance adoption

In v3.5.0, resync the whole scripts scope, including `bureau-spec.py`, `bureau-evidence.py`, `bureau-provider.py`, `bureau-runtime.py`, `bureau-worker.sh`, `bureau-config.sh` and both spec pipelines; refresh interfaces for commands/managed instructions, reconcile local drift and restart drivers. Spec resume now uses committed phase checkpoints only (`schema_version: 1`, `checkpoint_version: 2`). Each successful specify/plan/tasks phase commits its reserved feature directory locally; the existing final stage push is unchanged. Workers reset/clean normally to a verified checkpoint reachable on the reserved local or origin branch. On ordinary registered retries, uncommitted leftovers are discarded; cooperative withdrawal preserves unfinished work. Changed inputs require fresh specify, and failed spec review still invalidates from specify. Earlier checkpoint records are ignored; old unregistered workers require explicit inspection/recovery. Commits and checkpoint evidence must both be present for reuse; separate clones/hosts need the commit transferred explicitly. Fresh retries fast-forward stale local feature branches to the fetched origin tip; true divergence halts before specify/plan/tasks with exit 25 and a needs-human reason. Reconcile both histories before removing that hold; Bureau never force-pushes. Checkpoint I/O errors disable reuse and allow an ordinarily authorized fresh run; read/prune failures are isolated to the affected ticket and cannot change a valid provider exit. Review FAIL and missing-tasks routing survive invalidation failures. Spec and spec_review completion share the governance check described below; an earlier closed code or HTML block no longer permits later governance. No configuration migration or external exit-code change. These changes are locally qualified with fake services/providers; live adopting-installation qualification remains outstanding.

In spec.md, place `## Governance and security` with `Decision:` and `Rationale:` lines at column 0, in plain text, before any code block or HTML block; a leading YAML front matter block is allowed.

The governance check catches common authoring mistakes using the following rules. It splits only LF and CRLF lines; other C0 controls (U+0000–U+001F except tab) and C1 controls (U+007F–U+009F) in the governance heading, decision or rationale are invalid. Content checks decode HTML entities, normalize Unicode NFKC and remove format characters (category Cf, including zero-width characters). Markdown heading syntax still requires a column-0 ATX heading with one to six ASCII `#` characters followed by an ASCII space; normalization does not turn a nonbreaking space after the hashes into valid syntax. A same-level or higher ATX heading ends the section, as does a setext underline (`---` or `===`, including longer runs) immediately after a text line; that preceding text cannot supply a field or rationale.

The first fence-like line is a permanent cutoff: after optional whitespace and any mix of list markers (`-`, `*`, `+`, or digits followed by `.` or `)`) and blockquote markers (`>`), three or more backticks or tildes end the scan, with no opener/closer matching or indentation bound. Marker whitespace is optional. Every nonblank line indented by four or more spaces or a tab (including spaces followed by a tab) is also a cutoff; this conservative rule includes list continuations. The first line starting after optional spaces/tabs with `<` followed by an ASCII letter, `!` or `/` is also a permanent cutoff, including a leading HTML comment. A leading YAML `---` block is ignored through its closing `---`; the validator can resume after that metadata, but an unclosed block contributes nothing. Other HTML comments are masked through `-->` or end of document, preserving physical lines and columns; their contents cannot supply fields or fence cutoffs. Governance after an earlier closed code or HTML block does not qualify.

Decision/rationale labels must start at column 0 without container prefixes. Values that start with a backtick code span, including values consisting entirely of a code span, are invalid. Rationale continuation lines may have zero to three spaces of indentation, but not four or more spaces or a leading tab (including spaces followed by a tab). Blockquoted continuation lines do not supply rationale text. The placeholder check removes brackets, parentheses, quotes, blockquote and emphasis markers and surrounding punctuation. A rationale must contain at least one letter or digit after normalization, and cannot be solely a placeholder, deferral or decision restatement. The same placeholder check applies to present Access/Logging/Retention fields. Examples rejected after normalization include TBD, TODO, N/A, a dash and an ellipsis, including fullwidth, entity-encoded or zero-width variants. Existing column-0 inline decision/explanation sentences and German or mixed `Entscheidung:`/`Begründung:` labels remain accepted. A justified `not required` or N/A is valid; there is no punctuation, verb or word-count requirement. Ordinary words such as “pending” or “wird definiert durch” inside a real explanation remain valid.

**Known limits (governance check):** the check targets honest mistakes by the spec agent; deliberate obfuscation can bypass it. Deliberate evasion, for example link reference titles, empty link labels or unusual Markdown or HTML constructs, is not guaranteed to be caught. Spec review remains responsible for judging whether the section is real and adequate, including applicability, circular or vague explanations and access/logging/retention risks.

Add or move the section before review or app completion; a detected error uses the existing spec-review FAIL/rework route or leaves app completion prepared for repair. The no-measurement rule for specify/plan is unchanged. Preserve customized `.specify/templates`, the constitution and pinned Spec Kit 1.2.2 helpers. See [spec resume and governance](stage-protocol.md#spec-phase-resume-and-governance) for checkpoint schema and validation limits.

## Upgrade to v3.4.1

The stable release **v3.4.1** is a patch release on v3.4.0 with three fixes in [#73](https://github.com/KaiaK808/bureau/pull/73): dropping every `HERDR_` variable from child environments in both `repo.untrusted_env` modes, accepting Codex error notices recovered by a later completed turn, and protecting Claude structured results from scheduled wakeups. The v3 exit-code contract stays; no exit code or configuration key is new, and no interfaces change. See the [release notes](release-notes-v3.4.1.md) for validation and known limitations. There is no release candidate, and no installation has run v3.4.1 before the release.

**From v3.4.0:** select tag `v3.4.1` in the source skill checkout and resync the **scripts scope as one set** (`--resync-scripts`) in each adopting repository, then restart queue loops and supervisors. No other action is required. Installations that start shepherd runs from inside Herdr benefit directly. Use the [source-update instructions](#select-the-source-release) and [preview and resolve](#preview-and-resolve-asset-conflicts) for existing customizations; `/bureau-init --update` changes configuration only.

**From earlier versions:** follow [Upgrade to v3.4](#upgrade-to-v34) and its earlier upgrade sections first, then follow the v3.4.1 steps above.

**Rollback:** select tag `v3.4.0` again and resync the scripts scope as one set, or restore the private backup ([rollback](#rollback)), then restart queue loops and supervisors. Rollback cannot undo commits, pushes or Linear/GitHub changes made in between.

## Upgrade to v3.4

The stable release **v3.4.0** is a minor release on v3.3.0 and keeps the v3 exit-code contract. It contains six pull requests: operator hooks without submodule recursion and the removal of operator paths from branch code ([#69](https://github.com/KaiaK808/bureau/pull/69)); Claude effort per stage ([#65](https://github.com/KaiaK808/bureau/pull/65)); the re-accept of a clean preserved worktree ([#66](https://github.com/KaiaK808/bureau/pull/66)); a Claude configuration directory and doctor login report ([#67](https://github.com/KaiaK808/bureau/pull/67)); safe handling of malformed environment names ([#70](https://github.com/KaiaK808/bureau/pull/70)); and `.env` precedence documentation ([#71](https://github.com/KaiaK808/bureau/pull/71)). See its [release notes](release-notes-v3.4.0.md) for validation and known limitations. There was no release candidate; the first runs in an installation follow the release.

**From v3.3.0:** select tag `v3.4.0` and resync the **scripts scope as one set** (`--resync-scripts`); `bureau-config.sh`, `bureau-doctor.py`, `bureau-env.sh`, `bureau-provider.py`, `bureau-runtime.py` and `bureau-supervision.py` changed together. Pause dispatch, preserve unfinished work and customized files, and use [preview and resolve](#preview-and-resolve-asset-conflicts). No files under `templates/` outside `templates/scripts/` changed, so no interfaces resync is needed. No configuration schema or data migration is needed; `/bureau-init --update` changes configuration only.

**From older versions:** go through [Upgrade to v3.3](#upgrade-to-v33) and its earlier upgrade sections first, including both scopes where required, then follow the v3.4 steps above.

Before dispatch resumes, check:

- **Submodules:** with the default and with `"operator"`, Bureau's push, fetch and pull neither push nor fetch submodule commits, and the push does not check whether they are on the remote. If stages change submodule commits, push those yourself or set `repo.remote_git_runs_hooks` to `true`, which restores every configured hook as well as the previous recursion behaviour.
- **Project commands:** check `repo.test_command`, `scripts/bureau-test.sh`, `repo.post_implement_command` and `upstream_port` build/test commands for reads of `BUREAU_ENV_FILE` or `BUREAU_CONFIG`. Those paths no longer reach branch code or the agent by default; make custom commands locate their configuration themselves or pass what they need explicitly.
- **Operator hooks:** to keep an operator `pre-push`, such as Git LFS or a secret scanner, put an executable hook in the main checkout's own hooks directory (`hooks/` in the git common directory, usually `.git/hooks`) and set `repo.remote_git_runs_hooks` to `"operator"`. A tracked `.githooks` or `.husky` directory is excluded in that mode. Check doctor's `remote_git_hooks` and any Git LFS warning before the next push.
- **Claude effort:** an existing `reasoning_effort` for a Claude stage now takes effect. Check `agents.<stage>.reasoning_effort`, `agents.providers.claude.reasoning_effort` and `BUREAU_REASONING_<STAGE>`; use `low`, `medium`, `high`, `xhigh` or `max`, or remove the setting to keep the CLI's default. `none`, `minimal` and `ultra` on a Claude stage now end the call with configuration error `22` before any provider call.
- **Claude configuration directory:** the new setting is optional. To use it, create an absolute directory (or use a path starting with `~/`), log in once with `CLAUDE_CONFIG_DIR=<dir> claude`, and set `agents.providers.claude.config_dir` or `BUREAU_CLAUDE_CONFIG_DIR`. The environment variable wins. Check doctor's `claude_config_dirs` login report for every enabled Claude stage; an unconfigured inherited directory is reported as `logged_in: "not checked"`.
- **Start-line overrides:** for a key the loader accepts and `.env` defines, `.env` wins over the process environment and the start line. A key absent from `.env` uses the environment value. For one run, use a per-stage key absent from `.env`, or change or comment out its `.env` line and restore it afterwards. `BUREAU_REASONING_<STAGE>` is read from the process environment; the `.env` loader does not accept it.
- **Preserved worktrees:** the re-accept needs no configuration. For a worktree previously halted with `21`, keep unfinished work intact, make the worktree clean and push its commits, then remove `needs-human` before its next pick. The spec stage and a worktree with uncommitted changes, untracked files or commits origin lacks still refuse with `21`.

Restart queue loops and supervisors after resync so they read the new scripts: a loop sources `bureau-config.sh` once at startup, and a stage already running keeps the old scripts because the installer replaces files atomically. Run doctor (`python3 scripts/bureau-doctor.py --mode background`), check `remote_git_hooks` (`on`, `operator`, `off`) and the `claude_config_dirs` login report (`config_dir`, `configured`, `logged_in`) for enabled Claude stages, and qualify a representative ticket before unattended dispatch resumes. Doctor's effective-settings report uses JSON and its process environment; it reads only `BUREAU_RUNNER_IMPLEMENT` from `.env` for the `repo.test_command` warning. Live acceptance of v3.4.0 is pending; see [validation](release-notes-v3.4.0.md#validation).

**Rollback:** select tag `v3.3.0` again and resync the scripts scope as one set, or restore the private backup ([rollback](#rollback)); no data migration is needed. Restore prior configuration if you enabled new options: v3.3.0 treats `"operator"` as hooks off and ignores the Claude `config_dir` and resolved effort settings. Check the prior Git LFS hook arrangement, then restart queue loops and supervisors. Rollback cannot undo commits, pushes or Linear/GitHub changes made in between.

## Upgrade to v3.3

The stable release **v3.3.0** is a minor release on v3.2.1 and keeps the v3 exit-code contract. It collects two pull requests: the implement gate and private temporary directory for Codex calls without `TMPDIR` ([#60](https://github.com/KaiaK808/bureau/pull/60)), and the QA gate ([#62](https://github.com/KaiaK808/bureau/pull/62)). Claude runs are unchanged. See its [release notes](release-notes-v3.3.0.md) for validation and known limitations; its candidates, [v3.3.0-rc.2](release-notes-v3.3.0-rc.2.md) and [v3.3.0-rc.1](release-notes-v3.3.0-rc.1.md), stay published as prereleases, and runtime, installer, templates and tests are identical to rc.2.

**From v3.3.0-rc.2:** select tag `v3.3.0`; no resync is needed, because the runtime is identical (the manifest keeps naming rc.2 as its source until the next resync). There are no file changes beyond what rc.2 had.

**From v3.3.0-rc.1:** select tag `v3.3.0` and resync the **scripts scope as one set** (`--resync-scripts`); `qa-pipeline.sh`, `bureau-config.sh` and `bureau-provider.py` changed together in rc.2. Pause dispatch, preserve unfinished work and customized files, and use [preview and resolve](#preview-and-resolve-asset-conflicts). No configuration, interface or schema migration is needed.

**From v3.2.1:** select tag `v3.3.0` and resync the **scripts scope as one set** (`--resync-scripts`); `implement-pipeline.sh`, `qa-pipeline.sh`, `bureau-config.sh` and `bureau-provider.py` changed together. Pause dispatch, preserve unfinished work and customized files, and use [preview and resolve](#preview-and-resolve-asset-conflicts). No configuration migration is needed; `/bureau-init --update` changes configuration only.

**From v3.1.0 or older:** go through [Upgrade to v3.2](#upgrade-to-v32) and its earlier upgrade steps first, including both the scripts and interfaces scopes and the applicable configuration checks, then follow the v3.3 steps above.

For Codex implement and QA, check that `repo.test_command` holds the full project gate, including the tests the sandbox can deny. For implement, a missing command or a branch with no commits beyond `origin/main` keeps `NEEDS_HUMAN`; a qualifying `SANDBOX_GATE:` result proceeds through the hook and squash-range checks, then the command runs once outside the sandbox after the final push. Green hands off to QA or Build Review, and red keeps the ticket labelled `needs-human`.

Restart queue loops and supervisors after the resync so they read the new scripts: a loop sources `bureau-config.sh` once at startup, and a stage already running keeps the old scripts because the installer replaces files atomically. Run doctor (`python3 scripts/bureau-doctor.py --mode background`) and qualify a representative ticket before dispatch resumes. The implement gate passed a live run in an installation; live QA acceptance remains pending (see [validation](release-notes-v3.3.0.md#validation)). Rollback selects tag `v3.2.1` again and resyncs the scripts scope as one set ([rollback](#rollback)); no data migration is needed.

**Operator output:** the implement summary comment records `needs-human names only SANDBOX_GATE reasons: treated as COMPLETE until the shell gate outside the Codex sandbox decides`, followed by `shell gate outside the Codex sandbox green: the run continues as COMPLETE` or `shell gate outside the Codex sandbox red: NEEDS_HUMAN stays`; a missing command or no commits records why `NEEDS_HUMAN` stays.

**QA operator output:** a qualifying `SANDBOX_GATE:` result puts `shell gate outside the Codex sandbox green: QA continues as GREEN` or `shell gate outside the Codex sandbox red: QA continues as RED` first in the QA summary comment; the existing final outside run decides Build Review or Build, with no extra test run or `needs-human` label, unless the squash-range check then holds the ticket and puts its report first.

## Upgrade to v3.2

The stable release **v3.2.1** is a patch on [v3.2.0](release-notes-v3.2.0.md) that removes internal references without behaviour change. v3.2.0 is a minor release on v3.1.0 and keeps the v3 exit-code contract. The [v3.2.1 release notes](release-notes-v3.2.1.md) include the patch, the eleven v3.2 pull requests, validation and known limitations; the v3.2.0 candidate was [v3.2.0-rc.1](release-notes-v3.2.0-rc.1.md).

**From v3.2.0 or v3.2.0-rc.1:** select tag `v3.2.1`; a resync is optional because the scripts and interfaces change only in comments, help texts and example values, with no behaviour change. Installers will report those files as updates. To receive the cleaned text, resync the scripts and interfaces scopes (`--resync-interfaces --resync-scripts`) using [preview and resolve](#preview-and-resolve-asset-conflicts). No configuration change is required; without a resync, the manifest keeps naming the previously installed source.

**From v3.1.0:** select tag `v3.2.1` and resync the **scripts scope and the interfaces scope as one set** (`--resync-interfaces --resync-scripts`). The scripts depend on each other: `bureau-env.sh`, `bureau-config.sh`, `bureau-runtime.py`, `bureau-provider.py`, `bureau-supervision.py`, `bureau-doctor.py`, the stage scripts, `shepherd.sh`, `bureau-worker.sh`, `bureau-status.sh`, `bureau-app.sh`, `bureau-tick.sh`, `crosscheck-specs.sh`, `grab-issue.sh`, `complete-issue.sh`, `queue-loop.sh` and `queue-loop-supervised.sh` among them. A v3.1 supervision helper rejects the new gate-wait arguments, leaving no records and turning retries into full paid reviews; a partial scripts resync is not a working runtime. [#46](https://github.com/KaiaK808/bureau/pull/46) also changes `templates/commands/linear-implement.md` and `templates/scripts/bureau-stage.md`, so include the interfaces. Pause dispatch, preserve unfinished work and customized files, and use [preview and resolve](#preview-and-resolve-asset-conflicts) instead of a blanket overwrite; `/bureau-init --update` changes configuration only. From a v3.1 candidate or older release, go through [Upgrade to v3.1](#upgrade-to-v31) and the earlier sections too, selecting `v3.2.1` and both scopes.

Before the resync and before dispatch resumes, check every item that applies:

- **Git LFS before resync:** set `repo.remote_git_runs_hooks: true` in `.bureau.json` for a repository that tracks files with LFS; its pre-push hook uploads the objects, and v3.2's default leaves them off the remote. Doctor warns when the main checkout uses `filter=lfs` in the top-level `.gitattributes`, a nested `.gitattributes` git lists (tracked, or untracked and not ignored), or `.git/info/attributes`, without the JSON value `true`; it does not read an operator's global `core.attributesFile`. Run doctor after the resync. ([#49](https://github.com/KaiaK808/bureau/pull/49))
- **The operator's `.env` location:** every script now reads only `BUREAU_ENV_FILE`, by default the `.env` next to `.bureau.json` in the main checkout. Move an operator file kept elsewhere there or set `BUREAU_ENV_FILE`; a relative value counts from the directory `BUREAU_CONFIG` names, without resolving a link, and an absolute value stays absolute. The scripts export the resolved absolute path so a runtime relaunch reads the same file; branch code under the default `repo.untrusted_env` sees that path (no secret), while `clean` drops it. A branch's tracked `.env` is unread, and a different `.env` next to `.bureau.json` no longer overrides an explicit `BUREAU_ENV_FILE` for the queue or a stage in the main checkout. Doctor follows the same rule for `BUREAU_RUNNER_IMPLEMENT`. ([#49](https://github.com/KaiaK808/bureau/pull/49))
- **Unexported keys:** children of stages and drivers no longer see `LINEAR_API_KEY`, `TELEGRAM_BOT_TOKEN` or `TELEGRAM_ALERT_CHAT_ID` from `.env`. Bureau scripts read the file themselves; a custom script that used those exports must read it too. A key set only in the shell environment that starts Bureau is left as it is and reaches its children; keep the keys only in `.env` to get the protection. The runtime parses the file with the allow-listed reader instead of sourcing it, so shell code in `.env` no longer runs there. ([#49](https://github.com/KaiaK808/bureau/pull/49))
- **Shell options and tracing:** Bureau switches `allexport` off, also when inherited through exported `SHELLOPTS`. A traced run (`bash -x`, or inherited `xtrace`) still works and no longer prints the keys; an installation's own script that handles a key must hide it from its trace itself. ([#49](https://github.com/KaiaK808/bureau/pull/49))
- **Remote hooks and checks:** Bureau's push, fetch and other remote git commands no longer run hooks in the repository's hooks directory, configuration-defined hooks on git 2.54 and later, or hooks from global configuration. A pre-push check (husky, lefthook, the pre-commit framework or a global secret scanner) no longer checks Bureau's push by default; arrange for CI to run it, or deliberately set `repo.remote_git_runs_hooks: true`, which restores hooks with the GitHub tokens. Local git hooks still run without the tokens as in v3.1. A configuration hook with an event but no command no longer stops Bureau's push, because its name is disabled too. ([#49](https://github.com/KaiaK808/bureau/pull/49)) **Current Git requirements.** Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+.
- **Git wrappers:** code that assumes git's first argument is its subcommand must skip the new leading `-c core.hooksPath=/dev/null`, 28 `-c hook.<event>.enabled=false` switches and the shell's per-name `-c hook.<name>.enabled=false` (or `--config-env` for a name with `=`). Supervision's `ls-remote` also carries the core and event switches. Each shell remote command first lists configured hook names with `git config --name-only --get-regexp '^hook\..*\.(command|event)$'`, without an inherited `GIT_CONFIG`. ([#49](https://github.com/KaiaK808/bureau/pull/49))
- **Python isolation:** supervision's eight calls, the reset's ownership check, `bureau-status.sh` and `bureau-app.sh` now start Python with `-I` too. These helpers ignore `PYTHON*` variables (`PYTHONPATH`, `PYTHONHOME`, `PYTHONIOENCODING`, …) and user site-packages; none needs them. ([#47](https://github.com/KaiaK808/bureau/pull/47))
- **Linked-directory doctor errors:** a `repo.worktree_links` directory containing a `.env*` name anywhere below it is now an error (`holds an env file`, naming the first hit); an incomplete search, including a missing `find`, is an error too (`not searched completely`, `ok: false`, exit 1). The stages already skipped these links in v3.1; remove the entry or move the `.env*` file out. A large directory is searched once per doctor run with no depth limit, as the stages search it at each reset. The rule matches names, not the target of a differently named file link; GNU find fails on a link loop, BSD find on macOS skips it. ([#47](https://github.com/KaiaK808/bureau/pull/47))
- **Test-command warning:** doctor warns about missing `repo.test_command` (absent, null, false or empty) only where implement resolves to Codex, including a runner selected only by `BUREAU_RUNNER_IMPLEMENT` in `.env`, and even with implement off because the shepherd can force it on. Claude implement installations no longer see it. Doctor reads only that runner key from the file, never executes it, and its effective-settings report still resolves JSON and the process environment. ([#47](https://github.com/KaiaK808/bureau/pull/47))
- **Implement timeout budget:** passes that time out can now run up to `BUREAU_IMPL_MAX_ITER` (default 3), bounded together by `BUREAU_IMPL_TOTAL_TIMEOUT` (default 5400 s), where v3.1 ended after the first `BUREAU_IMPL_ITER_TIMEOUT` (default 1800 s). `BUREAU_IMPL_MAX_ITER=1` permits one pass of any kind; a total timeout equal to the iteration timeout also caps a productive multi-pass run at one pass's time. A timed-out pass goes through the squash-range check and push like any pass, including the last one; when no pass is left the stage still ends with 124. ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **Failed and interrupted implement pushes:** every way out before the end-of-run push now tries to push what origin lacks in both `agents.implement.push_each_iteration` modes, including the running first pass: a failed provider call, a timed-out last pass, and through the EXIT trap a signal, crash, unusable Linear or failed `/goal` run. v3.1 only pushed returned passes' held-back commits with `false` and an open PR. A failed push is loud, leaves work in the preserved worktree and keeps the original code; stderr gone no longer replaces it with 141. On a stop the push shares the stage's process group and existing stop grace. The trap is armed after the stage merges `origin/main`, so a stop before an implementation commit pushes that merge alone; with `false` and an open PR such a way out can cost one CI run (`pull_request: synchronize`). ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **After a timed-out pass:** the next pass checks the branch and task list first; in a rework it reports `COMPLETE` only when the feedback above is addressed too. Codex leaves Git to the shell; Claude is told to commit work the stopped pass left and to remove `index.lock` only when no git process has the worktree as its working directory, otherwise report `NEEDS_HUMAN` naming the lock. A detached Bash tool shell of the timed-out Claude pass can still hold a live git process. ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **The stage CI rule:** every agent stage now stops once its own work is done instead of waiting for, polling or re-triggering CI or a merge gate, or committing CI results as evidence, even if the repository's CLAUDE.md or AGENTS.md asks it to wait. Missing, pending or failed CI does not decide the status it reports for its work; waiting stays with the merge gate and shepherd. Background stages get the rule from the main checkout's resynced scripts immediately; app stages read it once `scripts/bureau-stage.md` is committed. `/linear-implement` asks for passing tests instead of passing checks. ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **Provider evidence:** `logs/provider-runs/RUN/result.json` gains `session_id`, `transcript`, `transcript_found`, and `transcript_note` when no id is known; the stage log gains `Bureau provider transcript: …`. Claude gets a fresh `--session-id` if supported; otherwise it runs as before without it. `logs/provider-runs/.claude-cli.json` caches the help answer; deleting it is harmless, a downgrade behind an unchanged wrapper is retried without the flag immediately, and an upgrade is picked up within a day. Codex's thread id names its rollout file; a missing transcript does not fail the call. ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **Rework feedback:** QA RED, QA NEEDS_HUMAN, review BLOCK and app-runtime `VERDICT: BLOCK` now reach implement alongside Changes Requested and `FIXES_NEEDED`; v3.1 comments count too, and the newest finding wins. An approval, QA PASSED or halt comment does not retire an older finding; before a restart from build, or a build pass after review/QA returned to Build without a finding, write a later `FIXES_NEEDED` if the pass should use a different list or have nothing to fix. A QA bounce with every task checked still hands to QA without a commit as before; the prompt now includes its findings. The feedback label is `--- Feedback to address (PRIORITY) ---`, with “Address ALL fixes before remaining tasks.” kept. ([#53](https://github.com/KaiaK808/bureau/pull/53))
- **Queued CI grace:** a check with status `queued` past `agents.merge_ci_queued_grace_seconds` (default 3600 s, from the check run's `started_at`) now blocks the gate with 25: the queue alerts hourly per ticket, an inline merge sets `needs-human`, and the shepherd halts. On a single self-hosted runner, measure the jobs' `created_at` → `started_at` waits before keeping the default; readings so far include about 15 minutes for the third run in a busy queue and once 13 minutes queued on an idle runner. A runner outage longer than the grace blocks approved PRs waiting on it; `0` blocks at once, `9999999` keeps v3.1's behaviour. Only `queued` counts; a running check, deployment approval, concurrency wait, pending commit status or unreadable time stays “not yet”. ([#48](https://github.com/KaiaK808/bureau/pull/48))
- **Review and merge picker holds:** while origin stays at the judged head, a ticket with an undecided gate, or a gate blocked at the merge stage without `needs-human`, goes after other candidates of that stage for two poll intervals (at least 300 s), doubling to `agents.merge_gate_recheck_seconds` (default 3600). Alone it is still picked each poll. A push, a deleted remote branch or a future record time ends the hold; an unreadable record or origin warns and holds nothing. Rebase is never held, and the shepherd's named ticket is not delayed by picker holds. A gate that turns green while other work waits can merge up to one hold later; lower the cap or set `0` for every poll, or run that ticket's stage or shepherd for an immediate check. With a poll interval of an hour or longer the default cap is shorter than two intervals and nothing is held; raise it to at least two intervals there. ([#48](https://github.com/KaiaK808/bureau/pull/48))
- **Old records and build-check reuse:** v3.1 gate-wait records have no count, build check or key, count as the first wait and run the build check once more. A v3.2 gate-wait approval keeps a passed check for the same head, base and key (command, `repo.untrusted_env`, `repo.worktree_links`), so its next retry skips the check; a changed key or other reused approval runs it, and a red check is never recorded as passed. Doctor warns when either new gate number is not a plain whole number. Gates not covered by the queued grace (PR hold, required human review, pending commit status, deployment approval) remain “not yet” without an alert. ([#48](https://github.com/KaiaK808/bureau/pull/48))
- **Bounded ticks:** only an all-stage `bureau-tick.sh --allow-merge` now passes over a lone held Build Review or Merge ticket for another stage with work; no later stage of that tick takes it, including rebase. It comes back in stage order only if no other stage has work, or picks the ticket normally once the hold ends. `--stage`, the default `--no-merge` tick and the queue loop keep their behaviour; `logs/bureau-tick.json` still names only the stage and ticket that ran, with unchanged outcomes and codes. A usage throttle ends the tick with result `exit_code` 23 before it comes back, so a held Merge ticket waits for its hold, at most `agents.merge_gate_recheck_seconds`; a DIRTY held Merge ticket is never rebased by an `--allow-merge` tick (as in v3.1), while the queue loop still rebases it. `agents.merge_gate_recheck_seconds: 0` switches holds and passing over off. ([#54](https://github.com/KaiaK808/bureau/pull/54))
- **Hang-ups stop runs:** closing the terminal, ssh session, tmux window or session that runs a shepherd or queue now stops it with 130, preserved work, interrupted leases and the usual nested stop graces. Detaching tmux (`Ctrl-b d`) hangs up nothing; use tmux and detach, or `nohup`, to keep a run going when its terminal closes. No new key or exit code. ([#50](https://github.com/KaiaK808/bureau/pull/50))
- **Inner stops and kept leases:** a child's 130 now counts as interrupted at every runtime wrapper level, including a signal to the shepherd's or worker's group and a helper interrupted during a Linear read. The next pick meets kept leases with 21 and one `needs-human` comment until released; on a queue lane's shared `.worktrees/queue-<lane>` this blocks every ticket of that lane. A stop to the worker's group still produces a `shepherd halt (cancelled-run)` alert. After a hang-up `python3 scripts/bureau-runtime.py status` shows the interrupted leases, but does not check liveness: retry `python3 scripts/bureau-runtime.py release RUN_ID` until it no longer reports “Background process group still alive”, then follow [the resume steps](troubleshooting.md#shepherdsh-bailed-mid-run--how-to-resume) to save/push and drop or adopt the worktree before restarting. The runtime's printed step 1 still says `status`; use `release` as the documentation says. ([#50](https://github.com/KaiaK808/bureau/pull/50))
- **Signal the whole run:** for a manual stop signal the runtime's lease `pid`; use `kill -TERM -- -<pid>` only when the runtime leads its own process group, as [How to stop a run](troubleshooting.md#how-to-stop-a-run) explains. Stop a queue through its pane, session or supervisor's whole group; `kill -TERM <supervisor pid>` alone still leaves its stage running, as in v3.1. Implement's final EXIT trap now tries to push on a signal or dead log pipe in both modes (#46), within the existing grace. ([#50](https://github.com/KaiaK808/bureau/pull/50), [#46](https://github.com/KaiaK808/bureau/pull/46))
- **Implement log watchers:** replace `pushing the deferred commits of <branch> (…)` with `pushing N commit(s) of <branch> that origin lacks before the stage ends (<why>)`, with reasons `provider exit X` or `the stage ends before its end-of-run push`. Every successful end-of-run/failure push confirms `pushed <branch> (<label>): N commit(s) origin lacked, head <sha>`; labels are `end of run`, `end of run, retry`, `provider exit X`, `the stage ends before its end-of-run push`, and `the run's commits, without the hook's rewrite`. An unreadable comparison says the count is unknown, and a dry run confirms nothing. Timeouts appear as `iter N: status=TIMEOUT … (timed out after Ss)`; a final 124 keeps the prefix `Provider pass failed with exit 124 (iter N timed out) and no pass is left: …`. ([#46](https://github.com/KaiaK808/bureau/pull/46))
- **Tick and feedback log watchers:** look for `passed over while another stage has work`, `tick: no other stage has work` followed by `back to code_review`, and `taken although it waits on its merge gate` followed by `no other ticket of the stage can be picked`. The stage can also be `merge`. The return message describes the retry regardless of which ticket it picks. Tooling that matched `--- Code Review Feedback (PRIORITY) ---` must follow the new `--- Feedback to address (PRIORITY) ---` label. ([#54](https://github.com/KaiaK808/bureau/pull/54), [#53](https://github.com/KaiaK808/bureau/pull/53))
- **Spec-state confirmation:** after a successful spec stage the shepherd now re-reads a moment-old intermediate Spec through the existing bounded confirmation before its bump to Triage; a real Spec returned by spec review costs no extra wait. The queue loop and tick do not bump, and no setting changes. ([#51](https://github.com/KaiaK808/bureau/pull/51))
- **Long stage text:** a research digest above roughly 64 KB with its marker near the top is now used and posted instead of dropped as “no valid output”; review no longer ends with 141 or 1 taking its verdict's first line, and upstream-port accepts long commit messages while still ending with 18 on a failing `gh`. No setting or exit-code changes. ([#56](https://github.com/KaiaK808/bureau/pull/56))

[#52](https://github.com/KaiaK808/bureau/pull/52) and [#55](https://github.com/KaiaK808/bureau/pull/55) change tests only and require no operator action. Restart queue loops and supervisors after the resync: a loop sources `bureau-config.sh` once at startup, and a stage already running keeps the old scripts because the installer replaces them atomically. Run doctor (`python3 scripts/bureau-doctor.py --mode background`) and qualify a representative ticket before dispatch resumes. Rollback selects tag `v3.1.0` and resyncs both scopes ([rollback](#rollback)); it cannot undo pushes, commits or Linear/GitHub changes or release interrupted ownership.

## Upgrade to v3.1

The stable release **v3.1.0** is a minor release on v3.0.2. It keeps the v3 exit-code contract. See its [release notes](release-notes-v3.1.0.md) for the changes, the validation and the known limitations; its candidates were [v3.1.0-rc.2](release-notes-v3.1.0-rc.2.md) and [v3.1.0-rc.1](release-notes-v3.1.0-rc.1.md).

**From v3.1.0-rc.2:** select tag `v3.1.0`; no resync is needed, because the runtime is identical (the manifest keeps naming rc.2 as its source until the next resync).

**From v3.1.0-rc.1:** select tag `v3.1.0` and resync the scripts scope as one set; no configuration or interface change is required. Then follow the steps for leftover worktrees and branches at the end of this section.

**From v3.0.2, v3.0.1, v3.0.0 or v3.0.0-rc.2:** select tag `v3.1.0` and resync the **scripts scope and the interfaces scope as one set**: the scripts depend on each other (`bureau-env.sh`, `bureau-config.sh`, the stage scripts, `shepherd.sh`, `bureau-worker.sh`, `bureau-runtime.py`, `codex-stage-runner.sh`, `bureau-provider.py`, `bureau-supervision.py`, `bureau-doctor.py` and `bureau-review.schema.json` among them), and the interfaces carry `/linear-implement` with the shared spec matcher and the managed block's corrected merge sentence. From v3.0.1 or older, the paragraphs for your version in [Upgrade to v3](#upgrade-to-v3) apply as well. No configuration change is required for the resync, but check these before dispatch resumes:

- Test commands, hooks, `repo.post_implement_command` and agent steps run without `LINEAR_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALERT_CHAT_ID`, `GH_TOKEN`, `GITHUB_TOKEN`, their enterprise variants, `BASH_ENV` and `ENV`. One that needed them must get them another way; `gh` still finds its stored login, and a Git LFS checkout that authenticated only through `GH_TOKEN` needs `gh`'s stored login or a credential helper. QA's test command runs in a child bash without the stage's variables, functions and `set -u`. See [SECURITY.md](../SECURITY.md) for what stays readable.
- Remove `.env*` entries, and directories that hold a `.env`, from `repo.worktree_links`: the stages skip both, and doctor reports a `.env*` entry as an error (from v3.2 on also a linked directory that holds one or cannot be searched completely; v3.1's doctor does not look inside).
- The provider's default timeout per call is 3600 s instead of 900 s; set `timeout_seconds` explicitly where the shorter limit was wanted.
- `agents.merge_require_green_ci: false` and `agents.merge_require_up_to_date: false` now switch their gates off; a quoted `"false"` keeps them on. A repository that merges automatically without any check run on the PR head gets a blocked gate 1800 s after the head commit (an hourly queue alert; the shepherd and the review stage's inline merge halt with `25` and `needs-human`): set `agents.merge_require_green_ci` to `false` there, or raise `agents.merge_ci_start_grace_seconds`. A `merge_min_required_checks` or `merge_ci_start_grace_seconds` written as a string of digits now counts as that number.
- Wrappers that run the review stage must accept `2` (approved, merge gate not yet decided) and `25` from it; a local review prompt or schema without `comment` and `findings` makes the merger's answer fail with `22`. A wrapper that read the spec stage's `2` or `5` after a failed specify sees `11`. Where `.specify/feature.json` is tracked on `main`, check that speckit-specify records each new feature: a stale file now stops the spec stage with `needs-human`. Tickets that earlier no-match stops parked in Spec without the label keep their state.
- A shepherd run or orchestrated chain on a held ticket stops with `25` before its claim. The alert throttle log moves to `<git common dir>/bureau/alert-throttle.log`; delete `/tmp/bureau-alerts.log` once every installation on the host runs v3.1.
- An instruction file that still holds a legacy `bureau-init managed` marker stops the resync until its old section is delimited with `bureau-init:begin/end` or removed ([troubleshooting](troubleshooting.md)).
- A post-implement hook that edits an already-uncommitted file without committing it now halts implement with `14`. An installation that carries its own copy of the deferred push or of the secret hardening drops it with the resync, together with strict xfail tests that waited for the deferred push.

Optional: `"implement": {"enabled": true, "push_each_iteration": false}` under `agents` defers implement's pushes while a PR is open, and `"untrusted_env": "clean"` under `repo` runs branch code in an allow-list environment once `repo.test_command` and `repo.post_implement_command` are known to work with it; an agent that logs in through cloud credentials cannot start there ([configuration](configuration.md)). Run doctor after the resync; it warns about a CI gate without pull-request workflows, calls shorter than 1800 s and gate switches that are not booleans. Rollback to v3.0.2 selects tag `v3.0.2` and resyncs the same scopes ([rollback](#rollback)).

**Leftover worktrees and branches (from v3.1.0-rc.1 and every v3.0 version):** before dispatch resumes, list the worktrees an earlier interrupted or unfinished run left behind (`git worktree list`, `python3 scripts/bureau-runtime.py status`) and drop or adopt them; they carry no record of their run, so the first ticket whose stage meets one gets `needs-human` and the halt comment, even when another ticket's run left it. Release a run interrupted before the upgrade with `python3 scripts/bureau-runtime.py release RUN_ID`. The old cleanup detached such a worktree from its branch, and a spec rerun then stops with `fatal: a branch named '…' already exists`: after dropping the worktree, find the local branches origin does not have (`git for-each-ref --format='%(refname:short)' refs/heads | while read -r b; do git rev-parse -q --verify "refs/remotes/origin/$b" >/dev/null || echo "$b"; done`), check that the stage's branch carries nothing you need (`git log --oneline BRANCH --not --remotes` prints nothing) and delete it with `git branch -D BRANCH`, or keep it as `BRANCH-saved` (`git branch -m`). After the upgrade, an interrupted run prints these steps itself, and `bureau-worker.sh` ends with `130` on SIGTERM or Ctrl-C ([troubleshooting](troubleshooting.md#shepherdsh-bailed-mid-run--how-to-resume)). A wrapper that reads the worker's exit code sees that `130`, and a stop can take longer: each nested runtime wrapper waits one step longer than the one inside it before it kills its child's process group (20, 15, 10 and 5 s from the outside in, with the default step of 5 s; `BUREAU_STOP_GRACE_SECONDS` sets the step). A shepherd started with `--worktree` set to the main checkout ends with `1` before it claims anything; give it a worktree of its own.

## Upgrade to v3

The paragraphs below were written for v3.0.2. Going to v3.1.0, select tag `v3.1.0` wherever they say `v3.0.2`, and also go through [Upgrade to v3.1](#upgrade-to-v31).

**From v3.0.1:** select tag `v3.0.2` and resync the scripts scope as one set; no configuration change is required. Every stage then finds the ticket's spec directory the same way: the branch loses a `prefix/` and an issue key, then an exact directory name wins, else the one directory whose slug fits the branch slug (equal, a truncated start, or whole words inside it), else among several fits the one with the branch's number; a number alone never selects. A branch that fits two spec directories equally stops at implement, spec review or UX with `13` and `needs-human` instead of taking one of them. An installation whose spec directories repeat an `NNN-` prefix (`ls specs | cut -d- -f1 | sort | uniq -d` prints something) should resync before its next implement run; a hand-patched matcher in `implement-pipeline.sh` shows up as a conflict and is replaced by the shared function. See [troubleshooting](troubleshooting.md) for how the match works. Optional: a Python installation whose agents need the virtualenv in the stage worktrees commits the resynced scripts to `main` first, then adds `"worktree_links": [".venv"]` under `repo` and lists `.venv` (without a trailing slash) in `.gitignore`; the link is the main checkout's own virtualenv, shared by every stage. See [configuration](configuration.md#python-repositories) before enabling it.

**From v3.0.0 or v3.0.0-rc.2:** select tag `v3.0.2` and resync the scripts scope as one set; no configuration change is required. Afterwards the merge stage ends with `2` when its gate is not yet decided and with `25` when it is blocked, where it used to end with `0`: wrappers and repository tests that read its exit code must accept both, and an installation that merges automatically now gets an hourly queue alert for a pull request whose gate stays blocked in Merge. A review resumed after a `--no-merge` stop reuses an unchanged APPROVE (see [troubleshooting](troubleshooting.md)). The spec-directory change of v3.0.2 applies as well (see above).

**From v3.0.0-rc.1:** select tag `v3.0.2` and resync the scripts scope as one set; no configuration change is required. New optional settings are `repo.post_implement_command` (with `BUREAU_POST_IMPLEMENT_TIMEOUT`), `BUREAU_LINEAR_MAX_TIME` / `BUREAU_LINEAR_CONNECT_TIMEOUT` (or `.linear.request.max_time` / `.connect_timeout`) and `BUREAU_SHEPHERD_CONFIRM_SECONDS`; see [configuration](configuration.md). After the resync, a missing or invalid Linear key shows as `27` with an hourly queue alert, a stage whose `needs-human` label cannot be written ends with `25` and holds the ticket locally, a failed final implement push ends with `18` when origin lacks commits, the merge stage ends with `2` or `25` when it does not merge, and every stage finds the spec directory as described above. The rest of this section applies to an upgrade from v2.0.0 or a legacy copy.

v3 changes the exit-code contract between the stages and whatever drives them (the shepherd, the queue loop, ticks, wrappers and repository tests). Check anything that reads these codes before resuming dispatch:

| Situation | v2.0.0 | v3 |
|---|---|---|
| Review ends with BLOCK or an unknown verdict | `0` | `25` (`needs-human-or-paused`) |
| Linear stays unusable after the retries (no answer, not JSON, GraphQL errors, no data) | no dedicated code; some reads failed open | `27` (`linear-unusable`), new |
| An npm project's dependencies cannot be restored after the worktree reset | no restore; the build ran red | `24` (`environment-blocked`, an existing code) |
| `agents.merge_mode` is `manual` without a Merge state | not applicable | code review refuses at its start with `24` |
| Shepherd receives `22` to `26` from a stage | stopped without an alert | halts with an alert; only `0` and `2` carry on, `10` and `16` retry |
| Shepherd receives a `20` that `--no-merge` or `BUREAU_NO_MERGE` asked for | halted with an alert | stops quietly; any other `20` still alerts |
| The shepherd's own read of state, labels or branch fails | read as "no state", "no label" or "no branch" | `27` halts with the fault class, another failure halts with `1` and `needs-human`, Ctrl-C or SIGTERM is a cancelled run (`130`) that writes nothing |

Some installations gave `20`, `21` or `25` local meanings. Rewrite local changes onto the codes in [exit codes](exit-codes.md) instead of copying a code across.

Upgrade one adopting repository at a time, each in its own pull request:

1. **Pause dispatch** and let nothing be in flight. Push any unpushed commit to a branch first.
2. **Branch from the repository's `main` in a fresh worktree**, so dirty files and other branches stay out of the change. Keep a private backup of `scripts/`, `.bureau.json`, `.bureau-install.json` and the instruction files (see [before changing an adopting repository](#before-changing-an-adopting-repository)).
3. **Pin the source** to the release tag as in [select the source release](#select-the-source-release).
4. **Set the configuration the new scripts expect, before the resync:**
   - Where a human merges, set `"agents": {"merge_mode": "manual"}` and make sure `linear.teams[0].states.merge` is set. The resync replaces a hand-edited early `exit` in `merge-pipeline.sh` or `rebase-pipeline.sh`; without the key, automatic merging is on again. See the [recipe](recipes.md#merge-by-hand).
   - Where the review build check ran a local script, set `repo.test_command` to it. `scripts/bureau-test.sh` is found without configuration.
   - Make `.gitignore` cover everything `repo.test_command` writes, such as `__pycache__/` or build output. Otherwise the review leaves untracked files, the worker keeps the worktree as unfinished work, and the next reset refuses with `21`.
5. **Preview the scripts scope and apply it as one set.** `bureau-config.sh` loads `bureau-env.sh`, `merge-pipeline.sh` loads `merge-body.sh`, and `squash-marker-check.sh` reads `ci-skip-markers.txt`; a partial scripts scope is not a working runtime. An installation without `.bureau-install.json` sees every differing file as a conflict. For each one, diff the local file against `templates/scripts/FILE` and decide: take the template (the usual answer where the local hardening is now upstream), express a local policy as configuration, or keep a genuine local need in a separate local file. Then apply with the reviewed `--overwrite` list ([preview and resolve](#preview-and-resolve-asset-conflicts)). Add the interfaces scope only where the repository uses the commands.
6. **Optionally migrate the configuration** ([configuration migration](#optional-configuration-migration)).
7. **Update or retire repository tests** that assert the old pipeline behaviour (exit codes, file layout) in the same pull request.
8. **Verify:** doctor (`python3 scripts/bureau-doctor.py --mode background`), the repository's CI, then qualify one ticket end to end with the shepherd before dispatch resumes. Name the release tag, every carried local change, the preview before and after, and a reason for each `--overwrite` in the pull request.
9. **Rollback** restores the backup and points the source back at the previous commit ([rollback](#rollback)). The manifest stays at version `1`, so an older installer still reads it.

## Resync in Claude Code or Codex

Refresh the assistant's skill discovery or start a new session after changing the source. Complete the [pre-upgrade checks](#before-changing-an-adopting-repository), including pausing dispatch and preserving local files. Then, **inside each adopting repository**, request the desired scope in Claude Code:

```text
/bureau-init --resync-interfaces --resync-scripts --target both
```

In a Codex app task, use:

```text
$bureau-init --resync-interfaces --resync-scripts --target both
```

This requests both Claude and Codex interfaces plus the shared runtime. To remain Claude-only, use `--target claude`. It does not switch the background model provider. Refresh existing Spec Kit assets as a separate operation:

```text
/bureau-init --resync-speckit --target both
```

If the repo uses Bureau's installed Claude planning workflows, refresh those too:

```text
/bureau-init --resync-workflows --target both
```

Use the same target selection as above, and replace `/bureau-init` with `$bureau-init` when requesting these scopes in Codex. Scripts/interfaces do not implicitly update `.claude/workflows/`. Existing project CI is separate; use `--resync-ci` only when a CI scaffold change is requested.

Existing active Spec Kit integration stays active. Add `--active-integration codex` only when you intend to switch it. Spec Kit resync refreshes all discovered installed integrations as well as the requested target, so selecting one target does not exclude the other host's existing Spec Kit assets. It requires the pinned `specify-cli` 1.2.2 (`uv tool install specify-cli==1.2.2`). Before upgrading, back up `.specify/templates`, `.specify/scripts` and extension skills under both hosts' skills directories.

First run the read-only `specify integration status`: it lists the installed hosts and the modified, missing and unchecked managed files, including modified helpers on a 0.7.5 install. **Do not run `specify integration upgrade` while any `.specify/scripts/**` helper is reported modified, even with `--force`.** The upgrade can preserve the modified helper and advance the shared manifest to 1.2.2, leaving an incompatible mix. Back up and resolve helper edits first: rebase onto the pristine 1.2.2 helpers or remove the modified helpers so they can be replaced. The shared version number does not prove compatibility.

After resolving helpers, prefer `specify integration upgrade <integration>` for each installed host. With 0 modified files it needs no `--force`; modified host skills may block it, so review and authorize their overwrite before using `--force`. Then run `specify extension update`, which reinstalls extension sources and registered commands and keeps configuration, not arbitrary edits. Review and reapply customized extension skills from the backup. Run `status` again and inspect any modified or missing files, then run Bureau's doctor; an unmodified upgrade should report 0 modified and 0 missing files. These update commands never touch `.specify/memory/constitution.md`; the constitution must never be changed.

Run `/bureau-init --resync-speckit` after a direct CLI upgrade or forced init. Apply always attempts to repair execute permission on every safe, regular `.sh` under `.specify/scripts/`, including new helpers, helpers restored from drift snapshots and those left by partial failures, using `(mode & 0o777) | 0o111` without changing content. Each restore and helper repair is independent, and mode repair is attempted even if a restore fails. Cleanup errors are reported separately on stderr, preserve the primary failure, and make an otherwise successful apply exit non-zero. Mode-only drift does not count as customization, and the updated doctor warns with each non-executable helper's path (resync the complete scripts scope to install it).

Preview's `existing_helper_mode_drift` (renamed from `helper_mode_fixes`) lists only existing regular `.sh` helpers under `.specify/scripts/` that lack one or more execute bits before apply. It does not predict helpers that init will create or executable helpers whose modes init will reset. An empty list still leads to mode repair during apply.

See the [Spec Kit resync procedure](../references/resync.md) for the forced-init fallback: initialize the first host, install further hosts with `specify integration install <host>`, then select the active host with `specify integration use <active>`. Repeating `init` loses prior host registrations. Bureau renders pristine 1.2.2 helpers in a temporary directory during preview/apply and checks every existing helper by content before any Spec Kit call writes the adopting repository. It accepts pristine bytes or an unmodified managed file matching the existing shared-manifest hash; it refuses customized helpers regardless of the shared version. Recovered helpers always count as customized. Rebase onto 1.2.2 or remove them before retrying; asset-scoped `--overwrite` cannot bypass this refusal. Extra helpers absent from the pinned set stay in place and appear in preview, unless a pinned helper sources them, which causes refusal. Customized Markdown templates and host skills, including every `recovered_files` entry regardless of hash equality, remain preserved. The checked legacy plan/tasks templates work with the new helpers. This preservation policy is separate from Bureau's asset conflict handling; see the [Spec Kit acceptance evidence](codex-acceptance.md#spec-kit-installer-evidence) for the operator's 2026-10-21 live verification of the pristine render/content guard, including refusal after manual manifest advancement. Recovered-file handling and the complete pipeline remain outside live qualification.

For a previously installed Git extension, the resync also installs missing native Codex hook skills and records their commands while preserving existing skills, hook configuration and other host registrations. Core initialization alone did not perform this registration in older Bureau candidates. Refresh interfaces too for native hook-name mapping and the helper guidance below.

Before a plan/task or other existing-feature helper runs on any branch, including numeric feature branches, `codex/*` and detached checkouts, resolve the issue's exact approved spec folder and always pass both variables:

```sh
SPECIFY_FEATURE=NNN-approved-feature \
SPECIFY_FEATURE_DIRECTORY=specs/NNN-approved-feature \
bash .specify/scripts/bash/check-prerequisites.sh --json --paths-only
```

Replace both example values with the real approved feature and configured specs path. Use the same pair for every helper that consumes an existing feature. Fresh worktrees lack the ignored `feature.json`, and 1.2.2 no longer derives the directory from the Git branch. `SPECIFY_FEATURE` alone cannot supply that directory or override a stale pointer. Resolve duplicate prefixes explicitly and preserve the actual issue branch.

For an older installation with local changes, append this instruction to the resync request:

> Preview the selected upgrade scopes and compare each conflict with the incoming files. Preserve my local changes and user instructions. Back up conflicting originals privately; show the proposed per-file resolution before applying a replacement that has not already been authorized. Keep background workers paused until the complete runtime and any retained customizations have been checked. Report remaining intentional drift.

The slash commands are requests interpreted by the loaded Bureau skill. The Python helper is the deterministic interface for previews and writes; the command does not itself promise an automatic merge of customizations.

## Before changing an adopting repository

Check the [dependencies](../README.md#install) before using the new helper. Earlier docs incorrectly listed Git 2.26 as the runtime minimum. The runtime needs Git 2.36+ because the boundary lists worktrees with `git worktree list --porcelain -z`. The full test suite needs Git 2.45+ because the SIGKILL recovery test relies on `GIT_NO_LAZY_FETCH` to prevent downloads of missing objects. Git first honored this setting in 2.45. A merge-only worker test uses `git merge-tree --write-tree`, added in Git 2.38. The fixtures themselves need Git 2.28+ for `git init -b`. In production, merge-only worker reuse still requires Git 2.38+. The runtime also needs Python 3.9+, Bash 3.2+, jq and curl. Spec Kit refresh requires 1.2.2 (`uv tool install specify-cli==1.2.2`); the shared scheduler needs Node.js 18+. Background stages need their selected provider CLIs and GitHub operations need `gh`. Current Codex app tasks do not require background provider CLIs or tmux.

1. Inspect `git status`, the current branch and active worktrees. Record the installed source revision: doctor reports it as `template_source` for installs applied by a helper that records it (see below); older installs report `source not recorded`, so take it from your own notes if known. An old install may have no `.bureau-install.json`; absence of hashes is expected and must not be treated as permission to overwrite.
2. Stop new dispatch and let running stages finish. With the new runtime, use `python3 scripts/bureau-runtime.py pause` and inspect `status`. On an older install, stop its launcher/scheduler normally. A stopped launcher does not prove an existing worker has exited.
3. Preserve tracked changes, untracked work and local customizations. Before applying asset scopes, use their previews to inventory affected paths and keep an exact private backup of all existing assets in those scopes, even files without conflicts. Include project instruction files, `.bureau-install.json`, `.gitignore`, configuration, credentials, and selected workflow/CI assets. Spec Kit preview lists commands rather than every file: before its resync, also back up the complete `.specify` tree and the project's `.claude` and `.agents` integration trees, including `speckit-*` skills for every discovered host. Record which paths did not exist so rollback can identify additions. Keep these backups outside the tracked tree. Git commits/diffs alone do not preserve ignored or untracked files; configuration such as `.bureau.json` may be tracked or ignored depending on the project. Never put credentials into a commit, PR or public support log.
4. Do not reset or detach existing worker/app checkouts. The new runtime deliberately refuses to treat old unregistered `.worktrees/` directories as disposable. Finish, inspect and retire or adopt them before reuse; see the [ownership/recovery protocol](stage-protocol.md).

## Preview and resolve asset conflicts

Run the helper from the refreshed source, with the adopting repository as the current directory:

```sh
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
  --repo "$PWD" --target both --scope interfaces --scope scripts
```

Preview writes nothing. Exit code `3` means at least one asset conflict. Even with `--apply`, **one unresolved conflict prevents every file in that asset batch from being written**, including new runtime helpers and the manifest. Configuration migration and Spec Kit initialization are separate operations, not part of this transaction.

The preview also prints `source`: the revision of the Bureau source it would install from, with the exact tag if its commit is tagged (`tag`, otherwise `null`), the nearest `git describe --tags` (`describe`), the full `commit`, and `dirty`. Check it before `--apply`, for example that it names the release you pinned. A successful `--apply` records that value in `.bureau-install.json` under `sources`, keyed by what the batch wrote (`scripts`, `ci`, `workflows`, `interfaces/claude`, `interfaces/codex`), next to `sources_files_sha256`, a digest of the recorded file hashes. A later partial apply relabels only the keys it wrote, so a scripts scope installed from one release and a CI scope from another stay distinguishable. When the incoming digest no longer matches the file hashes, the record was carried along by a writer that changed files without recording its source; the apply then drops the whole carried record and keeps only the keys it wrote. `dirty` is true when the source checkout reports modified or untracked files, or when any file this batch reads (the templates it installs and the installer itself) is not byte-identical to its blob at the recorded commit, or when either cannot be read. The second check matters because the installer copies every file in `templates/scripts`, including files Git ignores such as `.env`, `.DS_Store` or `*.log`, which `git status` never shows. Keep such files out of `templates/`: they are installed into the target repository. A source that is not its own Git checkout, such as an unpacked archive or a copy inside another repository, is recorded as `{"git": false, "note": "not a git checkout"}`; the enclosing repository's commit is never used. A preview or an apply stopped by a conflict writes no source. The manifest stays at version `1`: installers without source recording still read it.

```json
"sources": {
  "scripts": {"git": true, "tag": "v3.1.0", "describe": "v3.1.0", "commit": "<40-character SHA>", "dirty": false}
},
"sources_files_sha256": "<sha256 of the files map>"
```

| Preview result | Meaning | Resolution |
|---|---|---|
| `install` / `update` / `unchanged` | New file, unchanged installed baseline, identical content, or an explicitly selected replacement | Review the batch and apply when its conflicts are resolved |
| Existing file differs, no stored hash | The installer cannot distinguish an old generated file from local edits | Compare it with incoming content; preserve anything custom |
| Existing file differs from its stored baseline | Local customization or drift | Preserve it and review the incoming change |
| Legacy or malformed instruction markers | The managed part of CLAUDE.md/AGENTS.md cannot be identified safely | Review the exact generated region and fix its delimiters before retrying |

For plain scripts, compare `scripts/FILE.sh` against `$BUREAU_SOURCE/templates/scripts/FILE.sh`. Codex skills and scheduling workflows are rendered from templates, so compare the actual intended output, not an assumed identical template. You can install the same selected asset scopes into a throwaway Git repository to inspect the generated files. Never copy this source repo's maintenance CLAUDE.md or AGENTS.md into an adopting project as the incoming instruction file. If the old source revision is known, use it as a comparison base; without it, do not claim a reliable three-way merge.

Choose a resolution for **each** conflict:

- **Take upstream:** after reviewing and backing up the old file, name that specific path with `--overwrite`. Review the new preview, then repeat with `--apply`.
- **Keep custom behavior and upgrade:** preserve the original plus the intended custom changes, review the combined result, install the coherent upstream batch using the individually authorized replacements, then selectively reapply those custom changes. Keep dispatch stopped throughout. Do not copy the entire old file back over the new runtime.
- **Defer:** leave the batch unapplied until the conflict can be reconciled. An independent scope can be handled separately, but do not describe an incomplete scripts upgrade as a working new runtime.

Example for a single reviewed script replacement:

```sh
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" assets \
  --repo "$PWD" --target both --scope interfaces --scope scripts \
  --overwrite scripts/qa-pipeline.sh
# After reviewing this preview, repeat the same command with --apply.
```

Other conflicts still block that example. Repeat `--overwrite` only for each reviewed path in the selected scope. There is no blanket force, skip-conflicts or automatic merge option.

For instruction files, Bureau manages only the region from `<!-- bureau-init:begin -->` to `<!-- bureau-init:end -->`. Text outside it is preserved. An older generated section (opened by `<!-- bureau-init managed -->` or a variant such as `<!-- bureau-init managed: regenerate via … -->`, closed by `<!-- end bureau-init managed -->`) must be identified and delimited manually without enclosing unrelated user guidance: put `<!-- bureau-init:begin -->` and `<!-- bureau-init:end -->` in place of its old markers. The installer refuses a file that still carries any of these legacy markers outside a `bureau-init:begin/end` block (the plan names the line), so it never appends a second Bureau block next to an old one. Malformed/legacy boundaries must be repaired first; `--overwrite CLAUDE.md` is not a bypass for invalid markers.

After reapplying customizations, preview may correctly report those paths as conflicts again. Record this as intentional drift and verify the resulting runtime. Do not edit `.bureau-install.json` to disguise the drift: its hashes describe the upstream baseline and protect those customizations at the next upgrade.

## Optional configuration migration

Version 1 configurations remain supported; resync does not replace `.bureau.json` or `.env`. Configuration version `2` is a schema version, not a Bureau release number. To adopt it, preview and then apply:

```sh
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" migrate --repo "$PWD"
python3 "$BUREAU_SOURCE/scripts/bureau_install.py" migrate --repo "$PWD" --apply
```

Migration retains existing IDs, labels, models, switches and extension keys. It makes the existing Claude runner default explicit when absent and adds `agents.model_compatibility: "v1"` when migrating v1 unless compatibility was explicitly selected already. This preserves legacy model ownership: Codex uses Codex-specific settings instead of generic Claude defaults. A repeat migration makes no further changes.

The exact original config is saved with private permissions under `<shared-git-dir>/bureau/config-backups/.bureau.json.pre-v2.<unique>.bak`. This backup covers the configuration only; it does not back up scripts, `.env`, worktrees or external ticket state. Invalid/future config versions are rejected without replacement.

Installing Codex interfaces does not enable Codex background execution. To opt in, configure the desired default/stage runners, Codex-specific model settings and `repo.test_command`. To adopt v2 generic model semantics, first review or relocate legacy Claude model fields, then explicitly set `agents.model_compatibility` to `v2`.

## What changes for existing users

This table describes the change to v2.0.0; v3 is described in [Upgrade to v3](#upgrade-to-v3).

| Area | Previous installations | This update |
|---|---|---|
| Interactive use | Primarily Claude commands | Claude commands remain; Codex gains native skills, AGENTS.md and the current-task `$bureau` operator |
| Resync | Generated/copied files, often without an installation baseline | Preview, hashes, per-file conflicts and managed instruction boundaries |
| Background models | Claude-centered execution and limited Codex paths | Shared provider adapter, per-stage runners, structured results and separate execution evidence |
| Worker ownership | Legacy worktree conventions | Explicit registration/claims; existing user or unregistered checkouts refuse automatic reset |
| Cancellation | Shell exit could hide surviving work | Interrupted ownership is retained; unfinished work requires inspected recovery |
| Review boundary | Continuous pipeline could merge after approval | That mode still uses merge gates; app review and bounded ticks stop before merge by default |
| Supervision | Repeated polling could revisit approved/parked work | Durable review stops and human-blocker notifications; explicit resume/new inputs reopen review |
| Models/configuration | Generic model fields historically meant Claude | Legacy meaning retained through migration; v2 semantics require an explicit choice |
| QA/spec-review/copy publication | New files or rejected pushes could be missed | New files are published, push failures stop advancement, staged private files refuse publication |

The [changelog](../CHANGELOG.md) links the individual changes. Custom scripts that call internal helpers should be reviewed against the complete new runtime rather than mixed with selected old scripts.

## Verify before resuming

Run `python3 scripts/bureau-doctor.py --mode app`, or `--mode background` for the pipeline, then run the adopting project's configured tests. Inspect installed interfaces, `.specify/integration.json`, the final Git diff, retained customizations and run ownership. Check Bash syntax for installed shell scripts. A successful doctor is not a live workflow test.

Doctor is read-only: it reports configuration provenance, effective settings, real Bureau interfaces, managed drift and the recorded template source. `template_source.status` is `recorded` (with the per-scope `sources`), `source not recorded` when there is no manifest, the manifest predates source recording, or no scope is recorded yet (not an error; the next asset `--apply` that installs files records it), or `stale` with a warning when the file hashes changed after the record was written. That is what an installer without source recording leaves behind: it rewrites the hashes and carries the old record along. It resolves JSON and the process environment; it does not execute `.env` (it reads only `BUREAU_RUNNER_IMPLEMENT` from it, with the stages' own reader, for the `repo.test_command` warning), authenticate providers, call Linear/models or run tests. Source trusted overrides before invoking it when needed. App mode does not require background CLIs; background GitHub stages require `gh`. The runtime uses the first configured Linear team's state map; doctor warns on multiple teams. It also warns when an enabled spec, spec review, UX, QA or review stage gets less than 1800 s per provider call, when automatic merging needs CI checks (`agents.merge_mode` auto, `agents.merge_require_green_ci` not `false`, `agents.merge_min_required_checks` at least 1) but no workflow under `.github/workflows` runs on pull requests or on pushes to every branch, and when `agents.merge_require_green_ci`, `agents.merge_require_up_to_date` or `agents.implement.push_each_iteration` is not a JSON boolean, and when `repo.test_command` is missing while implement resolves to Codex; it rejects `.env*` entries in `repo.worktree_links`, and directories in that list that hold a `.env*` name or cannot be searched completely, and judges that list in the main checkout, also from a linked worktree.

Qualify a representative ticket through the intended app/background path with the review-only boundary before enabling unattended dispatch. Authenticate selected providers normally. Resume workers/automations only when requested and the upgrade is coherent. See the [acceptance record](codex-acceptance.md) for what has and has not been exercised.

## Rollback

For acceptance briefs and stage insights, preview and resync both the `scripts` and `interfaces` scopes from the updated source, resolving local prompt/command conflicts before applying, then restart background drivers. Include `bureau-acceptance.py`, `bureau-evidence.py`, `bureau-provider.py`, all three result schemas and boundary pipelines as one set. Existing merge modes, exit codes and app records remain compatible; the evidence packet adds optional `agents.risk_tier` settings, without history backfill. Resync `bureau-acceptance.py` and `bureau-config.sh` together for the new packet fields; existing frozen PR/HEAD briefs retain their bodies and delivery states. Legacy results without `insights` remain valid, while strict provider output uses `insights: []`. `bureau-learnings` now drafts optional `BUREAU-BACKLOG.proposed.md` candidates from the shared Git store's `evidence/v1/insights.jsonl`; observations are advisory free text and must exclude secrets/logs. Keep the shared evidence store when retrying a pending ticket/PR delivery so successful destinations remain deduplicated. See [stage protocol](stage-protocol.md#acceptance-briefs-at-human-merge-boundaries) for storage, privacy and remote delivery limits; representative live adopter validation remains pending.

Resync `bureau-config.sh` and all comment-producing pipelines together for local-only insights: admitted observations stay local and never enter GitHub/Linear comments or the acceptance brief. Inspect/remove already published pre-fix comments and previously stored unsafe insights; resync does not scrub history. Quoted credential names, split opaque tokens and additional log/stack/prompt shapes are now filtered with advisory warnings. This remains best-effort, may drop benign observations and adds no stage failure or configuration migration; validation uses fake transports and both real provider adapters with fake CLIs.

### Restore the pre-upgrade installation

Stop new dispatch and inspect active owners before restoring anything. Preserve work created since the upgrade. Restore the recorded previous source commit/tag in a clean source checkout; for example, `git -C "$BUREAU_SOURCE" switch --detach PREVIOUS_COMMIT`, replacing the placeholder with the recorded commit. Restore the coherent pre-upgrade project asset set, instruction files and installer bookkeeping from the private backup, then reconcile subsequent local changes. Identify files newly installed by the upgrade and remove only confirmed upgrade additions that are absent from the old baseline and contain no later work.

If the selected older source supports deterministic previews, use a scoped preview to verify its baseline and review every conflict. A helper that predates source recording carries the existing source record along. If its apply changes the recorded file hashes, doctor reports the record as `stale`. A valid source record stays `recorded` if the hashes stay the same. After restoring a v3.8.0 manifest with valid recorded sources, doctor reports `template_source.status` as `recorded` and shows those sources per scope. A backup without recorded sources yields `source not recorded`. The next asset `--apply` by a recording helper drops a stale record and records only the scopes that apply wrote. A legacy source may have no installer helper or manifest support: do not assume the current resync commands work there, or mix selected old scripts with the new runtime. Restore customized behavior from its matching backup. A configuration backup covers configuration only and can be restored after comparing subsequent edits and runtime compatibility. Keep `.env` private and intact. Run the restored project's tests and available diagnostics before considering a restart.

Restoring source/configuration does not undo commits, Linear transitions or already-completed work. Preserve run records, provider logs, issue branches and checkpoints. Older runtimes may not honor new ownership records, so never restart one against unfinished work managed by the newer runtime. Do not delete leases or reset worktrees as a rollback shortcut.
