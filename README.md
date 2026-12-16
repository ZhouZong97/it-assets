# IT 资产管理系统

面向企业 IT 团队的轻量级自托管网页台账系统，以“每台设备一份持续更新的档案”为核心，集中管理设备资料、当前使用人、流转状态与不可篡改的操作历史。

## 解决了什么问题

- **表格管资产容易混乱**：告别 Excel 来回传、多版本冲突和误删单元格，所有资产状态统一在一个网页里实时查询。
- **设备流转查不到来龙去脉**：每次建档、领用、归还、转交、送修或报废都会自动写入不可删改的审计记录，随时能回溯“某台电脑曾归谁用、何时交接”。
- **多城市/多人协作权限难分**：区分超级管理员与日常资产操作员，防止普通操作员误改基础城市字典或删除历史台账。

## 能做什么

- **资产台账与多维筛选**：支持按资产编号、序列号（SN）、使用人模糊搜索，以及按城市、设备类型、供应商多选、采购时间与领用时间区间筛选。
- **全生命周期流转**：支持设备**建档、领用、归还、转交、状态调整（空闲 / 领用 / 维修中 / 已报废）、资料修改**，并在流转时自动校验使用人与状态一致性。
- **不可篡改历史审计**：在数据库底层限制审计记录只增不改，完整留存每次流转与修改的时间、操作人和备注。
- **实时统计图表**：按当前筛选条件自动汇总资产总数、各状态占比环形图、城市分布、设备类型分布与分城市采购金额合计。
- **多账号分级权限**：超级管理员负责城市管理、操作员账号创建/停用及密码重置；普通操作员专注日常登记、流转与导入。
- **CSV 批量导入与导出**：支持导出标准 CSV 模板并批量导入新增资产，兼容常见表格软件打开。

## 快速部署

### 方式一：Docker Compose（推荐）

```bash
git clone https://github.com/ZhouZong97/it-assets.git
cd it-assets

# 复制环境变量模板（按需调整端口或默认城市）
cp .env.example .env

# 构建并后台启动
docker compose up -d --build
```

**首次使用必须创建初始超级管理员账号**（系统不提供任何默认弱口令）：

```bash
docker compose run --rm -it web python -m app.cli create-admin --username admin
```

随后打开浏览器访问 `http://服务器IP:8000` 登录即可。如果忘记管理员密码，可通过命令重置（重置会自动下线该账号旧会话）：

```bash
docker compose run --rm -it web python -m app.cli reset-password --username admin
```

健康检查接口：

```bash
curl http://127.0.0.1:8000/health
```

### 方式二：本地 Python 直接运行

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python -m app.cli create-admin --username admin
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 常用环境变量

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `ASSET_BIND` | `0.0.0.0:8000` | 宿主机监听地址与端口 |
| `ASSET_DB_PATH` | `data/assets.db`（Docker 中为 `/data/assets.db`） | 数据库文件保存路径 |
| `ASSET_SECURE_COOKIE` | `false` | 通过 HTTPS 对外提供服务时建议设为 `true` |
| `ASSET_DEFAULT_CITIES` | `北京,上海` | 首次启动预置的默认城市列表（英文逗号分隔） |

## 日常导入与数据备份

- **CSV 批量导入**：进入界面「系统设置 → CSV 导入」，先点击「导出台账作为模板」，按模板填写并以 UTF-8 编码保存后拖拽上传即可。
- **在线数据备份**：所有资产、城市、账号与流转历史均保存在数据库文件中，可通过以下命令安全导出一致的备份快照：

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

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
