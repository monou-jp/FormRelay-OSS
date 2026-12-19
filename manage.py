#!/usr/bin/env python3
"""
FormRelay 管理コマンド

使い方:
  python manage.py init                       DB作成・更新と初期管理者の作成
  python manage.py create-user NAME [--admin] ユーザーを追加（パスワードは対話入力）
  python manage.py reset-password NAME        パスワードを再設定（対話入力）してロックを解除
  python manage.py unlock                     ログイン失敗によるロックをすべて解除
  python manage.py test-mail ADDRESS          SMTP 設定の確認用にテストメールを送る
  python manage.py cleanup-spam [--all]       既存データをスパム判定し直す
  python manage.py purge [--days N]           保存期間を過ぎたデータを削除（--days で全データの日数指定）
  python manage.py backup                     DB のバックアップを今すぐ作る
  python manage.py version                    バージョンを表示
"""
import getpass
import sys


def _read_password():
    while True:
        pw = getpass.getpass('New password (8+ chars): ')
        if len(pw) < 8:
            print('Password must be at least 8 characters.')
            continue
        if pw != getpass.getpass('Repeat password: '):
            print('Passwords do not match.')
            continue
        return pw


def cmd_init(args):
    from main import init_db
    init_db()
    print('Database is ready.')


def cmd_create_user(args):
    from app.models.schema import User
    from app.utils.auth import hash_password
    if not args:
        print('Usage: manage.py create-user NAME [--admin]')
        return 1
    name = args[0]
    if User.get_or_none(User.username == name):
        print('User already exists: %s' % name)
        return 1
    role = 'admin' if '--admin' in args else 'user'
    User.create(username=name, password=hash_password(_read_password()), role=role)
    print('Created %s user: %s' % (role, name))


def cmd_reset_password(args):
    from app.models.schema import User, LoginThrottle
    from app.utils.auth import hash_password
    if not args:
        print('Usage: manage.py reset-password NAME')
        return 1
    user = User.get_or_none(User.username == args[0])
    if user is None:
        print('User not found: %s' % args[0])
        return 1
    user.password = hash_password(_read_password())
    user.must_change_password = False
    user.is_active = True
    user.save()
    LoginThrottle.delete().execute()
    print('Password updated: %s' % user.username)


def cmd_unlock(args):
    from app.models.schema import LoginThrottle
    n = LoginThrottle.delete().execute()
    print('Cleared %d lock record(s).' % n)


def cmd_test_mail(args):
    import config
    from app.utils.email import send_email
    if not args:
        print('Usage: manage.py test-mail ADDRESS')
        return 1
    ok, err = send_email(args[0], 'FormRelay test mail',
                         'This is a test mail from FormRelay.\n'
                         'SMTP: %s:%s\n' % (config.SMTP_SERVER, config.SMTP_PORT), is_html=False)
    if ok:
        print('Sent. Check the inbox of %s.' % args[0])
        return 0
    print('Failed: %s' % err)
    return 1


def cmd_cleanup_spam(args):
    from app.utils.spam_cleanup import cleanup_spam
    cleanup_spam(target_all='--all' in args)


def cmd_purge(args):
    from app.utils.backup import run_maintenance, cleanup_old_submissions
    if '--days' in args:
        try:
            days = int(args[args.index('--days') + 1])
        except (IndexError, ValueError):
            print('Usage: manage.py purge --days N')
            return 1
        if days < 1:
            print('N must be 1 or more.')
            return 1
        answer = input('Delete ALL submissions older than %d days? [y/N] ' % days)
        if answer.strip().lower() != 'y':
            print('Cancelled.')
            return 1
        print('Deleted %d submission(s).' % cleanup_old_submissions(days))
        return 0
    result = run_maintenance(force=True)
    print('Deleted: trash=%(trash)s, spam=%(spam)s, retention=%(retention)s' % result)


def cmd_backup(args):
    from app.utils.backup import backup_db
    print('Backup created.' if backup_db(force=True) else 'Backup failed. See data/app.log.')


def cmd_version(args):
    from main import __version__
    print('FormRelay %s' % __version__)


COMMANDS = {
    'init': cmd_init,
    'create-user': cmd_create_user,
    'reset-password': cmd_reset_password,
    'unlock': cmd_unlock,
    'test-mail': cmd_test_mail,
    'cleanup-spam': cmd_cleanup_spam,
    'purge': cmd_purge,
    'backup': cmd_backup,
    'version': cmd_version,
}


def main(argv):
    if len(argv) < 2 or argv[1] not in COMMANDS:
        print(__doc__)
        return 1
    if argv[1] != 'init':
        from main import init_db
        init_db()
    return COMMANDS[argv[1]](argv[2:]) or 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
