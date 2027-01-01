# Home Assistant Add-on: Homebox

[Homebox][homebox] is an inventory system for the things in your house. It
keeps a record of what you own, where you put it, what it cost and what it is
worth now, and it is built for a household rather than for a warehouse.

Items live in locations, locations nest inside each other, and anything can be
labelled. A thing gets a photo, the receipt, the manual, the serial number, a
warranty date and whatever custom fields you want on it. From there it is
searchable, which is the whole point: the answer to "which box in the loft has
the camping stove in it" is a search away rather than an afternoon.

It also keeps maintenance logs against an item, so the boiler service and the
lawnmower blade change have somewhere to live, and it can print sheets of
labels with QR codes to stick on the boxes themselves.

## Installation

1. Add this repository to Home Assistant: Settings → Add-ons → Add-on Store →
   ⋮ → Repositories, then `https://github.com/Cdower/hassio-addons`.
1. Install the "Homebox" add-on. If the Community Apps repository is in your
   store too, pick the one listed under Cdower's Home Assistant Add-ons.
1. Start it and check its log to see if everything went well.
1. Click "OPEN WEB UI" to open the Homebox web interface.

The first start creates the database before Homebox begins listening.

## Logging in for the first time

Homebox ships with no accounts at all. The first screen offers to register one,
and the account you make there is the administrator of your inventory.

