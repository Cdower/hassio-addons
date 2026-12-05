"""Check an add-on's `test` dependency pins against its built image.

Usage: check-image-pins.py <addon>/pyproject.toml <packages.txt>

<packages.txt> lists the image's Python packages, one `name==version` per
line. Every `name==version` requirement in the `test` dependency group that
the image also ships is compared with the version the image has; packages the
image does not ship (pytest, say) are test-only and are skipped.

A pin older than the image's version has fallen behind a base image update
and is an error: the script exits non-zero, with one GitHub error annotation
per such pin. A pin newer than the image's version is allowed, because that is
where a Dependabot security update leaves it when the image still ships a
version with a known advisory. It gets a warning annotation instead, since the
tests then no longer run on what the image has and the image still carries
the older version. Used by .github/workflows/ci.yaml.
"""

import re
import sys
import tomllib


def normalise(name: str) -> str:
    """Return the PEP 503 form of a package name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def release(version: str) -> tuple[int, ...] | None:
    """Return a plain release version (`43.0.3`) as numbers to compare, or
    None for anything else (a pre-release, a local version), which is then
    only ever compared for equality."""
    if re.fullmatch(r"[0-9]+(\.[0-9]+)*", version) is None:
        return None
    numbers = [int(part) for part in version.split(".")]
    while len(numbers) > 1 and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


pyproject, packages = sys.argv[1:]

shipped = {}
with open(packages, encoding="utf-8") as handle:
    for line in handle:
        name, _, version = line.strip().partition("==")
        if version:
            shipped[normalise(name)] = version

with open(pyproject, "rb") as handle:
    group = tomllib.load(handle).get("dependency-groups", {}).get("test", [])

mismatches = 0
checked = 0
for requirement in group:
    match = re.fullmatch(
        r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([^\s;]+)\s*(?:;.*)?", str(requirement)
    )
    if match is None:
        continue
    name, pinned = normalise(match.group(1)), match.group(2)
    if name not in shipped:
        print(f"{name}: not in the image, test-only")
        continue
    checked += 1
    image = shipped[name]
    ours, theirs = release(pinned), release(image)
    if image == pinned or (ours is not None and ours == theirs):
        print(f"{name}: {pinned} matches the image")
    elif ours is not None and theirs is not None and ours > theirs:
        print(
            f"::warning file={pyproject}::The test group pins {name}=={pinned}, ahead "
            f"of the {image} the image ships, so the tests do not run on the image's "
            f"version. If a security update moved the pin, the image still has the "
            f"older version until its base image moves."
        )
    else:
        mismatches += 1
        print(
            f"::error file={pyproject}::The test group pins {name}=={pinned}, but the "
            f"image ships {image}. Move the pin and run `uv lock`."
        )

if checked == 0:
    sys.exit(f"::error file={pyproject}::No test group pin matches a package in the image")
sys.exit(1 if mismatches else 0)
