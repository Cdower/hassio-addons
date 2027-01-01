# Releasing

Each add-on in this repository is versioned and released on its own. A release
covers one add-on only, so shipping a fix for one never republishes another.

## Tag convention

Release tags name the add-on they belong to:

```text
<slug>-v<version>
```

For example `calibre-web-automated-v4.0.6.11` or `acpro-thermostat-v1.0.1`.
The `<slug>` is the `slug:` field from that add-on's `config.yaml`, and
`<version>` must match its `version:` field exactly — the Supervisor pulls the
image tag named by `config.yaml`, so a tag that disagrees with it would publish
images nobody can install. `Deploy` fails the build rather than let that
through.

Version numbers are per add-on and unrelated to each other. Calibre-Web
Automated tracks its upstream release (`4.0.6.x`); AC Pro Thermostat and Homebox
use plain semver.

> Tags from before the repository held more than one add-on are bare
> (`v4.0.6.10`) and all refer to Calibre-Web Automated. They are kept as
> history; new releases must use the prefixed form.

## Cutting a release

1. Run the **Bump** workflow (Actions → Bump → Run workflow) and pick the
   add-on from the dropdown. Leave the version empty to get the next one (see
   [Version numbers](#version-numbers) below), or type one to choose it
   yourself. It opens a PR that sets `version:` in `<addon>/config.yaml` and
   promotes that add-on's changelog: the `## [Unreleased]` heading becomes
   `## [<version>] - <YYYY-MM-DD>`, with a fresh `## [Unreleased]` above it.
2. Review and merge that PR. Check the release notes while you are there —
   the promoted section is published verbatim. If the add-on had nothing
   under `## [Unreleased]`, the PR says so and leaves a placeholder to
   replace.
3. Run the **Release** workflow (Actions → Release → Run workflow) and pick
   the add-on from the dropdown.

Steps 1 and 2 are a convenience; editing `config.yaml` and `CHANGELOG.md` by
hand in an ordinary PR does the same job. Either way the version lands on
`main` before the release is cut, because `config.yaml` is what the Supervisor
reads.

That workflow tags the current `main` commit, publishes a GitHub release with
the changelog section as its notes, and then builds and pushes only that
add-on's images to GHCR — `:<version>` and `:latest`, per architecture.

Tick **dry_run** to see the resolved tag and release notes without creating
anything.

Creating the release by hand instead of running the workflow also works: the
`Deploy` workflow reacts to any published release, and takes the add-on and
version from the tag. Just make sure the tag follows the convention above.

## Version numbers

Bump works out the new version when its version box is left empty:

- An add-on that follows its base image — the image's tag is a release
  version (`v4.1.76`) and the add-on's version is that plus one more number
  (`4.1.76.0`) — moves to the base image's version when that has changed
  since the last release, restarting the last number at 0 (`4.1.70.2` becomes
  `4.1.76.0`). With the same base image, the last number goes up by one
  (`4.1.76.0` becomes `4.1.76.1`). Today that is Calibre-Web Automated.
- Any other add-on has its last number raised by one (`1.0.1` becomes
  `1.0.2`). Today that is AC Pro Thermostat and Homebox.

Type the version instead for anything else, such as a new minor or major
version of AC Pro Thermostat. The run's **dry_run** option shows the version
it would use without opening a PR.

The form itself cannot show the version it will use: GitHub fixes a
workflow's form fields when the workflow file is written, so they cannot be
filled in from `config.yaml`. The run reports it in a notice, and it is in the
PR's title.

## Build provenance

Every image `Deploy` pushes gets a signed [SLSA build provenance
attestation][attest], stored with the repository and pushed to GHCR next to
the image. It ties the image digest to the workflow run, commit and repository
that built it. Check one with the GitHub CLI:

```bash
gh attestation verify oci://ghcr.io/cdower/aarch64-hassio-addon-calibre-web-automated:latest --repo Cdower/hassio-addons
```

The attestation names the image without a tag and pins the digest, so
`:<version>` and `:latest` verify against the same one. Images pushed before
this was added have none.

The provenance records the commit the workflow ran from, so a Deploy run
given a `ref` input that points elsewhere skips the attestation and says so in
a warning. To rebuild an old tag with provenance, pick that tag under **Use
workflow from** instead of filling in `ref`. That runs the tag's own copy of
`Deploy`, so it only attests tags cut after attestation was added.

[attest]: https://github.com/actions/attest

## Republishing without a release

To rebuild and push images without cutting a new release — a base image moved,
or a push failed partway — run the **Deploy** workflow directly (Actions →
Deploy → Run workflow) and pick the add-on from the dropdown. It publishes the
version in that add-on's `config.yaml`; the optional `version` input overrides
it, and the optional `ref` input builds a specific tag or commit rather than
the default branch.

## Letting the Bump workflow open its PR

By default GitHub does not let `GITHUB_TOKEN` open pull requests. Either:

- enable **Settings → Actions → General → Workflow permissions → Allow
  GitHub Actions to create and approve pull requests**, or
- add the `BUMP_TOKEN` secret described below.

With neither, the workflow still pushes the bump branch and starts CI on it,
then finishes with a warning and a link in the job summary that opens the PR
with its title and body already filled in.

The weekly **Tailscale** workflow, which opens PRs that update the Tailscale
client bundled into calibre-web-automated, uses the same token and the same
fallback. Until its PR is open, each scheduled run pushes the branch again and
repeats the link. So do the weekly **Base image** and **Pins** workflows
below.

## Dependency updates

Everything is pinned, and every pin has something that moves it by pull
request:

| Pin | Moved by |
| --- | --- |
| GitHub Actions (commit SHAs) | Dependabot, one grouped PR a week |
| Add-on Python dependencies (`pyproject.toml`, `uv.lock`) | Dependabot |
| The Sleeptracker test environment (`tests/sleeptracker`), and through its test harness the Home Assistant version the tests run on | Dependabot, one grouped PR |
| The Claude Code hooks' test environment (`tests/claude_hooks`) | Dependabot |
| The uv image the two Python add-ons build with | Dependabot, one PR for both Dockerfiles |
| prek, the hook runner | Follows the `j178/prek-action` pin: CI installs the newest prek that action release has a checksum for |
| prek hooks (`prek.toml`) | **Pins** workflow |
| AC Pro Thermostat's Home Assistant base image | **Pins** workflow |
| Calibre-Web NextGen base image | **Base image** workflow |
| The Node and Go images Homebox is built with | Dependabot, one PR |
| Homebox itself, and the base image of its add-on | By hand, see [Homebox updates](#homebox-updates) |
| Bundled Tailscale client | **Tailscale** workflow |
| `cryptography` and `werkzeug` in calibre-web-automated's `test` group | By hand with the base image: CI's build job fails when one is behind the image. Dependabot's security updates also move them, past the image if need be, and CI then warns |

Dependabot and the prek hooks wait a week after a release before proposing
it. `.github/dependabot.yml` has the details.

The **Pins** workflow runs weekly and opens one PR per pin from its own
`deps/` branch. It keeps the Python version of the Home Assistant base image
(move that by hand, together with `.python-version`, `uv.lock` and ruff's
`target-version`), and a newer linter may find new things: fix those on the
PR's branch. The workflow does not replace an open PR that has commits by
anyone else.

The **Dependabot watch** workflow runs the day after Dependabot's weekly
check. It reads `.github/dependabot.yml` and fails if the latest run of any
update failed, or if an update listed there did not run at all in the last 8
days. A failed Dependabot run opens no PR and tells nobody, and neither does
an update that is no longer scheduled, so without this a dependency can stop
receiving updates unnoticed. An update added since the previous week's check
is let off until Dependabot has had a weekly check to run it. When the
workflow fails, open the linked run, fix the cause and re-run that update
from Insights → Dependency graph → Dependabot; for an update that did not
run, check that Dependabot lists it there at all. How the workflow matches
Dependabot's run names to the entries in `dependabot.yml` is described in
`.github/scripts/dependabot-watch.py`.

### Changelog entries for dependency updates

A release's notes should say what it ships differently, dependencies
included:

- The Base image, Tailscale and Pins workflows write their own entry under
  `## [Unreleased]`, and keep it to one line per dependency while several
  updates pile up unreleased.
- Dependabot's PRs do not touch the changelog, and need not. The **Bump**
  workflow compares the add-on's `uv.lock` with the one at the previous
  release tag and adds one line listing every shipped Python package whose
  version changed. Test-only packages are left out.
- If an update changes behaviour, write a proper entry on its PR, naming the
  package and its new version. Bump leaves out a package when an Unreleased
  entry names it together with the version that now ships. A sentence that
  only happens to use the package's name does not count, and neither does an
  entry written for an older version.
- Build-time tools (uv, GitHub Actions, the prek hooks) never reach the image
  and get no entry.

## Base image updates

The weekly **Base image** workflow keeps calibre-web-automated on the newest
Calibre-Web NextGen release. When a newer `vX.Y.Z` tag's image is published
for both architectures, it opens (or refreshes) a PR from `deps/base-image`
that moves the `build.yaml` and `Dockerfile` pins and logs the update under
`## [Unreleased]`. Run it by hand (Actions → Base image → Run workflow) to
check now, or to move to a specific tag.

The add-on overrides files inside the upstream image and relies on its
behaviour, so the PR reports which of those upstream files changed between
the two tags:

- **Nothing changed**: the overrides carry over as they are. Merge once CI is
  green.
- **Something changed** (the title says "needs review"): re-diff and
  re-verify the listed files as `.claude/skills/update-base-image/SKILL.md`
  describes before merging, for example by asking Claude to run
  `/update-base-image` on that branch.

The workflow leaves `version:` alone. After merging, release it as usual:
Bump, which works out `<upstream version>.0` (for example `4.1.58.0`) when its
version is left empty, then Release.

## Homebox updates

No workflow moves these yet. Homebox's releases are at
<https://github.com/sysadminsmedia/homebox/releases>; to move to one:

1. Set `HOMEBOX_VERSION` and `HOMEBOX_SHA256` in `homebox/Dockerfile`; the
   comment above them has the command for the checksum.
2. Push. The build stops if a patch in `homebox/patches` no longer applies,
   and CI then starts the image (`homebox/tests/smoke.sh`) and checks the
   version, the sidebar and that data survives an update. If a patch does not
   apply, look at how [the add-on this one was copied from][app-homebox]
   changed it. New places where Homebox builds an address from the site root
   do not fail anything: after a minor release, click through the sidebar.
   `home-assistant-sign-in.patch` is this repository's own, so nobody else
   updates it. It decides who gets in: when it needs changing, read what
   Homebox changed in `mwAuthToken` and in `LoginOIDC` first. On amd64 CI also
   tries it in a browser (`homebox/tests/sidebar.mjs`).
3. Add a line under `## [Unreleased]` in `homebox/CHANGELOG.md`.

The add-on's base image, `ghcr.io/hassio-addons/base`, is named in
`homebox/build.yaml` and in the Dockerfile's `BUILD_FROM`. Move both together.
A new major version can bring a new Alpine release, and with it newer minor
versions of the packages the Dockerfile installs.

[app-homebox]: https://github.com/hassio-addons/app-homebox

## CI on bump PRs

Merging needs the required `CI` check, and a branch pushed with the default
`GITHUB_TOKEN` triggers no workflow run at all — left alone, a bump PR would
have no check to satisfy and could never merge. So the Bump workflow starts CI
on the branch itself, which is allowed because dispatch events are exempt from
that rule. The run reports against the branch's head commit, which is the PR's
head commit, so the gate still sees it.

That works with no setup. If you would rather have the ordinary flow, add a
repository secret named `BUMP_TOKEN` holding a PAT with `contents:write` and
`pull-requests:write`: the workflow pushes with it instead, CI attaches to the
PR by itself, and the manual dispatch is skipped. The Tailscale, Base image
and Pins workflows use the same secret the same way.

## Guard rails

The release tooling refuses to:

- release an add-on whose `config.yaml` still says `version: "dev"`, the
  local-build placeholder;
- bump to a version that sorts at or before the current one;
- work out the next version of an add-on whose current version has not been
  released, which would skip that version — release it first, or type the
  version;
- bump to an already-released version, or start a bump whose branch is still
  open;
- reuse a tag that already exists — bump the version instead;
- publish a release whose tag version and `config.yaml` version disagree;
- act on a tag that does not name a known add-on.
