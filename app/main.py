import csv
import io
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .db import connection, init_db
from .security import COOKIE_NAME, current_admin, new_session, password_hash, require_csrf, verify_password


BASE = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE / "templates"))
def page_query(pairs, page_no):
    return urlencode([(key, value) for key, value in pairs if key != "page_no"] + [("page_no", page_no)])


templates.env.filters["page_query"] = page_query
STATUSES = ("空闲", "领用", "维修中", "已报废")
CSV_FIELDS = ("资产编号", "SN", "类型", "型号", "城市", "使用人", "领用时间", "采购日期", "采购价格", "供应商", "状态", "备注")
FIELD_KEYS = ("asset_no", "sn", "category", "model", "region", "assignee", "checkout_region", "issued_at", "purchase_date", "purchase_price", "supplier", "status", "notes")
CSV_KEYS = tuple(key for key in FIELD_KEYS if key != "checkout_region")
CSV_REQUIRED = ("资产编号", "SN", "类型", "型号", "使用人", "采购日期", "采购价格", "供应商", "状态", "备注")


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="IT 资产管理系统", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

_LOGIN_LOCK = threading.Lock()
_LOGIN_FAILURES: dict[str, list[float]] = {}
_LOGIN_WINDOW = 60
_LOGIN_MAX_FAILURES = 5


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if not request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def page(request, name, admin=None, status_code=200, **context):
    with connection() as con:
        cities = [row[0] for row in con.execute("SELECT name FROM cities ORDER BY name")]
    return templates.TemplateResponse(request, name, {"admin": admin, "cities": cities, "statuses": STATUSES, **context}, status_code=status_code)


def go(path):
    return RedirectResponse(path, status_code=303)


def auth_or_redirect(request):
    admin = current_admin(request)
    return admin if admin else go("/login")


def require_superadmin(admin):
    if not admin["is_superadmin"]:
        raise HTTPException(status_code=403, detail="仅管理员可管理系统设置")


def clean(value, limit=500):
    value = str(value or "").strip()
    if len(value) > limit:
        raise ValueError(f"字段内容不能超过 {limit} 字符")
    return value


def parse_day(value, label):
    if value:
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            raise ValueError(f"{label}须为 YYYY-MM-DD") from None
    return None


def asset_values(data, from_csv=False):
    values = {key: clean(data.get(key), 4000 if key == "notes" else 200) for key in FIELD_KEYS}
    values["checkout_region"] = ""
    if not values["asset_no"] or not values["category"]:
        raise ValueError("资产编号和类型不能为空")
    if from_csv:
        values["status"] = {"库存中": "空闲", "使用中": "领用"}.get(values["status"], values["status"])
    if values["status"] not in STATUSES or not values["region"]:
        raise ValueError("城市或状态无效")
    if not from_csv:
        with connection() as con:
            if not con.execute("SELECT 1 FROM cities WHERE name=?", (values["region"],)).fetchone():
                raise ValueError("请选择系统设置中已添加的城市")
        if values["status"] == "领用" and not values["assignee"]:
            raise ValueError("领用时必须填写人名")
        if values["status"] == "空闲" and values["assignee"]:
            raise ValueError("空闲资产不能填写使用人")
    values["purchase_date"] = parse_day(values["purchase_date"], "采购日期")
    values["issued_at"] = parse_day(values["issued_at"], "领用时间")
    if values["purchase_price"]:
        try:
            price = Decimal(values["purchase_price"])
            if not price.is_finite() or price < 0 or price.as_tuple().exponent < -2:
                raise ValueError()
            values["purchase_price"] = str(price)
        except (InvalidOperation, ValueError):
            raise ValueError("采购价格须为非负数字，最多两位小数") from None
    values["sn"] = values["sn"] or None
    values["purchase_price"] = values["purchase_price"] or None
    return values


