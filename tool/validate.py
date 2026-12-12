"""Checks every app preset against the format (FORMAT.md, _schema.json) and across files.

  python -I -X utf8 tool/validate.py

Prints one line per problem and exits 1 when there is any. Stdlib only.
"""

import glob
import json
import os
import re
import sys

DIR = os.path.join(os.path.dirname(__file__), '..', 'apps')
FIELDS = {
    'windows': {'processNames': r'(?i).+\.exe'},
    'macos': {'bundleIds': r'[\w-]+(\.[\w-]+)+', 'processNames': r'.+'},
    'linux': {'flatpakIds': r'[\w-]+(\.[\w-]+){2,}', 'snapNames': r'[a-z0-9-]+', 'processNames': r'.+'},
}
RULE_SET = r'https://raw\.githubusercontent\.com/[^\s]+\.srs'
# what the rule sets give, changed: domains and IP ranges added, and ones taken out of the rule sets' own
NET_EDITS = {'domains': r'[a-z0-9-]+(\.[a-z0-9-]+)+', 'ipCidrs': r'[0-9a-fA-F:.]+/\d{1,3}',
             'removedDomains': r'[a-z0-9-]+(\.[a-z0-9-]+)+', 'removedIpCidrs': r'[0-9a-fA-F:.]+/\d{1,3}'}
TOP = ['name', 'tags', 'icon', *FIELDS, 'network', 'todo']
NETWORK = ['ruleSets', *NET_EDITS]


def names(value, empty=False):
    return isinstance(value, list) and (empty or value) and all(isinstance(v, str) and v for v in value)


def check(path, app, tags, errors):
    def bad(msg):
        errors.append(f'{os.path.basename(path)}: {msg}')

    if not isinstance(app, dict):
        return bad('not an object')
    for key in app:
        if key not in TOP:
            bad(f'unknown field {key}')
    if list(app) != [k for k in TOP if k in app]:
        bad('fields out of order')
    for key in ['name', 'tags', 'icon', 'todo']:
        if key not in app:
            bad(f'{key} missing')
    if app.get('name') != os.path.basename(path)[:-5]:
        bad('name differs from the file name')
    if not names(app.get('tags')):
        bad('tags missing')
    else:
        for t in app['tags']:
            if t not in tags:
                bad(f'tag {t} is not in _tags.json')
        if not any(not t.startswith('region:') for t in app['tags']):
            bad('no category tag')
    if app.get('icon'):
        import base64
        try:
            data = base64.b64decode(app['icon'], validate=True)
            if b'<svg' not in data[:2000] and not data.startswith(bytes.fromhex('89504e47')):
                bad('icon is neither SVG nor PNG')
        except ValueError:
            bad('icon is not base64')
    for block, keys in FIELDS.items():
        if block not in app:
            continue
        if not isinstance(app[block], dict) or list(app[block]) != list(keys):
            bad(f'{block} must hold exactly {", ".join(keys)}')
            continue
        for key, value in app[block].items():
            if key not in keys:
                bad(f'unknown field {block}.{key}')
            elif not names(value, empty=True):
                bad(f'{block}.{key} must be a list of strings')
            else:
                if len(set(value)) != len(value):
                    bad(f'{block}.{key} has duplicates')
                for v in value:
                    if not re.fullmatch(keys[key], v):
                        bad(f'{block}.{key}: bad value {v}')
    if not names(app.get('todo'), empty=True):
        bad('todo must be a list of strings')
        return
    net = app.get('network')
    if net is not None:
        if not isinstance(net, dict) or list(net) != NETWORK:
            bad(f'network must hold exactly {NETWORK}, in that order')
            net = None
    if net is not None:
        if not names(net['ruleSets'], empty=True):
            bad('network.ruleSets must be a list of strings')
        else:
            if len(set(net['ruleSets'])) != len(net['ruleSets']):
                bad('network.ruleSets has duplicates')
            for v in net['ruleSets']:
                if not re.fullmatch(RULE_SET, v):
                    bad(f'network.ruleSets: bad value {v}')
            if not net['ruleSets'] and 'network.ruleSets' not in app['todo']:
                bad('network.ruleSets is empty but not in todo')
        # the edits are empty when there are none, never in todo
        for key, pattern in NET_EDITS.items():
            values = net[key]
            if not names(values, empty=True):
                bad(f'network.{key} must be a list (empty when there is nothing)')
                continue
            if len(set(values)) != len(values):
                bad(f'network.{key} has duplicates')
            for v in values:
                if not re.fullmatch(pattern, v):
                    bad(f'network.{key}: bad value {v}')
    filled = {f'{b}.{k}' for b in FIELDS if isinstance(app.get(b), dict) for k, v in app[b].items() if v}
    if isinstance(net, dict) and net.get('ruleSets'):
        filled.add('network.ruleSets')
    if not filled and not app['todo']:
        bad('no data at all, and no todo saying what is missing')
    if not app.get('icon') and 'icon' not in app['todo']:
        bad('icon is empty but not in todo')
    for b in FIELDS:
        for k, v in (app.get(b) or {}).items() if isinstance(app.get(b), dict) else []:
            if not v and f'{b}.{k}' not in app['todo']:
                bad(f'{b}.{k} is empty but not in todo')
    for t in app['todo']:
        if t in filled:
            continue  # filled but unconfirmed, e.g. a shared process name
        if t not in {'icon', *(['network.ruleSets'] if 'network' in app else []),
                     *{f'{b}.{k}' for b in FIELDS if b in app for k in FIELDS[b]}}:
            bad(f'todo names {t}, which is not a field of this file')


