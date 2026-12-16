import argparse
import getpass
import sqlite3

from .db import connection, db_path, init_db
from .security import password_hash


def main():
    parser = argparse.ArgumentParser(description="IT 资产管理系统管理命令")
    parser.add_argument("command", choices=["create-admin", "reset-password"])
    parser.add_argument("--username", default="admin")
    args = parser.parse_args()
    username = args.username.strip()
    if not username or len(username) > 64 or any(ch.isspace() for ch in username):
        parser.error("用户名长度须为 1 到 64 个字符，且不能包含空白字符")
    if args.command == "reset-password":
        if not db_path().is_file():
            parser.error("数据库文件不存在；请确认当前 Compose 项目和数据卷")
        with connection() as con:
            try:
                account = con.execute("SELECT id FROM admins WHERE username=?", (username,)).fetchone()
            except sqlite3.OperationalError:
                parser.error("数据库中没有账号表；请确认连接的是正确的数据卷")
        if account is None:
            parser.error(f"账号 {username} 不存在；请确认用户名和数据卷")
        first = getpass.getpass("设置新密码（至少 12 字符）：")
        second = getpass.getpass("再次输入新密码：")
        if first != second:
            parser.error("两次密码不一致")
        try:
            digest = password_hash(first)
        except ValueError as exc:
            parser.error(str(exc))
        with connection() as con:
            updated = con.execute("UPDATE admins SET password_hash=? WHERE id=? AND username=?",
                                  (digest, account["id"], username))
            if updated.rowcount != 1:
                parser.error("账号已变更，请重试")
            con.execute("DELETE FROM sessions WHERE admin_id=?", (account["id"],))
        print(f"账号 {username} 的密码已重置，原有会话已退出")
        return
    first = getpass.getpass("设置管理员密码（至少 12 字符）：")
    second = getpass.getpass("再次输入密码：")
    if first != second:
        parser.error("两次密码不一致")
    try:
        digest = password_hash(first)
    except ValueError as exc:
        parser.error(str(exc))
    init_db()
    try:
        with connection() as con:
            if con.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
                parser.error("已有账号；请使用系统设置管理其他账号")
            con.execute("INSERT INTO admins(username,password_hash,is_superadmin) VALUES(?,?,1)", (username, digest))
    except sqlite3.IntegrityError:
        parser.error("管理员用户名已存在；请在后台修改密码")
    print(f"管理员 {username} 已创建")


if __name__ == "__main__":
    main()
