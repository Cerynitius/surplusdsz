# surplusdsz

校园熟人之间的闲置算力共享站。机主把 CPU / GPU / Token 挂上来，使用者按日历预约一段时间，机主报备批准后再用。体验参考 [AutoDL](https://www.autodl.com/)，但面向小圈子，不做对外租赁和付费。

> **当前状态：** 只有这份文档。工程尚未初始化，本仓库日后会作为 git 仓库。

---

## 目录

- [它要解决什么](#它要解决什么)
- [和 AutoDL 差在哪](#和-autodl-差在哪)
- [角色](#角色)
- [核心流程](#核心流程)
- [资源怎么建模](#资源怎么建模)
- [技术栈](#技术栈)
- [目标仓库结构](#目标仓库结构)
- [数据模型草案](#数据模型草案)
- [后端 API](#后端-api)
- [前端页面](#前端页面)
- [关键产品决策](#关键产品决策)
- [分阶段路线图](#分阶段路线图)
- [v1 明确不做](#v1-明确不做)
- [日后本地怎么跑](#日后本地怎么跑)

---

## 它要解决什么

实验室、宿舍、个人工作站经常有闲置 GPU / CPU，也有人临时需要跑实验。熟人之间口头约机器容易撞车、忘记、说不清时段。

surplusdsz 把这件事做成一个小站：

1. 机主上线自己的机器（或 Token），写清规格和可预约窗口。
2. 每台机器有独立的预约日历，使用者选一段时间提交报备。
3. 机主批准（或拒绝）后，双方都看得到时段占用。
4. 后续可以在批准后自动给出 SSH 命令；再往后可以加积分奖励、服务器开关机时刻表。

---

## 和 AutoDL 差在哪

| | AutoDL 一类公有租赁 | surplusdsz |
| --- | --- | --- |
| 用户 | 公开注册、付费 | 邀请码，熟人小圈 |
| 机器 | 平台机房 | 各人自己的机器 |
| 占用 | 即时开通 / 按量计费 | 日历预约 + 报备批准 |
| 接入 | 平台统一发实例 | 先人工约定，后续自动给 SSH |
| 激励 | 钱 | 先靠人情；积分是后续 |

---

## 角色

| 角色 | 谁 | 能做什么 |
| --- | --- | --- |
| 使用者 | 需要算力的人 | 浏览机器、按日历预约、看自己的预约 |
| 机主 | 出机器 / Token 的人 | 上架、设可用性、审批预约 |
| 管理员 | 圈子里管站的人 | 发邀请码、处理账号、看全局预约 |

一个人可以同时是机主和使用者。

---

## 核心流程

```mermaid
sequenceDiagram
    participant User as 使用者
    participant Site as surplusdsz
    participant Host as 机主

    User->>Site: 用邀请码注册 / 登录
    User->>Site: 选机器，在日历上选时段
    Site->>Site: 检查窗口与冲突
    User->>Site: 提交报备
    Site->>Host: 待审批预约
    Host->>Site: 批准或拒绝
    alt 批准
        Site->>User: 预约生效，日历占用
        Note over User,Host: Phase 2：展示 SSH 命令
    else 拒绝或取消
        Site->>User: 时段释放
    end
```

默认路径是「先报备、再批准」。机主可以把某台机器改成**自动通过**（适合自己完全信任的小范围）。

同一台机器、同一时间，只允许一个**已批准**的预约。待审批预约可以先占位，避免两人同时交同一时段；超时未批则释放。

---

## 资源怎么建模

两类资源不要混成一张表硬套日历。

### 机器（CPU / GPU）

按**时间段占用**。字段大致包括：名称、位置（宿舍/实验室，仅圈内可见）、CPU、内存、GPU 型号与数量、磁盘、系统、备注、时区（默认 `Asia/Shanghai`）、是否需要审批。

每台机器有：

- **可用性窗口**：例如工作日 22:00–08:00、周末全天。预约必须落在窗口内。
- **预约日历**：已批准 / 待审批 / 已取消 用不同状态展示。

### Token（API Key 一类）

按**额度或有效期**，不是占整机。例如共享一个模型 API 的月额度。日历是可选的（「这段时间我要用这笔额度」），主模型是配额，不是互斥锁。

Phase 1 以机器预约为主，Token 先留数据形状，页面可以后做。

---

## 技术栈

已选定，后续实现按这一套走。

| 层 | 选择 | 用途 |
| --- | --- | --- |
| 前端 | Next.js（App Router）+ TypeScript | 页面、日历交互 |
| UI | Tailwind CSS + shadcn/ui | 熟人站，先干净好用 |
| 日历 | FullCalendar（或同等 React 日历） | 按机器展示周/日视图 |
| 后端 | FastAPI + Pydantic v2 | REST API、校验、权限 |
| ORM / 迁移 | SQLAlchemy 或 SQLModel + Alembic | 表结构版本化 |
| 鉴权 | JWT；邀请码注册 | 不对接校园统一认证（除非以后要加） |
| 数据库 | PostgreSQL | 预约时段用范围类型 + 排斥约束更稳 |
| 部署（以后） | Docker Compose | 前端、后端、Postgres 一起起 |

时区统一按 `Asia/Shanghai` 存、算、展示，避免「约的是晚上十点、存成 UTC 对不上」。

预约冲突：应用层校验 + 数据库约束双保险。PostgreSQL 可用 `tstzrange` + `EXCLUDE USING gist`，保证同一机器上已批准预约不相交。

---

## 目标仓库结构

工程搭起来之后预期是这样。**现在不要创建这些目录**，只把约定写在这里。

```text
surp/
├── README.md                 ← 你正在看的这份
├── docker-compose.yml        ← 以后：web / api / db
├── .env.example
├── frontend/                 ← Next.js App Router
│   ├── app/
│   ├── components/
│   └── lib/                  ← API client、日期工具
└── backend/                  ← FastAPI
    ├── app/
    │   ├── api/v1/           ← 路由
    │   ├── models/
    │   ├── schemas/
    │   └── services/         ← 冲突检测、审批
    └── alembic/
```

前后端分开部署、用 REST 通信。Next.js 不直接连数据库，避免权限和校验散两处。

---

## 数据模型草案

名称可在实现时微调，关系不要变。

```text
users
  id, email, display_name, role, hashed_password, created_at

invites
  id, code, created_by, used_by, expires_at

machines
  id, owner_id, name, kind (cpu|gpu|token), specs (jsonb),
  location, timezone, auto_approve, is_active

availability_windows
  id, machine_id, rrule 或 weekday+start+end, timezone

bookings
  id, machine_id, renter_id, start_at, end_at,
  status (pending|approved|rejected|cancelled|completed),
  note, decided_by, decided_at

# 以后
ssh_profiles     机器维度的用户、端口、跳板说明；批准后拼命令
credits          积分流水（谁因上机/预约获得或消耗）
server_schedules 机主计划开机/可服务的时刻表（和预约窗口可分开）
```

`bookings.status` 流转：

```text
pending ──批准──► approved ──结束──► completed
   │                  │
   │拒绝              │取消
   ▼                  ▼
rejected          cancelled
```

---

## 后端 API

前缀：`/api/v1`。鉴权：除登录/注册外带 JWT。

| 模块 | 方法 | 路径 | 说明 |
| --- | --- | --- | --- |
| 鉴权 | `POST` | `/auth/register` | 邀请码 + 邮箱 + 密码 |
| | `POST` | `/auth/login` | 发 JWT |
| | `GET` | `/auth/me` | 当前用户 |
| 邀请 | `POST` | `/invites` | 管理员生成邀请码 |
| 机器 | `GET` | `/machines` | 目录（可按 GPU / 空闲筛） |
| | `POST` | `/machines` | 机主上架 |
| | `GET` | `/machines/{id}` | 详情 + 近期日历 |
| | `PATCH` | `/machines/{id}` | 改规格、自动批准、下架 |
| 窗口 | `GET/PUT` | `/machines/{id}/availability` | 可预约时段 |
| 预约 | `GET` | `/bookings` | 我的预约 / 机主待办 |
| | `POST` | `/bookings` | 提交报备（冲突则 409） |
| | `POST` | `/bookings/{id}/approve` | 机主批准 |
| | `POST` | `/bookings/{id}/reject` | 机主拒绝 |
| | `POST` | `/bookings/{id}/cancel` | 使用者或机主取消 |

错误约定：校验失败 `422`，无权限 `403`，时段冲突 `409`。响应用统一 JSON：`{ "detail": "..." }` 或 Pydantic 校验体。

---

## 前端页面

| 路径（建议） | 谁用 | 内容 |
| --- | --- | --- |
| `/login`、`/register` | 所有人 | 登录；邀请码注册 |
| `/` 或 `/machines` | 使用者 | 机器卡片列表：GPU、是否需审批、下一空档 |
| `/machines/[id]` | 使用者 | 规格 + 周视图日历 + 提交预约（附备注） |
| `/bookings` | 使用者 | 我的预约状态 |
| `/host/machines` | 机主 | 上架 / 编辑 / 可用性窗口 |
| `/host/inbox` | 机主 | 待审批列表，一键批准/拒绝 |
| `/admin/invites` | 管理员 | 生成邀请码 |

日历是产品中心：空闲、待审批、已占用要一眼能分清。提交前再打一次冲突检查，避免只靠后端报错。

---

## 关键产品决策

写在这里是为了以后开发时少争论。要改，先改文档再改代码。

1. **封闭邀请码。** 不做公开注册，暂不接校园 SSO。
2. **默认需要机主批准。** 单机可开「自动通过」。
3. **已批准预约互斥。** 同一机器同一时间只能有一个 approved。
4. **不做支付。** 积分是 Phase 3 的账本，不挡 Phase 1。
5. **SSH 不进 Phase 1。** 批准后先展示机主填写的「如何连接」纯文本；自动拼 `ssh` 命令放 Phase 2。
6. **中国时区。** 存储带时区时间，界面按上海时区。
7. **Token 与机器分模型。** Phase 1 优先把 GPU/CPU 日历做稳。

---

## 分阶段路线图

### Phase 0 — 文档与仓库

- [x] 本 README（产品说明 + 实现蓝图）
- [ ] `git init`，把本目录做成仓库

### Phase 1 — 能约、能批、不撞车

- [ ] FastAPI 骨架 + Postgres + 迁移
- [ ] 邀请码注册 / 登录
- [ ] 机器上架与目录
- [ ] 可用性窗口
- [ ] 按机器的预约日历
- [ ] 报备提交 + 机主审批
- [ ] 时段冲突检测（应用层 + 数据库）
- [ ] Next.js 对应页面

### Phase 2 — 批准后给出连接方式

- [ ] 机器上的 SSH 档案（用户、端口、跳板、备注）
- [ ] 预约批准后展示可复制的 `ssh` 命令
- [ ] （可选）预约到期前提醒

### Phase 3 — 积分奖励

- [ ] 积分账户与流水
- [ ] 上机贡献、履约、爽约怎么加减（规则另开一页讨论）
- [ ] 目录里展示积分，仍不接真钱

### Phase 4 — 时刻表与更完整的跟踪

- [ ] 服务器计划运行时刻表（和预约窗口分开：什么时候机器是开着的）
- [ ] 预约全生命周期跟踪（开始、延长、提前结束、no-show）
- [ ] （可选）机主手动标记「这台现在在线」

---

## v1 明确不做

这些容易把第一版拖死，先砍掉：

- 支付、发票、对公结算
- Kubernetes、自动发容器、和 AutoDL 一样的实例编排
- GPU 利用率探针、自动发现闲置卡
- 公网任意注册、社交登录
- 即时聊天（有事用微信）
- 移动端独立 App（Web 能用即可）

---

## 日后本地怎么跑

以下命令是占位，**现在跑不起来**。工程初始化后再改成真实步骤。

```bash
# 数据库
docker compose up -d db

# 后端（backend/）
uvicorn app.main:app --reload --port 8000

# 前端（frontend/）
npm run dev
```

环境变量以后放 `.env.example`：`DATABASE_URL`、`JWT_SECRET`、前后端 origin。

---

## 许可与圈子

内部熟人项目，默认不对外开源协议、不公开部署。邀请码即准入。
