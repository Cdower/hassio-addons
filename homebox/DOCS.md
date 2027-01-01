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

Open Homebox from the sidebar and you are in. Whoever is signed in to Home
Assistant is signed in to Homebox as well, with an account that is made the
first time they open it. Everybody shares one inventory. See
[Signing in with Home Assistant](#signing-in-with-home-assistant).

You can turn [`allow_registration`](#option-allow_registration) off right away.
It is only there for accounts that do not come from Home Assistant, and leaving
it on means anybody who can reach this app can make themselves one.

With [`home_assistant_sign_in`](#option-home_assistant_sign_in) off, Homebox
starts with no accounts at all. Its first screen offers to register one, and
the account you make there owns the inventory. Turn `allow_registration` off
after that, and invite everybody else from inside Homebox.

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
home_assistant_sign_in: true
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

### Option: `home_assistant_sign_in`

Signs people in to Homebox as their Home Assistant user when they open it from
the sidebar, and is `true` by default. Only Home Assistant administrators can
change the options of an add-on.

See [Signing in with Home Assistant](#signing-in-with-home-assistant) for what
it does, and for what to do before you turn it off.

### Option: `allow_registration`

Lets anybody who can reach this app create an account, and is `true` by
default.

It has to be on to make an account with a password, unless the person has an
invitation. Turn it off once you have the ones you need. Homebox is not built to be a public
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

## Signing in with Home Assistant

With [`home_assistant_sign_in`](#option-home_assistant_sign_in) on:

- The first time somebody opens Homebox from the sidebar, they get an account
  with their name from Home Assistant. It belongs to their Home Assistant user,
  not to the name, so renaming either one changes nothing.
- Everybody shares one inventory: the oldest one in Homebox, or a new one if
  there is none. If you had one before you turned this on, that is the one your
  whole household gets to see and edit.
- The first person to open Homebox, and every Home Assistant administrator, is
  an owner of that inventory and can rename it and decide who is in it. Nobody
  can delete it while the option is on. Everybody else is a member and can change what is in it. Taking away
  somebody's administrator rights in Home Assistant does not change this.
- Somebody an owner removed from the inventory, and who is in no other, is not
  signed in anymore and gets the login page. Homebox cannot add them back; they
  need an account with a password, made with an invitation.
- Signing out of Homebox shows its login page, where you can use an account that
  does not come from Home Assistant, or continue with Home Assistant. The
  account of another Home Assistant user does not work there.

It only works in the sidebar. With [direct access](#direct-access) nobody can
tell who is signed in to Home Assistant, so Homebox asks for an email address
and password there, and accounts made by Home Assistant have none to start with.
To use yours there, open your profile in Homebox from the sidebar and choose
"Change Password", leaving the current one empty. Your email address is on the
same page. It is made up (`<username>@home-assistant.invalid`), because Home
Assistant does not know your real one, so a forgotten password cannot be reset
by mail. Just open Homebox from the sidebar again.

### Turning it off

Homebox then asks everybody for an email address and password, in the sidebar
too. Nothing is deleted: the accounts and the inventory stay, and turning the
option back on brings everything back as it was. But everybody who was signed
in by Home Assistant is signed out, and an account that has no password cannot
be used in the meantime.

So have at least one owner of the inventory set a password first, as described
above. API keys that people made keep working until they expire or are deleted.

It takes Home Assistant Supervisor 2026.10.4 or newer. Older ones let any Home
Assistant user claim to be an administrator, so the option does nothing there:
Homebox asks for a password, and the log of the add-on says why.

## Direct access

By default this app is only reachable through Home Assistant's Ingress, in a
panel on the sidebar, and nothing is exposed to your network.

Set a port for "Web interface & API" in the "Network" section of the app
configuration to expose it. You need this for anything that is not a browser
sitting in front of Home Assistant: a phone scanning the QR code on a label, a
reverse proxy of your own, or a script talking to the API.

Homebox has its own accounts and its own login screen, which is what guards that
port. [Signing in with Home Assistant](#signing-in-with-home-assistant) does not
work there. Turn on [`ssl`](#option-ssl) if you expose it
to anything you do not trust.

## About Ingress and Homebox

Homebox expects to own the whole domain it is served from. Ingress gives it a
path inside Home Assistant's instead, so out of the box the panel would load
and then ask Home Assistant for Homebox's files rather than asking Homebox.

This app makes it work anyway. The frontend is built from source here, so two
small patches for this go on along the way: one adds a plugin that points Homebox's API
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
1. Install this add-on, open it from the sidebar, and leave its collection
   empty. That collection is the one everybody shares. With
   [`home_assistant_sign_in`](#option-home_assistant_sign_in) off, register an
   account first.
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
