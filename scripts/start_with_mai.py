"""Проверяет доступ к моделям МАИ и запускает TripWise с ключом в памяти."""
import getpass
import json
import os
import socket
import shutil
import subprocess
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.mai_http import request_mai


def routing_path(path):
    bundled = Path('/Applications/ChatGPT.app/Contents/Resources/cua_node/bin')
    portable = ROOT / '.venv/node-runtime/package/bin/node.exe'
    for candidate in (shutil.which('node', path=path), str(portable if os.name == 'nt' else bundled / 'node')):
        if not candidate:
            continue
        try:
            check = subprocess.run([candidate, '--version'], capture_output=True, check=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        if check.stdout.startswith(b'v'):
            return str(Path(candidate).parent) + os.pathsep + path
    return None


def main():
    if not sys.stdin.isatty():
        sys.exit('Запустите скрипт в Терминале: ключ вводится скрыто.')
    node_path = routing_path(os.environ.get('PATH', os.defpath))
    if not node_path:
        sys.exit('Node.js не найден. Он нужен для построения маршрутов TripWise.')
    token = getpass.getpass('Ключ API МАИ (ввод скрыт): ').strip()
    if not token:
        sys.exit('Ключ не введён.')
    try:
        status, data = request_mai('models', token, timeout=15)
        if status != 200:
            sys.exit(f'API МАИ вернул HTTP {status}. Проверьте ключ и доступ.')
        models = {item['id'] for item in json.loads(data)['data']}
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        sys.exit(str(error) if isinstance(error, OSError) else 'Проверьте формат ключа или ответ списка моделей МАИ.')
    deepseek = next((name for name in ('DeepSeek-V4-Flash', 'deepseek-v4.1-flash') if name in models), None)
    silero = next((name for name in ('silero-tts', 'silero-tts-accented') if name in models), None)
    if not deepseek:
        sys.exit('По этому ключу не видна ни одна из ожидаемых моделей DeepSeek.')
    print(f'Доступны: {deepseek}; {silero or "Silero не найден"}')
    voice = ''
    if silero:
        choice = input('Голос Silero [kseniya] (Enter — попробовать, 0 — пропустить): ').strip()
        if choice != '0':
            candidate = choice or 'kseniya'
            try:
                status, sample = request_mai('audio/speech', token, {
                    'model': silero, 'voice': candidate, 'input': 'Привет! Это аудиогид TripWise.',
                    'response_format': 'wav',
                }, timeout=25)
                if status == 200 and sample.startswith(b'RIFF') and sample[8:12] == b'WAVE':
                    voice = candidate
                    print(f'Голос {voice} проверен: МАИ вернул WAV.')
                else:
                    print(f'Проверка голоса не прошла (HTTP {status}). Пока используем голос браузера.')
            except (OSError, subprocess.TimeoutExpired, ValueError):
                print('Не удалось проверить голос. Пока используем голос браузера.')
    env = dict(os.environ, PATH=node_path, TRIPWISE_MAI_API_KEY=token, TRIPWISE_MAI_DEEPSEEK_MODEL=deepseek,
               TRIPWISE_MAI_SILERO_MODEL=silero or '', TRIPWISE_MAI_SILERO_VOICE=voice)
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    # Резервируем свободный порт до запуска сервера, чтобы его не занял другой процесс.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(('127.0.0.1', 8770))
        except OSError:
            listener.bind(('127.0.0.1', 0))
        listener.set_inheritable(True)
        port = listener.getsockname()[1]
        print(f'TripWise: http://127.0.0.1:{port}/', flush=True)
        listener.close()
        subprocess.run(
            [
                sys.executable,
                '-m', 'uvicorn',
                'backend.main:app',
                '--host', '127.0.0.1',
                '--port', str(port),
                '--reload'
            ],
            env=env
        )



if __name__ == '__main__':
    main()
