from http.cookiejar import CookieJar
import json as json_codec
from pathlib import Path
import shutil
import socket
from threading import Thread
from time import monotonic, sleep
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

import uvicorn

from ai_ds.shanghai_assistant import ShanghaiAssistantService
from backend import accounts, shanghai
from backend.main import app
from backend.moscow import MoscowAssistant
from backend import moscow


PREFERENCES = {
    'city': 'shanghai', 'timezone': 'Asia/Shanghai', 'start_date': '2026-12-05',
    'days': 2, 'day_start': '09:00', 'day_end': '19:00', 'pace': 'balanced',
    'transport': 'mixed', 'group': {'adult': 2, 'child': 0, 'senior': 0, 'pet': 0},
    'primary_interests': ['museums'], 'secondary_interests': ['nature'], 'required_ids': [],
    'budget_amount': 400, 'budget_currency': 'CNY', 'budget_basis': 'per_person',
}
ENDPOINT = '/api/planned-trips'



class Response:
    def __init__(self, response):
        with response:
            self.status_code = response.status
            self.headers = response.headers
            self.text = response.read().decode('utf-8')

    def json(self):
        return json_codec.loads(self.text)


class LocalClient:
    def __init__(self, base):
        self.base = base
        self.opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def get(self, path):
        return self._request(Request(self.base + path))

    def post(self, path, *, headers=None, json=None):
        data = json_codec.dumps(json).encode('utf-8')
        return self._request(Request(self.base + path, data=data,
                             headers={'Content-Type': 'application/json', **(headers or {})}))

    def _request(self, request):
        try:
            return Response(self.opener.open(request, timeout=30))
        except HTTPError as error:
            return Response(error)


