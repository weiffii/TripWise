from test_accounts import LiveServerTests


class QuestionnaireFavoritesTests(LiveServerTests):
    def test_saved_static_places_expose_only_verified_points_from_the_route_catalog(self):
        path = '/api/discover/favorites'
        self.assertEqual(self.request(path)[0], 401)
        self.assertEqual(self.register()[0], 201)
        for item in ('zaryadye', 'bund', 'yuyuan'):
            code, _, _ = self.request(f'/api/discover/favorite/place/{item}?enabled=true', {}, method='PUT')
            self.assertEqual(code, 200)

        code, result, _ = self.request(path)
        self.assertEqual(code, 200)
        items = {item['id']: item for item in result}
        expected = {'zaryadye': ('moscow', 'moscow-cultural-p50'),
                    'bund': ('shanghai', 'shanghai-demo:bund'),
                    'yuyuan': ('shanghai', 'shanghai-demo:yu-garden')}
        catalog_ids = {}
        for city in ('moscow', 'shanghai'):
            points = [point for destination, point in expected.values() if destination == city]
            status, catalog, _ = self.request(f'/api/planned-trips/catalog/{city}/selection', {'poi_ids': points})
            self.assertEqual(status, 200)
            catalog_ids[city] = {point['id'] for point in catalog}
        for key, (city, point) in expected.items():
            self.assertEqual((items[key]['city'], items[key]['point']), (city, point))
            self.assertIn(point, catalog_ids[city])
        self.assertNotIn('ukraina', items)
        self.assertEqual(self.request('/api/discover/item/place/ukraina')[0], 404)
        self.assertEqual(self.request('/api/discover/favorite/place/ukraina?enabled=true', {}, method='PUT')[0], 404)

    def test_catalog_is_paginated_without_publishing_a_route(self):
        status, routes, _ = self.request('/api/discover')
        self.assertEqual(status, 200)
        self.assertEqual(routes, [])
        status, first, _ = self.request('/api/discover/places?city=moscow&limit=3')
        self.assertEqual(status, 200)
        self.assertEqual(len(first['items']), 3)
        self.assertGreater(first['total'], 3)
        status, following, _ = self.request(f"/api/discover/places?city=moscow&limit=3&offset={first['next_offset']}")
        self.assertEqual(status, 200)
        self.assertTrue(set(p['id'] for p in first['items']).isdisjoint(p['id'] for p in following['items']))
        self.assertTrue(all(p['city'] == 'moscow' and p['kind'] == 'place' for p in first['items']))
        status, shanghai, _ = self.request('/api/discover/places?city=shanghai&limit=3')
        self.assertEqual(status, 200)
        self.assertTrue(all(p['city'] == 'shanghai' for p in shanghai['items']))
        self.assertGreater(shanghai['total'], 3)
