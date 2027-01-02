# Invariant checklist

For a change to state, ordering, concurrency or a contract. At 0 review rounds (SKILL.md §3) these tests
are what stands between a defect and main. Skip a line that cannot apply; say so in the handoff.

## Before coding

- [ ] The states and events the change touches are in a table: state, event, next state, effect.
- [ ] Each invariant is one line a test can decide: "a finished call never runs again".
- [ ] The edge events are in the table: limits, expiry, cancel, reconnect, restart, ID reuse.
- [ ] A requirement no test can decide (the meaning of a text, a matter of taste) is marked for the owner's decision.

## During coding

- [ ] The failing test comes first: watch it go red, then green (`tdd`).
- [ ] Decision functions are pure: `now` and the generation are arguments, and no clock is read inside.
- [ ] After every wait, the generation and the target are checked again, and that check is bound to the write: the same
      lock or transaction, a compare-and-swap, or a generation check on the receiving side.
- [ ] A contract change adds a fixture in the old format and a test that still reads it.

## Before shipping

- [ ] Mutation check: reverting the fix makes the test fail.
- [ ] Each seed or schedule that failed is on the regression list, so it runs every time.
- [ ] The tests add no real `sleep` and no wall-clock assertion.
- [ ] The full check, or the checks the repository routes this diff to, passed at the final head.
