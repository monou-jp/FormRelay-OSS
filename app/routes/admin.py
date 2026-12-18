import csv
import datetime
import io
import json
import os
import re
import urllib.parse

from bottle import request, response, redirect, static_file, HTTPResponse
from peewee import fn, JOIN, IntegrityError

import config
from ..models.schema import User, FormConfig, Submission, Attachment, MailLog, StatusHistory, VALID_STATUSES
from .admin_base import url, render_template, login_required, admin_required, set_security_headers
from ..utils.auth import (generate_session_token, check_password, hash_password, needs_rehash,
                          WEAK_PASSWORDS)
from ..utils.email import send_email
from ..utils.logger import logger
from ..utils.notify import render_subject, render_body
from ..utils.security import (get_client_ip, is_login_locked, record_login_failure,
                              clear_login_failures, is_valid_email)
from ..utils.backup import delete_submission_files, purge_submission

FORM_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
MIN_PASSWORD_LENGTH = 8
PER_PAGE_CHOICES = (20, 50, 100)


def _set_session_cookie(user):
    token = generate_session_token(user.id, user.password)
    response.set_cookie(config.SESSION_NAME, token, max_age=config.SESSION_MAX_AGE, path='/',
                        httponly=True, secure=config.cookie_secure(), samesite='Lax')


def _redirect_with(path, success=None, error=None):
    params = {}
    if success:
        params['success'] = success
    if error:
        params['error'] = error
    sep = '&' if '?' in path else '?'
    return redirect(url(path) + (sep + urllib.parse.urlencode(params) if params else ''))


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


