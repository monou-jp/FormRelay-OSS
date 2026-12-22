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


# --- 送信者への自動返信 ---------------------------------------------------
DEFAULT_AUTOREPLY_SUBJECT = 'Thank you for your submission ({form_name})'
DEFAULT_AUTOREPLY_BODY = ('Thank you for contacting us.\n'
                          'We have received the following information:\n\n'
                          '{all_fields}\n')


def format_fields_text(data):
    """送信内容を「項目名: 値」のテキストにする（自動返信の {all_fields} 用）"""
    lines = []
    for k, v in data.items():
        value = str(v or '')
        if '\n' in value:
            lines.append(f'{k}:\n  ' + value.replace('\n', '\n  '))
        else:
            lines.append(f'{k}: {value}')
    return '\n'.join(lines)


def render_autoreply(cfg, data, submission=None):
    """自動返信メールの (件名, 本文テキスト) を返す。テンプレートが壊れていれば既定の文面を使う"""
    values = _TemplateValues({k: str(v or '') for k, v in data.items()})
    values['form_name'] = cfg.name
    values['all_fields'] = format_fields_text(data)
    values['submission_id'] = str(submission.id) if submission is not None else ''

    subject_values = _TemplateValues({k: strip_newlines(v, 100) for k, v in values.items()})
    try:
        subject = _render(cfg.autoreply_subject or DEFAULT_AUTOREPLY_SUBJECT, subject_values)
    except (ValueError, IndexError, KeyError):
        subject = _render(DEFAULT_AUTOREPLY_SUBJECT, subject_values)
    try:
        body = _render(cfg.autoreply_body or DEFAULT_AUTOREPLY_BODY, values)
    except (ValueError, IndexError, KeyError):
        body = _render(DEFAULT_AUTOREPLY_BODY, values)
    return strip_newlines(subject, max_length=200), body
