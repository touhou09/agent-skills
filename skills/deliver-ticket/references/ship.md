# Ship: verification skills, opening the PR, reading CI

Full text of parts of SKILL.md §5.

## Verification skills

Use the repository's existing verification skill or harness when it fits the affected
surface. If none exists, run the appropriate direct checks and retain their evidence.
Create or maintain a reusable verification skill only when requested or useful within the
agreed scope; its absence does not block otherwise adequate verification. This changes the
packaging of verification, never its required coverage or evidence. An existing verification
skill or harness that cannot drive the changed feature or describes it incorrectly must be
reported as `verify skill stale: <feature>` (or `verification harness stale: <feature>`).
Repair it within scope or report the unresolved gap and use direct checks that prove the same
acceptance criteria; never claim a pass from a stale harness.

## Opening the PR

After the test suite and E2E check, push and open a PR with `gh pr create` in the draft/ready state the user requested.
In an Orca card, once it returns, as its own Bash call (never chained to `gh pr create` with `&&`: a refusal takes every act in the call with it):
`orca worktree set --worktree current --workspace-status in-review --json`
(the card's board column; Orca links the PR to the card by itself, from the branch, so no `--pr`).
`Closes #n` links a GitHub issue; a Linear ticket ignores it, so attach the PR to the ticket
with `orca linear attach --current --url <pr> --title "PR"` when the card links a Linear issue
(`linkedItems` in `orca worktree current --json`, set by the card's `--reference`), else
`orca linear attach <ID> --url <pr>`. Move the ticket at each milestone as `use-tracker`
"Milestones" says: its `PR:` line now, `review` when you request a review. A review request
is not made until `gh pr view <n> --json reviewRequests,assignees` lists the reviewer:
`gh pr edit --add-reviewer` can exit 0 without adding anyone.

## Reading CI

**A green check is not evidence.** Confirm from logs that the step actually ran
(`gh run view <id> --log`) — a skipped step, a rate-limited reviewer, and a real pass all
look identical in the checks list. Read a failed run with `gh run view <id> --log-failed`
first. Download logs and artifacts into an explicitly scoped system temporary directory,
outside git worktrees (`gh run download -D <temporary-directory>`). A standalone card also
resolves the platform temporary root and names its task-specific download directory before
use; never expand an unset temporary-root variable into an absolute destination.
