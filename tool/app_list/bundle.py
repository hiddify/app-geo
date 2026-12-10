"""Compiles Hiddify's app list from app-geo's source files into one file per platform (see FORMAT.md).

    python -I -X utf8 tool/app_list/bundle.py apps dist

Writes <out>/windows.json, macos.json and linux.json, and tags.json (the tag list). It is the reference
for app-geo's own build, and refreshes the copies bundled with the app.
"""
import datetime
import json
import os
import shutil
import sys

FIELDS = {
    'windows': ['processNames'],
    'macos': ['processNames', 'bundleIds'],
    'linux': ['processNames', 'flatpakIds', 'snapNames'],
}


def main(src: str, out: str) -> None:
    sources = []
    newest = 0.0
    for file in sorted(os.listdir(src)):
        if not file.endswith('.json') or file.startswith('_'):
            continue
        path = os.path.join(src, file)
        newest = max(newest, os.path.getmtime(path))
        with open(path, encoding='utf-8') as f:
            sources.append((file[:-len('.json')], json.load(f)))
    # a build checks files out fresh, so their times say nothing: it passes the last commit's time instead
    newest = float(os.environ.get('SOURCE_DATE_EPOCH', newest))
    version = int(datetime.datetime.fromtimestamp(newest, datetime.timezone.utc).strftime('%Y%m%d%H%M'))
    os.makedirs(out, exist_ok=True)
    for platform, fields in FIELDS.items():
        apps = []
        for app_id, app in sources:
            block = app.get(platform)
            if not isinstance(block, dict):
                continue
            apps.append({
                'id': app_id,
                'name': app['name'],
                'tags': app.get('tags', []),
                'icon': app.get('icon', ''),
                **{f: block.get(f, []) for f in fields},
            })
        target = os.path.join(out, platform + '.json')
        with open(target, 'w', encoding='utf-8', newline='\n') as f:
            json.dump({'format': 1, 'platform': platform, 'version': version, 'apps': apps}, f,
                      ensure_ascii=False, indent=2)  # readable in a diff; gzip keeps the download the same
            f.write('\n')
        print(f'{platform}: {len(apps)} apps -> {target}')
    # the tag list the apps' tags come from, beside the lists, for whoever reads them
    shutil.copyfile(os.path.join(src, '_tags.json'), os.path.join(out, 'tags.json'))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
