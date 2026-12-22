"""
管理画面のルーティング
"""
import csv
import datetime
import html as _html
import io
import json
import os
import re
import urllib.parse

from bottle import request, response, static_file
from peewee import fn, IntegrityError

import config
from ..models.base import db
from ..models.schema import User, FormConfig, Submission, Attachment, MailLog, StatusHistory, VALID_STATUSES
from .admin_base import (render_template, login_required, admin_required, set_security_headers, flash,
                         redirect_to, EMAIL_KEYS, STATUS_LABELS)
from ..utils.auth import (generate_session_token, check_password, hash_password, needs_rehash,
                          WEAK_PASSWORDS)
from ..utils.email import send_email
from ..utils.logger import logger
from ..utils.notify import render_subject, render_body
from ..utils.security import (get_client_ip, is_login_locked, record_login_failure,
                              clear_login_failures, is_valid_email, strip_newlines, is_spam_content)
from ..utils.backup import purge_submission

FORM_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
MIN_PASSWORD_LENGTH = 8
PER_PAGE_CHOICES = (20, 50, 100)

# 受信一覧のタブ（URL の status の値, 表示名）
LIST_TABS = (
    ('all', 'すべて'),
    ('new', '未対応'),
    ('in_progress', '対応中'),
    ('completed', '完了'),
    ('spam', 'スパム'),
    ('trash', 'ゴミ箱'),
)
_LIST_STATUSES = {key for key, _ in LIST_TABS}
WEEKDAYS = '月火水木金土日'


# --- 共通の小さな処理 -------------------------------------------------------
def _set_session_cookie(user):
    token = generate_session_token(user.id, user.password)
    response.set_cookie(config.SESSION_NAME, token, max_age=config.SESSION_MAX_AGE, path='/',
                        httponly=True, secure=config.cookie_secure(), samesite='Lax')


def _redirect_with(path, success=None, error=None):
    """お知らせを付けて別の画面へ移動する"""
    if error:
        flash(error, 'error')
    elif success:
        flash(success, 'success')
    return redirect_to(path)


def _return_to(default):
    """フォームの return_to（同じサイト内のパスだけ）を返す。無ければ default"""
    target = (request.forms.getunicode('return_to') or '').strip()
    if target.startswith('/') and not target.startswith('//') and '\\' not in target \
            and not any(c in target for c in '\r\n'):
        return target.rstrip('?')
    return default


def _int_param(value, default, minimum=1, maximum=None):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    if value < minimum:
        return default
    if maximum is not None and value > maximum:
        return maximum
    return value


def _selected_ids():
    ids = []
    for v in request.forms.getall('submission_ids'):
        try:
            ids.append(int(v))
        except (TypeError, ValueError):
            continue
    return ids


def _parse_emails(value):
    return [e.strip() for e in (value or '').split(',') if e.strip()]


def _parse_list(value):
    return [v.strip() for v in re.split(r'[,\n、]', value or '') if v.strip()]


def _is_http_url(value):
    if not value:
        return True
    if value.startswith('/') and not value.startswith('//'):
        return True
    parts = urllib.parse.urlsplit(value)
    return parts.scheme in ('http', 'https') and bool(parts.netloc)


def _normalize_status(status):
    if status in (None, '', 'exclude_spam'):
        return 'all'
    return status if status in _LIST_STATUSES else 'all'


def _filtered_submissions(query_params):
    """一覧・CSV 共通の絞り込み。(query, form_id, status, q) を返す"""
    form_id = query_params.get('form_id') or ''
    status = _normalize_status(query_params.get('status'))
    q = (query_params.get('q') or '').strip()

    query = Submission.select().join(FormConfig)
    if status == 'trash':
        query = query.where(Submission.is_deleted == True)  # noqa: E712
    else:
        query = query.where(Submission.is_deleted == False)  # noqa: E712
        if status == 'all':
            query = query.where(Submission.status != 'spam')
        else:
            query = query.where(Submission.status == status)
    if form_id:
        query = query.where(FormConfig.form_id == form_id)
    if q:
        query = query.where(Submission.data.contains(q))
    return query, form_id, status, q


