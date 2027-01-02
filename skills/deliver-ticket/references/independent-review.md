# Independent review

## When a round runs

| PR | Rounds | What closes it |
|---|---|---|
| Ordinary | 0 (default) | Lint, CI and the unit, contract and concurrency tests at the exact head; verdict source `ci-verified` |
| High-risk | 1, with the line `REVIEW_ROUNDS: 1` | One independent round, then a reproducing test or the owner's decision per finding |
| The brief, the lead's mail or the user names another number | exactly n, with `REVIEW_ROUNDS: <n>` | The same, per round |

High-risk is decided by path, not by a model's opinion: personal data boundaries, safety filters, database
migrations, public contracts, and code that drives the OS or a UI on the user's behalf. A path nobody has classed is
high-risk. The repository's own list, when it has one, wins.

`ci-verified` needs real evidence: the tests of the change ran at this head, and their output is in the sticky comment. A skipped
or missing check is not evidence: `orch land` takes a `ci-verified` PR only when at least one GitHub check at the head succeeded.
No one records it for a high-risk PR that still owes its round.

A local run does not replace CI for `orch land`. With no GitHub check at the head it reads CI as not reported yet and keeps
waiting, whatever the verdict says. A repository without CI needs its own way to merge: add a check that runs the tests, or a plain
merge the human approved with the full local run in the sticky comment as its evidence.

**One round, no re-review.** A defect the round finds closes with a test that fails without the fix, or with the
owner's decision. The fix is not reviewed again; its test is the evidence. The same reading twice is not a test.

**Blocking, when a brief allows several rounds.** The reviewer reports P1, P2 and P3 in every round. In rounds 1 and 2
the coordinator sorts them as usual. From round 3 on, only a P1 or a safety exception (personal data exposed, data
lost, an act run without approval) blocks; every P2 and P3 is recorded as LATER (`findings.md`). When P1s with the same
root come back twice, stop patching: correct the design, or escalate.

**What a safety filter means** (is this text a false alarm, or a miss) is not settled by review rounds. The owner approves a
fixed evaluation sentence suite, and the filter is tested against it automatically. A new disputed sentence goes to the owner,
then into the suite.

## Moving an area between 1 and 0 rounds

The single round on high-risk areas is temporary. An area (one class of paths above) moves to 0 rounds when all of
these hold, and the owner is told:

- automatic tests cover the area's known kinds of defect
- a run of consecutive PRs (start with 10) whose round found no new P1
- its 7-day regression rate is at or below the baseline

**7-day regression rate** = PRs in the area whose defect was fixed within 7 days of their merge ÷ PRs in the area merged at
least 7 full days ago. A younger PR is in neither number. Measure the baseline the same way, over the weeks before the
change, and write down both counts, not just the ratio. Without a baseline, no area moves.

To compare: take the finished PRs since the change (at least 20), compute the rate, and set it beside the baseline. Clearly
worse (start with 1.5 times) moves that area back one step: 0 rounds to 1, 1 round to a stop on merges. With a baseline of 0 a ratio says nothing:
investigate the first regression, and move back on the second. These numbers are starting values; the owner sets them once the baseline is known.

**A severe incident** (personal data leaked, a safety notice missing, an act run without approval) does not wait for the 7 days.
One is enough:

- in a 0-round area: back to one round at once, and a reproducing test is added
- in an area already at one round: stop merges on that path → find the cause and add the reproducing test → resume only on the
  owner's separate approval. More rounds do not close it.

## Running a round

Review the exact head and its diff against the intended base. Give a reviewer who did not
implement the change the requirements, repository, base and head, and access to the relevant
files and tests. Do not seed the review with the implementer's conclusions. A human reviewer
or an available read-only agent can do this; no model family is required.

Read the repository's data-sharing restrictions before selecting a reviewer. A ban on
external services applies to every provider; use a reviewer within the allowed boundary or
report review unavailable. Include that restriction in delegated review instructions.

A read-only reviewer reads the product's code with read tools and runs it only through the
repository's tests. Importing or running a product module outside them executes its
import-time code on the real paths (a database migration, key files loaded), whatever the
instructions say about not opening those paths. Put that rule in delegated review
instructions, next to any path the reviewer must not touch, and do not loosen it there: no
in-process probe or copied module run with the project's interpreter. A probe that would
prove a finding becomes a test, run with the repository's test command.

Check correctness, security, acceptance criteria and regressions. Use adversarial design
questions when the change alters a public contract or a difficult invariant. Findings need
file locations, a concrete failure case and severity (P1, P2 or P3); each P1 and safety exception also names the
broken invariant in one sentence. Record the reviewer, reviewed SHA,
coverage, findings, disposition and unresolved limitations.

A successful tool exit without a review is NOT VERIFIED. Missing access, an empty result,
a timeout or unavailable reviewer is INCONCLUSIVE: report the cause, use another authorized
reviewer if available, or leave review pending. Retry only after a concrete transient cause
has been addressed; do not loop on a vendor outage, change credentials or weaken permissions.
A changed head requires fresh relevant checks, not another round; report the commits after the round as
NOT VERIFIED by review.

For the optional orchestration ledger, use `ci-verified` for a PR with no round, and `independent-review`, `review:<reviewer>`,
`verifier:<reviewer>` or `live:<feature>` as applicable. The source describes the evidence,
not proof of independence by itself. Never record the implementer's own opinion as an
independent verdict. Existing ledger source strings remain historical input and are not rewritten.
