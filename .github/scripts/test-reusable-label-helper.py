#!/usr/bin/env python3
"""Tests for .github/workflows/reusable-label-helper.yml.

Runs the workflow's authorize script against a fake `gh`, and checks the
properties that keep the workflow safe: only a workflow may call it, the job
that writes labels runs only for an admin or write collaborator, and neither
job checks out code nor forwards secrets.

Usage: python3 .github/scripts/test-reusable-label-helper.py
"""

import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WORKFLOW = os.path.join(HERE, "..", "workflows", "reusable-label-helper.yml")
REPO = "o/r"

with open(WORKFLOW, encoding="utf-8") as fh:
    TEXT = fh.read()
# The authorize script is the only `run: |` block of the file, and ends where
# the label-helper job begins.
SCRIPT = textwrap.dedent(TEXT.split("        run: |\n", 1)[1].split("\n  label-helper:")[0])
CODE = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))

FAKE_GH = """#!/usr/bin/env python3
import json, os, subprocess, sys
state = json.load(open(os.environ["FAKE_STATE"]))
args = sys.argv[2:]
if args[0] not in state["get"]:
    sys.exit("HTTP 404")
with open(os.environ["FAKE_GETS"], "a") as fh:
    fh.write(args[0] + "\\n")
out = json.dumps(state["get"][args[0]])
if "--jq" in args:
    out = subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=out,
                         capture_output=True, text=True, check=True).stdout
print(out)
"""


class AuthorizeTest(unittest.TestCase):
    def authorize(self, author="dev", roles=None):
        """Run the authorize script; returns (exit code, GET paths, output, allowed)."""
        get = {}
        for login, role in (roles or {}).items():
            get["repos/o/r/collaborators/%s/permission" % login] = {"permission": role}
        with tempfile.TemporaryDirectory() as tmp:
            gh, state, gets, output = (os.path.join(tmp, n) for n in ("gh", "state.json", "gets", "out"))
            with open(gh, "w", encoding="utf-8") as fh:
                fh.write(FAKE_GH)
            os.chmod(gh, 0o755)
            with open(state, "w", encoding="utf-8") as fh:
                json.dump({"get": get}, fh)
            open(gets, "w", encoding="utf-8").close()
            full = {**os.environ, "PATH": tmp + os.pathsep + os.environ["PATH"], "FAKE_STATE": state,
                    "FAKE_GETS": gets, "GITHUB_REPOSITORY": REPO, "GITHUB_OUTPUT": output,
                    "COMMENT_AUTHOR": author}
            proc = subprocess.run(["bash", "-c", SCRIPT], env=full, cwd=tmp, capture_output=True, text=True,
                                  check=False)
            with open(gets, encoding="utf-8") as fh:
                with open(output, encoding="utf-8") as out_fh:
                    step_output = dict(line.split("=", 1) for line in out_fh.read().splitlines() if "=" in line)
                    return proc.returncode, fh.read().split(), proc.stdout + proc.stderr, step_output.get("allowed", "")

    def assertAllowed(self, allowed, **kw):
        code, gets, out, value = self.authorize(**kw)
        self.assertEqual((code, value), (0, allowed), out)

    def test_who_may_have_a_comment_acted_on(self):
        for role in ("admin", "write"):
            self.assertAllowed("true", author="dev", roles={"dev": role})
        for role in ("read", "none", "maintain"):
            self.assertAllowed("false", author="dev", roles={"dev": role})
        # A stranger the API does not know is refused.
        self.assertAllowed("false", author="stranger")
        # A bot with write access passes the gate - the script below then skips
        # its comment before adding any label.
        self.assertAllowed("false", author="github-actions[bot]")
        self.assertAllowed("true", author="github-actions[bot]", roles={"github-actions[bot]": "write"})

    def test_the_login_is_data(self):
        for bad in ("", "a/../b", "$(touch x)", "a;b", "a\nb", "spaces in", "someone@example"):
            with self.subTest(bad=bad):
                code, gets, out, value = self.authorize(author=bad, roles={"": "admin"})
                self.assertEqual((code, value), (0, "false"), out)
                # A malformed login never reaches the API.
                self.assertEqual(gets, [], bad)

    def test_a_github_refusal_fails_closed(self):
        self.assertAllowed("false", author="dev", roles={})


class SafetyTest(unittest.TestCase):
    def test_only_a_workflow_can_call_it(self):
        block = re.search(r"^on:\n((?:  .*\n)+)", CODE, re.M).group(1)
        self.assertEqual(re.findall(r"^  ([a-z_]+):", block, re.M), ["workflow_call"])
        self.assertEqual(re.findall(r"^      ([a-z_]+):", block, re.M), ["valid_kinds", "valid_areas"])
        self.assertNotIn("required: true", block)

    def test_the_label_writing_job_is_gated(self):
        self.assertIn("needs: authorize", CODE)
        self.assertIn("if: needs.authorize.outputs.allowed == 'true'", CODE)
        # The permission check precedes the job that can write labels.
        self.assertLess(CODE.index("Check commenter permission"), CODE.index("issues: write"))
        # The gate is on the job, not on a step inside it.
        gate = re.search(r"^  label-helper:\n((?:    .*\n)+)", CODE, re.M).group(1)
        self.assertIn("needs: authorize", gate)
        self.assertIn("if: needs.authorize.outputs.allowed == 'true'", gate)

    def test_permissions_are_minimal(self):
        block = re.search(r"^    permissions:\n((?:      .*\n)+)", CODE, re.M).group(1)
        self.assertEqual(re.findall(r"^\s+([a-z-]+: [a-z]+)", block, re.M), ["contents: read"])

    def test_bot_comments_are_still_skipped(self):
        # Even a bot that passes the gate never gets a label added.
        self.assertIn("Skipping bot comment", TEXT)

    def test_no_checkout_no_secrets_no_interpolation(self):
        self.assertNotRegex(CODE, r"\bgit (clone|fetch|checkout)\b")
        self.assertNotIn("secrets", CODE)
        self.assertNotIn("${{", SCRIPT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
