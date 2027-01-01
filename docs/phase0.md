# Phase 0 工程加固与验收手册

适用于 `feat/buyer-discovery-intelligence`，基于买家工作台 Sprint 1–3 的 `6257a29`。数据库目标版本为 `20270101_0016`。旧版单用户工作台和团队买家工作台分别鉴权。合并前先在测试库验收。

## Windows 首次启动

需要 Docker Desktop 的 Compose v2、Python 3.11+ 和 Git。在仓库根目录的 PowerShell 执行。已有数据库先读下一节，现有 .env 请保留。

```powershell
git fetch origin
git switch feat/buyer-discovery-intelligence
git pull --ff-only
python scripts/phase0_setup.py
if ($LASTEXITCODE -ne 0) { throw "请检查现有配置" }
$env:API_PORT = "8010"
docker compose --profile full config --quiet
docker compose --profile full build api web mailer enricher email-verifier
docker compose --profile full up -d --wait postgres redis
docker compose --profile full run --rm --no-deps api python -m alembic -c packages/core/alembic.ini upgrade head
if ($LASTEXITCODE -ne 0) { throw "数据库迁移失败，请勿继续启动" }
docker compose --profile full up -d --no-build --wait
docker compose --profile full ps
```

打开 [本地工作台](http://localhost:3000)，从本机 .env 复制 CRM_OPERATOR_TOKEN 登录。脚本仅生成缺失的 APP_SECRET_KEY、CRM_OPERATOR_TOKEN 和 CRM_INTERNAL_TOKEN，保留已有配置。不要把 .env、容器完整配置或密钥截图上传到仓库。推荐在 .env 固定 API_PORT=8010 以避开 8000 冲突，容器内地址仍为 api:8000。若改 WEB_PORT，须同步设置 CORS_ORIGINS，保持协议、主机、端口一致。

团队用户另读 [买家工作台](buyers.md)，由 BUYER_MEMBERS 分配工作区和角色。原工作台共用一个操作员身份，只宜单人或受控环境使用。禁止把操作员令牌给团队普通成员。

### 小规模验收

1. 保留 DEMO、所有 MOCK 和 DRY_RUN 开关，CRM_ALLOW_EXTERNAL=false。未登录访问业务 API 应被拒绝。健康状态只返回服务名和状态。
2. 在客户发现页建一个 2 家企业的任务，先关闭自动研究。观察入队、完成、客户列表。再试带自动研究的演示任务，确认有研究来源和模拟标记。演示名单仅用于功能测试。
3. 发信演练仅在 DEMO 可用。SIMULATED 没有真实发送时间，UNKNOWN 保留对账线索，不会自动重投。队列中可单独撤回尚未领取的邮件。撤回单封邮件不会自动删除其他跟进步骤。
4. 本地 API 探活可访问 http://127.0.0.1:8010/health。排查任务使用 `docker compose --profile full logs --tail 80 acquisition-worker api`。不要把数据库 URL 改成容器内的 localhost。数据库、Redis、验邮和补全服务没有映射到宿主机。
5. 验证结束可用 `docker compose --profile full stop`。现有项目勿删除数据卷。CI 专用的 phase0_smoke.py 会创建两家以内的模拟企业，仅在可丢弃的 DEMO 库执行。

## 升级现有数据库

- 先停写并做加密备份，记录旧版本、应用密钥和数据库账号。备份与密钥分开保管。先在隔离副本恢复并验证。现有 .env 要核对旧的 ENABLE_DEV_ENDPOINTS、IGNORE_TIMEZONE_WINDOW、邮件与渠道开关，不要让它们沿用不安全值。
- 原来使用自定义 APP_SECRET_KEY 时必须沿用。若曾用内置默认密钥保存模型或采集服务密钥，切换后需要在设置页重新录入这些密钥。既有邮件密码由 0014 加密。迁移和所有读写密文的服务必须使用同一把新密钥。单独替换密钥会导致解密失败。
- 0014 新建任务和操作记录表，新增模拟与不确定状态，旧 LIVE 降为 LIVE_DISCOVERY，历史线索默认 UNVERIFIED。0015 增加请求幂等键和研究证据。0016 增加买家搜索计划与运行摘要。老版本进程中的任务没有新的队列记录，升级前应等它们结束，未完成的任务逐项核对后再重试。
- 迁移后运行 `docker compose --profile full run --rm --no-deps api python -m alembic -c packages/core/alembic.ini current`。预期为 20270101_0016。旧配置需重新做连接检查。真实发信继续关闭。
- 回退首选恢复完整备份并切回匹配版本。测试矩阵会在空白隔离库回退到 0013，该操作会解密邮件凭据、丢弃任务和操作记录，并把新状态折叠为已取消或已丢弃。不要在业务库直接执行回退。

## 验收索引

| 路线图 | 实现与检查 | 仍须独立验收 |
| --- | --- | --- |
| S0-01 | Linux Python 3.12 依赖锁、npm ci、Go 模块、GitHub Actions、JUnit 文件。空库和 0013 升降级两条路径 | 真实旧库备份恢复、第三方服务的版本兼容性 |
| S0-02 | 旧 API Bearer 或 8 小时 HttpOnly 会话，Cookie 写请求校验 Origin。内部补全接口独立令牌。生产拒绝默认密钥，SMTP/IMAP 口令加密 | HTTPS、真实反向代理、密钥轮换和多人隔离 |
| S0-03 | 模式切换校验，环境开关与数据库暂停共同限制投递。暂停恢复保留原序列状态 | 服务商已收取的请求不能撤销，切换时核对在途记录 |
| S0-04 | 任务与意图分区，研究来源、网页证据、推断模型及错误类型，模拟与真实投递分开 | 历史数据、真实业务报表抽查 |
| S0-05 | 任务和队列同事务写入，独立进程、行锁、事务级 advisory lock、90 秒租约、最多 3 次领取、按保存进度恢复。旧补全队列使用 Redis 处理中列表 | 真实进程断电及付费接口中断演练。未落库的外部查询可能重复计费 |
| S0-06 | 唯一操作记录、审批去重、按账号加锁预占每日额度、撤回、UNKNOWN 不重试 | 邮箱或服务商对账、真实超时及高并发压测 |
| S0-07 | 网页逐跳解析并固定公网地址，限制响应大小，禁用不受控浏览器抓取。上传限制、回调认证和去重 | 生产网关限流、隔离解析器、外部内容审查。模型仅提供建议，不能授权投递 |
| S0-08 | Compose 仅本机发布前端与 API，独立采集和补全 worker，默认模拟，整栈冒烟用例 | 可选 WhatsApp、DocuSeal、付费目录单独联调 |
| S0-09 | 来源与联系授权分开，检查用途、凭据、有效期及审批内容 | 逐一确认许可、到期清理、隐私和留存流程。系统无法自动判定合同效力 |

## 运行开关与来源

- DEMO 仅用于测试。LIVE_DISCOVERY 允许授权研究，禁止邮件、WhatsApp 和签署外发。真实查询及验邮可能向提供商传输数据或产生费用。不要把模拟结果当作获客效果。
- 切换前配置自己的服务密钥，关闭 MOCK_LLM 和 MOCK_SMTP_CHECK，重建受影响容器。设置页检查采集源、模型、真实验邮。目录类来源还需要 Web Search。保持 CRM_ALLOW_EXTERNAL=false、MAILER_DRY_RUN=true、WA_DRY_RUN=true。Phase 0 验收上限为 LIVE_DISCOVERY。
- 在 .env 中用单引号包裹 CRM_SOURCE_GRANTS 的 JSON 对象。键为 google_maps、company_website、yellow_pages、industry_association、trade_show、buyer_intent、gosom_csv、enrichment 或 wa_lookup。值结构如 `{"research":true,"reference":"内部授权记录编号","until":"2000-01-01"}`。示例已过期。只为已核实允许采集、保存和相应用途的来源建记录。授权变化后任务需要复核。撤销授权不会自动删除已有资料。
- 联系授权另由 CRM_CONTACT_GRANTS 管理。按线索 UUID 和 mail、wa 或 esign 分层，记录 recipient、reference、until、approved。approved 为 b2b_core.policy.key("approved", content) 的返回值。邮件内容采用最终主题与正文组成的数组，WhatsApp 采用最终正文，签署采用请求对象。内容变化需重新审批。此控制独立于团队报价的成员角色、审批及收件人同意记录。
- 旧 API 可使用 Authorization Bearer 操作员令牌。POST /api/tasks 接受 8–128 字符的 Idempotency-Key，同一键重试应保持请求不变，输入改变返回 409。API 请求幂等不代表外部服务保证恰好处理一次。
- 自动外发前的生产环境必须启用 CRM_PRODUCTION=true，使用私有数据库密码、HTTPS 站点源，关闭开发接口。回调使用独立强密钥和请求头，不使用查询参数。Cal.com 使用原始请求体签名。Evolution 默认关闭全局回调，需先配置可附带认证头的转发服务。
- 紧急情况先从营销中心全局暂停。CRM_KILL_SWITCH=true 作为额外保护，修改后须重新创建相关容器。对于 UNKNOWN，记录 Message-ID 或服务商提交编号，核对服务商日志和收件人。未确认前禁止重发。旧系统的部分操作需管理员手动对账。

## 自动化回归

[Phase 0 工作流](../.github/workflows/phase0.yml) 覆盖 PostgreSQL 16、pgvector、pgcrypto、Redis 7、Go 验邮、Next.js 构建及 Compose 演示任务。Python 测试使用独立数据库和测试凭据。不要在业务库执行自动化测试。测试中模拟了外部模型、签署、渠道和部分故障。100 家恢复用例预置 80 家已完成记录和一条过期租约，不会向 100 家真实企业发请求。
