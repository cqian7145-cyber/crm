# 买家工作台 · 自动发现与企业研究指南

入口为 `/buyers`。此页独立登录，原工作台、任务事件、来源失败及重试入口保留。新库不会自动复制演示线索。这里的报价、收款登记和客户状态都需要人确认。

## 1. 在 Windows 上从公开数据开始

只做研究可独立启用买家工作区，无需 SMTP 或付费模型。首次运行前阅读 [Phase 0 启动与备份](phase0.md)、[ACRA 数据集](https://data.gov.sg/datasets/d_3f960c10fed6145404ca7b821f263b87/view) 和 [GeBIZ 数据集](https://data.gov.sg/datasets/d_acde1106003906a75c3fa052592f2fcb/view) 的使用条款，确认可以将数据用于本次研究。下面的命令适用于本地单人首次试点，在仓库根目录的 PowerShell 执行，需要 Python 和 Docker Compose。升级前备份数据库，保留原密钥。

```powershell
python scripts/phase0_setup.py --buyer-sg
if ($LASTEXITCODE) { throw '已有配置请按下文手动合并，勿覆盖' }
$env:API_PORT = '8010'
docker compose --profile full up -d --wait postgres redis
docker compose --profile full build api web acquisition-worker
docker compose --profile full run --rm --no-deps api python -m alembic -c packages/core/alembic.ini upgrade head
if ($LASTEXITCODE) { throw '请先排查迁移日志' }
docker compose --profile full up -d --wait api web acquisition-worker
$line = (Get-Content .env | Where-Object { $_ -match '^BUYER_MEMBERS=' })
$members = ($line -split '=',2)[1].Trim("'") | ConvertFrom-Json
Set-Clipboard -Value ($members.PSObject.Properties.Name | Select-Object -First 1)
Start-Process 'http://localhost:3000/buyers'
```

粘贴剪贴板中的个人令牌。使用后清理剪贴板。买家令牌与旧 CRM 的 CRM_OPERATOR_TOKEN 分开，均应保存在本地私有配置中。浏览器刷新后需要重新登录。初始化只写入 pilot 管理员与两个新加坡公开来源的 30 天研究配置，不发起查询。不要将 .env 提交到仓库。再次启动跳过初始化步骤。使用旧库时确认 DATABASE_URL 指向容器内的 postgres 服务。

1. 在「自动发现」选择 ACRA，关键词输入 NAIL，市场 SG，先取 5 条。填写自己的商品、真实规格、起订量、产能和单价，单价以最小货币单位计。点击「立即搜索并保存」再查看本批客户。企业在册只证明主体登记，不能据此判断进口角色、门店数量或采购意向。
2. 切到 GeBIZ，按招标描述检索，例如 furniture。采购机构作为买家，供应商作为关系节点。企业详情可查授标日期、招标编号、金额和数据集出处。历史授标并不表示仍在招标。数据来源为新加坡 ACRA 和财政部，经 data.gov.sg 提供。
3. 如需每天运行，勾选自动继续。每次执行请求一页，按工作区额度每轮最多新增 30 条观察。重复内容不计入本轮导入，已处理完的页面向后翻，新加坡最多轮询前 10 页，Serper 前 3 页，之后回到第一页。每日计划在本轮结束 24 小时后到期，依赖 acquisition-worker 运行。异常会记录在最近十轮内，故障中断的任务 3 分钟后可恢复。删除计划只清除该搜索和执行摘要，保留已保存的企业。已发出的请求可能已被计费。
4. 选择企业后可生成本地报告，查看证据、需求缺口和建议动作。可在「补充已核实的官网与业务联系方式」登记来源，新增一个不可导出的观察批次并保留原证据。联系许可须单独核实。导入的意向按声明展示，过去 90 天内同任务的人工反馈才标为近期记录。新证据、反馈、人工匹配结论或 UTC 日期变化后需要重新生成。
5. 「相似买家与采购图谱」展示至多 5 家可见候选。品类、规格、共同供应商或名称词重合至少满足一项，再考虑市场、采购角色和规模。分数为启发式相似度，最高 100。名称重合属于弱线索。图谱只绘制有记录号的历史采购，每家最多 8 条。供应商按名称归并，同名实体须复核。

### 已有部署和付费来源

已有成员、工作区或来源授权的部署使用 `python scripts/phase0_setup.py` 保留配置。将工作区 ID 加入 `BUYER_DISCOVERY_WORKSPACES`（英文逗号分隔），在原有 `CRM_SOURCE_GRANTS` JSON 中按需合并以下键，使用实际核准的凭证和到期日。运行上面的迁移与容器重建命令。旧终端的同名环境变量会覆盖 .env。

```dotenv
BUYER_DISCOVERY_WORKSPACES=pilot
CRM_SOURCE_GRANTS='{"sg_acra":{"reference":"Singapore Open Data Licence / ACRA","research":true,"until":"2027-01-31"},"sg_gebiz":{"reference":"Singapore Open Data Licence / GeBIZ","research":true,"until":"2027-01-31"}}'
```

- 工作区管理员可开启真实查询。这里有独立的研究开关，即使原 CRM 保持 DEMO 也会查询真实来源。CRM_KILL_SWITCH=true 会阻止新的自动发现与外部研究。来源授权到期后要重新核实。可选 DATA_GOV_SG_KEY。Serper 需 serper_places 授权及 SERPER_API_KEY，支持 SG、MY 和可选 HK。搜索地域属于查询条件，入库后核对实际地址。来源不返回结果时系统不会填充演示数据。
- 官网研究需 company_website 授权。外部分析需 buyer_ai 授权和下文的 BUYER_AI 配置。勾选后，当前企业的名称、选定业务字段、商品品类、规格、起订量和供货上限会发往模型。如同时勾选官网，还会发送截取并做基础脱敏的网页文本。脱敏不能保证消除所有个人信息，先核实处理授权。模型必须逐字引用输入证据，结论作为待核实假设，服务异常或引用校验失败时显示本地结果。外部费用以服务商账单为准，工作台账本不会自动扣算。
- 单人部署可将 BUYER_LEGACY_WORKSPACE 设为唯一工作区 ID。旧版「客户发现」选择已完成或部分完成的真实任务，点「关联买家工作台」。也可从「自动发现」选择旧任务。仅接收来源授权仍匹配且研究来源为 LIVE 的线索。核实市场和商品再确认导入。管理员可打开原线索、手动同步匹配结论、阶段和待办日期到原备注。拒绝跟进会将已关联的原线索设为 DISQUALIFIED。旧库已拒绝的记录不会参与推荐。跨库权限隔离要求见下文。
- 只读连通性检查可在安装锁定依赖后运行 `$env:PYTHONPATH='packages/core;services/api'` 和 `python scripts/buyer_source_probe.py`。该脚本直接发起四个固定公开查询，不读取客户名单，不写入数据库。回退到 0015 将删除计划与运行记录。回退到 0013 以下会删除整个买家工作区，务必先备份。

**共用部署边界**　上面的本地试点命令启动原有单用户 API。多人环境请将 API 启动入口改为 `uvicorn api.buyers.app:app --host 0.0.0.0 --port 8000`，只向前端开放该服务，关闭旧库导入，仅暴露 /buyers、页面静态资源和 /api/buyers，启用 HTTPS，限制内部数据库端口。旧 /api 路由没有随本次改造获得多租户隔离。正式开放前还要做权限和隐私复核、密钥轮换、数据保留与删除演练。

## 2. 从首批数据走到报价

1. 选「导入」，下载空白 CSV 模板。首批按许可分开导入 SG、MY 名录，每来源先抽查 20 家。填写来源、许可凭据和本批实际费用，核实允许保存，允许导出时由管理员额外勾选。费用和预算统一用人民币分，工作区并不会代购数据。
2. 可用下列**合成**数据在独立测试工作区试跑。商品填写 SKU NAIL-01、品类 nail lamp、规格 UV、起订 10、供应 1000、单价 300、USD、可交付 SG。预览后确认入库。下例只有 1 家企业和 2 个网点。不要把测试工作区计入真实统计。

```csv
name,observed,url,address,role,registration,category,outlets,need,spec,email,intent,trade_ref
Example Lab,2026-12-01,https://lab.example,West,importer,TEST-SG-01,nail lamp,4,30,UV,team@lab.example,inquiry,
Example Lab,2026-12-02,https://lab.example,East,importer,TEST-SG-01,nail lamp,4,30,UV,team@lab.example,inquiry,
```

3. 进入客户，看证据日期、来源、角色和采购规格。确认匹配后才可生成沟通草稿。跟进类型选「许可」并记录对应邮箱的真实依据后，才能审批、登记实际询价、样品或预约。审批不会发送。拒绝动作覆盖本工作区的企业、已知邮箱和网站域名，可能同时拦截同域其他门店。删除企业后保留不可直接读出原值的拒绝标识，账本保留操作与金额。删除前还要单独处理外部合同、备份、已导出的文件和旧 CRM 中的副本。
4. 报价输入卖方、数量、运费、贸易术语、地点、有效期及付款交货条件。金额使用最小货币单位。总额为数量乘 SKU 单价加运费，不含额外税费换算。管理员批准最新版本，下载 HTML 形式发票，用浏览器打印。签署要单独配置并再次确认。已签、待签或结果不明时同一企业不再创建新版本。当前每家只维护一条机会和一串报价。
5. 「观察」保存关键词、市场或指定企业，在后续授权导入时比较内容，日期单独变化不会重报。停用期间不补发。授权导出需选单个批次，管理员按筛选结果下载 JSON，排除邮箱。认领客户进入个人私海，放回后团队可见，管理员可查看全工作区。来源名、SKU、批次合计和额度全团队可见，请勿在这些字段填联系人资料。
6. 「质量与费用」显示按来源的鲜度、人工匹配率、前 20 家准确率、分档复核和当前机会阶段。账单只登记已发生的收款凭证，不扣款，不代替支付处理。模板本身不可用作付款证明。

## 3. 数据约束与功能开关

- 每次导入 1–500 行，UTF-8。name、observed 必填，使用 YYYY-MM-DD，另需 registration 或 address，或 url 和 email 同时存在。注册号应为对应市场核实过的真实主体编号，不能用占位值。否则按名称、地址、网站等保守匹配。有注册号和无注册号的两条资料不自动合并。多个网点只取该批次最新观察打分，同日取最后一行，原证据保留。界面不提供有歧义的自动合并或拆分。
- role 为 importer、distributor、hq、school、store、unknown。intent 为 unknown、positive、inquiry、sample。category 可用竖线分隔多个品类。outlets、need 为正整数。评分为品类 30、采购角色最多 25、交付 15、至少 3 个网点 15、规格和供货数量吻合 15。证据完整度按五项计算，90 天后乘 0.7，365 天后乘 0.35。Fit ≥90 且证据 ≥0.8 才显示 S。意向和联系方式不加分。优先在单一 SKU 批次评估，汇总视图可能混合不同产品。每档至少 20 个人工标签才显示校准比例，不自动重写权重。
- BUYER_MEMBERS 是 JSON 对象，键为至少 32 字符的随机令牌，值为 workspace、user、role 三字段。工作区和用户 ID 只用字母、数字、下划线、连字符。viewer 只读可见资料，editor 可录入和处理客户，admin 另可登记可导出来源、导出、删除、记账和批准 PI。使用后端工作区过滤与复合外键，写入按工作区事务串行化。无配置返回 503，无效令牌返回 401。
- BUYER_PLANS 如 `{"pilot":"team"}`。pilot 累计 100 行，team 累计 2000 行。明确建立的新批次会再计入，包括重复观察。按同一 request_id 重试已成功批次不扣两次。单批预算不等于账户余额。
- BUYER_LEGACY_WORKSPACE 仅可指定一个工作区。其管理员可从首页已结束的真实任务转入基础企业资料，需重新声明来源授权。旧证据最高 0.4，不拷贝联系方式。该工作区会读旧拒绝列表，拒绝操作同步到关联线索。旧采集阶段已丢弃的重复行无法从历史任务恢复。
- BUYER_EXPANSION=1 开放香港美发包及贸易 CSV。香港支持「風筒」「吹風機」「髮梳」等品类别名，马来西亚支持 lampu kuku 等。贸易行另需 trade_ref 和 importer 或 distributor，提供 supplier 后可展示采购关系。范围仅限有许可的文件交换，未签约商业数据商。先核查新加坡、马来西亚质量再启用。
- BUYER_FOLLOWUPS=1 开启两条条件规则。人工确认适配并登记许可后，询价次日安排报价复核，样品需求三天后安排规格确认，不覆盖现有待办。日期按 UTC 计，预约保留时区。没有后台自动联系。
- 可选 BUYER_AI_URL（完整兼容 chat completions 的 HTTPS 地址）、BUYER_AI_KEY、BUYER_AI_MODEL。沟通草稿仅传受控角色与意向，模型仅可从三条问题中选题。企业研究的授权和传输范围见上文。未配置或不合规输出回退规则。AI 和签署外部服务账单没有自动对账。
- BUYER_DOCUSEAL_URL 是 HTTPS 服务根地址，BUYER_DOCUSEAL_KEY 必须匹配。仅在用户许可、管理员确认、已核实服务授权与数据处理协议后启用。调用仓库现有 HTML 提交适配器，关闭自动邮件。超时进入待核对状态，先用服务商提交编号核对 PI 编号和签署人，禁止盲目重试。下载 PI 不代表签署完成。真实签署、归档、作废、模板、服务版本和许可仍需在目标部署验收。
- 浏览器扩展位于 apps/buyer-companion。在 Chromium 扩展管理页加载该目录，手动点图标，核对标题、路径及使用许可后保存本地 CSV。不会读取页面正文、后台爬取或上传。敏感 URL 路径请勿保存。

## 4. 验收与上线边界

在隔离测试库且 Redis 已运行的环境，安装项目服务与测试依赖，执行 `python -m pytest services/api/tests packages/core/tests -q`。买家工作台测试含 SQLite 与独立 PostgreSQL 用例。请勿使用生产库测试。前端在 apps/web 执行 `npm ci` 和 `npm run build`。

| 验收对象 | 当前能验证 | 仍需业务实测 |
|---|---|---|
| 来源、去重、评分 | 合成复用对、跨批次证据、人工 P@20 计算 | 每源至少 20 家，100 对手标错合并率 ≤2%，100 家标注 P@20 ≥75% |
| 首次价值 | 页面、预览、草稿审批、内部待办 | 两个真实来源、50 家去重企业、25 家高置信适配、首个有价值结果 ≤10 分钟 |
| 留存与商业化 | 观察、反馈、报价、收款登记与限额 | 真实周留存、首个付费试点、履约与服务成本 |
| 扩展 | 角色隔离测试、贸易样例、模拟签署状态 | 真实供应商许可与回执、多人隐私审查、PMF、浏览器扩展上机验收 |

试点覆盖公开检索、可选地点搜索、显式导入和真实任务转入。没有承诺实时贸易订阅、复杂工作流设计器、自动扣款、全站多租户或生产电子签章认证。上线前按审计报告另行完成 Sprint 0 发布检查。
