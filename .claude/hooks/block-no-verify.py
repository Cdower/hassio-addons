#!/usr/bin/env python3
"""Claude Code PreToolUse hook: refuse `git commit` and `git push` with --no-verify.

Skipping the git hooks skips the secret scans in prek.toml. Exit code 2 blocks
the command and shows stderr to Claude. This is a guard rail, not a sandbox: it
reads the command line only, so git run from inside a script is not seen.
"""

import json
import re
import sys
from os.path import basename
from typing import NamedTuple

SHELLS = {"bash", "sh", "zsh", "dash"}
GIT_OPTIONS_WITH_VALUE = {
    "-C",
    "-c",
    "--attr-source",
    "--config-env",
    "--git-dir",
    "--namespace",
    "--work-tree",
}


class Options(NamedTuple):
    """How a git subcommand reads its options, as far as the hook needs to know.

    An option's value is listed so that one such as `-m "-n"` is not mistaken
    for a flag.
    """

    long_with_value: frozenset[str]
    short_with_value: str
    short_with_attached_value: str = ""
    short_no_verify: str = ""


SUBCOMMANDS = {
    "commit": Options(
        long_with_value=frozenset(
            {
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
        ),
        short_with_value="mFCct",
        short_with_attached_value="Su",
        short_no_verify="n",
    ),
    # `git push -n` is --dry-run, which is harmless.
    "push": Options(
        long_with_value=frozenset({"--exec", "--push-option", "--receive-pack", "--repo"}),
        short_with_value="o",
    ),
}

ANSI_C_ESCAPES = {"n": "\n", "r": "\r", "t": "\t"}


def has_no_verify(args: list[str], options: Options) -> bool:
    """Whether a git subcommand's arguments include --no-verify."""
    words = iter(args)
    for word in words:
        if word == "--":
            return False
        # Git accepts any unambiguous abbreviation of a long option.
        if word.startswith("--no-veri"):
            return True
        if word in options.long_with_value:
            next(words, None)
        elif word.startswith("-") and not word.startswith("--"):
            for position, flag in enumerate(word[1:], start=2):
                if flag in options.short_no_verify:
                    return True
                if flag in options.short_with_value:
                    if position == len(word):
                        next(words, None)
                    break
                if flag in options.short_with_attached_value:
                    break
    return False


def git_skips_hooks(words: list[str]) -> bool:
    """Whether one simple command is a git commit or push that skips the hooks."""
    for index, word in enumerate(words):
        if basename(word) == "git":
            rest = words[index + 1 :]
            while rest and rest[0].startswith("-"):
                rest = rest[2 if rest[0] in GIT_OPTIONS_WITH_VALUE else 1 :]
            options = SUBCOMMANDS.get(rest[0]) if rest else None
            if options and has_no_verify(rest[1:], options):
                return True
    return False


def unescape_ansi_c(escape: re.Match[str]) -> str:
    """The character that a backslash escape in `$'...'` stands for."""
    return ANSI_C_ESCAPES.get(escape[1], escape[1])


def scripts_run_by(words: list[str]) -> list[str]:
    """The scripts that one simple command passes to eval or to a shell's -c."""
    scripts: list[str] = []
    for index, word in enumerate(words):
        if word == "eval":
            scripts.append(" ".join(words[index + 1 :]))
        elif re.fullmatch(r"-[a-z]*c", word) and SHELLS.intersection(map(basename, words[:index])):
            scripts += words[index + 1 : index + 2]
    return scripts


class Scanner:
    """Splits a command line into simple commands, substitutions included."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.position = 0
        self.commands: list[list[str]] = []
        # Text that a shell will run as a command line of its own.
        self.scripts: list[str] = []

    def take(self, pattern: str) -> re.Match[str] | None:
        """Match the pattern at the current position and move past it."""
        match = re.compile(pattern, re.DOTALL).match(self.text, self.position)
        if match:
            self.position = match.end()
        return match

    def scan(self, nested: bool = False) -> None:
        """Read commands up to the end, or up to the `)` of a nested list.

        A substitution's output is unknown, so it reads as `_`.
        """
        words: list[str] = []
        self.commands.append(words)
        word: str | None = None  # None between words; "" is an empty word.
        quoted = redirected = False
        heredocs: list[tuple[str, list[str]]] = []
        while self.position < len(self.text):
            if self.take(r"\\\n"):
                continue
            if match := self.take(r"\\(.)"):
                word = (word or "") + match[1]
            elif self.take('"'):
                quoted, word = not quoted, word or ""
            elif self.take(r"\$\("):
                self.scan(nested=True)
                word = (word or "") + "_"
            elif match := self.take(r"`((?:\\.|[^`\\])*)`"):
                self.scripts.append(re.sub(r"\\([`$\\])", r"\1", match[1]))
                word = (word or "") + "_"
            elif quoted and (match := self.take(r'[^\\"$`]+|.')):
                word = (word or "") + match[0]
            elif match := self.take(r"\$'((?:\\.|[^'\\])*)'"):
                word = (word or "") + re.sub(r"\\(.)", unescape_ansi_c, match[1], flags=re.DOTALL)
            elif match := self.take(r"'([^']*)'"):
                word = (word or "") + match[1]
            elif word is None and self.take(r"#[^\n]*"):
                continue
            elif match := self.take(r"""[^ \t\r\n\\"'$`;&|()<>]+|\$"""):
                word = (word or "") + match[0]
            else:  # A blank or an operator ends the word.
                if word is not None and not redirected:
                    words.append(word)
                redirected = redirected and word is None
                word = None
                if self.take(r"[ \t\r]+"):
                    continue
                if match := self.take(r"""<<-?[ \t]*\\?(['"]?)([^\s'"\\<>;&|()]+)\1"""):
                    heredocs.append((match[2], words))
                elif self.take(r"[<>]\("):
                    self.scan(nested=True)
                    word = "_"
                elif self.take(r"&?[<>]+[&|]?"):
                    redirected = True  # The next word is its target, not an argument.
                else:
                    operator = self.text[self.position]
                    self.position += 1
                    if operator == ")" and nested:
                        return
                    if operator == "(":
                        self.scan(nested=True)
                    elif operator == "\n":
                        for delimiter, reader in heredocs:
                            self.skip_heredoc(delimiter, reader)
                        heredocs = []
                    words = []
                    self.commands.append(words)
        if word is not None and not redirected:
            words.append(word)

    def skip_heredoc(self, delimiter: str, reader: list[str]) -> None:
        """Move past a heredoc's body, which is a script if a shell reads it."""
        body = self.take(rf"(.*?)(?<=\n)[ \t]*{re.escape(delimiter)}(?=\)|[ \t]*(?:\n|\Z))")
        if body and SHELLS.intersection(map(basename, reader)):
            self.scripts.append(body[1])


def skips_hooks(command: str) -> bool:
    """Whether a shell command line runs a git commit or push that skips the hooks."""
    scanner = Scanner(command)
    scanner.scan()
    for words in scanner.commands:
        if git_skips_hooks(words):
            return True
        scanner.scripts += scripts_run_by(words)
    return any(map(skips_hooks, scanner.scripts))


def main() -> int:
    command: str = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    if not skips_hooks(command):
        return 0
    print(
        "Blocked: --no-verify (or `git commit -n`) skips the secret scans and linters in "
        "prek.toml. Run git without it and fix whatever the hooks report.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
