"""
フォーム受信 API

POST /api/form            （form_id はフォームの値・クエリで指定）
POST /form/<form_id>
POST /f/<form_id>
"""
import json
import os
import urllib.parse
import uuid

from bottle import request, response, HTTPResponse

import config
from ..models.schema import FormConfig, Submission, Attachment
from ..utils.security import (check_rate_limit, validate_origin, verify_recaptcha, is_blacklisted_ip,
                              check_user_agent, is_spam_content, get_client_ip, safe_redirect_url,
                              safe_filename, is_valid_email, strip_newlines)
from ..utils.email import send_email
from ..utils.logger import logger
from ..utils.notify import render_subject, render_body, render_autoreply
from ..utils.storage import ensure_private_dir

API_PREFIXES = ('/api/', '/form/', '/f/')
SYSTEM_FIELDS = ('form_id', 'g-recaptcha-response')
MAX_FIELDS = 100
MAX_FIELD_LENGTH = 20000
# 送信者のメールアドレスとみなす項目名（通知メールの Reply-To に使う）
EMAIL_FIELD_CANDIDATES = ('email', 'Email', 'mail', 'e-mail', 'メールアドレス')


def _json_response(status, payload):
    return HTTPResponse(status=status, body=json.dumps(payload, ensure_ascii=False),
                        content_type='application/json; charset=utf-8')


def _wants_html():
    """ブラウザの通常のフォーム送信（Accept に text/html を含む）なら True"""
    if _wants_json():
        return False
    return 'text/html' in (request.get_header('Accept', '') or '')


def _back_url():
    """結果ページの「戻る」リンク。http(s) の Referer だけを使う"""
    referer = (request.get_header('Referer') or '').strip()
    parts = urllib.parse.urlsplit(referer) if referer else None
    if parts and parts.scheme in ('http', 'https') and parts.netloc:
        return referer
    return None


def _result_page(status, ok, message=''):
    """ブラウザ向けの完了・エラーページ（リダイレクト先が無いとき用）"""
    from .admin_base import render_template
    body = render_template('public_result.html', ok=ok, message=message, back_url=_back_url())
    return HTTPResponse(status=status, body=body, content_type='text/html; charset=utf-8')


def _error_response(status, message):
    """エラー応答。ブラウザからの送信なら HTML、それ以外は JSON"""
    if _wants_html():
        return _result_page(status, False, message)
    return _json_response(status, {"error": message})


def _wants_json():
    """fetch/Ajax からの送信なら JSON で返す（リダイレクトしない）"""
    accept = request.get_header('Accept', '') or ''
    if request.get_header('X-Requested-With', '').lower() == 'xmlhttprequest':
        return True
    if 'application/json' in (request.content_type or ''):
        return True
    return 'application/json' in accept and 'text/html' not in accept


def _read_form_data():
    """送信内容を {項目名: 文字列} にする。同じ名前の項目（チェックボックス等）は ", " でつなぐ"""
    data = {}
    if 'application/json' in (request.content_type or ''):
        try:
            payload = request.json or {}
        except (ValueError, TypeError):
            payload = None
        if not isinstance(payload, dict):
            return None
        for key, value in payload.items():
            if isinstance(value, list):
                value = ', '.join(str(v) for v in value)
            elif isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            elif value is None:
                value = ''
            data[str(key)] = str(value)
        return data

    forms = request.forms.decode('utf-8')
    for key in forms.keys():
        values = [v for v in forms.getall(key)]
        clean_key = key[:-2] if key.endswith('[]') else key
        data[clean_key] = ', '.join(values) if len(values) > 1 else (values[0] if values else '')
    return data


def _clean(data):
    """システム用の項目（_ で始まる項目・form_id など）を除く"""
    return {k: v for k, v in data.items() if not k.startswith('_') and k not in SYSTEM_FIELDS}


