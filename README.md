# 跨境 B2B 主动获客、需求调研与冷邮件营销工作台（MVP 生产级）

> **买家工作台试点**　首次使用请看 [Windows 启动、令牌配置和 CSV 试跑](docs/buyers.md)。数据库升级后打开 [/buyers](http://localhost:3000/buyers)。原有单用户 API 与新工作区的权限边界不同，多人使用前请核对部署说明。

面向跨境 B2B 卖家（寻找海外线下实体店、区域分销商、本地服务商）的轻量级、高转化主动获客工作台，完整跑通：

> **Google Maps 线索抓取（Gosom） → 官网补全与清洗（Crawl4AI + LLM） → 邮箱真伪验真（Go Email Verifier） → 多副域名慢速轮询冷邮件 + IMAP 回复停发 → Typebot 交互式采购需求回收**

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
    B -->|"Redis QUEUE_ENRICH_LEAD"| C["Module 2: Crawl4AI + LLM Enricher (:8001)"]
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
├── services/enricher/            # Python Crawl4AI + OpenAI 兼容 LLM 破冰服务与 CLI（端口 8001）
├── services/mailer/              # Python 多发件箱轮询引擎 + 防翻车守卫 + IMAP 监听自动停发
├── services/api/                 # FastAPI 核心后端（Gosom 导入、看板、CRUD、Typebot Webhook，端口 8000）
├── apps/web/                     # Next.js 15 App Router + TypeScript + Tailwind + Shadcn 风格工作台（端口 3000）
├── infra/                        # Postgres 初始化 SQL、Gosom 示例查询与 gosom_sample.csv
└── scripts/smoke_test.py         # 全链路端到端冒烟测试脚本
```

---

## 三、 一键本地启动步骤（Mock / Dry-Run 安全模式）

### 1. 准备环境变量
```bash
cp .env.example .env
```
默认 `.env.example` 已开启安全开发开关，**无需真实 25 端口、LLM Key 或真实发信即可完整跑通**：
- `MOCK_SMTP_CHECK=true`：跳过 25 端口 SMTP 握手（保留语法、一次性域名、Role 账号和 MX 检查）。
- `MOCK_LLM=true`：使用确定性本地 Mock 生成结构化 `{company_type, main_products, icebreaker}`。
- `MAILER_DRY_RUN=true`：不建立真实 SMTP 连接，完整走完红线检查、黑名单、7 天限频、轮询与 RFC 5322 `Message-ID` 生成。
- `IGNORE_TIMEZONE_WINDOW=true`：本地联调跳过工作日 08:30–11:30 窗口限制。

### 2. 全栈 Docker Compose 一键构建并启动
```bash
# 构建所有 5 个微服务镜像
make build-full

# 启动 Postgres, Redis, Go Verifier, Enricher, API, Mailer, Next.js Web
make up

# 执行数据库迁移（首次启动）
docker compose --profile full exec api alembic -c /app/packages/core/alembic.ini upgrade head
```
启动后访问：
- 工作台前端：`http://localhost:3000`
- FastAPI 文档：`http://localhost:8000/docs`
- Go 邮箱验证服务：`http://localhost:8081/health`

### 3. 本地源码开发 & 一键冒烟测试
```bash
# 启动基础依赖并迁移
make infra-up
make migrate

# 运行全套单元与集成测试（Go + Python + Next.js Lint/Build）
make test-all

# 一键端到端冒烟测试
make smoke-test        # V1: CSV导入 -> 补全验真 -> Dry-run 轮询 -> Typebot 回调
make smoke-test-v2     # V2.0: ICP 0-100 打分门控 + IMAP 4 分类与人工审核草稿
make smoke-test-v2-1   # V2.1: EvolutionAPI WhatsApp 兜底/跟进 + 跨渠道停发与黑名单
make smoke-test-v2-2   # V2.2: 意图信号雷达 -> 转线索 -> Typebot Cal.com CTA -> HMAC 会议闭环
make smoke-test-v3     # V3.0: Docling/pgvector 报价库入库 -> 混合 RAG 精准草拟 -> 过期预警
```

> **V3.0 PostgreSQL `pgvector` 升级说明（Alpine → Debian 卷兼容）**：`docker-compose.yml` 已升级为官方 `pgvector/pgvector:pg16`（Debian/glibc）。若本地已有旧版 `postgres:16-alpine`（musl）数据卷，升级前请先执行逻辑备份再重建卷以避免 collation 版本冲突：
> ```bash
> docker exec b2b-crm-postgres pg_dump -U b2b_crm -d b2b_crm --no-owner --no-acl > backup.sql
> docker compose stop postgres && docker compose rm -f postgres && docker volume rm crm_postgres_data
> docker compose up -d postgres && sleep 5
> docker exec -i b2b-crm-postgres psql -U b2b_crm -d b2b_crm < backup.sql
> make migrate
> ```

### 4. 单 URL 端到端 CLI 验证（Module 2 + Module 3）
```bash
# 启动 Go 验证器（MOCK 模式）
cd services/email-verifier && PORT=8081 MOCK_SMTP_CHECK=true go run ./cmd/server &

# 跑通单 URL 抓取 -> 提邮箱 -> Go 验真 -> AI 破冰 -> Postgres 落库
MOCK_LLM=true EMAIL_VERIFIER_URL=http://127.0.0.1:8081 \
  .venv/bin/python -m enricher.cli --url https://sunpeaksolar.example.com --company "SunPeak Solar Distributors LLC" --mock-llm
```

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
     curl -X POST http://localhost:8000/api/leads/import-gosom \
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
- **Endpoint**：`POST http://<your-api-domain>/api/webhooks/intent-signals`
- **Header**：`X-Webhook-Secret: <INTENT_WEBHOOK_SECRET>`（与 `.env` 一致）
- **去重机制**：PostgreSQL 联合唯一索引 `(source_platform, external_id)` 自动幂等防重。

```bash
curl -X POST http://localhost:8000/api/webhooks/intent-signals \
  -H "Content-Type: application/json" \
  -H "X-Webhook-Secret: change_me_intent_secret" \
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
