# 理发店预约系统

这是 COMP3019J 小组项目的单店理发店预约系统。项目采用 Flask + SQLite + SQLAlchemy，统一接口与数据契约见 [统一规格 docs/spec.md](docs/spec.md)，开发与测试说明见 [AGENTS.md](AGENTS.md)。

**当前进度**：四个角色的页面与接口都已接入。顾客端可以做服务浏览、下单、改期与取消；员工端按日期查看自己的排班并标记到店、完成或未到店；管理端可以维护服务、员工技能、工位、班次与不可用时段，账号页可以停用与恢复账号。`instance/salon.sqlite3` 不纳入版本库。

## 本地启动与验收

### 1. 安装课程项目依赖

先在独立环境中安装依赖，方便组员用同一套 Flask、SQLAlchemy 和表单组件复现。准备 Python 3.10 或更高版本，在项目目录打开 PowerShell 后执行以下命令。`.venv` 将本项目的依赖和电脑上其他 Python 项目隔开。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

如果项目目录已有 `.venv`，先直接执行最后一条命令。显示 `No broken requirements found.` 时，依赖检查通过，可以开始初始化数据库。

### 2. 初始化演示数据库并打开应用

种子命令只给空数据库导入数据，因此日常重跑会保留已有的账号和预约。演示数据以**播种当天**为基准生成未来一周的班次，隔夜就会过期，所以演示前要重建一次；仓库根目录的脚本把四步合成一步：

```powershell
.\reset_demo.ps1
```

它依次完成：停掉占用 5000 端口的服务、备份并删除旧库、重新播种、后台启动服务，最后打印本机与局域网地址。

手动执行等价于：

```powershell
.\.venv\Scripts\python.exe -m flask --app app seed
.\.venv\Scripts\python.exe -m flask --app app run
```

在浏览器打开 `http://127.0.0.1:5000/`。种子账号共用本地演示密码 `SalonDemo123!`（如需自定义，可在运行 `seed` 前设置 8–128 位非空白环境变量 `SEED_PASSWORD`）：

| 邮箱 | 角色 |
|---|---|
| `admin@example.com` | 管理员 |
| `stylist1@example.com` – `stylist6@example.com` | 发型师（共 6 人，技能均衡，仅 1 号四项全会） |
| `customer1@example.com` / `customer2@example.com` | 顾客 |

会话与 CSRF 令牌由 `SECRET_KEY` 签名。环境变量缺省时，应用把生成的密钥写入 `instance/.secret_key`，重启后仍然有效；生产部署必须显式提供 `SECRET_KEY`。

### 3. 用不同角色检查权限

先注册一个新顾客，查看首页显示的角色，退出后改用演示管理员登录。用管理员打开 `/auth/staff` 创建一个发型师账号，再用新账号登录验证角色。最后切回顾客访问 `/auth/staff`，应返回 `403`。公开注册的角色由服务器固定为顾客，员工账号通过管理员入口创建。

几条值得亲手跑一遍的规则：

- 预约日期只能在**今天到 30 天后**之间，超出返回 `400 DATE_OUT_OF_RANGE`
- 同一发型师两单之间须留出 **10 分钟休息缓冲**（仅对发型师，工位无缓冲），违反返回 `409 SLOT_TAKEN`
- 取消必须在开始前**两小时**以上，否则 `409 CANCEL_WINDOW_CLOSED`
- 员工只能改**自己的**预约，且只能改状态为 `confirmed` 的单，否则 `403` / `409`
- 员工端可以按日期前后翻页，范围是**前 7 天到后 30 天**

### 4. 运行自动测试

测试使用独立 SQLite 测试库，覆盖登录与权限、JSON 401/400/403、安全 next、金额精确转换、模型字段与复合键、预约唯一约束与回滚、取消释放、可用性计算、种子数据保留，以及跨角色的端到端流程。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

当前全量测试为 **Ran 181 tests, OK**：

| 文件 | 数量 |
|---|---|
| `test_auth.py` | 25 |
| `test_contracts.py` | 27 |
| `test_end_to_end.py` | 7 |
| `test_booking_rules.py` | 72 |
| `test_customer.py` | 50 |

员工端与管理端的自动化测试仍在 `tests/test_staff_admin.py` 里待补。

## 课程交付

交接前请亲手复跑并讲清一个案例，例如改期失败时数据库如何还原原预约和原来的时段。课程项目说明第 2 页要求团队对提交内容负责并能解释实现，AI 使用及注明方式以课程和学院的规定为准。