def main():
    with open(os.path.join(DIR, '_tags.json'), encoding='utf-8') as f:
        meta = json.load(f)
    tags = {t['tag'] for t in meta['categories'] + meta['regions']}
    errors, owners, processes, todo = [], {}, {}, 0
    paths = sorted(p for p in glob.glob(os.path.join(DIR, '*.json')) if not os.path.basename(p).startswith('_'))
    for path in paths:
        try:
            with open(path, encoding='utf-8') as f:
                app = json.load(f)
        except ValueError as e:
            errors.append(f'{os.path.basename(path)}: not valid JSON ({e})')
            continue
        check(path, app, tags, errors)
        if not isinstance(app, dict):
            continue
        name = os.path.basename(path)[:-5]
        app_todo = app.get('todo') if isinstance(app.get('todo'), list) else []
        todo += bool(app_todo)
        # an id names one app; process names may be shared, and those are listed in the apps' todo
        for block, key in [('macos', 'bundleIds'), ('linux', 'flatpakIds'),
                           ('linux', 'snapNames'), ('windows', 'processNames'),
                           ('macos', 'processNames'), ('linux', 'processNames')]:
            values = app[block].get(key) if isinstance(app.get(block), dict) else None
            for v in values if isinstance(values, list) else []:
                if not isinstance(v, str):
                    continue
                if key == 'processNames':
                    # Windows matches program names without case; macOS and Linux match them exactly
                    v = v.lower() if block == 'windows' else v
                    processes.setdefault((block, v), {})[name] = f'{block}.{key}' in app_todo
                else:
                    owners.setdefault((block, key, v.lower()), []).append(name)
    for (block, key, v), apps in sorted(owners.items()):
        if len(apps) > 1:
            errors.append(f'{block}.{key} {v} is in several apps: {", ".join(apps)}')
    for (block, v), apps in sorted(processes.items()):
        if len(apps) > 1 and not all(apps.values()):
            errors.append(f'{block}.processNames {v} is in several apps but not in all their todo: '
                          f'{", ".join(apps)}')
    for e in errors:
        print(e)
    print(f'{len(paths)} apps, {len(errors)} problems, {todo} with todo items')
    sys.exit(1 if errors else 0)


main()
