# Stepwise delivery

The path for a non-trivial ticket (SKILL.md §1): one fresh `implementer` session per step.

A session an `orchestrate` brief started with a STAGE line runs only its stage: design = steps
1-2, implement = 3, review-fix = one round of 4, land = 5; the brief's STAGE row says how stages
hand over.

## Coordinator budget

- About 15 calls per ticket. No progress messages; report a blocker or the result.
- Never open or edit code or run tests. Every Agent call passes `run_in_background: false`.
  Implementers run one at a time, each replying in under 120 words. A first round with two
  reviewers starts both in one message, so the turn resumes once.
- One foreground Bash call per command, `timeout: 600000`, output to `$OUT/<name>.log`; reviews
  and design checks too. Only the wait for PR checks runs in the background: end the turn with no
  status message. A command that can really run past the timeout is backgrounded once, and the
  turn ends. Check or test: read the exit code and tail. Review or design check: read every
  finding in its result file.
- Read no other reference before the PR, then only those SKILL.md §5-§6 name. Exceptions:
  `independent-review.md` before the first check, `findings.md` at step 2. Name `evidence.md` and
  `work-map.md` to implementers; do not read them.

## Steps

`$OUT` is a scratch folder outside the repository. `design.md` and `handoff.md` stay there until
landing (an exception to the `orchestrate` brief.md cleanup); each prompt gives their paths.

1. **Design.** One implementer that writes no code. It reads the ticket, any work map and, for a bug
   fix, refactor or claimed fix, `evidence.md`; opens the places they name; writes `$OUT/design.md`
   (under 70 lines): behaviour per acceptance line; every code path the change must reach, as
   `path::symbol` with the direction; what must stay the same; tests and where; 2-4 build steps,
   each fitting 15 messages and ending with the show.py line that opens its code. A large or
   multi-part change adds a failable done condition and the baseline check, and keeps its
   decisions with `show-me-your-work`.
2. **Design check, before code.** An independent reviewer gets one line: "Follow
   <abs path of design-check.md>, part Check, with ticket <path> and design <path>"; the result
   goes to `$OUT/design-check.md` (part Recheck: `$OUT/design-recheck.md`). Append
   "Decisions after the check" to design.md. Accept an IN item with the smallest change that meets
   the ticket. An OUT item is refused, not built: list it under "Left for later", classed per
   `findings.md`. If they change the approach (where a check sits, what is stored, what is
   removed), run part Recheck once; settle its IN items the same way.
3. **Build.** One new implementer per step; work left goes to a new one through the handoff. An
   implementer that finds the design wrong stops; correct design.md and recheck once (step 2)
   before more code. The last build step also runs `prune-comments` over the branch diff,
   commits, and only then runs the full check, so the check is at the head that is reviewed.
4. **Review.** Per SKILL.md §3, round cap included. One new implementer gets the Act-on findings
   with their text. The same problem in a second review is not patched again: a no-code
   implementer corrects that part of design.md; a changed approach gets part Recheck once
   before more build.
5. **Land.** SKILL.md §4-§6. Repeat the full check only if code changed after step 3's run.

Every review and check follows `independent-review.md` unchanged, data-sharing limit and no
product code included.

## Implementer prompt

Only: files to read first, in one message (ticket, work map area, `$OUT/design.md`,
`$OUT/handoff.md`); show.py by absolute path (SKILL.md §1); `OUT`; the test command and the full
check through `orch heavy`; the commit rules; this step's outcome, acceptance lines and checks.
Under an `orchestrate` brief, also the brief's refused-act paragraph, verbatim, and this step's
SCOPE and FORBIDDEN lines.
