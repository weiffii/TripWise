"""Адаптер к отдельным профилям OSRM Москвы."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
import json
from math import ceil, isfinite
import os
from pathlib import Path
import re
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

from ai_ds.moscow_transit import _distance, build_graph, build_matrix


MAX_SNAP_METERS = 180
MAX_ENTRANCE_SNAP_METERS = 40
MAX_RESPONSE_BYTES = 512 * 1024
TABLE_SIDE = 40
TABLE_TIMEOUT_SECONDS = 4
LEGACY_PLANNING_PAIR_LIMIT = 32
GEOMETRY_TIMEOUT_SECONDS = 2
STATION_SEARCH_METERS = 1000
MAX_STATION_ENTRANCES = 3
PLATFORM_ACCESS_ESTIMATE_SECONDS = 120
PILOT_RAIL_CONFIG = Path(__file__).resolve().parents[1] / 'data/sources/moscow-rail-config.json'


@lru_cache(maxsize=2)
def rail_inputs(config_path):
    path = Path(config_path)
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    snapshot = json.loads((path.parent / config['osm_snapshot']).read_text(encoding='utf-8-sig'))

    def section(name, default):
        value = config.get(name, default)
        if isinstance(value, str):
            data = json.loads((path.parent / value).read_text(encoding='utf-8-sig'))
            return data.get(name, data) if isinstance(data, dict) else data
        return value

    graph = build_graph(snapshot, config['estimates'], section('transfers', []))
    nodes = {node['id']: node for node in snapshot['elements'] if node['type'] == 'node'}
    return graph, section('approaches', {}), nodes, section('station_entrances', {})


def rail_pairs(pois, endpoint=None, window=0, *, avoid_transit=(), require_transit=(), only_pairs=None):
    config = os.environ.get('MOSCOW_RAIL_CONFIG', str(PILOT_RAIL_CONFIG))
    if not config:
        return {}
    graph, approaches, nodes, entrances = rail_inputs(config)
    access = {}
    normalized = {}
    for poi, directions in approaches.items():
        for direction in ('enter', 'exit'):
            slots = normalized.setdefault(poi, {}).setdefault(direction, {})
            for stop, value in directions.get(direction, {}).items():
                if isinstance(value, dict):
                    slots[str(stop)] = value['duration_seconds']
                    access[poi, direction, int(stop)] = {
                        key: deepcopy(value[key]) for key in (
                            'geometry', 'geometry_verified', 'entrance_source_id', 'distance_meters', 'source_url',
                            'external_duration_seconds', 'internal_duration_seconds',
                        ) if key in value
                    }
                else:
                    slots[str(stop)] = value
    candidates = (routed_station_access(pois, entrances, graph, endpoint, window,
                                        avoid_transit=avoid_transit, require_transit=require_transit)
                  if entrances and endpoint else {})
    for (poi, direction, stop), leg in candidates.items():
        slots = normalized.setdefault(poi, {}).setdefault(direction, {})
        if str(stop) not in slots:
            slots[str(stop)] = leg['duration_seconds']
            access[poi, direction, stop] = leg
    def leg(pair):
        steps = pair['transport_steps']
        for step in steps:
            if step['kind'] == 'walk_access':
                key = pair['from_poi_id'], 'enter', step['to_stop']
            elif step['kind'] == 'walk_egress':
                key = pair['to_poi_id'], 'exit', step['from_stop']
            else:
                key = None
            if key in access:
                step.update(access[key])
            for key in ('from_stop', 'to_stop'):
                if step[key] in nodes:
                    node = nodes[step[key]]
                    step[key + '_location'] = {'name': node.get('tags', {}).get('name'),
                                               'coordinates': [node['lon'], node['lat']]}
        return {
            'status': 'known', 'duration_seconds': ceil(pair['duration_seconds']) + 90,
            'distance_meters': None, 'geometry': None, 'transport_steps': steps,
            'basis': 'geometric_estimate', 'source_id': 'osm-rail-estimated-time',
        }
    ids = [poi['id'] for poi in pois]
    matrix = build_matrix(graph, ids, normalized, avoid_transit=avoid_transit, only_pairs=only_pairs)
    pairs = {(pair['from_poi_id'], pair['to_poi_id']): leg(pair)
             for pair in matrix['pairs'] if pair['status'] == 'known'}
    alternatives = {}
    if require_transit:
        constrained = build_matrix(graph, ids, normalized, avoid_transit=avoid_transit,
                                   require_transit=require_transit, only_pairs=only_pairs)
        alternatives = {(pair['from_poi_id'], pair['to_poi_id']): leg(pair)
                        for pair in constrained['pairs'] if pair['status'] == 'known'}
    for key, alternative in alternatives.items():
        pairs[key] = {**pairs[key], 'required_transit_alternative': alternative}
    return pairs


def coordinates(poi):
    return {'lat': poi['coordinates']['latitude'], 'lon': poi['coordinates']['longitude']}


def routed_station_access(pois, entrances, graph, endpoint, window, *, avoid_transit=(), require_transit=()):
    """Связывает POI с указанными входами, сохраняя раздельные направления."""
    board, alight = {}, {}
    for (stop, trip), links in graph.items():
        for (target, target_trip), edge in links.items():
            kind = edge[0]
            if kind == 'wait_estimate' and target_trip[0].split(':', 1)[0] not in avoid_transit:
                board.setdefault(stop, set()).add(target_trip[0].split(':', 1)[0])
            if kind == 'alight' and trip[0].split(':', 1)[0] not in avoid_transit:
                alight.setdefault(target, set()).add(trip[0].split(':', 1)[0])
    by_entrance = {}
    for stop, points in entrances.items():
        stop = int(stop)
        if stop not in board and stop not in alight:
            continue
        for point in points:
            position = point['latitude'], point['longitude']
            source_id = point['source_id']
            if not source_id or not (-90 <= position[0] <= 90 and -180 <= position[1] <= 180):
                continue
            directions = by_entrance.setdefault((position, source_id), {'enter': set(), 'exit': set()})
            if point.get('can_enter') is True and stop in board:
                directions['enter'].add(stop)
            if point.get('can_exit') is True and stop in alight:
                directions['exit'].add(stop)

    def candidate_requests():
        for poi in pois:
            location = coordinates(poi)
            origin = location['lat'], location['lon']
            nearby = []
            for position, source_id in by_entrance:
                distance = _distance(location, {'lat': position[0], 'lon': position[1]})
                if distance <= STATION_SEARCH_METERS:
                    nearby.append((distance, position, source_id))
            nearby.sort()
            for direction in ('enter', 'exit'):
                reachable = board if direction == 'enter' else alight
                directional = [entry for entry in nearby if by_entrance[entry[1], entry[2]][direction]]
                selected = set(directional[:MAX_STATION_ENTRANCES])
                for kind in require_transit:
                    chosen = next((entry for entry in directional if any(
                        kind in reachable[stop] for stop in by_entrance[entry[1], entry[2]][direction]
                    )), None)
                    if chosen is not None:
                        selected.add(chosen)
                for distance, position, source_id in sorted(selected):
                    start, end = (origin, position) if direction == 'enter' else (position, origin)
                    yield poi['id'], position, source_id, direction, start, end

    def resolve(request):
        poi_id, position, source_id, direction, start, end = request
        radii = (MAX_SNAP_METERS, MAX_ENTRANCE_SNAP_METERS)
        route = road_pair(endpoint, start, end, window, radii if direction == 'enter' else radii[::-1])
        if not route or route['status'] != 'known':
            return []
        leg = {
            'duration_seconds': route['duration_seconds'] + PLATFORM_ACCESS_ESTIMATE_SECONDS,
            'geometry': route['geometry'],
            'geometry_verified': True,
            'entrance_source_id': source_id,
            'distance_meters': route['distance_meters'],
            'external_duration_seconds': route['duration_seconds'],
            'internal_duration_seconds': PLATFORM_ACCESS_ESTIMATE_SECONDS,
        }
        return [((poi_id, direction, stop), leg) for stop in by_entrance[position, source_id][direction]]

    access = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        for entries in executor.map(resolve, candidate_requests()):
            for key, leg in entries:
                old = access.get(key)
                if old is None or leg['duration_seconds'] < old['duration_seconds']:
                    access[key] = leg
    return access


def nonnegative(value):
    return type(value) in (int, float) and isfinite(value) and value >= 0


def valid_geometry(geometry):
    points = geometry.get('coordinates')
    return geometry.get('type') == 'LineString' and isinstance(points, list) and len(points) >= 2 and all(
        isinstance(point, list) and len(point) == 2 and
        all(type(value) in (int, float) for value in point) and
        -180 <= point[0] <= 180 and -90 <= point[1] <= 90 for point in points
    )


def missing_pair(status):
    return dict(status=status, duration_seconds=None, distance_meters=None,
                basis='routing_provider', source_id='moscow-osrm')


def road_pair(endpoint, origin, target, cache_window, radii=(MAX_SNAP_METERS, MAX_SNAP_METERS)):
    try:
        return _cached_road_pair(endpoint, origin, target, cache_window, radii)
    except OSError:
        return None


@lru_cache(maxsize=4096)
def _cached_road_pair(endpoint, origin, target, cache_window, radii):
    points = ';'.join(f'{point[1]},{point[0]}' for point in (origin, target))
    radius_query = ';'.join(map(str, radii))
    url = f'{endpoint.rstrip("/")}/{points}?overview=full&geometries=geojson&radiuses={radius_query}'
    try:
        with urlopen(url, timeout=3) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        if error.code != 400:
            raise
        with error:
            raw = error.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        return missing_pair('unknown')
    try:
        result = json.loads(raw)
        code = result['code']
        if code == 'NoRoute':
            return missing_pair('unreachable')
        if code != 'Ok':
            return missing_pair('unknown')
        route = result['routes'][0]
        waypoints = result['waypoints']
        if len(waypoints) != 2 or any(not nonnegative(point['distance']) or
                                     point['distance'] > radius for point, radius in zip(waypoints, radii)):
            return missing_pair('unknown')
        if not (nonnegative(route['duration']) and nonnegative(route['distance']) and
                valid_geometry(route['geometry'])):
            return missing_pair('unknown')
        return dict(status='known', duration_seconds=ceil(route['duration']) + 90,
                    distance_meters=round(route['distance']), geometry=route['geometry'],
                    basis='routing_provider', source_id='moscow-osrm')
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):
        return missing_pair('unknown')


road_pair.cache_clear = _cached_road_pair.cache_clear


def _provider_endpoint(mode):
    profile, port = {'car': ('CAR', 5002), 'walking': ('FOOT', 5001),
                     'public_transit': ('FOOT', 5001)}[mode]
    return os.environ.get(f'MOSCOW_OSRM_{profile}', f'http://127.0.0.1:{port}/route/v1/driving')


def _table_endpoint(endpoint):
    parts = urlsplit(endpoint)
    path = re.sub(r'/route/v1/([^/]+)/?$', r'/table/v1/\1', parts.path)
    return urlunsplit(parts._replace(path=path)) if path != parts.path and not parts.query and not parts.fragment else None


def _location(poi):
    point = coordinates(poi)
    return point['lat'], point['lon']


class _TableUnsupported(ValueError):
    pass


def _table_query(endpoint, origins, targets, deadline):
    locations = list(dict.fromkeys([*origins, *targets]))
    if len(locations) == 1:
        locations.append(locations[0])
    index = {location: i for i, location in enumerate(locations)}
    points = ';'.join(f'{lon},{lat}' for lat, lon in locations)
    source_ids = ';'.join(str(index[point]) for point in origins)
    destination_ids = ';'.join(str(index[point]) for point in targets)
    radii = ';'.join([str(MAX_SNAP_METERS)] * len(locations))
    url = (f'{endpoint}/{points}?sources={source_ids}&destinations={destination_ids}'
           f'&annotations=duration,distance&radiuses={radii}')
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError('OSRM planning table time limit exceeded')
    try:
        with urlopen(url, timeout=min(3, remaining)) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        with error:
            if error.code in (404, 405):
                raise _TableUnsupported from error
            if error.code != 400:
                raise
            raw = error.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise _TableUnsupported
    try:
        result = json.loads(raw)
        code = result['code']
        if code == 'NoSegment':
            # OSRM names the unsnappable point by its index in the request.
            found = re.search(r'coordinate\s+(\d+)', result.get('message', ''))
            if found and int(found[1]) < len(locations):
                missing = locations[int(found[1])]
                remaining_origins = [p for p in origins if p != missing]
                remaining_targets = [p for p in targets if p != missing]
                available = (_table_query(endpoint, remaining_origins, remaining_targets, deadline)
                             if remaining_origins and remaining_targets else {})
                return {(a, b): available.get((a, b), missing_pair('unknown'))
                        for a in origins for b in targets}
            raise _TableUnsupported
        if code == 'NoTable':
            return {(a, b): missing_pair('unreachable') for a in origins for b in targets}
        if code != 'Ok' or result.get('fallback_speed_cells'):
            raise _TableUnsupported
        durations, distances = result['durations'], result['distances']
        sources, destinations = result['sources'], result['destinations']
        if (len(sources) != len(origins) or len(destinations) != len(targets)
                or len(durations) != len(origins) or len(distances) != len(origins)
                or any(len(row) != len(targets) for row in [*durations, *distances])):
            raise _TableUnsupported
        origin_snaps = [nonnegative(point['distance']) and point['distance'] <= MAX_SNAP_METERS for point in sources]
        target_snaps = [nonnegative(point['distance']) and point['distance'] <= MAX_SNAP_METERS for point in destinations]
        rows = {}
        for i, origin in enumerate(origins):
            for j, target in enumerate(targets):
                duration, distance = durations[i][j], distances[i][j]
                if not origin_snaps[i] or not target_snaps[j]:
                    data = missing_pair('unknown')
                elif duration is None:
                    data = missing_pair('unreachable')
                elif nonnegative(duration) and nonnegative(distance):
                    data = dict(status='known', duration_seconds=ceil(duration) + 90,
                                distance_meters=round(distance), basis='routing_provider', source_id='moscow-osrm')
                else:
                    data = missing_pair('unknown')
                rows[origin, target] = data
        return rows
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError) as error:
        raise _TableUnsupported from error


def _road_tables(endpoint, rows):
    deadline = monotonic() + TABLE_TIMEOUT_SECONDS
    points = {poi['id']: _location(poi) for row in rows for poi in row}
    groups = {point: i // TABLE_SIDE for i, point in enumerate(dict.fromkeys(points.values()))}
    blocks = {}
    for first, last in rows:
        a, b = points[first['id']], points[last['id']]
        blocks.setdefault((groups[a], groups[b]), []).append((a, b))

    def query(block):
        origins = list(dict.fromkeys(a for a, _ in block))
        targets = list(dict.fromkeys(b for _, b in block))
        try:
            return _table_query(endpoint, origins, targets, deadline)
        except OSError:
            return None

    blocks = list(blocks.values())
    output = query(blocks[0])
    if output is None:
        return None
    with ThreadPoolExecutor(max_workers=4) as executor:
        for table in executor.map(query, blocks[1:]):
            if table is not None:
                output.update(table)
    return output


def travel_matrix(pois, mode, *, avoid_transit=(), require_transit=(), allow_walking=True, pair_cache=None,
                  only_pairs=None, planning_only=False):
    endpoint = _provider_endpoint(mode)
    rows = [(a, b) for a in pois for b in pois if a['id'] != b['id'] and
            (only_pairs is None or (a['id'], b['id']) in only_pairs)]
    keys = [(a['id'], b['id']) for a, b in rows]
    if pair_cache is not None:
        rows = [row for row, key in zip(rows, keys) if key not in pair_cache]
    now = datetime.now(timezone.utc).isoformat()
    window = int(monotonic() // 300)
    first = None
    rail = {}
    table = None
    table_endpoint = _table_endpoint(endpoint) if planning_only and endpoint else None

    def provider(row):
        return road_pair(endpoint, _location(row[0]), _location(row[1]), window)

    def pair(row, data=None):
        a, b = row
        by_rail = rail.get((a['id'], b['id']))
        if mode == 'public_transit' and not allow_walking:
            data = by_rail or {'status': 'unknown', 'duration_seconds': None, 'distance_meters': None,
                               'basis': 'geometric_estimate', 'source_id': 'osm-rail-coverage-unknown'}
        alternative = by_rail.get('required_transit_alternative') if by_rail else None
        if by_rail and (data is None or data['status'] != 'known' or
                        by_rail['duration_seconds'] < data['duration_seconds']):
            data = by_rail
        if data is None:
            distance = _distance(coordinates(a), coordinates(b))
            data = dict(status='known', duration_seconds=ceil(distance * 1.45 / (5 if mode == 'car' else 1.05)) + 180,
                        distance_meters=None, basis='geometric_estimate', source_id='moscow-straight-line-estimate')
        result = dict(from_poi_id=a['id'], to_poi_id=b['id'], **data)
        if alternative:
            result['required_transit_alternative'] = alternative
        return result

    if table_endpoint and rows and (mode != 'public_transit' or allow_walking):
        try:
            table = _road_tables(table_endpoint, rows)
        except _TableUnsupported:
            table_endpoint = None
        except OSError:
            table = None
    wants_rail_only = mode == 'public_transit' and not allow_walking
    legacy_allowed = not planning_only or len(rows) <= LEGACY_PLANNING_PAIR_LIMIT
    if endpoint and rows and (table_endpoint is None and legacy_allowed or wants_rail_only):
        # При недоступном локальном сервере не запускаем серию одинаковых тайм-аутов.
        first = provider(rows[0])
    if mode == 'public_transit' and rows:
        rail = rail_pairs(pois, endpoint if first is not None or table is not None else None, window,
                          avoid_transit=avoid_transit, require_transit=require_transit,
                          only_pairs={(a['id'], b['id']) for a, b in rows})
    if endpoint and rows and (mode != 'public_transit' or allow_walking):
        if table is not None:
            pairs = [pair(row, table.get((_location(row[0]), _location(row[1])))) for row in rows]
        elif first is not None:
            with ThreadPoolExecutor(max_workers=8) as executor:
                pairs = [pair(rows[0], first), *map(pair, rows[1:], executor.map(provider, rows[1:]))]
        else:
            pairs = [pair(row) for row in rows]
    else:
        pairs = [pair(row) for row in rows]
    if pair_cache is not None:
        pair_cache.update({(leg['from_poi_id'], leg['to_poi_id']): leg for leg in pairs})
        pairs = [pair_cache[key] for key in keys]
    basis = ('routing_provider' if pairs and all(pair['basis'] == 'routing_provider' for pair in pairs)
             else 'geometric_estimate')
    return dict(mode=mode, basis=basis, source_id='moscow-directional-matrix',
                retrieved_at=now, pairs=pairs)


def hydrate_road_geometry(plan, places):
    """Fetch polylines only for road legs used in the final timetable."""
    modes = {'walk': 'walking', 'taxi': 'car'}
    legs = [leg for day in plan.get('days', []) for leg in day.get('legs', [])
            if leg.get('mode') in modes and leg.get('source_id') == 'moscow-osrm'
            and leg.get('status') == 'known' and not leg.get('geometry')
            and leg.get('from_poi_id') in places and leg.get('to_poi_id') in places]
    if not legs:
        return
    window = int(monotonic() // 300)

    deadline = monotonic() + GEOMETRY_TIMEOUT_SECONDS

    def geometry(leg):
        if monotonic() >= deadline:
            return None
        mode = modes[leg['mode']]
        origin = _location(places[leg['from_poi_id']])
        target = _location(places[leg['to_poi_id']])
        endpoint = _provider_endpoint(mode)
        result = road_pair(endpoint, origin, target, window) if endpoint else None
        return result.get('geometry') if result and result['status'] == 'known' else None

    with ThreadPoolExecutor(max_workers=8) as executor:
        for leg, line in zip(legs, executor.map(geometry, legs)):
            if line:
                leg['geometry'] = line
