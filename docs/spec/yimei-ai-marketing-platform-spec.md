# YIMEI — AI 医美新媒体营销平台 技术规格说明书

| 项目 | 内容 |
|---|---|
| 产品名称 | YIMEI（医美 AI 营销平台） |
| 版本 | 0.1.0-SPEC |
| 状态 | Draft（基于 PRD v0.3.0-MVP） |
| 撰写日期 | 2026-06-16 |
| 负责人 | Engineering |

---

## 1. Overview & Context

### 1.1 Product Summary

YIMEI 是面向医美垂直领域的 AI 驱动新媒体营销平台，MVP 聚焦三大能力：

1. **AI 内容矩阵**：基于机构卖点、医生 IP、项目特性，自动生成短视频脚本、图文文案。
2. **抖音私域运营**：通过抖音官方 Open API（主路径）+ RPA fallback，实现私信自动回复、留资提取、客户分层与触达。
3. **人机协同合规审核**：AI 生成内容先经自动风险扫描，再按风险等级决定自动放行或人工审核，满足医疗广告法规要求。

### 1.2 Tech Stack

| 层级 | 技术选型 | 说明 |
|---|---|---|
| 前端 | Next.js 14 (App Router) + Tailwind CSS + shadcn/ui | 单页管理后台，CSR/SSR 混合，支持看板、内容库、审核工作台 |
| 后端 | Python 3.11 + FastAPI | 选型理由：① AI/ML 生态丰富（LangChain/LangGraph 优先支持 Python）；② 团队主流 LLM 集成示例以 Python 为主；③ 异步原生支持，适合 SSE 流式输出与抖音 Webhook |
| AI Agent | LangChain + LangGraph | 可编排的多节点 Agent 工作流；支持 RAG、状态持久化、人机协同中断 |
| LLM | OpenAI-compatible API | 通过统一接口兼容 Azure OpenAI / 国内合规大模型（如文心、通义） |
| Vector DB | Qdrant | 卖点库、FAQ、合规知识库的语义检索 |
| 数据库 | PostgreSQL 15+ | 主业务数据，JSONB 支持灵活内容结构 |
| 缓存/队列 | Redis | 任务队列、限流、会话缓存；Celery/ARQ 执行任务 |
| 部署 | Docker Compose | 私有部署；后续可迁移 Kubernetes |
| 外部集成 | 抖音 Open API（主）、RPA fallback（Playwright/Selenium） | 私信、评论、发布、授权 |

### 1.3 Constraints

- **合规约束**：所有 AI 生成内容必须记录生成来源、审核状态、人工审核日志；高风险内容禁止自动发布。
- **平台约束**：MVP 仅支持抖音；小红书/快手/视频号预留扩展接口但不在 MVP 实现。
- **部署约束**：MVP 为单租户私有部署（Docker Compose），不实现多租户 SaaS 隔离。
- **数据约束**：用户手机号、微信、抖音 Open ID 等敏感信息必须加密存储。
- **API 约束**：抖音 Open API 权限以实际申请结果为准；RPA fallback 作为降级方案保留。

---

## 2. Architecture

### 2.1 System Components

```mermaid
graph TB
    subgraph Frontend["Frontend (Next.js 14)"]
        A[管理后台]
        B[内容编辑器]
        C[审核工作台]
        D[客户管理]
    end

    subgraph Backend["Backend (FastAPI)"]
        E[API Gateway]
        F[Auth & Users]
        G[Content Service]
        H[Audit Service]
        I[Douyin Integration Service]
        J[Lead Service]
        K[Scheduler Service]
        L[AI Agent Orchestrator<br/>LangGraph]
    end

    subgraph Data["Data Layer"]
        M[(PostgreSQL)]
        N[(Qdrant)]
        O[(Redis)]
    end

    subgraph Workers["Workers"]
        P[Celery Worker<br/>内容生成/发布/私信同步]
    end

    subgraph External["External"]
        Q[抖音 Open API]
        R[RPA fallback]
        S[LLM API]
        T[企微/飞书通知]
    end

    A --> E
    B --> G
    C --> H
    D --> J
    E --> F
    E --> G
    E --> H
    E --> I
    E --> J
    E --> K
    G --> L
    H --> L
    I --> Q
    I -.fallback.-> R
    L --> S
    L --> N
    G --> M
    H --> M
    I --> M
    J --> M
    K --> M
    K --> P
    P --> I
    P --> J
    O --> P
    O --> E
```

### 2.2 Data Flow

#### 2.2.1 内容生成与审核流程

1. 用户在管理后台选择项目/卖点/风格，提交生成请求。
2. `Content Service` 将请求投递到 Celery Worker。
3. Worker 调用 `AI Agent Orchestrator`（LangGraph）执行：
   - `retrieve_context`：从 Qdrant 检索相关卖点、合规规则、历史优质内容。
   - `generate_scripts`：生成 3-5 条短视频脚本。
   - `split_image_text`（可选）：将脚本拆分为 3-9 张图文的文案。
   - `compliance_check`：自动风险扫描，输出风险等级与命中词。
4. 结果写入 `content_pool`/`content_versions`，状态为 `pending_audit`（高风险）或 `approved`（低风险自动放行）。
5. 高风险内容进入 `审核工作台`，人工审核后更新为 `approved`/`rejected`。
6. 已审核内容进入可发布池，等待发布计划或手动发布。

