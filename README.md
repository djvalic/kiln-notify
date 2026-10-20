# kiln-notify

A [Kiln OS](https://github.com/djvalic/kiln-os) plugin for Flashforge AD5X
printers: print notifications on your phone or chat, with a camera photo,
through [Apprise](https://github.com/caronc/apprise): Telegram, Discord,
Matrix, ntfy, Pushover, Slack, Home Assistant, e-mail and
[100+ more](https://github.com/caronc/apprise/wiki).

Set up from the console; nothing to edit, no restart.

Needs Kiln OS with plugin API 1.3 or newer (v0.0.6+): the plugin brings its
own Apprise (`python/`) and a Moonraker component
(`moonraker/components/kiln_notify.py`).

## What you get

| Event | Message (with photo) |
|---|---|
| `started` | Started part.gcode |
| `complete` | Finished part.gcode (1h 02m) |
| `error` | Print failed: part.gcode, and Klipper's message |
| `cancelled` | Cancelled part.gcode |
| `paused` | Paused part.gcode, and why (runout, IFS error, ...) |
| `resumed` | Resumed part.gcode |
| `refill` | IFS auto-refill switched slots |
| `interrupted` | At power-on: a print was cut off, `RESUME_INTERRUPTED CONFIRM=1` continues it |
| `shutdown` | Klipper shut down with an error (no photo) |
| progress | Every N % of a print (off until you set `PROGRESS=`) |

## Install

On the printer's touch screen: **Settings > Plugins**, then **Install**
next to **Notifications**. Or in the console (Fluidd or HelixScreen):

    INSTALL_PLUGIN NAME=notify ENABLE=1

That clones it into `/data/ad5x/plugins/notify` and switches it on;
Klipper and Moonraker restart by themselves (Kiln OS v0.0.7 or newer).
Updates: Fluidd > Settings > Software Updates, the screen's **Update**
button, or `UPDATE_PLUGIN NAME=notify`. Removing it: the screen's
**Remove**, or `REMOVE_PLUGIN NAME=notify`.

On Kiln OS v0.0.6, by hand over SSH:

    cd /data/ad5x/plugins
    su klipper -s /bin/sh -c 'git clone https://github.com/djvalic/kiln-notify.git notify'

then `ENABLE_PLUGIN NAME=notify` and reboot once.

## Set up

Add one or more Apprise URLs (the [Apprise wiki](https://github.com/caronc/apprise/wiki)
has the format for each service), then send a test:

    NOTIFY_SETUP URL="tgram://123456789:ABCdef/987654321"
    NOTIFY_SETUP URL="ntfy://ntfy.sh/my-printer-topic"
    NOTIFY_TEST

More settings (any combination):

    NOTIFY_SETUP NAME=AD5X              (in front of every message)
    NOTIFY_SETUP PROGRESS=25            (every 25 %; 0 = off)
    NOTIFY_SETUP PHOTO=0                (no camera photos)
    NOTIFY_SETUP EVENTS=paused=0,started=0
    NOTIFY_SETUP                        (show the settings)
    NOTIFY_SETUP REMOVE=2               (the 2nd URL in that list)
    NOTIFY_SETUP CLEAR=1                (all URLs)

From your own macros or slicer G-code:

    NOTIFY MSG="Bed is hot" PHOTO=0

zMod's `_NOTIFY MSG= PHOTO=` works too.

The URLs are kept in Moonraker's database (namespace `kiln_notify`); the
console only ever shows their beginning. The photo comes from the first
camera (`/webcam/?action=snapshot`); without one, messages go without.

## Files

| File | What |
|---|---|
| `plugin.json`, `plugin.cfg` | Plugin metadata and the console commands |
| `moonraker.conf` | `[kiln_notify]` (option `snapshot_url`) and the update entry |
| `moonraker/components/kiln_notify.py` | The Moonraker component |
| `python/` | Apprise and its libraries, pure Python (`tools/vendor.sh` rebuilds it from `tools/requirements.txt`) |
| `test_kiln_notify.py` | Offline test: sends to a local server through Apprise |

## Licence

GPL-3.0. `python/` holds other projects' libraries under their own licences
(Apprise: BSD-2-Clause; the others MIT, Apache-2.0, BSD, ISC or MPL-2.0; see each
package's `*.dist-info` and `yaml/LICENSE`).
