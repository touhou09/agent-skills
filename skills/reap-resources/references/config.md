# reap-resources: config

Full text of SKILL.md "Config".

## Config

`~/.claude/agent-skills.json`, all optional, changed through `skills-config` (the agent emits, the user applies).
Paths of a particular project's test cache stay here, not in this repo:

```json
{"reap": {"hours": 6, "orphan_paths": ["/private/tmp/<project>-uv-cache"], "evidence_roots": ["/tmp"], "user_folder_days": 7, "user_folder_screenshot_days": 1,
          "program_days": 7, "state_days": 7, "log_max_kb": 512,
          "inbox_to": "run:<id>", "plan_repeat": 2, "idle_minutes": 30, "load_cooldown_minutes": 60,
          "user_folders": [], "preview_ports": [4500, 4599], "alert": {"orphan_procs": 5,
                    "dangling_volumes": 50, "stale_branches": 30, "stale_worktrees": 10},
          "pressure": {"interval": 180, "load_per_cpu": [1.3, 2.0], "load_idle_pct": 10, "mem_free_pct": [20, 10],
                       "vm_pressure": [2, 4], "swapout_pps": [300, 1500], "swap_gb": [16, null],
                       "swap_growth_gb_h": [2, null], "disk_free_gb": [50, 20], "docker_mem_pct": [70, 90],
                       "docker_cpu_pct": [50, null], "idle_window_seconds": 2, "sample_fresh_minutes": 7, "always_on": [],
                       "notify_to": "run:<id>", "rescan_minutes": 10, "renotify_minutes": 30, "gate_fresh_minutes": 15,
                       "queue_minutes": 15}}}
```

Alerts count everything the scan saw, kept items included: orphan processes, dangling volumes, and branch and worktree
targets. A total at or above its limit prints under `## 경보` and in `alerts`.
