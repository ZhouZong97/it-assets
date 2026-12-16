# IT 资产管理系统

面向企业 IT 团队的轻量级自托管 Web 台账应用（FastAPI + SQLite + Docker Compose），以“每台设备一份持续更新的档案”为核心，集中管理设备资料、当前使用人、流转状态与不可篡改的操作历史。

## 核心功能

- **资产台账与多维筛选**：支持按资产编号、SN、使用人模糊检索，以及按城市、设备类型、供应商多选、采购时间与领用时间区间筛选。
- **全生命周期流转**：支持设备**建档、领用、归还、转交、状态修改（空闲 / 领用 / 维修中 / 已报废）、资料修改**，并在关键流转节点校验使用人与状态一致性。
- **不可篡改历史审计**：`asset_events` 表在 SQLite 触发器层禁止 `UPDATE` 与 `DELETE`，完整留存每次建档、领用、归还、转交与修改的时间、操作人和备注。
- **统计图表**：按当前筛选条件实时汇总资产总数、各状态占比环形图、城市分布、设备类型分布与分城市采购金额合计。
- **多账号与权限隔离**：支持超级管理员（管理城市、创建/停用操作员、重置密码）与普通资产操作员（日常登记、流转、CSV 导入）分级授权。
- **CSV 批量导入与导出**：支持 UTF-8（含 BOM）CSV 导出与批量新增导入，自动兼容常见表格软件防公式注入转义。

## 技术栈与目录结构

- **后端**：Python 3.12、FastAPI、Uvicorn、Jinja2、SQLite（WAL 模式）
- **前端**：服务端渲染模板 + 原生 CSS/JS（自定义下拉框、日期选择器、CSV 拖拽上传）

```text
it-assets/
├── app/
│   ├── cli.py              # 管理员创建与密码重置 CLI
│   ├── db.py               # SQLite 连接、建表、结构迁移与不可变审计触发器
│   ├── main.py             # Web 路由、鉴权、资产流转、统计与 CSV 导入导出
│   ├── security.py         # scrypt 密码哈希、会话与 CSRF 校验
│   ├── static/             # CSS / JS 静态资源
│   └── templates/          # Jinja2 页面模板
├── tests/
│   ├── test_smoke.py       # 端到端冒烟测试
│   └── test_cli.py         # CLI 重置密码与参数校验测试
├── compose.yaml            # Docker Compose 部署编排
├── Dockerfile              # 非 root 容器镜像构建
├── .env.example            # 环境变量示例
├── requirements.txt        # Python 依赖
└── LICENSE                 # MIT License
```

## 快速开始

### 方式一：Docker Compose（推荐）

```bash
git clone https://github.com/ZhouZong97/it-assets.git
cd it-assets

# 按需复制并调整环境变量
cp .env.example .env

# 构建并后台启动
docker compose up -d --build
```

**首次使用必须创建初始超级管理员账号**（系统不提供任何默认口令）：

```bash
docker compose run --rm -it web python -m app.cli create-admin --username admin
```

随后访问 `http://服务器IP:8000` 登录即可。若忘记管理员密码，可通过 CLI 交互重置（重置会自动使该账号所有既有会话失效）：

```bash
docker compose run --rm -it web python -m app.cli reset-password --username admin
```

健康检查接口：

```bash
curl http://127.0.0.1:8000/health
```

### 方式二：本地 Python 运行

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m app.cli create-admin --username admin
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `ASSET_BIND` | `0.0.0.0:8000` | Compose 宿主机监听地址与端口 |
| `ASSET_DB_PATH` | `data/assets.db`（Compose 中为 `/data/assets.db`） | SQLite 数据库文件路径 |
| `ASSET_SECURE_COOKIE` | `false` | 仅通过 HTTPS 提供服务时设为 `true` |
| `ASSET_DEFAULT_CITIES` | `北京,上海` | 首次初始化数据库时预置的默认城市列表（逗号分隔） |

## CSV 导入与数据备份

- **CSV 模板**：在界面「系统设置 → CSV 导入」页面点击「导出台账作为模板」，使用 UTF-8 编码保存。
- **数据备份**：所有资产、城市、账号与审计历史均存储在 SQLite 卷中，可通过以下方式导出一致的在线快照：

```bash
docker compose exec web python -c "
import sqlite3
src = sqlite3.connect('/data/assets.db')
dst = sqlite3.connect('/tmp/assets-backup.db')
src.backup(dst)
dst.close()
src.close()
"
docker compose cp web:/tmp/assets-backup.db ./assets-backup.db
```

## 安全机制

- 密码使用 `hashlib.scrypt`（随机 16 字节盐）加盐哈希存储，要求至少 12 位字符。
- 登录接口内置按来源 IP 的失败频率限制（60 秒内连续失败 5 次返回 `429`）。
- 会话令牌仅将 SHA-256 摘要落库，Cookie 启用 `HttpOnly`、`SameSite=Lax`（HTTPS 可开启 `Secure`）。
- 所有状态变更表单均强制校验会话级 CSRF Token。
- 全局响应添加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: same-origin` 与动态页 `Cache-Control: no-store`。
- CSV 导出对以 `=`、`+`、`-`、`@`、`\t`、`\r` 开头的内容做防公式注入转义。

## 运行测试

```bash
pip install httpx pytest
PYTHONPATH=. python tests/test_smoke.py
PYTHONPATH=. python tests/test_cli.py
```

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
