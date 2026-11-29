# Daylight Desktop Wallpaper

Daylight is a desktop-first wallpaper dashboard for KDE Plasma. It runs a small
local Python web server and displays the page in KDE's HTML Wallpaper plugin.
The wallpaper combines a daily image, live local time and weather, and a
headline ticker that rotates through independently selected news and deals
feeds.

## Features

- Native Qt 6 desktop settings app for configuring image sources, news feeds
  and languages, weather, and the local server port.
- Browse selected RSS headlines in the desktop app and open articles in the
  default browser.
- Daily images from Wikimedia Commons, NASA, Bing, Flickr, xkcd, and Picsum.
  Select one, several, or all sources; the wallpaper attempts selected sources
  in rotation and skips unavailable feeds.
- Best-effort filtering of images based on source metadata. This cannot detect
  explicit content within an image, and Picsum has no content metadata so it is
  skipped.
- Local weather using coordinates selected in Settings.
- Separately selectable Global, Technology, Australian, Business, Science,
  Sports, Entertainment, Health, Gaming, New Humble Bundles, and Free PC Games
  feeds.
- News headlines in any selected supported language. Humble Bundle and free
  game listings currently come from English-language listings. Free PC game
  listings combine GamerPower with Reddit's r/FreeGameFindings feed.
- Each selected feed scrolls once, pauses briefly at the beginning and end, and
  then fades to the next feed.
- Automatically generated RSS 2.0 and Atom subscription feeds for all selected
  topics or for each selected topic individually. Cached headlines refresh
  about every 15 minutes while the service is running.
- Settings are stored locally in `daylight-settings.json`.

## Requirements

- Linux running KDE Plasma 6.
- The KDE HTML Wallpaper package and Qt WebEngine.
- Python 3, PySide6 (QtCore, QtGui, QtNetwork, and QtWidgets), `curl`,
  `systemd`, `kpackagetool6`, and the KDE Frameworks KPackage runtime.
- Network access to fetch images, news, weather, and game deal feeds.

The server uses Python's standard library. The desktop app uses PySide6, the
Qt 6 Python binding; the installer installs it from the system package manager.

## Installation

From the project directory, run:

```bash
chmod +x install.sh
./install.sh
```

When run in a terminal, setup asks which TCP port to use. Press Enter to keep
the current setting (8080 on a first install), or enter another port from
1024–65535. For unattended setup, choose a port explicitly:

```bash
./install.sh --port 8765
# or
DAYLIGHT_PORT=8765 ./install.sh
```

The installer detects supported Linux distributions and installs their system
packages using the available package manager, including PySide6 for the Qt 6
desktop app. It downloads and installs or upgrades KDE's HTML Wallpaper
package, creates the user service `daylight-wallpaper.service`, enables and
starts it, creates the **Daylight Settings** application-menu launcher in the
**System** category, and checks that the local settings API responds on the
selected port.

Supported package manager families and key packages include:

- Fedora/RHEL (`dnf`): `python3-pyside6`, `kf6-kpackage`,
  `plasma-workspace`, and `qt6-qtwebengine`.
- OpenMandriva (`dnf`): `pyside6-core`, `pyside6-gui`, `pyside6-network`,
  `pyside6-widgets`, `kf6-kpackage`, `plasma-workspace`, and
  `qt6-qtwebengine`.
- Debian/Ubuntu (`apt`): `python3-pyside6.qtcore`,
  `python3-pyside6.qtgui`, `python3-pyside6.qtnetwork`,
  `python3-pyside6.qtwidgets`, `kpackagetool6`, `plasma-workspace`, and
  `qml6-module-qtwebengine`.
- Arch Linux (`pacman`): `pyside6`, `kpackage`, `plasma-workspace`, and
  `qt6-webengine`.
- openSUSE (`zypper`): `python3-pyside6`, `plasma6-workspace`, and
  `qt6-webengine`.

All supported branches also install Python and `curl` as needed. Package
installation may prompt for administrator authentication. The installer checks
that `kpackagetool6` and the PySide6 widgets module are available before
continuing.

If Python 3, PySide6, `curl`, Plasma 6, Qt WebEngine, and `kpackagetool6` are
already installed, skip OS package installation:

```bash
./install.sh --skip-system-packages
```

The installer uses KDE HTML Wallpaper release `v2.5` by default. To choose a
different compatible release:

```bash
HTML_WALLPAPER_VERSION=v2.5 ./install.sh
```

The installer creates
`${XDG_DATA_HOME:-$HOME/.local/share}/applications/daylight-settings.desktop`
with `Categories=System;`, so **Daylight Settings** appears under the **System**
category in KDE's application menu. If the launcher does not show after a
first install, refresh KDE's application cache:

```bash
kbuildsycoca6 --noincremental
```

The launcher is user-local and runs `daylight_app.py` from the project
directory, so keep the project files in place after installation.

## Select Daylight as the wallpaper

The installer installs the wallpaper plugin and starts the server; select the
plugin in Plasma's desktop settings:

