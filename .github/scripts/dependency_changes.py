"""Describe how an add-on's shipped Python packages changed between two locks.

Dependabot's PRs move pins in pyproject.toml and uv.lock without touching the
changelog, so a release could ship different packages and say nothing about
it. The Bump workflow uses this to write that line itself, from the lock at
the previous release tag and the lock being released.
"""

import re
import tomllib


def runtime_packages(lock_text):
    """Return {name: version} for what a uv.lock installs into the image:
    the project's own dependencies and everything they pull in. Dependency
    groups (the CI-only `test` group) are left out, as the Dockerfile leaves
    them out.
    """
    packages = {package["name"]: package for package in tomllib.loads(lock_text)["package"]}
    roots = [p for p in packages.values() if "virtual" in p.get("source", {})]
    # (name, extra) pairs still to visit; extra None is the package itself. A
    # dependency written `name[extra]` also pulls in what that extra lists
    # under the package's optional-dependencies.
    pending = [dep for root in roots for dep in root.get("dependencies", [])]
    shipped = {}
    seen = set()
    while pending:
        dep = pending.pop()
        name = dep["name"]
        if name not in packages:
            continue
        for extra in (None, *dep.get("extra", [])):
            if (name, extra) in seen:
                continue
            seen.add((name, extra))
            if extra is None:
                shipped[name] = packages[name]["version"]
                pending += packages[name].get("dependencies", [])
            else:
                pending += packages[name].get("optional-dependencies", {}).get(extra, [])
    return shipped


def entries(notes):
    """Split changelog text into its entries: each list item with the lines
    it wraps onto, and each other paragraph."""
    found, current = [], []
    for line in notes.splitlines():
        starts_item = re.match(r"\s*[-*+] ", line) is not None
        if current and (starts_item or not line.strip() or line.startswith("#")):
            found.append(" ".join(current))
            current = []
        if line.strip() and not line.startswith("#"):
            current.append(line.strip())
    if current:
        found.append(" ".join(current))
    return found


def describe(old_lock, new_lock, already_written=""):
    """Return a changelog line for the packages that differ between two
    uv.lock texts, or None when nothing changed. A package is skipped when an
    entry in `already_written` (the Unreleased notes so far) names it
    together with the version that now ships (for a removed package, the
    version that went): someone described that update by hand, usually with
    more to say. The name alone is not enough, because package names are also
    ordinary words ("Fixed the cryptography error ...", "Requests to the
    device ..."), and nor is the name beside some other number, such as a
    base image tag in the same entry.
    """
    old, new = runtime_packages(old_lock), runtime_packages(new_lock)
    written = entries(already_written)

    def mentioned(name):
        spelled = "[-_.]".join(re.escape(part) for part in re.split(r"[-_.]+", name))
        named = re.compile(rf"(?i)(?<![\w-]){spelled}(?![\w-])")
        version = re.escape(new.get(name) or old[name])
        versioned = re.compile(rf"(?<![\w.]){version}(?![\w]|\.\w)")
        return any(named.search(entry) and versioned.search(entry) for entry in written)

    changes = []
    for name in sorted(old.keys() | new.keys()):
        if old.get(name) == new.get(name) or mentioned(name):
            continue
        if name not in old:
            changes.append(f"{name} {new[name]} (new)")
        elif name not in new:
            changes.append(f"{name} (removed)")
        else:
            changes.append(f"{name} {old[name]} to {new[name]}")
    if not changes:
        return None
    return "- Updated the Python packages the add-on ships: " + ", ".join(changes) + "."
