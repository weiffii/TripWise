"""Лента: публикуются только выбранные владельцем сохранённые маршруты."""
import json
import sqlite3
from time import time
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.mai_guide import feed_story, queue_guide
from backend.guide_editorial import editorial_story
from backend.guide_photos import place_photo, place_gallery
from backend.accounts import current_user, database, same_origin

router = APIRouter(prefix='/api/discover')
CITIES = {'moscow': 'Россия · Москва', 'shanghai': 'Китай · Шанхай'}
PLACES = {
    'zaryadye': ('Парк «Зарядье»', 'moscow', 'Парк рядом с Кремлём. С прогулочных дорожек открывается вид на Москву-реку и исторические здания Варварки.'),
    'yuyuan': ('Квартал Юйюань', 'shanghai', 'Исторический квартал вокруг сада Юйюань. Здесь можно пройтись по торговым улочкам и рассмотреть традиционную архитектуру. На фото — фасад в квартале.'),
    'bund': ('Набережная Вайтань', 'shanghai', 'Прогулочная набережная на западном берегу Хуанпу. Отсюда видно вечернюю панораму небоскрёбов Пудуна.'),
    'ukraina': ('Гостиница «Украина»', 'moscow', 'Одна из московских высоток на изгибе Москвы-реки. На здание хорошо смотреть с противоположной набережной.'),
}
PLANNING_POINTS = {
    'zaryadye': 'moscow-cultural-p50',
    'yuyuan': 'shanghai-demo:yu-garden',
    'bund': 'shanghai-demo:bund',
}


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


def visit_ids(plan):
    for day in plan.get('days', []):
        meals = {slot.get('poi_id') for slot in plan.get('moscow_meals', {}).get(day.get('date'), {}).values()}
        for event in day.get('events', day.get('visits', [])):
            point = event.get('poi_id')
            if point and point not in meals and event.get('type', 'visit') == 'visit':
                yield point


def published_places(db):
    for row in db.execute('SELECT p.city, p.plan FROM planned_trips p JOIN feed_routes f USING(route_id)'):
        for point in visit_ids(json.loads(row['plan'])):
            yield f'{row["city"]}:{point}'


def card(db, kind, key, known_places=None):
    if kind == 'place':
        if key not in PLACES:
            if key not in (known_places if known_places is not None else set(published_places(db))):
                raise HTTPException(404, 'Место не найдено.')
            from backend.guide import get_poi, stored_stories, fallback_response, PREVIOUS_VERSION, cached_photos
            city, point = key.split(':', 1)
            poi = get_poi(city, point)
            if not poi:
                raise HTTPException(404, 'Место не найдено.')
            story = (stored_stories(city, [point]).get(point) or stored_stories(city, [point], PREVIOUS_VERSION).get(point) or (0, None))[1] or {}
            try:
                _, cached = cached_photos(db, city, point)
            except sqlite3.OperationalError as error:
                if 'no such table' not in str(error): raise
                cached = []
            story = {**story, 'images': [*cached, *(story.get('images') or [])]}
            gallery = place_gallery(city, point, story)
            photo = next(iter(gallery), {})
            summary = (feed_story(db, city, point) or {}).get('short_text') or (editorial_story(city, point) or {}).get('short_text') or story.get('short_text') or fallback_response(poi, 'unavailable').get('short_text')

            return dict(kind=kind, id=key, title=poi['name'], location=CITIES[city],
                        city=city, point=point, images=gallery, description=summary or 'Подтверждённое описание пока недоступно.', image=photo.get('url'), source=photo.get('source_url'),
                        credit=' · '.join(filter(None, (photo.get('author'), photo.get('license')))))
        title, city, description = PLACES[key]
        photo = {'bund': 'shanghai', 'ukraina': 'moscow'}.get(key, key)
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
        result = [card(db, 'route', row[0]) for row in routes]
        keys = dict.fromkeys(published_places(db))
        for key in [*PLACES, *keys]:
            try:
                result.append(card(db, 'place', key, keys))
            except HTTPException as error:
                if error.status_code != 404:
                    raise
        return result


@router.get('/favorites')
def favorites(user=Depends(current_user)):
    with database() as db:
        rows = db.execute("""SELECT kind,item_id FROM feed_favorites WHERE owner_id=?
            AND (kind='place' OR EXISTS (SELECT 1 FROM feed_routes WHERE route_id=item_id))
            ORDER BY rowid DESC""", (user['id'],))
        keys = set(published_places(db))
        items = [card(db, row[0], row[1], keys) for row in rows
                 if row[0] == 'route' or row[1] in PLACES or row[1] in keys]
        for item in items:
            if item['kind'] == 'place' and item['id'] in PLANNING_POINTS:
                item['point'] = PLANNING_POINTS[item['id']]
        return items


@router.get('/item/{kind}/{key:path}')
def detail(kind: Literal['route', 'place'], key: str):
    with database() as db:
        item = card(db, kind, key)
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
