"""Tests of the feature documents (`docs`) and of what the session brief says of them, over
temporary repositories with real git."""

import json

from signalbox import config, repository
from signalbox.features import brief, documents
from tests import repos

FEATURE_DOCS = ("docs/features/*.md",)
HEAD = "# Checkout\n\nObjective: pay in one step.\n\n"
SPECS = "## Specs\n\n- **S1** One page.\n\n"
TASKS = (
    "## Tasks\n"
    "\n"
    "- [x] T1 (S1) The page.\n"
    "- [ ] T2 (S1) The saved card.\n"  # line 12
    "  - [ ] T2a Its form.\n"
    "* [X] T3 The receipt.\n"
    "\n"
    "```md\n"
    "## Not a section\n"
    "- [ ] Not a task\n"
    "```\n"
    "\n"
)
LOG = "## Log\n\n- **L1** %s\n- **L2** Short.\n" % ("long " * 500).strip()  # L1 is over 2,000 bytes
CHECKOUT = HEAD + SPECS + TASKS + LOG
LONG_TASK = "T1 " + "search " * 40  # 283 characters, a space at the end
SEARCH = "# Search\n\n- [ ] %s\n" % LONG_TASK
CUT = LONG_TASK[:139].rstrip() + "…"
MERGE_LINE = "Merge with signalbox merge <number>. While you work run the focused checks; the lane runs the gate (make check)."


class Documents(repos.Scratch):
    def open(self, folder, **values):
        values.setdefault("feature_docs", FEATURE_DOCS)
        return repository.open(repos.project(self.tmp / "repo", **values), self.host, folder)

    def repo_with_documents(self):
        """checkout.md and search.md as feature documents; a guide the patterns do not match,
        and a draft nobody added to git."""
        repo = self.base_repo()
        self.write(repo / "docs/features/checkout.md", CHECKOUT)
        self.write(repo / "docs/features/search.md", SEARCH)
        self.write(repo / "docs/guide.md", "## Guide\n\n- [ ] Not a feature document\n")
        self.commit_all(repo, "documents")
        self.git(repo, "update-ref", "refs/remotes/origin/main", "main")
        self.write(repo / "docs/features/draft.md", "- [ ] Untracked\n")
        return repo

    def docs(self, folder, **options):
        values = {name: options.pop(name) for name in ("feature_docs", "feature_docs_limit_kb") if name in options}
        code = documents.docs(self.open(folder, **values), self.host, self.out, **options)
        self.assertEqual(code, 0)
        return self.text()


