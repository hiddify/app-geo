# App preset format

One JSON file per app: `apps/<name>.json`. The exact rules are in `apps/_schema.json`; `tool/validate.py` checks every file.

## Example

```json
{
  "name": "Telegram",
  "tags": ["messenger"],
  "icon": "<base64 SVG or PNG>",
  "windows": {
    "processNames": ["Telegram.exe", "TelegramWidgetHelper.exe"]
  },
  "macos": {
    "bundleIds": ["ru.keepcoder.Telegram", "com.tdesktop.Telegram"],
    "processNames": ["Telegram", "TelegramShare", "CallsMediaHelper"]
  },
  "linux": {
    "flatpakIds": ["org.telegram.desktop"],
    "snapNames": ["telegram-desktop"],
    "processNames": ["Telegram", "telegram-desktop"]
  },
  "network": {
    "ruleSets": [
      "https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-telegram.srs",
      "https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/sing/geo/geoip/telegram.srs"
    ],
    "domains": [],
    "ipCidrs": [],
    "removedDomains": [],
    "removedIpCidrs": []
  },
  "todo": []
}
```

## Fields

**One fixed template.** A file has a block only for the platforms the app is on (`windows`, `macos`,
`linux`), and `network` unless the app has no fixed domains (see Rules). Inside a block every field is always
there. A field with no data is an empty list, never left out, and its name is in `todo`. `name`, `tags`, `icon` and
`todo` are always there (`icon` an empty string when none is found yet). Every value except `name` and `icon` is a
list: one app can have several ids (a suite, a beta build, a direct-download build).

| Field | Meaning |
|---|---|
| `name` | The app's name. It is also the id and the file name. |
| `tags` | Tags from `_tags.json`: at least one category, plus a region tag (e.g. `region:ir`) only when the app is used mostly in that region. No region tag means worldwide. |
| `icon` | The app's real icon, base64, as a PNG up to 128 px: from its store (Google Play, Cafe Bazaar, Myket), Flathub, the Microsoft Store, Apple's App Store or its own site. A Simple Icons SVG (the brand's one-color mark) only when none of those has the app. |
| `windows.processNames` | Program file names on Windows, helpers included (e.g. `chrome.exe`). |
| `macos.bundleIds` | Bundle ids, used to tell whether the app is installed. A suite lists each of its apps. |
| `macos.processNames` | Program names on macOS, helpers included (e.g. `Google Chrome Helper (Renderer)`). |
| `linux.flatpakIds` | Flatpak app ids. |
| `linux.snapNames` | Snap names. |
| `linux.processNames` | Program names when installed as a regular package. |
| `network.ruleSets` | Links to ready sing-box rule sets (`.srs`) of the app's domains and IP ranges. Domains come from SagerNet/sing-geosite (else MetaCubeX/meta-rules-dat), IP ranges from MetaCubeX/meta-rules-dat (else Chocolate4U/Iran-sing-box-rules). A file holds domain rules, IP rules or both, and the core tells them apart, so one list holds them all. An app with no ready rule set has `network.ruleSets` in its `todo`. |
| `network.domains`, `network.ipCidrs` | Domains (each with its subdomains) and IP ranges the app uses that its rule sets lack: an edit a user sent and that was accepted. Empty when there is none, and never in `todo`. |
| `network.removedDomains`, `network.removedIpCidrs` | Entries of the rule sets that don't belong to the app, taken out when the rule sets are compiled, so the `.srs` files stay untouched. Exactly as the rule set lists them. Empty when none. |
| `todo` | Names of the fields still missing or unconfirmed, e.g. `icon`, `network.ruleSets`, `linux.processNames`. See **The todo contract**. |

## Android

Android isn't here: it has its own list (hiddify/Android-GFW-Apps), with auto selection by region. The Android
stores are still read when collecting, but only to find icons and names.

## The todo contract

Everyone who edits these files, person or model, keeps to it:

- **`todo` names every field that isn't settled:** an empty field (no data found yet), and a filled field whose values
  aren't confirmed (a guess, a program name another app may share, a value seen on one install only). `validate.py`
  refuses an empty field that `todo` doesn't name.
- **The app treats every value as accurate.** It never reads `todo`, and the build leaves it out of what the app
  downloads. A value that isn't right yet still routes, so a doubtful value goes in only with its field in `todo`.
- **Confirming a field means taking it out of `todo`,** in the same change that confirms its values (say how, in the
  commit or the issue: seen on which install, which version).
- **Filling an empty field keeps it in `todo` until it is confirmed** the same way.
- Users complete the list: their shared apps and edits arrive as issues; an accepted one goes into the file, with its
  field in `todo` until someone confirms it.

## Rules

- **Platforms come from the blocks.** An app shows on a platform when its file has that platform's block. There is
  no platform tag.
- **iOS has no block.** iOS can't list or tell apps apart, so routing there works only by domain and IP. On iOS,
  every app with rule sets shows, and picking it adds its domain and IP rules.
- **Picking writes real values.** Picking a preset writes its real values into the rule (package names, process
  names, domains), never a reference to the preset.
- **Installed is detected by ids,** never by the app's display name.
- **Presets show in Process name only** on desktop, not in Process path: paths differ between installs.
- **Uninstalled presets** appear in a collapsible "Popular apps" section, grouped by tags. Search covers both
  installed and uninstalled apps.
- **No `network` for general-purpose apps.** Browsers, download managers, torrent clients, Git, Postman,
  email clients and media players connect wherever their user points them, so they have no fixed domains.
- **Only an app's own rule set.** A rule set that covers a whole company or country (`microsoft`, `google`,
  `category-bank-ir`) is not used for one app: it would pull other apps' traffic into the rule. A rule set of a
  company group whose apps share servers is used (e.g. `facebook` IPs for Meta's apps, `snapp` for Snapp's).
- **Which helpers count.** A helper program is listed when it can connect to the internet (e.g. Telegram's
  `TelegramShare` and `CallsMediaHelper` on macOS). Uninstallers, local-only services and generic names that many
  apps ship (`Updater.exe`, Sparkle's `Updater`) are left out: a rule on them would catch other apps.
- **An id belongs to one app.** The same package name, bundle id, Flatpak id or Snap name in two files is an
  error. A process name two apps share is allowed only until it is decided, and is listed in both apps' `todo`.
- **Field order** is the order of the table above.

## Companion files

| File | Content |
|---|---|
| `_schema.json` | The format as a JSON Schema. |
| `_tags.json` | The allowed tags, each with a description and examples. |
| `_sources.json` | Where each app's values came from, and when they were checked. |

Files whose name starts with `_` are not app presets.

## Changes from the previous format

| Before | Now | Why |
|---|---|---|
| `ios` block | removed | iOS uses `network` only. |
| `macos.bundleId` | `macos.bundleIds` (list) | Suites such as Microsoft Office have several apps. |
| `linux.flatpak`, `linux.snap` | `linux.flatpakIds`, `linux.snapNames` (lists) | Same shape as every other field. |
| `icon` SVG only | The app's real icon as a PNG; an SVG mark only as a last resort | A brand mark is a logo, not the app's icon, and a one-color mark can vanish on a dark background. |
| `network.geosite`, `network.geoip` | `network.ruleSets`: links to ready `.srs` files, beside the domain and IP edits | The same field the app's routing rules use; the rule set stays up to date on its own. With the edits there is more than one field, so they share the `network` block again. |
| — | `todo` | JSON has no comments; incomplete fields are listed here by name. |
| empty fields left out | inside a block, every field always there, empty when there's no data | One fixed template for every file. |
