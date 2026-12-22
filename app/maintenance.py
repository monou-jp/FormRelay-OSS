"""
保守用の処理（manage.py から呼ばれます）

- cleanup_spam: 既存の送信データを現在のスパム判定ルールで再チェックする
- purge_submissions: 削除済み・スパム・古い送信データを添付ファイルごと完全に削除する
"""
import datetime
import json

from .models.base import db
from .models.schema import Submission, FormConfig, StatusHistory
from .utils.backup import purge_submission
from .utils.logger import logger
from .utils.security import is_spam_content


def _noop(*_args, **_kwargs):
    pass


def cleanup_spam(target_all=False, out=print):
    """
    既存の送信データからスパムと思われるものを 'spam' にする。

    target_all=False のときは「日本語必須」が有効なフォームだけを対象にする。
    戻り値: (確認した件数, スパムにした件数)
    """
    out = out or _noop
    if db.is_closed():
        db.connect()

    query = Submission.select().join(FormConfig).where(
        (Submission.status != 'spam') & (Submission.is_deleted == False))  # noqa: E712
    if target_all:
        out("Checking all submissions (excluding existing spam)...")
    else:
        query = query.where(FormConfig.require_japanese == True)  # noqa: E712
        out("Checking submissions for forms where 'Require Japanese' is enabled...")

    total_checked = 0
    updated_count = 0
    for sub in query:
        total_checked += 1
        try:
            data = json.loads(sub.data)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue

        is_spam, reason = is_spam_content(data, sub.form)
        if is_spam:
            old_status = sub.status
            sub.status = 'spam'
            sub.is_spam = True
            sub.save()
            StatusHistory.create(submission=sub, old_status=old_status, new_status='spam',
                                 note=f'cleanup-spam: {reason}')
            updated_count += 1
            out(f"  [Marked as Spam] Submission ID: {sub.id} (Form: {sub.form.name}) - Reason: {reason}")

    out("")
    out("Scan completed.")
    out(f"Total checked: {total_checked}")
    out(f"Updated to spam: {updated_count}")
    return total_checked, updated_count


def select_purge_targets(deleted=False, spam=False, older_than_days=None):
    """
    完全削除の対象を返す。条件は OR でつなぐ（どれか1つに当てはまれば対象）。
    何も指定しなければ空のクエリを返す。
    """
    conditions = []
    if deleted:
        conditions.append(Submission.is_deleted == True)  # noqa: E712
    if spam:
        conditions.append(Submission.status == 'spam')
    if older_than_days is not None:
        limit_date = datetime.datetime.now() - datetime.timedelta(days=int(older_than_days))
        conditions.append(Submission.created_at < limit_date)
    if not conditions:
        return Submission.select().where(Submission.id < 0)
    cond = conditions[0]
    for c in conditions[1:]:
        cond = cond | c
    return Submission.select().where(cond)


def purge_submissions(deleted=False, spam=False, older_than_days=None, dry_run=False):
    """条件に合う送信データを完全に削除し、件数を返す（dry_run なら数えるだけ）"""
    if db.is_closed():
        db.connect()
    targets = list(select_purge_targets(deleted, spam, older_than_days))
    if dry_run:
        return len(targets)
    with db.atomic():
        for sub in targets:
            purge_submission(sub)
    if targets:
        logger.info("Purged %d submissions (deleted=%s, spam=%s, older_than_days=%s)",
                    len(targets), deleted, spam, older_than_days)
    return len(targets)
