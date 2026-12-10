# §8. A dispatched card closes itself when its brief is done

Full text of SKILL.md §8 up to "Who closes a finished card", which stays in SKILL.md. Read it in full at the brief's done.

A card started by another session with a brief (`dispatch-card`, an orchestrator's or lead's `orca worktree
create`) has no `worker_done`, and its parent looks at it only when its PRs merge or the parent
itself ends, which can be days later. Its brief's `CLOSE` line (`dispatch-card` §2) is the
request to end: when the brief's done is reached, close in that same turn, without asking.
"worktree 정리는 부모 세션이 한다" is not an ending: the parent's check is the backstop, not the
plan.

Done means the brief's deliverable is complete and recorded where the brief says (its PRs
merged, the note's `## 결과` written), and nothing waits on an answer: no question you asked,
no open PR, unless the open PR is the deliverable itself (the row below that says so). Follow-up ideas are not a reason to stay: write them in the report and the note for
the parent to decide. Then run §3 and pick by §4's table on real output:

| State | The turn's last calls |
|---|---|
| §4's Remove row holds (a document-only card with no commits passes: `git diff origin/main...HEAD` is empty) | The report text, then `orca worktree rm --worktree current --json` (`--run-hooks` per §4) |
| `isMainWorktree: true`, or another agent works on the card | The report text, then `orca terminal close --terminal $ORCA_TERMINAL_HANDLE --json` |
| A `superseded by <card>` message from the session that started this card | Stop the work and push nothing more. The report names what is uncommitted or unpushed, then close by the rows above; where §4 would keep the worktree, only `orca terminal close --terminal $ORCA_TERMINAL_HANDLE --json`. A question you left waiting is withdrawn |
| The brief's deliverable is the open PR itself (its `CLOSE` line says to close once the PR is up and reported; merge and review are not this card's) | The report text, then `orca terminal close --terminal $ORCA_TERMINAL_HANDLE --json`. The worktree stays for the PR (§4); a review round starts a new card on it. Once the PR merges, the session that started this card removes the worktree, the backstop in "Who closes a finished card" below; the janitor's sweep catches it only if that is missed |
| A question waiting on the human, an open PR that is not the deliverable, a dirty tree, or a `KEEP` line | Stay. Say in the report and the note what holds the card. A later wake (a review fix, a message) runs this table again; otherwise the parent's check closes it |

A card `skills-sync card` started as a supervised worker (its prompt carries Orca's worker
preamble) is a worker: it closes by §7 with `worker_done`, not by this section.

When a row keeps the worktree after the brief's whole done is reached (its PRs merged, and any
release, deploy or check it names finished), set the card's board column first, as its own
call: `orca worktree set --worktree current --workspace-status completed --json`. Not for a
superseded card, nor for one whose deliverable is an open PR (its column stays `in-review`):
Orca's own PR state and agent state stay the truth, the column only shows it on Orca's board.

A refused `worktree rm` is not retried in any form (§7); close only this terminal and say in the
note that the card is left for the parent or the human.
