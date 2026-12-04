"""The feature documents: how large each one is, where its weight is and which of its tasks
are open. Read from the tracked files of the worktree a command runs in, so a change shows
before it merges. Nothing is fetched and no file is changed.

    docs(repository, host, out, as_json, tasks)   print the documents, or their open tasks; 0
    report(repository)                            each document's facts, largest first
    open_tasks(repository)                        the open tasks, by document, in its order,
                                                  and how many documents were read
    brief_line(repository)                        what the session brief says of the documents
                                                  over the project's limit, or None

A document is Markdown: a section starts at a `##` heading, a task is a task-list item
(`- [ ]` open, `- [x]` done; `*`, `+` and numbered items too), and fenced code is neither.
Tasks kept another way, such as rows of a table, are not counted.
"""

import json
import os
import re
from pathlib import PurePosixPath

from .. import names
from .. import repository as repositories
from ..atoms import git, patterns
from .board import table

FEATURE = "feature-docs"
KB = 1000
LONG_LINE = 2 * KB  # a search prints a whole line: one this long fills its result
TASK_TEXT = 140  # the characters of a task the list of open tasks prints
BRIEF_NAMED = 3
FENCE = re.compile(rb" {0,3}(`{3,}|~{3,})")
SECTION = re.compile(rb"##[ \t]+(.*)")
ITEM = re.compile(rb"[ \t]*(?:[-*+]|[0-9]+[.)])[ \t]+\[([ xX])\][ \t]+(.*)")


def tracked(repository):
    """The tracked files the project's feature-document patterns match, in path order."""
    globs = repository.project.feature_docs
    if not globs:
        return []
    listed = git.paths(repository.git.out(repository.top, "ls-files", "-z"))
    return sorted(file for file in listed if patterns.any_match(file, globs))


def shown(text):
    return text.decode("utf-8", "replace").strip()


def cut(text):
    return text if len(text) <= TASK_TEXT else text[: TASK_TEXT - 1].rstrip() + "…"


def measured(file, data):
    """A document's facts and its open tasks, from its bytes."""
    sections, current, fence = [], None, None
    lines = long_lines = done = 0
    tasks = []
    start = 0
    while start < len(data):
        end = data.find(b"\n", start)
        end = len(data) if end < 0 else end + 1
        line = data[start:end].rstrip(b"\r\n")
        size, start = end - start, end
        lines += 1
        if len(line) > LONG_LINE:
            long_lines += 1
        fenced = FENCE.match(line)
        if fenced:
            mark = fenced.group(1)[:1]
            fence = mark if fence is None else None if fence == mark else fence
        elif fence is None:
            heading, item = SECTION.fullmatch(line), ITEM.fullmatch(line)
            if heading:
                current = {"name": shown(heading.group(1)).rstrip("#").rstrip(), "bytes": 0}
                sections.append(current)
            elif item and item.group(1) == b" ":
                text = shown(item.group(2))
                tasks.append({"file": file, "line": lines, "text": cut(text), "characters": len(text)})
            elif item:
                done += 1
        if current is not None:
            current["bytes"] += size
    largest = max(sections, key=lambda section: section["bytes"]) if sections else None
    if largest is not None:
        largest = dict(largest, share=round(largest["bytes"] / len(data), 2))
    row = {
        "file": file,
        "name": PurePosixPath(file).stem,
        "bytes": len(data),
        "lines": lines,
        "longLines": long_lines,
        "largestSection": largest,
        "openTasks": len(tasks),
        "doneTasks": done,
    }
    return row, tasks


def read(repository):
    """(facts, open tasks) of each document whose file can be read, in path order."""
    found = []
    for file in tracked(repository):
        try:
            with open(os.path.join(repository.top, file), "rb") as document:
                data = document.read()
        except OSError:
            continue  # tracked, and gone from this worktree
        found.append(measured(file, data))
    return found


def over(size, limit):
    return limit is not None and size > limit * KB


def report(repository):
    limit = repository.project.feature_docs_limit_kb
    rows = [dict(row, overLimit=over(row["bytes"], limit)) for row, _ in read(repository)]
    rows.sort(key=lambda row: (-row["bytes"], row["file"]))
    totals = {
        "documents": len(rows),
        "bytes": sum(row["bytes"] for row in rows),
        "openTasks": sum(row["openTasks"] for row in rows),
        "overLimit": sum(1 for row in rows if row["overLimit"]),
    }
    return {"limitKb": limit, "documents": rows, "totals": totals}


