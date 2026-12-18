import datetime
import os
import sqlite3

import config
from .logger import logger
from .storage import ensure_private_dir


def _backup_dir():
    return ensure_private_dir(os.path.join(config.DATA_DIR, 'backups'))


def backup_db(force=False):
    """
    SQLite データベースのバックアップを作成します。
    前回から BACKUP_INTERVAL_HOURS 経っていなければ何もしません（force=True で必ず作成）。
    """
    db_path = config.DATABASE_PATH
    if not os.path.exists(db_path):
        logger.warning("Database file not found: %s", db_path)
        return False

    backup_dir = _backup_dir()

    if not force:
        files = [os.path.join(backup_dir, f) for f in os.listdir(backup_dir) if f.endswith('.bak')]
        if files:
            last = max(os.path.getmtime(f) for f in files)
            interval = datetime.timedelta(hours=getattr(config, 'BACKUP_INTERVAL_HOURS', 24))
            if datetime.datetime.now() < datetime.datetime.fromtimestamp(last) + interval:
                return True

    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup_file = os.path.join(backup_dir, f'formrelay_{timestamp}.db.bak')

    try:
        # 書き込み中でも整合性の取れたコピーを作るため SQLite のバックアップ API を使う
        src = sqlite3.connect(db_path)
        dst = sqlite3.connect(backup_file)
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
        logger.info("Database backup created: %s", backup_file)

        keep = max(1, int(getattr(config, 'BACKUP_KEEP', 5)))
        backups = sorted(f for f in os.listdir(backup_dir) if f.endswith('.bak'))
        for b in backups[:-keep]:
            os.remove(os.path.join(backup_dir, b))
            logger.info("Old backup removed: %s", b)
        return True
    except Exception as e:
        logger.error("Database backup failed: %s", e)
        return False


def delete_submission_files(submission):
    """送信に付いている添付ファイルを削除する"""
    from ..models.schema import Attachment
    for att in Attachment.select().where(Attachment.submission == submission):
        path = os.path.join(config.UPLOAD_DIR, att.filename)
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError as e:
            logger.error("Failed to delete attachment %s: %s", path, e)


def purge_submission(submission):
    """送信データを関連データ・添付ファイルごと完全に削除する"""
    from ..models.schema import Attachment, MailLog, StatusHistory
    delete_submission_files(submission)
    Attachment.delete().where(Attachment.submission == submission).execute()
    MailLog.delete().where(MailLog.submission == submission).execute()
    StatusHistory.delete().where(StatusHistory.submission == submission).execute()
    submission.delete_instance()


def cleanup_old_submissions(days=90):
    """days 日より古い送信データを、添付ファイル・履歴ごと削除する。削除件数を返す"""
    from ..models.schema import Submission
    limit_date = datetime.datetime.now() - datetime.timedelta(days=days)
    count = 0
    for sub in Submission.select().where(Submission.created_at < limit_date):
        purge_submission(sub)
        count += 1
    if count:
        logger.info("Cleaned up %d old submissions.", count)
    return count
