# reap-resources: scheduled run and reap-hard

Full text of SKILL.md "Scheduled run" and "Hard pass: reap-hard".

## Scheduled run

```bash
python3 "$R" precheck    # janitor kinds + user-folder, program, state-file, branch, worktree (directory gone; these five once a day); writes <state>/janitor-plan.json; exit 0 when there are targets, unless they are exactly what the last reap failed on, less than a day ago, or the same set was planned reap.plan_repeat times with no reap since (retried once a day)
python3 "$R" precheck --load    # the same, but exit 1 at once unless the 5-minute load is at the limit
# Either precheck also sends one status message to reap.inbox_to listing the 사람 결정 cards and their reasons, when that set
# changed, at most once a day (<state>/card-asks-last.json); never an empty set; a failed send is tried next round, with Orca's reason on stderr; the exit code is not affected.
# It also closes the idle terminal a finished janitor round left (kind janitor-session); `scan --kinds janitor-session` only lists it.
python3 "$R" schedule [--load]    # prints the `orca automations create` command; nothing is created without --write
```

`schedule` builds an existing-workspace automation on `17 */3 * * *` (every 3 hours) whose precheck is
`python3 <absolute reap.py> precheck` (its cwd is the repo's main checkout, so paths are absolute)
with `--precheck-timeout 300`: Orca's default 60 seconds is shorter than a precheck that reads `gh` and git for dozens of cards.
`schedule --load` builds the second job, `agent-skills janitor load`, on `27,57 * * * *` with `precheck --load` and the
same prompt: a loaded machine is when finished cards cost the most. Its precheck reads only the load average and goes on
to the full precheck when the 5-minute load is at `reap.load_limit` (default the CPU count), the periodic job is
registered and on (removed, or an unreadable automation list, counts as off), and no precheck of either job ran within
`reap.load_cooldown_minutes` (default 60). The cooldown holds back only the load job; the periodic one runs on its
schedule. It needs no pressure-watch LaunchAgent: Orca runs it.
`skills-sync setup` lists the two as `janitor` and `janitor-load`, `enable` brings a job whose trigger, precheck or
timeout differs back to these values, and `disable janitor` turns both off (`enable janitor` on a janitor that was off
turns a registered load job back on too).
Every command it builds starts with `python3`, with `--state`/`--ledger` after the subcommand when
those are off the default: a scheduled session can refuse a leading `env` or `VAR=` assignment.
Its prompt has the agent run `reap --plan <state>/janitor-plan.json` once, close the chrome-window
targets it can, and report what went, what was skipped and what stayed. To change the prompt of an
automation that exists, `orca automations edit <id> --prompt "<text>"`.
Run `schedule` from the checkout that loads the skills, never a card's worktree: the command keeps
that path. The run's model is whatever Claude Code settings its `--workspace` checkout has; without
`--workspace`, `schedule` also prints how to make a dedicated runner worktree for that
([docs/automation.md](../../../docs/automation.md)). The janitor never lists the worktree an Orca
automation runs in (`orca automations list`); when that list is unreadable, scan says so in a note and keeps every Orca worktree that round.
`orca automations run` skips the precheck, so test it by running it directly, with
`--state` pointing at a scratch folder (it still sends its notice and closes a finished round's terminal; `--kinds`
narrows that): a `reap` records what it failed on, and the next
scheduled precheck would skip that set for a day. A run marked completed is not a cleanup: judge it
by the reap output in its report.

- Before turning the automation on, auto mode must allow the `reap --plan` command (draft the rule
  with `tune-automode`). A scheduled prompt is not the owner's chat instruction, so a rule that
  needs one does not cover it.
  A rule text older than the `branch` and `worktree` kinds refuses a plan that holds them, and with it the whole
  `reap`: bring it up to date with `scripts/setup.py --replace-drifted 'Scheduled janitor round'`
  ([docs/new-pc.md](../../../docs/new-pc.md)).
- A refused `reap` is not worked around with another command. The run sends the refused command,
  one line, to `reap.inbox_to` and puts it first in its report. `inbox_to` is an Orca address; a
  run address (`run:<id>`) outlives a terminal restart, a terminal handle does not. Unset, only the
  report line and the precheck's stdout carry it.
- The precheck counts how often it planned the same set. After `reap.plan_repeat` (default 2)
  rounds with no `reap`, it stops waking the model for that set, retries it once a day, and sends
  one message to `reap.inbox_to` with the command to run by hand; a failed send is tried again on
  the next round. A `reap` or a different set starts the count over.

- Orca takes mail only from a terminal, and a precheck has none (`no_active_sender_terminal`). So the precheck opens a
  terminal of its own in its workspace, sends as that terminal, and closes it. It never sends as another pane, nor
  without a name: Orca could then pick the owner's terminal in that checkout as the sender.
- Every round leaves its Claude session at the prompt in the `--workspace` checkout, where the owner works too. The next
  full precheck closes it (SKILL.md, `janitor-session`). It is no target of the plan: a round woken only to close the
  last one would leave its own session, every time.

A precheck prints what it could not read (`gh`, `orca`) and the alerts to stderr.
`worker-list` without `--run` sees only the bound Run from a run-bound terminal,
so a scan there can see fewer workers than the automation does. What keeps a card from removal is
[references/cards.md](../references/cards.md); `orca-worker` reports a reclaimable worker terminal. The kinds `card`
replaced, `orca-worktree` and `done-card`, are gone: `--kinds` or a saved plan naming them is refused. `card` and reap-hard
are sweeps for cards that neither closed themselves nor were closed by the session that started them
(`end-session` §8, "Who closes a finished card"). Which device fits which job:
[docs/automation.md](../../../docs/automation.md).

## Hard pass: reap-hard

The janitor only sees what was registered and waits on a model and on the card's own session to close.
`bin/reap-hard` is the last sweep: fixed rules, no model, every Orca card under
`~/orca/workspaces` whatever made it, run by a LaunchAgent every 15 minutes.

```bash
bin/reap-hard run --dry-run      # decide and log, touch nothing
bin/reap-hard run                # what the LaunchAgent runs
bin/reap-hard install            # from the main checkout; `status`, `uninstall`, `last`
```

- It reads `~/.config/agent-skills/reap-protect.txt` first (`port`, `pid`, `path`, `project` lines) and does nothing
  without it. List the lead and orchestrator worktrees and the always-on ports there.
- Card: its own PR merged or closed and carrying the worktree's HEAD, clean, terminals silent and transcripts quiet
  for `idle_minutes` (30), no process a person started, no live lead or orchestrator session in it → terminals closed, ignored files to the trash,
  `orca worktree rm`. Stack: every compose working directory gone → `docker compose down` (never `-v`). An orphaned
  dev server whose card is gone → SIGTERM to that pid. A `tailscale serve` entry in the preview ranges with no
  listener two passes running → off.
- Each action is a line in `<state>/reap-hard.jsonl`; `orch brief` shows the last pass and flags one that stopped.
- The rules and settings: [docs/reap-hard.md](../../../docs/reap-hard.md).

No cleanup path (orphan, pressure, gui-app, reap-hard) ever stops a process a person started: walking up from it,
a login shell (or a shell under tmux, screen, sshd) comes before any Claude session. An orphan whose tree holds such a
process is kept whole.
