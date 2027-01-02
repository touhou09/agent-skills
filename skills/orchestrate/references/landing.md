# Landing: parallel by default, exclusive where a merge can break what it does not touch

Development, review, CI and landing all run in parallel. Each worker lands its own PR through `orch land` the moment it is ready, whether or not the PR is behind its base. Only changes that can break a merge they do not textually touch take the **exclusive lane** and land one at a time on the latest base. No lead hands out merge slots.

This design replaced three that failed:

- **A lead that granted each merge.** It became the slowest part of the system. Ready PRs waited on the lead's turn, not on CI.
- **"Whoever is ready lands next."** A migration chain waited more than five hours while eleven newer, easier PRs landed ahead of it. The priority and dependency order existed only in the lead's head.
- **One baton, strict up-to-date branches.** Every landing put every other PR behind, which meant a rebase and another 30–40 minute CI run each. Turning off "require branches to be up to date" while keeping the required checks made landings parallel.

"CI green is not a verdict." A review's verdict holds across a rebase only while the patch-id is unchanged; `ci-verified` holds only at its own head. A human's approval to merge a named head holds the same way: after `gh pr update-branch` it still holds while the patch-id is unchanged, the decision trail row names the approved head, the new head and the patch-id they share, and a changed patch-id asks the human again.

## Repository settings this assumes

- Branch protection keeps the required checks, with **"require branches to be up to date" off**. No admin bypass.
- Squash merges. Squashing did not cause conflicts between independent PRs; strict mode plus serial landing did. In a chain landed layer by layer it does: see "GitHub stacks" for a missing `gh stack`.
- If a repo keeps strict mode on, GitHub reports behind PRs as `BEHIND`. `land` then asks for `gh pr update-branch` before merging, which is correct but slow. Say so in the program note's digest.

## Two lanes

**Normal lane** (most PRs). `land` merges as soon as all of these hold at the current head:

- a passing verdict whose patch-id matches the PR now, and for `ci-verified` the head too
- CI completed and green, with every workflow run at the head finished. No checks yet counts as pending (so a repo with no workflows never lands here; Frame in `SKILL.md` names its replacement lane), and so does a rollup that holds only a bot's status or the first jobs of a run (jobs behind `needs` appear later). For `ci-verified` at least one check must have succeeded; all skipped or neutral does not land. A green check is not proof, so read the logs of the runs it prints.
- no conflict, not a draft
- its dependencies landed
- main is not red

Behind is fine. The one mechanical self-check: if the base changed any file this PR also changes since the PR branched, `land` exits 3 and asks you to `gh pr update-branch`, re-check your contract and test assumptions, and let CI run again. Before calling `land`, the worker also spends a minute on the judgment the tool cannot make. Run `git diff --name-only <CI base>..origin/main` and ask whether any of it touches a contract or a test premise this PR relies on.

**Exclusive lane.** A PR is in it if any of these hold:

- it touches `exclusive_paths`. The defaults are `*migrations/*`, `.github/*`, `*Dockerfile*` and `*compose*.y*ml`. Add shared contracts per program with `orch set <slug> exclusive_paths "a/*,b.md"`.
- its class is `gate`

The lane works like this:

- One PR per repo base at a time, across every program on the machine. The lock lives in `~/.claude/programs/_locks/`.
- Among waiting exclusive PRs, the land order decides who takes the lane next.
- The holder keeps the lane from its first turn through the update, the restack (migrations) and CI, until it lands. Each attempt refreshes the lock. A holder idle for `exclusive_stale_minutes` (90) is presumed dead, and its lock is broken.
- It lands only on the latest base: not behind at all.
- A PR whose acceptance needs a proof at its exact head (live check, E2E) cannot land while other landings on its base come faster than one proof. After its first exit 3 for a moved base, stop retrying: ask the layer above to hold other landings on that base for one proof plus land, and record the hold in decisions.tsv. This is a window for one PR, not a serialized lane.

Normal-lane PRs never wait for the exclusive lane.

Proposals to serialize the normal lane for safety are rejected by default ("one CI at a time", "land one per N minutes"). They kill throughput, and GitHub already queues CI jobs. The safety comes from the self-check and the exclusive lane.

## The land order

`orch queue <slug>` prints the order and why each PR is not moving. `orch status` prints its first line. The order decides who takes the exclusive lane, and what the lead unsticks first.

1. **Class:** `main-fix` → `gate` → `urgent` → `normal`. `record reprioritized --pr N --class urgent` moves a PR.
2. **Aging.** A PR that has waited `aging_hours` (default 2) ranks with urgent ones.
3. **Unblocking.** The PR that more open tickets depend on goes first, then the one that has waited the longest.

Each entry is in one of four states:

- `ready`
- `catching_up`: CI pending, or behind on a strict base
- `blocked`: conflicts, CI failed, draft, no verdict, protection
- `waiting`: on a dependency, on its stack's top, or on the human gate

## Dependencies: start-after or land-after

Two kinds of edge, declared in two places. Pick per edge:

| B needs A… | Edge | Where |
|---|---|---|
| **before B can start**: A's result on main, A's report, an API A creates that B cannot stub | start-after | Orca task deps. Orca keeps B out of `task-list --ready` until A's task completes |
| **only to land first**: B can be written on top of A's branch now, or B changes a path A changes (`orch overlap`) | land-after | A GitHub stack (B on A's branch) plus `orch dep <slug> --ticket B --after A`. No Orca dep: it would hold B back until A had landed, and the chain could never ride one merge |

Start-after edges in Orca:

- `task-create --deps '["<task id>", …]'` or `worker-start --deps`, and start work from `task-list --ready`.
- `orch` reads the Run's task deps and keys them by the ticket ID that starts each task's display name. A dependent PR `waiting` in the land order ("lands after X") is the same edge Orca holds.
- Deps are immutable once a task exists. To add a prerequisite to a task that has no dispatch yet, create a new task with the full deps list and retire the old one: `task-update --status failed --result '{"superseded_by":"<new id>"}'`. `orch` skips failed tasks.
- A dependency found after dispatch cannot be added in Orca. Record it with `orch dep <slug> --ticket A --after B`.
- A condition that needs judgment ("after the human checks X") is an Orca gate (`gate-create`), not a dep.

## GitHub stacks: several PRs, one merge

When PRs must land in order (a dependency chain, consecutive migrations, layers of one feature), make them a GitHub stack. The top layer's CI tests the whole chain, and `orch land <slug> --pr <top>` merges every layer in one `merge-async` call. That holds only where CI runs on pull requests into any base. Where the workflow runs only on PRs into the default branch (`on: pull_request: branches: [main]`), an upper layer never gets CI, so the stack would wait on its top forever and a READY on that layer means READY without CI. There, skip the stack: base each PR on the branch below and order them with `orch dep` only. Before landing the lower one, `gh pr edit <next> --base <default branch>`: a squash merge that deletes the lower branch closes a PR still based on it, a closed PR whose base is gone cannot be reopened, and many repos delete merged branches whatever `orch land` passes. Until the lower one lands, the next PR's diff also shows the lower one's changes. Once it lands, `gh pr update-branch <next>` (a retarget alone starts no CI); the next PR lands on that run. `land` on a PR still based on a lower tracked PR's branch answers exit 3 with these steps instead of squashing it into that branch; `--onto-lower` folds it into the lower branch on purpose (top-down, when a retarget is not available). `orch dep` is per ticket: the layers of one ticket's split get no dep (it would wait on itself, and `dep` refuses it); they land bottom-up in this order.

- Create it with `gh stack link <bottom> <top> --base main`, or `gh stack init` / `add` / `submit`. Confirm it with `gh api repos/<owner>/<repo>/pulls/<top> --jq .stack` (`gh pr view` does not show stacks, and `gh stack view` needs a locally tracked stack).
- `gh stack` is a `gh` extension: check it at Frame (`gh stack --help`). Without it a chain lands by the retarget path above, and every upper branch that merged the layer below conflicts once that layer is squashed, in files whose content main already has. Resolve that mechanically, with no question and no extra worker. Compare against the lower commit this branch merged, `git merge-base <upper> <lower's landed head>`, not the landed head itself: an `update-branch` or main merge on the lower PR after the chain merge gives it a head the upper branch never had. When `git diff <that commit> origin/main -- <conflicted files>` is empty, take the branch side, then check that `git diff origin/main <new head> -- <those files>` equals `git diff <that commit> <old upper head> -- <those files>`. When the human resolves every layer's gate together, folding top-down with `--onto-lower` and landing once avoids the conflicts.
- Bring a stack onto the latest base bottom-up: `gh pr update-branch` merges a PR's own base into it, so on the top it pulls only the layer below. `land` prints the sequence.
- A lower layer is `waiting` ("lands with its stack from #top") while the top is not blocked. The top is `ready` only when every open layer below it is ready at its own head. A blocked top releases the lower layers to land alone.
- Main CI runs once, on the top's merge commit. Record `main_green` or `main_red` for that sha only; the lower commits have no run of their own.
- The layers of one chain count once against the concurrency cap, since they land as one merge. Start the whole chain together, even in the pilot.
- On a repo whose ruleset dismisses stale approvals, merging a lower layer on its own dismisses the approval of every PR whose branch contains it: the retarget and the changed merge base both count, even with the head unchanged. Where a human approves each layer, map containment first (`git merge-base --is-ancestor`) and merge each chain from its top, which marks the contained layers merged. When a lower layer must merge alone, say in the first review request that the layers above will need approval again, and ask for those re-approvals once, bundled.
- Stacked PRs refuse `gh pr merge`. `land` uses `merge-async` and polls until every layer is MERGED. If any layer is exclusive, the stack takes the exclusive lane as one unit.

