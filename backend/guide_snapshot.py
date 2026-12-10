"""Загрузка общих материалов о местах при запуске TripWise."""
import json
from pathlib import Path

from backend.accounts import database

SNAPSHOT = Path(__file__).resolve().parents[1] / 'data/enrichment/guide_public.json'


def import_guide_snapshot():
    if not SNAPSHOT.is_file():
        return
    snapshot = json.loads(SNAPSHOT.read_text(encoding='utf-8'))
    with database() as db:
        db.executemany('INSERT OR IGNORE INTO guide_stories VALUES (?,?,?,?,?,?)',
                       snapshot['references'])
        db.executemany('INSERT OR IGNORE INTO guide_photo_cache VALUES (?,?,?,?)',
                       snapshot['photos'])
        db.executemany('INSERT OR IGNORE INTO mai_feed_stories VALUES (?,?,?,?)',
                       snapshot['stories'])