#### 2.2.2 抖音私信自动回复流程

1. 抖音 Open API 推送私信事件到 `/webhooks/douyin/message`。
2. `Douyin Integration Service` 校验签名，解析消息，写入 `conversations`/`messages`。
3. 若用户消息命中 FAQ 或可被自动回复：
   - 调用 `AI Agent Orchestrator` 的 `faq_answer` 节点生成回复。
   - 经 `compliance_check` 节点校验后，通过抖音 API 发送；API 失败则投递 RPA Worker。
4. 若需人工介入（复杂问题/高风险/留资）：
   - 创建 `lead` 记录，更新 `customer_scores`。
   - 触发企微/飞书通知给咨询师。
5. 私信中的手机号/微信/意向项目通过 LLM + 正则提取，写入 `leads`。

#### 2.2.3 发布计划流程

1. 运营人员在管理后台设置账号、频次、时间段。
2. `Scheduler Service` 按 cron 从已审核内容池中选择内容。
3. 生成 `publish_schedules` 记录，状态 `scheduled`。
4. 到发布时间，Worker 调用抖音 API 发布；失败则 RPA fallback 或标记 `failed` 并告警。

### 2.3 AI Agent Architecture (LangGraph)

LangGraph 作为中央编排器，每个请求对应一个 StateGraph：

- **持久化**：使用 PostgreSQL 作为 checkpointer 后端（LangGraph `PostgresSaver`）。
- **中断节点**：`compliance_check` 后若风险等级为 `high`，通过 `interrupt` 机制暂停，等待人工审核后 `resume`。
- **流式输出**：脚本生成节点通过 FastAPI SSE 向前端推送 token。
- **可观测性**：每个节点记录输入、输出、耗时、token 消耗到 `audit_records`。

### 2.4 Douyin API & RPA Fallback

| 能力 | 主路径（抖音 Open API） | Fallback（RPA） |
|---|---|---|
| 账号授权 | OAuth 2.0 授权码流程 | 扫码登录 + Cookie 持久化 |
| 私信接收 | Webhook 事件推送 | Playwright 定时轮询网页版/创作者中心 |
| 私信发送 | `message/send` | RPA 模拟网页私信发送 |
| 评论获取 | Webhook / 列表接口 | 轮询视频详情页 |
| 内容发布 | 视频/图文发布接口 | 模拟发布流程 |
| 留资卡片 | 企业号私信卡片 API | 文案中引导留资 |

**Fallback 策略**：
- 当抖音 API 返回 401/403/429 或超时 > 5 秒时，记录失败并尝试 RPA。
- RPA 任务进入独立队列，带重试与熔断；连续失败 5 次后暂停并告警。

---

## 3. Data Model

