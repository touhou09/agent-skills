# Stepwise delivery

The path for a non-trivial ticket (SKILL.md §1). This session coordinates; the plugin's
`implementer` agent opens and changes code, one fresh session per step. Every call re-sends the
whole conversation, so short sessions in a row cost less than one long one.

A session that an `orchestrate` brief started with a STAGE line runs only its stage: design =
steps 1-2, implement = step 3, review-fix = one round of step 4, land = step 5. The brief's STAGE
row says how stages hand over.

## Coordinator budget

- About 15 calls for the whole ticket. No progress messages: report a blocker or the result.
- Never open code, edit it or run tests yourself. Run implementers in the foreground, one after
  another, and ask each for a reply under 120 words.
- Each check or review command takes one Bash call, with its output in `$OUT/<name>.log`; read
  only the exit code and the tail.
- Read no other reference until the PR: then `pull-request.md`, and `merge.md` only for a
  standalone merge. Implementers read `evidence.md` and `work-map.md`; you only name them.

## Steps

`$OUT` is a scratch folder outside the repository. `design.md` and `handoff.md` stay there until landing.

1. **Design.** One implementer that writes no code. It reads the ticket, the work map if the
   repository has one, and the `evidence.md` procedure for a bug fix, refactor or claimed fix; it
   opens the places they name and writes `$OUT/design.md` (under 70 lines): the behaviour per
   acceptance line; every code path the change must reach, as `path::symbol` with the direction;
   what must stay the same; the tests and where; 2 to 4 build steps that each fit 15 messages and
   end with the show.py line that opens that step's code. A large or multi-part change adds a done
   condition that can fail and the baseline check, and keeps its decisions with `show-me-your-work`.
2. **Design check, before code.** An independent reviewer gets one line: "Follow
   <abs path of design-check.md>, part Check, with ticket <path> and design <path>". Append
   "Decisions after the check" to design.md. Accept an IN item with the smallest change that meets
   the ticket. An OUT item is refused, not built: list it under "Left for later" and class it per
   `findings.md`. If the decisions change the approach (where a check sits, what is stored, what is
   removed), run part Recheck once and settle its IN items the same way.
3. **Build.** One new implementer per step. One that returns with work left is followed by a new
   one that continues from the handoff. An implementer that finds the design wrong stops; you
   correct design.md and recheck once (step 2) before more code.
4. **Review.** As SKILL.md §3 says, round cap included. Give the Act-on findings, with their text,
   to one new implementer. The same problem in a second review is not patched again: an
   implementer that writes no code corrects that part of design.md, and the build goes on from it.
5. **Land.** SKILL.md §4-§6.

Every review and check here follows `independent-review.md` unchanged, including its data-sharing
limit and running no product code.

## Implementer prompt

Only: the files to read first, in one message (ticket, work map area, `$OUT/design.md` and
`$OUT/handoff.md` when they exist); the show.py command with its absolute path (SKILL.md §1);
`OUT`; the test command and the full check through `orch heavy`; the commit rules; and this step's
outcome, acceptance lines and checks.
