"""Целевые проверки истории и PCM-озвучки без внешних вызовов МАИ."""
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from fastapi import HTTPException

from backend import accounts, mai_guide, mai_http


CONFIG = {'TRIPWISE_MAI_API_KEY': 'fixture-only', 'TRIPWISE_MAI_DEEPSEEK_MODEL': 'DeepSeek-fixture',
          'TRIPWISE_MAI_SILERO_MODEL': 'Silero-fixture', 'TRIPWISE_MAI_SILERO_VOICE': 'kseniya'}


def wav(sample=b'\x01\x00', rate=24000):
    output = BytesIO()
    with wave.open(output, 'wb') as audio:
        audio.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(sample)
    return output.getvalue()


class MAIGuideTests(unittest.TestCase):
    def test_actual_p205_has_an_editorial_story_without_api_key(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(mai_guide, 'request_mai') as provider:
            result = mai_guide.story('moscow', 'moscow-cultural-p205')
        self.assertEqual(result['generation_status'], 'source')
        self.assertTrue(result['short_text'] and result['full_text'] and result['sources'])
        provider.assert_not_called()

    def test_unverified_p205_reference_does_not_return_422_or_call_deepseek(self):
        reference = {'name': 'Сквер Девичьего поля', 'short_text': 'Сквер в Москве.',
                     'full_text': 'Место прогулки по каталогу TripWise.', 'sources': [{'title': 'Каталог'}],
                     'match': {'confidence': 'catalog'}, 'coverage': 'catalog'}
        with patch.object(mai_guide, 'point_guide', return_value=reference) as lookup, \
                patch.object(mai_guide, 'generate_story') as generate:
            result = mai_guide.story('moscow', 'moscow-cultural-p205')
        lookup.assert_called_once_with('moscow', 'moscow-cultural-p205', quick=True)
        generate.assert_not_called()
        self.assertEqual(result['generation_status'], 'catalog')
        self.assertEqual(result['short_text'], reference['short_text'])

    def test_insufficient_evidence_and_transport_failure_fall_back_to_verified_story(self):
        reference = {'name': 'Сквер Девичьего поля', 'short_text': 'Справка.',
                     'full_text': 'Проверенная справка о месте.', 'facts': [{'title': 'Факт'}],
                     'sources': [{'title': 'Источник'}], 'match': {'confidence': 'high'}}
        with TemporaryDirectory() as directory, patch.object(accounts, 'DB_PATH', Path(directory) / 'cache.db'), \
                patch.dict(os.environ, CONFIG, clear=True), patch.object(mai_guide, 'point_guide', return_value=reference), \
                patch.object(mai_guide, 'generate_story') as generate:
            mai_guide.init_mai_guide()
            for status, expected in [(422, 'source'), (502, 'temporarily_unavailable')]:
                with self.subTest(status=status):
                    generate.side_effect = HTTPException(status, 'Ошибка заглушки')
                    result = mai_guide.story('moscow', 'moscow-cultural-p205')
                    self.assertEqual(result['generation_status'], expected)
                    self.assertEqual(result['full_text'], reference['full_text'])
                    self.assertEqual(result['sources'], reference['sources'])
            with accounts.database() as db:
                self.assertIsNone(mai_guide.feed_story(db, 'moscow', 'moscow-cultural-p205'))

    def test_status_leaks_no_config_values_and_reflects_voice_availability(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(mai_guide.status(), {'speech_available': False, 'story_available': False})
        with patch.dict(os.environ, {**CONFIG, 'TRIPWISE_MAI_SILERO_VOICE': ''}, clear=True):
            self.assertEqual(mai_guide.status(), {'speech_available': False, 'story_available': True})
        with patch.dict(os.environ, CONFIG, clear=True):
            self.assertEqual(mai_guide.status(), {'speech_available': True, 'story_available': True})

    def test_speech_preserves_valid_wave(self):
        source = wav()
        with patch.dict(os.environ, CONFIG, clear=True), \
                patch.object(mai_guide, 'request_mai', return_value=(200, source)) as provider:
            response = mai_guide.speech(mai_guide.Speech(text='Москва'))
        self.assertEqual(response.body, source)
        self.assertEqual(response.media_type, 'audio/wav')
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(provider.call_args.args[2]['response_format'], 'wav')

    def test_long_rejected_input_is_split_and_joined_without_losing_text(self):
        text = ' '.join(['Сквер Девичьего поля.', 'Послушайте рассказ о Москве.'] * 52)
        completed = []
        def provider(path, key, payload, timeout):
            self.assertEqual(path, 'audio/speech')
            self.assertGreater(timeout, 0)
            if len(payload['input']) > 900:
                return 422, b'{"error":{"message":"input too long"}}'
            completed.append(payload['input'])
            return 200, wav()
        with patch.dict(os.environ, CONFIG, clear=True), patch.object(mai_guide, 'request_mai', side_effect=provider):
            response = mai_guide.speech(mai_guide.Speech(text=text))
        normalized = mai_guide.expand_names(text)
        self.assertEqual(' '.join(completed), normalized)
        self.assertGreater(len(completed), 1)
        self.assertEqual(mai_guide.wave_frames(response.body)[0].nframes, len(completed))

    def test_error_or_invalid_audio_activates_browser_fallback_without_retry(self):
        results = [(429, b'{"error":{"message":"secret fixture"}}'),
                   (200, b'{"error":{"message":"secret fixture"}}'), (200, wav()[:-1])]
        with patch.dict(os.environ, CONFIG, clear=True):
            for upstream in results:
                with self.subTest(status=upstream[0]), \
                        patch.object(mai_guide, 'request_mai', return_value=upstream) as provider:
                    with self.assertRaises(HTTPException) as failure:
                        mai_guide.speech(mai_guide.Speech(text='Сквер'))
                    self.assertEqual(failure.exception.status_code, 503)
                    self.assertNotIn('secret fixture', failure.exception.detail)
                    provider.assert_called_once()

    def test_windows_compatible_curl_passes_unicode_body_and_key_through_stdin(self):
        payload = {'input': '«Сквер\nДевичьего поля»'}
        body = wav()
        response = SimpleNamespace(returncode=0, stdout=body + b'\n200')
        with patch.object(mai_http.subprocess, 'run', return_value=response) as process:
            self.assertEqual(mai_http.request_mai('audio/speech', CONFIG['TRIPWISE_MAI_API_KEY'], payload),
                             (200, body))
        args, kwargs = process.call_args
        self.assertNotIn(CONFIG['TRIPWISE_MAI_API_KEY'], ' '.join(args[0]))
        config = kwargs['input'].decode('utf8')
        embedded = next(line.removeprefix('data-binary = ') for line in config.splitlines()
                        if line.startswith('data-binary = '))
        self.assertEqual(json.loads(json.loads(embedded)), payload)

    def test_openai_error_shape_retries_only_relevant_bad_requests(self):
        self.assertTrue(mai_guide.provider_length_error(
            400, b'{"error":{"message":"Input exceeds the maximum length.","param":"input"}}'))
        self.assertFalse(mai_guide.provider_length_error(
            400, b'{"error":{"message":"Voice not supported.","param":"voice"}}'))
        self.assertFalse(mai_guide.provider_length_error(400, b'<html>bad gateway</html>'))
