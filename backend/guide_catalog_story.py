"""Короткий рассказ о месте на основе данных каталога TripWise."""

import re
from math import asin, cos, radians, sin, sqrt
from urllib.parse import urlsplit

from backend.guide_text import expand_names
from backend.place_catalog import city_places, place_summary


CATALOG_CATEGORIES = {'museums', 'history'}
CITY_NAMES = {'moscow': 'Москва', 'shanghai': 'Шанхай'}
OSM_TYPES = {'node', 'way', 'relation'}
CATALOG_URL = 'https://github.com/weiffii/TripWise'
LANDMARKS = {
    'moscow': ('osm-r-1360641', 'osm-r-2421978', 'moscow-cultural-609'),
    'shanghai': ('shanghai-demo:bund', 'shanghai-demo:yu-garden', 'shanghai-demo:shanghai-museum'),
}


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
    tags = raw.get('osm_tags') or raw.get('tags') or {}
    return {
        'area': location if location.casefold() != CITY_NAMES[city].casefold() else '',
        'address': clean(raw.get('address'), 240),
        'memorial_type': tags.get('memorial') if isinstance(tags, dict) else None,
        'source': {
            'title': 'OpenStreetMap' if is_osm else 'Источник карточки TripWise',
            'url': url,
            'attribution': ('© OpenStreetMap contributors. Название и положение по каталогу TripWise.'
                            if is_osm else 'Название, категория и положение по каталогу TripWise.'),
            'license': 'ODbL 1.0' if is_osm else None,
            'license_url': 'https://www.openstreetmap.org/copyright' if is_osm else None,
        },
    }


def landmark_text(poi):
    coords = poi['coordinates']
    lat, lon = map(radians, (coords['latitude'], coords['longitude']))
    catalog = city_places(poi['city'])
    nearby = []
    for key in LANDMARKS[poi['city']]:
        if key == poi['poi_id'] or key not in catalog:
            continue
        place = place_summary(catalog[key])
        other_lat, other_lon = map(radians, (place['lat'], place['lon']))
        hav = sin((lat - other_lat) / 2) ** 2 + cos(lat) * cos(other_lat) * sin((lon - other_lon) / 2) ** 2
        distance = 12_742_000 * asin(sqrt(min(1, hav)))
        if 150 <= distance <= 3000:
            nearby.append((distance, place['name']))
    if not nearby:
        return ''
    distance, landmark = min(nearby)
    return f'Отсюда до места «{expand_names(landmark)}» около {round(distance / 100) * 100} метров по прямой.'


def observation(name, museum, memorial_type):
    if museum:
        return ('Если экспозиция открыта, начните с одного предмета и его этикетки. '
                'Материал, дата и место создания могут рассказать о предмете больше, чем форма. '
                'Затем сравните его с соседним экспонатом: так проще заметить, как музей раскрывает тему коллекции.')
    if memorial_type in {'plaque', 'pavement_plaque'}:
        return ('Посмотрите, какие имена, даты или события указаны на памятной доске. '
                'Надпись показывает, за что здесь помнят человека или событие. '
                'Расположение доски относительно входа помогает заметить связь с местом.')
    if memorial_type or re.search(r'\b(?:памятник|монумент|мемориал|бюст|стела)\b', name, re.I):
        return ('У памятника стоит рассмотреть отдельно саму композицию и основание. '
                'Если сохранилась надпись, она подскажет, какому человеку или событию посвящено место. '
                'Положение фигур и направление их взгляда можно заметить, посмотрев сбоку.')
    if re.search(r'\b(?:храм|церковь|собор|монастырь)\b', name, re.I):
        return ('С доступной стороны здания можно сравнить очертания входа и верхней части. '
                'Присмотритесь к форме окон и тому, как отделка выделяет важные детали. '
                'Разные ракурсы помогают увидеть, как постройка устроена относительно улицы.')
    return ('Чтобы рассмотреть место, начните с общего вида и затем посмотрите на доступные детали. '
            'У здания можно сравнить верхние и нижние этажи, отделку и расположение входов. '
            'Если есть памятная доска, она поможет понять, с каким человеком или событием связано это место.')


def catalog_story(poi):
    if poi['category'] not in CATALOG_CATEGORIES:
        return None
    name = expand_names(poi['name'])
    context = poi.get('catalog_context') or {}
    museum = poi['category'] == 'museums'
    category = 'музейная остановка' if museum else 'историческое место'
    intro = f'«{name}» — {category} в городе {CITY_NAMES[poi["city"]]}.'
    facts = []
    if context.get('area'):
        facts.append({'title': 'Расположение', 'text': f'По каталогу эта точка находится здесь: {context["area"]}.'})
    if landmark := landmark_text(poi):
        facts.append({'title': 'Ориентир на карте', 'text': landmark})
    if context.get('address'):
        facts.append({'title': 'Адрес по каталогу', 'text': context['address']})
    tip = observation(name, museum, context.get('memorial_type'))
    summary = ' '.join([intro, *(fact['text'] for fact in facts[:1] if fact['title'] != 'Адрес по каталогу'),
                        tip.split('. ', 1)[0] + '.'])
    narrative = '\n\n'.join([intro, tip, *(fact['text'] for fact in facts if fact['title'] != 'Адрес по каталогу')])
    return {
        'short_text': summary, 'full_text': narrative,
        'facts': [{'title': 'На что посмотреть', 'text': tip}, *facts],
        'sources': [context.get('source') or {'title': 'Каталог TripWise', 'url': CATALOG_URL,
                                             'attribution': 'Название и категория из каталога TripWise.'}],
        'match': {'wikidata_id': None, 'confidence': 'catalog', 'method': 'catalog_id'},
        'image': None, 'coverage': 'catalog',
    }
