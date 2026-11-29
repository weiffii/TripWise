"""Запросы к МАИ через системный curl с проверкой сертификатов macOS."""
import json
import subprocess


def request_mai(path, token, payload=None, timeout=35):
    if not token or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
        raise ValueError('Некорректный формат ключа МАИ.')
    config = 'header = ' + json.dumps('Authorization: Bearer ' + token) + '\n'
    if payload is not None:
        config += 'header = "Content-Type: application/json"\n'
        config += 'data-binary = ' + json.dumps(json.dumps(payload, ensure_ascii=False), ensure_ascii=False) + '\n'
    result = subprocess.run(['/usr/bin/curl', '-q', '--silent', '--show-error', '--max-time', str(timeout),
                             '--max-filesize', '12000000', '--write-out', '\n%{http_code}',
                             '--config', '-', 'https://api-ai.mai.ru/v1/' + path],
                            input=config.encode(), capture_output=True, timeout=timeout + 2)
    if result.returncode:
        raise OSError(f'Ошибка соединения с МАИ (curl {result.returncode}).')
    data, _, status = result.stdout.rpartition(b'\n')
    return int(status), data
