"""
メール送信（SMTP）
"""
import html
import mimetypes
import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import config
from ..models.schema import MailLog
from ..utils.logger import logger
from .security import strip_newlines, safe_filename, is_valid_email


def _split_recipients(to_list):
    if isinstance(to_list, str):
        to_list = to_list.split(',')
    return [strip_newlines(a) for a in to_list if a and strip_newlines(a)]


def html_to_text(body):
    """HTML本文から簡易的にテキスト版を作る（テキストのみのメールソフト向け）"""
    text = re.sub(r'(?i)<br\s*/?>', '\n', body)
    text = re.sub(r'(?i)</(p|div|h[1-6]|li|tr)>', '\n', text)
    text = re.sub(r'(?i)<li[^>]*>', '- ', text)
    text = re.sub(r'<[^>]+>', '', text)
    text = html.unescape(text)
    return re.sub(r'\n{3,}', '\n\n', text).strip() + '\n'


def build_message(to_list, subject, body, attachments=None, is_html=True, reply_to=None):
    msg = EmailMessage()
    msg['Subject'] = strip_newlines(subject, max_length=200)
    from_name = strip_newlines(getattr(config, 'FROM_NAME', ''))
    msg['From'] = formataddr((from_name, config.FROM_EMAIL)) if from_name else config.FROM_EMAIL
    msg['To'] = ', '.join(_split_recipients(to_list))
    msg['Date'] = formatdate(localtime=True)
    domain = config.FROM_EMAIL.split('@')[-1] if '@' in config.FROM_EMAIL else None
    msg['Message-ID'] = make_msgid(domain=domain)
    if reply_to and is_valid_email(reply_to):
        msg['Reply-To'] = strip_newlines(reply_to)

    if is_html:
        msg.set_content(html_to_text(body))
        msg.add_alternative(body, subtype='html')
    else:
        msg.set_content(body)

    for filename, filepath, mime in attachments or []:
        if not os.path.exists(filepath):
            continue
        mime = mime or mimetypes.guess_type(filename)[0] or 'application/octet-stream'
        maintype, _, subtype = mime.partition('/')
        if not subtype:
            maintype, subtype = 'application', 'octet-stream'
        with open(filepath, 'rb') as f:
            msg.add_attachment(f.read(), maintype=maintype, subtype=subtype,
                               filename=safe_filename(filename))
    return msg


def _smtp_send(msg, to_list):
    timeout = getattr(config, 'SMTP_TIMEOUT', 20)
    if getattr(config, 'SMTP_USE_SSL', False):
        server = smtplib.SMTP_SSL(config.SMTP_SERVER, config.SMTP_PORT, timeout=timeout,
                                  context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(config.SMTP_SERVER, config.SMTP_PORT, timeout=timeout)
    try:
        if config.SMTP_USE_TLS and not getattr(config, 'SMTP_USE_SSL', False):
            server.starttls(context=ssl.create_default_context())
        if config.SMTP_USER:
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        server.send_message(msg, from_addr=config.FROM_EMAIL, to_addrs=to_list)
    finally:
        try:
            server.quit()
        except Exception:
            pass


def send_email(to_list, subject, body, attachments=None, is_html=True, submission=None, reply_to=None):
    """
    to_list: カンマ区切り文字列またはリスト
    attachments: (filename, filepath, mime_type) のリスト
    戻り値: (成功したか, エラーメッセージ)
    """
    to_list = _split_recipients(to_list)
    success = True
    error_msg = None

    try:
        if not to_list:
            raise ValueError("No recipients")
        if config.MAIL_BACKEND != 'smtp':
            raise NotImplementedError("Only the 'smtp' mail backend is supported.")
        msg = build_message(to_list, subject, body, attachments, is_html, reply_to)
        _smtp_send(msg, to_list)
    except Exception as e:
        success = False
        error_msg = str(e)
        logger.error("Mail send error: %s", error_msg)

    try:
        MailLog.create(
            submission=submission,
            recipient=", ".join(to_list),
            subject=strip_newlines(subject, max_length=255),
            body=body,
            status='success' if success else 'failed',
            error_message=error_msg
        )
    except Exception as e:  # ログ保存の失敗で送信処理全体を止めない
        logger.error("Failed to save mail log: %s", e)

    return success, error_msg
