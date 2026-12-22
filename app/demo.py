"""
デモ用のサンプルデータを投入する（python manage.py seed-demo）

動作確認用です。本番のデータベースには使わないでください。
何度実行しても同じデータが重複して作られることはありません。
"""
import datetime
import json
import random

from .models.schema import User, FormConfig, Submission, MailLog, StatusHistory

DEMO_FORMS = [
    {
        'form_id': 'contact-form',
        'name': 'ウェブサイトお問い合わせ',
        'notify_email': 'sales@example.com, support@example.com',
        'subject_template': '【お問い合わせ】{form_name} - {company_name}',
        'allowed_domains': '*',
        'require_japanese': False,
        'validation_rules': json.dumps({'required': ['name', 'email', 'message'], 'email': ['email']}),
        'autoreply_enabled': True,
        'autoreply_subject': 'お問い合わせありがとうございます',
        'autoreply_body': ('{name} 様\n\nお問い合わせありがとうございます。\n'
                           '以下の内容で受け付けました。担当者よりご連絡いたします。\n\n'
                           '{all_fields}\n\n-- \nFormRelay Demo'),
    },
    {
        'form_id': 'recruit-form',
        'name': '採用応募フォーム',
        'notify_email': 'hr@example.com',
        'subject_template': '【採用応募】{form_name} - {name}様',
        'allowed_domains': 'recruit.example.com',
    },
    {
        'form_id': 'download-form',
        'name': 'ホワイトペーパー資料請求',
        'notify_email': 'marketing@example.com',
        'subject_template': '【資料請求】{form_name} - {email}',
        'allowed_domains': '*',
    },
]

DEMO_SUBMISSIONS = {
    'contact-form': [
        {'name': '田中 太郎', 'company_name': '株式会社サンプル', 'email': 'tanaka@example.jp',
         'message': '製品の導入を検討しています。\n\n見積もりをお願いします。'},
        {'name': '佐藤 花子', 'company_name': 'Sample Inc.', 'email': 'sato@example.com',
         'message': 'APIの仕様について詳しく教えてください。'},
        {'name': '鈴木 一郎', 'company_name': 'テスト株式会社', 'email': 'suzuki@test.co.jp',
         'message': 'デモ環境の貸し出しは可能でしょうか？'},
    ],
    'recruit-form': [
        {'name': '山田 健一', 'email': 'yamada.ken@example.net', 'position': 'Backend Engineer',
         'experience': '5 years', 'github': 'https://github.com/example'},
        {'name': '伊藤 美咲', 'email': 'misaki.ito@example.org', 'position': 'Product Designer',
         'experience': '3 years', 'portfolio': 'https://example.org/portfolio'},
    ],
    'download-form': [
        {'email': 'lead1@example.biz', 'company': 'Enterprise Ltd.', 'industry': 'Manufacturing'},
        {'email': 'lead2@example.co.jp', 'company': 'IT Solution Co.', 'industry': 'Technology'},
        {'email': 'lead3@example.com', 'company': 'Global Trade', 'industry': 'Finance'},
    ],
}

_IPS = ['192.0.2.10', '203.0.113.5', '198.51.100.22', '127.0.0.1']
_USER_AGENTS = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0 Safari/537.36',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 17_3_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148',
]


def seed_demo(out=print):
    """デモ用のフォームと送信データを作る。作成した送信データの件数を返す"""
    admin_user = User.select().where(User.role == 'admin').order_by(User.id).first()

    forms = []
    for f_data in DEMO_FORMS:
        form, created = FormConfig.get_or_create(form_id=f_data['form_id'], defaults=f_data)
        forms.append(form)
        out(f"Form {'created' if created else 'already exists'}: {form.form_id} ({form.name})")

    rnd = random.Random(42)
    now = datetime.datetime.now()
    created_count = 0
    for form in forms:
        for data in DEMO_SUBMISSIONS.get(form.form_id, []):
            data_json = json.dumps(data, ensure_ascii=False)
            if Submission.select().where((Submission.form == form) & (Submission.data == data_json)).exists():
                continue

            status = rnd.choice(['new', 'in_progress', 'completed'])
            created_at = now - datetime.timedelta(days=rnd.randint(0, 6), hours=rnd.randint(0, 23))
            sub = Submission.create(form=form, data=data_json, status=status,
                                    ip_address=rnd.choice(_IPS), user_agent=rnd.choice(_USER_AGENTS),
                                    created_at=created_at)
            created_count += 1

            if status != 'new':
                StatusHistory.create(submission=sub, old_status='new', new_status='in_progress',
                                     note='受付確認', created_by=admin_user,
                                     created_at=created_at + datetime.timedelta(minutes=30))
            if status == 'completed':
                StatusHistory.create(submission=sub, old_status='in_progress', new_status='completed',
                                     note='対応完了しました。', created_by=admin_user,
                                     created_at=created_at + datetime.timedelta(hours=5))

            MailLog.create(submission=sub, recipient=form.notify_email.split(',')[0].strip(),
                           subject=f'[Demo] {form.name}', body='(demo data)', status='success',
                           sent_at=created_at + datetime.timedelta(seconds=5))

    out(f"Demo submissions created: {created_count}")
    return created_count
