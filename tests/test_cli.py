import os
import secrets
import sys
import tempfile
from unittest.mock import patch

from app.cli import main
from app.db import connection, init_db
from app.security import password_hash, verify_password


def run():
    with tempfile.TemporaryDirectory() as temp:
        with patch.dict(os.environ, {"ASSET_DB_PATH": temp + "/assets.db", "ASSET_DEFAULT_CITIES": "北京,上海"}):
            init_db()
            old_password = secrets.token_urlsafe(24)
            new_password = secrets.token_urlsafe(24)
            with connection() as con:
                con.execute("INSERT INTO admins(username,password_hash,is_superadmin) VALUES(?,?,1)",
                            ("admin", password_hash(old_password)))
                con.execute("INSERT INTO sessions(token_hash,admin_id,csrf_token,expires_at) VALUES(?,?,?,?)",
                            ("test-session", 1, "test-csrf", "2099-01-01"))
                con.execute("INSERT INTO cities(name) VALUES(?)", ("测试城市",))
            with patch.object(sys, "argv", ["app.cli", "reset-password", "--username", "admin"]), \
                 patch("getpass.getpass", side_effect=[new_password, new_password]):
                main()
            with connection() as con:
                stored = con.execute("SELECT password_hash FROM admins WHERE username='admin'").fetchone()[0]
                assert verify_password(new_password, stored)
                assert not verify_password(old_password, stored)
                assert con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
                assert con.execute("SELECT COUNT(*) FROM cities WHERE name='测试城市'").fetchone()[0] == 1
            with patch.object(sys, "argv", ["app.cli", "create-admin", "--username", "bad user"]):
                try:
                    main()
                    raise AssertionError("whitespace username should be rejected")
                except SystemExit as exc:
                    assert exc.code != 0


if __name__ == "__main__":
    run()
    print("CLI reset test passed")