class Report(Documents):
    def test_reports_each_tracked_document_largest_first(self):
        repo = self.repo_with_documents()

        report = json.loads(self.docs(repo, as_json=True))

        size, log = len(CHECKOUT.encode()), len(LOG.encode())
        self.assertEqual(
            report,
            {
                "limitKb": None,
                "documents": [
                    {
                        "file": "docs/features/checkout.md",
                        "name": "checkout",
                        "bytes": size,
                        "overLimit": False,
                        "lines": CHECKOUT.count("\n"),
                        "longLines": 1,
                        "largestSection": {"name": "Log", "bytes": log, "share": round(log / size, 2)},
                        "openTasks": 2,  # the nested one too; neither the fenced one nor the done ones
                        "doneTasks": 2,  # `- [x]` and `* [X]`
                    },
                    {
                        "file": "docs/features/search.md",
                        "name": "search",
                        "bytes": len(SEARCH.encode()),
                        "overLimit": False,
                        "lines": 3,
                        "longLines": 0,
                        "largestSection": None,  # no `##` heading
                        "openTasks": 1,
                        "doneTasks": 0,
                    },
                ],
                "totals": {"documents": 2, "bytes": size + len(SEARCH.encode()), "openTasks": 3, "overLimit": 0},
            },
        )

    def test_marks_the_documents_over_the_projects_limit(self):
        repo = self.repo_with_documents()

        report = json.loads(self.docs(repo, as_json=True, feature_docs_limit_kb=1))

        self.assertEqual(report["limitKb"], 1)
        self.assertEqual([(row["name"], row["overLimit"]) for row in report["documents"]], [("checkout", True), ("search", False)])
        self.assertEqual(report["totals"]["overLimit"], 1)

    def test_prints_a_markdown_table(self):
        repo = self.repo_with_documents()

        self.assertEqual(
            self.docs(repo),
            "# Feature documents of shop\n"
            "\n"
            "2 documents, 3.1 KB, 3 open tasks.\n"
            "\n"
            "| Document | KB | Largest section | Open tasks | Done tasks | Lines over 2 KB |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| docs/features/checkout.md | 2.8 | Log (92%) | 2 | 2 | 1 |\n"
            "| docs/features/search.md | 0.3 |  | 1 | 0 | 0 |\n",
        )

    def test_the_table_says_which_documents_are_over_the_limit(self):
        repo = self.repo_with_documents()

        text = self.docs(repo, feature_docs_limit_kb=1)

        self.assertIn("2 documents, 3.1 KB, 3 open tasks. 1 over the limit of 1 KB.\n", text)
        self.assertIn("| Document | KB | Over the limit | Largest section |", text)
        self.assertIn("| docs/features/checkout.md | 2.8 | yes | Log (92%) | 2 | 2 | 1 |\n", text)
        self.assertIn("| docs/features/search.md | 0.3 | no |  | 1 | 0 | 0 |\n", text)

    def test_sizes_of_10_kb_or_more_are_whole_numbers(self):
        repo = self.base_repo()
        self.write(repo / "docs/features/large.md", "## Log\n\n" + "A line of the log.\n" * 3000)
        self.commit_all(repo, "a large document")

        self.assertIn("| docs/features/large.md | 57 | Log (100%) | 0 | 0 | 0 |\n", self.docs(repo))

    def test_reads_the_files_of_the_worktree_it_runs_in(self):
        repo = self.repo_with_documents()
        other = self.add_worktree(repo, "a", "a")
        self.write(other / "docs/features/search.md", "# Search\n\n- [x] Done here, not committed.\n")

        here = json.loads(self.docs(other, as_json=True, tasks=True))
        self.printed = []
        there = json.loads(self.docs(repo, as_json=True, tasks=True))

        self.assertEqual([task["file"] for task in here["openTasks"]], ["docs/features/checkout.md"] * 2)
        self.assertEqual(there["totals"], {"openTasks": 3, "documents": 2})

    def test_leaves_out_a_tracked_document_whose_file_is_gone(self):
        repo = self.repo_with_documents()
        (repo / "docs/features/search.md").unlink()

        report = json.loads(self.docs(repo, as_json=True))

        self.assertEqual([row["name"] for row in report["documents"]], ["checkout"])

    def test_says_so_when_no_tracked_file_matches(self):
        repo = self.base_repo()

        self.assertEqual(
            self.docs(repo),
            "# Feature documents of shop\n\nNo tracked file matches feature_docs (docs/features/*.md).\n",
        )
        self.printed = []
        self.assertEqual(
            json.loads(self.docs(repo, as_json=True)),
            {"limitKb": None, "documents": [], "totals": {"documents": 0, "bytes": 0, "openTasks": 0, "overLimit": 0}},
        )

    def test_refuses_a_project_that_names_no_feature_documents(self):
        repo = self.base_repo()

        with self.assertRaises(repository.Refusal) as refused:
            documents.docs(self.open(repo, feature_docs=()), self.host, self.out)

        self.assertEqual(
            str(refused.exception),
            'The project "shop" names no feature documents. Name them in its table of %s, such as: '
            'feature_docs = ["docs/features/*.md"]' % self.environ["SIGNALBOX_CONFIG"],
        )
        self.assertEqual(self.printed, [])


