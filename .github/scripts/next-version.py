"""Print the version an add-on's next release gets when nobody names one.

Reads ADDON from the environment and works from two pins in that add-on:
`version:` in <addon>/config.yaml and the BUILD_FROM ARG in <addon>/Dockerfile.

An add-on follows its base image when that image's tag is a release version
(`v4.1.76`) and the add-on's own version is that version plus one more number
(`4.1.76.0`), the add-on's own revision of it. For such an add-on:

- the base image moved since the last release: its version with the revision
  restarted at 0 (`4.1.70.2` on `v4.1.76` gives `4.1.76.0`);
- the base image is the same: the next revision (`4.1.76.0` gives `4.1.76.1`).

Any other add-on gets its last number raised by one (`1.0.1` gives `1.0.2`).

Exits with a GitHub error annotation when there is no safe answer: a version
that is not plain dotted numbers (`dev`, a pre-release), or a base image older
than the version it would replace. Used by .github/workflows/bump.yaml.
"""

import os
import re
import sys

addon = os.environ["ADDON"]


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def numbers(version):
    """Return a plain dotted version (`4.1.76`) as a list of numbers, or None
    for anything else."""
    if re.fullmatch(r"[0-9]+(\.[0-9]+)*", version) is None:
        return None
    return [int(part) for part in version.split(".")]


def dotted(parts):
    return ".".join(str(part) for part in parts)


config = os.path.join(addon, "config.yaml")
line = re.search(r'(?m)^version:[ \t]*(["\']?)([^"\'\n]*)\1[ \t]*$', read(config))
if line is None:
    sys.exit(f"::error::No 'version:' line found in {config}")
current = line.group(2)
parts = numbers(current)
if parts is None:
    sys.exit(
        f"::error::{addon} is at '{current}', which has no obvious successor. "
        "Run Bump again and fill in the version."
    )

# Only a `v`-prefixed tag counts as a release the add-on can follow: a bare
# one (`alpine:3.22`) names a platform, not a version of the add-on's content.
base = None
dockerfile = os.path.join(addon, "Dockerfile")
if os.path.exists(dockerfile):
    pin = re.search(r'(?m)^ARG BUILD_FROM="[^":]+:v([^"@]+)(?:@[^"]+)?"$', read(dockerfile))
    if pin is not None:
        base = numbers(pin.group(1))

if base is not None and len(parts) == len(base) + 1:
    followed = parts[:-1]
    if followed == base:
        parts[-1] += 1
    elif followed < base:
        parts = [*base, 0]
    else:
        sys.exit(
            f"::error::{addon} is at {current}, but its base image is the older "
            f"v{dotted(base)}, so the next version is not a step forward. "
            "Run Bump again and fill in the version."
        )
else:
    parts[-1] += 1

print(dotted(parts))
