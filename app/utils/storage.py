"""
データ・アップロード用フォルダの準備

CGI で公開フォルダ（public_html など）の下に置いた場合でも、
DB・ログ・添付ファイルが直接ダウンロードされないよう .htaccess を置きます。
（Apache 以外のWebサーバーでは効かないため、公開フォルダの外に置くのが一番安全です）
"""
import os

HTACCESS = """# FormRelay: このフォルダはWebから直接見せない
<IfModule mod_authz_core.c>
    Require all denied
</IfModule>
<IfModule !mod_authz_core.c>
    Order allow,deny
    Deny from all
</IfModule>
"""


def ensure_private_dir(path):
    """フォルダを作り、Web からのアクセスを拒否する .htaccess と空の index.html を置く"""
    os.makedirs(path, exist_ok=True)
    try:
        htaccess = os.path.join(path, '.htaccess')
        if not os.path.exists(htaccess):
            with open(htaccess, 'w', encoding='utf-8') as f:
                f.write(HTACCESS)
        index = os.path.join(path, 'index.html')
        if not os.path.exists(index):
            open(index, 'w').close()
    except OSError:
        pass
    return path
