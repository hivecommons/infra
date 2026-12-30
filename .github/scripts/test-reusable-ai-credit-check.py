#!/usr/bin/env python3
"""Tests for .github/workflows/reusable-ai-credit-check.yml.

Runs the workflow's own shell script on small git repositories, with the
hive's real matcher, and checks the properties that keep the workflow safe.

Usage: MATCHER=<hive checkout>/bin/lib/ai-trailers.sh \
           python3 .github/scripts/test-reusable-ai-credit-check.py
The checkout must be at the commit the workflow pins.
"""

import os
import re
import subprocess
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
WORKFLOW = os.path.join(HERE, "..", "workflows", "reusable-ai-credit-check.yml")
MATCHER = os.path.abspath(os.environ["MATCHER"])

with open(WORKFLOW, encoding="utf-8") as fh:
    TEXT = fh.read()
# The script is the last block of the file.
SCRIPT = textwrap.dedent(TEXT.split("        run: |\n", 1)[1])
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))
PIN = re.search(r"^ +ref: ([0-9a-f]{40}) ", TEXT, re.M).group(1)

PERSON = "Ada Example <ada@example.com>"
SIGNOFF = "Signed-off-by: " + PERSON
CLAUDE = "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"
GENERATED = "\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)"


class CheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "o", "r")
        os.makedirs(self.repo)
        self.env = {
            "PATH": os.environ["PATH"], "HOME": self.tmp, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Ada Example", "GIT_AUTHOR_EMAIL": "ada@example.com",
            "GIT_COMMITTER_NAME": "Ada Example", "GIT_COMMITTER_EMAIL": "ada@example.com",
        }
        self.git("init", "-q", "-b", "main")
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        self.base = self.commit("start\n\n" + SIGNOFF)
        self.git("checkout", "-q", "-b", "topic")

    def git(self, *args, stdin=None, **env):
        return subprocess.run(["git", "-C", self.repo, *args], input=stdin, env={**self.env, **env},
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, message, **env):
        self.git("commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", "-", stdin=message, **env)
        return self.git("rev-parse", "HEAD")

    def check(self, base=None, head=None, **env):
        """Run the script; returns (exit code, output, step summary)."""
        summary = os.path.join(self.tmp, "summary")
        open(summary, "w").close()
        result = subprocess.run(["bash", "-e", "-c", SCRIPT], cwd=self.tmp, capture_output=True, text=True, env={
            **self.env, "GH_TOKEN": "t", "BASE_REF": "main", "BASE_SHA": base or self.base,
            "HEAD_SHA": head or self.git("rev-parse", "topic"), "AUTHOR_TYPE": "User", "DEFAULT_BRANCH": "main",
            "MATCHER": MATCHER, "HIVE_AGENT_STRIP_AI_COAUTHORS": "on", "FETCH_ATTEMPTS": "1",
            "FETCH_TIMEOUT_SECS": "60", "GITHUB_SERVER_URL": "file://" + self.tmp, "GITHUB_REPOSITORY": "o/r",
            "GITHUB_STEP_SUMMARY": summary, **env})
        with open(summary, encoding="utf-8") as fh:
            return result.returncode, result.stdout + result.stderr, fh.read()

    def assert_clean(self, commits=1, **kwargs):
        code, out, _ = self.check(**kwargs)
        self.assertEqual(code, 0, out)
        self.assertIn("Read %d commit(s)" % commits, out)

    def assert_flagged(self, sha, line, **kwargs):
        code, out, summary = self.check(**kwargs)
        self.assertEqual(code, 1, out)
        self.assertIn("%s  %s\n" % (sha[:12], line), out)
        self.assertIn("%s  %s\n" % (sha[:12], line), summary)
        return out

    def test_clean_commit(self):
        self.commit("fix: a thing\n\nThis talks about Claude Code and Copilot.\n\n" + SIGNOFF)
        self.assert_clean()

    def test_human_co_author(self):
        self.commit("fix: a thing\n\nCo-authored-by: Claude Dupont <claude.dupont@example.com>\n" + SIGNOFF)
        self.assert_clean()

    def test_hive_footer(self):
        self.commit("fix: a thing\n\n" + SIGNOFF +
                    "\n\n-- hive: agent=scanner backend=claude model=claude-sonnet-5.5 effort=high")
        self.assert_clean()

    def test_credit_lines(self):
        for line in (CLAUDE, GENERATED, "Assisted-by: Codex", "Generated-by: Gemini 3 Pro",
                     "Signed-off-by: Claude <noreply@anthropic.com>"):
            with self.subTest(line=line):
                self.assert_flagged(self.commit("fix: a thing\n\n%s\n%s" % (line, SIGNOFF)), line)
                self.git("reset", "-q", "--hard", self.base)

    def test_every_offending_commit_is_named(self):
        first = self.commit("one\n\n" + CLAUDE)
        clean = self.commit("two\n\n" + SIGNOFF)
        last = self.commit("three\n\n" + GENERATED)
        out = self.assert_flagged(first, CLAUDE)
        self.assertIn("%s  %s" % (last[:12], GENERATED), out)
        self.assertNotIn(clean[:12], out)

    def test_tool_as_commit_author(self):
        sha = self.commit("fix: a thing\n\n" + SIGNOFF, GIT_AUTHOR_NAME="Claude", GIT_AUTHOR_EMAIL="noreply@anthropic.com")
        self.assert_flagged(sha, "written by Claude <noreply@anthropic.com>")

    def test_tool_sign_off_on_a_bots_own_pull_request(self):
        self.commit("fix: a thing\n\nSigned-off-by: Copilot <198982749+Copilot@users.noreply.github.com>")
        self.assert_clean(AUTHOR_TYPE="Bot")
        self.assertEqual(self.check()[0], 1)

    def test_landed_commits_are_left_out(self):
        # A release branch that takes over main: main's commits are not judged.
        self.git("checkout", "-q", "main")
        self.commit("landed\n\n" + CLAUDE)
        self.git("checkout", "-q", "topic")
        self.git("merge", "-q", "--no-ff", "-m", "merge main", "main")
        self.assert_clean(commits=1)

    def test_merge_commit_message_is_read(self):
        self.git("checkout", "-q", "main")
        self.commit("landed")
        self.git("checkout", "-q", "topic")
        self.git("merge", "-q", "--no-ff", "-m", "merge main\n\n" + CLAUDE, "main")
        self.assert_flagged(self.git("rev-parse", "HEAD"), CLAUDE)

    def test_printed_fix_works(self):
        """Run the commands the message prints, with the pinned file for curl."""
        self.commit("fix: a thing\n\nWhy it broke.\n\n%s\n%s" % (CLAUDE, SIGNOFF))
        out = self.check()[1]
        fetch, rewrite, push = (line.strip() for line in out.splitlines() if re.match(r"^    (git|curl) ", line))
        self.assertEqual(fetch, "git fetch file://%s/o/r main" % self.tmp)
        self.assertEqual(rewrite, "curl -fsSL https://raw.githubusercontent.com/hivecommons/hive/%s"
                                  "/bin/lib/ai-trailers.sh | bash -s -- rewrite FETCH_HEAD" % PIN)
        self.assertEqual(push, "git push --force-with-lease")
        rewrite = re.sub(r"^curl \S+ \S+", 'cat "$MATCHER"', rewrite)
        subprocess.run(["bash", "-e", "-o", "pipefail", "-c", fetch + "\n" + rewrite], cwd=self.repo,
                       env={**self.env, "MATCHER": MATCHER}, capture_output=True, check=True)
        self.assertEqual(self.git("log", "-1", "--format=%B"), "fix: a thing\n\nWhy it broke.\n\n" + SIGNOFF)
        self.assert_clean()

    def test_hostile_text_is_not_run(self):
        line = "##[error]$(touch pwned)`touch pwned` Generated with Claude Code"
        sha = self.commit("fix\n\n::error::x\n" + CLAUDE + "\n" + line)
        out = self.assert_flagged(sha, CLAUDE, BASE_REF="x;$(touch pwned)")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "pwned")))
        self.assertIn("<base branch>", out)
        self.assertNotIn("touch", out)
        # What a commit says is printed only while the runner ignores commands.
        self.assertRegex(out, r"(?s)::stop-commands::([0-9a-f]{32})\n.*%s.*\n::\1::\n" % re.escape(CLAUDE))

    def test_failures_are_not_a_pass(self):
        self.commit("fix")
        self.assert_clean()
        for case, message in (({"head": "b" * 40}, "could not be fetched"), ({"DEFAULT_BRANCH": "gone"}, "could not be fetched"),
                              ({"head": "topic"}, "only works on pull_request"), ({"MATCHER": "/gone/x.sh"}, "/gone")):
            with self.subTest(case=case):
                code, out, _ = self.check(**case)
                self.assertNotEqual(code, 0)
                self.assertIn(message, out)