### 3.1 Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ organizations : belongs_to
    organizations ||--o{ projects : has
    projects ||--o{ selling_points : has
    projects ||--o{ content_pool : produces
    content_pool ||--o{ content_versions : has
    content_pool ||--o{ audit_records : audited_by
    content_pool ||--o{ publish_schedules : scheduled_in
    organizations ||--o{ compliance_word_bank : owns
    organizations ||--o{ douyin_accounts : owns
    organizations ||--o{ conversations : has
    conversations ||--o{ messages : contains
    organizations ||--o{ leads : has
    leads ||--|| customers : is
    customers ||--o{ customer_scores : has
    users ||--o{ audit_records : reviews
```

### 3.2 Tables / Entities

#### `users`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK → organizations | 单个用户归属一个机构 |
| email | VARCHAR(255) UNIQUE | 登录账号 |
| hashed_password | VARCHAR(255) | bcrypt |
| role | VARCHAR(50) | `admin` / `operator` / `reviewer` / `consultant` |
| name | VARCHAR(100) | |
| avatar_url | TEXT | nullable |
| is_active | BOOLEAN | default true |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `organizations`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| name | VARCHAR(255) | 机构名称 |
| industry | VARCHAR(100) | default `medical_beauty` |
| settings | JSONB | 发布设置、通知设置、AI 模型配置 |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `projects`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| name | VARCHAR(255) | 项目名称，如「瘦脸针」 |
| category | VARCHAR(100) | 项目分类 |
| target_audience | TEXT | 目标人群 |
| tone | VARCHAR(50) | 默认风格：professional / grass / science |
| status | VARCHAR(50) | `active` / `archived` |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `selling_points`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| project_id | UUID FK | |
| organization_id | UUID FK | |
| title | VARCHAR(255) | 卖点标题 |
| content | TEXT | 卖点详情 |
| type | VARCHAR(50) | `project` / `doctor` / `institution` |
| tags | TEXT[] | 用于向量检索 |
| embedding_vector | VECTOR(1536) | 由 pgvector 或 Qdrant 存储；此处记录引用 ID |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

> 注：向量实际存储在 Qdrant，表中保留 `qdrant_point_id` 作为外键引用。

#### `content_pool`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| project_id | UUID FK | nullable |
| type | VARCHAR(50) | `short_video_script` / `image_text_copy` / `live_script` / `dm_script` |
| title | VARCHAR(500) | 内容标题 |
| status | VARCHAR(50) | `draft` / `pending_audit` / `approved` / `rejected` / `published` / `archived` |
| current_version_id | UUID FK → content_versions | 当前生效版本 |
| risk_level | VARCHAR(20) | `low` / `medium` / `high` |
| generated_by | VARCHAR(50) | `ai` / `manual` |
| created_by | UUID FK → users | |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `content_versions`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| content_id | UUID FK → content_pool | |
| version_number | INT | 从 1 开始递增 |
| payload | JSONB | 完整内容结构（脚本/图文数组/话术） |
| raw_llm_output | JSONB | LLM 原始输出，用于回溯 |
| metadata | JSONB | 模型、token 数、生成耗时、使用卖点 ID 等 |
| status | VARCHAR(50) | `draft` / `pending_audit` / `approved` / `rejected` |
| created_at | TIMESTAMPTZ | |

**`payload` 示例（短视频脚本）**：

```json
{
  "format": "short_video_script",
  "scripts": [
    {
      "title": "瘦脸针真的适合你吗？",
      "hook": "很多人打完瘦脸针反而脸凹了...",
      "body": "...",
      "cta": "私信我获取脸型评估表",
      "duration_seconds": 45,
      "disclaimer": "效果因人而异，需专业医生评估"
    }
  ]
}
```

#### `audit_records`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| content_id | UUID FK → content_pool | |
| version_id | UUID FK → content_versions | |
| audit_type | VARCHAR(50) | `ai_scan` / `human_review` |
| risk_level | VARCHAR(20) | `low` / `medium` / `high` |
| result | VARCHAR(50) | `passed` / `rejected` / `needs_modification` |
| hit_words | JSONB | 命中的敏感词及位置 `[{word, position, category}]` |
| suggestions | TEXT | 修改建议 |
| reviewer_id | UUID FK → users | 人工审核时必填 |
| reviewed_at | TIMESTAMPTZ | |
| created_at | TIMESTAMPTZ | |

#### `compliance_word_bank`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | nullable（系统默认词库 organization_id 为 NULL） |
| word | VARCHAR(255) | 敏感词 |
| category | VARCHAR(50) | `absolute` / `efficacy_promise` / `fake_before_after` / `high_risk` / `forbidden` |
| risk_weight | INT | 1-100，用于风险评分 |
| action | VARCHAR(50) | `block` / `flag` / `replace` |
| replacement | VARCHAR(255) | nullable，建议替换词 |
| created_at | TIMESTAMPTZ | |

#### `douyin_accounts`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| open_id | VARCHAR(255) | 抖音 Open ID |
| account_name | VARCHAR(255) | 账号昵称 |
| avatar_url | TEXT | |
| access_token | TEXT | AES-256-GCM 加密 |
| refresh_token | TEXT | AES-256-GCM 加密 |
| token_expires_at | TIMESTAMPTZ | |
| scopes | TEXT[] | 授权权限列表 |
| status | VARCHAR(50) | `active` / `expired` / `revoked` |
| auth_method | VARCHAR(50) | `api` / `rpa` |
| rpa_credentials | JSONB | RPA Cookie/账号信息（加密） |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `conversations`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| douyin_account_id | UUID FK → douyin_accounts | |
| platform | VARCHAR(50) | default `douyin` |
| external_user_id | VARCHAR(255) | 抖音用户 Open ID |
| external_user_name | VARCHAR(255) | 昵称（加密存储） |
| source | VARCHAR(50) | `private_message` / `comment` / `lead_card` |
| status | VARCHAR(50) | `open` / `closed` / `escalated` |
| last_message_at | TIMESTAMPTZ | |
| created_at | TIMESTAMPTZ | |

#### `messages`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| conversation_id | UUID FK | |
| direction | VARCHAR(20) | `inbound` / `outbound` |
| message_type | VARCHAR(50) | `text` / `image` / `video` / `card` |
| content | TEXT | 文本内容（inbound 保留 90 天可审计） |
| raw_payload | JSONB | 抖音原始消息体 |
| sent_by | VARCHAR(50) | `user` / `ai` / `human` |
| ai_run_id | UUID FK | 关联 AI Agent run |
| is_compliant | BOOLEAN | AI 回复是否通过合规校验 |
| created_at | TIMESTAMPTZ | |

#### `leads`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| conversation_id | UUID FK | nullable |
| customer_id | UUID FK → customers | nullable |
| project_id | UUID FK | nullable，意向项目 |
| source | VARCHAR(50) | `private_message` / `comment` / `manual` |
| contact_info | JSONB | `{phone, wechat, name}`，手机号/微信加密 |
| intent_signals | JSONB | `[{type, value, confidence}]` |
| status | VARCHAR(50) | `new` / `contacted` / `qualified` / `converted` / `lost` |
| assigned_to | UUID FK → users | 分配给咨询师 |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `customers`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| external_user_id | VARCHAR(255) | 抖音 Open ID |
| name | VARCHAR(255) | 昵称或留资姓名 |
| phone | VARCHAR(255) | 加密 |
| wechat | VARCHAR(255) | 加密 |
| tags | TEXT[] | 系统标签 + 人工标签 |
| first_contact_at | TIMESTAMPTZ | |
| last_contact_at | TIMESTAMPTZ | |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

#### `customer_scores`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| customer_id | UUID FK | |
| score | INT | 0-100 |
| tier | VARCHAR(50) | `high` / `medium` / `low` / `new` |
| factors | JSONB | 打分因子 `[{factor, weight, score}]` |
| calculated_at | TIMESTAMPTZ | |
| created_at | TIMESTAMPTZ | |

#### `publish_schedules`

| Field | Type | Notes |
|---|---|---|
| id | UUID PK | |
| organization_id | UUID FK | |
| content_id | UUID FK → content_pool | |
| douyin_account_id | UUID FK → douyin_accounts | |
| scheduled_at | TIMESTAMPTZ | |
| status | VARCHAR(50) | `scheduled` / `publishing` / `published` / `failed` / `cancelled` |
| publish_result | JSONB | 返回的发布链接/失败原因 |
| published_by | VARCHAR(50) | `auto` / `manual` |
| created_at | TIMESTAMPTZ | |
| updated_at | TIMESTAMPTZ | |

### 3.3 Relationships Summary

| Parent | Child | Type | On Delete |
|---|---|---|---|
| organizations | users | 1:N | CASCADE |
| organizations | projects | 1:N | CASCADE |
| organizations | content_pool | 1:N | CASCADE |
| organizations | douyin_accounts | 1:N | CASCADE |
| organizations | conversations | 1:N | CASCADE |
| organizations | leads | 1:N | CASCADE |
| organizations | customers | 1:N | CASCADE |
| organizations | compliance_word_bank | 1:N | CASCADE |
| projects | selling_points | 1:N | CASCADE |
| content_pool | content_versions | 1:N | CASCADE |
| content_pool | audit_records | 1:N | CASCADE |
| content_pool | publish_schedules | 1:N | SET NULL |
| customers | customer_scores | 1:N | CASCADE |
| conversations | messages | 1:N | CASCADE |
| conversations | leads | 1:0..1 | SET NULL |

---

## 4. API Design

### 4.1 Content Generation

#### `POST /api/v1/contents/generate`

生成短视频脚本或图文文案。

**Request:**

```json
{
  "project_id": "uuid",
  "selling_point_ids": ["uuid"],
  "content_type": "short_video_script",
  "tone": "grass",
  "count": 3,
  "style_hints": ["医生IP", "避坑科普"],
  "auto_split_image_text": false
}
```

**Response (202 Accepted):**

```json
{
  "task_id": "uuid",
  "status": "queued",
  "estimated_seconds": 30
}
```

#### `GET /api/v1/contents/{content_id}`

**Response:**

```json
{
  "id": "uuid",
  "type": "short_video_script",
  "title": "瘦脸针真的适合你吗？",
  "status": "pending_audit",
  "risk_level": "medium",
  "current_version": {
    "version_number": 1,
    "payload": { ... },
    "metadata": { "model": "gpt-4o", "tokens": 1240, "duration_ms": 8200 }
  },
  "audit_records": [ ... ],
  "created_at": "2026-06-16T10:00:00Z"
}
```

#### `POST /api/v1/contents/{content_id}/split-image-text`

将脚本拆分为图文文案。

**Request:**

```json
{
  "image_count": 5,
  "tone": "professional"
}
```

**Response (202 Accepted):**

```json
{
  "task_id": "uuid",
  "status": "queued"
}
```

#### `POST /api/v1/contents/{content_id}/versions/{version_id}/edit`

人工编辑并保存为新版本。

**Request:**

```json
{
  "payload": { ... },
  "change_note": "去掉绝对化用语"
}
```

**Response:**

```json
{
  "version_id": "uuid",
  "version_number": 2,
  "status": "pending_audit"
}
```

### 4.2 Audit Workflow

#### `GET /api/v1/audit/queue`

查询待审核内容。

**Query params:** `status=pending_audit&risk_level=high&page=1&size=20`

**Response:**

```json
{
  "items": [
    {
      "content_id": "uuid",
      "title": "...",
      "type": "short_video_script",
      "risk_level": "high",
      "ai_audit": {
        "hit_words": [{"word": "保证", "category": "absolute", "position": 45}],
        "suggestions": "建议改为『多数用户反馈』"
      },
      "submitted_at": "2026-06-16T10:00:00Z"
    }
  ],
  "total": 42
}
```

#### `POST /api/v1/audit/{content_id}/review`

人工审核。

**Request:**

```json
{
  "version_id": "uuid",
  "result": "approved",
  "comment": "已确认修改",
  "hit_words_checked": ["保证"]
}
```

**Response:**

```json
{
  "audit_record_id": "uuid",
  "content_id": "uuid",
  "status": "approved"
}
```

### 4.3 Douyin Private Message Handling

#### `POST /webhooks/douyin/message`

抖音私信 Webhook。

**Headers:** `X-Douyin-Signature: <hmac_sha256>`

**Request:**

```json
{
  "event": "message.receive",
  "account_open_id": "...",
  "sender": { "open_id": "...", "nickname": "..." },
  "message": {
    "message_id": "...",
    "type": "text",
    "content": "瘦脸针多少钱？"
  },
  "timestamp": 1718524800
}
```

**Response:** `200 OK`（必须快速返回，异步处理）

#### `POST /api/v1/douyin/accounts/{account_id}/send-message`

人工/系统发送私信。

**Request:**

```json
{
  "external_user_id": "...",
  "message_type": "text",
  "content": "您好，具体方案需要医生面诊后评估...",
  "bypass_compliance": false
}
```

**Response:**

```json
{
  "message_id": "uuid",
  "status": "sent",
  "delivered_at": "2026-06-16T10:00:00Z"
}
```

#### `GET /api/v1/conversations`

**Query params:** `status=open&assigned_to=me&page=1&size=20`

**Response:**

```json
{
  "items": [
    {
      "id": "uuid",
      "external_user_name": "用户***",
      "last_message": "瘦脸针多少钱？",
      "last_message_at": "2026-06-16T10:00:00Z",
      "status": "open",
      "unread_count": 1,
      "customer_tier": "high"
    }
  ],
  "total": 128
}
```

### 4.4 Lead Management

#### `GET /api/v1/leads`

**Response:**

```json
{
  "items": [
    {
      "id": "uuid",
      "customer_id": "uuid",
      "customer_name": "李**",
      "phone_masked": "138****1234",
      "project_name": "瘦脸针",
      "tier": "high",
      "score": 85,
      "status": "new",
      "assigned_to": { "id": "uuid", "name": "王咨询师" },
      "created_at": "2026-06-16T10:00:00Z"
    }
  ],
  "total": 56
}
```

#### `POST /api/v1/leads/{lead_id}/assign`

**Request:**

```json
{
  "user_id": "uuid"
}
```

**Response:** `{ "status": "assigned" }`

#### `POST /api/v1/leads/{lead_id}/status`

**Request:**

```json
{
  "status": "qualified",
  "comment": "已电话确认意向"
}
```

### 4.5 Publishing Schedule

#### `POST /api/v1/publish-schedules`

**Request:**

```json
{
  "content_id": "uuid",
  "douyin_account_id": "uuid",
  "scheduled_at": "2026-06-17T09:00:00Z",
  "published_by": "auto"
}
```

**Response:**

```json
{
  "schedule_id": "uuid",
  "status": "scheduled"
}
```

#### `GET /api/v1/publish-schedules`

**Query params:** `start=2026-06-01&end=2026-06-30&account_id=uuid`

**Response:**

```json
{
  "items": [
    {
      "id": "uuid",
      "content_title": "...",
      "scheduled_at": "2026-06-17T09:00:00Z",
      "status": "scheduled",
      "account_name": "XX医美官方号"
    }
  ]
}
```

#### `POST /api/v1/publish-schedules/auto-generate`

根据内容池和账号设置自动生成发布计划。

**Request:**

```json
{
  "douyin_account_id": "uuid",
  "start_date": "2026-06-17",
  "end_date": "2026-06-23",
  "frequency_per_day": 2,
  "time_slots": ["09:00", "19:00"]
}
```

**Response:**

```json
{
  "generated_count": 14,
  "schedule_ids": ["uuid", ...]
}
```

---

## 5. AI Agent Design

### 5.1 LangGraph State Schema

```python
class AgentState(TypedDict):
    # 输入
    organization_id: str
    project_id: Optional[str]
    selling_point_ids: List[str]
    content_type: str  # short_video_script | image_text_copy | live_script | dm_script
    tone: str
    style_hints: List[str]
    user_input: Optional[str]

    # 检索上下文
    retrieved_selling_points: List[dict]
    retrieved_faqs: List[dict]
    compliance_rules: List[dict]

    # 生成结果
    generated_content: Optional[dict]
    split_result: Optional[dict]

    # 合规
    compliance_result: Optional[dict]
    risk_level: Optional[str]  # low | medium | high
    hit_words: List[dict]

    # FAQ 回复
    faq_question: Optional[str]
    faq_answer: Optional[str]

    # 控制
    status: str  # running | awaiting_human_audit | completed | failed
    error: Optional[str]
    token_usage: dict
    audit_record_id: Optional[str]
```

### 5.2 LangGraph Nodes

```mermaid
graph LR
    A[retrieve_context] --> B{content_type?}
    B -->|script| C[generate_scripts]
    B -->|image_text| D[split_image_text]
    B -->|faq| E[faq_answer]
    C --> F[compliance_check]
    D --> F
    E --> F
    F --> G{risk_level?}
    G -->|high| H[interrupt_human_audit]
    G -->|medium| I[conditional_auto_approve]
    G -->|low| J[finalize]
    H --> K[human_review_callback]
    K --> F
    I --> J
    J --> L[save_content]
```

#### `retrieve_context`

- 输入：项目 ID、卖点 ID、内容类型。
- 行为：
  - 从 Qdrant 检索 Top-K 相关卖点（`selling_points` collection）。
  - 若是 FAQ，检索 `faq` collection。
  - 加载当前组织的 `compliance_word_bank` 到 state。
- 输出：填充 `retrieved_selling_points`、`retrieved_faqs`、`compliance_rules`。

#### `generate_scripts`

- 输入：state + LLM。
- Prompt 模板关键约束：
  - 必须包含医疗免责声明。
  - 禁用绝对化用语和疗效承诺。
  - 输出 JSON 数组，每条脚本含 `title` / `hook` / `body` / `cta` / `duration_seconds` / `disclaimer`。
- 输出：`generated_content`。

#### `split_image_text`

- 输入：脚本内容。
- 行为：将脚本拆分为 3-9 张图文，每张含 `image_prompt` / `caption` / `hashtags`。
- 输出：`split_result`。

#### `faq_answer`

- 输入：用户私信文本。
- 行为：
  - 判断是否需要人工介入（复杂/敏感/未命中 FAQ）。
  - 若可自动回复，基于 FAQ + 卖点生成回复。
- 输出：`faq_answer`、`status`。

#### `compliance_check`

- 输入：生成的文本。
- 行为：
  1. 规则引擎：Trie 树匹配敏感词库。
  2. LLM 二次校验：识别语义级违规（如隐含疗效承诺）。
  3. 计算风险分：Σ(hit_word_weight × frequency)。
- 输出：`risk_level`、`hit_words`、`suggestions`。

#### `interrupt_human_audit`

- 当 `risk_level == high` 时，调用 LangGraph `interrupt`，保存 checkpoint。
- 前端通过 SSE 或轮询感知 `awaiting_human_audit`。
- 人工审核通过后 `resume`，重新进入 `compliance_check` 或 `finalize`。

### 5.3 Prompt Engineering Guidelines

- 使用 system prompt 固定角色和约束（医美运营专家、合规审查员）。
- 使用 few-shot 示例提升输出稳定性。
- 输出格式强制 JSON，配合 `pydantic` 模型校验；失败时触发 3 次 self-repair。
- 所有 prompt 版本化管理，存储在 `prompts/` 目录，支持热更新。

---

## 6. Compliance Workflow

### 6.1 流程图

```mermaid
flowchart TD
    A[内容生成] --> B{命中禁用词?}
    B -->|是| C[风险等级 high]
    B -->|否| D[LLM 语义风险评分]
    D --> E{评分}
    E -->|>=70| C
    E -->|40-69| F[风险等级 medium]
    E -->|<40| G[风险等级 low]
    C --> H[强制人工审核]
    F --> I{组织配置}
    I -->|自动放行 medium| J[approved]
    I -->|人工复核 medium| H
    G --> J
    H --> K{审核结果}
    K -->|通过| J
    K -->|驳回| L[rejected]
    K -->|需修改| M[打回编辑]
    M --> A
```

### 6.2 风险评分规则

| 风险等级 | 分数区间 | 处理策略 |
|---|---|---|
| low | 0-39 | 自动放行，记录审计日志 |
| medium | 40-69 | 默认自动放行；组织可配置为人工复核 |
| high | 70-100 | 强制人工审核 |

### 6.3 敏感词分类

| 类别 | 示例 | 处理 |
|---|---|---|
| absolute | 最好、第一、100%、保证 | block / flag |
| efficacy_promise | 根治、永不反弹、立竿见影 | block |
| fake_before_after | 术前术后对比暗示 | flag |
| high_risk | 无副作用、零风险 | block |
| forbidden | 未经审批的药品/器械宣称 | block |

### 6.4 审计历史

每条内容保留完整审计链：

- AI 初审记录（模型、分数、命中词、建议）。
- 人工审核记录（审核人、时间、结果、批注）。
- 修改后重新审核记录。

---

## 7. Security & Privacy

### 7.1 API Token Storage

- 抖音 `access_token` / `refresh_token`、RPA 账号密码使用 **AES-256-GCM** 加密存储。
- 加密密钥通过环境变量 `ENCRYPTION_KEY` 注入，禁止硬编码。
- Token 自动刷新：
  - 后台任务在到期前 1 小时刷新。
  - 刷新失败连续 3 次后标记账号 `expired` 并通知管理员。

### 7.2 Data Encryption

| 数据类型 | 存储方式 |
|---|---|
| 手机号 | AES-256-GCM |
| 微信 ID | AES-256-GCM |
| 抖音 Open ID | 明文（业务必需）但受访问控制 |
| 私信内容 | 明文存储 90 天用于审计，到期自动清理或归档加密 |
| 密码 | bcrypt |

### 7.3 Audit Logging

- 所有敏感操作写入 `audit_logs` 表：
  - 用户登录/登出
  - 内容生成、编辑、审核
  - 私信发送
  - 客户信息导出
  - Token 刷新/撤销
- 字段：operator_id、action、resource_type、resource_id、ip_address、user_agent、before、after、created_at。

### 7.4 Access Control

- JWT + RBAC：
  - `admin`：全部权限
  - `operator`：内容生成、发布计划、私信查看
  - `reviewer`：内容审核、查看内容
  - `consultant`：客户管理、留资跟进
- API 路由通过依赖注入 `require_role` 保护。

### 7.5 Webhook Security

- 抖音 Webhook 校验 HMAC-SHA256 签名。
- 仅接受来自抖音 IP 白名单的请求（生产环境）。
- 失败请求记录到 `webhook_failures` 表。

---

## 8. Deployment

### 8.1 Docker Compose Services

```yaml
# docker-compose.yml
version: "3.9"
services:
  app:
    build: ./backend
    ports:
      - "8000:8000"
    environment:
      - DATABASE_URL=postgresql://yimei:yimei@db:5432/yimei
      - REDIS_URL=redis://redis:6379/0
      - QDRANT_URL=http://qdrant:6333
      - ENCRYPTION_KEY=${ENCRYPTION_KEY}
      - LLM_API_KEY=${LLM_API_KEY}
      - DOUYIN_APP_ID=${DOUYIN_APP_ID}
      - DOUYIN_APP_SECRET=${DOUYIN_APP_SECRET}
    depends_on:
      - db
      - redis
      - qdrant

  web:
    build: ./frontend
    ports:
      - "3000:3000"
    environment:
      - NEXT_PUBLIC_API_URL=http://localhost:8000

  worker:
    build: ./backend
    command: celery -A yimei.worker worker -l info
    environment:
      - DATABASE_URL=postgresql://yimei:yimei@db:5432/yimei
      - REDIS_URL=redis://redis:6379/0
      - QDRANT_URL=http://qdrant:6333
      - ENCRYPTION_KEY=${ENCRYPTION_KEY}
    depends_on:
      - db
      - redis
      - qdrant

  scheduler:
    build: ./backend
    command: celery -A yimei.worker beat -l info
    environment:
      - DATABASE_URL=postgresql://yimei:yimei@db:5432/yimei
      - REDIS_URL=redis://redis:6379/0
    depends_on:
      - db
      - redis

  rpa-worker:
    build: ./rpa
    environment:
      - REDIS_URL=redis://redis:6379/0
      - DATABASE_URL=postgresql://yimei:yimei@db:5432/yimei
    depends_on:
      - db
      - redis

  db:
    image: postgres:15-alpine
    environment:
      - POSTGRES_USER=yimei
      - POSTGRES_PASSWORD=yimei
      - POSTGRES_DB=yimei
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
    volumes:
      - redisdata:/data

  qdrant:
    image: qdrant/qdrant:latest
    ports:
      - "6333:6333"
    volumes:
      - qdrantdata:/qdrant/storage

volumes:
  pgdata:
  redisdata:
  qdrantdata:
```

### 8.2 Service Responsibilities

| Service | 职责 |
|---|---|
| app | FastAPI 主服务，同步 API + SSE 流式 |
| web | Next.js 前端 |
| worker | Celery 异步任务：内容生成、合规检查、私信处理、发布 |
| scheduler | Celery Beat 定时任务：Token 刷新、发布计划触发、客户评分重算 |
| rpa-worker | Playwright 任务队列消费者，处理抖音 fallback |
| db | PostgreSQL |
| redis | 队列、缓存、限流 |
| qdrant | 向量检索 |

### 8.3 Environment Variables

| 变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串 |
| `REDIS_URL` | Redis 连接串 |
| `QDRANT_URL` | Qdrant 连接地址 |
| `ENCRYPTION_KEY` | AES-256-GCM 密钥（32 字节 base64） |
| `LLM_API_BASE` / `LLM_API_KEY` | OpenAI-compatible LLM |
| `DOUYIN_APP_ID` / `DOUYIN_APP_SECRET` | 抖音开放平台应用凭证 |
| `WEBHOOK_SECRET` | 抖音 Webhook 签名密钥 |
| `LOG_LEVEL` | info / debug |

---

## 9. Issue Mapping

| Epic | Story / Task | SPEC Section | Dependencies | Priority |
|---|---|---|---|---|
| **E1 项目基础设施** | T1.1 初始化 monorepo 结构（backend/frontend/rpa/docs） | 2.1, 8 | - | P0 |
| | T1.2 Docker Compose 基础服务（db/redis/qdrant） | 8 | T1.1 | P0 |
| | T1.3 CI/CD 流水线（lint/test/build） | 8 | T1.1 | P1 |
| **E2 用户与权限** | T2.1 用户/组织机构数据模型与 CRUD | 3.2 | T1.2 | P0 |
| | T2.2 JWT 登录与 RBAC 中间件 | 7.4 | T2.1 | P0 |
| **E3 卖点与知识库** | T3.1 项目/卖点 CRUD 与标签管理 | 3.2 | T2.1 | P0 |
| | T3.2 Qdrant collection 设计与卖点向量化 | 2.2, 3.2 | T1.2, T3.1 | P0 |
| | T3.3 合规词库 CRUD 与分类 | 3.2, 6 | T2.1 | P0 |
| **E4 AI 内容生产引擎** | T4.1 LangGraph 基础框架与 PostgreSQL checkpointer | 5 | T1.2 | P0 |
| | T4.2 短视频脚本生成节点 | 5.2 | T3.2, T4.1 | P0 |
| | T4.3 图文拆条节点 | 5.2 | T4.2 | P0 |
| | T4.4 话术生成节点（直播/私信） | 5.2 | T4.2 | P1 |
| | T4.5 SSE 流式输出到前端 | 2.2, 4.1 | T4.2 | P1 |
| **E5 合规审核工作流** | T5.1 敏感词 Trie 树规则引擎 | 6 | T3.3 | P0 |
| | T5.2 LLM 语义风险评分节点 | 6 | T4.1, T5.1 | P0 |
| | T5.3 内容池/版本/审计记录数据模型 | 3.2 | T2.1 | P0 |
| | T5.4 人工审核 API 与审核工作台 UI | 4.2, 6 | T5.3 | P0 |
| | T5.5 审核历史与版本对比 | 3.2, 4.2 | T5.3 | P1 |
| **E6 抖音账号与授权** | T6.1 抖音账号数据模型与加密存储 | 3.2, 7.1 | T2.1 | P0 |
| | T6.2 OAuth 授权流程与回调 | 2.4, 4.3 | T6.1 | P0 |
| | T6.3 Token 自动刷新任务 | 7.1 | T6.2 | P0 |
| | T6.4 RPA Cookie/账号管理 | 2.4 | T6.1 | P1 |
| **E7 私信自动回复** | T7.1 Webhook 接收与消息解析 | 2.2, 4.3 | T6.1 | P0 |
| | T7.2 会话/消息数据模型 | 3.2 | T2.1 | P0 |
| | T7.3 FAQ 向量检索与自动回复节点 | 5.2 | T3.2, T4.1 | P0 |
| | T7.4 私信合规校验与发送 | 4.3, 6 | T7.3, T5.1 | P0 |
| | T7.5 RPA fallback 私信发送 | 2.4 | T6.4, T7.4 | P1 |
| | T7.6 人工转接与通知 | 2.2, 4.3 | T7.4 | P1 |
| **E8 留资与客户分层** | T8.1 客户/留资数据模型 | 3.2 | T2.1 | P0 |
| | T8.2 手机号/微信/意向项目提取 | 2.2 | T7.2, T8.1 | P0 |
| | T8.3 客户评分与分层算法 | 3.2 | T8.2 | P1 |
| | T8.4 企微/飞书通知集成 | 2.2 | T8.3 | P1 |
| | T8.5 咨询师客户管理 UI | 4.4 | T8.1 | P1 |
| **E9 发布计划** | T9.1 发布计划数据模型 | 3.2 | T2.1 | P1 |
| | T9.2 自动排期算法 | 4.5 | T5.4, T9.1 | P1 |
| | T9.3 抖音内容发布 API 对接 | 2.4, 4.5 | T6.2, T9.2 | P1 |
| | T9.4 RPA fallback 发布 | 2.4 | T6.4, T9.3 | P2 |
| **E10 管理后台与看板** | T10.1 Next.js 项目初始化 + shadcn/ui | 1.2 | T1.1 | P0 |
| | T10.2 内容库列表/编辑/版本对比 UI | 4.1 | T5.4, T10.1 | P0 |
| | T10.3 审核工作台 UI | 4.2 | T5.4, T10.1 | P0 |
| | T10.4 私信/会话管理 UI | 4.3 | T7.2, T10.1 | P1 |
| | T10.5 数据看板（产出/审核/私信/留资） | PRD 5.4 | T10.1 | P1 |
| **E11 安全与审计** | T11.1 敏感数据加密工具类 | 7.2 | T1.1 | P0 |
| | T11.2 全量操作审计日志 | 7.3 | T2.1 | P0 |
| | T11.3 Webhook 签名校验 | 7.5 | T7.1 | P0 |

---

## 10. Assumptions & Risks

### 10.1 Assumptions

| ID | Assumption | Impact | Validation |
|---|---|---|---|
| A1 | 抖音 Open API 支持私信收发、视频/图文发布权限 | 高 | Sprint 0 申请测试账号并验证接口清单 |
| A2 | 选用的 OpenAI-compatible LLM 可用且响应质量满足生成需求 | 高 | POC 阶段用 50 条真实医美卖点跑生成质量评估 |
| A3 | 机构运营人员愿意接受「AI 生成 + 人工审核」工作流 | 高 | 种子客户访谈与试用 |
| A4 | 敏感词库 + 人工审核可覆盖主要医疗广告合规风险 | 高 | 合规顾问 review + 律师审阅 |
| A5 | 私有部署客户具备基本 Docker 运维能力 | 中 | 部署文档 + 一键脚本 |
| A6 | Qdrant 在单节点 Docker 部署下性能满足 <30s 生成目标 | 中 | Sprint 0 基准测试 |

### 10.2 Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| 抖音 API 权限受限或审核不通过 | 中 | 高 | Sprint 0 优先验证；同步开发 RPA fallback；设计清晰降级开关 |
| 医疗广告合规审查导致内容无法发布 | 中 | 高 | 引入合规顾问；强制人工审核；建立快速申诉/修改流程 |
| AI 生成内容质量不稳定 | 中 | 高 | Prompt 工程 + RAG + few-shot；建立质量评分与 A/B 测试机制 |
| RPA 稳定性差，频繁触发平台风控 | 中 | 高 | 限制 RPA 频率；模拟人类操作间隔；账号池轮换；失败熔断 |
| 种子客户数据反馈不足，客户评分模型不准 | 中 | 中 | 初期规则+简单模型结合；持续收集反馈迭代 |
| 私有部署环境差异导致交付困难 | 中 | 中 | 标准化 Docker Compose；提供安装脚本与运维文档 |
| LLM API 延迟/成本超出预期 | 低 | 中 | 支持模型降级；缓存常见 FAQ；异步生成 |

---

## 11. Appendix

### 11.1 Qdrant Collections

| Collection | Vector Size | Distance | Payload Fields |
|---|---|---|---|
| `selling_points` | 1536 | Cosine | `organization_id`, `project_id`, `type`, `tags` |
| `faq` | 1536 | Cosine | `organization_id`, `question`, `answer`, `category` |
| `compliance_examples` | 1536 | Cosine | `category`, `risk_level`, `reason` |

### 11.2 目录结构建议

```
yimei/
├── backend/
│   ├── app/
│   │   ├── api/              # REST routes
│   │   ├── models/           # SQLAlchemy models
│   │   ├── services/         # business logic
│   │   ├── agents/           # LangGraph nodes & graphs
│   │   ├── core/             # config, security, deps
│   │   └── tasks/            # Celery tasks
│   ├── migrations/
│   ├── prompts/
│   ├── tests/
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   ├── app/
│   ├── components/
│   ├── lib/
│   ├── Dockerfile
│   └── package.json
├── rpa/
│   ├── playwright_workers/
│   ├── Dockerfile
│   └── requirements.txt
├── docker-compose.yml
├── .env.example
└── docs/
    ├── prd/
    └── spec/
```
