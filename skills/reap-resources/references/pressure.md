# reap-resources: pressure

Full text of SKILL.md "Pressure: before the machine slows down". Read before you install, tune or act on a pressure round, and when the pressure gate denies a command.

## Pressure: before the machine slows down

`scripts/pressure.py` watches the machine without a model and reaps what is safe before anyone notices.
A round whose level turns warn or danger also starts `orch patrol --if-due` detached, which ties the top consumers
to the state of the card behind each (its `L` rule); reap-hard starts it every other pass. Patrol verdicts only keep.

```bash
P="${CLAUDE_SKILL_DIR}/scripts/pressure.py"
python3 "$P" check                     # measure only; exit 0 ok, 1 warn, 2 danger
python3 "$P" queue                     # heavy starts the hook held at danger: waiting, retrying, done, failed, gave_up
python3 "$P" round --dry-run --set load_per_cpu=0.5,1   # what a round would reap and send, with lowered thresholds
python3 "$P" round                     # one round, what the LaunchAgent runs
python3 "$P" install | uninstall | status   # macOS LaunchAgent, every `interval` seconds, from the main checkout
```

`uninstall` leaves `<state>/pressure-disabled` so `skills-sync setup apply` keeps the job off; `install` removes it,
and `status` shows it.

Each metric has a `[warn, danger]` pair under `reap.pressure`; a danger of `null` is warn only:
`load_per_cpu` (5-minute load / logical CPUs; danger only while CPU idle is at or below `load_idle_pct`, or
unknown), `mem_free_pct` (`kern.memorystatus_level`, at or below), `vm_pressure` (the kernel's
own level, 2 warn, 4 critical), `swapout_pps` (pages swapped out per second between rounds), `swap_gb` (in use, warn
only), `swap_growth_gb_h` (net growth over 30-60 minutes, warn only, with one leak note per `renotify_minutes`),
`disk_free_gb` (the volume holding `$HOME`, at or below), `docker_mem_pct` (all containers' memory / the Docker VM's),
`docker_cpu_pct` (all containers' CPU / the Docker VM's CPUs, warn only: host CPU idle already holds the VM's vCPUs).
`containers` (running; a Kubernetes pod counts once, its pause container included, and `kube-system` not at all; the
compose projects, container names or namespaces in `always_on` are left out and shown apart) is shown, never judged:
a count of mostly idle containers is no load, and its key still loads from an older config. A metric the
OS does not offer is left out. The level is the worst metric's.

One rule, one input: `round` samples the rates (swapout, CPU idle, Docker memory and CPU, swap growth) from counters
it keeps between rounds and saves them before it sweeps; `check`, the hook and `round` judge the metrics read now plus
that sample while it is younger than `sample_fresh_minutes` (7). An older sample is left out and shown as such. CPU
idle is read again where `check`, the hook and `queue wait` judge, over `idle_window_seconds` (2), and replaces the
round's: under the load it measures, the round runs late and its sample expires. `round` reads it on the spot only
when it has no rate (first round, or one run late).

- **warn**: `reap.py scan --kinds <safe_kinds>` then `reap --plan`, so only what reap itself lists goes. Default
  `safe_kinds`: `orphan`, `compose-stack`, `gui-app`, `orca-worker` (a kind this reap.py does not know is dropped,
  with a note). A target inside an Orca card with a live terminal, or one `orch patrol` judged working, waiting or a
  Run worker within the hour, is spared; when Orca or the process cwds cannot be read, the round reaps nothing.
  When something went, one `status` line to `notify_to` (else `reap.inbox_to`): what and why. A machine that stays at
  warn is swept again only after `rescan_minutes` (10).
- **danger**: the same sweep. With nothing reaped (none listed, or reap skipped or failed them all), the top consumers (reap's `load` classes, compose projects with
  their CPU and memory, each with the Orca card it lies in) go out as one `status` message (an `escalation` needs an
  active dispatch, which the LaunchAgent has none of), then the round stops. Nothing
  is stopped or killed, whoever owns it. Sent again only on entering danger or after `renotify_minutes` (30). A send
  that fails (the LaunchAgent has no Orca sender terminal) is not retried each round: the danger goes to the orchestrate
  dashboard's Needs-you list (`inbox-external.jsonl`, key `pressure:danger`) and is resolved there once the level
  leaves danger. A round run within half an `interval` of the last one keeps that round's sample.
- Never: `compose down -v`, `docker system prune`, volume or image removal, a kill by pattern, anything of a card or
  lead that is still working (reap's own rules keep those).

Every round that saves also appends one point (level, the charted metrics, the held-queue count) to
`<state>/pressure-history.jsonl`, which keeps the last 24 hours. `pressure.py history [--hours H]` prints those points
with the last round, the thresholds and the queue as JSON, reading files only; the orchestrate dashboard's Overview
draws its PC load panel from it.

`hooks/pressure_gate.py` (PreToolUse, Bash) denies `orch heavy`, `docker compose … up` and `orca worktree create`
while the level is danger, and at warn until a round ran its scan in the last `gate_fresh_minutes` (15; a failed scan
counts, so warn never holds for good). At danger the deny puts the command in a queue
(`<state>/pressure-queue.json`, one entry per session and command, a repeat deny counting the same entry) with a
deadline `queue_minutes` (15) away, and on the dashboard's Needs-you list (key `pressure:queue:<id>`, its copy button
`pressure.py queue`, never the held command). The deny names the wait: `round` first unless one is fresh, then
`Monitor` on `queue wait <id>`, which exits 0 once the hook would let that command through, so the session runs the
same command again, and 3 when it must not run (deadline passed, recorded as given up; or already retried). The queue
never runs a command itself: the retry is the asking session's own tool call, through the same hooks and permission
checks, and another session's run of the same text is not that entry's retry. The same script as PostToolUse and
PostToolUseFailure records the retry's outcome: done takes the row off the dashboard, a failure (`Exit code N`)
stays on it, and the same session's later success closes a failed or given-up entry too. A retry is marked before
other hooks and the permission check decide, so one that gets no outcome fails after one more window. A command run
with `run_in_background` gets its PostToolUse when it starts, so its entry reads done before the command ends. A round
ends overdue entries. `python3 "$P" queue` lists entries for a week. A queue that cannot be written (lock held past
3 seconds, unwritable state) still denies, with the old wait on `check`. Danger from disk alone asks for space to be
freed instead of a wait, and queues nothing. Each simple command of the line is read on its own (quotes, `sudo`, `env`, `bash -c` included).
The same hook holds two more things at any level. A line that runs a whole test suite (`tests.sh`, a `for` loop over
five or more test files, `npm test`, a bare `bun test`, `pytest`, `jest` or `vitest`, `go test ./...`), an E2E (`playwright test`,
`cypress run`, an `e2e` script) or a headless Chrome outside `orch heavy` is denied with the same line wrapped in
`orch heavy - -- bash -c '…'`, so the two machine-wide slots cap what already-running cards run, not only what
starts. A new card (`orca worktree create`, a worker into a new worktree) is denied while Orca
shows `active_turns_per_cpu` (0.5, 9 on 18 CPUs; null is off) agent turns per CPU in progress (a `working` agent
in a card silent for two minutes ended its turn without a Stop hook and is not counted); the deny names
`Monitor` on `python3 "$P" turns --wait 15`, which exits 0 once under the cap and 3 after the wait.
`AGENT_SKILLS_PRESSURE_GATE=0` (environment, or before the heavy command when the user said to go ahead) turns it
off. The gate assumes the LaunchAgent is installed: without it, a machine that sits at warn costs every heavy start
a deny and a manual `round`.

Defaults and the measurements behind them: [docs/pressure.md](../../../docs/pressure.md).
