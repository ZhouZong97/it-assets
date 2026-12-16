import csv
import io
import os
import re
import secrets
import tempfile

from fastapi.testclient import TestClient

from app.db import connection
from app.main import app
from app.security import password_hash


def csrf(html):
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def run():
    with tempfile.TemporaryDirectory() as temp:
        first_password = secrets.token_urlsafe(24)
        next_password = secrets.token_urlsafe(24)
        operator_password = secrets.token_urlsafe(24)
        operator_next_password = secrets.token_urlsafe(24)
        os.environ["ASSET_DB_PATH"] = temp + "/assets.db"
        with TestClient(app) as client:
            assert "管理员登录" in client.get("/").text
            with connection() as con:
                con.execute("INSERT INTO admins(username,password_hash,is_superadmin) VALUES(?,?,1)", ("admin", password_hash(first_password)))
            assert client.post("/login", data={"username": "admin", "password": "wrong"}).status_code == 401
            assert client.post("/login", data={"username": "admin", "password": first_password}).status_code == 200
            token = csrf(client.get("/assets/new").text)

            assert "城市已添加" in client.post("/settings/cities", data={"csrf_token": token, "city": "深圳"}).text
            payload = {"csrf_token": token, "asset_no": "IT-001", "sn": "SN001", "category": "笔记本电脑", "model": "ThinkPad", "region": "深圳", "assignee": "", "issued_at": "", "purchase_date": "2026-01-01", "purchase_price": "5000.00", "supplier": "供应商", "status": "空闲", "notes": ""}
            assert "资产已添加" in client.post("/assets/new", data=payload).text
            assert "该城市已有资产" in client.post("/settings/cities/delete", data={"csrf_token": token, "city": "深圳"}).text
            assert client.post("/assets/new", data={**payload, "asset_no": "BAD", "csrf_token": "invalid"}).status_code == 403
            index = client.get("/").text
            assert 'href="/import"' not in index and 'href="/settings"' in index
            assert "/static/controls.js" in index and "/static/controls.css" in index
            assert client.get("/static/controls.js").status_code == 200
            assert client.get("/static/controls.css").status_code == 200
            assert all(value in index for value in ("领用时间", "采购时间", "备注", "设备类型", "page_size", "asset-action-dialog"))
            assert index.count('class="ui-date-range"') == 2
            assert all(value in index for value in ('name="purchase_from"', 'name="purchase_to"', 'name="issued_from"', 'name="issued_to"'))
            assert all(value in index for value in ("采购价格", "供应商", "¥ 5000.00", "/assets/1/history"))
            assert "data-autosubmit" in index and "data-autosubmit-text" in index
            assert "action-checkout-region" not in index
            action = {"csrf_token": token, "action": "领用", "return_to": "list", "region": "深圳", "assignee": "", "issued_at": "2026-03-02", "notes": "已检查"}
            assert "修改已保存" in client.post("/assets/1/action", data={**action, "action": "修改", "status": "维修中"}).text
            assert "修改已保存" in client.post("/assets/1/action", data={**action, "action": "修改", "status": "已报废"}).text
            assert "修改已保存" in client.post("/assets/1/action", data={**action, "action": "修改", "status": "空闲"}).text
            assert "领用时必须填写人名" in client.post("/assets/1/action", data=action).text
            assert "领用已保存" in client.post("/assets/1/action", data={**action, "assignee": "张三"}).text
            assert "转交" in client.get("/assets/1").text
            assert "转交已保存" in client.post("/assets/1/action", data={**action, "action": "转交", "assignee": "王五"}).text
            assert "IT-001" in client.get("/?region=深圳&category=笔记本电脑&purchase_from=2026-01-01&purchase_to=2026-01-01&issued_from=2026-03-02&issued_to=2026-03-02&page_size=50").text
            assert "IT-001" not in client.get("/?issued_from=2026-03-03").text
            assert "IT-001" not in client.get("/?q=%25").text

            edited = client.post("/assets/1/edit", data={**payload, "assignee": "王五", "status": "维修中", "notes": "送修"})
            assert "资产已更新" in edited.text
            assert "修改" in client.get("/").text
            changed = {**action, "action": "修改", "status": "领用", "assignee": "李四", "notes": "维修完成"}
            assert "修改已保存" in client.post("/assets/1/action", data=changed).text
            returned = {**action, "action": "归还", "assignee": "李四", "notes": "已归还"}
            assert "归还已保存" in client.post("/assets/1/action", data=returned).text
            with connection() as con:
                assert con.execute("SELECT issued_at FROM assets WHERE id=1").fetchone()[0] is None
            assert all(value in client.get("/assets/1").text for value in ("领用", "转交", "归还", "张三", "王五", "李四", "2026-03-02"))
            history = client.get("/assets/1/history").text
            assert all(value in history for value in ("操作时间", "操作人", "领用人", "备注", "张三", "王五", "李四", "维修完成", "admin", "状态修改", "建档"))
            chart = client.get("/statistics?region=深圳&category=笔记本电脑&purchase_from=2026-01-01&purchase_to=2026-01-01").text
            assert all(value in chart for value in ("统计图表", "资产状态", "城市分布", "设备类型", "采购金额", "5,000.00", "深圳"))
            assert chart.count('class="ui-date-range"') == 2
            assert "筛选后资产</span><strong>0</strong>" in client.get("/statistics?region=北京&category=笔记本电脑").text

            export = client.get("/export.csv")
            rows = list(csv.DictReader(io.StringIO(export.text.lstrip("\ufeff"))))
            assert rows[0]["资产编号"] == "IT-001"
            assert "领用时间" in rows[0] and "城市" in rows[0]
            assert "领用地区" not in rows[0]
            rows[0].update({"资产编号": "IT-002", "SN": "SN002", "状态": "领用", "使用人": "", "城市": "杭州", "供应商": "另一供应商"})
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
            import_page = client.get("/settings/import").text
            assert all(item in import_page for item in ('aria-current="page"', 'id="csv-dropzone"', 'name="file"', '/static/upload.js'))
            assert client.get("/import", follow_redirects=False).headers["location"] == "/settings/import"
            imported = client.post("/settings/import", data={"csrf_token": token}, files={"file": ("assets.csv", out.getvalue().encode(), "text/csv")})
            assert "成功新增 <strong>1</strong>" in imported.text
            assert "杭州" in client.get("/settings").text
            assert "已存在" in client.post("/import", data={"csrf_token": token}, files={"file": ("assets.csv", out.getvalue().encode(), "text/csv")}).text
            with connection() as con:
                assert con.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 2
                assert con.execute("SELECT status,assignee FROM assets WHERE asset_no='IT-002'").fetchone()[:] == ("领用", "")
                assert con.execute("SELECT COUNT(*) FROM asset_events WHERE asset_id=1").fetchone()[0] == 9
                try:
                    con.execute("DELETE FROM asset_events WHERE asset_id=1")
                    raise AssertionError("history should be immutable")
                except Exception as exc:
                    assert "asset history is immutable" in str(exc)
            first_supplier = client.get("/", params={"supplier": "供应商"}).text
            assert "IT-001" in first_supplier and "IT-002" not in first_supplier
            other_supplier = client.get("/", params={"supplier": "另一供应商"}).text
            assert "IT-002" in other_supplier and "IT-001" not in other_supplier
            both_suppliers = client.get("/", params=[("supplier", "供应商"), ("supplier", "另一供应商")]).text
            assert "IT-001" in both_suppliers and "IT-002" in both_suppliers and "已选 2 家" in both_suppliers
            assert 'id="supplier-toggle"' in both_suppliers and 'id="supplier-options" hidden' in both_suppliers
            assert 'type="checkbox" name="supplier"' in both_suppliers
            assert 'name="supplier" value="供应商"' in both_suppliers and 'name="supplier" value="另一供应商"' in both_suppliers
            combined = client.get("/", params=[("region", "深圳"), ("supplier", "供应商"), ("supplier", "另一供应商")]).text
            assert "IT-001" in combined and "IT-002" not in combined
            assert "账号已创建" in client.post("/settings/accounts", data={"csrf_token": token, "username": "operator", "password": operator_password, "confirm_password": operator_password}).text
            with TestClient(app) as operator:
                assert operator.post("/login", data={"username": "operator", "password": operator_password}).status_code == 200
                operator_settings = operator.get("/settings").text
                assert "修改自己的密码" in operator_settings
                assert "账号管理" not in operator_settings and "城市管理" not in operator_settings
                operator_token = csrf(operator_settings)
                assert 'href="/settings/import"' in operator_settings
                assert operator.get("/settings/import").status_code == 200
                assert operator.post("/settings/import", data={"csrf_token": operator_token}, files={"file": ("invalid.txt", b"invalid", "text/plain")}).status_code == 400
                assert operator.post("/settings/cities", data={"csrf_token": operator_token, "city": "成都"}).status_code == 403
                assert operator.post("/settings/accounts", data={"csrf_token": operator_token, "username": "bad", "password": operator_password, "confirm_password": operator_password}).status_code == 403
                assert operator.post("/settings/accounts/2/toggle", data={"csrf_token": operator_token}).status_code == 403
                assert "领用已保存" in operator.post("/assets/1/action", data={**action, "csrf_token": operator_token, "assignee": "赵六"}).text
                assert "管理员登录" in operator.post("/settings/password", data={"csrf_token": operator_token, "old_password": operator_password, "new_password": operator_next_password, "confirm_password": operator_next_password}).text
                assert operator.post("/login", data={"username": "operator", "password": operator_next_password}).status_code == 200
                assert "账号已停用" in client.post("/settings/accounts/2/toggle", data={"csrf_token": token}).text
                assert "管理员登录" in operator.get("/").text
                assert operator.post("/login", data={"username": "operator", "password": operator_next_password}).status_code == 401
                assert "账号已启用" in client.post("/settings/accounts/2/toggle", data={"csrf_token": token}).text
                assert "账号密码已重置" in client.post("/settings/accounts/2/password", data={"csrf_token": token, "password": operator_password, "confirm_password": operator_password}).text
                assert operator.post("/login", data={"username": "operator", "password": operator_password}).status_code == 200
            changed_password = client.post("/settings/password", data={"csrf_token": token, "old_password": first_password, "new_password": next_password, "confirm_password": next_password})
            assert "管理员登录" in changed_password.text
            assert "管理员登录" in client.get("/").text
            assert client.post("/login", data={"username": "admin", "password": next_password}).status_code == 200
            home_resp = client.get("/")
            assert home_resp.headers.get("x-content-type-options") == "nosniff"
            assert home_resp.headers.get("x-frame-options") == "DENY"
            assert home_resp.headers.get("cache-control") == "no-store"
            clamped = client.get("/?page_no=999")
            assert clamped.status_code == 200 and "IT-001" in clamped.text and "1 / 1" in clamped.text
            token = csrf(client.get("/settings").text)
            assert "城市" in client.post("/settings/cities/delete", data={"csrf_token": token, "city": "x" * 101}).text
            assert "字段内容不能超过" in client.post("/assets/1/action", data={**action, "csrf_token": token, "action": "x" * 21}).text
            with connection() as con:
                con.execute("INSERT INTO sessions(token_hash,admin_id,csrf_token,expires_at) VALUES('expired-tok',1,'c','2000-01-01T00:00:00+00:00')")
            client.post("/logout", data={"csrf_token": token})
            for _ in range(5):
                assert client.post("/login", data={"username": "admin", "password": "wrong-password"}).status_code == 401
            assert client.post("/login", data={"username": "admin", "password": next_password}).status_code == 429
    print("smoke test passed")


if __name__ == "__main__":
    run()
