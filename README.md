# app-geo

Presets of common apps for Hiddify's per-app routing: for each app, its ids on Windows, macOS and Linux, and links
to ready sing-box rule sets (`.srs`) of its domains and IP ranges (used on iOS too). Android has its own list
(hiddify/Android-GFW-Apps).

- `apps/<name>.json` — one file per app, all in one fixed template. The format is in [FORMAT.md](FORMAT.md).
- `apps/_tags.json` — the allowed tags. `apps/_schema.json` — the format as a JSON Schema.
  `apps/_sources.json` — where each value came from.
- `tool/` — `collect.py` rebuilds the files from public sources (stores, Homebrew, Flathub, Snap, rule-set repos)
  using `seed.json`; `icons.py` fills the icons; `validate.py` checks every file.

```bash
python -I -X utf8 tool/validate.py
```

Fields still missing or unconfirmed are named in each file's `todo`.

## What the app downloads (the dist branch)

`tool/app_list/bundle.py` compiles the app list for each platform, `dist/<platform>.json` (see
`tool/app_list/FORMAT.md`).

### Rule sets

`tool/rulesets` compiles every app's `network.ruleSets` (`.srs`), plus its own `network.domains` and
`network.ipCidrs` and minus its `network.removedDomains` and `network.removedIpCidrs`, into plain sites and IP
addresses; `bundle.py` then writes them as `dist/ios.json`, so the app needs no `.srs` reader. The `dist` workflow
runs both on every change to `main` and daily, and publishes `dist/` to the `dist` branch. A file that fails
`validate.py`, or a rule set that fails to download or read, stops the build, so the `dist` branch keeps the last
complete one:

    cd tool/rulesets && go run . -apps ../../apps -out ../../build
    python -I -X utf8 tool/app_list/bundle.py apps dist build/rule-sets.json