def insert_asset(con, values, admin):
    keys = tuple(values)
    cursor = con.execute(f"INSERT INTO assets({','.join(keys)}) VALUES({','.join('?' for _ in keys)})", tuple(values.values()))
    record_event(con, cursor.lastrowid, "建档", admin, to_assignee=values["assignee"], note=values["notes"], city=values["region"], issued_at=values["issued_at"])
    if values["assignee"]:
        record_event(con, cursor.lastrowid, "初始领用", admin, to_assignee=values["assignee"], note="建档时的使用人", city=values["region"], issued_at=values["issued_at"])
    return cursor.lastrowid


def record_event(con, asset_id, event_type, admin, from_assignee="", to_assignee="", note="", city="", issued_at=None):
    con.execute("""INSERT INTO asset_events(asset_id,event_type,from_assignee,to_assignee,note,admin_id,admin_name,city,issued_at)
        VALUES(?,?,?,?,?,?,?,?,?)""", (asset_id, event_type, from_assignee, to_assignee, note, admin["id"], admin["username"], city, issued_at))


def db_error(exc):
    message = str(exc)
    if "assets.asset_no" in message:
        return "资产编号已存在"
    if "assets.sn" in message:
        return "SN 已存在"
    return "保存失败，请检查输入内容"


def asset_filter_clause(q="", region="", category="", purchase_from="", purchase_to="", issued_from="", issued_to="", status="", suppliers=()):
    where, params = [], []
    if q:
        where.append("(asset_no LIKE ? ESCAPE '\\' OR sn LIKE ? ESCAPE '\\' OR assignee LIKE ? ESCAPE '\\')")
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        params += [pattern] * 3
    for field, value in (("region", region), ("category", category), ("status", status)):
        if value:
            where.append(f"{field} = ?")
            params.append(value)
    if suppliers:
        where.append("supplier IN (" + ",".join("?" for _ in suppliers) + ")")
        params.extend(suppliers)
    for field, operator, raw in (("purchase_date", ">=", purchase_from), ("purchase_date", "<=", purchase_to), ("issued_at", ">=", issued_from), ("issued_at", "<=", issued_to)):
        if raw:
            try:
                day = parse_day(raw, "筛选日期")
            except ValueError:
                raise HTTPException(400, "筛选日期格式无效") from None
            where.append(f"{field} {operator} ?")
            params.append(day)
    return (" WHERE " + " AND ".join(where) if where else ""), params


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def home(request: Request, q: str = "", region: str = "", category: str = "", purchase_from: str = "", purchase_to: str = "", issued_from: str = "", issued_to: str = "", page_size: int = 20, page_no: int = 1, msg: str = "", error: str = ""):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    q = q.strip()[:200]
    region = region.strip()[:200]
    category = category.strip()[:200]
    selected_suppliers = list(dict.fromkeys(value.strip()[:200] for value in request.query_params.getlist("supplier") if value.strip()))[:100]
    page_size = page_size if page_size in (20, 50, 100) else 20
    page_no = max(1, page_no)
    clause, params = asset_filter_clause(q, region, category, purchase_from, purchase_to, issued_from, issued_to, suppliers=selected_suppliers)
    with connection() as con:
        total = con.execute("SELECT COUNT(*) FROM assets" + clause, params).fetchone()[0]
        pages = max(1, (total + page_size - 1) // page_size)
        page_no = min(page_no, pages)
        assets = con.execute("SELECT * FROM assets" + clause + " ORDER BY id DESC LIMIT ? OFFSET ?", params + [page_size, (page_no - 1) * page_size]).fetchall()
        stats = dict(con.execute("SELECT status, COUNT(*) FROM assets GROUP BY status").fetchall())
        categories = [row[0] for row in con.execute("SELECT DISTINCT category FROM assets ORDER BY category")]
        suppliers = [row[0] for row in con.execute("SELECT DISTINCT supplier FROM assets WHERE supplier <> '' ORDER BY supplier")]
    return page(request, "index.html", admin, assets=assets, total=total, stats=stats, q=q, region=region, category=category, categories=categories, suppliers=suppliers, selected_suppliers=selected_suppliers, purchase_from=purchase_from, purchase_to=purchase_to, issued_from=issued_from, issued_to=issued_to, page_size=page_size, page_no=page_no, pages=pages, msg=msg, error=error)


@app.get("/statistics", response_class=HTMLResponse)
def statistics(request: Request, q: str = "", region: str = "", category: str = "", status: str = "", purchase_from: str = "", purchase_to: str = "", issued_from: str = "", issued_to: str = ""):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    q, region, category = q.strip()[:200], region.strip()[:200], category.strip()[:200]
    status = status if status in STATUSES else ""
    clause, params = asset_filter_clause(q, region, category, purchase_from, purchase_to, issued_from, issued_to, status)
    with connection() as con:
        total = con.execute("SELECT COUNT(*) FROM assets" + clause, params).fetchone()[0]
        status_counts = dict(con.execute("SELECT status,COUNT(*) FROM assets" + clause + " GROUP BY status", params).fetchall())
        city_counts = [(row[0], row[1]) for row in con.execute("SELECT region,COUNT(*) n FROM assets" + clause + " GROUP BY region ORDER BY n DESC, region", params)]
        type_counts = [(row[0], row[1]) for row in con.execute("SELECT category,COUNT(*) n FROM assets" + clause + " GROUP BY category ORDER BY n DESC, category", params)]
        price_rows = con.execute("SELECT region,purchase_price FROM assets" + clause, params).fetchall()
        categories = [row[0] for row in con.execute("SELECT DISTINCT category FROM assets ORDER BY category")]
    spend = {}
    for row in price_rows:
        if row["purchase_price"]:
            spend[row["region"]] = spend.get(row["region"], Decimal("0")) + Decimal(row["purchase_price"])
    total_spend = sum(spend.values(), Decimal("0"))
    palette = ("#4f7be8", "#33a76c", "#efa94a", "#8792a5")
    status_chart = [{"label": label, "count": status_counts.get(label, 0), "percent": round(status_counts.get(label, 0) * 100 / total, 1) if total else 0, "color": palette[i]} for i, label in enumerate(STATUSES)]
    start, slices = 0.0, []
    for item in status_chart:
        end = start + (item["count"] / total * 360 if total else 0)
        if end > start:
            slices.append(f"{item['color']} {start:.3f}deg {end:.3f}deg")
        start = end
    donut = "conic-gradient(" + (", ".join(slices) if slices else "#e9edf4 0deg 360deg") + ")"
    def bars(rows):
        maximum = max((count for _, count in rows), default=0)
        return [{"label": label, "count": count, "width": round(count * 100 / maximum, 1) if maximum else 0} for label, count in rows]
    max_spend = max(spend.values(), default=Decimal("0"))
    spend_chart = [{"label": city, "amount": f"{amount:,.2f}", "width": round(float(amount / max_spend * 100), 1) if max_spend else 0} for city, amount in sorted(spend.items(), key=lambda item: item[1], reverse=True)]
    return page(request, "statistics.html", admin, total=total, total_spend=f"{total_spend:,.2f}", status_chart=status_chart, donut=donut,
        city_chart=bars(city_counts), type_chart=bars(type_counts), spend_chart=spend_chart, categories=categories,
        q=q, region=region, category=category, status=status, purchase_from=purchase_from, purchase_to=purchase_to,
        issued_from=issued_from, issued_to=issued_to)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    if current_admin(request):
        return go("/")
    return page(request, "login.html", error=error)


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    username = str(form.get("username", "")).strip()[:64]
    password = str(form.get("password", ""))
    ip = _client_ip(request)
    now = time.monotonic()
    with _LOGIN_LOCK:
        cutoff = now - _LOGIN_WINDOW
        for key in list(_LOGIN_FAILURES):
            kept = [ts for ts in _LOGIN_FAILURES[key] if ts > cutoff]
            if kept:
                _LOGIN_FAILURES[key] = kept
            else:
                del _LOGIN_FAILURES[key]
        if len(_LOGIN_FAILURES.get(ip, ())) >= _LOGIN_MAX_FAILURES:
            return page(request, "login.html", error="登录失败次数过多，请 1 分钟后再试", status_code=429)
    with connection() as con:
        row = con.execute("SELECT id,password_hash FROM admins WHERE username=? AND is_active=1", (username,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            with _LOGIN_LOCK:
                _LOGIN_FAILURES.setdefault(ip, []).append(now)
            return page(request, "login.html", error="用户名或密码错误", status_code=401)
        with _LOGIN_LOCK:
            _LOGIN_FAILURES.pop(ip, None)
        token = new_session(con, row["id"])
    response = go("/")
    response.set_cookie(COOKIE_NAME, token, max_age=7 * 86400, httponly=True, samesite="lax", secure=os.getenv("ASSET_SECURE_COOKIE", "false").lower() == "true")
    return response


@app.post("/logout")
async def logout(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_csrf(await request.form(), admin)
    with connection() as con:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (admin["token_hash"],))
    response = go("/login")
    response.delete_cookie(COOKIE_NAME)
    return response


@app.get("/settings", response_class=HTMLResponse)
def settings(request: Request, error: str = "", msg: str = ""):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    return settings_page(request, admin, error=error, msg=msg)


def settings_page(request, admin, error="", msg="", status_code=200):
    with connection() as con:
        accounts = con.execute("SELECT id,username,is_superadmin,is_active,created_at FROM admins ORDER BY id").fetchall() if admin["is_superadmin"] else []
    return page(request, "settings.html", admin, accounts=accounts, error=error, msg=msg, status_code=status_code)


@app.post("/settings/cities")
async def add_city(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_superadmin(admin)
    form = await request.form()
    require_csrf(form, admin)
    try:
        city = clean(form.get("city"), 100)
        if not city:
            raise ValueError("城市名称不能为空")
        with connection() as con:
            con.execute("INSERT INTO cities(name) VALUES(?)", (city,))
        return go("/settings?msg=" + quote("城市已添加"))
    except sqlite3.IntegrityError:
        return go("/settings?error=" + quote("城市已存在"))
    except ValueError as exc:
        return go("/settings?error=" + quote(str(exc)))


@app.post("/settings/cities/delete")
async def delete_city(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_superadmin(admin)
    form = await request.form()
    require_csrf(form, admin)
    try:
        city = clean(form.get("city"), 100)
    except ValueError as exc:
        return go("/settings?error=" + quote(str(exc)))
    with connection() as con:
        if con.execute("SELECT 1 FROM assets WHERE region=? LIMIT 1", (city,)).fetchone():
            return go("/settings?error=" + quote("该城市已有资产，不能删除"))
        con.execute("DELETE FROM cities WHERE name=?", (city,))
    return go("/settings?msg=" + quote("城市已删除"))


@app.post("/settings/password")
async def change_password(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    form = await request.form()
    require_csrf(form, admin)
    old, new, confirm = (str(form.get(k, "")) for k in ("old_password", "new_password", "confirm_password"))
    with connection() as con:
        row = con.execute("SELECT password_hash FROM admins WHERE id=?", (admin["id"],)).fetchone()
        if not verify_password(old, row["password_hash"]):
            return settings_page(request, admin, error="当前密码不正确", status_code=400)
        if new != confirm:
            return settings_page(request, admin, error="两次新密码不一致", status_code=400)
        try:
            digest = password_hash(new)
        except ValueError as exc:
            return settings_page(request, admin, error=str(exc), status_code=400)
        con.execute("UPDATE admins SET password_hash=? WHERE id=?", (digest, admin["id"]))
        con.execute("DELETE FROM sessions WHERE admin_id=?", (admin["id"],))
    response = go("/login?error=" + quote("密码已更新，请重新登录"))
    response.delete_cookie(COOKIE_NAME)
    return response


@app.post("/settings/accounts")
async def create_account(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_superadmin(admin)
    form = await request.form()
    require_csrf(form, admin)
    try:
        username = clean(form.get("username"), 64)
        if not username or any(char.isspace() for char in username):
            raise ValueError("账号名称不能为空且不能包含空格")
        password = str(form.get("password", ""))
        if password != str(form.get("confirm_password", "")):
            raise ValueError("两次密码不一致")
        digest = password_hash(password)
        with connection() as con:
            con.execute("INSERT INTO admins(username,password_hash,is_superadmin) VALUES(?,?,0)", (username, digest))
        return go("/settings?msg=" + quote("账号已创建"))
    except sqlite3.IntegrityError:
        return go("/settings?error=" + quote("账号名称已存在"))
    except ValueError as exc:
        return go("/settings?error=" + quote(str(exc)))


@app.post("/settings/accounts/{account_id}/password")
async def reset_account_password(request: Request, account_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_superadmin(admin)
    form = await request.form()
    require_csrf(form, admin)
    password = str(form.get("password", ""))
    try:
        if password != str(form.get("confirm_password", "")):
            raise ValueError("两次密码不一致")
        digest = password_hash(password)
    except ValueError as exc:
        return go("/settings?error=" + quote(str(exc)))
    with connection() as con:
        target = con.execute("SELECT is_superadmin FROM admins WHERE id=?", (account_id,)).fetchone()
        if not target or target["is_superadmin"]:
            raise HTTPException(status_code=403, detail="不可重置该账号密码")
        con.execute("UPDATE admins SET password_hash=? WHERE id=?", (digest, account_id))
        con.execute("DELETE FROM sessions WHERE admin_id=?", (account_id,))
    return go("/settings?msg=" + quote("账号密码已重置"))


@app.post("/settings/accounts/{account_id}/toggle")
async def toggle_account(request: Request, account_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    require_superadmin(admin)
    require_csrf(await request.form(), admin)
    with connection() as con:
        target = con.execute("SELECT is_superadmin,is_active FROM admins WHERE id=?", (account_id,)).fetchone()
        if not target or target["is_superadmin"]:
            raise HTTPException(status_code=403, detail="不可停用该账号")
        active = 0 if target["is_active"] else 1
        con.execute("UPDATE admins SET is_active=? WHERE id=?", (active, account_id))
        if not active:
            con.execute("DELETE FROM sessions WHERE admin_id=?", (account_id,))
    return go("/settings?msg=" + quote("账号已启用" if active else "账号已停用"))


@app.get("/assets/new", response_class=HTMLResponse)
def new_asset(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    return page(request, "asset_form.html", admin, asset=None, values={"region": "", "status": "空闲"}, error="")


@app.post("/assets/new")
async def create_asset(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    form = await request.form()
    require_csrf(form, admin)
    try:
        values = asset_values(form)
        with connection() as con:
            asset_id = insert_asset(con, values, admin)
        return go(f"/assets/{asset_id}?msg=" + quote("资产已添加"))
    except (ValueError, sqlite3.IntegrityError) as exc:
        error = str(exc) if isinstance(exc, ValueError) else db_error(exc)
        return page(request, "asset_form.html", admin, asset=None, values=form, error=error, status_code=400)


def load_asset(asset_id):
    with connection() as con:
        asset = con.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        events = con.execute("SELECT * FROM asset_events WHERE asset_id=? ORDER BY id DESC", (asset_id,)).fetchall()
    if not asset:
        raise HTTPException(404, "资产不存在")
    return asset, events


@app.get("/assets/{asset_id}", response_class=HTMLResponse)
def asset_detail(request: Request, asset_id: int, msg: str = "", error: str = ""):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    asset, events = load_asset(asset_id)
    return page(request, "asset_detail.html", admin, asset=asset, events=events, msg=msg, error=error)


@app.get("/assets/{asset_id}/history", response_class=HTMLResponse)
def asset_history(request: Request, asset_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    asset, events = load_asset(asset_id)
    return page(request, "asset_history.html", admin, asset=asset, events=events)


@app.get("/assets/{asset_id}/edit", response_class=HTMLResponse)
def edit_asset(request: Request, asset_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    asset, _ = load_asset(asset_id)
    return page(request, "asset_form.html", admin, asset=asset, values=asset, error="")


@app.post("/assets/{asset_id}/edit")
async def update_asset(request: Request, asset_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    form = await request.form()
    require_csrf(form, admin)
    asset = None
    try:
        values = asset_values(form)
        fields = [k for k in FIELD_KEYS if k != "assignee"]
        with connection() as con:
            con.execute("BEGIN IMMEDIATE")
            asset = con.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
            if not asset:
                raise HTTPException(404, "资产不存在")
            if values["assignee"] != asset["assignee"]:
                raise ValueError("使用人请通过领用、归还或转交操作修改")
            con.execute("UPDATE assets SET " + ",".join(f"{key}=?" for key in fields) + ",updated_at=datetime('now') WHERE id=?", [values[k] for k in fields] + [asset_id])
            changed = [key for key in fields if values[key] != asset[key] and key != "checkout_region"]
            if changed:
                labels = {"asset_no": "资产编号", "sn": "SN", "category": "类型", "model": "型号", "region": "城市", "issued_at": "领用时间", "purchase_date": "采购时间", "purchase_price": "采购价格", "supplier": "供应商", "status": "状态", "notes": "备注"}
                summary = "变更：" + "、".join(labels[key] for key in changed)
                if "status" in changed:
                    summary += f"（{asset['status']} → {values['status']}）"
                if values["notes"]:
                    summary += "；备注：" + values["notes"]
                record_event(con, asset_id, "状态修改" if "status" in changed else "资料修改", admin,
                    from_assignee=asset["assignee"], to_assignee=asset["assignee"], note=summary, city=values["region"], issued_at=values["issued_at"])
        return go(f"/assets/{asset_id}?msg=" + quote("资产已更新"))
    except (ValueError, sqlite3.IntegrityError) as exc:
        if asset is None:
            asset, _ = load_asset(asset_id)
        error = str(exc) if isinstance(exc, ValueError) else db_error(exc)
        return page(request, "asset_form.html", admin, asset=asset, values=form, error=error, status_code=400)


@app.post("/assets/{asset_id}/action")
async def asset_action(request: Request, asset_id: int):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    form = await request.form()
    require_csrf(form, admin)
    action = ""
    return_to = str(form.get("return_to", "detail"))
    try:
        action = clean(form.get("action"), 20)
        city = clean(form.get("region"), 100)
        assignee = clean(form.get("assignee"), 200)
        checkout_region = ""
        issued_at = parse_day(clean(form.get("issued_at"), 20), "领用时间")
        event_issued_at = issued_at
        notes = clean(form.get("notes"), 4000)
        status_choice = clean(form.get("status"), 20)
        with connection() as con:
            con.execute("BEGIN IMMEDIATE")
            asset = con.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
            if not asset:
                raise HTTPException(404, "资产不存在")
            if not con.execute("SELECT 1 FROM cities WHERE name=?", (city,)).fetchone():
                raise ValueError("请选择系统设置中已添加的城市")
            old = asset["assignee"]
            event_type = None
            event_from = old
            event_to = assignee
            if action == "领用" and asset["status"] == "空闲":
                if not assignee:
                    raise ValueError("领用时必须填写人名")
                new_status = "领用"
                event_type = "领用"
                issued_at = issued_at or date.today().isoformat()
                event_issued_at = issued_at
            elif action == "归还" and asset["status"] == "领用":
                new_status = "空闲"
                event_type = "归还"
                event_from = assignee or old
                event_to = ""
                assignee = ""
                event_issued_at = issued_at or asset["issued_at"]
                issued_at = None
            elif action == "转交" and asset["status"] == "领用":
                if not assignee or assignee == old:
                    raise ValueError("转交时请填写不同的新使用人")
                new_status = "领用"
                event_type = "转交" if old else "领用"
            elif action == "修改" and asset["status"] in ("空闲", "维修中", "已报废"):
                if status_choice not in STATUSES:
                    raise ValueError("请选择有效状态")
                new_status = status_choice
                if new_status == "领用" and not assignee:
                    raise ValueError("领用时必须填写人名")
                if new_status == "领用" and not issued_at:
                    issued_at = date.today().isoformat()
                    event_issued_at = issued_at
                if new_status == "空闲" and assignee:
                    raise ValueError("空闲资产不能填写使用人")
                if old != assignee:
                    event_type = "转交" if old and assignee else ("领用" if assignee else "归还")
            else:
                raise ValueError("资产状态已变化，请刷新页面后重试")
            con.execute("""UPDATE assets SET region=?,assignee=?,checkout_region=?,issued_at=?,notes=?,status=?,updated_at=datetime('now') WHERE id=?""",
                (city, assignee, checkout_region, issued_at, notes, new_status, asset_id))
            if action == "修改" and not event_type:
                event_type = "状态修改" if new_status != asset["status"] else "资料修改"
            event_note = notes
            if action == "修改" and new_status != asset["status"]:
                event_note = f"状态：{asset['status']} → {new_status}" + (f"；{notes}" if notes else "")
            record_event(con, asset_id, event_type, admin, from_assignee=event_from,
                to_assignee=event_to, note=event_note, city=city, issued_at=event_issued_at)
        destination = "/" if return_to == "list" else f"/assets/{asset_id}"
        return go(destination + "?msg=" + quote(action + "已保存"))
    except ValueError as exc:
        destination = "/" if return_to == "list" else f"/assets/{asset_id}"
        return go(destination + "?error=" + quote(str(exc)))


def safe_csv(value):
    value = str(value or "")
    if value.startswith(("=", "+", "-", "@", "\t", "\r")) or value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@app.get("/export.csv")
def export_csv(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    with connection() as con:
        rows = con.execute("SELECT * FROM assets ORDER BY id").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(CSV_FIELDS)
    for row in rows:
        writer.writerow([safe_csv(row[k]) for k in CSV_KEYS])
    return Response("\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="it-assets.csv"'})


@app.get("/import")
def old_import_page():
    return go("/settings/import")


@app.get("/settings/import", response_class=HTMLResponse)
def import_page(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    return page(request, "import.html", admin, result=None, fields=CSV_FIELDS)


@app.post("/import")
@app.post("/settings/import")
async def import_csv(request: Request):
    admin = auth_or_redirect(request)
    if isinstance(admin, RedirectResponse):
        return admin
    form = await request.form()
    require_csrf(form, admin)
    upload = form.get("file")
    if not upload or not getattr(upload, "filename", "").lower().endswith(".csv"):
        return page(request, "import.html", admin, result={"count": 0, "errors": ["请选择 CSV 文件"]}, fields=CSV_FIELDS, status_code=400)
    raw = await upload.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        return page(request, "import.html", admin, result={"count": 0, "errors": ["文件不能超过 2 MB"]}, fields=CSV_FIELDS, status_code=400)
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
        if not reader.fieldnames or any(field not in reader.fieldnames for field in CSV_REQUIRED) or ("城市" not in reader.fieldnames and "地区" not in reader.fieldnames):
            raise ValueError("CSV 表头不完整，请使用导出文件作为模板")
        count, errors = 0, []
        with connection() as con:
            for line, row in enumerate(reader, 2):
                if line > 5001:
                    errors.append("最多导入 5000 行")
                    break
                try:
                    if None in row:
                        raise ValueError("列数多于表头")
                    raw_values = {key: row.get(label, "") for label, key in zip(CSV_FIELDS, CSV_KEYS)}
                    raw_values["region"] = row.get("城市", row.get("地区", ""))
                    values = asset_values(raw_values, from_csv=True)
                    con.execute("SAVEPOINT import_row")
                    try:
                        con.execute("INSERT OR IGNORE INTO cities(name) VALUES(?)", (values["region"],))
                        insert_asset(con, values, admin)
                        con.execute("RELEASE import_row")
                        count += 1
                    except sqlite3.IntegrityError as exc:
                        con.execute("ROLLBACK TO import_row")
                        con.execute("RELEASE import_row")
                        raise ValueError(db_error(exc)) from None
                except ValueError as exc:
                    errors.append(f"第 {line} 行：{exc}")
        return page(request, "import.html", admin, result={"count": count, "errors": errors}, fields=CSV_FIELDS)
    except (UnicodeDecodeError, csv.Error, ValueError) as exc:
        return page(request, "import.html", admin, result={"count": 0, "errors": [str(exc)]}, fields=CSV_FIELDS, status_code=400)
