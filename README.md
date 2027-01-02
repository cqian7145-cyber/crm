# 跨境 B2B 主动获客、需求调研与冷邮件营销工作台（Phase 0 加固试点）

> **自助 SaaS 版**　[注册登录、独立租户部署、商品找买家和证据核验](docs/studio.md) 使用 compose.studio.yml。[商品中心、图片识别与贵阳首发行业模板](docs/catalog.md) 已接入自助版。请使用独立数据库和认证项目。
>
> **首次使用或升级**　先读 [Phase 0 启动与验收](docs/phase0.md)。
>
> **买家工作台试点**　首次使用请看 [Windows 启动、真实来源发现、AI 研究与采购图谱](docs/buyers.md)。数据库升级后打开 [/buyers](http://localhost:3000/buyers)。原有单用户 API 与新工作区的权限边界不同，多人使用前请核对部署说明。

面向跨境 B2B 卖家（寻找海外线下实体店、区域分销商、本地服务商）的轻量级、高转化主动获客工作台，支持分阶段试跑以下流程。

> **Google Maps 线索抓取（Gosom） → 官网补全与清洗（受限 HTTP 抓取 + LLM） → 邮箱真伪验真（Go Email Verifier） → 多副域名慢速轮询冷邮件 + IMAP 回复停发 → Typebot 交互式采购需求回收**

---

## 一、 严格架构红线与三大防翻车机制

### 架构红线（代码层 + PostgreSQL 数据库层双重强制）
1. **禁止群发 EDM**：不接入 Listmonk / SES / SendGrid 批量群发逻辑，严格走多副域名 SMTP/IMAP 轮询 + 纯文本优先 + 随机延迟（180–480s）。
2. **拒绝重型 CRM 魔改**：不魔改 Twenty 等重型开源 CRM，仅保留核心漏斗看板、线索清洗表、发件箱/序列与高意向收件箱。
3. **禁止未验证或 `catch_all` 邮箱入队**：
   - Go 验证微服务中：`is_catch_all == true` 强制标为 `RISKY`，`is_disposable == true` 强制标为 `INVALID`。
   - PostgreSQL `email_verifications` 表级 `CHECK` 约束：`NOT (status = 'VALID' AND is_catch_all = TRUE)`。
   - PostgreSQL `email_logs` 表级触发器 `trg_enforce_verified_non_catchall_email`：任何未通过 `VALID` 验证或 `is_catch_all = TRUE` 的地址写入发送队列会被数据库直接拒绝。

### 三大生产级防翻车机制
1. **全局黑名单与同域名 7 天限频**：`suppression_list` 拦截单邮箱与整域名（`UNSUBSCRIBED` / `HARD_BOUNCE` / `MANUAL_DNC`）；同一目标域名 7 天内最多触达 2 人。
2. **时区感知发送窗口**：导入线索时使用 `timezonefinder` 离线解析 IANA 时区，调度器仅在**客户当地时间工作日 08:30 – 11:30** 触发发送（本地联调可设 `IGNORE_TIMEZONE_WINDOW=true`）。
3. **发件箱异常熔断（Circuit Breaker）**：单账号当日连续报错 ≥ 3 次，或当日退信率 > 3% 时，自动置为 `PAUSED_ERROR` 停止轮询调度，看板顶部高亮告警并预留 `ALERT_WEBHOOK_URL` 通知钩子。

---

## 二、 系统架构与目录总览

```mermaid
flowchart LR
    A["Module 1: Gosom Google Maps Scraper (CSV)"] --> B["FastAPI Core API (:8000)"]
    B -->|"Redis QUEUE_ENRICH_LEAD"| C["Module 2: 受限 HTTP 抓取 + LLM Enricher (:8001)"]
    C -->|"POST /v1/verify/batch"| D["Module 3: Go Email Verifier (:8081)"]
    B <--> E[("PostgreSQL 16 + Redis 7")]
    C <--> E
    F["Module 4: Cold Email Rotation & IMAP Worker"] <--> E
    F -->|"Plain-text SMTP + {{survey_link}}"| G["Overseas B2B Prospects"]
    G -->|"Reply / Bounce"| F
    G -->|"Typebot Survey (?lead_id=...)"| H["Module 5: Typebot"]
    H -->|"POST /api/webhooks/typebot"| B
    I["Next.js Workbench (:3000)"] <--> B
```

```text
crm/
├── docker-compose.yml            # Postgres 16, Redis 7, 5 个核心微服务与可选 gosom scraper
├── .env.example                  # 环境变量模板（含 MOCK_SMTP_CHECK / MOCK_LLM / MAILER_DRY_RUN）
├── Makefile                      # 一键迁移、测试、smoke-test 与 Docker 构建命令
├── packages/core/                # 共享 SQLAlchemy 2.0 模型、Alembic 迁移 (0001/0002)、Redis 队列
├── services/email-verifier/      # Go 1.24 邮箱验证微服务（AfterShip/email-verifier，默认端口 8081）
├── services/enricher/            # Python HTTP + OpenAI 兼容 LLM 破冰服务与 CLI（端口 8001）
├── services/mailer/              # Python 多发件箱轮询引擎 + 防翻车守卫 + IMAP 监听自动停发
├── services/api/                 # FastAPI 核心后端（Gosom 导入、看板、CRUD、Typebot Webhook，端口 8000）
├── apps/web/                     # Next.js 15 App Router + TypeScript + Tailwind + Shadcn 风格工作台（端口 3000）
├── infra/                        # Postgres 初始化 SQL、Gosom 示例查询与 gosom_sample.csv
└── scripts/smoke_test.py         # 全链路端到端冒烟测试脚本
```

---

## 三、Phase 0 本机启动

第一次启动请先看 [Windows 操作步骤、旧库迁移、验收和回退](docs/phase0.md)。已有数据库需要先备份，并保留 APP_SECRET_KEY。下面仅适用于新的本地演示环境。命令失败时先停止并排查。

```powershell
python scripts/phase0_setup.py
$env:API_PORT = "8010"
docker compose --profile full build api web mailer enricher email-verifier
docker compose --profile full up -d --wait postgres redis
docker compose --profile full run --rm --no-deps api python -m alembic -c packages/core/alembic.ini upgrade head
docker compose --profile full up -d --no-build --wait
```

打开 [本地工作台](http://localhost:3000)，用本机 .env 的 CRM_OPERATOR_TOKEN 登录。先创建两家企业的 DEMO 任务查看采集和研究结果。团队成员使用 [买家工作台](docs/buyers.md) 的独立令牌。

- 默认不开启真实投递。模拟发送记录为 SIMULATED，服务商回执不明记录为 UNKNOWN，需人工核对。
- 数据库、Redis、验邮和补全服务默认仅在容器网络内可用。前端通过同源 /api 访问后端。
- 旧脚本中的无认证 API、宿主机内部端口和明文回调示例需要调整。自动验收以 [Phase 0 CI](.github/workflows/phase0.yml) 为准。
- 以下采集和外部渠道仅在具备来源许可、必要授权及合规部署时使用。启用付费来源和邮箱前请阅读 [运行策略](docs/phase0.md)。

---

## 四、 如何运行 Gosom Google Maps Scraper 并导入工作台

1. 编辑查询关键词文件 `infra/gosom/sample_queries.txt`（每行一个目标国家 + 品类，如 `solar panel distributor in Austin Texas`）。
2. 使用 Docker Compose 按需启动抓取任务：
   ```bash
   docker compose --profile scraper run --rm gosom-scraper
   ```
   抓取结果将输出至 `infra/gosom/results.csv`。
3. 导入工作台（两种方式）：
   - **前端界面**：打开 `/leads`，点击右上角 **「上传 Gosom CSV」**，选择 `results.csv`（或示例文件 `infra/samples/gosom_sample.csv`）。
   - **API 导入**：
     ```bash
     curl -X POST http://localhost:3000/api/leads/import-gosom -H "Authorization: Bearer $CRM_OPERATOR_TOKEN" \
       -F "file=@infra/samples/gosom_sample.csv"
     ```
   导入器会自动按 `cid/place_id`、标准化官网域名与手机号去重，并利用 `timezonefinder` 离线计算客户本地时区。

---

## 五、 Typebot 需求调研 + Cal.com 条件跳转预约闭环（V2.2）

冷邮件中 `{{survey_link}}` 会自动渲染为：
`https://survey.your-domain.com/b2b-needs?lead_id=<UUID>`

### 1. Typebot 端配置与条件跳转 Cal.com 步骤
1. **隐藏变量读取 `lead_id`**：
   - 在 Typebot 流程中创建变量 `lead_id`（自动从 URL 参数 `?lead_id=...` 注入）。
2. **设计 3–4 个极简高价值 B2B 问题**：
   - `purchase_volume`：预计采购量（如 `500 units`、`1,200 pcs`）
   - `budget_range`：目标采购预算区间
   - `pain_points`：当前供应链痛点（交期、认证、MOQ、售后等）
3. **添加 Webhook 节点并保存返回变量**：
   - **Method**：`POST`
   - **URL**：`https://<your-api-domain>/api/webhooks/typebot`
   - **Header**：`X-Webhook-Secret: <与 .env 中 TYPEBOT_WEBHOOK_SECRET 一致>`
   - **JSON Body**：
     ```json
     {
       "lead_id": "{{lead_id}}",
       "result_id": "{{Result ID}}",
       "purchase_volume": "{{purchase_volume}}",
       "pain_points": "{{pain_points}}",
       "budget_range": "{{budget_range}}",
       "answers": {
         "purchase_volume": "{{purchase_volume}}",
         "pain_points": "{{pain_points}}",
         "budget_range": "{{budget_range}}"
       }
     }
     ```
   - **Save in variables（映射响应字段）**：
     - `data.show_booking_cta` → 保存到 Typebot 变量 `show_booking_cta`
     - `data.booking_url` → 保存到 Typebot 变量 `booking_url`（已自动预填 `name`、`email`、`metadata[lead_id]` 与采购背景 `notes`）
4. **添加 Condition 条件跳转节点（高采购量直接约会议）**：
   - 若 `show_booking_cta` 等于 `true`（即解析出的采购量 `>= icp_configs.calcom_min_moq`，默认 `100`）：
     展示按钮或 Embed 跳转至 `{{booking_url}}`（预约 15 分钟选品/报价沟通会）。
   - 否则：展示感谢页，告知销售团队将在 24 小时内发送阶梯报价单。
5. **回传后系统自动动作**：写入 `survey_responses` → 线索状态升级为 `SURVEYED`、`HIGH_INTENT` → **立即取消该线索双通道（Email + WA）所有未发送的 Follow-up**。

### 2. Cal.com Webhook 配置（支持云端免费版或外部自托管）
> 本架构不在主 `docker-compose.yml` 中捆绑沉重的 Cal.com 服务。推荐直接使用 Cal.com Cloud 免费版，或在独立服务器自托管 Cal.com 后在 `/campaigns` → `ICP 与知识库` Tab 中填入 `calcom_booking_url`。

1. 登录 Cal.com → **Settings → Developer → Webhooks → New Webhook**。
2. **Subscriber URL**：`https://<your-api-domain>/api/webhooks/calcom`
3. **Secret**：填写与 `.env` 中 `CALCOM_WEBHOOK_SECRET` 一致的密钥（后端通过 `x-cal-signature-256` 进行 HMAC-SHA256 验签，错误签名返回 HTTP `401`）。
4. **Event Triggers** 勾选：
   - `BOOKING_CREATED`：写入 `meetings`、线索升级为 `MEETING_BOOKED` + `HIGH_INTENT`，**立即终止 Email & WA 双通道全部待发跟进**。
   - `BOOKING_RESCHEDULED`：同步更新会议时段与状态 `RESCHEDULED`。
   - `BOOKING_CANCELLED`：标记 `CANCELLED` + `needs_manual_attention=true` 并在 `/inbox` 提示人工温和跟进，**严格禁止自动重启冷开发信**。

---

## 五-B、 主动意图信号雷达接入指南（Subscope / n8n / Apify / RSS）

工作台 `/signals` 既支持内置轻量 RSS / Mock 扫描（`MOCK_INTENT_FEED=true` 用于离线演示，`MOCK_INTENT_FEED=false` 时扫描 `.env` 中的 `INTENT_RSS_FEEDS`），也暴露标准入站 Webhook 供外部社区监听工具推送动态采购贴。

### 外部工具推送 Webhook 示例（单条或批量）
- **Endpoint**：`POST https://<your-api-domain>/api/webhooks/intent-signals`
- **Header**：`X-Webhook-Secret: <INTENT_WEBHOOK_SECRET>`（与 `.env` 一致）
- **去重机制**：PostgreSQL 联合唯一索引 `(source_platform, external_id)` 自动幂等防重。

```bash
curl -X POST http://localhost:3000/api/webhooks/intent-signals \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Secret: $INTENT_WEBHOOK_SECRET" \
  -d '{
    "signals": [
      {
        "source_platform": "SUBSCOPE",
        "external_id": "reddit_t3_abc123",
        "source_url": "https://www.reddit.com/r/solar/comments/abc123/looking_for_wholesale_inverter_supplier/",
        "author_handle": "u/austin_solar_epc",
        "title": "Looking for supplier of UL-listed 550W commercial solar panels (300+ units MOQ)",
        "raw_text": "Current local distributor lead time is 9 weeks. Seeking OEM factory direct wholesale pricing and 20-day delivery.",
        "detected_at": "2026-12-30T08:00:00Z"
      }
    ]
  }'
```
支持 `source_platform`：`REDDIT` | `FORUM_RSS` | `LINKEDIN_WEBHOOK` | `SUBSCOPE` | `OTHER`。推送入库后自动按 `icp_configs.intent_keywords` 与 `product_summary` 进行 0–100 意图打分并提炼采购痛点与切入话术，可在 `/signals` 一键转为 `lead_source=INTENT_SIGNAL` 线索。

---

## 六、 跨境冷邮件上线前必查清单（生产防进垃圾箱）

### 1. 副域名策略与 DNS 配置模板（SPF / DKIM / DMARC）
> **切记**：永远不要使用主站品牌域名发冷邮件！购买 2–5 个相似副域名（如主站 `brand.com`，副域名买 `getbrand.com`、`trybrand.co`、`brand-supply.com`），并配置 301 重定向回主站。

| 记录类型 | 主机名 (Host) | 记录值模板 (Value) | 说明 |
| :--- | :--- | :--- | :--- |
| **MX** | `@` | 按邮箱服务商（Google Workspace / Zoho / Fastmail）要求配置 | 确保收信与退信 DSN 正常回传至 IMAP |
| **SPF (TXT)** | `@` | `v=spf1 include:_spf.google.com ~all`（Zoho 用 `include:zoho.com`） | 严格限定发信 IP，每域名仅允许一条 SPF 记录 |
| **DKIM (TXT)** | `google._domainkey`（或服务商指定 selector） | `v=DKIM1; k=rsa; p=<2048-bit公钥>` | 必须开启 2048-bit DKIM 签名 |
| **DMARC (TXT)** | `_dmarc` | `v=DMARC1; p=quarantine; pct=100; rua=mailto:dmarc@your-monitor-domain.com; adkim=r; aspf=r` | 新域前 14 天用 `p=none`，预热完成后切 `p=quarantine` |

### 2. 海外开放 25 端口 VPS 部署 `email-verifier` 切换说明
大多数国内云厂商和家用宽带会封禁出站 TCP `25` 端口，导致真实 SMTP 握手超时。上线时请按以下步骤切换：
1. 采购一台海外允许出站 TCP 25 端口的 VPS（如 Hetzner 申请解封、BuyVM、RackNerd 等），测试连通性：`nc -zv -w 5 gmail-smtp-in.l.google.com 25`。
2. 配置 VPS 的 PTR 反向解析（rDNS）与 `SMTP_HELLO_DOMAIN` 一致（例如 `verify.your-tools-domain.com`）。
3. 单独部署 Go 微服务容器并关闭 Mock：
   ```bash
   docker run -d --name email-verifier --restart unless-stopped \
     -p 8081:8081 \
     -e PORT=8081 \
     -e MOCK_SMTP_CHECK=false \
     -e SMTP_HELLO_DOMAIN=verify.your-tools-domain.com \
     -e SMTP_FROM_ADDRESS=check@your-tools-domain.com \
     -e SMTP_TIMEOUT_SECONDS=8 \
     b2b-crm-email-verifier:latest
   ```
4. 在主工作台 `.env` 中将 `EMAIL_VERIFIER_URL` 指向该 VPS 地址（建议叠加内网 VPN/WireGuard 或反向代理鉴权）。

### 3. 新副域名邮箱 14 天预热（Warmup）节奏表
上线真实发信前将 `MAILER_DRY_RUN=false`、`IGNORE_TIMEZONE_WINDOW=false`，并按以下节奏逐步调高每个账号的 `daily_limit`：

| 阶段 | 天数 | 单邮箱 `daily_limit` | 建议发信间隔 | 操作要点 |
| :--- | :--- | :--- | :--- | :--- |
| **冷启动预热** | Day 1 – Day 3 | `5 – 8` 封/天 | `300 – 600s` | 仅发纯文本、无链接或仅 1 个低敏文本，观察是否进垃圾箱 |
| **信誉爬坡** | Day 4 – Day 7 | `12 – 18` 封/天 | `240 – 480s` | 保持高验真标准（0 catch-all），监控 `bounces_today` 严格 < 2% |
| **稳定放量** | Day 8 – Day 11 | `25 – 30` 封/天 | `180 – 480s` | 开启 Step 2 跟进序列，检查 Google Postmaster 域信誉 |
| **满载轮询** | Day 12 – Day 14+ | `35 – 50` 封/天 | `180 – 480s` | **单邮箱绝不超过 50 封/天**；如需扩量，横向增加副域名发件箱数量 |
