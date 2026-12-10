# watch-prs: ready to merge

Full text of SKILL.md "Ready to merge". Read before any merge.

## Ready to merge

The owner's open PRs (`author:@me`) in `merge_repos` are checked against these gates in order; the
first that holds a PR back is its reason in `excluded`. Unlike `repos`, an empty `merge_repos` means
nothing is merged.

1. its repository is not in `merge_deny_repos` (repos where a merge deploys to production) and is in
   `merge_repos`;
2. not a draft, and no label from `hold_labels` (case-insensitive);
3. no one else is driving it: its head branch is not checked out in a live (unarchived) Orca
   worktree — a worker's, or a lead's or other card's — and its number is not in the ledger of a
   live orchestrate program (as for `review_wait`, except that a stopped program still holds its PRs: a
   stop halts new workers, not a hold by the orchestrator, a lead or a human gate). If Orca cannot be read, nothing is ready. A PR you want merged by the round lives
   on a branch no worktree has checked out;
4. its base is the default branch: a stacked child waits for its parent;
5. no reviewer's latest non-comment review is CHANGES_REQUESTED or DISMISSED (an approval a retarget
   or push dismissed belongs to review_wait);
6. `mergeStateStatus` is CLEAN and `reviewDecision` is APPROVED or empty (no review required);
7. where no review is required, the head still passed a review. A review result is a comment or
   review body from the user or a bot in `review_bots` that names the full head sha and has a verdict
   line matching `review_verdict_pattern` (default: a whole line `결론: pass|fail` or
   `Verdict: pass|fail`, an independent review's sticky result); its last verdict line counts. Any
   fail result at this head holds the PR, whatever else passed (a sticky comment is edited in place,
   so order is not trusted). Otherwise a pass result, or an approval on that commit from a
   collaborator (author association OWNER, MEMBER or COLLABORATOR) other than the user, is the
   record. A self-reply, a quoted verdict, or any other account does not count. Without one the PR
   belongs to review_wait. A fail result stops holding the PR once it is edited to pass or deleted,
   or once a new push moves the head. More than 100 reviews or comments hold the PR back;
8. the head's check rollup is SUCCESS (no checks is not green), and no review thread is unresolved;
9. each of `required_bots` left an APPROVED or COMMENTED review on this head. A bot that was
   rate-limited or skipped left a comment, not a review;
10. the repository allows one of `merge_methods`, read from the repository in this round; the first
    allowed one is used.

A ready item carries `gh pr merge <N> -R <owner/name> --<method> --match-head-commit <head>`. The
round never adds `--admin` or `--auto` and never approves: it merges only what is ready now, and
arming auto-merge on a PR still in progress is the PR owner's call (`deliver-ticket` §6).
`merges` records each head in the ledger
before printing its command, so a refused or failed merge is never retried at that head, even when
the round stops before `verify` or `commit`; a second `merges` prints nothing for it. Kinds share the
ledger key shape, and an entry counts for its kind and every earlier kind in `KINDS`, so a PR this
round merged (`ready_to_merge`) is still picked up as `unreleased`.