def _csv_cell(value):
    """表計算ソフトで数式として実行されないようにする（CSVインジェクション対策）"""
    if value is None:
        return ''
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    value = str(value)
    if value and value[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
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


def _is_http_url(value):
    if not value:
        return True
    if value.startswith('/') and not value.startswith('//'):
        return True
    parts = urllib.parse.urlsplit(value)
    return parts.scheme in ('http', 'https') and bool(parts.netloc)


def setup_admin_routes(app):
    # --- Auth ---
    @app.get('/login')
    def login_page():
        set_security_headers()
        return render_template('login.html')

    @app.post('/login')
    def handle_login():
        set_security_headers()
        ip = get_client_ip(request)
        if is_login_locked(ip):
            logger.warning("Login blocked (too many failures) from IP %s", ip)
            return render_template('login.html',
                                   error='Too many failed attempts. Please try again later.')

        username = (request.forms.getunicode('username') or '').strip()
        password = request.forms.getunicode('password') or ''

        user = User.get_or_none(User.username == username)
        if not (user and user.is_active and check_password(password, user.password)):
            record_login_failure(ip)
            logger.warning("Login failed for user: %s (IP %s)", username, ip)
            return render_template('login.html', error='Invalid username or password')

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
        logger.info("User logged in: %s", username)
        if user.must_change_password:
            return redirect(url('/change_password'))
        return redirect(url('/'))

    @app.get('/logout')
    def logout():
        response.delete_cookie(config.SESSION_NAME, path='/')
        return redirect(url('/login'))

    # --- Dashboard ---
    @app.get('/')
    @login_required
    def dashboard():
        active = (Submission.is_deleted == False) & (Submission.status != 'spam')  # noqa: E712
        recent_submissions = (Submission.select().where(active)
                              .order_by(Submission.created_at.desc()).limit(5))

        today = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        today_count = Submission.select().where(active & (Submission.created_at >= today)).count()
        total_count = Submission.select().where(active).count()
        open_count = Submission.select().where(
            active & (Submission.status << ['new', 'in_progress'])).count()
        spam_today = Submission.select().where(
            (Submission.is_deleted == False) & (Submission.status == 'spam')  # noqa: E712
            & (Submission.created_at >= today)).count()

        form_stats = (FormConfig
                      .select(FormConfig, fn.COUNT(Submission.id).alias('sub_count'))
                      .join(Submission, JOIN.LEFT_OUTER,
                            on=((Submission.form == FormConfig.id)
                                & (Submission.is_deleted == False)  # noqa: E712
                                & (Submission.status != 'spam')))
                      .group_by(FormConfig)
                      .order_by(fn.COUNT(Submission.id).desc()))

        # 直近7日分（データの無い日も0件として並べる）
        start = today - datetime.timedelta(days=6)
        rows = (Submission
                .select(fn.strftime('%Y-%m-%d', Submission.created_at).alias('date'),
                        fn.COUNT(Submission.id).alias('count'))
                .where(active & (Submission.created_at >= start))
                .group_by(fn.strftime('%Y-%m-%d', Submission.created_at)))
        counts = {row.date: row.count for row in rows}
        chart_data = []
        for i in range(7):
            d = (start + datetime.timedelta(days=i)).strftime('%Y-%m-%d')
            chart_data.append({'date': d, 'count': counts.get(d, 0)})

        return render_template('dashboard.html',
                               recent_submissions=recent_submissions,
                               today_count=today_count,
                               total_count=total_count,
                               open_count=open_count,
                               spam_today=spam_today,
                               form_stats=form_stats,
                               chart_data=chart_data)

    # --- Submissions ---
    def _submission_query(params):
        """一覧・CSV出力で共通の絞り込み。(query, 正規化した条件) を返す"""
        form_id = params.get('form_id') or ''
        status = params.get('status')
        if status is None:
            status = 'exclude_spam'
        q = (params.get('q') or '').strip()
        trash = params.get('trash') == '1'

        query = (Submission.select().join(FormConfig)
                 .where(Submission.is_deleted == trash))
        if form_id:
            query = query.where(FormConfig.form_id == form_id)
        if status == 'exclude_spam':
            query = query.where(Submission.status != 'spam')
        elif status in VALID_STATUSES:
            query = query.where(Submission.status == status)
        elif status:
            status = ''
        if q:
            query = query.where(Submission.data.contains(q))
        return query, {'form_id': form_id, 'status': status, 'q': q, 'trash': '1' if trash else ''}

    @app.get('/submissions')
    @login_required
    def list_submissions():
        query_params = request.query.decode()
        page = _int_param(query_params.get('page'), 1)
        per_page = _int_param(query_params.get('per_page'), config.PER_PAGE, maximum=200)
        view_mode = query_params.get('view_mode', 'standard')
        if view_mode not in ('standard', 'detailed'):
            view_mode = 'standard'

        query, cond = _submission_query(query_params)
        total_count = query.count()
        total_pages = max(1, (total_count + per_page - 1) // per_page)
        page = min(page, total_pages)
        submissions = query.order_by(Submission.created_at.desc()).paginate(page, per_page)

        # ページ送りリンク用のクエリ文字列（page 以外の条件を引き継ぐ）
        base_params = dict(cond, per_page=per_page, view_mode=view_mode)
        page_qs = urllib.parse.urlencode(base_params)
        export_qs = urllib.parse.urlencode(cond)
        trash_count = Submission.select().where(Submission.is_deleted == True).count()  # noqa: E712

        return render_template('submissions_list.html',
                               submissions=submissions,
                               page=page,
                               per_page=per_page,
                               per_page_choices=PER_PAGE_CHOICES,
                               view_mode=view_mode,
                               total_pages=total_pages,
                               total_count=total_count,
                               page_qs=page_qs,
                               export_qs=export_qs,
                               trash=bool(cond['trash']),
                               trash_count=trash_count,
                               retention_days=config.TRASH_RETENTION_DAYS,
                               forms=FormConfig.select().order_by(FormConfig.name),
                               current_form_id=cond['form_id'],
                               current_status=cond['status'],
                               q=cond['q'])

    @app.get('/submissions/export.csv')
    @login_required
    def export_submissions():
        """絞り込み条件に合う送信データを CSV（Excel で開ける UTF-8 BOM 付き）で出力する"""
        query, cond = _submission_query(request.query.decode())
        rows = []
        keys = []
        for sub in query.order_by(Submission.created_at.asc()).limit(config.CSV_EXPORT_LIMIT):
            try:
                data = json.loads(sub.data)
                if not isinstance(data, dict):
                    data = {'data': sub.data}
            except (ValueError, TypeError):
                data = {'data': sub.data}
            for k in data:
                if k not in keys:
                    keys.append(k)
            rows.append((sub, data))

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(['id', 'created_at', 'form_id', 'form_name', 'status'] + keys)
        for sub, data in rows:
            writer.writerow([_csv_cell(v) for v in
                             [sub.id, sub.created_at.strftime('%Y-%m-%d %H:%M:%S'), sub.form.form_id,
                              sub.form.name, sub.status] + [data.get(k, '') for k in keys]])
        logger.info("CSV export by %s: %d rows", request.user.username, len(rows))

        name = 'submissions_%s.csv' % datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        response.content_type = 'text/csv; charset=utf-8'
        response.set_header('Content-Disposition', 'attachment; filename="%s"' % name)
        return '\ufeff' + buf.getvalue()

    @app.post('/submissions/bulk-update')
    @login_required
    def bulk_update_submissions():
        submission_ids = _selected_ids()
        action = request.forms.getunicode('action') or ''

        if not submission_ids:
            return _redirect_with('/submissions', error='No submissions selected')

        count = 0
        try:
            subs = list(Submission.select().where(Submission.id << submission_ids))
            if action == 'delete':
                count = (Submission.update(is_deleted=True, deleted_at=datetime.datetime.now())
                         .where(Submission.id << submission_ids).execute())
            elif action == 'restore':
                count = (Submission.update(is_deleted=False, deleted_at=None)
                         .where(Submission.id << submission_ids).execute())
                return _redirect_with('/submissions?trash=1', success=f'Restored {count} submissions')
            elif action == 'purge':
                # 完全削除は管理者だけ。ごみ箱に入っているものに限る
                if request.user.role != 'admin':
                    return _redirect_with('/submissions?trash=1', error='Only admins can delete permanently')
                for sub in subs:
                    if sub.is_deleted:
                        purge_submission(sub)
                        count += 1
                logger.info("Purged %d submissions by %s", count, request.user.username)
                return _redirect_with('/submissions?trash=1', success=f'Permanently deleted {count} submissions')
            elif action == 'recheck_spam':
                from ..utils.security import is_spam_content
                for sub in subs:
                    try:
                        data = json.loads(sub.data)
                    except (ValueError, TypeError):
                        continue
                    is_spam, reason = is_spam_content(data, sub.form)
                    new_status = 'spam' if is_spam else ('new' if sub.status == 'spam' else sub.status)
                    if sub.status != new_status:
                        old_status = sub.status
                        sub.status = new_status
                        sub.is_spam = is_spam
                        sub.save()
                        StatusHistory.create(
                            submission=sub, old_status=old_status, new_status=new_status,
                            note=f'Re-checked spam: {reason}' if is_spam else 'Re-checked: Not spam',
                            created_by=request.user)
                        count += 1
            elif action == 'spam' or action.startswith('status:'):
                new_status = 'spam' if action == 'spam' else action.split(':', 1)[1]
                if new_status not in VALID_STATUSES:
                    return _redirect_with('/submissions', error='Invalid status')
                for sub in subs:
                    if sub.status == new_status:
                        continue
                    old_status = sub.status
                    sub.status = new_status
                    sub.is_spam = (new_status == 'spam')
                    sub.save()
                    StatusHistory.create(submission=sub, old_status=old_status, new_status=new_status,
                                         note='Bulk status update', created_by=request.user)
                    count += 1
            else:
                return _redirect_with('/submissions', error='Please select an action')
        except Exception as e:
            logger.error("Bulk update failed: %s", e)
            return _redirect_with('/submissions', error='Update failed')

        return _redirect_with('/submissions', success=f'Updated {count} submissions')

    @app.get('/submissions/<id:int>')
    @login_required
    def submission_detail(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='Submission not found')

        try:
            data = json.loads(sub.data)
        except (ValueError, TypeError):
            data = {'(raw)': sub.data}
        attachments = Attachment.select().where(Attachment.submission == sub)
        mail_logs = MailLog.select().where(MailLog.submission == sub).order_by(MailLog.sent_at.desc())
        history = (StatusHistory.select().where(StatusHistory.submission == sub)
                   .order_by(StatusHistory.created_at.desc()))

        return render_template('submission_detail.html',
                               sub=sub, data=data, attachments=attachments,
                               mail_logs=mail_logs, history=history,
                               statuses=VALID_STATUSES)

    @app.post('/submissions/<id:int>/status')
    @login_required
    def update_status(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='Submission not found')

        old_status = sub.status
        new_status = request.forms.getunicode('status') or old_status
        note = (request.forms.getunicode('note') or '').strip()
        notify_change = request.forms.get('notify_change') == 'on'

        if new_status not in VALID_STATUSES:
            return _redirect_with(f'/submissions/{id}', error='Invalid status')

        if old_status != new_status or note:
            sub.status = new_status
            sub.is_spam = (new_status == 'spam')
            sub.save()
            StatusHistory.create(submission=sub, old_status=old_status, new_status=new_status,
                                 note=note, created_by=request.user)

            if notify_change:
                import html as _html
                cfg = sub.form
                subject = f"[Status Update] {cfg.name} - Submission #{sub.id}"
                body = (f"<h2>Status Updated</h2><p>Submission #{sub.id} status changed from "
                        f"<b>{_html.escape(old_status)}</b> to <b>{_html.escape(new_status)}</b>.</p>")
                if note:
                    body += f"<p><b>Note:</b><br>{_html.escape(note).replace(chr(10), '<br>')}</p>"
                body += (f"<p><a href='{_html.escape(config.BASE_URL.rstrip('/'))}/submissions/{sub.id}'>"
                         f"View Details</a></p>")
                send_email(to_list=cfg.notify_email, subject=subject, body=body, submission=sub)

        return _redirect_with(f'/submissions/{id}', success='Status updated')

    @app.post('/submissions/<id:int>/resend')
    @login_required
    def resend_email(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='Submission not found')
        cfg = sub.form
        try:
            data = json.loads(sub.data)
        except (ValueError, TypeError):
            data = {}

        att_list = [(att.original_name, os.path.join(config.UPLOAD_DIR, att.filename), att.mime_type)
                    for att in Attachment.select().where(Attachment.submission == sub)]

        success, error_msg = send_email(
            to_list=cfg.notify_email,
            subject=render_subject(cfg, data, prefix='[Resend] '),
            body=render_body(cfg, data, submission=sub, heading=f'Resent Submission from {cfg.name}'),
            attachments=att_list,
            submission=sub,
        )
        if success:
            return _redirect_with(f'/submissions/{id}', success='Email resent successfully')
        return _redirect_with(f'/submissions/{id}', error=f'Resend failed: {error_msg}')

    @app.post('/submissions/<id:int>/mark-spam')
    @login_required
    def mark_as_spam(id):
        sub = Submission.get_or_none(Submission.id == id)
        if sub is None:
            return _redirect_with('/submissions', error='Submission not found')
        if sub.status != 'spam':
            old_status = sub.status
            sub.status = 'spam'
            sub.is_spam = True
            sub.save()
            StatusHistory.create(submission=sub, old_status=old_status, new_status='spam',
                                 note='Marked as spam from list', created_by=request.user)
        return _redirect_with('/submissions', success='Marked as spam')

    # --- Form Config ---
    @app.get('/forms')
    @admin_required
    def list_forms():
        return render_template('forms_list.html', forms=FormConfig.select().order_by(FormConfig.name))

    @app.get('/forms/new')
    @admin_required
    def new_form():
        return render_template('form_edit.html', form=None)

    @app.get('/forms/<id:int>/edit')
    @admin_required
    def edit_form(id):
        cfg = FormConfig.get_or_none(FormConfig.id == id)
        if cfg is None:
            return _redirect_with('/forms', error='Form not found')
        return render_template('form_edit.html', form=cfg)

    @app.post('/forms/save')
    @admin_required
    def save_form():
        f = request.forms
        id = f.get('id')
        data = {
            'form_id': (f.getunicode('form_id') or '').strip(),
            'name': (f.getunicode('name') or '').strip(),
            'notify_email': ', '.join(_parse_emails(f.getunicode('notify_email'))),
            'allowed_domains': (f.getunicode('allowed_domains') or '*').strip() or '*',
            'subject_template': (f.getunicode('subject_template') or '').strip() or 'New Submission: {form_name}',
            'body_template': f.getunicode('body_template') or None,
            'enable_email_notification': f.get('enable_email_notification') == 'on',
            'success_url': (f.getunicode('success_url') or '').strip() or None,
            'cancel_url': (f.getunicode('cancel_url') or '').strip() or None,
            'require_japanese': f.get('require_japanese') == 'on',
            'validation_rules': (f.getunicode('validation_rules') or '').strip() or None,
            'auto_reply_enabled': f.get('auto_reply_enabled') == 'on',
            'auto_reply_subject': (f.getunicode('auto_reply_subject') or '').strip() or None,
            'auto_reply_body': (f.getunicode('auto_reply_body') or '').strip() or None,
            'is_active': f.get('is_active') == 'on',
        }

        errors = []
        if not FORM_ID_RE.match(data['form_id']):
            errors.append('Form ID must be 1-64 characters of letters, numbers, "-" or "_".')
        if not data['name']:
            errors.append('Display name is required.')
        emails = _parse_emails(data['notify_email'])
        if data['enable_email_notification'] and not emails:
            errors.append('At least one notification email is required.')
        bad = [e for e in emails if not is_valid_email(e)]
        if bad:
            errors.append('Invalid email address: ' + ', '.join(bad))
        for key in ('success_url', 'cancel_url'):
            if not _is_http_url(data[key]):
                errors.append(f'{key} must start with http://, https:// or /.')
        for key in ('auto_reply_subject', 'auto_reply_body'):
            text = data[key] or ''
            stripped = text.replace('{form_name}', '')
            if '{' in stripped or '}' in stripped:
                errors.append('Auto-reply templates can only use {form_name}.')
                break
        if data['validation_rules']:
            try:
                rules = json.loads(data['validation_rules'])
                if not isinstance(rules, dict):
                    raise ValueError
            except ValueError:
                errors.append('Validation rules must be a JSON object, e.g. {"required": ["name"]}.')

        cfg = FormConfig.get_or_none(FormConfig.id == id) if id else None
        if id and cfg is None:
            return _redirect_with('/forms', error='Form not found')

        if errors:
            # 入力内容を残したまま編集画面に戻す
            draft = cfg or FormConfig()
            for key, val in data.items():
                setattr(draft, key, val)
            return render_template('form_edit.html', form=draft, errors=errors)

        try:
            if cfg:
                for key, val in data.items():
                    setattr(cfg, key, val)
                cfg.save()
                return _redirect_with('/forms', success='Configuration updated')
            FormConfig.create(**data)
            return _redirect_with('/forms', success='New form created')
        except IntegrityError:
            draft = cfg or FormConfig(**data)
            return render_template('form_edit.html', form=draft,
                                   errors=[f'Form ID "{data["form_id"]}" is already in use.'])

    @app.post('/forms/<id:int>/delete')
    @admin_required
    def delete_form(id):
        cfg = FormConfig.get_or_none(FormConfig.id == id)
        if cfg is None:
            return _redirect_with('/forms', error='Form not found')
        try:
            for sub in Submission.select().where(Submission.form == cfg):
                delete_submission_files(sub)
                Attachment.delete().where(Attachment.submission == sub).execute()
                MailLog.delete().where(MailLog.submission == sub).execute()
                StatusHistory.delete().where(StatusHistory.submission == sub).execute()
                sub.delete_instance()
            cfg.delete_instance()
        except Exception as e:
            logger.error("Form delete failed: %s", e)
            return _redirect_with('/forms', error='Delete failed')
        return _redirect_with('/forms', success='Form and all related data deleted')

    # --- User Management ---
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
            return _redirect_with('/users', error='Username is required')
        if role not in ('admin', 'user'):
            return _redirect_with('/users', error='Invalid role')
        if len(password) < MIN_PASSWORD_LENGTH:
            return _redirect_with('/users', error=f'Password must be at least {MIN_PASSWORD_LENGTH} characters')
        try:
            User.create(username=username, password=hash_password(password), role=role)
        except IntegrityError:
            return _redirect_with('/users', error=f'User "{username}" already exists')
        return _redirect_with('/users', success='User added successfully')

    @app.post('/users/<id:int>/toggle')
    @admin_required
    def toggle_user(id):
        if request.user.id == id:
            return _redirect_with('/users', error='You cannot deactivate yourself')
        u = User.get_or_none(User.id == id)
        if u is None:
            return _redirect_with('/users', error='User not found')
        u.is_active = not u.is_active
        u.save()
        state = "activated" if u.is_active else "deactivated"
        return _redirect_with('/users', success=f'User {u.username} {state}')

    @app.post('/users/<id:int>/reset_password')
    @admin_required
    def reset_user_password(id):
        new_password = request.forms.getunicode('new_password') or ''
        if len(new_password) < MIN_PASSWORD_LENGTH:
            return _redirect_with('/users', error=f'Password must be at least {MIN_PASSWORD_LENGTH} characters')
        u = User.get_or_none(User.id == id)
        if u is None:
            return _redirect_with('/users', error='User not found')
        u.password = hash_password(new_password)
        # 管理者が設定した仮パスワードなので、本人に変更してもらう
        u.must_change_password = (u.id != request.user.id)
        u.save()
        if u.id == request.user.id:
            _set_session_cookie(u)
        return _redirect_with('/users', success=f'Password reset for {u.username}')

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

        if not check_password(current_password, user.password):
            return render_template('change_password.html', error='Current password is incorrect')
        if new_password != confirm_password:
            return render_template('change_password.html', error='New passwords do not match')
        if len(new_password) < MIN_PASSWORD_LENGTH:
            return render_template('change_password.html',
                                   error=f'New password must be at least {MIN_PASSWORD_LENGTH} characters')
        if new_password in WEAK_PASSWORDS or new_password == current_password:
            return render_template('change_password.html', error='Please choose a different password')

        user.password = hash_password(new_password)
        user.must_change_password = False
        user.save()
        # パスワード変更で古いセッションは無効になるので、今の端末には新しいトークンを渡す
        _set_session_cookie(user)
        return _redirect_with('/', success='Password updated successfully')

    @app.get('/uploads/<filename>')
    @login_required
    def download_attachment(filename):
        att = Attachment.get_or_none(Attachment.filename == filename)
        if att is None or not os.path.exists(os.path.join(config.UPLOAD_DIR, att.filename)):
            return _redirect_with('/submissions', error='File not found')
        res = static_file(att.filename, root=config.UPLOAD_DIR, mimetype='application/octet-stream')
        # 日本語ファイル名にも対応した Content-Disposition（RFC 6266 / 5987）
        name = att.original_name or att.filename
        ascii_name = name.encode('ascii', 'ignore').decode('ascii').replace('"', '') or att.filename
        quoted = urllib.parse.quote(name, safe='')
        res.set_header('Content-Disposition',
                       f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quoted}')
        res.set_header('X-Content-Type-Options', 'nosniff')
        return res
