"""
通知メールの件名・本文を組み立てる

送信者が入力した値はすべてHTMLエスケープしてから本文に入れます
（通知メールにリンクやタグを埋め込まれないようにするため）。
"""
import html
import string

import config

from .security import strip_newlines


class _TemplateValues(dict):
    """テンプレートに無い項目名は空文字にする"""
    def __missing__(self, key):
        return ''


class _SafeFormatter(string.Formatter):
    """{name.attr} や {name[0]} のような属性・要素アクセスを許さないフォーマッタ"""
    def get_field(self, field_name, args, kwargs):
        if '.' in field_name or '[' in field_name:
            raise ValueError('Attribute access is not allowed in templates')
        return super().get_field(field_name, args, kwargs)


_formatter = _SafeFormatter()


def _render(template, values):
    return _formatter.vformat(template, (), values)


def _escape_html(value):
    return html.escape(str(value or '')).replace('\n', '<br>\n')


def render_subject(cfg, data, prefix=''):
    values = _TemplateValues({k: strip_newlines(v, 100) for k, v in data.items()})
    values['form_name'] = cfg.name
    try:
        subject = _render(cfg.subject_template or 'New Submission: {form_name}', values)
    except (ValueError, IndexError, KeyError):
        subject = f'New Submission: {cfg.name}'
    return strip_newlines(prefix + subject, max_length=200)


def default_body(cfg, data, heading=None):
    heading = heading or f'New Submission from {cfg.name}'
    rows = ''.join(
        f'<tr><th style="text-align:left;vertical-align:top;padding:4px 8px;background:#f5f5f5;">'
        f'{html.escape(str(k))}</th><td style="padding:4px 8px;">{_escape_html(v)}</td></tr>'
        for k, v in data.items()
    )
    return (f'<h2>{html.escape(heading)}</h2>'
            f'<table style="border-collapse:collapse;" border="1" cellspacing="0">{rows}</table>')


def render_body(cfg, data, submission=None, heading=None):
    """本文テンプレートがあれば使い、無い・壊れている場合は既定の表形式にする"""
    body = None
    if cfg.body_template:
        values = _TemplateValues({k: _escape_html(v) for k, v in data.items()})
        values['form_name'] = html.escape(cfg.name)
        try:
            body = _render(cfg.body_template, values)
        except (ValueError, IndexError, KeyError):
            body = None
    if body is None:
        body = default_body(cfg, data, heading)
    if submission is not None:
        link = f'{config.BASE_URL.rstrip("/")}/submissions/{submission.id}'
        body += f'<p><a href="{html.escape(link)}">管理画面で開く / View in admin</a></p>'
    return body


DEFAULT_AUTO_REPLY_SUBJECT = '【{form_name}】お問い合わせを受け付けました'
DEFAULT_AUTO_REPLY_BODY = (
    'このメールは送信専用です。\n\n'
    '{form_name} へのお問い合わせを受け付けました。\n'
    '内容を確認のうえ、担当者よりご連絡いたします。\n\n'
    '※お心当たりのない場合は、このメールを破棄してください。\n'
)


def render_auto_reply(cfg):
    """
    送信者への自動返信の件名と本文（テキスト）を作る。

    第三者のアドレスを入力して迷惑メールを送らせる悪用を防ぐため、
    使える差し込みは {form_name} だけにしている（送信内容は本文に入れない）。
    """
    values = _TemplateValues({'form_name': cfg.name})
    try:
        subject = _render(cfg.auto_reply_subject or DEFAULT_AUTO_REPLY_SUBJECT, values)
    except (ValueError, IndexError, KeyError):
        subject = _render(DEFAULT_AUTO_REPLY_SUBJECT, values)
    try:
        body = _render(cfg.auto_reply_body or DEFAULT_AUTO_REPLY_BODY, values)
    except (ValueError, IndexError, KeyError):
        body = _render(DEFAULT_AUTO_REPLY_BODY, values)
    return strip_newlines(subject, max_length=200), body
