# Agent 任务清单

> 面向实现的精确描述。每条包含：现状、期望、涉及文件、验收方式。
> 契约以 `docs/spec.md` 为准；改行为前先改 spec，再改代码，再改测试。

优先级：**P0** 演示会翻车 / **P1** 功能缺失 / **P2** 体验或一致性 / **P3** 可选新功能。

---

## A. 顾客端

### A-01 预约日期窗口（P2，已存在，待确认数值）
- 现状：`availability.BOOKING_WINDOW_DAYS = 60`，`booking.py` 与 `customer.py` 各自复制了一份 60。
- 校验链已完整：原生日期框 `min/max`、自绘日历 `datepicker.js` 禁用超范围日期、服务端 `DateOutOfRange`（400 `DATE_OUT_OF_RANGE`）。
- 待办：若决定改为 30 天，改 `availability.py:40`、`booking.py`、`customer.py:59` 三处常量 + `spec.md` D2 段落 + 相关测试；**不要只改一处**。
- 验收：`POST /book` 传 `today + 61` 天 → 400 `DATE_OUT_OF_RANGE`；客户端日历该日不可点。

### A-02 Booking 缺少确认弹窗（P1）
- 现状：`templates/customer/reschedule.html` 有 `data-confirm-dialog`，`book.html` 没有；提交按钮 `#booking-submit` 直接提交。
- 期望：点提交先弹窗，标题 `Book this appointment ?`（`Book` 标红 `.hl`），摘要 `服务 · 发型师 · 日期 时间`，正文声明**未到场不补办、不退款**，按钮 `Let me reconsider` / `Yes, book it`。
- 复用：`.modal` 结构 + `confirm-dialog.js`（`data-confirm-form` / `data-confirm-open` / `data-confirm-heading` / `data-confirm-note` / `data-confirm-label` / `data-confirm-tone`）。
- 验收：`book.html` 含 `data-confirm-dialog`；无 JS 时表单仍可直接提交（渐进增强）。

### A-03 预约状态不能由时间推导（P0，影响 D 的语义）
- 现状：`templates/customer/my-appointments.html` 用 `appointment.is_past` 渲染 `Finished`、`is_started` 渲染 `In progress`，数据库 `status` 仍是 `confirmed`。
- 期望：徽章只反映数据库 `status`（`confirmed` / `cancelled` / `completed` / `no_show`）；`completed` / `no_show` 只能由员工或管理员点击产生。
- 涉及：`customer.py::_appointments_payload()` 的 `is_past` / `is_started` 仅用于「是否还能改期」判断，不再驱动徽章文案。
- 验收：预约开始时间已过但 `status == 'confirmed'` 时，列表显示 `Confirmed`，不是 `Finished`。

### A-04 服务列表 / 我的预约的筛选与排序（P3，可选）
- 期望：服务页支持按价格或时长排序；我的预约支持按状态筛选。
- 要求：URL 查询参数驱动（`?sort=price`、`?status=confirmed`），服务端排序，不要前端排序。

---

## B. 员工端

### B-01 只能看当天，且日期固定在启动日（P0）
- 现状：`staff.py` 模块级 `query_date = date.today()`，只在 import 时求值一次；路由 `/staff/schedule` 不接日期参数。
- 期望：
  - `GET /staff/schedule?date=YYYY-MM-DD`，缺省今天，非法值回落今天；
  - 可查询范围为 `today … today + BOOKING_WINDOW_DAYS`，超出范围回落今天并提示；
  - 页面加日期选择（复用 `datepicker.js`）+ 前一天/后一天；
  - 移除模块级 `query_date`。
- 验收：`/staff/schedule?date=<今天+3>` 返回那一日的预约；`date=<今天+61>` 回落今天。

### B-02 员工不应有取消权限（P0）
- 现状：`staff.py` 有 `POST /staff/stylist/appointments/<id>/cancel`；前端有 `Cancel` 按钮；`stylistbtn.js` 有 `cancelAppt()`。
- 期望：删除该路由、按钮与 JS 分支。取消只能由顾客（两小时窗）或管理员执行。
- 验收：`POST /staff/stylist/appointments/1/cancel` → 404/405；员工卡片无 `Cancel`。

### B-03 员工动作缺少归属与状态校验（P0，安全问题）
- 现状：`complete_appointment` / `cancel_appointment` / `noshow_appointment` 只按 `id` 取单，不校验归属、不校验当前状态、不校验时间。
- 期望（`spec.md` §4.7 / V-09 / V-30）：
  - 仅 `stylist` 角色，且 `appointment.stylist_id == current_user.id`，否则 403 `FORBIDDEN`；
  - 仅 `status == 'confirmed'` 可操作，否则 409 `INVALID_STATE`；
  - `complete` / `no-show` 要求 `now >= starts_at`，否则 409；
  - 成功返回 303 或 JSON，与原实现保持一种风格。
- 验收：用 A 发型师的会话 POST B 的预约 → 403；对已 `completed` 的单再 POST → 409。

### B-04 员工动作集合与规格不一致（P1）
- 现状：UI 是 `Complete` / `Cancel` / `Overdue`；`spec.md` 要求 `arrive` / `complete` / `no-show`。
- 期望：删掉 Cancel 后补 `arrive`（顾客到店签到，写 `arrived_at`），按钮为 `Arrived` / `Complete` / `Overdue`。
- 验收：POST `/staff/appointments/<id>/arrive` 成功且 `arrived_at` 被写入；卡片显示「已到店 10:05」。

