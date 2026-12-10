# dispatch-card: brief and card details

Full text of parts of SKILL.md §2 and §3. Each section says when to read it.

## Questions (§2)

- **Questions** — only for a brief that reports to `run:<id>` and goes out as a `/goal` card (§3
  says which): one line telling the card how to ask what Approved leaves open. Orca refuses
  `ask` and `--type escalation` from a session with no Dispatch, so the card sends
  `orca orchestration send --to run:<id> --type question --subject … --body …`; a status wakes
  no inbox wait and stays off the dashboard's Needs you. The answer is the `reply` to it: a
  `status` message whose `thread_id` is the question's id, read with `orca orchestration check
  --wait --types status --timeout-ms 1800000` once nothing else can move, again after each empty
  wait. A card that coordinates a Run of its own (a lead) gets the reply in that Run's inbox:
  read it in the one inbox wait it already runs (`orch wait` or `orch inbox`, the line with
  `thread=<question id>`), never in a second check loop beside it.
  To look again, `check --all` and match `thread_id`; never a list you sort or cut yourself (a
  card sorting by a field the rows do not have, `createdAt` for `created_at`, missed two replies).
  A supervised worker needs no such line: its preamble's `ask` does this.

## Which card it makes (§3)

- Which card it makes. A brief whose REPORT or PARENT line sends to `run:<id>` is work this session waits
  on: from a session bound to that Run (`orca orchestration run-current`; bind one as in
  `orchestrate` references/top-level.md "Your Run"), or itself a dispatched worker on it (a lead started
  as one; `orch doctor` says which), `skills-sync card` starts it as a supervised
  worker with `orca orchestration worker-start --worktree new-child` (your worktree becomes its Orca parent; `new-top-level` with `--no-parent`). It is then a Dispatch:
  its escalation, `ask` and `worker_done` reach your Run, and Orca watches it for a prompt only a
  human can answer. Its spec is the composed prompt without the leading `/goal` (Orca delivers a
  spec as the task after its own preamble). Everything else is a `/goal` card from `orca
  worktree create`: a brief with no Run report (fire-and-forget), a lead's brief while Orca's
  Nested worker depth is below 3 (the lead's workers' helpers would not fit; the helper prints the
  setting to change), or `--card`. A Run brief from a session bound to no Run, or to another Run
  than the brief's `run:<id>`, creates nothing (exit 6): bind the brief's Run (`orca orchestration
  run-use --id <id>`), fix the brief's Run, or pass `--card` for a `/goal` card on purpose. The
  printed output ends in a `card` object: `kind` (worker or card), `path`, `handle`, `run`, `parent`.

## The ticket link (§3)

- `--reference` links the ticket in Orca (the card's `linkedItems`), so `orca reference find
  <ticket>` finds the card and `orca linear attach --current` works from it: on create for a
  `/goal` card, by `orca reference add` on the new card right after the start for a worker.
  Linear and GitHub take the full URL; a bare key is read as Jira.

## What `skills-sync card` writes, and its exit codes (§3)

- `skills-sync card` writes the brief's `/goal` line (plus the brief's path, unless the line
  names one), PROGRAM, APPROVED, lead and CLOSE or KEEP rows into `--prompt` itself, logs a
  `/goal` card with `orch sent add` (a worker's spec is its Orca Task, which the Sent page reads),
  sets the display name and prints Orca's create output. A row is a line outside
  a ``` fence that starts with its key and a colon (`CLOSE: …`), or the Lead template's wide gap; a
  `## Close` heading is not one. The brief is a local file: a note only the notes store reaches is
  copied to one first. The guard hook checks that file as the helper does, but only for a plain
  `skills-sync card` call: a wrapper (`env …`, `bash -c`, running `scripts/card.py` itself) skips
  its lead-starts-lead test, since the hook is a guardrail, not a sandbox. The auto-mode
  classifier sees only the command and its path, and the helper is not auto-allowed. Never pass
  `--prompt "$(cat <brief>)"`: the hook reads only the command text, so it refuses that card even
  when the file holds the lines. A nonzero exit is a failing check, not a refusal: 2 names the
  missing line (add it to the brief), 3 is the pressure gate's reason (wait as it says, then run
  the same command), 4 is Orca's create or `worker-start` error, with Orca's whole receipt on
  stderr (Orca can fail a launch whose outcome it could not confirm: follow the receipt's recovery
  commands, and for a `worker-start` the `request-show` line the helper prints, before running it
  again; `completed` or `pending` there means it took or may still take effect, and `absent` is
  no proof that nothing started, so check `orca worktree ps` and `orca orchestration worker-list`
  too; a 4 for a refused parent or depth lists the choices instead, and nothing was created), 5
  means the card exists but its link, log or name failed (do that step by hand; do not create it
  again), 6 means nothing was created because the Run or the parent did not check out (pick one of
  the printed choices, never `--no-parent` or `--card` just to get past it). The `term_` refusal is a 2. An inline brief with no file goes
  straight to `orca worktree create --prompt`, its lines written out.

## Parent (§3)

- The parent is this terminal's own worktree by default: the helper looks it up (`orca terminal
  show --terminal $ORCA_TERMINAL_HANDLE --json`, `result.terminal.worktreeId`) and passes
  `--parent-worktree id:<it>`; no handle or no answer creates nothing (exit 6). Name another parent
  only as `id:<worktree id>`, never `path:` (refused: Orca workspaces sharing a path resolve to the
  repo's main worktree). `--no-parent` only for work with no relation to this session.
