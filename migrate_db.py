"""
データベースのマイグレーション（既存DBへのカラム追加）

起動時に自動で呼ばれます。手動で実行する場合:
    python migrate_db.py

注意: CGI では標準出力がそのまま HTTP レスポンスになるため、
このモジュールでは print を使わず logger に出力します。
"""
import logging

from peewee import BooleanField, CharField, DateTimeField, TextField
from playhouse.migrate import SqliteMigrator, migrate

from app.models.base import db

logger = logging.getLogger(__name__)

# (テーブル名, カラム名, フィールド定義) を追加順に並べる
MIGRATIONS = [
    ('formconfig', 'require_japanese', BooleanField(default=False)),
    ('submission', 'is_deleted', BooleanField(default=False)),
    ('user', 'must_change_password', BooleanField(default=False)),
    ('submission', 'deleted_at', DateTimeField(null=True)),
    ('formconfig', 'auto_reply_enabled', BooleanField(default=False)),
    ('formconfig', 'auto_reply_subject', CharField(null=True)),
    ('formconfig', 'auto_reply_body', TextField(null=True)),
]


def _columns(table):
    return {col.name for col in db.get_columns(table)}


def run_migrations(migrations=None):
    """不足しているカラムを追加する。追加したカラム名のリストを返す。"""
    migrations = MIGRATIONS if migrations is None else migrations
    if db.is_closed():
        db.connect()

    tables = set(db.get_tables())
    migrator = SqliteMigrator(db)
    added = []
    for table, column, field in migrations:
        if table not in tables:
            # テーブルが無い場合は create_tables で最新の定義で作られる
            continue
        if column in _columns(table):
            continue
        try:
            migrate(migrator.add_column(table, column, field))
            added.append(f'{table}.{column}')
            logger.info("Migration: added column %s.%s", table, column)
        except Exception as e:  # pragma: no cover - 異常系はログだけ残す
            logger.error("Migration failed for %s.%s: %s", table, column, e)
    return added


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    result = run_migrations()
    print('Added columns: ' + (', '.join(result) if result else '(none)'))
