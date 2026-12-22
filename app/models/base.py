import os

from peewee import SqliteDatabase, Model

import config

# データベースディレクトリの確認
os.makedirs(os.path.dirname(config.DATABASE_PATH), exist_ok=True)

# busy_timeout: gunicorn の複数ワーカーなどで同時に書き込んだときに
# すぐ "database is locked" にせず、最大5秒待つ
db = SqliteDatabase(config.DATABASE_PATH, pragmas={
    'journal_mode': config.SQLITE_JOURNAL_MODE or 'delete',
    'busy_timeout': 5000,
})


class BaseModel(Model):
    class Meta:
        database = db
