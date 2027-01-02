import gzip
import json
import re
import zlib
from concurrent.futures import ThreadPoolExecutor

from lxml import etree, html
from urllib3 import HTTPSConnectionPool, Timeout
from urllib3.exceptions import HTTPError


HOST = 'duavia.eu'
ORIGIN = 'https://' + HOST
MANIFEST = '/installation-guides.json'
CONNECTIONS = 6
GUIDES = {
    'en': 'getting-started/troubleshooting',
    'ro': 'instalare/erori-frecvente',
    'de': 'installation/fehlerbehebung',
    'fr': 'installation/depannage',
    'es': 'instalacion/errores-frecuentes',
    'it': 'installazione/errori-frequenti',
}


def fetch(pool, path):
    transferred = 0
    try:
        with pool.urlopen('GET', path, headers={'Accept-Encoding': 'gzip'}, retries=False, redirect=False,
                          preload_content=False, decode_content=False) as response:
            try:
                body = response.read()
            finally:
                transferred = response.tell()
            if response.status != 200:
                return None, transferred
            encoding = response.headers.get('Content-Encoding', 'identity').lower()
            if encoding == 'gzip':
                body = gzip.decompress(body)
            elif encoding != 'identity':
                return None, transferred
            return body.decode('utf-8'), transferred
    except (HTTPError, OSError, EOFError, zlib.error, UnicodeError):
        return None, transferred


def text(value):
    return isinstance(value, str) and bool(value.strip())


def manifest_links(pages):
    if not isinstance(pages, list) or not pages:
        raise ValueError('empty installation guide manifest')
    links = {}
    seen = set()
    for page in pages:
        if not isinstance(page, dict) or not all(text(page.get(k)) for k in
                                                ('lang', 'id', 'path', 'title', 'cause', 'command')):
            raise ValueError('invalid installation guide')
        for field in ('steps', 'messages'):
            values = page.get(field)
            if not isinstance(values, list) or not values or not all(map(text, values)):
                raise ValueError('invalid installation guide content')
        lang, article, path = page['lang'], page['id'], page['path']
        if (lang not in GUIDES or not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', article)
                or path != f'/{lang}/{GUIDES[lang]}/{article}/' or path in seen):
            raise ValueError('invalid installation guide path')
        seen.add(path)
        links.setdefault(article, {})[lang] = ORIGIN + path
    if any(group.keys() != GUIDES.keys() for group in links.values()):
        raise ValueError('incomplete installation guide translations')
    return links


def prose(value):
    return ' '.join(value.replace('`', '').split())


def matches(body, page, translations):
    document = html.document_fromstring(body)
    if document.get('lang') != page['lang']:
        return False
    canonical = document.xpath('/html/head/link[@rel="canonical"]')
    if len(canonical) != 1 or canonical[0].get('href') != ORIGIN + page['path']:
        return False
    alternates = document.xpath('/html/head/link[@rel="alternate" and @hreflang]')
    actual = {link.get('hreflang'): link.get('href') for link in alternates}
    if len(actual) != len(alternates) or actual != {**translations, 'x-default': translations['en']}:
        return False
    headings = document.xpath('//h1')
    if len(headings) != 1 or headings[0].text_content().strip() != page['title']:
        return False
    title = document.findtext('head/title', '').strip()
    if title != page['title'] and not title.startswith(page['title'] + ' · '):
        return False
    solutions = document.find_class('solution')
    if len(solutions) != 1:
        return False
    section = solutions[0]
    causes = section.findall('p')
    steps = section.xpath('./ol/li/p')
    commands = section.xpath('.//pre/code')
    messages = section.find_class('errorMessages')
    return (len(causes) == 1 and prose(causes[0].text_content()) == prose(page['cause'])
            and [prose(item.text_content()) for item in steps] == list(map(prose, page['steps']))
            and len(commands) == 1 and commands[0].text_content() == page['command']
            and len(messages) == 1
            and [item.text_content() for item in messages[0].findall('code')] == page['messages'])


def inspect_pages():
    with HTTPSConnectionPool(HOST, maxsize=CONNECTIONS, block=True, timeout=Timeout(connect=5, read=15)) as pool:
        body, transferred = fetch(pool, MANIFEST)
        if body is None:
            raise RuntimeError('installation guide manifest unavailable')
        pages = json.loads(body)
        links = manifest_links(pages)

        def inspect(page):
            path = page['path']
            content, size = fetch(pool, path)
            try:
                if content and matches(content, page, links[page['id']]):
                    return path, size
            except (etree.LxmlError, ValueError):
                pass
            print(path, flush=True)
            return None, size

        valid = set()
        with ThreadPoolExecutor(max_workers=CONNECTIONS) as workers:
            for path, size in workers.map(inspect, pages):
                transferred += size
                if path:
                    valid.add(path)
        return pages, valid, transferred
