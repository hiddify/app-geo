"""Fills app preset files from public, structured sources (stage 1: no installs, no app runs).

  python -I -X utf8 tool/collect.py <seed.json> <cache dir> <curl for Iran's direct path>

Seed rows: [name, "tag tag", region, expected platforms "AIWML", [android ids], {hints}]. Hints name a source's
key when a plain name search would be unsure: cask, flathub, snap, arch, scoop, geosite, geoip (names of ready rule sets);
"manual" holds
values checked by hand, "todo" notes written by hand, "noNetwork" marks an app whose
traffic goes wherever its user points it (a browser, a download manager), so it has no fixed domains.
Platform letters: A Android, W Windows, M macOS, L Linux. iOS has no letter: it uses ruleSets.

Per app it rebuilds apps/<name>.json (keeping only its icon) and records in _sources.json where each
value came from. Values found here are "auto"; what is still missing or unconfirmed goes in the file's "todo" list.
It downloads only metadata (store pages, package lists), never an app.
"""

import concurrent.futures as cf
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

SEED, CACHE, IRAN_CURL = sys.argv[1:4]
OUT = os.path.join(os.path.dirname(__file__), '..', 'apps')
TODAY = datetime.date.today().isoformat()
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140 Safari/537.36'


def fetch(url, iran=False, headers=()):
    """Body and HTTP status of url, cached on disk. Iranian sites refuse foreign IPs, so they go through Iran's
    direct path."""
    key = hashlib.sha1(url.encode()).hexdigest()
    path = os.path.join(CACHE, 'http', key)
    if os.path.exists(path):
        with open(path, 'rb') as f:
            status, _, body = f.read().partition(b'\n')
        return int(status), body.decode('utf-8', 'ignore')
    return _get(url, iran, headers, path)


def _get(url, iran, headers, path):
    cmd = [IRAN_CURL if iran else 'curl', '-sL', '-m', '60', '-A', UA, '-w', '\n%{http_code}', url]
    for h in headers:
        cmd += ['-H', h]
    out = subprocess.run(cmd, capture_output=True).stdout
    body, _, status = out.rpartition(b'\n')
    status = int(status or 0)
    if status in (200, 404):  # anything else (a rate limit, an outage) is asked again next run
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(str(status).encode() + b'\n' + body)
    return status, body.decode('utf-8', 'ignore')


def load(name):
    with open(os.path.join(CACHE, name), encoding='utf-8') as f:
        return json.load(f)


def slug(s):
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')


CASKS = {c['token']: c for c in load('brew-casks.json')}
SCOOP = {}
for bucket in ['Main', 'Extras']:
    for x in load(f'scoop-{bucket}.json')['tree']:
        m = re.fullmatch(r'bucket/([^/]+)\.json', x['path'])
        if m:
            SCOOP.setdefault(m.group(1).lower(), (bucket, m.group(1)))
FLATHUB = set(load('flathub-ids.json'))


def android(ids, region):
    """Each id with the store that lists it: Google Play first, then Cafe Bazaar."""
    found, sources = [], {}
    for pid in ids:
        status, body = fetch(f'https://play.google.com/store/apps/details?id={pid}&hl=en')
        if status == 200 and pid in body:
            found.append(pid)
            sources.setdefault('play', []).append(pid)
            continue
        status, body = fetch(f'https://cafebazaar.ir/app/{pid}', iran=True)
        if status == 200 and f'/app/{pid}' in body and 'og:title' in body:
            found.append(pid)
            sources.setdefault('bazaar', []).append(pid)
            continue
        status, body = fetch(f'https://myket.ir/app/{pid}', iran=True)
        if status == 200 and pid in body:
            found.append(pid)
            sources.setdefault('myket', []).append(pid)
            continue
        # no store lists it (a system app, or one sold only on its own site): kept, marked unchecked
        found.append(pid)
        sources.setdefault('unchecked', []).append(pid)
    return found, sources


NOT_THE_APP = r'helper|sparkle|shipit|update|agent|extension|crash|kext|emulator|fileprovider|menubar'
COMPANY_WORDS = {'microsoft', 'google', 'desktop', 'browser', 'the', 'app'}


def name_words(name):
    return [w for w in re.findall(r'[a-z0-9]+', name.lower()) if len(w) >= 3 and w not in COMPANY_WORDS]


