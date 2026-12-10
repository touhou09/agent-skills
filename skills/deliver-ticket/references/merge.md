# A standalone card merges its own PR

Full text of SKILL.md §6's standalone-card rule. Read it before you merge on a standalone card.

- **A standalone card** merges its own verified PR unless the user set a hold. Under auto
  mode that merge runs unasked only when the user's `autoMode.allow` has a rule for this
  repository's merges (`orchestrate` Frame, "Check the permission chain"); without one the
  classifier asks or refuses, and a refusal is reported, not retried in another form
  (`orchestrate` `references/brief.md` FORBIDDEN). When the
  ticket, the brief or the project's standing orders name a merge procedure (a merge queue,
  a landing order, an exclusive lane), follow that procedure instead of merging at will.
  Otherwise merge when the PR is ready at its current head — CI green (read the log), review
  done, no conflict — whether or not it is behind. Spend one minute first on
  `git diff --name-only <CI base>..origin/main`: if it touches a contract or test premise this
  PR relies on, merge main in and let CI rerun. Do not rebase only because the branch is behind.
  Checks green but `mergeStateStatus` BLOCKED: before concluding a review is missing, look for a
  required check whose run at the current head was cancelled (`gh run list --commit <head sha>`;
  concurrent events cancel one another) and rerun it with `gh run rerun <id>`. Only in a
  repository whose branch protection or ruleset requires a review may an approved PR still
  waiting on checks get `gh pr merge <n> --auto --match-head-commit <approved sha>`; before
  pushing a new head to it, run `gh pr merge <n> --disable-auto` so that head does not land
  unreviewed. Once it has merged that way, read its CI logs all the same (§5, "A green check is not evidence"). Elsewhere merge by
  hand once it is ready.