class OpenTasks(Documents):
    def test_lists_the_open_tasks_by_document_with_their_lines_cut_to_140_characters(self):
        repo = self.repo_with_documents()

        text = self.docs(repo, tasks=True)

        self.assertEqual(len(CUT), 140)
        self.assertEqual(
            text,
            "# Open tasks of shop\n"
            "\n"
            "3 open tasks in 2 documents.\n"
            "\n"
            "## docs/features/checkout.md\n"
            "\n"
            "- line 12: T2 (S1) The saved card.\n"
            "- line 13: T2a Its form.\n"
            "\n"
            "## docs/features/search.md\n"
            "\n"
            "- line 3: %s\n" % CUT,
        )

    def test_as_json_each_task_says_how_long_its_whole_text_is(self):
        repo = self.repo_with_documents()

        report = json.loads(self.docs(repo, tasks=True, as_json=True))

        self.assertEqual(
            report,
            {
                "openTasks": [
                    {"file": "docs/features/checkout.md", "line": 12, "text": "T2 (S1) The saved card.", "characters": 23},
                    {"file": "docs/features/checkout.md", "line": 13, "text": "T2a Its form.", "characters": 13},
                    {"file": "docs/features/search.md", "line": 3, "text": CUT, "characters": len(LONG_TASK.strip())},
                ],
                "totals": {"openTasks": 3, "documents": 2},
            },
        )

    def test_says_so_when_no_task_is_open(self):
        repo = self.base_repo()
        self.write(repo / "docs/features/done.md", "- [x] Shipped.\n1. [x] Numbered, shipped.\n")
        self.commit_all(repo, "a finished feature")

        self.assertEqual(self.docs(repo, tasks=True), "# Open tasks of shop\n\nNo open task in 1 document.\n")

    def test_counts_numbered_items_and_carriage_returns(self):
        repo = self.base_repo()
        self.write(repo / "docs/features/steps.md", "1. [ ] First\r\n2) [ ] Second\r\n- [] Not an item\r\n-[ ] Nor this\r\n")
        self.commit_all(repo, "numbered items")

        report = json.loads(self.docs(repo, tasks=True, as_json=True))

        self.assertEqual([(task["line"], task["text"]) for task in report["openTasks"]], [(1, "First"), (2, "Second")])


class BriefLine(Documents):
    def brief(self, folder, **values):
        values.setdefault("gate", "make check")
        brief.brief(self.open(folder, **values), self.host, self.out)
        return self.text()

    def test_the_brief_names_the_documents_over_the_limit_after_the_merge_line(self):
        repo = self.repo_with_documents()

        self.assertEqual(
            self.brief(repo, feature_docs_limit_kb=1),
            "This worktree: main, 0 behind origin/main, no conflict with origin/main.\n"
            + MERGE_LINE
            + "\n"
            + "Feature documents over 1 KB, to read in parts: checkout (2.8 KB). signalbox docs lists them.\n",
        )

    def test_the_brief_names_at_most_3_documents_largest_first_then_n_more(self):
        repo = self.base_repo()
        for number, name in enumerate(("a", "b", "c", "d", "e"), start=1):
            self.write(repo / "docs/features" / (name + ".md"), "x" * (10000 * number))
        self.commit_all(repo, "five documents")

        text = self.brief(repo, feature_docs_limit_kb=5)

        self.assertIn("Feature documents over 5 KB, to read in parts: e (50 KB), d (40 KB), c (30 KB) +2 more. ", text)

    def test_the_brief_says_nothing_of_them_without_a_limit_the_feature_or_a_document_over_it(self):
        repo = self.repo_with_documents()
        without = tuple(name for name in config.FEATURES if name != "feature-docs")
        plain = "This worktree: main, 0 behind origin/main, no conflict with origin/main.\n" + MERGE_LINE + "\n"

        for values in ({}, {"feature_docs_limit_kb": 1, "features": without}, {"feature_docs_limit_kb": 3}):
            with self.subTest(values=values):
                self.printed = []
                self.assertEqual(self.brief(repo, **values), plain)