def reverse_dns(cask, name):
    """The app's bundle id. Candidates, best first: the names of its settings files
    (~/Library/Preferences/<id>.plist) in Homebrew's zap step, the ids Homebrew quits on uninstall, other ids in the
    cask. Ids of helpers, updaters and crash reporters are dropped, and an id that carries a word of the app's name
    wins over one that doesn't."""
    text = json.dumps([cask.get('artifacts'), cask.get('uninstall'), cask.get('zap')])
    prefs = re.findall(r'Library/Preferences/([\w.-]+)\.plist', text)
    quits = []
    for step in cask.get('artifacts', []):
        for u in step.get('uninstall', []) if isinstance(step.get('uninstall'), list) else []:
            q = u.get('quit') if isinstance(u, dict) else None
            quits += [q] if isinstance(q, str) else q or []
    others = re.findall(r'(?<![\w.])((?:com|org|net|io|ru|us|md|ai|app|dev|de|ch|co|me|tv|fr|jp)\.[\w-]+(?:\.[\w-]+)+)',
                        text)
    others = [i.rstrip('.') for i in others
              if not i.endswith(('.plist', '.savedState', '.binarycookies', '.json', '.sfl', '.sfl2', '.sfl3'))]
    ranked = []
    for rank, ids in enumerate([prefs, quits, others]):
        for i in ids:
            if '.' in i and not i.startswith('com.apple.') and not re.search(NOT_THE_APP, i, re.I):
                named = any(w in i.lower() for w in name_words(name))
                ranked.append((not named, rank, -ids.count(i), i))
    return min(ranked)[3] if ranked else None


def macos(name, hint):
    token = hint or (slug(name) if slug(name) in CASKS else None)
    cask = CASKS.get(token)
    if not cask:
        return None, None
    apps = [a for art in cask.get('artifacts', []) for a in art.get('app', []) if isinstance(a, str)]
    block = {}
    bid = reverse_dns(cask, name)
    if bid:
        block['bundleIds'] = [bid]
    if apps:
        # the main program usually carries the bundle's name; the lab stage reads Info.plist to confirm
        block['processNames'] = [os.path.basename(apps[0])[:-4]]
    return block or None, {'homebrew': token}


def windows(name, hint):
    """Program names from the Scoop manifest's shortcuts and bin entries."""
    for token in [hint, slug(name), slug(name).replace('-', '')]:
        if token and token.lower() in SCOOP:
            bucket, real = SCOOP[token.lower()]
            status, body = fetch(
                f'https://raw.githubusercontent.com/ScoopInstaller/{bucket}/master/bucket/{real}.json')
            if status != 200:
                continue
            m = json.loads(body)
            arch = m.get('architecture', {}).get('64bit', {})
            # a shortcut names the real program; bin entries are often Scoop's own wrappers, so they count only
            # for command-line tools, which have no shortcut
            exes = [sc[0] for sc in (m.get('shortcuts') or arch.get('shortcuts') or [])]
            if not exes:
                bins = m.get('bin') or arch.get('bin') or []
                for b in [bins] if isinstance(bins, str) else bins:
                    exes.append(b[0] if isinstance(b, list) else b)
            exes = list(dict.fromkeys(os.path.basename(e.replace('\\', '/')) for e in exes
                                      if e.lower().endswith('.exe')))
            return ({'processNames': exes} if exes else None), {'scoop': f'{bucket.lower()}/{real}'}
    return None, None


def linux(name, hints):
    block, src = {}, {}
    fid = hints.get('flathub')
    if fid and fid in FLATHUB:
        block['flatpakIds'] = [fid]
        src['flathub'] = fid
    snap = hints.get('snap') or slug(name)
    status, body = fetch(f'https://api.snapcraft.io/v2/snaps/info/{snap}', headers=['Snap-Device-Series: 16'])
    if status == 200 and hints.get('snap'):
        block['snapNames'] = [snap]
        src['snap'] = snap
    pkg = hints.get('arch')
    if pkg:
        for repo in ['extra', 'core']:
            status, body = fetch(f'https://archlinux.org/packages/{repo}/x86_64/{pkg}/files/json/')
            if status == 200:
                bins = [f[8:] for f in json.loads(body)['files'] if f.startswith('usr/bin/') and len(f) > 8]
                if bins:
                    block['processNames'] = bins
                    src['arch'] = pkg
                break
    return block or None, src or None


