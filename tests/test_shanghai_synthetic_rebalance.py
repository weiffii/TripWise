"""Regression checks for the active Shanghai demo catalog and its HTML copies."""
from collections import Counter
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = {'history', 'nature', 'museums', 'cafes', 'entertainment', 'viewpoints', 'shopping', 'unusual'}


class ShanghaiFinalQA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((ROOT / 'data/demo/shanghai/pois.json').read_text(encoding='utf-8'))
        cls.places = cls.data['pois']
        cls.synthetic = [p for p in cls.places if p['provenance']['identity'].startswith('synthetic_')]

    def test_catalog_categories_and_unique_identifiers(self):
        self.assertEqual(len(self.places), 5000)
        self.assertEqual(len({p['id'] for p in self.places}), len(self.places))
        self.assertEqual(Counter(p['kind'] for p in self.places), {'restaurant': 2000, 'attraction': 3000})
        for place in self.places:
            with self.subTest(place=place['id']):
                categories = place['categories']
                self.assertTrue(categories and set(categories) <= CATEGORIES)
                self.assertEqual(len(set(categories)), len(categories))
                self.assertEqual(place['kind'] == 'restaurant', 'cafes' in categories)
                self.assertGreaterEqual(place['price_cny'], 0)
                self.assertGreater(place['duration_minutes'], 0)
                for language in ('ru', 'en', 'zh'):
                    self.assertTrue(place['names'][language].strip())
                    self.assertEqual(place['names'][language], place['name_' + language])

    def test_synthetic_places_are_explicit_and_unverified(self):
        self.assertTrue(self.data['is_demo'])
        self.assertEqual(len(self.synthetic), 4500)
        metadata = self.data['catalog_provenance']['extension_v2']
        self.assertEqual(metadata['verified_new_building_geometry'], 0)
        self.assertEqual(metadata['verified_new_road_entries'], 0)
        for place in self.synthetic:
            self.assertTrue(place['description'], place['id'])
            self.assertTrue(place['provenance']['coordinates'].startswith('synthetic'), place['id'])
            location = place.get('synthetic_location', {})
            self.assertTrue(location, place['id'])
            self.assertTrue(all(not value for key, value in location.items() if key.endswith('_verified')),
                            place['id'])
            self.assertTrue(30 <= place['lat'] <= 32 and 120 <= place['lon'] <= 123, place['id'])

    def test_calendar_and_food_windows(self):
        def minute(value):
            hh, mm = map(int, value.split(':'))
            self.assertTrue(0 <= hh <= 24 and 0 <= mm < 60 and (hh != 24 or mm == 0))
            return hh * 60 + mm

        food = [p for p in self.places if p['kind'] == 'restaurant']
        self.assertTrue(any(minute(p['opening']['open']) <= 8 * 60 for p in food))
        self.assertTrue(any(minute(p['opening']['close']) >= 22 * 60 for p in food))
        for place in self.places:
            opening = place['opening']
            self.assertLess(minute(opening['open']), minute(opening['close']), place['id'])
            self.assertTrue(all(type(d) is int and 1 <= d <= 7 for d in opening['closed_weekdays']))
            self.assertTrue(all(type(m) is int and 1 <= m <= 12 for m in place['season_months']))

    def test_html_embeddings_and_refresh_idempotence(self):
        spec = importlib.util.spec_from_file_location('refresh_shanghai', ROOT / 'scripts/refresh_shanghai_html.py')
        refresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(refresh)
        for relative, var in [('tripwise-shanghai.html', 'DATA'), ('tripwise-shanghai-coverage.html', 'POIS')]:
            html = (ROOT / 'artifacts' / relative).read_text(encoding='utf-8')
            embedded, _ = json.JSONDecoder().raw_decode(html.split('const ' + var + '=', 1)[1])
            if var == 'DATA':
                self.assertEqual(embedded['pois'], self.places)
                transport = json.loads((ROOT / 'data/demo/shanghai/transport.json').read_text(encoding='utf-8-sig'))
                self.assertEqual(embedded['transport'], transport)
            else:
                def identity(places):
                    return [(p['id'], p['lat'], p['lon'], p['categories'], p['kind']) for p in places]
                self.assertEqual(identity(embedded), identity(self.places))
            updated = refresh.patch_literal(html, var, self.data)
            self.assertEqual(refresh.patch_literal(updated, var, self.data), updated)


if __name__ == '__main__':
    unittest.main()
