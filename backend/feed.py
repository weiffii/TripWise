"""Лента: публикуются только выбранные владельцем сохранённые маршруты."""
import json
import math
import unicodedata
import sqlite3
from functools import lru_cache
from itertools import zip_longest
from time import time
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.mai_guide import CACHE_REVISION, feed_story, queue_guide, story_sentences
from backend.guide_editorial import editorial_story
from backend.guide import cached_photos, get_poi, LANGUAGE, VERSION, PREVIOUS_VERSION, stored_stories
from backend.guide_photos import place_gallery
from backend.place_catalog import city_places
from backend.accounts import current_user, database, same_origin

router = APIRouter(prefix='/api/discover')
CITIES = {'moscow': 'Россия · Москва', 'shanghai': 'Китай · Шанхай'}
PLACES = {
    'zaryadye': ('Парк «Зарядье»', 'moscow', 'Парк рядом с Кремлём. С прогулочных дорожек открывается вид на Москву-реку и исторические здания Варварки.'),
    'yuyuan': ('Квартал Юйюань', 'shanghai', 'Исторический квартал вокруг сада Юйюань. Здесь можно пройтись по торговым улочкам и рассмотреть традиционную архитектуру. На фото — фасад в квартале.'),
    'bund': ('Набережная Вайтань', 'shanghai', 'Прогулочная набережная на западном берегу Хуанпу. Отсюда видно вечернюю панораму небоскрёбов Пудуна.'),
}
LEGACY_CARDS = {
    ('moscow', 'moscow-cultural-p50'): ('zaryadye', 'zaryadye'),
    ('shanghai', 'shanghai-demo:bund'): ('bund', 'shanghai'),
}
PLANNING_POINTS = {
    'zaryadye': 'moscow-cultural-p50',
    'yuyuan': 'shanghai-demo:yu-garden',
    'bund': 'shanghai-demo:bund',
}


City = Literal['moscow', 'shanghai']
NON_ATTRACTION_KINDS = {
    'restaurant', 'cafe', 'bar', 'food_court', 'fast_food', 'bakery',
    'hotel', 'hostel', 'guest_house', 'station', 'transport',
}


@lru_cache(maxsize=2)
def discover_catalog(city):
    """Canonical current catalog; synthetic identities are not public places."""
    records = {}
    for key, raw in city_places(city).items():
        provenance = raw.get('provenance') or {}
        category = raw.get('primary_category') or next(iter(raw.get('categories') or ()), None)
        if (provenance.get('is_synthetic') or 'synthetic' in provenance.get('identity', '')
                or raw.get('source_type') == 'synthetic' or category == 'cafes'
                or raw.get('kind') in NON_ATTRACTION_KINDS):
            continue
        records[key] = raw
    return records


def place_identity(key):
    city, separator, point = key.partition(':')
    if not separator or city not in CITIES or point not in discover_catalog(city):
        raise HTTPException(404, 'Место не найдено.')
    return city, point


def place_card(db, key, known_stories=None):
    city, point = place_identity(key)
    poi = get_poi(city, point)
    if not poi:
        raise HTTPException(404, 'Место не найдено.')
    if known_stories is None:
        known_stories = stored_stories(city, [point], PREVIOUS_VERSION)
        known_stories.update({k: v for k, v in stored_stories(city, [point]).items() if v[1]})
    story = known_stories.get(point, (0, None))[1] or {}
    try:
        _, cached = cached_photos(db, city, point)
    except sqlite3.OperationalError as error:
        if 'no such table' not in str(error):
            raise
        cached = []
    generated = feed_story(db, city, point) or {}
    gallery, summary, legacy, verified = place_materials(city, point, story, cached, generated)
    photo = next(iter(gallery), {})
    if summary:
        summary = ' '.join(story_sentences(summary)[:4])
    image_url = photo.get('url') or (f'/assets/feed/{legacy[1]}.jpg' if legacy else None)
    return dict(kind='place', id=key, title=poi['name'], location=CITIES[city],
                city=city, point=point, images=gallery,
                description=summary or 'Проверенное описание пока недоступно.',
                text_ready=bool(generated.get('short_text')),
                sources=generated.get('sources') or verified.get('sources') or [],
                image=image_url, source=photo.get('source_url'),
                credit=' · '.join(filter(None, (photo.get('author'), photo.get('license')))))


def place_materials(city, point, story, cached, generated):
    gallery = place_gallery(city, point, {**story, 'images': [*cached, *(story.get('images') or [])]})
    verified = editorial_story(city, point) or story
    legacy = LEGACY_CARDS.get((city, point))
    summary = generated.get('short_text') or verified.get('short_text') or (PLACES[legacy[0]][2] if legacy else None)
    return gallery, summary, legacy, verified


