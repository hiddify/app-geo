"""Fills each app preset's icon.

  python -X utf8 tool/icons.py <seed.json> <cache dir> <curl for Iran's direct path>

Sources, best first:
1. Simple Icons: the brand's SVG in its brand color, when Simple Icons has the app (by title, alias, or the seed's
   "simpleicons" hint naming its slug).
2. The app's store icon (Google Play, Cafe Bazaar or Myket, the store _sources.json names), as a 128 px PNG.
3. The Flathub icon, for desktop apps with a Flathub id, as a 128 px PNG.
The icon's source is recorded in _sources.json; an app with none keeps "icon" in its todo (collect.py writes that).
Needs Pillow for the PNGs.
"""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys

from PIL import Image

SEED, CACHE, IRAN_CURL = sys.argv[1:4]
OUT = os.path.join(os.path.dirname(__file__), '..', 'apps')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140 Safari/537.36'
IRAN_HOSTS = ('cafebazaar.ir', 'myket.ir')


def get(url):
    """Bytes of url (200 only), cached on disk."""
    path = os.path.join(CACHE, 'http', hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(path):
        with open(path, 'rb') as f:
            status, _, body = f.read().partition(b'\n')
        return body if status == b'200' else None
    iran = any(h in url.split('/')[2] for h in IRAN_HOSTS)
    out = subprocess.run([IRAN_CURL if iran else 'curl', '-sL', '-m', '60', '-A', UA, '-w', '\n%{http_code}', url],
                         capture_output=True).stdout
    body, _, status = out.rpartition(b'\n')
    if status in (b'200', b'404'):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(status + b'\n' + body)
    return body if status == b'200' else None


def norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def simple_icons():
    with open(os.path.join(CACHE, 'simple-icons.json'), encoding='utf-8') as f:
        icons = json.load(f)
    index = {}
    for i in icons:
        index[i['slug']] = i
        for title in [i['title'], *i.get('aliases', {}).get('aka', [])]:
            index.setdefault(norm(title), i)
    return index


def svg_icon(entry):
    svg = get(f'https://cdn.jsdelivr.net/npm/simple-icons@latest/icons/{entry["slug"]}.svg')
    if not svg or b'<svg' not in svg:
        return None
    return svg.replace(b'<svg ', f'<svg fill="#{entry["hex"]}" '.encode(), 1)


def og_image(page):
    m = (re.search(rb'property="og:image"\s+content="([^"]+)"', page)
         or re.search(rb'content="([^"]+)"\s+property="og:image"', page))
    return m.group(1).decode().replace('&amp;', '&') if m else None


def png(data):
    try:
        img = Image.open(io.BytesIO(data)).convert('RGBA')
    except Exception:
        return None
    img.thumbnail((128, 128), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    return out.getvalue()


def store_icon(android_src):
    pages = {'play': 'https://play.google.com/store/apps/details?id={}&hl=en',
             'bazaar': 'https://cafebazaar.ir/app/{}', 'myket': 'https://myket.ir/app/{}'}
    for store, url in pages.items():
        for pid in android_src.get(store, []):
            page = get(url.format(pid))
            image = page and og_image(page)
            if not image:
                continue
            if store == 'play':
                image = re.sub(r'=[^/=]*$', '', image) + '=s128'
            data = get(image)
            icon = data and png(data)
            if icon:
                return icon, f'{store} {pid}'
    return None, None


def flathub_icon(fid):
    meta = get(f'https://flathub.org/api/v2/appstream/{fid}')
    try:
        url = json.loads(meta)['icon']
    except (TypeError, ValueError, KeyError):
        return None, None
    data = url and get(url)
    icon = data and png(data)
    return (icon, f'flathub {fid}') if icon else (None, None)


def main():
    with open(SEED, encoding='utf-8') as f:
        seed = json.load(f)
    sources_path = os.path.join(OUT, '_sources.json')
    with open(sources_path, encoding='utf-8') as f:
        sources = json.load(f)
    index = simple_icons()
    missing = []
    for name, _, _, _, _, hints in seed:
        path = os.path.join(OUT, f'{name}.json')
        with open(path, encoding='utf-8') as f:
            app = json.load(f)
        src = sources.setdefault(name, {})
        icon, origin = None, None
        entry = index.get(hints.get('simpleicons') or norm(name))
        if entry:
            icon, origin = svg_icon(entry), f'simple-icons {entry["slug"]}'
        if not icon:
            icon, origin = store_icon(src.get('android', {}))
        if not icon and hints.get('flathub'):
            icon, origin = flathub_icon(hints['flathub'])
        if not icon:
            missing.append(name)
            src.pop('icon', None)
            continue
        app['icon'] = base64.b64encode(icon).decode()
        src['icon'] = origin
        app['todo'] = [t for t in app['todo'] if t != 'icon']  # the template keeps every field, todo included
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(app, f, ensure_ascii=False, indent=2)
            f.write('\n')
    with open(sources_path, 'w', encoding='utf-8') as f:
        json.dump(dict(sorted(sources.items())), f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(f'{len(seed) - len(missing)} of {len(seed)} icons; none for: {", ".join(missing)}')


main()