# Ready sing-box rule sets (.srs), best source first. Each list of names is read from the repository's file tree.
GEOSITE_SOURCES = [
    ('SagerNet/sing-geosite', 'https://raw.githubusercontent.com/SagerNet/sing-geosite/rule-set/geosite-{}.srs',
     {x['path'][8:-4] for x in load('tree-SagerNet_sing-geosite.json')['tree'] if x['path'].endswith('.srs')}),
    ('MetaCubeX/meta-rules-dat', 'https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/sing/geo/geosite/{}.srs',
     set(load('meta-sing-names.json')['geosite'])),
]
GEOIP_SOURCES = [
    ('MetaCubeX/meta-rules-dat', 'https://raw.githubusercontent.com/MetaCubeX/meta-rules-dat/sing/geo/geoip/{}.srs',
     set(load('meta-sing-names.json')['geoip'])),
    ('Chocolate4U/Iran-sing-box-rules', 'https://raw.githubusercontent.com/Chocolate4U/Iran-sing-box-rules/rule-set/geoip-{}.srs',
     {x['path'][6:-4] for x in load('tree-Chocolate4U_Iran-sing-box-rules.json')['tree'] if x['path'].startswith('geoip-')}),
]


def network(hints):
    """Links to the app's ready rule sets: its domains (hint "geosite") and its IP ranges (hint "geoip")."""
    urls, src = [], {}
    for kind, sources in [('geosite', GEOSITE_SOURCES), ('geoip', GEOIP_SOURCES)]:
        name = hints.get(kind)
        for repo, url, names in sources if name else []:
            if name in names:
                urls.append(url.format(name))
                src[kind] = f'{repo} {name}'
                break
    return ({'ruleSets': urls} if urls else None), src or None


def manual(app, fixes):
    """Values checked by hand (seed hint "manual": {"macos.processNames": [...]}) replace collected ones."""
    for path, value in fixes.items():
        block, key = path.split('.')
        app.setdefault(block, {})[key] = value


def collect(row):
    name, tags, region, platforms, ids, hints = row
    app = {'name': name, 'tags': tags.split() + ([f'region:{region}'] if region else [])}
    src, gaps = {}, []
    found, s = android(ids, region) if 'A' in platforms else ([], {})
    if found:
        app['android'] = {'packageNames': found}
        src['android'] = s
    elif 'A' in platforms:
        gaps.append('android')
    if 'W' in platforms:
        b, s = windows(name, hints.get('scoop'))
        if b:
            app['windows'] = b
            src['windows'] = s
        else:
            gaps.append('windows')
    if 'M' in platforms:
        b, s = macos(name, hints.get('cask'))
        if b:
            app['macos'] = b
            src['macos'] = s
        else:
            gaps.append('macos')
    if 'L' in platforms:
        b, s = linux(name, hints)
        if b:
            app['linux'] = b
            src['linux'] = s
        else:
            gaps.append('linux')
    b, s = network(hints)
    if b:
        app['network'] = b
        src['network'] = s
    else:
        gaps.append('network')
    if hints.get('manual'):
        manual(app, hints['manual'])
        src['manual'] = sorted(hints['manual'])
    src['checked'] = TODAY
    return name, app, src, gaps


def fold(platform, name):
    """Windows matches program names without case; macOS and Linux match them exactly."""
    return name.lower() if platform == 'windows' else name


TEMPLATE = {
    'android': ['packageNames'],
    'windows': ['processNames'],
    'macos': ['bundleIds', 'processNames'],
    'linux': ['flatpakIds', 'snapNames', 'processNames'],
    'network': ['ruleSets'],
}
BLOCK_LETTERS = {'android': 'A', 'windows': 'W', 'macos': 'M', 'linux': 'L'}
PLATFORM_FIELDS = {'android': ['android.packageNames'], 'windows': ['windows.processNames'],
                   'macos': ['macos.bundleIds', 'macos.processNames'], 'linux': ['linux.processNames'],
                   'network': ['network.ruleSets']}