Once you have it, turn [`allow_registration`](#option-allow_registration) off.
It is on by default only so that the first account can be made; leaving it on
means anybody who can reach this app can make themselves one. Everybody else in
the house is invited from inside Homebox instead.

## Filling it up

Start with locations, since everything else hangs off them. They nest, so
"House" > "Loft" > "Box 4" works the way you would expect, and an item can be
moved between them later.

Items can be added one at a time, imported from a CSV file, or created by
scanning a barcode, which looks the product up and fills in what it can. The
importer is the one to reach for if you already keep a spreadsheet of this
stuff.

Labels are worth setting up early. Homebox generates sheets of QR code labels
from the tools page; stick one on a box, scan it later, and you land on that
box's contents. See [Known quirks](#known-quirks) for which address ends up in
those codes.

## Configuration

**Note**: _Remember to restart the app when the configuration is changed._

Example app configuration:

```yaml
log_level: info
allow_registration: false
auto_increment_asset_id: true
max_upload_size: 25
ssl: true
certfile: fullchain.pem
keyfile: privkey.pem
```

**Note**: _This is just an example, don't copy and paste it! Create your own!_

Most of what Homebox does is configured from inside Homebox itself. The options
below are the ones that have to be settled before it starts.

### Option: `log_level`

The `log_level` option controls the level of log output by the app and can be
changed to be more or less verbose, which might be useful when you are dealing
with an unknown issue. Possible values are:

- `trace`: Show every detail, like all called internal functions.
- `debug`: Shows detailed debug information.
- `info`: Normal (usually) interesting events.
- `notice`: Normal but significant events.
- `warning`: Exceptional occurrences that are not errors.
- `error`: Runtime errors that do not require immediate action.
- `fatal`: Something went terribly wrong. App becomes unusable.

Please note that each level automatically includes log messages from a more
severe level, e.g., `debug` also shows `info` messages. By default, the
`log_level` is set to `info`, which is the recommended setting unless you are
troubleshooting.

Homebox has fewer levels of its own, so `notice` is folded into `info`.

### Option: `base_url`

The address this app is reached at from the outside, for example
`https://homebox.example.com`.

Homebox has no way of working this out on its own, and uses it for the links in
the mail it sends. Leave it empty when you only use this app from your own
network and do not send mail from it.

### Option: `allow_registration`

Lets anybody who can reach this app create an account, and is `true` by
default.

It has to be on to make the first account, since Homebox creates none of its
own. Turn it off once you have one. Homebox is not built to be a public
website, and an open registration form on a port you have forwarded is an open
door.

### Option: `auto_increment_asset_id`

Gives every new item the next number in sequence, and is `true` by default.

Those numbers are what the printed labels carry, so leave this on unless you
already have a numbering scheme of your own that you would rather keep.

### Option: `max_upload_size`

The largest single file that can be attached to an item, in megabytes, and is
`10` by default.

Photographs straight off a modern phone are regularly larger than that, so
raise it if attaching one fails.

### Option: `smtp_host`

The mail server used to send password resets and invitations, for example
`smtp.example.com`.

Homebox needs the sender, username and password below as well, and sends no
mail while one of them is empty.

Leave it empty to switch email off entirely. Homebox works fine without it; you
just hand out passwords yourself, and a forgotten one is reset from the command
line rather than by mail.

### Option: `smtp_port`

The port of the mail server, usually `587`.

### Option: `smtp_from`

The address the mail from this app is sent from.

### Option: `smtp_user`

The username for the mail server, usually the same as the sender address.

### Option: `smtp_password`

The password that goes with the SMTP username.

### Option: `ssl`

Enables/Disables SSL (HTTPS) on the web interface. Set it `true` to enable it,
`false` otherwise.

**Note**: _The SSL settings only apply to [direct access](#direct-access) and
have no effect on the Ingress service._

Leave this off when something else in front of this app, such as the
[NGINX Proxy Manager app][nginx-proxy-manager], is already terminating TLS.

### Option: `certfile`

The certificate file to use for SSL.

**Note**: _The file MUST be stored in `/ssl/`, which is the default_

### Option: `keyfile`

The private key file to use for SSL.

**Note**: _The file MUST be stored in `/ssl/`, which is the default_

## Direct access

By default this app is only reachable through Home Assistant's Ingress, in a
panel on the sidebar, and nothing is exposed to your network.

Set a port for "Web interface & API" in the "Network" section of the app
configuration to expose it. You need this for anything that is not a browser
sitting in front of Home Assistant: a phone scanning the QR code on a label, a
reverse proxy of your own, or a script talking to the API.

Homebox has its own accounts and its own login screen, so that port is guarded
the same way the Ingress panel is. Turn on [`ssl`](#option-ssl) if you expose it
to anything you do not trust.

## About Ingress and Homebox

Homebox expects to own the whole domain it is served from. Ingress gives it a
path inside Home Assistant's instead, so out of the box the panel would load
and then ask Home Assistant for Homebox's files rather than asking Homebox.

This app makes it work anyway. The frontend is built from source here, so two
small patches go on along the way: one adds a plugin that points Homebox's API
at the path Ingress handed out, and one fixes the addresses the browser
resolves by itself, where no plugin can reach. NGINX writes that path into the
page per request, and Nuxt reads it back at runtime.

The practical consequences are in [Known quirks](#known-quirks): a couple of
things that build a link out of the browser's address bar assume Homebox owns
the whole domain, and those are worth reaching through
[direct access](#direct-access) instead.

## Backups

This app is backed up cold, which means Home Assistant stops it for the moment
it takes to copy the database. A SQLite database copied while it is being
written to can come back subtly broken, and an inventory is the sort of thing
you only discover is damaged when you go looking for something in it.

Everything Homebox owns is in that backup: the database, and every photo,
receipt and manual attached to an item. Homebox can also export a collection of
its own, from inside the app, which is the format to use for moving to a
different Homebox installation rather than restoring this app where it stands.

## Moving from or to another Homebox

Home Assistant gives every add-on a data directory of its own, so this add-on
does not see what another Homebox has stored, the Community Apps one included,
and uninstalling either deletes its data. Moving is by hand, one collection at
a time:

1. In the old Homebox, open Tools, create a backup of the collection and
   download the zip. Homebox 0.26.2 makes one backup per start, so restart it
   if the next one fails.
1. Install this add-on, register an account, and leave its collection empty.
1. Restore the zip into that empty collection, on the same page.
1. Check the result, attachments included, before you uninstall the old one.

Accounts, API keys and the add-on's options are not in the zip, so set
those up again. Printed QR codes keep the address they were printed with.
Homebox upgrades its database when it starts a newer version and cannot go
back, so move to the same version or a newer one.

## Known quirks

- The QR codes on printed labels carry the address the browser was at when you
  printed them. From the Ingress panel that is a Home Assistant address, which
  needs an active Home Assistant session in whatever scans it, and a phone
  camera pointed at a box in the loft usually has none. Print labels through
  [direct access](#direct-access) when you want them to work from anything.
- Homebox cannot be installed as a progressive web app, and this build ships no
  service worker. A service worker registered under an Ingress path caches an
  app that is not where it thinks it is, which goes wrong in ways that are hard
  to clear. Reach it through [direct access](#direct-access) to install it on a
  phone.
- In the Ingress panel, things without a photo show a broken image on the cards
  of the search page, where Homebox's own placeholder should be. Homebox asks
  for it at the site root, and none of the patches cover it. It is only the
  looks: photos you add do show, and so does the placeholder with
  [direct access](#direct-access).
- Thumbnails are made for photos in the formats phones actually produce, HEIC
  among them, but the original file is what gets stored and handed back on
  download.

## Support

Open an issue at <https://github.com/Cdower/hassio-addons/issues>. The
[changelog](https://github.com/Cdower/hassio-addons/blob/main/homebox/CHANGELOG.md)
lists what each version changed.

## Authors & contributors

This add-on is a copy of the [Homebox add-on][app-homebox] of the Home
Assistant Community Apps, by [Franck Nijhof][frenck] and its
[contributors][contributors].

## License

MIT License

Copyright (c) 2026 Franck Nijhof

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

[app-homebox]: https://github.com/hassio-addons/app-homebox
[contributors]: https://github.com/hassio-addons/app-homebox/graphs/contributors
[frenck]: https://github.com/frenck
[homebox]: https://homebox.software/
[nginx-proxy-manager]: https://github.com/hassio-addons/app-nginx-proxy-manager