def _tab_counts(form_id):
    """タブに出す件数（フォームの絞り込みは反映、キーワードは反映しない）"""
    base = Submission.select(Submission.status, Submission.is_deleted, fn.COUNT(Submission.id).alias('n'))
    if form_id:
        base = base.join(FormConfig).where(FormConfig.form_id == form_id)
    counts = {key: 0 for key in _LIST_STATUSES}
    for row in base.group_by(Submission.status, Submission.is_deleted):
        if row.is_deleted:
            counts['trash'] += row.n
            continue
        if row.status in counts:
            counts[row.status] += row.n
        if row.status != 'spam':
            counts['all'] += row.n
    return counts


def _page_window(page, total_pages, radius=3):
    """ページ送りに出すページ番号。離れた所は None（… 表示）にする"""
    pages = []
    for p in range(1, total_pages + 1):
        if p in (1, total_pages) or abs(p - page) <= radius:
            pages.append(p)
        elif pages and pages[-1] is not None:
            pages.append(None)
    return pages


_CSV_FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')


def _csv_safe(value):
    """Excel などで数式として実行されないよう、先頭が = + - @ の値に ' を付ける（CSVインジェクション対策）"""
    value = '' if value is None else str(value)
    if value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


def _form_counts():
    """フォームごとの {form.id: (受信数, 未対応数)}（ゴミ箱・スパムを除く）"""
    rows = (Submission.select(Submission.form, Submission.status, fn.COUNT(Submission.id).alias('n'))
            .where((Submission.is_deleted == False) & (Submission.status != 'spam'))  # noqa: E712
            .group_by(Submission.form, Submission.status))
    counts = {}
    for row in rows:
        total, new = counts.get(row.form_id, (0, 0))
        counts[row.form_id] = (total + row.n, new + (row.n if row.status == 'new' else 0))
    return counts


def _endpoint_base():
    return str(config.BASE_URL).rstrip('/')


# --- 入力チェックのルール（画面の入力欄 ⇔ JSON） -------------------------
def _rules_for_display(cfg):
    rules = {}
    if cfg is not None and cfg.validation_rules:
        try:
            rules = json.loads(cfg.validation_rules)
        except (ValueError, TypeError):
            rules = {}
    if not isinstance(rules, dict):
        rules = {}
    max_length = rules.get('max_length') or {}
    return {
        'required': ', '.join(str(x) for x in rules.get('required') or []),
        'email': ', '.join(str(x) for x in rules.get('email') or []),
        'max_length': '\n'.join(f'{k}={v}' for k, v in max_length.items()) if isinstance(max_length, dict) else '',
    }


def _rules_from_form(f, errors):
    """画面の入力欄から validation_rules の JSON を作る。何も無ければ None"""
    if 'rule_required' not in f and 'rule_email' not in f and 'rule_max_length' not in f:
        # 旧形式（JSON を直接送る）との互換
        raw = (f.getunicode('validation_rules') or '').strip()
        if not raw:
            return None
        try:
            rules = json.loads(raw)
            if not isinstance(rules, dict):
                raise ValueError
        except ValueError:
            errors.append('入力チェックのルールは JSON オブジェクトで指定してください。')
            return raw
        return raw

    rules = {}
    required = _parse_list(f.getunicode('rule_required'))
    if required:
        rules['required'] = required
    emails = _parse_list(f.getunicode('rule_email'))
    if emails:
        rules['email'] = emails
    max_length = {}
    for line in (f.getunicode('rule_max_length') or '').splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r'^(.+?)\s*[=:：＝]\s*(\d+)$', line)
        if not m:
            errors.append(f'文字数の上限「{line}」は「項目名=文字数」の形で書いてください。')
            continue
        max_length[m.group(1).strip()] = int(m.group(2))
    if max_length:
        rules['max_length'] = max_length
    return json.dumps(rules, ensure_ascii=False) if rules else None


def _record_status_change(sub, new_status, note, is_spam=None):
    old_status = sub.status
    sub.status = new_status
    sub.is_spam = (new_status == 'spam') if is_spam is None else is_spam
    sub.save()
    StatusHistory.create(submission=sub, old_status=old_status, new_status=new_status,
                         note=note, created_by=getattr(request, 'user', None))


