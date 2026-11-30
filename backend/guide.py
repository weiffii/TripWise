"""Аудиогиды маршрута и общий кэш проверенных материалов."""

from datetime import datetime, timezone
from math import isfinite
import json
import re
from threading import Lock
from time import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from backend.accounts import current_user, database, same_origin
from backend.guide_catalog_story import CATALOG_CATEGORIES, catalog_context, catalog_story
from backend.guide_stories import curated_story
from backend.guide_editorial import editorial_story
from backend.guide_text import expand_names
from backend.guide_photos import place_photo, place_gallery
from backend.guide_wikimedia import WikimediaUnavailable, build_story, find_photos
from backend.place_catalog import city_places, legacy_places, place_summary


router = APIRouter(prefix='/api/guide', tags=['Аудиогид'], dependencies=[Depends(current_user)])
City = Literal['moscow', 'shanghai']
POI_ID_MAX = 512
LANGUAGE = 'ru'
VERSION = '4'
PREVIOUS_VERSION = '3'
POSITIVE_TTL = 30 * 86400
NEGATIVE_TTL = 86400
STALE_TTL = 180 * 86400
LOOKUP_LOCKS = [Lock() for _ in range(32)]
GUIDE_CATEGORIES = {'museums', 'history', 'nature', 'unusual'}
EXCLUDED_CATEGORIES = {'cafes', 'shopping', 'viewpoints', 'entertainment'}
EXCLUDED_KINDS = {
    'restaurant', 'cafe', 'bar', 'food_court', 'shopping_center', 'shop', 'market',
    'viewpoint', 'amusement_park', 'attraction_ride', 'entertainment', 'hotel', 'station', 'transport',
}
EXCLUDED_NAMES = re.compile(
    r'^(?:тц|трц|торговый (?:центр|комплекс)|смотровая площадка|колесо обозрения|'
    r'парк аттракционов|развлекательный центр|батутный центр|аквапарк|'
    r'ресторан|кофейня|кафе|бар|отель|гостиница)(?:\b|$)', re.IGNORECASE)
MUSEUM_NAME = re.compile(r'\bмузей\b', re.IGNORECASE)
HISTORIC_NAME = re.compile(
    r'^(?:памятник|монумент|мемориал|усадьба|городская усадьба|собор|храм|церковь|монастырь)\b',
    re.IGNORECASE,
)
QID = re.compile(r'Q[1-9][0-9]*\Z')


class AvailabilityRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    poi_ids: list[Annotated[str, Field(min_length=1, max_length=POI_ID_MAX)]] = Field(max_length=256)