def _validate(cfg, data):
    """フォームごとの入力チェック。問題があればエラーメッセージを返す"""
    if len(data) > MAX_FIELDS:
        return 'Too many fields'
    for k, v in data.items():
        if len(v) > MAX_FIELD_LENGTH:
            return f"Field '{k}' is too long"

    if not cfg.validation_rules:
        return None
    try:
        rules = json.loads(cfg.validation_rules)
    except ValueError:
        logger.error("Invalid validation rules for form_id %s", cfg.form_id)
        return None
    if not isinstance(rules, dict):
        return None

    for field in rules.get('required', []) or []:
        if not (data.get(field) or '').strip():
            return f"Field '{field}' is required"
    for field in rules.get('email', []) or []:
        value = (data.get(field) or '').strip()
        if value and not is_valid_email(value):
            return f"Field '{field}' must be a valid email address"
    for field, limit in (rules.get('max_length', {}) or {}).items():
        try:
            if len(data.get(field) or '') > int(limit):
                return f"Field '{field}' must be {int(limit)} characters or less"
        except (TypeError, ValueError):
            continue
    return None


def _find_reply_to(data):
    for key in EMAIL_FIELD_CANDIDATES:
        value = (data.get(key) or '').strip()
        if value and is_valid_email(value):
            return value
    return None


def _file_size(upfile):
    f = upfile.file
    pos = f.tell()
    f.seek(0, os.SEEK_END)
    size = f.tell()
    f.seek(pos)
    return size


def _save_attachments(submission):
    """添付ファイルを保存し、メール添付用のリストを返す"""
    saved = []
    upload_dir = None
    for _, upfile in request.files.allitems():
        if len(saved) >= config.MAX_FILES_PER_SUBMISSION:
            logger.warning("Too many files for submission %s; extra files ignored", submission.id)
            break
        if not upfile or not upfile.raw_filename:
            continue
        original = safe_filename(upfile.raw_filename)
        ext = os.path.splitext(original)[1].lower()
        if ext not in config.ALLOWED_EXTENSIONS:
            logger.info("Attachment skipped (extension %s not allowed)", ext)
            continue
        size = _file_size(upfile)
        if size == 0 or size > config.MAX_UPLOAD_SIZE:
            logger.info("Attachment skipped (size %d)", size)
            continue

        upload_dir = upload_dir or ensure_private_dir(config.UPLOAD_DIR)
        save_name = f"{uuid.uuid4().hex}{ext}"
        save_path = os.path.join(upload_dir, save_name)
        upfile.save(save_path)
        mime = upfile.content_type or 'application/octet-stream'
        Attachment.create(submission=submission, filename=save_name, original_name=original,
                          mime_type=mime, size=os.path.getsize(save_path))
        saved.append((original, save_path, mime))
    return saved


def _send_autoreply(cfg, data, submission):
    """送信者が入力したメールアドレスへ自動返信する（アドレスが無い・不正なら送らない）"""
    field = (cfg.autoreply_email_field or 'email').strip()
    to_addr = (data.get(field) or '').strip()
    if not is_valid_email(to_addr):
        logger.info("Auto-reply skipped for submission %s (no valid address in field %r)",
                    submission.id, field)
        return
    subject, body = render_autoreply(cfg, data, submission)
    send_email(to_list=[to_addr], subject=subject, body=body, is_html=False, submission=submission)