def todos(app, src, gaps, shared, hints_todo, no_network):
    """The fields still missing or unconfirmed. JSON has no comments, so they are listed in the file."""
    out = []
    if 'icon' not in src:
        out.append('icon')
    out += [g for g in gaps if g != 'network' and g not in app]
    fixed = set(src.get('manual', []))
    if src.get('android', {}).get('unchecked') and 'android.packageNames' not in fixed:
        out.append('android.packageNames')  # an id no store lists
    for platform in ['windows', 'macos', 'linux']:
        block = app.get(platform)
        if not block:
            continue
        names = block.get('processNames', [])
        key = f'{platform}.processNames'
        # missing, guessed from package metadata without helpers, shared with another app, or a portable launcher
        if key not in fixed or any(len(shared.get((platform, fold(platform, n)), set())) > 1 for n in names):
            out.append(key)
        elif any('portable' in n.lower() for n in names):
            out.append(key)
    for bid in app.get('macos', {}).get('bundleIds', []):
        if 'macos.bundleIds' not in fixed and not any(w in bid.lower() for w in name_words(app['name'])):
            out.append('macos.bundleIds')  # carries no word of the app's name: maybe a helper's id
    if 'network' not in app and not no_network:
        out.append('network')
    return list(dict.fromkeys(out + hints_todo))


def main():
    with open(SEED, encoding='utf-8') as f:
        seed = json.load(f)
    sources_path = os.path.join(OUT, '_sources.json')
    sources = json.load(open(sources_path, encoding='utf-8')) if os.path.exists(sources_path) else {}
    hints = {row[0]: row[5] for row in seed}
    with cf.ThreadPoolExecutor(12) as pool:
        results = list(pool.map(collect, seed))
    # A process name catches every program with that name, so a name two apps share can't tell them apart.
    shared = {}
    for _, app, _, _ in results:
        for platform in ['windows', 'macos', 'linux']:
            for n in app.get(platform, {}).get('processNames', []):
                shared.setdefault((platform, fold(platform, n)), set()).add(app['name'])
    report = {}
    for name, app, src, gaps in results:
        path = os.path.join(OUT, f'{name}.json')
        old = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {}
        # the file is rebuilt from the sources each run; only the icon is made elsewhere
        if 'icon' in old:
            app['icon'] = old['icon']
        if 'icon' in sources.get(name, {}):
            src['icon'] = sources[name]['icon']
        todo = todos(app, src, gaps, shared, hints[name].get('todo', []), hints[name].get('noNetwork'))
        # a missing platform is named by its fields, since every file has every field
        todo = list(dict.fromkeys(f for t in todo for f in (PLATFORM_FIELDS.get(t) or [t])))
        # one block per platform the app is on (and network unless it has no fixed domains); inside a block every
        # field is always there, an empty list when there is no data
        letters = next(row[3] for row in seed if row[0] == name)
        blocks = {b for b, letter in BLOCK_LETTERS.items() if letter in letters or app.get(b)}
        if not hints[name].get('noNetwork') or app.get('network'):
            blocks.add('network')
        app = {'name': app['name'], 'tags': app['tags'], 'icon': app.get('icon', ''),
               **{block: {key: app.get(block, {}).get(key, []) for key in keys}
                  for block, keys in TEMPLATE.items() if block in blocks},
               'todo': todo}
        # every empty field of a block the file has is named in todo
        empty = [f'{b}.{k}' for b in TEMPLATE if b in app for k in TEMPLATE[b] if not app[b][k]]
        order = ['icon'] + [f'{b}.{k}' for b in TEMPLATE for k in TEMPLATE[b]]
        todo = [t for t in todo if t == 'icon' or t in empty or t.split('.')[0] in app]
        app['todo'] = sorted(set(todo + empty), key=lambda t: order.index(t) if t in order else len(order))
        # rule sets are the only network data, so they sit at the top level rather than in a block of their own
        if 'network' in app:
            app = {**{k: v for k, v in app.items() if k not in ('network', 'todo')},
                   'ruleSets': app['network']['ruleSets'], 'todo': app['todo']}
        app['todo'] = ['ruleSets' if t == 'network.ruleSets' else t for t in app['todo']]
        # the domain and IP edits are kept by hand: carry them over, right after ruleSets
        if 'ruleSets' in app:
            old = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {}
            edits = ['domains', 'ipCidrs', 'removedDomains', 'removedIpCidrs']
            app = {**{k: v for k, v in app.items() if k != 'todo'}, **{e: old.get(e, []) for e in edits},
                   'todo': app['todo']}
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(app, f, ensure_ascii=False, indent=2)
            f.write('\n')
        sources[name] = src
        report[name] = app.get('todo', [])
    with open(sources_path, 'w', encoding='utf-8') as f:
        json.dump(dict(sorted(sources.items())), f, ensure_ascii=False, indent=2)
        f.write('\n')
    with open(os.path.join(CACHE, 'todo.json'), 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f'{sum(1 for t in report.values() if t)} of {len(report)} apps have todo items')


main()