def setup_admin_routes(app):
    # ======================================================================
    # ログイン・ログアウト
    # ======================================================================
    @app.get('/login')
    def login_page():
        set_security_headers()
        return render_template('login.html')

    @app.post('/login')
    def handle_login():
        set_security_headers()
        ip = get_client_ip(request)
        username = (request.forms.getunicode('username') or '').strip()
        if is_login_locked(ip):
            logger.warning("Login blocked (too many failures) from IP %s", ip)
            return render_template('login.html', username=username,
                                   error=f'ログインの失敗が続いたため、一時的にログインできません。'
                                         f'{config.LOGIN_LOCK_MINUTES} 分ほど待ってからもう一度お試しください。')

        password = request.forms.getunicode('password') or ''
        user = User.get_or_none(User.username == username)
        if not (user and user.is_active and check_password(password, user.password)):
            record_login_failure(ip)
            # 改行などを含むユーザー名でログを偽装されないよう整えてから記録する
            logger.warning("Login failed for user: %r (IP %s)", strip_newlines(username, 64), ip)
            return render_template('login.html', username=username,
                                   error='ユーザー名またはパスワードが正しくありません。')

        clear_login_failures(ip)
        changed = False
        if needs_rehash(user.password):
            # 古い形式のハッシュをログイン時に新しい形式へ置き換える
            user.password = hash_password(password)
            changed = True
        if password in WEAK_PASSWORDS and not user.must_change_password:
            user.must_change_password = True
            changed = True
        if changed:
            user.save()

        _set_session_cookie(user)
        logger.info("User logged in: %r", strip_newlines(username, 64))
        if user.must_change_password:
            return redirect_to('/change_password')
        return redirect_to('/')

    @app.post('/logout')
    @login_required
    def logout():
        # POST + CSRF トークン必須（他サイトから勝手にログアウトさせられないように）
        response.delete_cookie(config.SESSION_NAME, path='/')
        flash('ログアウトしました。', 'info')
        return redirect_to('/login')

    @app.get('/logout')
    def logout_get():
        # 古いリンク・ブックマーク用。ログアウトはせずに画面へ戻す
        return redirect_to('/')

    # ======================================================================
    # ダッシュボード
    # ======================================================================
    @app.get('/')
    @login_required
    def dashboard():
        active = (Submission.is_deleted == False) & (Submission.status != 'spam')  # noqa: E712
        now = datetime.datetime.now()
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        yesterday = today - datetime.timedelta(days=1)

        def count(cond):
            return Submission.select().where(cond).count()

        status_counts = dict(
            (row.status, row.n) for row in
            Submission.select(Submission.status, fn.COUNT(Submission.id).alias('n'))
            .where(Submission.is_deleted == False)  # noqa: E712
            .group_by(Submission.status))

        # 直近14日分（データの無い日も0件として並べる）
        start = today - datetime.timedelta(days=13)
        day_expr = fn.strftime('%Y-%m-%d', Submission.created_at)
        rows = (Submission.select(day_expr.alias('day'), fn.COUNT(Submission.id).alias('n'))
                .where(active & (Submission.created_at >= start)).group_by(day_expr))
        per_day = {row.day: row.n for row in rows}
        chart = []
        for i in range(14):
            d = start + datetime.timedelta(days=i)
            chart.append({'count': per_day.get(d.strftime('%Y-%m-%d'), 0),
                          'short': f'{d.month}/{d.day}',
                          'label': f'{d.year}/{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）'})

        counts = _form_counts()
        form_stats = []
        for f in FormConfig.select().order_by(FormConfig.name):
            f.total, f.new = counts.get(f.id, (0, 0))
            form_stats.append(f)
        form_stats.sort(key=lambda f: (-f.new, -f.total))

        recent = (Submission.select().where(active)
                  .order_by(Submission.created_at.desc(), Submission.id.desc()).limit(6))

        return render_template(
            'dashboard.html',
            new_count=status_counts.get('new', 0),
            in_progress_count=status_counts.get('in_progress', 0),
            total_count=sum(n for st, n in status_counts.items() if st != 'spam'),
            today_count=count(active & (Submission.created_at >= today)),
            yesterday_count=count(active & (Submission.created_at >= yesterday)
                                  & (Submission.created_at < today)),
            week_count=count(active & (Submission.created_at >= today - datetime.timedelta(days=6))),
            spam_today=count((Submission.is_deleted == False) & (Submission.status == 'spam')  # noqa: E712
                             & (Submission.created_at >= today)),
            chart=chart,
            form_stats=form_stats,
            recent_submissions=list(recent),
        )

    # ======================================================================
    # 受信一覧
    # ======================================================================
    @app.get('/submissions')
    @login_required
    def list_submissions():
        params = request.query.decode()
        page = _int_param(params.get('page'), 1)
        per_page = _int_param(params.get('per_page'), config.PER_PAGE, maximum=200)
        query, form_id, status, q = _filtered_submissions(params)

        total_count = query.count()
        total_pages = max(1, (total_count + per_page - 1) // per_page)
        page = min(page, total_pages)
        submissions = list(query.order_by(Submission.created_at.desc(), Submission.id.desc())
                           .paginate(page, per_page))

        # 添付ファイルの数（一覧にクリップのアイコンを出す）
        ids = [s.id for s in submissions]
        att_counts = {}
        if ids:
            for row in (Attachment.select(Attachment.submission, fn.COUNT(Attachment.id).alias('n'))
                        .where(Attachment.submission << ids).group_by(Attachment.submission)):
                att_counts[row.submission_id] = row.n
        for s in submissions:
            s.attachment_count = att_counts.get(s.id, 0)

        counts = _tab_counts(form_id)
        tabs = [(key, label, counts.get(key, 0)) for key, label in LIST_TABS]
        forms = list(FormConfig.select().order_by(FormConfig.name))
        current_form = next((f for f in forms if f.form_id == form_id), None)

        return render_template('submissions_list.html',
                               submissions=submissions, tabs=tabs,
                               page=page, per_page=per_page, per_page_choices=PER_PAGE_CHOICES,
                               total_pages=total_pages, total_count=total_count,
                               page_numbers=_page_window(page, total_pages),
                               forms=forms, current_form=current_form, current_form_id=form_id,
                               current_status=status, q=q,
                               trash_days=config.TRASH_RETENTION_DAYS)

    @app.get('/submissions/export.csv')
    @login_required
    def export_submissions():
        """今の絞り込み条件で送信データを CSV（UTF-8 BOM 付き・Excel 対応）で出力する"""
        query, _, _, _ = _filtered_submissions(request.query.decode())
        query = (query.order_by(Submission.created_at.desc(), Submission.id.desc())
                 .limit(max(1, int(getattr(config, 'CSV_EXPORT_LIMIT', 10000)))))

        rows = []
        field_names = []
        seen = set()
        for sub in query:
            try:
                data = json.loads(sub.data)
            except (ValueError, TypeError):
                data = {}
            if not isinstance(data, dict):
                data = {}
            for k in data:
                if k not in seen:
                    seen.add(k)
                    field_names.append(k)
            rows.append((sub, data))

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['id', 'created_at', 'form_id', 'form_name', 'status', 'ip_address'] + field_names)
        for sub, data in rows:
            writer.writerow([_csv_safe(v) for v in
                             [sub.id, sub.created_at.strftime('%Y-%m-%d %H:%M:%S'), sub.form.form_id,
                              sub.form.name, sub.status, sub.ip_address]
                             + [data.get(k, '') for k in field_names]])

        filename = 'submissions_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S') + '.csv'
        response.content_type = 'text/csv; charset=utf-8'
        response.set_header('Content-Disposition', f'attachment; filename="{filename}"')
        logger.info("CSV export by %r: %d rows", request.user.username, len(rows))
        return '﻿' + buf.getvalue()

    @app.post('/submissions/bulk-update')
    @login_required
    def bulk_update_submissions():
        submission_ids = _selected_ids()
        action = request.forms.getunicode('action') or ''
        back = _return_to('/submissions')

        if not submission_ids:
            return _redirect_with(back, error='送信が選択されていません。')

        subs = list(Submission.select().where(Submission.id << submission_ids))
        count = 0
        try:
            if action == 'delete':
                count = (Submission.update(is_deleted=True, deleted_at=datetime.datetime.now())
                         .where(Submission.id << submission_ids).execute())
                message = f'{count} 件をゴミ箱に移動しました。'
            elif action == 'restore':
                count = (Submission.update(is_deleted=False, deleted_at=None)
                         .where(Submission.id << submission_ids).execute())
                message = f'{count} 件を元に戻しました。'
            elif action == 'purge':
                if request.user.role != 'admin':
                    return _redirect_with(back, error='完全に削除できるのは管理者だけです。')
                with db.atomic():
                    for sub in subs:
                        if sub.is_deleted:  # ゴミ箱にあるものだけ
                            purge_submission(sub)
                            count += 1
                logger.info("Purged %d submissions by %r", count, request.user.username)
                message = f'{count} 件を完全に削除しました。'
            elif action == 'recheck_spam':
                spam = 0
                for sub in subs:
                    try:
                        data = json.loads(sub.data)
                    except (ValueError, TypeError):
                        continue
                    is_spam, reason = is_spam_content(data, sub.form)
                    new_status = 'spam' if is_spam else ('new' if sub.status == 'spam' else sub.status)
                    if sub.status != new_status:
                        _record_status_change(sub, new_status,
                                              f'スパム再判定: {reason}' if is_spam else 'スパム再判定: スパムではない',
                                              is_spam=is_spam)
                        count += 1
                    spam += 1 if is_spam else 0
                message = f'{len(subs)} 件を再判定しました（スパム {spam} 件、変更 {count} 件）。'
            elif action == 'spam' or action.startswith('status:'):
                new_status = 'spam' if action == 'spam' else action.split(':', 1)[1]
                if new_status not in VALID_STATUSES:
                    return _redirect_with(back, error='ステータスが正しくありません。')
                for sub in subs:
                    if sub.status == new_status:
                        continue
                    _record_status_change(sub, new_status, '一括変更')
                    count += 1
                message = f'{count} 件を「{STATUS_LABELS[new_status]}」にしました。'
            else:
                return _redirect_with(back, error='操作を選んでください。')
        except Exception as e:
            logger.error("Bulk update failed: %s", e)
            return _redirect_with(back, error='更新に失敗しました。')

        return _redirect_with(back, success=message)

    # ======================================================================
    # 受信の詳細
    # ======================================================================
    @app.get('/submissions/<id:int>')
    @login_required
    def submission_detail(id):
        from .api import _find_reply_to
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')

        try:
            data = json.loads(sub.data)
        except (ValueError, TypeError):
            data = {'(raw)': sub.data}
        if not isinstance(data, dict):
            data = {'(raw)': sub.data}

        not_deleted = Submission.is_deleted == False  # noqa: E712
        newer = (Submission.select(Submission.id).where(not_deleted & (Submission.id > sub.id))
                 .order_by(Submission.id.asc()).first())
        older = (Submission.select(Submission.id).where(not_deleted & (Submission.id < sub.id))
                 .order_by(Submission.id.desc()).first())

        return render_template(
            'submission_detail.html',
            sub=sub, data=data,
            attachments=list(Attachment.select().where(Attachment.submission == sub)),
            mail_logs=list(MailLog.select().where(MailLog.submission == sub).order_by(MailLog.sent_at.desc())),
            history=list(StatusHistory.select().where(StatusHistory.submission == sub)
                         .order_by(StatusHistory.created_at.desc(), StatusHistory.id.desc())),
            statuses=VALID_STATUSES,
            email_keys=EMAIL_KEYS,
            reply_to=_find_reply_to({k: str(v) for k, v in data.items()}),
            newer_id=newer.id if newer else None,
            older_id=older.id if older else None,
        )

    @app.post('/submissions/<id:int>/status')
    @login_required
    def update_status(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')

        old_status = sub.status
        new_status = request.forms.getunicode('status') or old_status
        note = (request.forms.getunicode('note') or '').strip()
        notify_change = request.forms.get('notify_change') == 'on'

        if new_status not in VALID_STATUSES:
            return _redirect_with(f'/submissions/{id}', error='ステータスが正しくありません。')
        if old_status == new_status and not note:
            return _redirect_with(f'/submissions/{id}', success='変更はありませんでした。')

        _record_status_change(sub, new_status, note)

        if notify_change:
            cfg = sub.form
            subject = f"[対応状況の更新] {cfg.name} - 受付 #{sub.id}"
            body = (f"<p>受付 #{sub.id}（{_html.escape(cfg.name)}）の対応状況が "
                    f"<b>{_html.escape(STATUS_LABELS.get(old_status, old_status))}</b> から "
                    f"<b>{_html.escape(STATUS_LABELS.get(new_status, new_status))}</b> に変わりました。"
                    f"（{_html.escape(request.user.username)}）</p>")
            if note:
                body += f"<p><b>メモ:</b><br>{_html.escape(note).replace(chr(10), '<br>')}</p>"
            body += (f"<p><a href='{_html.escape(_endpoint_base())}/submissions/{sub.id}'>"
                     f"管理画面で開く</a></p>")
            ok, err = send_email(to_list=cfg.notify_email, subject=subject, body=body, submission=sub)
            if not ok:
                return _redirect_with(f'/submissions/{id}', error=f'保存しましたが、通知メールの送信に失敗しました: {err}')

        return _redirect_with(f'/submissions/{id}', success='保存しました。')

    @app.post('/submissions/<id:int>/resend')
    @login_required
    def resend_email(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')
        cfg = sub.form
        try:
            data = json.loads(sub.data)
        except (ValueError, TypeError):
            data = {}

        att_list = [(att.original_name, os.path.join(config.UPLOAD_DIR, att.filename), att.mime_type)
                    for att in Attachment.select().where(Attachment.submission == sub)]

        success, error_msg = send_email(
            to_list=cfg.notify_email,
            subject=render_subject(cfg, data, prefix='[再送] '),
            body=render_body(cfg, data, submission=sub, heading=f'{cfg.name} の送信（再送）'),
            attachments=att_list,
            submission=sub,
        )
        if success:
            return _redirect_with(f'/submissions/{id}', success='通知メールを再送しました。')
        return _redirect_with(f'/submissions/{id}', error=f'再送に失敗しました: {error_msg}')

    @app.post('/submissions/<id:int>/mark-spam')
    @login_required
    def mark_as_spam(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')
        if sub.status != 'spam':
            _record_status_change(sub, 'spam', '手動でスパムに指定')
        return _redirect_with(_return_to('/submissions'), success='スパムにしました。')

    @app.post('/submissions/<id:int>/delete')
    @login_required
    def delete_submission(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')
        sub.is_deleted = True
        sub.deleted_at = datetime.datetime.now()
        sub.save()
        return _redirect_with('/submissions', success=f'#{id} をゴミ箱に移動しました。')

    @app.post('/submissions/<id:int>/restore')
    @login_required
    def restore_submission(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='送信が見つかりません。')
        sub.is_deleted = False
        sub.deleted_at = None
        sub.save()
        return _redirect_with(f'/submissions/{id}', success='元に戻しました。')

    # ======================================================================
    # フォーム設定
    # ======================================================================
    @app.get('/forms')
    @admin_required
    def list_forms():
        counts = _form_counts()
        forms = list(FormConfig.select().order_by(FormConfig.name))
        for f in forms:
            f.total_count, f.new_count = counts.get(f.id, (0, 0))
        return render_template('forms_list.html', forms=forms, endpoint_base=_endpoint_base())

    @app.get('/forms/new')
    @admin_required
    def new_form():
        return render_template('form_edit.html', form=None, rules=_rules_for_display(None))

    @app.get('/forms/<id:int>/edit')
    @admin_required
    def edit_form(id):
        cfg = FormConfig.get_or_none(FormConfig.id == id)
        if cfg is None:
            return _redirect_with('/forms', error='フォームが見つかりません。')
        return render_template('form_edit.html', form=cfg, rules=_rules_for_display(cfg),
                               endpoint=f'{_endpoint_base()}/f/{cfg.form_id}')

    @app.post('/forms/save')
    @admin_required
    def save_form():
        f = request.forms
        id = f.get('id')
        errors = []
        data = {
            'form_id': (f.getunicode('form_id') or '').strip(),
            'name': (f.getunicode('name') or '').strip(),
            'notify_email': ', '.join(_parse_emails(f.getunicode('notify_email'))),
            'allowed_domains': (f.getunicode('allowed_domains') or '*').strip() or '*',
            'subject_template': (f.getunicode('subject_template') or '').strip() or 'New Submission: {form_name}',
            'body_template': (f.getunicode('body_template') or '').strip() or None,
            'enable_email_notification': f.get('enable_email_notification') == 'on',
            'success_url': (f.getunicode('success_url') or '').strip() or None,
            'cancel_url': (f.getunicode('cancel_url') or '').strip() or None,
            'require_japanese': f.get('require_japanese') == 'on',
            'validation_rules': _rules_from_form(f, errors),
            'autoreply_enabled': f.get('autoreply_enabled') == 'on',
            'autoreply_email_field': (f.getunicode('autoreply_email_field') or '').strip() or 'email',
            'autoreply_subject': (f.getunicode('autoreply_subject') or '').strip(),
            'autoreply_body': f.getunicode('autoreply_body') or None,
            'is_active': f.get('is_active') == 'on',
        }

        if not data['name']:
            errors.append('フォーム名を入力してください。')
        if not FORM_ID_RE.match(data['form_id']):
            errors.append('フォーム ID は半角英数字・「-」・「_」で 64 文字以内にしてください。')
        emails = _parse_emails(data['notify_email'])
        if data['enable_email_notification'] and not emails:
            errors.append('通知メールを送る場合は、通知先のメールアドレスを入力してください。')
        bad = [e for e in emails if not is_valid_email(e)]
        if bad:
            errors.append('メールアドレスの形式が正しくありません: ' + ', '.join(bad))
        if data['autoreply_enabled'] and not (data['autoreply_body'] or '').strip():
            errors.append('自動返信を送る場合は、自動返信の本文を入力してください。')
        for key, label in (('success_url', '完了ページの URL'), ('cancel_url', 'エラー時のページの URL')):
            if not _is_http_url(data[key]):
                errors.append(f'{label}は http:// または https:// で始めてください。')

        cfg = FormConfig.get_or_none(FormConfig.id == id) if id else None
        if id and cfg is None:
            return _redirect_with('/forms', error='フォームが見つかりません。')

        def show_errors(messages):
            # 入力内容を残したまま編集画面に戻す
            draft = FormConfig(**data)
            if cfg:
                draft.id = cfg.id
            rules = _rules_for_display(None)
            rules.update({'required': f.getunicode('rule_required') or '',
                          'email': f.getunicode('rule_email') or '',
                          'max_length': f.getunicode('rule_max_length') or ''})
            return render_template('form_edit.html', form=draft, errors=messages, rules=rules,
                                   endpoint=f'{_endpoint_base()}/f/{data["form_id"]}')

        if errors:
            return show_errors(errors)

        try:
            if cfg:
                for key, val in data.items():
                    setattr(cfg, key, val)
                cfg.save()
                return _redirect_with(f'/forms/{cfg.id}/edit', success='設定を保存しました。')
            cfg = FormConfig.create(**data)
            return _redirect_with(f'/forms/{cfg.id}/edit',
                                  success='フォームを作成しました。下の埋め込みコードをサイトに貼り付けてください。')
        except IntegrityError:
            return show_errors([f'フォーム ID「{data["form_id"]}」はすでに使われています。'])

    @app.post('/forms/<id:int>/toggle')
    @admin_required
    def toggle_form(id):
        cfg = FormConfig.get_or_none(FormConfig.id == id)
        if cfg is None:
            return _redirect_with('/forms', error='フォームが見つかりません。')
        cfg.is_active = not cfg.is_active
        cfg.save()
        state = '受付を再開しました' if cfg.is_active else '受付を停止しました'
        return _redirect_with('/forms', success=f'「{cfg.name}」の{state}。')

    @app.post('/forms/<id:int>/delete')
    @admin_required
    def delete_form(id):
        cfg = FormConfig.get_or_none(FormConfig.id == id)
        if cfg is None:
            return _redirect_with('/forms', error='フォームが見つかりません。')
        name = cfg.name
        try:
            with db.atomic():
                for sub in Submission.select().where(Submission.form == cfg):
                    purge_submission(sub)
                cfg.delete_instance()
        except Exception as e:
            logger.error("Form delete failed: %s", e)
            return _redirect_with('/forms', error='削除に失敗しました。')
        return _redirect_with('/forms', success=f'「{name}」と受信データを削除しました。')

    # ======================================================================
    # ユーザー管理
    # ======================================================================
    @app.get('/users')
    @admin_required
    def list_users():
        return render_template('users_list.html', users=User.select().order_by(User.id))

    @app.post('/users/add')
    @admin_required
    def add_user():
        username = (request.forms.getunicode('username') or '').strip()
        password = request.forms.getunicode('password') or ''
        role = request.forms.get('role') or 'user'

        if not username:
            return _redirect_with('/users', error='ユーザー名を入力してください。')
        if role not in ('admin', 'user'):
            return _redirect_with('/users', error='権限が正しくありません。')
        if len(password) < MIN_PASSWORD_LENGTH:
            return _redirect_with('/users', error=f'パスワードは {MIN_PASSWORD_LENGTH} 文字以上にしてください。')
        try:
            # 管理者が決めた初期パスワードなので、初回ログイン時に本人に変更してもらう
            User.create(username=username, password=hash_password(password), role=role,
                        must_change_password=True)
        except IntegrityError:
            return _redirect_with('/users', error=f'ユーザー「{username}」はすでに存在します。')
        return _redirect_with('/users', success=f'ユーザー「{username}」を追加しました。')

    @app.post('/users/<id:int>/toggle')
    @admin_required
    def toggle_user(id):
        if request.user.id == id:
            return _redirect_with('/users', error='自分自身を無効にすることはできません。')
        u = User.get_or_none(User.id == id)
        if u is None:
            return _redirect_with('/users', error='ユーザーが見つかりません。')
        u.is_active = not u.is_active
        u.save()
        state = '有効にしました' if u.is_active else '無効にしました'
        return _redirect_with('/users', success=f'ユーザー「{u.username}」を{state}。')

    @app.post('/users/<id:int>/role')
    @admin_required
    def change_user_role(id):
        role = request.forms.get('role') or ''
        if role not in ('admin', 'user'):
            return _redirect_with('/users', error='権限が正しくありません。')
        if request.user.id == id:
            return _redirect_with('/users', error='自分自身の権限は変更できません。')
        u = User.get_or_none(User.id == id)
        if u is None:
            return _redirect_with('/users', error='ユーザーが見つかりません。')
        u.role = role
        u.save()
        label = '管理者' if role == 'admin' else '一般'
        return _redirect_with('/users', success=f'ユーザー「{u.username}」を{label}にしました。')

    @app.post('/users/<id:int>/reset_password')
    @admin_required
    def reset_user_password(id):
        new_password = request.forms.getunicode('new_password') or ''
        if len(new_password) < MIN_PASSWORD_LENGTH:
            return _redirect_with('/users', error=f'パスワードは {MIN_PASSWORD_LENGTH} 文字以上にしてください。')
        u = User.get_or_none(User.id == id)
        if u is None:
            return _redirect_with('/users', error='ユーザーが見つかりません。')
        u.password = hash_password(new_password)
        # 管理者が設定した仮パスワードなので、本人に変更してもらう
        u.must_change_password = (u.id != request.user.id)
        u.save()
        if u.id == request.user.id:
            _set_session_cookie(u)
        return _redirect_with('/users', success=f'ユーザー「{u.username}」のパスワードを設定しました。')

    # ======================================================================
    # パスワード変更
    # ======================================================================
    @app.get('/change_password')
    @login_required
    def change_password_page():
        return render_template('change_password.html')

    @app.post('/change_password')
    @login_required
    def handle_change_password():
        current_password = request.forms.getunicode('current_password') or ''
        new_password = request.forms.getunicode('new_password') or ''
        confirm_password = request.forms.getunicode('confirm_password') or ''
        user = request.user

        error = None
        if not check_password(current_password, user.password):
            error = '現在のパスワードが正しくありません。'
        elif new_password != confirm_password:
            error = '新しいパスワードが確認用と一致しません。'
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            error = f'新しいパスワードは {MIN_PASSWORD_LENGTH} 文字以上にしてください。'
        elif new_password in WEAK_PASSWORDS or new_password == current_password:
            error = '別のパスワードにしてください（よく使われるものや、今と同じものは使えません）。'
        if error:
            return render_template('change_password.html', error=error)

        user.password = hash_password(new_password)
        user.must_change_password = False
        user.save()
        # パスワード変更で古いセッションは無効になるので、今の端末には新しいトークンを渡す
        _set_session_cookie(user)
        return _redirect_with('/', success='パスワードを変更しました。')

    # ======================================================================
    # 添付ファイル
    # ======================================================================
    @app.get('/uploads/<filename>')
    @login_required
    def download_attachment(filename):
        att = Attachment.get_or_none(Attachment.filename == filename)
        if att is None or not os.path.exists(os.path.join(config.UPLOAD_DIR, att.filename)):
            return _redirect_with('/submissions', error='ファイルが見つかりません。')
        res = static_file(att.filename, root=config.UPLOAD_DIR, mimetype='application/octet-stream')
        # 日本語ファイル名にも対応した Content-Disposition（RFC 6266 / 5987）
        name = att.original_name or att.filename
        ascii_name = name.encode('ascii', 'ignore').decode('ascii').replace('"', '') or att.filename
        quoted = urllib.parse.quote(name, safe='')
        res.set_header('Content-Disposition',
                       f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}')
        res.set_header('X-Content-Type-Options', 'nosniff')
        return res

