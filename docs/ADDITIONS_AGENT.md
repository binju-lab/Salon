# 必要添加（Agent 版）

> 只写"必须做"的部分。可选功能（排序、筛选、分页样式微调）不在此列。
> 契约以 `docs/spec.md` 为准：先改规格，再改代码，最后改测试。
> 完成任何一条都要跑 `python -m unittest discover -s tests`，基线数字同步更新到 `AGENTS.md`。

---

## 1. 工位类型改名：Colour Station → Perm & Dye Station

| 项目 | 值 |
|---|---|
| 数据库 `workstation_type` | **保持 `colour`**，不动 CHECK 约束，不改历史数据 |
| 工位 `label` | `Perm & Dye Station 1/2/3` |
| 界面显示 | `chair` → `Chair`，`colour` → `Perm & Dye` |

改动点：

- `seed.py`：三个 colour 工位的 `label`
- `templates/admin/adminServices.html`：`required_workstation_type` 列显示友好名
- `templates/customer/services.html`：`Colouring station` → `Perm & Dye station`
- `templates/staff/stylistDay.html`：卡片 Chair 行显示 `Perm & Dye #6` 而不是 `colour #6`
- `admin.py` 的 `WorkstationForm` / `ServiceForm`：下拉选项 `[("chair", "Chair"), ("colour", "Perm & Dye")]`，**不要**把 value 改成 `perm`，否则要迁移数据

验收：

```
GET /admin/workstations     页面出现 "Perm & Dye Station 1"
GET /services               卡片出现 "Perm & Dye station"
GET /staff/schedule         Colouring 预约的 Chair 行显示 "Perm & Dye #6"
POST /book 任选服务          仍然成功（枚举没变）
```

---

## 2. 服务扩展

| 名称 | 时长 | 价格（minor） | 需要的工位 | 说明文案要点 |
|---|---|---|---|---|
| Haircut | 30 | 2500 | `chair` | 现有 |
| Colouring | 60 | 6000 | `colour` | 现有 |
| **Perm**（烫发） | **60** | **8500** | **`colour`** | 溶液强度、卷度、剪裁收尾 |
| **Facial**（面部护理） | **45** | **3500** | **`chair`** | 清洁、蒸汽、面膜、按摩 |

约束：

- `duration_minutes` 必须是 15 的倍数（30 / 45 / 60 都合法），不要出现 35、85 这类值
- `required_workstation_type` 只能是 `chair` / `colour`
- 新增服务必须同时给至少一名员工授权，否则 `/book` 选不出人

验收：

```
GET /services                     四张卡片
GET /book?service_id=<Perm>       可选发型师里只有会 Perm 的人
POST /api/slots                   返回 15 分钟网格时段
POST /book (Facial, 45 分钟)      成功，占用 chair
```

---

## 3. 员工扩到 6 人，技能均衡

每人 ≥2 项；**只有一人**四项全会。姓名保持不变（前两名继续用 `Demo Stylist 1/2`）。

| 邮箱 | 姓名 | 技能 |
|---|---|---|
| `stylist1@example.com` | Demo Stylist 1 | Haircut, Colouring, Perm, Facial ← 唯一全会 |
| `stylist2@example.com` | Demo Stylist 2 | Haircut, Colouring, Perm |
| `stylist3@example.com` | Demo Stylist 3 | Haircut, Facial |
| `stylist4@example.com` | Demo Stylist 4 | Colouring, Perm |
| `stylist5@example.com` | Demo Stylist 5 | Haircut, Colouring |
| `stylist6@example.com` | Demo Stylist 6 | Perm, Facial |

覆盖度校验（必须成立）：

```
Haircut 3 人   Colouring 4 人   Perm 4 人   Facial 3 人
每人 2–4 项，四项全会者恰好 1 人
```

所有员工共享密码 `SalonDemo123!`；每人都要有 `today..today+7` 的班次，否则员工端当天为空。

---

## 4. 工位扩容

```
Chair 1..5              (workstation_type = chair)
Perm & Dye Station 1..3 (workstation_type = colour)
```

目的：6 名员工同时段可接待，不再出现 `NO_WORKSTATION`。

---

## 5. 隐藏 `Add a service`

- `templates/admin/adminServices.html`：删掉「Add a service」按钮
- **不要删路由** `GET /admin/services/new`
- 其它页面的 Add 按钮保持可见

