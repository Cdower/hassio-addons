#!/usr/bin/env python3
"""Claude Code PreToolUse hook: refuse `git commit --no-verify` (or `-n`).

Skipping the git hooks skips the secret scan in prek.toml. Exit code 2 blocks
the command and shows stderr to Claude. This is a guard rail, not a sandbox: it
reads the command line only, so a commit made from inside a script is not seen.
"""

import json
import re
import shlex
import sys

SEPARATORS = ";&|()<>\n"
SHELLS = {"bash", "sh", "zsh", "dash"}
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
# `git commit` options whose value is the next word, so that a value such as
# `-m "-n"` is not mistaken for a flag.
LONG_OPTIONS_WITH_VALUE = {
    "--author",
    "--cleanup",
    "--date",
    "--file",
    "--fixup",
    "--message",
    "--pathspec-from-file",
    "--reedit-message",
    "--reuse-message",
    "--squash",
    "--template",
    "--trailer",
}
SHORT_OPTIONS_WITH_VALUE = "mFCct"
SHORT_OPTIONS_WITH_ATTACHED_VALUE = "Su"

HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*\n).*?^\s*\3\b", re.DOTALL | re.MULTILINE)
# For a command shlex cannot split (an apostrophe in a comment, say).
FALLBACK = re.compile(r"\bgit\b[^\n;|&]*\bcommit\b[^\n;|&]*\s(--no-veri|-[a-z]*n)")


def commit_skips_hooks(args: list[str]) -> bool:
    """Whether the arguments of a `git commit` include --no-verify or -n."""
    words = iter(args)
    for word in words:
        if word == "--":
            return False
        # Git accepts any unambiguous abbreviation of a long option.
        if word.startswith("--no-veri"):
            return True
        if word in LONG_OPTIONS_WITH_VALUE:
            next(words, None)
        elif word.startswith("-") and not word.startswith("--"):
            for position, flag in enumerate(word[1:], start=2):
                if flag == "n":
                    return True
                if flag in SHORT_OPTIONS_WITH_VALUE:
                    if position == len(word):
                        next(words, None)
                    break
                if flag in SHORT_OPTIONS_WITH_ATTACHED_VALUE:
                    break
    return False


def simple_command_skips_hooks(words: list[str]) -> bool:
    """Check one command: the words between two shell separators."""
    for index, word in enumerate(words):
        name = word.rsplit("/", 1)[-1]
        rest = words[index + 1 :]
        if name == "eval" and skips_hooks(" ".join(rest)):
            return True
        if name in SHELLS:
            for flag, script in zip(rest, rest[1:], strict=False):
                if re.fullmatch(r"-[a-z]*c", flag) and skips_hooks(script):
                    return True
        if name == "git":
            while rest and rest[0].startswith("-"):
                rest = rest[2 if rest[0] in GIT_OPTIONS_WITH_VALUE else 1 :]
            if rest and rest[0] == "commit" and commit_skips_hooks(rest[1:]):
                return True
    return False


def skips_hooks(command: str) -> bool:
    """Whether a shell command line runs a `git commit` that skips the hooks."""
    command = HEREDOC.sub(r"\1", command.replace("\\\n", " "))
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return FALLBACK.search(command) is not None

    current: list[str] = []
    for word in [*words, "\n"]:
        if word and all(character in SEPARATORS for character in word):
            if simple_command_skips_hooks(current):
                return True
            current = []
            continue
        current.append(word)
        # A command substitution inside double quotes arrives as one word.
        if "$(" in word and skips_hooks(word.split("$(", 1)[1]):
            return True
    return False


def main() -> int:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    if not skips_hooks(command):
        return 0
    print(
        "Blocked: `git commit --no-verify` (-n) skips the secret scan and linters in "
        "prek.toml. Commit without it and fix whatever the hooks report.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