## Feature integration branches

A series of cards reworking one area works on `feat/<topic>`, branched from main and unprotected. Sub-PRs take it as their base and land into it with the same `orch land` (lanes are per base). The branch merges `origin/main` periodically, through a sync PR (main into `feat/<topic>`) that lands as a merge commit: `gh pr merge <N> --merge --match-head-commit <head>`, then `orch landed <slug> --pr <N>`. `orch land` always squashes, and a squashed sync drops main's history from the branch. A CI that runs on push only for the default branch starts no run when a sub-PR lands there, so after each landing start it with `gh workflow run <ci workflow file> --ref feat/<topic>` and watch that run before `record main_green`; `land` prints this line when the base is not `main` or `master`. Where the CI workflow has no `workflow_dispatch` trigger, that run cannot start: compare `git rev-parse <merge commit>^{tree}` with `<PR head>^{tree}`, and when they are equal and the base did not move between the head's CI run and the merge, `record main_green` with the head's run as evidence and a note that the merge itself got no CI. Every landing gets a `main_green` row or a recorded gap. When the series is done, one `feat/<topic>` → main PR lands.

## What a worker does: `orch land <slug> --pr N [--wait-minutes 50]`

Run it under `run_in_background` with `--wait-minutes`. It sleeps through yields and returns when something needs you.

| Exit | Meaning | Do |
|---|---|---|
| 0 | Landed. It printed the merge commit and the main-CI watch command. | Watch main CI, `record main_green\|main_red --sha`, finish the ticket, `worker_done` |
| 2 | Yield: CI still running, a dependency or the stack top first, another PR holds the exclusive lane, or GitHub did not answer (timeout, 5xx) | Nothing. Keep the `--wait-minutes` loop |
| 3 | Act: the message says what (conflicts, failed CI, a changed patch that needs its tests again and a new verdict, the base changed your files, missing evidence in the test-results comment, or "you hold the exclusive lane: update onto the latest base") | Do it, then `land` again |
| 1 | Refused: STOP line, main red (only `--class main-fix` lands), or the human gate | Report and stop |

`ci-verified` holds for one head: after any update, run the tests at the new head and record it again. A review's verdict holds over a clean update. Rebase conflicts change the patch-id. That voids the verdict, so the resolution gets its tests run again and a new verdict (`ci-verified`, or after a review round the same source with the resolution named as not reviewed).

Main CI is every push-triggered run at the merge commit. Watch it with the lines `land` prints (`gh run list --commit <sha>`, then `gh run watch <id> --exit-status` for each run id), and record `main_green` or `main_red` only after every one has completed. A run cancelled by a newer push is no result. The "CI runs" ids `land` prints are the PR's runs, never main's. A watcher script of your own that parses run text can record red over green runs (a workflow name with a space shifts the columns); when one gives a false signal, fix or delete it in the same wake and record from the per-run conclusions.

`land` and `land-check` also read the PR's sticky `<!-- test-results -->` comment (`deliver-ticket` §5):

- A PR that changes a file matching `visual_paths` (default `apps/web/*`, `*.css`, `*.stories.*`, `packages/ui/*`) needs at least one image that comment renders: markdown `![](https://…)` or `<img src="https://…">`, outside code blocks. Text saying screenshots were taken does not count. Only a person exempts a PR, with the label `no-visual-change`; `land` then prints the exemption. A worker never adds that label: `land` sees only that the label is there, not who added it. The first comment carrying the marker counts, the one `sticky-comment.sh` updates.
  - A program the human listed in `~/.claude/agent-skills.json` under `orchestrate.visual_evidence_local` needs no image in the comment. `land` reads the lead's `visual` row instead, written by `orch visual <slug> --pr N --sha <head> --shots <dir> [--result pass|fail]`. It passes when the result is `pass`, the PR's patch-id still matches the judged one, and the directory still holds an image; `land` then prints `visual evidence: local (agent-skills.json: <path>)`. Only the script `skills-config` emits, run by the human, changes that key: `orch set` refuses it, `orch record` refuses a `visual` row, and `program.json` is not read for it.
- Every failed run (`failure`, `timed_out`, `startup_failure`) at one of the PR's commits needs a line in that comment naming the run id and what resolved it. A run re-run to green shows only its last attempt, and a run at a commit a rebase dropped is no longer the PR's, so neither is listed.

## Main red: the guardian decides, the lead coordinates

A standing **main guardian** worker (`references/roles.md`) owns red main. It re-runs a failed main run once and reads the logs.

