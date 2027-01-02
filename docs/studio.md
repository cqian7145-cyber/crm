# Lead Studio 自助版部署与验收

## 入口与边界

自助版根路径转到 /buyers。只运行独立的 api.buyers.cloud、worker 和新数据库，不复用个人版数据库、旧 CRM 令牌、静态成员名单或 .env。个人版仍按 [原流程](phase0.md) 启动。两种部署的客户和工作区不会自动迁移。

## 首次部署

1. 准备独立的 Supabase Auth 项目，开启邮箱验证与 OTP，把注册确认和 Magic Link 模板都设为显示 `{{ .Token }}`，配置自己的 SMTP 和发送限流。可选 Google OAuth 需将 https://你的域名/buyers 加入重定向白名单并设 STUDIO_GOOGLE_LOGIN=1。生产前用两个真实邮箱分别测试注册、再次登录、过期验证码、退出和邀请。
2. 将独立域名指向 Docker 主机，开放 80/443。需要 Python 3 和 Docker Compose v2。环境文件只在部署主机生成，替换以下示例参数。脚本拒绝覆盖已有文件。禁止提供 service_role 或 sb_secret 密钥。

```sh
python scripts/studio_setup.py --host studio.example.org --supabase-url https://PROJECT.supabase.co --publishable-key sb_publishable_REPLACE_ME
docker compose --env-file .env.studio -f compose.studio.yml config --quiet
docker compose --env-file .env.studio -f compose.studio.yml up -d --build
docker compose --env-file .env.studio -f compose.studio.yml ps -a
```

3. migrate 成功退出后，API 以独立 studio_runtime 角色检查 RLS。/health 仅表示进程存活，容器内 /ready 验证数据库角色和表。代理只公开 Web 与 /api。未登录访问 /api/studio/me 应为 401，/api/session 为 404。更换认证地址或公开密钥要重新构建 Web。变更数据库口令需先在数据库内完成轮换。不要输出完整 compose config 或上传环境文件。
4. 访问根路径，用邮箱验证码完成注册或登录，创建工作区。所有者可邀请管理员、业务员、只读成员，管理员可管理普通成员。邀请码仅对应指定邮箱，七天有效，重新发码使旧码失效。通过安全渠道手动分享。每账号可创建一个试用工作区，可加入多个。移除成员后新请求立即拒绝。退出调用 Supabase 本地会话注销，访问令牌应设置短有效期。离职必须移除成员。账号注销与身份冻结由认证项目管理员处理。

## 商品中心

在 /buyers 打开「商品中心」，维护商品、供应商、附件和历史版本。详见[商品中心与行业搜索](catalog.md)。

## 找买家

- 首次登录点击找买家，填写商品或 SKU、经营品类，选择角色和上限，预览并确认。照明、灯具等可自动生成英文搜索词，也可手动指定。缺少规格、价格或供货量时仍可研究，禁止报价。首期产品搜索支持新加坡。试用有 100 条累计入库额度，每工作区每天最多 10 个任务、30 次外部研究，按 UTC 计。单个工作区同时运行一个搜索。
- 默认关闭外部数据。核对来源使用范围后在 .env.studio 填写 BUYER_DISCOVERY_WORKSPACES（逗号分隔工作区 ID，所有租户授权时才使用 *）和 CRM_SOURCE_GRANTS。登录后通过 /api/studio/me 的 workspaces 字段取得 ID。下方仅示意，日期和授权编号必须替换。变更后重新执行 up -d。CRM_KILL_SWITCH=true 停止新外部研究和来源采集，已发送的请求无法撤回。

```dotenv
BUYER_DISCOVERY_WORKSPACES=替换为工作区ID
CRM_SOURCE_GRANTS='{"sg_acra":{"reference":"实际许可编号","until":"2000-01-01","research":true},"sg_gebiz":{"reference":"实际许可编号","until":"2000-01-01","research":true}}'
```

- ACRA 召回关键词匹配的在册主体，GeBIZ 提供历史授标。可选 serper_places 需要 SERPER_API_KEY，会将英文品类和角色发送给提供商，用户须勾选。预览展示计划调用数，恢复中断的租约可能重复请求第三方。供应商侧另设消费硬限额。系统不自动核算外部账单。
- 每步提交到现有客户库，返回批次入口。基于登记号、现有主体键和机构名做保守去重，跨来源无可靠共同标识时保留独立记录。任务取消只停止后续写入，已提交的批次仍在。队列租约 90 秒，异常中断仅重试一次。没有结果、部分失败与全部失败分开呈现。
- 企业详情可补充已核实官网，管理员经 company_website 授权读取同域页面。buyer_ai 另需 BUYER_AI_URL（HTTPS 对话端点）、BUYER_AI_MODEL 和 BUYER_AI_KEY。手动勾选后才发送受控产品信息与当前证据摘要。模型必须引用可定位原文，输出作为假设，无法修改采购状态。

## 核验与质量

商品适配按品类、角色、市场、规模、规格与起订量分别计 30、25、15、15、15 分。证据完整度等权统计网址或交易编号、品类、主体编号或地址、角色、数量与规格。完整度与证据真伪分开核验，时效折扣另算。官方来源按登记号或招标号提供复核链接。CSV 及团队数据回到内部原记录，不伪造公开链接。官网关键词命中不能证实买家身份。

历史授标为 HISTORICAL。团队近期活动为 SIGNAL。管理员核实原始询盘或样品请求，附 HTTPS 来源、摘录、发生与失效日期，才能设置 CONFIRMED。过期转 EXPIRED，撤回为 WITHDRAWN，其余为 UNKNOWN。确认不等于联系许可。不要将带访问口令的链接、私人邮箱原文填入核验记录。

真实抽检在授权后运行 `PYTHONPATH=packages/core:services/api python scripts/buyer_source_probe.py`。脚本只打印汇总，验证来源结构、日期、可生成链接及错误确认数，不代表链接逐项可访问。下一步按同一产品与市场取至少 100 家去重企业，人工打开来源、标记适合或不适合，逐一复核所有已确认需求。质量与费用页在每个来源前 20 家均标注后显示 P@20。记录样本量及日期。未标注时不能宣称准确率或询盘数。

## 运维

每天在受限目录运行以下备份。将文件加密后异地保存，另行备份认证项目配置与主机密钥。恢复只在隔离环境执行，先准备同版本 pgvector 和 studio_runtime 角色，禁止覆盖线上库。

```sh
umask 077
docker compose --env-file .env.studio -f compose.studio.yml exec -T db pg_dump -U postgres -Fc studio > studio.dump
# 以下命令在另一个演练主机运行
docker compose --env-file .env.studio -f compose.studio.yml exec -T db createdb -U postgres rehearsal
docker compose --env-file .env.studio -f compose.studio.yml exec -T db pg_restore --exit-on-error -U postgres -d rehearsal < studio.dump
```

验收时核对成员、企业、证据计数及租户隔离。升级前保存镜像提交号与备份，异常时切回旧镜像和匹配的数据库副本。不要对生产执行 downgrade 或 down -v。CI 对一次性数据库实测受限角色、恢复及启动，不验证公网证书、真实邮箱或商业转化。旧版包含 PDF 的依赖锁与自助版独立维护。