### B-05 当天计数口径错误（P1）
- 现状：`stylistDay.html` 中 `done = status == 'completed'`，`remains = total - done`；`cancelled` 与 `no_show` 被算进「remains」。
- 期望：`remains` 只统计仍待处理（`confirmed`）的数量；已完成/已取消/未到店各自不计入。
- 验收：5 单 = 2 completed + 1 cancelled + 2 confirmed → 显示 `2 / 5 appointments, 2 remains`。

### B-06 工位数量不足（P1）
- 现状：`seed.py` 只有 `Chair 1`、`Colour Station 1` 各一个；两位发型师同时剪发就会 `NO_WORKSTATION`。
- 期望：至少 3 把 chair、2 个 colour station；`label` 递进编号。
- 验收：重建库后 `/admin/workstations` 至少 5 行；两位发型师同一时段各约一单 Haircut 都能成功。

### B-07 卡片排序（P3，可选）
- 期望：按开始时间升序，已完成的沉底；或按状态分组。

---

## C. 管理端

### C-01 只读按钮（P0，演示会被点到）
`admin.py` 只有 4 个写路由。以下 11 个按钮点击无反应：

| 页面 | 按钮 | 缺的路由 |
|---|---|---|
| Services | Toggle | `POST /admin/services/<id>/toggle` |
| Staff | Add / Remove / 每个服务胶囊的 × | `GET/POST /admin/staff-services/new`、`POST /admin/staff-services/<stylist_id>/<service_id>/delete` |
| Workstations | Add / Edit / Toggle | `.../workstations/new`、`.../<id>/edit`、`.../<id>/toggle` |
| Shifts | Add / Edit / Remove | `.../shifts/new`、`.../<id>/edit`、`.../<id>/delete` |
| Unavailability | Add / Edit / Remove | `.../unavailability/new`、`.../<id>/edit`、`.../<id>/delete` |

- 统一模式见 `spec.md` L585：列表 / new / edit / toggle / delete，成功一律 303 回列表。
- 验收：每个按钮都有对应路由且状态改写后列表反映新值。

### C-02 `editService` 空提交会 500（P1）
- 现状：`templates/admin/editService.html:12` 用 `url_for('admin.submitService', op=op, id=form.id.data)`；当 `form.id.data` 为空时 `BuildError` → 500。
- 期望：`id=form.id.data or ''` 或改成基于路由参数，校验失败重渲染时不再崩。
- 验收：`POST /admin/services/<id>/edit` 不带 `id` 字段 → 200 且显示字段错误。

### C-03 长表格分页（P1）
- 现状：`/admin/overview`、`/admin/services` 等直接渲染全表。
- 期望：服务端分页（`?page=N&per_page=20`），带上一页/下一页与总数；`spec.md` 补参数说明。
- 验收：造 50 条预约后 `/admin/overview?page=2` 只返回第 21–40 条。

### C-04 账号筛选与排序（P3，可选）
- 期望：`/auth/accounts?sort=name|role|upcoming`，服务端排序，保留现有 `role` 过滤。

---

## D. 其他已发现的问题

### D-01 状态文案不一致（P2）
- 员工端把 `no_show` 显示为 `Overdue`；管理端总览用 `{{ status|capitalize }}` → `No_show`。
- 期望：全站统一措辞（建议 `Overdue`），在 `_macros.html` 里加一个 `status_label(status)` 宏统一渲染。

### D-02 员工 / 管理端没有自动化测试（P0）
- 现状：171 个测试全部落在 A、B、C 的范围；`tests/test_staff_admin.py` 不存在。
- 期望：覆盖 D 的 19 个路由（含 403/404/409）、员工动作归属校验、管理端 CRUD 后列表反映。
- 验收：新增测试文件后 `Ran N tests ... OK`，且 `AGENTS.md` 的基线数字同步更新。

### D-03 `SECRET_KEY` 每次重启随机（P2，演示风险）
- 现状：`app.py:41` `os.environ.get("SECRET_KEY") or secrets.token_hex(32)`。
- 影响：任何重启都让所有会话失效。
- 期望：开发环境回落到固定值（或从 `.env` 读取），生产要求显式设置。

### D-04 `/auth/state` 无测试（P2）
- 期望：覆盖三种返回：已登录、未登录、被封禁（`active=false` 且带姓名邮箱）。

### D-05 弹窗可访问性（P2）
- 现状：`.modal` 没有焦点陷阱；只有顾客端取消弹窗支持 `Esc` 关闭。
- 期望：打开时焦点进入弹窗、`Esc` 可关闭、关闭后焦点回到触发按钮。

### D-06 演示数据待清理（P1，非代码）
- 库内现状：`C-04 Demo Customer 1` 为 **停用**；存在用户自建的 `id=6 Liu Zeqi`。
- 期望：演示前统一状态，或删库重新 `seed`。

### D-07 营业时间推断的边界（P3）
- `hours.py` 依据「今天以后的全部班次」推断营业时间；若未来班次被删空，页脚与首页卡片会显示空/`Closed`。
- 期望：无数据时回落到明确的默认值，而不是空白。
