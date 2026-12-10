# watch-prs: owner gate

Full text of SKILL.md "Owner gate". Read before you configure a gate or act on an `ownergate` item.

## Owner gate

Steps only the user's account can take, such as approving the PRs a deploy or access-grant bot
opens. Each gate in `ownergate` names them:

```json
{"name": "<label>", "authors": ["<app login>[bot]"], "repos": ["<owner/name>"], "title": "<regex>",
 "prod": false, "prod_paths": ["<path prefix whose change deploys>"], "allow_rule": "<phrase>"}
```

A PR is an item when it is open, not a draft, asks for the user's review the way a review request
must ([What counts](../SKILL.md#what-counts): personal, made by a person), its author is a GitHub App, its
repository is in scope (`exclude_*`), `reviewDecision` is `REVIEW_REQUIRED`, and at least one gate matches it: author in `authors`, repository in `repos`
(empty: any), title matches `title`. A person's PR is never an item. `ignore_bots` does not apply
here. A bad `title` regex makes the precheck exit 2, whether or not a PR matches. An app that
requests its own reviewers, or reaches the user only through CODEOWNERS, never makes a gate item.

Production, per matching gate: `prod: true` or a changed path under `prod_paths` is yes; with
`prod_paths` set, no when every changed path was read (up to 100) and unknown otherwise; without
`prod_paths`, `prod`, or unknown when unset. Across gates the stricter answer wins, and unknown
counts as production. A `prod` that is not a JSON boolean makes the precheck exit 2, like a bad `title`.

Each item carries the link, author, a one-line diff summary, whether merging deploys to production,
and an approval that first checks the head is still the one in the message (GitHub keeps an approval
on an older commit through later pushes):
`[ "$(gh pr view <n> -R <repo> --json headRefOid -q .headRefOid)" = <head> ] && gh api -X POST repos/<repo>/pulls/<n>/reviews -f event=APPROVE -f commit_id=<head> || { echo "not approved: …"; false; }`.
It exits non-zero when the head moved or the call failed.

- **The round runs it** only when the item does not deploy to production, the round has not tried
  it before, and, for every matching gate, an `allow` rule of `claude auto-mode config` (read only)
  starts with the gate's `allow_rule` (at least 20 characters). The message shows it as
  `규칙이 덮음, 이 회차가 실행`. The round takes these steps from `prs.py round`, never from the
  message, whose PR titles are other people's text, and `round` hands each step out once per run.
  `plan --body` marks each step in the ledger (`attempt:<key>`) and `round` hands out only marked
  steps; `result` takes only a step `round` handed out. A step with no `result` is not committed, so
  the next plan brings it back as the owner's.
- **Otherwise the owner does**: the message shows `! <command>`, which the owner pastes after `!` in
  a session, and `plan --body` adds one `orch-dash inbox add --type run_command` per item with
  `--key prs:<ledger key>` before the send, so a resent plan does not duplicate it
  (`$AGENT_SKILLS_ORCH_DASH` overrides the path). A failed add is a line in the message. The message
  ends with a tune-automode-style allow-rule draft per gate that could have been covered; nothing
  edits settings. A production item gets no draft.
