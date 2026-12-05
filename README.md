# clawhunt-2281-ip-consent-gate

个人 IP 内容助手 · 嘉宾授权登记与未授权录音的处理拦截（工单 #2281，backend / medium）。

录音进入 AI 处理之前，必须先在项目上登记嘉宾授权；处理接口按节目形态与授权范围做硬拦截，
不满足时返回 409 并给出「哪位嘉宾缺哪项」的逐条清单。

## 1. 交付范围

| 交付物 | 位置 |
| --- | --- |
| `ip_consents` 模型 | `app/models.py`（`IpConsent`，含统一审计列与软删除） |
| 三张表与索引 | `app/models.py` + `alembic/versions/0001_ip_consents.py` |
| 授权接口 POST / GET / DELETE | `app/api/ip.py` |
| 处理前校验函数 | `app/services/consent.py`（`evaluate_gate` / `evaluate_artifact` / `recompute_status`） |
| 扫描件校验与落盘 | `app/services/storage.py` |
| 单元与接口测试 | `tests/test_consent_gate_unit.py`、`tests/test_consent_api.py`、`tests/test_attachment.py` |
| 规则表 | 本文第 3 节 |
| 机器可读证据 | `docs/checks/` |

## 2. 依赖与运行环境

- Python 3.11+（实测 3.11.9）
- FastAPI 0.115.6 / SQLAlchemy 2.0.36 / Alembic 1.14.0 / Pydantic 2.10.4 / python-multipart 0.0.29
- 生产库 PostgreSQL 16（实测 16.16，走 psycopg 3）；测试默认 SQLite，也可切到 PostgreSQL 16 复跑
- 无需 Redis、无需 Docker、无需任何外部 SaaS；不含向境外发送数据的第三方 SDK

```bash
python -m venv .venv
.venv/Scripts/activate        # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

启动（配置全部来自环境变量，代码与仓库里没有任何连接串口令）：

```bash
export IP_DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<db>"
export IP_ATTACHMENT_DIR="./var/attachments"
export IP_AUTO_CREATE_SCHEMA=0        # 生产用 alembic 建表；本地留空则自动建表
export IP_BUSINESS_TZ="Asia/Shanghai" # 业务「当天」按该时区取日期
alembic upgrade head
uvicorn app.main:app --port 8000
```

预期输出：`Application startup complete.`；`GET /api/ip/health` 返回 `{"status":"ok"}`。

## 3. 规则表

授权有效性 = 时间窗口有效 且 授权范围覆盖所需用途；`consent_status` 由授权增删自动重算。

| 编号 | 规则 | 落点 |
| --- | --- | --- |
| R1 | 对谈 `interview` / 讲座 `lecture`：至少 1 位嘉宾授权有效即放行处理 | `app/services/consent.py::evaluate_gate` |
| R2 | 现场版 `on_site`：`guest_names` 中每位出镜嘉宾都必须授权有效，缺一位即拦截 | 同上 |
| R3 | 现场版未填写 `guest_names` 直接判不通过（无法枚举出镜嘉宾） | 同上，`GUEST_LIST_EMPTY` |
| R4 | `valid_until` 早于业务当天即失效；等于当天仍有效 | 同上，`EXPIRED` |
| R5 | `valid_from` 晚于业务当天视为尚未生效 | 同上，`NOT_STARTED` |
| R6 | 所需范围 = 形态基础范围 + 本次 `stages` 追加范围 | `required_scopes_for` |
| R7 | `scopes` 不含 `clips`：禁止生成切片脚本（409 `CONSENT_SCOPE_DENIED`） | `evaluate_artifact` |
| R8 | `scopes` 不含 `episode`：禁止生成节目介绍（409 `CONSENT_SCOPE_DENIED`） | `evaluate_artifact` |
| R9 | 处理不满足时 409，`missing[]` 逐嘉宾列出 `missing_scopes` 与 `reasons` | `POST /process` |
| R10 | 增删授权后自动重算 `consent_status`：`missing` / `partial` / `complete` | `recompute_status` |
| R11 | 扫描件只收 PDF / JPG / PNG，≤ 10MB，且文件头必须与类型一致 | `app/services/storage.py` |
| R12 | 同一项目同一嘉宾只允许一条有效授权；删除为软删除，删除后可重新登记 | `uq_ip_consents_project_guest` 部分唯一索引 |

各形态的基础所需范围：

| show_type | 基础范围 | 说明 |
| --- | --- | --- |
| `interview` 对谈 | `voice` + `episode` | 需要声音授权做转写，需要节目授权出介绍 |
| `lecture` 讲座 | `voice` + `episode` | 同上 |
| `on_site` 现场版 | `voice` + `portrait` + `episode` | 现场出镜涉及肖像，逐人足额校验 |

`consent_status` 判定（与形态无关，只看授权覆盖度）：

| 状态 | 含义 |
| --- | --- |
| `missing` | 项目下没有任何有效授权记录 |
| `partial` | 已有授权，但仍不满足处理条件（缺人 / 过期 / 缺范围） |
| `complete` | 满足该形态的处理条件 |

## 4. 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/ip/projects` | 建项目（`show_type`、`guest_names`），现场版必须给名单 |
| GET | `/api/ip/projects/{id}` | 读项目与当前 `consent_status` |
| POST | `/api/ip/projects/{id}/consents` | JSON 登记授权 |
| POST | `/api/ip/projects/{id}/consents/attachment` | multipart 登记授权 + 上传扫描件 |
| GET | `/api/ip/projects/{id}/consents` | 列出授权并回带项目 `consent_status` |
| DELETE | `/api/ip/projects/{id}/consents/{consent_id}` | 软删除授权并重算状态 |
| GET | `/api/ip/projects/{id}/consents/status` | 只读预检，返回逐嘉宾结论与缺失清单 |
| POST | `/api/ip/projects/{id}/process` | 录音进入 AI 处理；不满足返回 409 |
| POST | `/api/ip/projects/{id}/artifacts/clips` | 生成切片脚本（要求 clips 范围） |
| POST | `/api/ip/projects/{id}/artifacts/episode` | 生成节目介绍（要求 episode 范围） |