- **Flake.** Record it in the program note's digest and freeze nothing.
- **Real defect.** It freezes landing (`orch record <slug> main_red --sha <merge commit>`) and narrows the culprit to a commit since the last green. It then chooses:
  - **hotfix** when the cause is clear and small, and the fix verifies in about 30 minutes
  - **revert** otherwise

  It never mechanically reverts a migration or a commit later PRs depend on. It lands the repair with `--class main-fix`, records `main_green`, and tells the culprit's card, the affected cards and the lead.

With no guardian running, whoever is about to record `main_red` does its read first: re-run a failed run once, a run cancelled by a newer push is not red, and a deploy refused because another deploy was in progress gets one re-run before it counts. A red only in a deploy or advisory job is recorded as that in the digest and freezes nothing. When a fix landed outside `land` clears main, the ledger's `main_red` still stops every lane: record the fix with `orch landed <slug> --pr <fix>`, then `orch record <slug> main_green --pr <fix> --sha <its merge commit>` once main CI at that sha is green.

## What the lead does

- Declare start-after edges as Orca task deps when creating tasks; plan land-after chains as stacks from the start, with `orch dep`.
- Read `status` on every drain:
  - `STALE` lines are PRs that have waited `stale_hours` (default 3). Each gets an action on the reason `queue` gives.
  - `LANDED-BUT-OPEN` lines are workers whose PR landed (a card spawned on the ticket after that landing is follow-up work and is not listed). Release them and remove their worktrees in the same turn.
  - `HELD` lines are PRs on hold (`record parked`). They do not count as stale, so they never block spawning; close a superseded one on GitHub so it leaves the land order.
- A landing backlog over `max_backlog_hours` means **stop starting, start finishing**.
- Merges you did not make: `land` records a PR that was merged outside it.
- Tune a program in `program.json` under `"landing"`: `aging_hours`, `stale_hours`, `max_backlog_hours`, `land_interval_minutes` (only the backlog estimate before two landings exist, never a pacing limit), `exclusive_stale_minutes`, `exclusive_paths`, `visual_paths` (`orch set <slug> visual_paths a/*,b/*`: which PRs need visual evidence; whether that evidence is a comment image or the lead's local judgement is the human's `orchestrate.visual_evidence_local`, never a program knob), `heavy_slots`.
- Shared state is append-only (`ledger.jsonl`) or replaced whole: write a temp file and rename it, since a shared JSON file overwritten in place can be read empty mid-write.

## human-gate

Workers stop at READY. `land` refuses them with exit 1, and they report. You open the gate with `orch gate <slug> --pr N`, which creates an Orca decision gate on a lead-owned Task. The user resolves it in Orca or on the dashboard. That sends no Orca message, so `orch wait` reads each pending gate every 120 s and ends with `GATE #N resolved: <resolution>` and the `orch land` line, once per gate. You then run `orch land <slug> --pr N`: it sees the resolution, records `approved`, and lands. No worker settles that `Land #N` Task, so `land` closes it: completed when the PR lands, failed when the user resolved the gate as hold or the PR was closed. Gating the PR again makes a new Task. Orca refuses that update to a worker that runs `land` (`consumer_fenced`: its caller is bound to its own dispatch). Then `land` prints a warning that names the Task and the reason, records `gate_close_failed`, and your next `orch status` or `orch wait` closes the Task. While a gate is open, `land` yields (exit 2) under either policy. An autonomous program gates the one PR that needs the human's approval the same way, instead of asking with `orch decide`, so that `land` waits for that PR alone; its other PRs land as before.

The human resolves a batch of gates in seconds. Land that batch one PR at a time, in the order you planned: start the next `orch land` once the previous one has exited. Lands started together race for the same base, and GitHub refuses the later ones with "Base branch was modified" (exit 1); run that `orch land` once more. This is one lead running its own lands in order, not the serialized normal lane that "Two lanes" rejects.

## Permissions

Merging inside `orch land` is what lets a worker land without a per-merge approval prompt. The plugin's PreToolUse hook (`hooks/guard.py`) makes the permission decisions a program needs, for every session and subagent where the plugin is enabled:

- allow this plugin's skills, `orca orchestration <verb>` except reset, worker-abandon and gate-resolve, and `orch <subcommand>` except heavy, set, init and backfill (the checks above are the review gate)
- only for one simple command: an operator, redirection or substitution gets no decision
- deny reading another terminal's Orca mailbox

Everything else goes to the normal permission flow: the user's own deny and ask rules, then auto mode's classifier. A skill's `allowed-tools` cannot replace the hook, because it lasts only for the turn that loads the skill and a worker runs LAND from its brief hours later.

A worker that calls `gh pr merge` or `gh api … merge-async` by hand is merging outside the gate. The classifier rightly refuses that as "Merge Without Review": use `land`.
