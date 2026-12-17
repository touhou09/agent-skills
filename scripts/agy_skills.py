#!/usr/bin/env python3
"""Link this checkout's skills into the skill folder Antigravity CLI (agy) reads: ~/.gemini/skills."""

import argparse
import os
import pathlib
import sys


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "skills"
DEFAULT_TARGET = pathlib.Path.home() / ".gemini" / "skills"


def skills_in(source, allow_empty=False):
    source = pathlib.Path(source).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"skill source is not a directory: {source}")
    skills = []
    for folder in sorted(source.iterdir(), key=lambda path: path.name):
        if folder.is_dir() and (folder / "SKILL.md").is_file():
            skills.append((folder.name, folder.resolve()))
    if not skills and not allow_empty:
        raise ValueError(f"no skill folders with SKILL.md found in: {source}")
    return skills


def default_exclude_file():
    config_dir = os.environ.get("AGENT_SKILLS_CONFIG_DIR") or "~/.config/agent-skills"
    return pathlib.Path(config_dir).expanduser() / "agy-exclude.txt"


def parse_exclude_values(values):
    excluded = set()
    for raw in values or ():
        for part in raw.split(","):
            name = part.strip()
            if name:
                excluded.add(name)
    return excluded


def read_exclude_file(path):
    excluded = set()
    for line in pathlib.Path(path).expanduser().read_text(encoding="utf-8").splitlines():
        name = line.split("#", 1)[0].strip()
        if name:
            excluded.add(name)
    return excluded


def load_excludes(values=None, exclude_file=None):
    excluded = parse_exclude_values(values)
    if exclude_file is not None:
        excluded.update(read_exclude_file(exclude_file))
    else:
        default_path = default_exclude_file()
        if default_path.is_file():
            excluded.update(read_exclude_file(default_path))
    return excluded


def inspect_links(skills, target, action, exclude=()):
    target = pathlib.Path(target).expanduser()
    excluded = set(exclude)
    plan = []
    conflicts = []
    for name, source in skills:
        entry = target / name
        if name in excluded:
            state = "excluded"
        elif entry.is_symlink():
            if entry.resolve(strict=False) == source:
                state = "already-linked" if action == "link" else "would-unlink"
            else:
                state = "conflict"
                conflicts.append(name)
        elif entry.exists():
            state = "conflict"
            conflicts.append(name)
        else:
            state = "would-link" if action == "link" else "missing"
        plan.append((name, source, entry, state))
    return plan, conflicts


def link(skills, target, dry_run=False, exclude=()):
    plan, conflicts = inspect_links(skills, target, "link", exclude)
    for name, _source, _entry, state in plan:
        print(f"{state} {name}")
    if conflicts:
        return 1
    if dry_run:
        return 0

    target = pathlib.Path(target).expanduser()
    created = []
    try:
        target.mkdir(parents=True, exist_ok=True)
        for _name, source, entry, state in plan:
            if state == "would-link":
                entry.symlink_to(source, target_is_directory=True)
                created.append(entry)
                print(f"linked {entry.name}")
            elif state == "already-linked":
                print(f"already-linked {entry.name}")
    except OSError as error:
        for entry in reversed(created):
            try:
                entry.unlink()
            except OSError:
                pass
        print(f"could not link skills: {error}", file=sys.stderr)
        return 1
    return 0


def unlink(skills, target, dry_run=False, source_root=None, exclude=()):
    # A conflict here is someone else's entry: leave it and still remove this checkout's links.
    plan, _conflicts = inspect_links(skills, target, "unlink", exclude)
    if source_root is None and skills:
        source_root = skills[0][1].parent
    elif source_root is not None:
        source_root = pathlib.Path(source_root).expanduser().resolve()
    current_names = {name for name, _source in skills}
    stale_links = []
    target = pathlib.Path(target).expanduser()
    if source_root is not None and target.is_dir():
        for entry in sorted(target.iterdir(), key=lambda path: path.name):
            if entry.name in current_names or not entry.is_symlink():
                continue
            try:
                resolved = entry.resolve(strict=False)
            except (OSError, RuntimeError):
                continue
            if resolved.parent != source_root or entry.name != resolved.name:
                continue
            # A deleted skill may leave ignored files (__pycache__) behind without its SKILL.md.
            if not resolved.exists() or resolved.is_dir():
                stale_links.append(entry)
    for name, _source, _entry, state in plan:
        print(f"{state} {name}")
    for entry in stale_links:
        print(f"would-unlink-stale {entry.name}")
    if dry_run:
        return 0

    for _name, _source, entry, state in plan:
        if state == "would-unlink":
            try:
                entry.unlink()
            except OSError as error:
                print(f"could not unlink {entry.name}: {error}", file=sys.stderr)
                return 1
            print(f"unlinked {entry.name}")
    for entry in stale_links:
        try:
            entry.unlink()
        except OSError as error:
            print(f"could not unlink stale link {entry.name}: {error}", file=sys.stderr)
            return 1
        print(f"unlinked stale {entry.name}")
    return 0


def status(skills, target, exclude=()):
    plan, conflicts = inspect_links(skills, target, "link", exclude)
    for name, _source, _entry, state in plan:
        display = "linked" if state == "already-linked" else "missing" if state == "would-link" else state
        print(f"{display} {name}")
    return 1 if conflicts else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("link", "unlink", "status"))
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="directory containing skill folders")
    parser.add_argument("--target", default=str(DEFAULT_TARGET), help="Antigravity CLI user skills directory")
    parser.add_argument("--dry-run", action="store_true", help="show changes without writing")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="SKILL",
        help="skip a skill name (repeatable or comma-separated)",
    )
    parser.add_argument(
        "--exclude-file",
        default=None,
        metavar="PATH",
        help="file listing skill names to skip, one per line (default: ~/.config/agent-skills/agy-exclude.txt if present)",
    )
    args = parser.parse_args(argv)

    try:
        skills = skills_in(args.source, allow_empty=args.action == "unlink")
        excluded = load_excludes(args.exclude, args.exclude_file)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1

    if args.action == "link":
        return link(skills, args.target, args.dry_run, excluded)
    if args.action == "unlink":
        return unlink(skills, args.target, args.dry_run, args.source, excluded)
    return status(skills, args.target, excluded)


if __name__ == "__main__":
    raise SystemExit(main())
