# Design check

The prompts for the read-only design check in `stepwise.md` step 2. The ticket and design paths
are on the line that names this file; review.py prints the path of the answer, `$OUT/design-check-<n>.md`
(part Recheck: `$OUT/design-recheck-<n>.md`). Run no product code; the data-sharing limit in
`independent-review.md` applies.

## Check

Check a design before any code is written. Read the ticket and the design, then the code in this
repository that the design touches. Look for what would later be a review finding: a code path that
does the same thing and that the design misses, an acceptance line the design does not meet, an
existing behaviour or contract the change would break, a value read at a different time than it is
written, a race, a missing test for a failure case. Trace each path in the code yourself; do not
trust the design's list. Report only what you confirmed in the code.

Mark every item IN (an acceptance line fails, or this change breaks something that works today) or
OUT (a real gap that exists today and that the ticket does not ask for). Answer in at most 12 items,
most serious first, one per bullet: IN or OUT, [must] or [should], the place as `path::symbol`, what
goes wrong, and the smallest change to the design in one sentence. If there is nothing, answer PASS.

## Recheck

The design was checked once and its approach then changed. Read the ticket and the design. Check
only what the section "Decisions after the check" changed: trace the new approach in the code and
report what it breaks, which path it misses, or what state it leaves behind on failure, restart or a
concurrent job. Report only what you confirmed in the code. At most 6 items, one per bullet: IN or
OUT, the place as `path::symbol`, what goes wrong, the smallest change. If there is nothing, answer
PASS.
