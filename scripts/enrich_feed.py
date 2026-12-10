"""Пакетно заполняет общий кэш фотографий и исторических справок TripWise."""
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
from subprocess import TimeoutExpired

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.accounts import DB_PATH, database
from backend.feed import CITIES, browse_keys, place_card
from backend.guide import guide_reference, init_guide, lookup_point_photos
from backend.mai_guide import feed_story, init_mai_guide, story_from_reference, story_sentences
from backend.mai_http import request_mai


def configure_mai(parser):
    token = os.getenv('TRIPWISE_MAI_API_KEY', '').strip()
    if not token:
        if not sys.stdin.isatty():
            parser.error('Для скрытого ввода ключа запустите скрипт в Terminal.')
        token = getpass.getpass('Ключ API МАИ (ввод скрыт): ').strip()
    if not token:
        parser.error('Введите ключ или запустите с --photos-only.')
    try:
        status, payload = request_mai('models', token, timeout=15)
        if status != 200:
            parser.error(f'API МАИ вернул HTTP {status}.')
        models = {item['id'] for item in json.loads(payload)['data']}
    except (OSError, TimeoutExpired, ValueError, KeyError, TypeError):
        parser.error('Не удалось прочитать список моделей МАИ.')
    for model in ('DeepSeek-V4-Flash', 'deepseek-v4.1-flash'):
        if model in models:
            os.environ.update(TRIPWISE_MAI_API_KEY=token, TRIPWISE_MAI_DEEPSEEK_MODEL=model)
            print(f'Ключ принят. Модель: {model}.', flush=True)
            return
    parser.error('По этому ключу недоступны модели DeepSeek.')


def route_keys(keys):
    counts = dict.fromkeys(keys, 0)
    with database() as db:
        rows = db.execute('SELECT city, plan FROM planned_trips WHERE plan IS NOT NULL')
        for row in rows:
            points = {f"{row['city']}:{event['poi_id']}"
                      for day in json.loads(row['plan']).get('days', [])
                      for event in day.get('events', day.get('visits', []))
                      if event.get('poi_id') and event.get('type', 'visit') == 'visit'}
            for key in points & counts.keys():
                counts[key] += 1
    return sorted((key for key in keys if counts[key]), key=counts.get, reverse=True)


def audit(keys):
    totals = {city: [0, 0, 0, 0] for city in CITIES}
    with database() as db:
        for key in keys:
            city, _, point = key.partition(':')
            card = place_card(db, key)
            story = feed_story(db, city, point) or {}
            full = story.get('full_text') or ''
            counts = totals[city]
            counts[0] += 1
            counts[1] += bool(card['image'])
            counts[2] += len(card['images']) >= 2
            counts[3] += bool(full) and len(story_sentences(full)) >= 15
    for city, (total, covers, galleries, stories) in totals.items():
        if total:
            print(f'{CITIES[city]}: мест {total}, с обложкой {covers}, '
                  f'с двумя фото {galleries}, со справкой DeepSeek для гида {stories}.')
    total = len(keys)
    print(f'Для покрытия половины выбранных мест нужна обложка у {(total + 1) // 2} из {total} мест.')



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--routes', action='store_true', help='Выбрать места из сохранённых маршрутов.')
    parser.add_argument('--city', choices=CITIES)
    parser.add_argument('--limit', type=int, default=6)
    parser.add_argument('--offset', type=int, default=0)
    parser.add_argument('--refresh-missing-photos', action='store_true',
                        help='Повторить поиск фото при ранее пустом результате.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--half', action='store_true',
                      help='Искать материалы до заполнения половины выбранных мест или конца каталога.')
    mode.add_argument('--photos-only', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--audit', action='store_true', help='Проверить покрытие без сетевых запросов.')
    args = parser.parse_args()
    if args.limit < 1 or args.offset < 0:
        parser.error('--limit должен быть положительным, --offset неотрицательным.')
    keys = browse_keys(args.city)
    if args.routes:
        if not DB_PATH.is_file():
            parser.error('База сайта ещё не создана.')
        keys = route_keys(keys)
    if args.audit:
        if not DB_PATH.is_file():
            parser.error('База сайта ещё не создана.')
        audit(keys)
        return
    if args.half and args.offset:
        parser.error('--half проверяет покрытие по всему выбранному каталогу и не принимает --offset.')
    batch = keys if args.half else keys[args.offset:args.offset + args.limit]
    if not batch:
        parser.error(f'На этой позиции нет мест. Всего мест: {len(keys)}.')
    if args.dry_run:
        print(*batch, sep='\n')
        return
    if not args.photos_only:
        configure_mai(parser)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    init_guide()
    init_mai_guide()
    target = (len(keys) + 1) // 2
    if args.half:
        print(f'Цель: {target} мест с фото и готовой справкой. Ключ нужен один раз за запуск.', flush=True)
    photo_count = gallery_count = story_count = complete = processed = 0
    for index, key in enumerate(batch, args.offset):
        city, _, point = key.partition(':')
        print(f'[{index + 1}/{len(keys)}] {key}', flush=True)
        with database() as db:
            existing = place_card(db, key)
        if len(existing['images']) < 2:
            lookup_point_photos(city, point, public_catalog=True,
                                refresh_missing=args.refresh_missing_photos)
        if not args.photos_only:
            with database() as db:
                prepared = feed_story(db, city, point)
            if prepared:
                status = 'из кэша'
            else:
                reference = guide_reference(city, point, research=True, public_catalog=True)
                print(f"  Материалы: {len(reference.get('sources', []))} источников, "
                      f"{len(reference.get('full_text') or '')} знаков.", flush=True)
                story = story_from_reference(city, point, reference,
                                             report_failure=lambda reason: print(f'  Причина: {reason}', flush=True))
                prepared = story.get('generation_status') == 'generated'
                status = 'готова' if prepared else 'требуется проверка'
            story_count += bool(prepared)
        with database() as db:
            card = place_card(db, key)
        processed += 1
        photos = card['images']
        photo_count += bool(card['image'])
        gallery_count += len(photos) >= 2
        coverage = f"Обложка: {'есть' if card['image'] else 'нет'}. Фото в галерее: {len(photos)}."
        if not args.photos_only:
            coverage += f' Справка DeepSeek: {status}.'
        print(f'  {coverage}', flush=True)
        if args.half and card['image'] and prepared:
            complete += 1
            if complete >= target:
                break
    if args.half:
        print(f'Фото и справка: {complete}/{target}. Проверено мест: {processed}/{len(keys)}.')
        if complete < target:
            print('Каталог просмотрен, но доступных материалов пока недостаточно для достижения цели.')
        return
    next_offset = args.offset + len(batch)
    print(f'В партии: с обложкой {photo_count}/{len(batch)}, с двумя фото в галерее {gallery_count}/{len(batch)}.')
    if not args.photos_only:
        print(f'Готовые справки DeepSeek: {story_count}/{len(batch)}.')
    if next_offset < len(keys):
        print(f'Следующая партия: --offset {next_offset} с тем же выбором города.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('\nОстановлено. Готовые материалы сохранены. Повторите команду для этой партии.')