class SafetyTest(unittest.TestCase):
    def test_matcher_is_the_pinned_one(self):
        head = subprocess.run(["git", "-C", os.path.dirname(MATCHER), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(head, PIN)

    def test_trigger_and_permissions(self):
        self.assertRegex(CODE, r"\non:\n  workflow_call:\n\npermissions: \{\}\n")
        self.assertEqual(re.findall(r"^ +([a-z-]+): (?:read|write)\b", CODE, re.M), ["contents"])
        self.assertNotIn(": write", CODE)
        self.assertNotIn("secrets", CODE)

    def test_no_pull_request_code(self):
        self.assertEqual(re.findall(r"uses: (\S+)", CODE), ["actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"])
        self.assertIn("repository: hivecommons/hive\n", CODE)
        self.assertNotIn("${{", SCRIPT)

    def test_callers(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        with open(os.path.join(HERE, "..", "workflows", "ai-credit-check.yml"), encoding="utf-8") as fh:
            own = fh.read()
        for text, uses in ((readme, "hivecommons/infra/.github/workflows/reusable-ai-credit-check.yml@<commit sha> # main"),
                           (own, "./.github/workflows/reusable-ai-credit-check.yml")):
            self.assertIn("    types: [opened, synchronize, reopened, edited]\n\npermissions: {}\n\njobs:\n"
                          "  ai-credit:\n    permissions:\n      contents: read\n    uses: %s\n" % uses, text)
            self.assertNotIn("pull_request_target", text)


if __name__ == "__main__":
    unittest.main()