def setup_api_routes(app):
    @app.hook('after_request')
    def enable_cors():
        # CORS ヘッダーはフォーム受信 API にだけ付ける（管理画面には付けない）
        if not request.path.startswith(API_PREFIXES):
            return
        origin = request.get_header('Origin')
        response.headers['Access-Control-Allow-Origin'] = origin if origin and origin != 'null' else '*'
        response.headers['Vary'] = 'Origin'
        response.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Origin, Accept, Content-Type, X-Requested-With'
        response.headers['Access-Control-Max-Age'] = '600'

    @app.route('/api/form', method=['POST', 'OPTIONS'])
    @app.route('/form/<form_id_path>', method=['POST', 'OPTIONS'])
    @app.route('/f/<form_id_path>', method=['POST', 'OPTIONS'])
    def handle_form_submission(form_id_path=None):
        if request.method == 'OPTIONS':
            return ''

        ip = get_client_ip(request)
        ua = request.get_header('User-Agent', '') or ''
        origin = request.get_header('Origin')
        referer = request.get_header('Referer')
        wants_json = _wants_json()

        # 0. 送信サイズの上限
        if (request.content_length or 0) > config.MAX_REQUEST_SIZE:
            return _error_response(413, "Request too large")

        # 1. IPブラックリスト
        if is_blacklisted_ip(ip):
            logger.warning("Submission rejected: blacklisted IP %s", ip)
            return _error_response(403, "Forbidden IP")

        # 2. レート制限
        if not check_rate_limit(ip):
            logger.warning("Submission rejected: rate limit exceeded for IP %s", ip)
            return _error_response(429, "Too many requests")

        # 3. User-Agent チェック（設定で有効な場合）
        if config.UA_CHECK_ENABLED and not check_user_agent(ua):
            return _error_response(403, "Bot detected or UA missing")

        # 4. データの取得
        form_data = _read_form_data()
        if form_data is None:
            return _error_response(400, "Invalid JSON body")

        form_id = form_id_path or form_data.get('form_id') or request.query.getunicode('form_id')
        if not form_id:
            logger.warning("Submission rejected: missing form_id from IP %s", ip)
            return _error_response(400, "form_id is required")

        # 5. フォーム設定
        cfg = FormConfig.get_or_none((FormConfig.form_id == form_id) & (FormConfig.is_active == True))  # noqa: E712
        if cfg is None:
            logger.warning("Submission rejected: form %r not found or inactive (IP %s, fields: %s)",
                           form_id, ip, strip_newlines(', '.join(form_data.keys()), 500))
            return _error_response(404, "Form configuration not found or inactive")

        def fail(status, message):
            """エラー時: JSON で返すか、エラー用ページ（cancel_url）へ戻す"""
            if not wants_json and cfg.cancel_url:
                target = safe_redirect_url(cfg.cancel_url, cfg, origin, referer) or cfg.cancel_url
                sep = '&' if '?' in target else '?'
                response.status = 303
                response.set_header('Location', target + sep + urllib.parse.urlencode({'error': message}))
                return ''
            return _error_response(status, message)

        def succeed(message):
            next_url = safe_redirect_url(form_data.get('_next'), cfg, origin, referer)
            redirect_url = next_url or cfg.success_url
            if redirect_url and not wants_json:
                response.status = 303
                response.set_header('Location', redirect_url)
                return ''
            if _wants_html():
                return _result_page(200, True)
            return {"status": "success", "message": message}

        # 6. 送信元ドメインの確認
        if not validate_origin(origin, cfg.allowed_domains, referer):
            logger.warning("Submission rejected: origin %r not allowed for form %s (IP %s)", origin, form_id, ip)
            return _error_response(403, "Domain not allowed")

        # 7. reCAPTCHA
        if config.RECAPTCHA_ENABLED and not verify_recaptcha(form_data.get('g-recaptcha-response'), ip):
            logger.warning("Submission rejected: reCAPTCHA failed for form %s (IP %s)", form_id, ip)
            return fail(400, "reCAPTCHA verification failed")

        cleaned = _clean(form_data)

        # 8. Honeypot・内容によるスパム判定（スパムは保存だけして、送信者には成功に見せる）
        spam_reason = None
        if form_data.get('_honeypot'):
            spam_reason = 'honeypot'
        else:
            is_spam, reason = is_spam_content(form_data, cfg)
            if is_spam:
                spam_reason = reason
        if spam_reason:
            submission = Submission.create(form=cfg, data=json.dumps(cleaned, ensure_ascii=False),
                                           ip_address=ip, user_agent=ua[:500], status='spam', is_spam=True)
            logger.info("Spam detected (%s) for form %s from IP %s. Submission ID: %s",
                        spam_reason, form_id, ip, submission.id)
            return succeed("Thank you for your submission.")

        # 9. 入力チェック
        error = _validate(cfg, cleaned)
        if error:
            logger.warning("Submission rejected: %s (form %s, IP %s)", error, form_id, ip)
            return fail(400, error)

        # 10. 保存
        submission = Submission.create(form=cfg, data=json.dumps(cleaned, ensure_ascii=False),
                                       ip_address=ip, user_agent=ua[:500])
        logger.info("Form submitted: form_id=%s, submission_id=%s, ip=%s", form_id, submission.id, ip)

        # 11. 添付ファイル
        attachments = _save_attachments(submission)

        # 12. 通知メール
        if cfg.enable_email_notification:
            send_email(
                to_list=cfg.notify_email,
                subject=render_subject(cfg, cleaned),
                body=render_body(cfg, cleaned, submission=submission),
                attachments=attachments,
                submission=submission,
                reply_to=_find_reply_to(cleaned),
            )
        else:
            logger.info("Email notification skipped for form %s (disabled)", form_id)

        # 13. 送信者への自動返信
        if cfg.autoreply_enabled:
            _send_autoreply(cfg, cleaned, submission)

        # 14. 応答
        return succeed("Submission received")