def open_tasks(repository):
    found = read(repository)
    tasks = [task for _, listed in found for task in listed]
    return {"openTasks": tasks, "totals": {"openTasks": len(tasks), "documents": sum(1 for _, listed in found if listed)}}, len(found)


def kilobytes(size):
    """A size as a person reads it: one decimal under 10 KB, whole above."""
    return "%.1f" % (size / KB) if size < 9950 else "%d" % round(size / KB)


def counted(number, one, many=None):
    return "%d %s" % (number, one if number == 1 else many or one + "s")


def markdown(project, result):
    lines = ["# Feature documents of %s" % project.name, ""]
    rows, totals, limit = result["documents"], result["totals"], result["limitKb"]
    if not rows:
        return "\n".join(lines + ["No tracked file matches feature_docs (%s)." % ", ".join(project.feature_docs)])
    summary = "%s, %s KB, %s." % (
        counted(totals["documents"], "document"),
        kilobytes(totals["bytes"]),
        counted(totals["openTasks"], "open task"),
    )
    if limit is not None:
        summary += " %d over the limit of %d KB." % (totals["overLimit"], limit)
    head = ["Document", "KB"] + (["Over the limit"] if limit is not None else [])
    head += ["Largest section", "Open tasks", "Done tasks", "Lines over %d KB" % (LONG_LINE // KB)]
    cells = []
    for row in rows:
        largest = row["largestSection"]
        cells.append(
            [row["file"], kilobytes(row["bytes"])]
            + ([("yes" if row["overLimit"] else "no")] if limit is not None else [])
            + [
                "%s (%d%%)" % (largest["name"], round(largest["share"] * 100)) if largest else "",
                row["openTasks"],
                row["doneTasks"],
                row["longLines"],
            ]
        )
    return "\n".join(lines + [summary, ""] + table(head, cells))


def tasks_markdown(project, result, documents):
    lines = ["# Open tasks of %s" % project.name, ""]
    totals = result["totals"]
    if not result["openTasks"]:
        return "\n".join(lines + ["No open task in %s." % counted(documents, "document")])
    lines.append("%s in %s." % (counted(totals["openTasks"], "open task"), counted(totals["documents"], "document")))
    file = None
    for task in result["openTasks"]:
        if task["file"] != file:
            file = task["file"]
            lines += ["", "## %s" % file, ""]
        lines.append("- line %d: %s" % (task["line"], task["text"]))
    return "\n".join(lines)


def docs(repository, host, out, as_json=False, tasks=False):
    project = repository.project
    if not project.feature_docs:
        raise repositories.Refusal(
            'The project "%s" names no feature documents. Name them in its table of %s, such as: '
            'feature_docs = ["docs/features/*.md"]' % (project.name, names.config_file(host.environ))
        )
    if tasks:
        result, documents = open_tasks(repository)
        out(json.dumps(result, indent=2) if as_json else tasks_markdown(project, result, documents))
    else:
        result = report(repository)
        out(json.dumps(result, indent=2) if as_json else markdown(project, result))
    return 0


def over_limit(repository):
    """(name, bytes) of each document over the project's limit, largest first. Sizes only: no
    file is read."""
    limit = repository.project.feature_docs_limit_kb
    found = []
    for file in tracked(repository):
        try:
            size = os.path.getsize(os.path.join(repository.top, file))
        except OSError:
            continue
        if over(size, limit):
            found.append((PurePosixPath(file).stem, size))
    return sorted(found, key=lambda pair: (-pair[1], pair[0]))


def brief_line(repository):
    """Nothing with the feature off, without a limit or with no document over it; nothing
    either when the files cannot be listed: the brief says the rest."""
    project = repository.project
    if not project.has(FEATURE) or project.feature_docs_limit_kb is None:
        return None
    try:
        found = over_limit(repository)
    except Exception:
        return None
    if not found:
        return None
    named = ", ".join("%s (%s KB)" % (name, kilobytes(size)) for name, size in found[:BRIEF_NAMED])
    if len(found) > BRIEF_NAMED:
        named += " +%d more" % (len(found) - BRIEF_NAMED)
    return "Feature documents over %d KB, to read in parts: %s. %s lists them." % (
        project.feature_docs_limit_kb,
        named,
        names.command("docs"),
    )