多租户上下文由请求头 `X-Org-Id` / `X-Site-Id` / `X-Actor-Id` 带入；跨组织访问返回 404。

409 响应体（`detail`）示例字段：`code`、`allowed`、`consent_status`、`show_type`、`required_scopes`、
`checked_on`、`missing[]`（`guest_display_name` / `guest_key` / `missing_scopes` / `reasons` / `reason_text`）、
`violations[]`、`not_in_cast[]`、`guests[]`。

## 5. 测试

```bash
python -m pytest -q                                          # SQLite，51 passed
IP_TEST_PG=1 PG_HOST=... PG_PORT=... PG_PASSWORD=... \
  python -m pytest -q                                        # 同一套用例跑 PostgreSQL 16，51 passed
```

机器可读证据与原始输出：

| 文件 | 内容 |
| --- | --- |
| `docs/checks/pytest-sqlite.log` | SQLite 全量用例逐条结果（51 passed） |
| `docs/checks/pytest-postgres16.log` | 同一套用例在 PostgreSQL 16.16 上逐条结果（51 passed） |
| `docs/checks/ac-states.log` | AC1..AC4 的 20 条状态断言（固定字段 AC/状态项/期望值/实测值/证据/结论） |
| `docs/checks/http-smoke.log` | 11 步 HTTP 链路实跑记录（经 ASGI 传输层，含 409 拦截与补齐后放行） |
| `docs/checks/alembic-pg16.log` | 迁移在 PG16 上 upgrade head 的原始输出与结构核对 |
| `docs/checks/coverage-sqlite.log` | 覆盖率实测（app/ 合计 98%） |
| `docs/checks/run-checks.log` | `scripts/run_checks.py` 一条命令跑完四步（pytest → AC 断言 → HTTP 冒烟 → 日志归一）的总输出 |
| `docs/checks/anonymous-access.log` | 匿名可读实测：codeload 归档 200（41 个文件）与 raw README 200，均不带凭据 |

复跑证据（无需数据库口令即可跑前两项）：

```bash
python scripts/ac_matrix.py        # 重写 docs/checks/ac-states.log
python scripts/http_smoke.py       # 重写 docs/checks/http-smoke.log
PG_HOST=... PG_PORT=... PG_PASSWORD=... python scripts/migration_evidence.py  # PG16 迁移 + 结构核对
python scripts/verify_anonymous_access.py   # 匿名可读性：codeload 归档与 raw README 均需 200
```

## 6. 目录结构

```
app/
  api/ip.py            授权、处理前校验、产物生成的 HTTP 层
  services/consent.py  授权判定纯函数与 consent_status 重算
  services/storage.py  扫描件类型/大小/魔数校验与落盘
  models.py            ip_projects / ip_consents / ip_artifacts
  schemas.py           Pydantic 出入参
  domain.py            词表、范围常量与归一化函数
  config.py            环境变量配置与业务时区
  db.py / deps.py      引擎、会话、多租户上下文
  main.py              应用装配
alembic/               迁移环境与 0001 初始迁移
tests/                 单元 + 接口 + 附件用例
scripts/               AC 证据、HTTP 冒烟、PG16 迁移与核对
docs/checks/           实测输出（测试、AC、冒烟、迁移）
```

## 7. 与相邻工单的对接点（当前均为 mock）

| 对接方 | 现状 | 对接点 |
| --- | --- | --- |
| 录音上传与转写（音频工单） | mock | `POST /process` 成功后返回 `job.state=queued` 与 `job.downstream=mock://ip-processing/queue`，真实实现替换此处入队 |
| 对象存储（文件服务工单） | mock | `attachment_key` 现为本地相对键 `consents/{project_id}/{type}/{sha256前32}.{ext}`；接对象存储时只替换 `store_attachment` 的写入实现，键格式保持不变 |
| 身份与权限（SSO 工单） | mock | 请求头 `X-Org-Id` / `X-Site-Id` / `X-Actor-Id` 由 `app/deps.py::get_tenant` 解析，接网关后改为从令牌解出 |
| 切片与节目介绍生成（内容生成工单） | mock | `artifacts/clips`、`artifacts/episode` 返回固定结构的 `payload`；真实模型接入时保留 `consent_snapshot` 落库 |
| 操作审计（审计工单） | 预留 | 三张表均含 `created_by` / `updated_at` / `deleted_at`，授权删除为软删除，可直接被审计消费 |

## 8. 已知限制

- 授权书扫描件落本地磁盘（`IP_ATTACHMENT_DIR`），未接对象存储；生产需换成文件服务并保留同一键格式。
- 未做 OCR 抽取授权书编号，`consent_doc_no` 由登记人手工录入。
- 未实现授权到期前的提醒任务，`valid_until` 只在读取与处理时判定。
- 现场版名单只支持按姓名逐一比对（NFKC 归一 + 忽略大小写），不支持一人多名或多条授权合并。