class ShanghaiIntegrationTests(unittest.TestCase):
    def setUp(self):
        storage = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(accounts, 'DB_PATH', Path(storage) / 'test.sqlite3'))
        listener = self.enterContext(socket.socket())
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        base = f'http://127.0.0.1:{listener.getsockname()[1]}'
        self.origin = {'Origin': base}
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        self.addCleanup(self.stop_server, server, thread)
        deadline = monotonic() + 10
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(.025)
        self.assertTrue(server.started, 'Integration server did not start')
        self.client, self.other = LocalClient(base), LocalClient(base)

    @staticmethod
    def stop_server(server, thread):
        server.should_exit = True
        thread.join(timeout=10)
        if thread.is_alive():
            raise AssertionError('Integration server did not stop')

    def register(self, client, email):
        response = client.post('/api/auth/register', headers=self.origin, json={
            'email': email, 'password': 'TripWise123!', 'password_confirmation': 'TripWise123!',
        })
        self.assertEqual(response.status_code, 201, response.text)

    def test_auth_and_city_boundaries(self):
        self.assertEqual(self.client.get(ENDPOINT).status_code, 401)
        self.register(self.client, 'pilot@example.org')
        self.assertEqual(self.client.get('/trip/shanghai').status_code, 200)
        self.assertEqual(self.client.post(ENDPOINT, headers=self.origin, json={**PREFERENCES, 'city': 'moscow'}).status_code, 422)
        self.assertEqual(self.client.post(ENDPOINT, json=PREFERENCES).status_code, 403)

    def test_moscow_pilot_can_plan_and_confirm_an_edit(self):
        self.register(self.client, 'moscow@example.org')
        service = MoscowAssistant()
        service.configured = True
        service.interpreter = lambda _: {'action': 'propose', 'operations': [
            {'op': 'set_day_pace', 'day': PREFERENCES['start_date'], 'pace': 'relaxed'},
        ], 'clarification': None}
        with patch.object(moscow, 'moscow_assistant', return_value=service):
            inputs = {**PREFERENCES, 'city': 'moscow', 'timezone': 'Europe/Moscow',
                      'transport': 'walk', 'budget_currency': 'RUB', 'budget_amount': 3000}
            built = self.client.post(ENDPOINT, headers=self.origin, json=inputs)
            self.assertEqual(built.status_code, 201, built.text)
            route = built.json()
            self.assertTrue(any(day['visits'] for day in route['plan']['days']))
            path = ENDPOINT + '/' + route['route_id']
            original = self.client.get(path).json()
            self.assertEqual(original['plan'], route['plan'])
            chat = path + '/assistant/'
            status = self.client.get(chat + 'status').json()
            headers = {**self.origin, 'X-TripWise-CSRF': status['csrf_token']}
            registered = self.client.post(chat + 'register', headers=headers, json={'request_id': 'moscow-register'}).json()
            proposal = self.client.post(chat + 'message', headers=headers, json={
                'request_id': 'moscow-message', 'route_id': registered['route_id'], 'base_version': 1,
                'poi_snapshot_id': registered['poi_snapshot_id'], 'text': 'Сделай темп спокойнее',
            }).json()
            self.assertEqual(proposal['type'], 'proposal', proposal)
            pending = self.client.get(path).json()
            self.assertEqual(pending['plan'], original['plan'])
            self.assertEqual(pending['version'], original['version'])
            self.assertEqual(len(pending['options']['conversation']), 2)
            decision = self.client.post(chat + 'decide', headers=headers, json={'request_id': 'moscow-confirm',
                'proposal_id': proposal['proposal_id'], 'base_version': 1, 'decision': 'confirm'}).json()
            self.assertEqual(decision['type'], 'confirmed', decision)
            self.assertEqual(self.client.get(path).json()['version'], 2)

    @unittest.skipUnless(shutil.which('node'), 'Требуется Node.js')
    def test_route_owner_preview_reject_confirm_and_reopen(self):
        self.register(self.client, 'owner@example.org')
        self.register(self.other, 'other@example.org')
        target = None

        def interpreter(_payload):
            return {'action': 'propose', 'operations': [{'op': 'remove_poi', 'poi_id': target}], 'clarification': None}

        with patch.object(shanghai, 'assistant', return_value=ShanghaiAssistantService(interpreter=interpreter, mode='mock')):
            built = self.client.post(ENDPOINT, headers=self.origin, json=PREFERENCES)
            self.assertEqual(built.status_code, 201, built.text[:1000])
            initial = built.json()
            self.assertEqual(len(initial['plan']['days']), 2)
            self.assertEqual(initial['options']['budget_cny'], 800)
            target = initial['plan']['days'][0]['visit_ids'][0]
            path = ENDPOINT + '/' + initial['route_id']
            original = self.client.get(path).json()
            self.assertEqual(original['plan'], initial['plan'])
            assistant_path = path + '/assistant/'
            self.assertEqual(self.other.get(path).status_code, 404)
            self.assertEqual(self.other.get(assistant_path + 'status').status_code, 404)
            self.assertEqual(self.other.get(ENDPOINT).json()['trips'], [])
            status = self.client.get(assistant_path + 'status')
            self.assertNotIn('set-cookie', status.headers)
            headers = {**self.origin, 'X-TripWise-CSRF': status.json()['csrf_token']}
            registered = self.client.post(assistant_path + 'register', headers=headers, json={
                'request_id': 'register-1', 'plan': {'untrusted': True}, 'options': {'budget_cny': 1},
            }).json()
            self.assertEqual(registered['type'], 'registered', registered)
            for decision in ('reject', 'confirm'):
                preview = self.client.post(assistant_path + 'message', headers=headers, json={
                    'route_id': registered['route_id'], 'base_version': registered['version'],
                    'poi_snapshot_id': registered['poi_snapshot_id'], 'text': 'Убери первое посещение',
                    'request_id': 'preview-' + decision,
                }).json()
                self.assertEqual(preview['type'], 'proposal', preview)
                self.assertEqual(self.client.get(path).json(), original)
                payload = {'proposal_id': preview['proposal_id'], 'base_version': preview['base_version'],
                           'decision': decision, 'request_id': 'decision-' + decision}
                result = self.client.post(assistant_path + 'decide', headers=headers, json=payload).json()
                self.assertEqual(result['type'], 'rejected' if decision == 'reject' else 'confirmed', result)
                if decision == 'reject':
                    self.assertEqual(self.client.get(path).json(), original)
            self.assertEqual(self.client.post(assistant_path + 'decide', headers=headers, json=payload).json(), result)
            self.assertEqual(self.client.post(assistant_path + 'decide', headers=headers, json={
                **payload, 'request_id': 'retry-confirm-with-new-id',
            }).json(), result)
            saved = self.client.get(path).json()
            self.assertEqual(saved['version'], 2)
            self.assertNotIn(target, saved['plan']['selected_ids'])
            self.assertEqual(saved['plan']['days'][1], initial['plan']['days'][1])
            self.assertEqual(self.client.get(ENDPOINT).json()['trips'][0]['version'], 2)
