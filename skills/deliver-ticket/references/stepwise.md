# Stepwise delivery

The path for a non-trivial ticket (SKILL.md §1): one fresh `implementer` session per step.

A session an `orchestrate` brief started with a STAGE line runs only its stage: design = steps
1-2, implement = 3, review-fix = the fixes of a round of 4, land = 5; the brief's STAGE row says how stages
hand over.

## Coordinator budget

- About 15 calls per ticket. No progress messages; report a blocker or the result.
- Never open or edit code or run tests. Every Agent call passes `run_in_background: false`;
  async_launched means the session lacks `CLAUDE_CODE_FORK_SUBAGENT=0`: ask for a restart with
  it, and stop. Implementers run one at a time. No reviewer by default; where two are
  asked for, they start in one message.
- One foreground Bash call per command, `timeout: 600000`, output to `$OUT/<name>.log`; read the
  exit code and tail. A Codex review or design check:
  `python3 <show.py dir, §1>/review.py "$OUT" <name> "<prompt>"`, no redirect; it
  prints the result path and the findings (exit 1: INCONCLUSIVE). Only the wait for PR checks
  runs in the background: end the turn with no status message. A command that may outlast the
  timeout is backgrounded once; the turn ends.
- Read no other reference before the PR, then only those SKILL.md §5-§6 name, and `findings.md`
  at step 2. Name `evidence.md`, `invariants.md` and `work-map.md` to implementers; do not read them.

## Steps

`$OUT` is a scratch folder outside the repository. `design.md` and `handoff.md` stay there until
landing (an exception to the `orchestrate` brief.md cleanup); each prompt gives their paths.

1. **Design.** One implementer that writes no code. It reads the ticket, any work map and, for a bug
   fix, refactor or claimed fix, `evidence.md`; for state, ordering or a contract, `invariants.md` "Before coding"; opens the places they name; writes `$OUT/design.md`
   (under 70 lines): behaviour per acceptance line; every code path the change must reach, as
   `path::symbol` with the direction; what must stay the same; tests and where; 2-4 build steps,
   each fitting 15 messages and ending with the show.py line that opens its code. A large or
   multi-part change adds a failable done condition and the baseline check, and keeps its
   decisions with `show-me-your-work`.
2. **Design check, before code.** An independent reviewer gets one line: "Follow
   <abs path of design-check.md>, part Check, with ticket <path> and design <path>" (review.py name
   `design-check`; part Recheck: `design-recheck`, plus the printed result path). Append
   "Decisions after the check" to design.md. Accept an IN item with the smallest change that meets
   the ticket. An OUT item is refused, not built: list it with its reason (a DROP too) under
   "Left for later", classed per `findings.md`. If they change the approach (where a check sits,
   what is stored, what is removed), run part Recheck once; settle its IN items the same way.
3. **Build.** One new implementer per step; work left goes to a new one through the handoff. An
   implementer that finds the design wrong stops; correct design.md and recheck once (step 2)
   before more code. The last build step also runs `prune-comments` over the branch diff,
   commits, then runs the full check.
4. **Review.** Only when `REVIEW_ROUNDS: <n>` opened a round (SKILL.md §3). Without the line an ordinary PR goes to
   step 5; a high-risk one, also one that became high-risk while it was built, asks the lead or the user and ends the turn. Add each refused finding with its reason to
   design.md "Decisions after the check"; each later review prompt adds only: "Facts:
   <design.md path>, Decisions after the check and Left for later; repeat one only on new evidence
   against its reason." One new implementer gets each Act-on finding's text, each
   `path:line` as is, writes the test that reproduces it first, and runs only narrow tests and lint. No re-review
   follows the last allowed round. When a brief allows several rounds and P1s with the same root come back twice, stop
   patching (independent-review.md): a no-code implementer corrects that part of design.md, a changed approach gets part
   Recheck once first, or the lead escalates.
5. **Land.** SKILL.md §4-§6. If code changed after step 3's full check, one implementer
   repeats it on the final head.

## Implementer prompt

Only: files to read first, in one message (ticket, work map area, `$OUT/design.md`,
`$OUT/handoff.md`); show.py by absolute path (SKILL.md §1); `OUT`; the test command; the full check
through `orch heavy`, only in the last build step and step 5; the commit rules; this step's
outcome, acceptance lines and checks.
Under an `orchestrate` brief, also the brief's refused-act paragraph, verbatim, and this step's
SCOPE and FORBIDDEN lines.
