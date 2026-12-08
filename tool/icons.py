"""Fills each app preset's icon.

  python -X utf8 tool/icons.py <seed.json> <cache dir> <curl for Iran's direct path>

Sources, best first; every one gives the app's real icon, as a 128 px PNG:
1. The app's store icon (Google Play, Cafe Bazaar or Myket, the store _sources.json names).
2. The Flathub icon, for desktop apps with a Flathub id.
3. The Microsoft Store, for Windows apps the seed's "msstore" hint names by product id.
4. Apple's App Store (Mac apps, then iPhone apps), when its name matches the app's exactly.
5. The icon of the app's own site: the seed's "iconUrl" hint, or the site Homebrew's cask names (apple-touch-icon,
   then the largest PNG icon it links).
6. Last, Simple Icons: the brand's mark as an SVG in its brand color. It is a logo, not the app's icon (a one-color
   mark that can vanish on a dark background), so only when nothing above has the app.
Apps that already have a PNG keep it unless --all is given.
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
import urllib.parse

from PIL import Image

SEED, CACHE, IRAN_CURL = sys.argv[1:4]
ALL = '--all' in sys.argv[4:]
PNG_MAGIC = bytes([0x89]) + b'PNG'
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


def msstore_icon(pid):
    data = get(f'https://storeedgefd.dsx.mp.microsoft.com/v9.0/products/{pid}?market=US&locale=en-us'
               '&deviceFamily=Windows.Desktop')
    try:
        logo = next(i['Url'] for i in json.loads(data)['Payload']['Images'] if i['ImageType'] == 'logo')
    except (TypeError, ValueError, KeyError, StopIteration):
        return None, None
    art = get(logo)
    icon = art and image_icon(art)
    return (icon, f'msstore {pid}') if icon else (None, None)


def itunes_icon(name):
    for entity in ('macSoftware', 'software'):
        data = get(f'https://itunes.apple.com/search?term={urllib.parse.quote(name)}&entity={entity}&limit=5')
        try:
            results = json.loads(data)['results']
        except (TypeError, ValueError, KeyError):
            continue
        for r in results:
            if norm(r.get('trackName', '').split(':')[0].split(' - ')[0]) == norm(name) and r.get('artworkUrl512'):
                art = get(r['artworkUrl512'])
                icon = art and png(art)
                if icon:
                    return icon, f'appstore {r["trackId"]}'
    return None, None


def image_icon(data, smallest=64):
    """A 128 px PNG of an image file (PNG, ICO, JPEG...) at least [smallest] px, or None."""
    try:
        img = Image.open(io.BytesIO(data))
        if getattr(img, 'ico', None):  # an .ico holds several sizes: take the largest
            img.size = max(img.ico.sizes())
        img = img.convert('RGBA')
    except Exception:
        return None
    if min(img.size) < smallest:
        return None
    out = io.BytesIO()
    img.save(out, 'PNG')
    return png(out.getvalue())


def site_icon(url):
    """The icon at url when it is an image, else the largest the page offers: apple-touch-icon first, then the
    icons it links, then /favicon.ico."""
    page = get(url)
    if not page:
        return None, None
    icon = image_icon(page, 32)
    if icon:
        return icon, f'site {url}'
    base = re.match(r'https?://[^/]+', url).group(0)
    links = []
    for tag in re.findall(rb'<link[^>]+>', page):
        rel = re.search(rb'rel="([^"]+)"', tag)
        href = re.search(rb'href="([^"]+)"', tag)
        if not rel or not href or b'icon' not in rel.group(1).lower():
            continue
        size = re.search(rb'sizes="(\d+)x', tag)
        touch = b'apple-touch-icon' in rel.group(1).lower()
        links.append((touch, int(size.group(1)) if size else 0, href.group(1).decode().replace('&amp;', '&')))
    links.sort(reverse=True)
    for _, _, href in links + [(0, 0, '/apple-touch-icon.png'), (0, 0, '/favicon.ico')]:
        if href.startswith('//'):
            full = 'https:' + href
        elif href.startswith('http'):
            full = href
        else:
            full = base + href if href.startswith('/') else url.rstrip('/') + '/' + href
        data = get(full)
        icon = data and image_icon(data, 32 if href.endswith('.ico') else 64)
        if icon:
            return icon, f'site {full}'
    return None, None


def homepage(cask):
    data = get(f'https://formulae.brew.sh/api/cask/{cask}.json')
    try:
        return json.loads(data)['homepage']
    except (TypeError, ValueError, KeyError):
        return None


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
        if not ALL and app['icon'] and base64.b64decode(app['icon'])[:4] == PNG_MAGIC:
            continue
        icon, origin = store_icon(src.get('android', {}))
        if not icon and hints.get('flathub'):
            icon, origin = flathub_icon(hints['flathub'])
        if not icon and hints.get('msstore'):
            icon, origin = msstore_icon(hints['msstore'])
        if not icon:
            icon, origin = itunes_icon(name)
        if not icon:
            site = hints.get('iconUrl') or (hints.get('cask') and homepage(hints['cask']))
            if site:
                icon, origin = site_icon(site)
        if not icon:
            entry = index.get(hints.get('simpleicons') or norm(name))
            if entry:
                icon, origin = svg_icon(entry), f'simple-icons {entry["slug"]}'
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