def init_guide():
    with database() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS guide_stories (
            city TEXT NOT NULL, poi_id TEXT NOT NULL, language TEXT NOT NULL, version TEXT NOT NULL,
            updated_at REAL NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (city, poi_id, language, version)
        )''')

        db.execute("""CREATE TABLE IF NOT EXISTS guide_photo_cache (
            city TEXT NOT NULL, poi_id TEXT NOT NULL, checked_at REAL NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY(city, poi_id)
        )""")


def cached_photos(db, city, poi_id):
    row = db.execute('SELECT checked_at,payload FROM guide_photo_cache WHERE city=? AND poi_id=?',
                     (city, poi_id)).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, [])


@router.get('/poi/{poi_id}/photos')
def point_photos(city: City, poi_id: Annotated[str, Path(min_length=1, max_length=POI_ID_MAX)]):
    return lookup_point_photos(city, poi_id)


def lookup_point_photos(city, poi_id, *, public_catalog=False, refresh_missing=False):
    poi = get_poi(city, poi_id)
    if not poi or not eligible(poi, public_catalog=public_catalog):
        return {'images': []}
    with LOOKUP_LOCKS[hash((city, poi_id)) % len(LOOKUP_LOCKS)]:
        with database() as db:
            checked_at, cached = cached_photos(db, city, poi_id)
        photos = place_gallery(city, poi_id, {'images': cached})
        ttl = POSITIVE_TTL if cached else (0 if refresh_missing else NEGATIVE_TTL)
        if len(photos) >= 2 or time() - checked_at < ttl:
            return {'images': photos}
        try:
            found = find_photos(poi)
        except WikimediaUnavailable:
            return {'images': photos}
        with database() as db:
            db.execute('INSERT OR REPLACE INTO guide_photo_cache VALUES (?,?,?,?)',
                       (city, poi_id, time(), json.dumps(found)))
        return {'images': place_gallery(city, poi_id, {'images': found})}


def guide_category(raw):
    categories = raw.get('categories') or ()
    primary = raw.get('primary_category') or next(iter(categories), None)
    if primary in EXCLUDED_CATEGORIES:
        return primary
    name = raw['name'].strip()
    if raw.get('kind') == 'museum' or 'museums' in categories or MUSEUM_NAME.search(name):
        return 'museums'
    if raw.get('kind') == 'historic' or 'history' in categories or HISTORIC_NAME.match(name):
        return 'history'
    return primary


def get_poi(city, poi_id):
    raw = city_places(city).get(poi_id)
    if raw is None and city == 'moscow':
        raw = legacy_places().get(poi_id)
    if raw is None:
        return None
    point = place_summary(raw)
    source_ids = raw.get('source_ids') or {}
    provenance = raw.get('provenance') or {}
    category = guide_category(raw)
    wikidata_id = source_ids.get('wikidata_id') or raw.get('wikidata_id') or raw.get('wikidata')
    aliases = dict.fromkeys([*(raw.get('alternative_names') or ()), *(raw.get('names') or {}).values(),
                            raw.get('name_original'), raw.get('name_ru')])
    return {
        'poi_id': poi_id, 'city': city, 'name': point['name'], 'category': category,
        'kind': point['kind'], 'coordinates': {'latitude': point['lat'], 'longitude': point['lon']},
        'aliases': [alias for alias in aliases if isinstance(alias, str) and alias and alias != point['name']],
        'wikidata_id': wikidata_id if isinstance(wikidata_id, str) and QID.fullmatch(wikidata_id) else None,
        'catalog_context': catalog_context(raw, city) if category in CATALOG_CATEGORIES else None,
        'synthetic': bool(provenance.get('is_synthetic') or 'synthetic' in provenance.get('identity', '')
                          or raw.get('source_type') == 'synthetic'),
    }


def eligible(poi, *, public_catalog=False):
    if poi.get('synthetic'):
        return False
    if not public_catalog and (poi['category'] not in GUIDE_CATEGORIES or poi.get('kind') in EXCLUDED_KINDS
                               or EXCLUDED_NAMES.match(poi['name'].strip())):
        return False
    coords = poi.get('coordinates') or {}
    lat, lon = coords.get('latitude'), coords.get('longitude')
    return (type(lat) in (int, float) and isfinite(lat) and -90 <= lat <= 90
            and type(lon) in (int, float) and isfinite(lon) and -180 <= lon <= 180)


def response_for(poi, status, story=None, updated=None, stale=False):
    if story:
        story = {**story, **{key: expand_names(story[key]) for key in ('short_text', 'full_text')
                             if isinstance(story.get(key), str)}}
    return {
        **{key: poi[key] for key in ('poi_id', 'city', 'name', 'category')},
        'status': status, 'language': LANGUAGE, 'version': VERSION,
        'short_text': None, 'full_text': None, 'facts': [], 'sources': [],
        'match': None, **(story or {}),
        'image': (story or {}).get('image') or place_photo(poi['city'], poi['poi_id']),
        'images': place_gallery(poi['city'], poi['poi_id'], story),
        'updated_at': datetime.fromtimestamp(updated, timezone.utc).isoformat() if updated is not None else None,
        'stale': stale,
    }


def fallback_response(poi, research_status, updated=None):
    backup = curated_story(poi['city'], poi['poi_id'])
    if backup:
        return response_for(poi, 'available', backup)
    story = catalog_story(poi)
    if story:
        return response_for(poi, 'available', {**story, 'research_status': research_status}, updated)
    return response_for(poi, 'temporarily_unavailable' if research_status == 'temporarily_unavailable'
                        else 'unavailable', updated=updated)


def stored_stories(city, ids, version=VERSION):
    if not ids:
        return {}
    slots = ','.join('?' for _ in ids)
    with database() as db:
        rows = db.execute(f'''SELECT poi_id, updated_at, payload FROM guide_stories
            WHERE city = ? AND language = ? AND version = ? AND poi_id IN ({slots})''',
                          (city, LANGUAGE, version, *ids)).fetchall()
    return {row['poi_id']: (row['updated_at'], json.loads(row['payload'])) for row in rows}


def save_story(city, poi_id, story, now):
    with database() as db:
        db.execute('''INSERT INTO guide_stories VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (city, poi_id, language, version) DO UPDATE SET
            updated_at = excluded.updated_at, payload = excluded.payload''',
                   (city, poi_id, LANGUAGE, VERSION, now, json.dumps(story, ensure_ascii=False)))


@router.post('/availability', dependencies=[Depends(same_origin)])
def availability(city: City, body: AvailabilityRequest):
    ids = list(dict.fromkeys(body.poi_ids))
    cached = stored_stories(city, ids)
    old = stored_stories(city, [key for key in ids if key not in cached], PREVIOUS_VERSION)
    now = time()
    with database() as db:
        photo_cache = {poi: cached_photos(db, city, poi)[1] for poi in ids}
    items = []
    for poi_id in ids:
        poi = get_poi(city, poi_id)
        status = 'excluded'
        detail = {}
        if poi and eligible(poi):
            status = 'unknown'
            if poi_id in cached or poi_id in old:
                updated, story = cached.get(poi_id, old.get(poi_id))
                if story and now - updated <= STALE_TTL:
                    status = 'available'
                elif poi_id in cached and not story and now - updated < NEGATIVE_TTL:
                    status = 'unavailable'
            if editorial_story(city, poi_id) or curated_story(city, poi_id):
                status = 'available'
            elif poi['category'] in CATALOG_CATEGORIES:
                detail['needs_research'] = status == 'unknown'
                status = 'available'
        photos = place_gallery(city, poi_id, {'images': photo_cache[poi_id]})
        if photos:
            detail['image'] = photos[0]
        items.append({'poi_id': poi_id, 'status': status, 'category': poi['category'] if poi else None, **detail})
    return {'items': items}


@router.get('/poi/{poi_id}')
def point_guide(city: City, poi_id: Annotated[str, Path(min_length=1, max_length=POI_ID_MAX)], quick: bool = False):
    return guide_reference(city, poi_id, quick=quick)


def guide_reference(city, poi_id, *, quick=False, research=False, public_catalog=False):
    poi = get_poi(city, poi_id)
    if poi is None:
        raise HTTPException(404, 'Место отсутствует в каталоге.')
    curated = editorial_story(city, poi_id)
    if curated and not research:
        return response_for(poi, 'available', curated)
    if not eligible(poi, public_catalog=public_catalog):
        return response_for(poi, 'excluded')
    if quick and poi['category'] in CATALOG_CATEGORIES:
        now = time()
        current = stored_stories(city, [poi_id]).get(poi_id)
        if current is not None:
            updated, story = current
            if story and now - updated <= STALE_TTL:
                return response_for(poi, 'available', story, updated, stale=now - updated >= POSITIVE_TTL)
            if not story and now - updated < NEGATIVE_TTL:
                return fallback_response(poi, 'unavailable', updated)
        updated, story = stored_stories(city, [poi_id], PREVIOUS_VERSION).get(poi_id, (0, None))
        if story and now - updated <= STALE_TTL:
            return response_for(poi, 'available', story, updated, stale=True)
        return fallback_response(poi, 'pending')
    if research and curated:
        verified = guide_reference_from_sources(poi)
        if (verified.get('match') or {}).get('confidence') == 'high':
            return {**verified, 'full_text': curated['full_text'] + '\n\n' + verified['full_text'],
                    'facts': curated['facts'] + verified['facts'],
                    'sources': curated['sources'] + verified['sources']}
        return response_for(poi, 'available', curated)
    return guide_reference_from_sources(poi)


def guide_reference_from_sources(poi):
    city, poi_id = poi['city'], poi['poi_id']
    # A repeat click or concurrent request for the same object shares the result.
    with LOOKUP_LOCKS[hash((city, poi_id)) % len(LOOKUP_LOCKS)]:
        now = time()
        updated, story = stored_stories(city, [poi_id]).get(poi_id, (0, None))
        if updated and now - updated < (POSITIVE_TTL if story else NEGATIVE_TTL):
            return (response_for(poi, 'available', story, updated) if story
                    else fallback_response(poi, 'unavailable', updated))
        if not story:
            updated, story = stored_stories(city, [poi_id], PREVIOUS_VERSION).get(poi_id, (0, None))
        try:
            refreshed = build_story(poi)
        except WikimediaUnavailable:
            if story and now - updated <= STALE_TTL:
                return response_for(poi, 'available', story, updated, stale=True)
            return fallback_response(poi, 'temporarily_unavailable')
        updated = time()
        save_story(city, poi_id, refreshed, updated)
        return (response_for(poi, 'available', refreshed, updated) if refreshed
                else fallback_response(poi, 'unavailable', updated))


def route_guide_briefs(city, plan, *, include_catalog=False):
    """Attach available history at route creation, with no external requests."""
    keys = set()
    for day in plan.get('days', []):
        meals = {slot.get('poi_id') for slot in plan.get('moscow_meals', {}).get(day.get('date'), {}).values()}
        keys.update(event['poi_id'] for event in day.get('events', day.get('visits', []))
                    if event.get('type', 'visit') == 'visit' and event.get('poi_id') and event['poi_id'] not in meals)
    cached = {}
    ids = sorted(keys)
    for start in range(0, len(ids), 256):
        batch = ids[start:start + 256]
        cached.update(stored_stories(city, batch, PREVIOUS_VERSION))
        cached.update({key: item for key, item in stored_stories(city, batch).items() if item[1]})
    result = {}
    for key in ids:
        poi = get_poi(city, key)
        if not poi or not eligible(poi):
            continue
        updated, known = cached.get(key, (0, None))
        source = editorial_story(city, key) or (known if time() - updated <= STALE_TTL else None) or curated_story(city, key)
        if source:
            result[key] = response_for(poi, 'available', source)
        elif include_catalog and poi['category'] in CATALOG_CATEGORIES:
            result[key] = fallback_response(poi, 'unavailable')
        else:
            result[key] = response_for(poi, 'pending')
    return result