1. Open **System Settings → Wallpaper** (or right-click the desktop and open
   **Configure Desktop and Wallpaper**).
2. Select **HTML Wallpaper**.
3. Set its page URL to `http://127.0.0.1:<port>/`, using the port selected
   during setup (8080 by default).
4. Apply the change.

The service starts automatically with the user's systemd session. It listens
only on the local computer at `127.0.0.1` on the selected port.

## Settings

Launch **Daylight Settings** from the **System** category in the application
menu. The **Settings** tab edits the same saved wallpaper preferences and
server port as the web settings page. The **RSS headlines** tab displays
headlines from the currently selected aggregate feed or any selected topic;
double-click a headline to open its article in the default browser. The app
uses the local Daylight service and requires it to be running.

Open `http://127.0.0.1:<port>/settings.html` to configure Daylight, replacing
`<port>` with the selected port. Saved settings are picked up automatically by
the wallpaper.

### Local server port

The **Local server** card accepts ports from 1024 to 65535. Saving a different
port restarts the server and redirects Settings to its new address. Since
Plasma's HTML Wallpaper plugin stores its own page URL, also update that URL in
**System Settings → Wallpaper** to `http://127.0.0.1:<new-port>/`.

### Image of the day

Choose any combination of Wikimedia Commons, NASA, Bing, Flickr, xkcd, and
Picsum. Daylight tries selected sources in rotation and falls through to other
selected sources when an image source is unavailable. Content filtering is
best-effort and based on descriptive feed metadata; it cannot guarantee that an
image itself is safe.

### News feeds and languages

Select one or more feeds and one or more headline languages. Each selected feed
is shown separately, and the ticker heading changes to reflect the current
feed. Humble Bundle and Free PC Games are English-language listings; language
selection applies to the news feeds.

The Free PC Games feed combines active PC giveaways from GamerPower with
PC-specific listings from Reddit's `r/FreeGameFindings`. Each provider is
retrieved independently, so a temporary outage from one source does not hide
results from the other.

The **RSS and Atom subscriptions** list in Settings provides links for the
combined selected feeds and separate feeds for each selected topic. The URLs
are available at `/feeds/rss.xml` and `/feeds/atom.xml` for the combined
feeds, or `/feeds/<topic>.rss` and `/feeds/<topic>.atom` for individual topics
(for example, `/feeds/technology.rss`). Feeds are generated locally from the
selected topics and languages, refreshed on startup, after settings are saved,
and about every 15 minutes. Cached headlines remain available if a news source
is temporarily unreachable. The feed URLs use the configured local server
port and are reachable only from this computer while the Daylight service is
running. Cached headlines are stored in
`${XDG_CONFIG_HOME:-$HOME/.config}/daylight-wallpaper/news-feeds.json`.

### Local weather

Enable or disable weather, choose the location using the browser's location
prompt, or enter latitude and longitude manually. A location label is optional.
Coordinates are saved locally and used to request weather.

## Service management

Update Daylight from the GitHub `origin` remote:

```bash
./update.sh
```

The updater stops the user service, backs up customized settings to
`${XDG_CONFIG_HOME:-$HOME/.config}/daylight-wallpaper/backups`, and saves
uncommitted tracked and untracked application changes in a Git stash. It then
fetches GitHub and replaces the current branch with the fetched version,
imports and migrates the settings to the current schema version, and starts the
service. If settings cannot be migrated automatically, the setup script asks
for the required values while using imported settings as defaults. Run
`./setup_settings.py --import /path/to/old-settings.json` to retry an import or
repair settings manually. Previous commits are preserved under
`refs/daylight-update-backups/`, and local application changes remain in the
reported Git stash. If an update fails, the updater restores the settings and
attempts to start the service.

The settings JSON includes a `settingsVersion` field. Older unversioned
settings are migrated automatically when possible; the original JSON backup is
kept in the backups directory. If a newer schema adds required settings that
are absent from the imported file, the setup script prompts for those values
and uses their defaults as suggestions.

Check service status:

```bash
systemctl --user status daylight-wallpaper.service
```

The current port is stored in
`${XDG_CONFIG_HOME:-$HOME/.config}/daylight-wallpaper/server.json`.

Restart or stop the service:

```bash
systemctl --user restart daylight-wallpaper.service
systemctl --user stop daylight-wallpaper.service
```

View service logs:

```bash
journalctl --user -u daylight-wallpaper.service
```

Use the **Refresh wallpaper now** button in Settings to request an immediate
wallpaper refresh.

## Uninstallation

Stop and disable the service, then remove its unit:

```bash
systemctl --user disable --now daylight-wallpaper.service
rm "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/daylight-wallpaper.service"
rm "${XDG_DATA_HOME:-$HOME/.local/share}/applications/daylight-settings.desktop"
systemctl --user daemon-reload
kbuildsycoca6 --noincremental
```

To also remove KDE's HTML Wallpaper plugin:

```bash
kpackagetool6 --type Plasma/Wallpaper --remove de.unkn0wn.htmlwallpaper
```

The project's files and `daylight-settings.json` are not removed by these
commands.
