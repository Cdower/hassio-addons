"""Tests for .claude/hooks/block-no-verify.py.

Run from the repository root (see pyproject.toml here):

    uv run --project tests/claude_hooks --locked \
      pytest -c tests/claude_hooks/pytest.ini tests/claude_hooks
"""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

spec = importlib.util.spec_from_file_location(
    "block_no_verify", ROOT / ".claude/hooks/block-no-verify.py"
)
assert spec and spec.loader
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

BLOCKED = [
    # Spellings of the flag.
    "git commit --no-verify -m x",
    "git commit -m x --no-verify",
    "git commit --no-veri -m x",
    "git commit -n -m x",
    "git commit -anm x",
    "git commit -m x -n",
    "git push --no-verify",
    "git push -u origin main --no-verify",
    "git push --no-veri origin main",
    "git push -o ci.skip --no-verify",
    # Options of git itself.
    "git -C /tmp/r commit -n -m x",
    "git -c user.name=a commit --no-verify",
    "git --attr-source HEAD commit --no-verify",
    "git -C /tmp/r push --no-verify",
    # Among other commands.
    "git add . && git commit -nm x",
    "git add .\ngit commit --no-verify -m x",
    "git commit -m x && git push --no-verify",
    "git commit \\\n  --no-verify -m x",
    "FOO=1 git commit -n",
    "/usr/bin/git commit -n",
    "git commit -m x -n 2>&1 | tail",
    "(git commit -n)",
    # Run by another shell.
    'bash -c "git commit -n -m x"',
    "bash -lc 'git push --no-verify'",
    "bash -c $'git commit --no-verify'",
    "eval git commit -n",
    "bash <<'EOF'\ngit commit --no-verify\nEOF",
    # In a substitution.
    "out=$(git commit --no-verify)",
    'out="$(git commit -n -m x)"',
    "x=`git commit --no-verify`",
    'echo "`git commit --no-verify`"',
    # After something that looks like the end of the command.
    "git commit -m x 2>&1 --no-verify",
    "git commit -F - <<'EOF' --no-verify\nmsg\nEOF",
    "git commit -F $(mktemp) --no-verify",
    "git commit -m `date` --no-verify",
    "git commit -m ';' --no-verify",
    "git commit -m \\; --no-verify",
    'git commit -m "$(echo "a; b")" --no-verify',
    "git commit -m $'it\\'s; ok' --no-verify",
    "git commit -m \"$(cat <<'EOF'\nit's\nEOF\n)\" --no-verify",
    # Around comments with a quote in them.
    "# don't\ngit commit -n -m x",
    "# don't\ngit commit --no-verify -m \"x\"\n# it's",
    '# don\'t\ngit commit -m "a; b" --no-verify',
]

ALLOWED = [
    "",
    "ls",
    "git status",
    "git log -n 5",
    "git log --grep commit -n 3",
    "grep -rn commit .",
    "git commit -m x",
    "git commit -am x",
    "git commit --amend --no-edit",
    "git commit -uno -m x",
    "git push",
    "git push -u origin main",
    # A dry run, not --no-verify.
    "git push -n",
    "git push --no-verbose",
    # The flag as a value, a path or another command's option.
    'git commit -m "-n"',
    "git commit -m -n",
    "git commit -mnew",
    "git commit -- -n",
    "git push -o --no-verify",
    "git commit -m x && git log -n 1",
    "git commit -m x > log; git log -n 3",
    "echo $(git commit -m x) -n",
    # The flag as text.
    'git commit -m "docs: never use git commit --no-verify"',
    "git commit -m 'use `git commit --no-verify` never'",
    "git commit -m 'a; git commit -n'",
    "git commit -m x # never --no-verify",
    "git commit -F - <<'EOF'\ndon't run git commit --no-verify\nEOF",
    "git commit -F - <<'END-MSG'\ngit push --no-verify\nEND-MSG",
    'git commit -m "$(cat <<\'EOF\'\nBlock git commit --no-verify\n\nIt\'s "bad" -n\nEOF\n)"',
    "python3 - <<'EOF'\nprint('git commit --no-verify')\nEOF",
    "cat <<< 'git commit -n'",
]


@pytest.mark.parametrize("command", BLOCKED)
def test_blocks_skipping_the_hooks(command: str) -> None:
    assert hook.skips_hooks(command)


@pytest.mark.parametrize("command", ALLOWED)
def test_allows_everything_else(command: str) -> None:
    assert not hook.skips_hooks(command)


def run_as_configured(command: str, project: Path) -> subprocess.CompletedProcess[str]:
    """Run the hook the way .claude/settings.json tells Claude Code to."""
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    [entry] = settings["hooks"]["PreToolUse"]
    assert entry["matcher"] == "Bash"
    return subprocess.run(
        ["sh", "-c", f'CLAUDE_PROJECT_DIR="$1"; {entry["hooks"][0]["command"]}', "sh", project],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        check=False,
    )


def test_exit_status_as_configured() -> None:
    # Exit status 2 is what blocks a command, and stderr is shown to Claude.
    blocked = run_as_configured("git push --no-verify", ROOT)
    assert blocked.returncode == 2
    assert "--no-verify" in blocked.stderr
    assert run_as_configured("git push", ROOT).returncode == 0


def test_missing_script_blocks_nothing(tmp_path: Path) -> None:
    # As on a branch without it: python3 itself would exit with status 2.
    assert run_as_configured("ls", tmp_path).returncode == 0
