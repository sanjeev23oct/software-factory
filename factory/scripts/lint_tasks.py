#!/usr/bin/env python3
"""Check that a tasks.md is fit to be built by the maker-checker loop.

    lint_tasks.py path/to/tasks.md --skills-dir path/to/.claude/skills

Rules:
  1. Every task (a checkbox numbered N.M) names a skill: `→ run: `/skill``.
  2. Every named skill exists in the skills directory.
  3. Every section that has tasks ends in a gate with checker categories
     Cat 1, Cat 2 and Cat 3. Sections marked "outside the loop" and the Tests
     section are exempt.
  4. Every gate names the evidence file its checker writes.
  5. The file says, before its first section, that a maker builds and a
     separate checker verifies.
  6. A task names the skill that fits the files it touches. A skill says which
     files it builds with Claude Code's standard `paths:` field (globs).

Exits 1 and lists every violation, or prints OK.
"""

import argparse
import fnmatch
import os
import re
import sys
from pathlib import Path

TASK = re.compile(r"^- \[[ xX]\] (\d+\.\d+) (.*)$")
RUN = re.compile(r"run:\s*`/([\w-]+)`")
SECTION = re.compile(r"^## (.+)$")
EVIDENCE = re.compile(r"evidence/[\w.\-]+\.md")


PATH = re.compile(r"`([\w./-]*[\w-]+\.[A-Za-z]{1,5})`")


def front_matter(text):
    """The front matter's fields, as strings; a YAML list (`paths:` followed by `- glob` lines) is joined with commas."""
    if not text.startswith("---"):
        return {}
    meta, key = {}, None
    for line in text.split("---")[1].splitlines():
        item = re.match(r"^\s+-\s+(.+)$", line)
        if item and key:
            meta[key] = (meta[key] + ", " if meta[key] else "") + item.group(1).strip().strip("'\"")
            continue
        name, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            key = name.strip()
            meta[key] = value.strip()
    return meta


def load_skills(skills_dirs):
    """{name: {"description": ..., "applies_to": [globs]}} for every skill in the given folders.

    Which files a skill builds is Claude Code's standard `paths` field (globs; Claude Code also loads the skill
    when those files are worked on). Older skills said `applies_to`, which is still read."""
    skills = {}
    for folder in skills_dirs or []:
        for path in sorted(Path(folder).glob("*/SKILL.md")):
            meta = front_matter(path.read_text(errors="replace"))
            globs = meta.get("paths") or meta.get("applies_to", "")
            skills.setdefault(path.parent.name, {"description": meta.get("description", ""), "name": meta.get("name", ""),
                                                 "applies_to": [g.strip().strip("'\"") for g in globs.split(",") if g.strip()]})
    return skills


def parse(text):
    """Returns sections as dicts: title, tasks [(id, line)], blocks {id: the task and its sub-items}, gate text."""
    sections, current, in_gate, last = [], None, False, None
    for line in text.splitlines():
        heading = SECTION.match(line)
        if heading:
            current = {"title": heading.group(1).strip(), "tasks": [], "blocks": {}, "gate": ""}
            last = None
            sections.append(current)
            in_gate = False
        elif current is None:
            continue
        elif re.match(r"^#{3,4} .*Gate", line):
            in_gate = True
        elif re.match(r"^#{3,4} ", line):
            in_gate = False
        elif in_gate:
            current["gate"] += line + "\n"
        else:
            task = TASK.match(line)
            if task:
                current["tasks"].append((task.group(1), line))
                last = task.group(1)
                current["blocks"][last] = line
            elif last and line.startswith((" ", "\t")):
                current["blocks"][last] += "\n" + line
    return [s for s in sections if s["tasks"]]


def lint(text, skills_dirs):
    errors, skills = [], load_skills(skills_dirs)
    preamble = text.split("\n## ", 1)[0].lower()
    if "maker" not in preamble or "checker" not in preamble:
        errors.append("the file does not say, before its first section, that a maker builds and a separate checker verifies")
    owners = lambda path: [name for name, meta in skills.items() if any(fnmatch.fnmatch(path, g) for g in meta["applies_to"])]
    for section in parse(text):
        where = 'section "{}"'.format(section["title"][:50])
        for task_id, line in section["tasks"]:
            skill = RUN.search(line)
            if not skill:
                errors.append("task {} names no skill (expected: → run: `/skill`)".format(task_id))
            elif skills_dirs and skill.group(1) not in skills:
                errors.append("task {} names skill /{} which does not exist".format(task_id, skill.group(1)))
            elif skills[skill.group(1)]["applies_to"] if skills_dirs else False:
                # The task touches a file that another skill is for.
                for path in sorted(set(PATH.findall(section["blocks"].get(task_id, line)))):
                    fits = owners(path)
                    if fits and skill.group(1) not in fits:
                        errors.append("task {} names /{} but touches `{}`, which /{} is for".format(task_id, skill.group(1), path, fits[0]))
        gate = section["gate"]
        # A section built by hand, or one that is itself the tests, has no gate of its own.
        if re.search(r"outside the loop|\bTests\b", section["title"]):
            continue
        if not gate.strip():
            errors.append("{} has tasks but no gate".format(where))
            continue
        for category in ("Cat 1", "Cat 2", "Cat 3"):
            if category not in gate:
                errors.append("{}: gate has no checker for {}".format(where, category))
        if not EVIDENCE.search(gate):
            errors.append("{}: gate names no evidence file".format(where))
    return errors


NO_SKILL = ("no skill builds some of this work, so it can't be planned yet. Write the project's skills from its "
            "code first: /factory-skills in Claude Code (or `itb-sdlc-factory skills`), merge them, then run again")


def skill_gaps(text):
    """Work the plan could not give a skill: lines under "Needs clarification" that say no skill fits."""
    part = re.split(r"^## Needs clarification\s*$", text, flags=re.M | re.I)
    if len(part) < 2:
        return []
    section = re.split(r"^## ", part[1], flags=re.M)[0]
    return [line.strip("-* ").strip() for line in section.splitlines() if re.search(r"skill", line, re.I) and line.strip()]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("tasks")
    p.add_argument("--skills-dir", action="append", help="may be given more than once")
    args = p.parse_args()
    # A shared skill library (ai-assets, in the local sandbox) counts as well, after the folders given.
    shared = [d for d in os.environ.get("FACTORY_EXTRA_SKILLS", "").split(os.pathsep) if d]
    text = Path(args.tasks).read_text()
    missing = skill_gaps(text)
    if missing:
        print("Stopped: " + NO_SKILL + ".\n" + "\n".join("- " + m for m in missing), file=sys.stderr)
        sys.exit(2)
    errors = lint(text, (args.skills_dir or []) + shared if args.skills_dir else None)
    if errors:
        sys.exit("\n".join("- " + e for e in errors))
    print("OK")


if __name__ == "__main__":
    main()