def ranked_places(db, keys):
    stories = {}
    for version in (PREVIOUS_VERSION, VERSION):
        rows = db.execute('SELECT city, poi_id, payload FROM guide_stories '
                          'WHERE language=? AND version=? AND payload IS NOT NULL', (LANGUAGE, version))
        stories.update({(row[0], row[1]): json.loads(row[2]) for row in rows})
    photos = {(row[0], row[1]): json.loads(row[2]) for row in db.execute(
        'SELECT city, poi_id, payload FROM guide_photo_cache')}
    generated = {(row[0], row[1]): json.loads(row[2]) for row in db.execute(
        'SELECT city, poi_id, payload FROM mai_feed_stories WHERE revision=?', (CACHE_REVISION,))}

    def completeness(key):
        city, _, point = key.partition(':')
        identity = city, point
        gallery, summary, legacy, _ = place_materials(
            city, point, stories.get(identity) or {}, photos.get(identity) or [], generated.get(identity) or {})
        return bool(gallery or legacy) + bool(summary and summary.strip())

    return sorted(keys, key=completeness, reverse=True)


@lru_cache(maxsize=3)
def browse_keys(city):
    def local_keys(destination):
        highlights = [point for alias, point in PLANNING_POINTS.items() if PLACES[alias][1] == destination]
        catalog = discover_catalog(destination)
        ordered = sorted(catalog, key=lambda key: (
            key not in highlights, destination == 'shanghai' and not key.startswith('shanghai-demo:'),
            (catalog[key].get('name_ru') or catalog[key]['name']).casefold(), key,
        ))
        return [f'{destination}:{key}' for key in ordered]

    if city:
        return tuple(local_keys(city))
    return tuple(key for pair in zip_longest(*(local_keys(destination) for destination in CITIES))
                 for key in pair if key)


