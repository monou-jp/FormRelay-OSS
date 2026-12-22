"""
スパム対策・アクセス制限・入力の安全化
"""
import datetime
import json
import logging
import os
import re
import unicodedata
import urllib.parse
import urllib.request

import config
from ..models.schema import RateLimit, LoginThrottle

logger = logging.getLogger(__name__)


# --- 送信元IP -------------------------------------------------------------
def get_client_ip(req):
    """
    送信元IPを返す。X-Forwarded-For は TRUST_PROXY_HEADERS が True のときだけ使う。

    X-Forwarded-For の左側はクライアントが自由に書けるため、信頼できるプロキシが
    付け足した右側（右から PROXY_COUNT 番目）の値を使う。
    """
    if config.TRUST_PROXY_HEADERS:
        forwarded = req.environ.get('HTTP_X_FORWARDED_FOR', '')
        hops = [h.strip() for h in forwarded.split(',') if h.strip()]
        if hops:
            try:
                count = max(1, int(getattr(config, 'PROXY_COUNT', 1)))
            except (TypeError, ValueError):
                count = 1
            return hops[-count] if len(hops) >= count else hops[0]
    return req.environ.get('REMOTE_ADDR', '') or ''


# --- 送信のレート制限 -----------------------------------------------------
def check_rate_limit(ip):
    now = datetime.datetime.now()
    window_start = now - datetime.timedelta(seconds=config.RATE_LIMIT_SECONDS)

    # 古い記録を掃除（テーブルが増え続けないように）
    RateLimit.delete().where(RateLimit.last_request_at < now - datetime.timedelta(days=1)).execute()

    entry, created = RateLimit.get_or_create(ip_address=ip)
    if created:
        return True

    if entry.last_request_at < window_start:
        entry.request_count = 1
        entry.last_request_at = now
        entry.save()
        return True

    if entry.request_count >= config.RATE_LIMIT_COUNT:
        return False

    entry.request_count += 1
    entry.last_request_at = now
    entry.save()
    return True


# --- ログイン試行の制限 ---------------------------------------------------
def is_login_locked(ip):
    try:
        entry = LoginThrottle.get(LoginThrottle.ip_address == ip)
    except LoginThrottle.DoesNotExist:
        return False
    lock_until = entry.last_failed_at + datetime.timedelta(minutes=config.LOGIN_LOCK_MINUTES)
    if datetime.datetime.now() > lock_until:
        return False
    return entry.fail_count >= config.LOGIN_MAX_ATTEMPTS


def record_login_failure(ip):
    now = datetime.datetime.now()
    entry, created = LoginThrottle.get_or_create(ip_address=ip, defaults={'fail_count': 1, 'last_failed_at': now})
    if created:
        return
    # ロック時間を過ぎていたら数え直す
    if now > entry.last_failed_at + datetime.timedelta(minutes=config.LOGIN_LOCK_MINUTES):
        entry.fail_count = 1
    else:
        entry.fail_count += 1
    entry.last_failed_at = now
    entry.save()


def clear_login_failures(ip):
    LoginThrottle.delete().where(LoginThrottle.ip_address == ip).execute()


# --- 送信元ドメインの確認 -------------------------------------------------
def _host_of(value):
    """'https://Example.com:443/path' や 'example.com' からホスト名（小文字）を取り出す"""
    if not value:
        return ''
    value = value.strip()
    if '://' not in value:
        value = 'http://' + value
    try:
        return (urllib.parse.urlsplit(value).hostname or '').lower()
    except ValueError:
        return ''


def parse_allowed_domains(allowed_domains):
    return [d.strip() for d in (allowed_domains or '').split(',') if d.strip()]


def host_matches(host, allowed_domains):
    """host が許可リストに合うか。'example.com' / 'https://example.com' / '*.example.com' / '*' に対応"""
    if not host:
        return False
    for entry in parse_allowed_domains(allowed_domains):
        if entry == '*':
            return True
        if entry.startswith('*.'):
            base = entry[2:].lower()
            if host == base or host.endswith('.' + base):
                return True
        elif host == _host_of(entry):
            return True
    return False


def request_source_host(origin, referer):
    """送信元のホスト名。Origin を優先し、無ければ Referer を使う"""
    if origin and origin != 'null':
        return _host_of(origin)
    return _host_of(referer)


def validate_origin(origin, allowed_domains, referer=None):
    """送信元が許可ドメインか確認する。allowed_domains が空か '*' なら常に許可"""
    entries = parse_allowed_domains(allowed_domains)
    if not entries or '*' in entries:
        return True
    return host_matches(request_source_host(origin, referer), allowed_domains)


