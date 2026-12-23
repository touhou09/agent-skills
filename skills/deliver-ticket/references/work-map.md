# Work map

A work map tells a code worker where to open for a common change, the rules the code does not show, the places that change together, and where tests go. `map-features` is a product map for readers; the verification map tells an agent how to drive the app; the work map tells a code worker where to work.

It lives in the target repository under `docs/work-map/`: a `README.md` index and one file per area. There is no setting. A ticket without a map still works: the design step finds the places itself with `scripts/show.py` and `grep`.

## Use it

- Read the index, then only the area files that match the ticket. Do not read them all.
- The map is a guide and the code is the source of truth. Open each place before you change it. When the map and the code disagree, trust the code and fix the map line in the same change.
- Check it: `python3 <deliver-ticket>/scripts/check_map.py <repo> docs/work-map/*.md`. Every `path` and `path::symbol` with a `/` must exist, and an area file stays under 6,000 characters because a worker reads it on every step.

## Index template (`docs/work-map/README.md`)

```markdown
# Work map

A guide; the code is the source of truth. Open the place before you change it. If the code differs, trust the code and fix this line.
Read only the area files that match the ticket.

| Area | What a user does | File |
|---|---|---|
| <area> | <one sentence> | [<area>.md](<area>.md) |
```

## Area template (`docs/work-map/<area>.md`)

```markdown
# <Area name>

<One sentence on the result a user sees.> Path: <start → … → end, one line>

## Change → open
| Change | Open |
|---|---|
| <common change> | `<path>::<symbol>` → `<path>::<symbol>` |

## Rules
<Only rules you cannot learn by reading one place in the code. Leave out what the code shows.>
- <rule>. Why: <what breaks>. Test: `<path>::<test name>` or "none"

## Change together
- <same value or contract>: `<path>::<symbol>`, `<path>::<symbol>`. Match test: `<path>` or "none"

## Where tests go
- <when you check X>: `<path>::<test class>` (<existing pattern>). `<command that runs only that file>`
- On screen: <feature file of the verify skill>
```
