"""Короткий рассказ о месте на основе данных каталога TripWise."""

import re
from urllib.parse import urlsplit

from backend.guide_text import expand_names


CATALOG_CATEGORIES = {'museums', 'history'}
CITY_NAMES = {'moscow': 'Москва', 'shanghai': 'Шанхай'}
OSM_TYPES = {'node', 'way', 'relation'}
CATALOG_URL = 'https://github.com/weiffii/TripWise'
def clean(value, limit):
    if not isinstance(value, str):
        return ''
    return ' '.join(value.split())[:limit].strip(' ,.;')


def safe_source(value):
    if not isinstance(value, str) or len(value) > 1000 or re.search(r'[\s\\]', value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme == 'https' and url.hostname and url.username is None and url.password is None:
            return value
    except ValueError:
        pass
    return None


def catalog_context(raw, city):
    source_ids = raw.get('source_ids') or {}
    element, osm_id = source_ids.get('osm_type'), str(source_ids.get('osm_id'))
    osm = f'https://www.openstreetmap.org/{element}/{osm_id}' if element in OSM_TYPES and osm_id.isascii() and osm_id.isdigit() else None
    url = osm or next((link for key in ('coordinate_source_url', 'source_url', 'source')
                      if (link := safe_source(raw.get(key)))), CATALOG_URL)
    is_osm = urlsplit(url).hostname in {'openstreetmap.org', 'www.openstreetmap.org'}
    location = clean(raw.get('district') or (raw.get('area') if city == 'shanghai' else None), 100)
    return {
        'area': location if location.casefold() != CITY_NAMES[city].casefold() else '',
        'address': clean(raw.get('address'), 240),
        'source': {
            'title': 'OpenStreetMap' if is_osm else 'Источник карточки TripWise',
            'url': url,
            'attribution': ('© OpenStreetMap contributors. Название и положение по каталогу TripWise.'
                            if is_osm else 'Название, категория и положение по каталогу TripWise.'),
            'license': 'ODbL 1.0' if is_osm else None,
            'license_url': 'https://www.openstreetmap.org/copyright' if is_osm else None,
        },
    }


def catalog_story(poi):
    if poi['category'] not in CATALOG_CATEGORIES:
        return None
    name = expand_names(poi['name'])
    city = CITY_NAMES[poi['city']]
    context = poi.get('catalog_context') or {}
    category = 'Музей' if poi['category'] == 'museums' else 'Историческое место'
    short = f'{category} · {city}. «{name}».'
    if context.get('address'):
        short += f' Адрес: {context["address"]}.'
    short += ' Проверенной исторической справки пока нет.'
    return {
        'short_text': short, 'full_text': None, 'facts': [],
        'sources': [context.get('source') or {'title': 'Каталог TripWise', 'url': CATALOG_URL,
                                             'attribution': 'Название и категория из каталога TripWise.'}],
        'match': {'wikidata_id': None, 'confidence': 'catalog', 'method': 'catalog_id'},
        'image': None, 'coverage': 'catalog',
    }
