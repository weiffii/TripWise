"""Проверки длительности посещений и группировки памятников Москвы."""
from datetime import datetime
import unittest
from unittest.mock import patch
from ai_ds.moscow_catalog import MODEL_VERSION, planning_fields
from ai_ds.moscow_engine_adapter import engine_input, timestamp


def row(name, category='shopping', **extra):
    return {'id': 'test:' + name, 'name': name,
            'primary_category': category, 'categories': [category], **extra}


class MoscowPaceDurations(unittest.TestCase):
    def test_generic_shopping_centre_is_two_to_three_hours(self):
        for name in ('Торговый центр', 'ГУМ', 'Молл', 'Shopping Mall'):
            profile = planning_fields(row(name))
            self.assertEqual(profile['visit_type']['value'], 'shopping_mall', name)
            self.assertGreaterEqual(profile['duration_minutes']['value'], 120)
            self.assertLessEqual(profile['duration_minutes']['value'], 180)
            self.assertEqual(profile['duration_minutes']['source_type'], 'synthetic')
            self.assertEqual(profile['opening_hours']['value'][2], ['10:00', '22:00'])
            self.assertEqual(profile['opening_hours']['source_type'], 'synthetic')

    def test_large_shopping_centre_uses_three_to_four_hours(self):
        samples = [row(name) for name in ('ТЦ Европейский', 'Авиапарк', 'Афимолл')]
        samples.append(row('Арка', tags={'shop': 'mall'}, source_geometry_area_ha=5))
        for sample in samples:
            with self.subTest(name=sample['name']):
                profile = planning_fields(sample)
                self.assertEqual(profile['visit_type']['value'], 'large_shopping_mall')
                self.assertTrue(180 <= profile['duration_minutes']['value'] <= 240)
                self.assertEqual(profile['opening_hours']['value'][2], ['10:00', '22:00'])

    def test_osm_mall_tag_classifies_without_name_keywords(self):
        profile = planning_fields(row('Арка', tags={'shop': 'mall'}))
        self.assertEqual(profile['visit_type']['value'], 'shopping_mall')

    def test_normal_shop_is_shorter_than_shopping_centre(self):
        small = planning_fields(row('Магазин сувениров'))
        self.assertEqual(small['visit_type']['value'], 'shop')
        self.assertLess(small['duration_minutes']['value'], 90)

    def test_museum_overrides_short_history_estimate(self):
        museum = planning_fields(row('Подземный музей', 'history'))
        self.assertEqual(museum['visit_type']['value'], 'museum')
        self.assertGreaterEqual(museum['duration_minutes']['value'], 90)
        another = planning_fields(row('Музей Императорского православного палестинского общества', 'museums'))
        self.assertGreaterEqual(another['duration_minutes']['value'], 90)

    def test_ordinary_historical_monument_not_assumed_museum(self):
        palace = planning_fields(row('Старинный дворец', 'history'))
        self.assertEqual(palace['visit_type']['value'], 'historic_site')
        self.assertLess(palace['duration_minutes']['value'], 100)

    def test_standalone_monument_is_a_short_visit(self):
        for name in ('Памятник Янке Купале', 'Бюст Физика', 'Монумент в честь победы'):
            fields = planning_fields(row(name, 'history'))
            self.assertEqual(fields['visit_type']['value'], 'monument')
            self.assertIn(fields['duration_minutes']['value'], (15, 20))
            self.assertEqual(fields['opening_hours']['value'][0], ['08:00', '22:00'])
        self.assertEqual(planning_fields(row('Памятник архитектуры XIX века', 'history'))['visit_type']['value'],
                         'historic_site')
        plaque = planning_fields(row('П. Л. Капице', 'history',
                                     osm_tags={'historic': 'memorial', 'memorial': 'plaque'}))
        self.assertEqual(plaque['visit_type']['value'], 'monument')
        self.assertIn(plaque['duration_minutes']['value'], (15, 20))

    def test_actual_nearby_memorials_stay_on_one_day_of_three(self):
        from backend.moscow import plan_moscow
        from backend.shanghai import MoscowPreferences

        keys = {'moscow-osm-node-9693047698', 'moscow-osm-node-9693141549', 'moscow-osm-node-9693141548'}
        prefs = MoscowPreferences.model_validate(dict(
            city='moscow', timezone='Europe/Moscow', start_date='2026-11-30', days=3,
            day_start='08:00', day_end='20:00', pace='balanced', transport='walk',
            group=dict(adult=1, child=0, senior=0, pet=0), primary_interests=['museums', 'history'],
            secondary_interests=[], required_ids=sorted(keys), budget_amount=15000,
            budget_currency='RUB', budget_basis='per_group',
        ))
        with patch.dict('os.environ', {'MOSCOW_OSRM_FOOT': '', 'MOSCOW_OSRM_CAR': ''}):
            plan, _, _ = plan_moscow(prefs)
        grouped = [[visit for visit in day['visits'] if visit['poi_id'] in keys] for day in plan['days']]
        self.assertEqual([len(row) for row in grouped if row], [3])
        for visit in next(row for row in grouped if row):
            start, end = (datetime.fromisoformat(visit[key]) for key in ('start_at', 'end_at'))
            self.assertIn((end - start).total_seconds() / 60, range(15, 21))

    def test_verified_source_duration_and_prices_preserved(self):
        profile = planning_fields(row('ТЦ Проверенный', duration_minutes=65, price_rub=340))
        self.assertEqual(profile['duration_minutes']['value'], 65)
        self.assertEqual(profile['duration_minutes']['source_type'], 'source')
        self.assertEqual(profile['price_rub']['value'], 340)
        self.assertEqual(profile['price_rub']['source_type'], 'source')

    def test_deterministic_with_new_model_version(self):
        sample = row('ТЦ Дружба', tags={'shop': 'mall'})
        self.assertIn('v4', MODEL_VERSION)
        self.assertEqual(planning_fields(sample), planning_fields(sample))

    def test_python_adapter_passes_duration_policy_and_user_lock(self):
        sample = row('ТЦ Европейский')
        planned = planning_fields(sample)
        poi = {'id':sample['id'], 'name':sample['name'], 'categories':sample['categories'],
               'coordinates':{'latitude':55.75,'longitude':37.62}, 'planning':planned, 'catalog_signals':{}}
        group = {'adult':1,'child':0,'senior':0,'pet':0}
        day = '2026-11-21'
        context = {'days':[{'date':day,'day_start':timestamp(day,540),'day_end':timestamp(day,1200)}],
                   'moscow_group':group,
                   'duration_overrides':[{'poi_id':sample['id'],'minutes':150}],
                   'moscow_user_duration_ids':[sample['id']],
                   'opening_intervals':[], 'cost_context':{'visit_costs':[{'poi_id':sample['id'],'amount':350}]}}
        profile = {'transport':'walking','pace':'balanced','date_start':day,
                   'primary_interests':['shopping'],'secondary_interests':[],
                   'required_poi_ids':[sample['id']],'budget':{'amount':15000}}
        dataset, options, _ = engine_input(profile,[poi],{'pairs':[]},context)
        self.assertEqual(dataset['pois'][0]['visit_type'],'large_shopping_mall')
        self.assertEqual(dataset['pois'][0]['duration_source'],'synthetic')
        self.assertTrue(dataset['pois'][0]['duration_locked'])
        self.assertEqual(dataset['pois'][0]['duration_minutes'],150)
        context['moscow_user_duration_ids']=[]
        dataset2, _, _ = engine_input(profile,[poi],{'pairs':[]},context)
        self.assertFalse(dataset2['pois'][0]['duration_locked'])


if __name__ == '__main__':
    unittest.main()