---

## 6. 员工两单之间留 10 分钟

**这是本轮唯一的算法改动，必须同时改可用性、写入校验和规格。**

### 规则

- 每位发型师在一单结束之后，有 **10 分钟休息**；
- 这 10 分钟**不是工作时间**，不能计入班次，也**不能接单**；
- 只对**发型师**生效；工位本身不加缓冲（椅子可以立刻给下一位）。

### 判定

设已有预约为 `[S, E)`，候选预约为 `[s, e)`，缓冲 `B = 10 分钟`：

```
冲突条件：s < E + B  且  e + B > S
```

也就是：

- 新单必须至少在上一单结束后 10 分钟开始；
- 新单结束后必须留出 10 分钟，才能接下一位客人。

### 实现位置

- `availability.py`：定义 `TURNAROUND_MINUTES = 10`（唯一来源），并在生成时段时把缓冲算进去；`compute_slots()` 里所有"跳过已占用"的地方都要用带缓冲的区间
- `booking.py`：`_check_no_overlap()` 改用同一常量做同一判定；拒绝时沿用 `SLOT_TAKEN`（409），不要新增错误码
- `spec.md`：§4.2 / §4.4 / §7 的可用性描述补上"两单之间 10 分钟缓冲"；§15 决策表加一行
- `tests/test_booking_rules.py`：新增用例（见验收），并修掉那些依赖"紧接着排下一单"的旧用例

### 验收

```
发型师 A 已有 10:00–10:30：
  10:15 起            冲突（重叠）
  10:30 起            冲突（没有休息）
  10:40 起            冲突（不是 15 分钟格）
  10:45 起            成功   ← 10:30 结束 + 10 分钟 → 10:40，最近合法格点是 10:45
  单子跨过缓冲：10:45 的 60 分钟单结束 11:45，下一单 11:45 冲突、12:00 成功

不同发型师之间互不影响；同一个发型师换工位也要留缓冲。
```

注意：缓冲让 15 分钟网格在每单之后"少一格"，演示时如果发现某些时段消失，这是预期行为，不是 bug。

---

## 7. 种子数据重建的副作用

改种子后**必须删库重建**，然后同步以下断言：

| 文件 | 断言 |
|---|---|
| `tests/test_contracts.py` | 账号总数 `5 → 9`（1 管理员 + 6 发型师 + 2 顾客） |
| 同上 | `chairs == Chair 1..5`；`colours == Perm & Dye Station 1..3` |
| 同上 | 工位标签遍历要按 HTML 转义写：`Perm &amp; Dye Station 1` |
| `AGENTS.md` | 种子账号表补 `stylist3..6`；测试基线数字更新 |

**演示预约受营业时间约束**：

- 09:00–17:00 之内播种 → "两小时内"的预约存在，可演示「取消被拒」
- 营业时间之外播种 → 预约顺延到下一个 09:15 开门，此时只能演示「取消成功」

相关断言已改为条件判断，不要写死"一定在两小时内"。

---

## 8. 尚未做、但属于必要的

### 8.1 顾客端要能看到「已到店」

员工点 `Arrived` 只写了 `arrived_at`，顾客端没有任何反映。

- `customer.py` 的 `_appointments_payload()` 增加 `arrived_at`
- `my-appointments.html` 在 Status 徽章旁显示 `Arrived 14:05`

### 8.2 「添加员工技能」下拉只列未关联的组合

`/admin/staff-services/new` 目前列出全部组合，选中已有的会提示后回到表单。

- `addStaffService()` 剔除已存在的 `(stylist_id, service_id)`
- 四项全会的发型师不再出现在下拉里

### 8.3 管理端保存成功要有反馈

提交成功后 303 回列表，页面无提示。

- `flash("...", "ok")`，列表页顶部显示绿色 pill（`baseAdmin.html` 已渲染 flashes）

---

## 9. 明确**不要**做的

- 不新增排序 / 筛选 / 搜索（属可选）
- 不改 `workstation_type` 的取值（`chair` / `colour`）
- 不动 `BOOKING_WINDOW_DAYS = 30`、两小时取消窗
- 不给员工恢复「取消预约」权限
- 缓冲不要做成"每单自动延长工时"或"把 10 分钟算进价格"