def safe_redirect_url(url, cfg, origin=None, referer=None):
    """
    _next に指定されたリダイレクト先を確認する（オープンリダイレクト対策）。
    許可ドメイン・送信元サイト・完了ページと同じホストのURLだけ通し、それ以外は None。
    """
    if not url:
        return None
    url = url.strip()
    if any(c in url for c in '\r\n\t') or url.startswith('//') or url.startswith('\\'):
        return None
    if url.startswith('/'):
        # 相対パスは送信元サイト上のページとみなして絶対URLに直す
        src = origin if origin and origin != 'null' else referer
        if src:
            parts = urllib.parse.urlsplit(src)
            if parts.scheme in ('http', 'https') and parts.netloc:
                return f'{parts.scheme}://{parts.netloc}{url}'
        return url
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return None
    host = parts.hostname.lower()
    entries = [e for e in parse_allowed_domains(cfg.allowed_domains) if e != '*']
    if entries and host_matches(host, cfg.allowed_domains):
        return url
    if host == request_source_host(origin, referer):
        return url
    if cfg.success_url and host == _host_of(cfg.success_url):
        return url
    return None


# --- reCAPTCHA ------------------------------------------------------------
def verify_recaptcha(response_token, remote_ip):
    if not config.RECAPTCHA_ENABLED:
        return True
    if not response_token:
        return False

    url = "https://www.google.com/recaptcha/api/siteverify"
    params = urllib.parse.urlencode({
        'secret': config.RECAPTCHA_SECRET_KEY,
        'response': response_token,
        'remoteip': remote_ip
    }).encode('utf-8')
    try:
        req = urllib.request.Request(url, data=params)
        with urllib.request.urlopen(req, timeout=10) as res:
            result = json.loads(res.read().decode('utf-8'))
            return bool(result.get('success', False))
    except Exception as e:
        logger.error("reCAPTCHA verification error: %s", e)
        return False


# --- その他のチェック -----------------------------------------------------
def is_blacklisted_ip(ip):
    return ip in (getattr(config, 'IP_BLACKLIST', None) or [])


def check_user_agent(ua):
    """問題なければ True。空・ボットらしい User-Agent なら False"""
    if not ua:
        return False
    bot_keywords = ['bot', 'crawler', 'spider', 'slurp', 'googlebot', 'yandex', 'bingbot',
                    'curl', 'wget', 'python-requests', 'go-http-client']
    ua_lower = ua.lower()
    return not any(kw in ua_lower for kw in bot_keywords)


def is_spam_content(form_data, cfg=None):
    """内容からスパムかどうか判定する。(True/False, 理由) を返す"""
    all_text = " ".join(str(v) for k, v in form_data.items() if not k.startswith('_'))

    # 1. 日本語含有チェック（フォーム設定で有効な場合）
    if cfg is not None and cfg.require_japanese:
        jp_chars = re.findall(r'[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]', all_text)
        min_jp = getattr(config, 'SPAM_CHECK_MIN_JP_CHARS', 3)
        if len(jp_chars) < min_jp:
            return True, f"Too few Japanese characters ({len(jp_chars)} < {min_jp})"

    # 2. URL数のチェック
    urls = re.findall(r'https?://[^\s<>"]+|www\.[^\s<>"]+', all_text)
    max_urls = getattr(config, 'SPAM_CHECK_MAX_URLS', 3)
    if len(urls) > max_urls:
        return True, f"Too many URLs ({len(urls)} > {max_urls})"

    # 3. NGワードチェック
    all_text_lower = all_text.lower()
    for word in getattr(config, 'SPAM_CHECK_NG_WORDS', []) or []:
        if word and word.lower() in all_text_lower:
            return True, f"Contains NG word: {word}"

    return False, ""


# --- 入力の安全化 ---------------------------------------------------------
def strip_newlines(value, max_length=None):
    """メールヘッダーに入れる値から改行・制御文字を取り除く（ヘッダーインジェクション対策）"""
    value = ''.join(' ' if unicodedata.category(c)[0] == 'C' else c for c in str(value or ''))
    value = re.sub(r'\s+', ' ', value).strip()
    if max_length and len(value) > max_length:
        value = value[:max_length]
    return value


def safe_filename(name, max_length=120):
    """アップロードされたファイル名を表示・メール添付用に安全な形にする"""
    name = os.path.basename((name or '').replace('\\', '/'))
    name = strip_newlines(name).replace('"', '').replace('/', '_')
    if not name or name in ('.', '..'):
        name = 'file'
    if len(name) > max_length:
        stem, ext = os.path.splitext(name)
        name = stem[:max_length - len(ext)] + ext
    return name


EMAIL_RE = re.compile(r'^[^@\s<>"\',;]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$')


def is_valid_email(value):
    return bool(value) and len(value) <= 254 and bool(EMAIL_RE.match(value.strip()))
