#!/usr/bin/env python3
"""
FormRelay 管理コマンド

    python manage.py --help                 コマンド一覧
    python manage.py init                   DB の作成・更新（初回の管理者も作成）
    python manage.py create-user NAME       ユーザーを作成（--role admin で管理者）
    python manage.py reset-password NAME    パスワードを再設定（ロック解除・有効化も行う）
    python manage.py list-users             ユーザー一覧
    python manage.py test-mail TO           SMTP 設定の確認用にテストメールを送る
    python manage.py backup                 DB のバックアップを今すぐ作る
    python manage.py migrate                DB のマイグレーションだけ実行
    python manage.py cleanup-spam [--all]   既存データを今のスパム判定ルールで再チェック
    python manage.py purge ...              削除済み・スパム・古いデータを完全に削除
    python manage.py retention              保存期間（*_RETENTION_DAYS）を過ぎたデータを今すぐ削除
    python manage.py seed-demo              デモ用のフォームと送信データを投入

cron などから定期実行する例:
    0 4 * * *  cd /path/to/FormRelay && python3 manage.py purge --deleted --spam --older-than 365 --yes
"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _init(create_admin=True):
    from main import init_db
    init_db(create_admin=create_admin)


def _read_password(args, prompt='Password'):
    """--password-stdin なら標準入力の1行目、そうでなければ2回入力してもらう"""
    from app.routes.admin import MIN_PASSWORD_LENGTH
    from app.utils.auth import WEAK_PASSWORDS
    if args.password_stdin:
        password = sys.stdin.readline().rstrip('\r\n')
    else:
        password = getpass.getpass(f'{prompt}: ')
        if getpass.getpass(f'{prompt} (again): ') != password:
            sys.exit('Error: passwords do not match.')
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f'Error: password must be at least {MIN_PASSWORD_LENGTH} characters.')
    if password in WEAK_PASSWORDS:
        sys.exit('Error: this password is too common. Choose another one.')
    return password


def cmd_init(args):
    import config
    from app.models.schema import User
    _init()
    print(f'Database ready: {config.DATABASE_PATH}')
    pw_file = os.path.join(config.DATA_DIR, 'initial_admin_password.txt')
    if os.path.exists(pw_file):
        print(f'Initial admin password is in: {pw_file}')
        print('Log in as "admin", change the password, then delete that file.')
    print(f'Users: {User.select().count()}')


def cmd_create_user(args):
    from peewee import IntegrityError
    from app.models.schema import User
    from app.utils.auth import hash_password
    # 自分で管理者を作る場合は、ランダムパスワードの初期管理者 admin は作らない
    _init(create_admin=False)
    password = _read_password(args)
    try:
        User.create(username=args.username, password=hash_password(password), role=args.role,
                    email=args.email or None)
    except IntegrityError:
        sys.exit(f'Error: user "{args.username}" already exists.')
    print(f'User "{args.username}" created (role: {args.role}).')


def cmd_reset_password(args):
    from app.models.schema import User, LoginThrottle
    from app.utils.auth import hash_password
    _init()
    user = User.get_or_none(User.username == args.username)
    if user is None:
        sys.exit(f'Error: user "{args.username}" not found.')
    password = _read_password(args, 'New password')
    user.password = hash_password(password)
    user.is_active = True
    user.must_change_password = False
    user.save()
    # ログイン失敗によるロックもすべて解除する
    LoginThrottle.delete().execute()
    print(f'Password for "{user.username}" updated. The account is active and login locks were cleared.')


def cmd_list_users(args):
    from app.models.schema import User
    _init()
    print(f'{"ID":>4}  {"USERNAME":<20} {"ROLE":<6} {"ACTIVE":<6} CREATED')
    for u in User.select().order_by(User.id):
        print(f'{u.id:>4}  {u.username:<20} {u.role:<6} {"yes" if u.is_active else "no":<6} '
              f'{u.created_at:%Y-%m-%d}')


def cmd_test_mail(args):
    import config
    from app.utils.email import send_email
    _init()
    print(f'SMTP: {config.SMTP_SERVER}:{config.SMTP_PORT} '
          f'(TLS={config.SMTP_USE_TLS}, SSL={config.SMTP_USE_SSL}, user={config.SMTP_USER or "-"})')
    ok, error = send_email(
        to_list=[args.to],
        subject='[FormRelay] Test email',
        body='This is a test email from FormRelay.\nIf you can read this, the SMTP settings work.\n',
        is_html=False,
    )
    if ok:
        print(f'Sent to {args.to}.')
    else:
        sys.exit(f'Failed: {error}')


def cmd_backup(args):
    import config
    from app.utils.backup import backup_db
    _init()
    if backup_db(force=True):
        print(f'Backup created in {os.path.join(config.DATA_DIR, "backups")}')
    else:
        sys.exit('Backup failed. See the log for details.')


def cmd_migrate(args):
    from app.migrations import run_migrations
    from app.models.base import db
    from app.models.schema import ALL_MODELS
    db.connect(reuse_if_open=True)
    db.create_tables(ALL_MODELS, safe=True)
    added = run_migrations()
    print('Added columns: ' + (', '.join(added) if added else '(none)'))


def cmd_cleanup_spam(args):
    from app.maintenance import cleanup_spam
    _init()
    cleanup_spam(target_all=args.all)


def cmd_purge(args):
    from app.maintenance import purge_submissions
    if not (args.deleted or args.spam or args.older_than is not None):
        sys.exit('Error: specify at least one of --deleted, --spam, --older-than DAYS.')
    _init()
    count = purge_submissions(args.deleted, args.spam, args.older_than, dry_run=True)
    print(f'{count} submission(s) match.')
    if count == 0 or args.dry_run:
        return
    if not args.yes:
        answer = input('Delete them permanently, including attachments? [y/N] ')
        if answer.strip().lower() not in ('y', 'yes'):
            print('Cancelled.')
            return
    from app.utils.backup import backup_db
    backup_db(force=True)
    deleted = purge_submissions(args.deleted, args.spam, args.older_than)
    print(f'Deleted {deleted} submission(s). A backup was taken before deleting.')


def cmd_retention(args):
    import config
    from app.maintenance import apply_retention
    _init()
    print(f'Trash: {config.TRASH_RETENTION_DAYS or "keep"} days, spam: {config.SPAM_RETENTION_DAYS or "keep"} days, '
          f'all: {config.RETENTION_DAYS or "keep"} days')
    result = apply_retention()
    print(f'Deleted: trash {result["trash"]}, spam {result["spam"]}, expired {result["all"]}')


def cmd_seed_demo(args):
    from app.demo import seed_demo
    _init()
    seed_demo()


def build_parser():
    from app import __version__
    parser = argparse.ArgumentParser(prog='manage.py', description='FormRelay management commands')
    parser.add_argument('--version', action='version', version=f'FormRelay {__version__}')
    sub = parser.add_subparsers(dest='command', metavar='COMMAND')
    sub.required = True

    p = sub.add_parser('init', help='create / upgrade the database')
    p.set_defaults(func=cmd_init)

    p = sub.add_parser('create-user', help='create a user')
    p.add_argument('username')
    p.add_argument('--role', choices=('admin', 'user'), default='user')
    p.add_argument('--email')
    p.add_argument('--password-stdin', action='store_true', help='read the password from stdin')
    p.set_defaults(func=cmd_create_user)

    p = sub.add_parser('reset-password', help='set a new password (also re-activates and unlocks)')
    p.add_argument('username')
    p.add_argument('--password-stdin', action='store_true', help='read the password from stdin')
    p.set_defaults(func=cmd_reset_password)

    p = sub.add_parser('list-users', help='list users')
    p.set_defaults(func=cmd_list_users)

    p = sub.add_parser('test-mail', help='send a test email using the SMTP settings')
    p.add_argument('to')
    p.set_defaults(func=cmd_test_mail)

    p = sub.add_parser('backup', help='back up the database now')
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser('migrate', help='run database migrations')
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser('cleanup-spam', help='re-check stored submissions with the current spam rules')
    p.add_argument('--all', action='store_true', help='check all forms, not only "Require Japanese" forms')
    p.set_defaults(func=cmd_cleanup_spam)

    p = sub.add_parser('purge', help='permanently delete submissions and their attachments',
                       description='Permanently delete submissions that match ANY of the given conditions '
                                   '(OR). A database backup is taken first.')
    p.add_argument('--deleted', action='store_true', help='submissions deleted in the admin screen')
    p.add_argument('--spam', action='store_true', help='submissions marked as spam')
    p.add_argument('--older-than', type=int, metavar='DAYS', help='submissions older than DAYS days')
    p.add_argument('--dry-run', action='store_true', help='only count')
    p.add_argument('--yes', '-y', action='store_true', help='do not ask for confirmation')
    p.set_defaults(func=cmd_purge)

    p = sub.add_parser('retention', help='delete data older than the *_RETENTION_DAYS settings now')
    p.set_defaults(func=cmd_retention)

    p = sub.add_parser('seed-demo', help='insert demo forms and submissions')
    p.set_defaults(func=cmd_seed_demo)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == '__main__':
    main()
