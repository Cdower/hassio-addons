# Cdower's Home Assistant Add-ons

A small collection of Home Assistant add-ons I maintain.

## Add this repository to Home Assistant

Click the button below, or copy the URL below into Settings → Add-ons → Add-on Store → ⋮ → Repositories.

[![Add to Home Assistant][add-repo-shield]][add-repo-url]

```text
https://github.com/Cdower/hassio-addons
```

## Add-ons

| Add-on                    | Description                                                                     | Docs                                                                              |
| ------------------------- | ------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| **AC Pro Thermostat**     | Local control of the AC Pro X/XB-Series smart communicating touchscreen control | [README](acpro-thermostat/README.md) · [DOCS](acpro-thermostat/DOCS.md)           |
| **Calibre-Web Automated** | Self-hosted ebook library with automatic ingest, conversion, and metadata       | [README](calibre-web-automated/README.md) · [DOCS](calibre-web-automated/DOCS.md) |
| **Homebox**               | Inventory and organization system for the things in your home                    | [README](homebox/README.md) · [DOCS](homebox/DOCS.md)                             |

## Integrations

This repository also carries a custom integration, installable with
[HACS](https://hacs.xyz) by adding this repository URL as a custom repository
of type *Integration*.

| Integration                   | Description                                                                         | Docs                                                  |
| ----------------------------- | ----------------------------------------------------------------------------------- | ----------------------------------------------------- |
| **Tempur-Pedic Sleeptracker** | Bed-frame control, room environment and nightly sleep data for Tempur Ergo smart bases | [README](custom_components/sleeptracker/README.md) |

## Contributing

Install the git hooks once per clone so secrets and lint problems are caught
before they are committed or pushed:

```bash
prek install
```

[prek](https://prek.j178.dev) runs the hooks in `prek.toml` (secret scanning,
linters, formatters); CI runs them too, so nothing depends on the hooks being
installed.

In Claude Code sessions, `.claude/settings.json` blocks Claude from running
`git commit` or `git push` with `--no-verify`, which would skip them.

## Releasing

Each add-on is versioned and released on its own, tagged `<slug>-v<version>`.
See [RELEASING.md](RELEASING.md).

## Support

Open an issue at <https://github.com/Cdower/hassio-addons/issues>.

## License

MIT — see [LICENSE.md](LICENSE.md). Bundled upstream applications retain their own licenses (Calibre-Web Automated is GPL-3.0, Homebox is AGPL-3.0). The Homebox add-on started as a copy of the Home Assistant Community Apps one and keeps its copyright notice in [homebox/LICENSE.md](homebox/LICENSE.md).

[add-repo-shield]: https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg
[add-repo-url]: https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FCdower%2Fhassio-addons
