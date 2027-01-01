# Changelog

## [Unreleased]

## [1.0.0] - 2026-12-31

First release, with Homebox [0.27.1][homebox-0.27.1].

### Added

- The Homebox add-on from the Home Assistant Community Apps, copied from its
  development version of December 31, 2026 (commit
  [`ea0e0a5`](https://github.com/hassio-addons/app-homebox/tree/ea0e0a5/homebox)).
  The Community Apps' own 0.1.0 release has Homebox 0.26.2; since then Homebox
  0.27.0 fixed 15 security issues, and 0.27.1 is a security release as well.
- Opening Homebox from the sidebar signs people in as their Home Assistant
  user, and they all share one inventory. The option `home_assistant_sign_in`
  turns it off. The Community Apps add-on does not have this.

### Fixed

Compared to the Community Apps add-on:

- One person getting their password wrong in the sidebar no longer locks
  everybody else out. Homebox took all of them for the same address.
- A mail option left empty is no longer passed to Homebox as the word `null`.
  The log says which one is missing.

### Changed

Compared to the Community Apps add-on:

- Everybody sees Homebox in the sidebar, not only administrators.
- The Homebox source is verified against a pinned checksum, and the Node and
  Go images it is built with are pinned by digest.
- pnpm is the version Homebox's `package.json` names, not a separate pin.
- The Alpine packages are pinned to their minor version, so that a fixed
  build of one does not break the add-on's build.

[homebox-0.27.1]: https://github.com/sysadminsmedia/homebox/releases/tag/v0.27.1
