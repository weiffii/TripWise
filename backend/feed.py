"""Лента: публикуются только выбранные владельцем сохранённые маршруты."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.accounts import current_user, database, same_origin

router = APIRouter(prefix='/api/discover')
CITIES = {'moscow': 'Россия · Москва', 'shanghai': 'Китай · Шанхай'}
PLACES = {
    'zaryadye': ('Парк «Зарядье»', 'moscow', 'Парк рядом с Кремлём. С прогулочных дорожек открывается вид на Москву-реку и исторические здания Варварки.'),
    'yuyuan': ('Квартал Юйюань', 'shanghai', 'Исторический квартал вокруг сада Юйюань. Здесь можно пройтись по торговым улочкам и рассмотреть традиционную архитектуру. На фото — фасад в квартале.'),
    'bund': ('Набережная Вайтань', 'shanghai', 'Прогулочная набережная на западном берегу Хуанпу. Отсюда видно вечернюю панораму небоскрёбов Пудуна.'),
    'ukraina': ('Гостиница «Украина»', 'moscow', 'Одна из московских высоток на изгибе Москвы-реки. На здание хорошо смотреть с противоположной набережной.'),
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


def card(db, kind, key):
    if kind == 'place':
        if key not in PLACES:
            raise HTTPException(404, 'Место не найдено.')
        title, city, description = PLACES[key]
        photo = {'bund': 'shanghai', 'ukraina': 'moscow'}.get(key, key)
    else:
        row = db.execute('SELECT p.city, p.plan FROM planned_trips p JOIN feed_routes f USING(route_id) WHERE p.route_id=?', (key,)).fetchone()
        if row is None or row['city'] not in CITIES:
            raise HTTPException(404, 'Публикация не найдена.')
        city = photo = row['city']
        days = json.loads(row['plan']).get('days', [])
        title = 'Маршрут · ' + CITIES[city].split(' · ')[1]
        description = f'План прогулок по городу · дней: {len(days)}'
    return dict(kind=kind, id=key, title=title, location=CITIES[city], description=description, image=f'/assets/feed/{photo}.jpg')


@router.get('')
def discover():
    with database() as db:
        routes = db.execute('SELECT route_id FROM feed_routes ORDER BY published_at DESC, route_id LIMIT 60')
        return [*(card(db, 'route', row[0]) for row in routes), *(card(db, 'place', key) for key in PLACES)]


@router.get('/favorites')
def favorites(user=Depends(current_user)):
    with database() as db:
        rows = db.execute("""SELECT kind,item_id FROM feed_favorites WHERE owner_id=?
            AND (kind='place' OR EXISTS (SELECT 1 FROM feed_routes WHERE route_id=item_id))
            ORDER BY rowid DESC""", (user['id'],))
        return [card(db, *row) for row in rows]


@router.get('/item/{kind}/{key}')
def detail(kind: Literal['route', 'place'], key: str):
    with database() as db:
        item = card(db, kind, key)
        if kind == 'route':
            plan = json.loads(db.execute('SELECT plan FROM planned_trips WHERE route_id=?', (key,)).fetchone()[0])
            from backend.shanghai import catalog
            city = db.execute('SELECT city FROM planned_trips WHERE route_id=?', (key,)).fetchone()[0]
            names = {place['id']: place['name'] for place in catalog(city, include_legacy=True)}
            item['days'] = [
                [names[event['poi_id']] for event in day.get('events', day.get('visits', []))
                 if event.get('type', 'visit') == 'visit' and event.get('poi_id') in names]
                for day in plan.get('days', [])
            ]
        return item


@router.put('/favorite/{kind}/{key}', dependencies=[Depends(same_origin)])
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
        row = db.execute('SELECT city FROM planned_trips WHERE route_id=? AND owner_id=?', (key, user['id'])).fetchone()
        if row is None or row['city'] not in CITIES:
            raise HTTPException(404, 'Сохранённый маршрут не найден.')
        if enabled:
            db.execute('INSERT OR IGNORE INTO feed_routes(route_id) VALUES (?)', (key,))
        else:
            db.execute('DELETE FROM feed_routes WHERE route_id=?', (key,))
            db.execute("DELETE FROM feed_favorites WHERE kind='route' AND item_id=?", (key,))
    return {'enabled': enabled}