def init_feed():
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS feed_routes (
                route_id TEXT PRIMARY KEY REFERENCES planned_trips(route_id) ON DELETE CASCADE,
                published_at INTEGER NOT NULL DEFAULT (unixepoch())
            );
            CREATE TABLE IF NOT EXISTS feed_favorites (
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind TEXT NOT NULL, item_id TEXT NOT NULL,
                PRIMARY KEY(owner_id, kind, item_id)
            );
        """)


def card(db, kind, key):
    if kind == 'place':
        if key not in PLACES:
            return place_card(db, key)
        title, city, description = PLACES[key]
        photo = 'shanghai' if key == 'bund' else key
    else:
        row = db.execute('SELECT p.city, p.plan, p.options FROM planned_trips p JOIN feed_routes f USING(route_id) WHERE p.route_id=?', (key,)).fetchone()
        if row is None or row['city'] not in CITIES:
            raise HTTPException(404, 'Публикация не найдена.')
        city = photo = row['city']
        days = json.loads(row['plan']).get('days', [])
        title = 'Маршрут · ' + CITIES[city].split(' · ')[1]
        description = f'План прогулок по городу · дней: {len(days)}'
    item = dict(kind=kind, id=key, title=title, location=CITIES[city], city=city, description=description, image=f'/assets/feed/{photo}.jpg')
    if kind == 'route':
        item['dates'] = [day['date'] for day in days if day.get('date')]
        item['pace'] = json.loads(row['options']).get('pace')
    return item


@router.get('')
def discover():
    with database() as db:
        routes = db.execute('SELECT route_id FROM feed_routes ORDER BY published_at DESC, route_id LIMIT 60')
        return [card(db, 'route', row[0]) for row in routes]


def normalize_search(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().replace('ё', 'е').split())


@lru_cache(maxsize=2)
def search_names(city):
    fields = ('name', 'name_ru', 'name_original', 'name_zh', 'name_en')
    return {key: normalize_search(' '.join(str(raw.get(field) or '') for field in fields)
                                  + ' ' + ' '.join(str(alias) for alias in raw.get('alternative_names') or []))
            for key, raw in discover_catalog(city).items()}


def practical_info(city, point):
    raw = city_places(city).get(point)
    if not raw:
        return None
    kind = raw.get('kind')
    category = raw.get('primary_category') or next(iter(raw.get('categories') or ()), None)
    food = category == 'cafes' or kind in {'restaurant', 'cafe', 'bar', 'food_court', 'bakery'}
    labels = {'museums': 'Музеи и выставки', 'history': 'История и архитектура', 'nature': 'Природа и парки',
              'viewpoints': 'Смотровые площадки', 'unusual': 'Необычные места', 'shopping': 'Шопинг',
              'entertainment': 'Развлечения', 'cafes': 'Кафе и рестораны'}
    kinds = {'museum': 'Музей', 'monument': 'Памятник', 'park': 'Парк', 'viewpoint': 'Смотровая площадка'}
    hours, weekly, approximate_hours = None, None, False
    if city == 'moscow':
        from backend.moscow import indexes
        planning = (indexes()[0].get(point) or {}).get('planning', {})
        hour_field = planning.get('opening_hours') or {}
        h = raw.get('opening_hours') or (raw.get('osm_tags') or raw.get('raw_osm_tags') or {}).get('opening_hours') or hour_field.get('value')
        if isinstance(h, str):
            hours = h
        elif isinstance(h, list) and len(h) == 7:
            weekly = [item if isinstance(item, (list, tuple)) and len(item) >= 2 else None for item in h]
            approximate_hours = hour_field.get('source_type') != 'source'
        price_field = planning.get('average_check_rub' if food else 'price_rub') or {}
        price = price_field.get('value', raw.get('price_rub'))
        approximate_price = price_field.get('source_type') != 'source'
    else:
        opening = raw.get('opening') or {}
        provenance = raw.get('provenance') or {}
        if isinstance(opening, dict) and opening.get('open') and opening.get('close'):
            weekly = [None if number in (opening.get('closed_weekdays') or []) else
                      [opening['open'], opening['close']] for number in range(1, 8)]
            approximate_hours = provenance.get('opening') != 'source'
        price = raw.get('avg_check_cny' if food else 'price_cny')
        approximate_price = provenance.get('price') != 'source'
    if type(price) not in (int, float) or not math.isfinite(price) or price < 0:
        price = None
    return {'category': kinds.get(kind) or labels.get(category, 'Достопримечательность'),
            'hours': hours, 'weekly': weekly, 'approximate_hours': approximate_hours,
            'price': price, 'currency': 'RUB' if city == 'moscow' else 'CNY',
            'approximate_price': approximate_price, 'food': food}


@router.get('/places')
def places(city: City | None = None, offset: int = Query(default=0, ge=0),
           limit: int = Query(default=30, ge=1, le=100), q: str = Query(default='', max_length=100)):
    keys = browse_keys(city)
    if terms := normalize_search(q).split():
        keys = [key for key in keys if all(term in search_names(key.partition(':')[0])[key.partition(':')[2]]
                                           for term in terms)]
    with database() as db:
        page = ranked_places(db, keys)[offset:offset + limit]
    stories = {}
    for destination in CITIES:
        points = [key.partition(':')[2] for key in page if key.startswith(destination + ':')]
        if points:
            previous = stored_stories(destination, points, PREVIOUS_VERSION)
            previous.update({key: item for key, item in stored_stories(destination, points).items() if item[1]})
            stories[destination] = previous
    with database() as db:
        items = [place_card(db, key, stories[key.partition(':')[0]]) for key in page]
    next_offset = offset + len(page)
    return {'items': items, 'total': len(keys), 'next_offset': next_offset if next_offset < len(keys) else None}


@router.get('/favorites')
def favorites(user=Depends(current_user)):
    with database() as db:
        rows = db.execute("""SELECT kind,item_id FROM feed_favorites WHERE owner_id=?
            AND (kind='place' OR EXISTS (SELECT 1 FROM feed_routes WHERE route_id=item_id))
            ORDER BY rowid DESC""", (user['id'],))
        items = []
        for kind, key in rows:
            try:
                item = card(db, kind, key)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
                continue
            if kind == 'place' and key in PLANNING_POINTS:
                item['point'] = PLANNING_POINTS[key]
            items.append(item)
        return items


@router.post('/place-content/{key:path}', status_code=202, dependencies=[Depends(same_origin)])
def place_content(key: str, user=Depends(current_user)):
    city, point = place_identity(key)
    queue_guide(city, {'days': [{'events': [{'type': 'visit', 'poi_id': point}]}]})
    return {'status': 'accepted'}


@router.get('/item/{kind}/{key:path}')
def detail(kind: Literal['route', 'place'], key: str):
    with database() as db:
        item = card(db, kind, key)
        if kind == 'place':
            item['practical'] = practical_info(item['city'], item.get('point') or PLANNING_POINTS.get(key))
        if kind == 'route':
            plan = json.loads(db.execute('SELECT plan FROM planned_trips WHERE route_id=?', (key,)).fetchone()[0])
            from backend.shanghai import catalog
            city = db.execute('SELECT city FROM planned_trips WHERE route_id=?', (key,)).fetchone()[0]
            names = {place['id']: place['name'] for place in catalog(city, include_legacy=True)}
            item['days'] = []
            for day in plan.get('days', []):
                stops = []
                for event in day.get('events', day.get('visits', [])):
                    name = names.get(event.get('poi_id'))
                    if not name or event.get('type', 'visit') not in {'visit', 'meal'}:
                        continue
                    start, end = (event.get(field) for field in ('start_at', 'end_at'))
                    stops.append(dict(name=name, start=start[11:16] if isinstance(start, str) else None,
                                      end=end[11:16] if isinstance(end, str) else None))
                item['days'].append(dict(date=day.get('date'), stops=stops))
        return item


@router.put('/favorite/{kind}/{key:path}', dependencies=[Depends(same_origin)])
def favorite(kind: Literal['route', 'place'], key: str, enabled: bool, user=Depends(current_user)):
    with database() as db:
        if enabled:
            card(db, kind, key)
            db.execute('INSERT OR IGNORE INTO feed_favorites VALUES (?,?,?)', (user['id'], kind, key))
        else:
            db.execute('DELETE FROM feed_favorites WHERE owner_id=? AND kind=? AND item_id=?', (user['id'], kind, key))
    return {'enabled': enabled}


@router.get('/publish/{key}')
def publication(key: str, user=Depends(current_user)):
    with database() as db:
        return {'enabled': bool(db.execute('SELECT 1 FROM feed_routes JOIN planned_trips USING(route_id) WHERE route_id=? AND owner_id=?', (key, user['id'])).fetchone())}


@router.put('/publish/{key}', dependencies=[Depends(same_origin)])
def publish(key: str, enabled: bool, user=Depends(current_user)):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT city, plan FROM planned_trips WHERE route_id=? AND owner_id=?', (key, user['id'])).fetchone()
        if row is None or row['city'] not in CITIES:
            raise HTTPException(404, 'Сохранённый маршрут не найден.')
        if enabled:
            db.execute('INSERT OR IGNORE INTO feed_routes(route_id) VALUES (?)', (key,))
        else:
            db.execute('DELETE FROM feed_routes WHERE route_id=?', (key,))
            db.execute("DELETE FROM feed_favorites WHERE kind='route' AND item_id=?", (key,))
    if enabled:
        queue_guide(row['city'], json.loads(row['plan']))
    return {'enabled': enabled}

@router.get('/route/{key}')
def public_plan(key: str):
    from backend.guide import route_guide_briefs

    with database() as db:
        row = db.execute("SELECT p.* FROM planned_trips p JOIN feed_routes f USING(route_id) WHERE route_id=?", (key,)).fetchone()
        if row is None:
            raise HTTPException(404, 'Публикация не найдена.')
        options = json.loads(row['options'])
        plan = json.loads(row['plan'])
        from backend.shanghai import catalog_selection, CatalogSelection
        ids = list(dict.fromkeys([*(plan.get('suggested_poi_ids') or []),
            *(event['poi_id'] for day in plan.get('days', [])
              for event in day.get('events', day.get('visits', [])) if event.get('poi_id'))]))
        places = [place for start in range(0, len(ids), 256)
                  for place in catalog_selection(row['city'], CatalogSelection(poi_ids=ids[start:start + 256]))]
        guides = route_guide_briefs(row['city'], plan, include_catalog=True)
        for poi_id, guide in guides.items():
            prepared = feed_story(db, row['city'], poi_id)
            if prepared and prepared.get('full_text'):
                guides[poi_id] = {**guide, **prepared, 'status': 'available', 'coverage': 'sources'}
        return {'places': places, 'city': row['city'], 'version': row['version'], 'poi_snapshot_id': row['poi_snapshot_id'],
                'guide_briefs': guides,
                'plan': plan, 'options': {key: options.get(key) for key in ('transport', 'group')}}


@router.post('/route/{key}/copy', dependencies=[Depends(same_origin)])
def copy_route(key: str, user=Depends(current_user)):
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        route_id = uuid4().hex
        now = int(time())
        result = db.execute("""INSERT INTO planned_trips
            (route_id, owner_id, city, version, poi_snapshot_id, preferences, options, plan, created_at, updated_at)
            SELECT ?, ?, city, 1, poi_snapshot_id, preferences, options, plan, ?, ?
            FROM planned_trips JOIN feed_routes USING(route_id) WHERE route_id=?""",
            (route_id, user['id'], now, now, key))
        if not result.rowcount:
            raise HTTPException(404, 'Публикация не найдена.')
    return {'route_id': route_id}
