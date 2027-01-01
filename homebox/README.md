# Home Assistant Add-on: Homebox

Inventory and organization system for the things in your home.

## About

[Homebox][homebox] is an inventory system for the things in your house. It
keeps a record of what you own, where you put it, what it cost and what it is
worth now, and it is built for a household rather than for a warehouse. Items
get photos, receipts, manuals, warranty dates and maintenance logs, and it
prints QR code labels for the boxes they live in.

It opens in the Home Assistant sidebar, where everybody in the house is signed in
with their Home Assistant login and shares one inventory. It keeps its network port closed unless you open it.

## Where this comes from

This is a copy of the [Homebox add-on][app-homebox] from the Home Assistant
Community Apps by [Franck Nijhof][frenck], taken from
[commit `ea0e0a5`][commit] of December 31, 2026. The patches that
make Homebox work in the sidebar are unchanged from there. What differs:

- People are signed in as their Home Assistant user, which an option turns off,
  and everybody gets the sidebar panel instead of only administrators.
- In the sidebar, failed logins are limited per person. In the original
  everybody shares one limit, so one person's wrong passwords lock out the
  rest.
- Mail options left empty stay unset, instead of reaching Homebox as the word
  `null`.
- It moves to a new Homebox release without waiting for the original's own
  release.
- The Homebox source is checked against a pinned checksum, and the images it
  is built with are pinned by digest.
- pnpm is the version Homebox itself asks for, and the Alpine packages are
  pinned to their minor version.
- CI starts each image and tests it (`tests/smoke.sh`).

The two are separate add-ons to Home Assistant, each with its own data. See
[DOCS.md](DOCS.md#moving-from-or-to-another-homebox) for moving between them.

## Installation

1. Add this repository to Home Assistant (Settings → Add-ons → Add-on Store →
   ⋮ → Repositories).
2. Install **Homebox**, start it, and check the log.
3. Open the web UI from the sidebar. It signs you in, so you can turn
   `allow_registration` off.

Full configuration reference: [DOCS.md](DOCS.md).

## Support

Open an issue at <https://github.com/Cdower/hassio-addons/issues>. Please do
not take problems with this copy to the Community Apps.

## License

The add-on is MIT, copyright Franck Nijhof — see [LICENSE.md](LICENSE.md).
Homebox is AGPL-3.0. The image contains Homebox built from
[its published source][source] with the changes in [patches](patches) applied;
the [Dockerfile](Dockerfile) names the exact version.

[app-homebox]: https://github.com/hassio-addons/app-homebox
[commit]: https://github.com/hassio-addons/app-homebox/tree/ea0e0a5/homebox
[frenck]: https://github.com/frenck
[homebox]: https://homebox.software/
[source]: https://github.com/sysadminsmedia/homebox
