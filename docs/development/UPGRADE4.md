# 第四轮：面向 GitHub 开源标准的工程化升级（v1.3.0）

> 背景：用户指出“老师是 GitHub 社区知名专家，要求很高”，并授权把项目推上 GitHub、自行配置。此前三轮偏重系统功能、真实验收与规则升级，但以开源仓库的工程标准审视仍有明显短板。本轮先诚实研判差距，再补齐工程化/运维/安全/可发现性，并已实际创建 GitHub 仓库、推送代码、配置 CI/Release。

## 1. 如果按 GitHub 专家标准审视：之前哪里不够

| 缺口 | 之前的状态 | 评价 |
|---|---|---|
| 远程托管 / 可见性 | 只有本地仓库，无 remote、无 release、无 CI 运行记录 | 再好的代码也无法复现/协作，是首要短板 |
| CI/CD | 没有任何 workflow；测试/检查全靠本地手工跑 | GitHub 专家首先看 Actions 是否绿、是否真跑测试 |
| 开源合规文件 | 无 LICENSE、CONTRIBUTING、SECURITY、CHANGELOG、CODE_OF_CONDUCT；只有 AGENTS.md 内部纪律 | License 缺失意味着法律上不可复用；贡献/安全渠道缺失 |
| 打包/元数据 | 无 pyproject.toml；仅靠 PYTHONPATH=/opt/linuxtrace/src 与虚拟机部署 | 无法 pip install -e .，对开发者不友好 |
| 静态质量 | 首次 ruff（默认规则）指出 246 项；E/F/I 基线下 609 项（大量测试一行多语句、未使用 import/变量、死代码） | 专家会认为没有 lint/清理；其中还暴露真实死代码（如 if False 代码） |
| 测试/覆盖率 | 65 个测试、无 coverage 度量；无 Web 安全契约测试；prune/保留策略不存在 | 长期运行 DB 无限增长、没有 retention；安全边界未测试 |
| API/运维文档 | README 很长但无独立 API 参考、无运维/保留/故障排查手册 | 外部用户不知道端点、错误码、备份/清理/重启行为 |
| 视觉/可发现性 | README 无截图、无 badge；无 repo topics/description；无 release/tag | 展示与检索性弱 |
| 数据生命周期 | DB 只增不减；虽然有界实时分析缓解 CPU/RSS，但 DB 仍按 ~13MB/h 增长（估算） | 专家会问“跑一周后呢？备份/清理在哪？” |
| 代码结构 | scenarios.py 1,724 行单文件；无类型检查；无属性/模糊测试；CI 无法运行真实 VM 场景 | 仍是已知架构债（本轮不假装已完全解决） |
| Web 安全 | 只读 allowlist/CSP 已有，但无安全回归测试；无 URI 长度限制/Permissions-Policy/CORP/OPTIONS 统一 405 | 边界可进一步收口 |

**承认：** 只到“功能做出来、真实跑通”不够；上面这些是 GitHub 社区一眼会看的工程信号，本轮补齐主要部分，剩余架构债在 §4 明确列出。

## 2. 本轮做了什么（v1.3.0）

### 2.1 GitHub 托管与仓库配置
- 使用本机已有凭据（不写入仓库/日志）创建私有仓库 **https://github.com/kakalalaww/LinuxTrace**（账号 kakalalaww；现为 private，因仓库含姓名/学号/报告草稿与内网实验地址，公开前请自行确认隐私；可一条命令改 public 或加老师 collaborator）。
- 推送全部历史（原 main 到 0a5544a），随后推送 v1.3.0 工程化提交；配置描述、topics（linux / auditd / ebpf / nginx / observability / configuration-management / fault-localization / sre）、issues 开启。
- 计划在 CI 绿后打 tag v1.3.0 + GitHub Release（附带 zip 产物与报告 PDF）。
- 自动化 SSH/访问密钥与 token 均不进入仓库、导出包或提交；仓库 README 的首轮个人信息仅处于 private 仓库。

### 2.2 CI（.github/workflows/ci.yml）
- 触发：push main、pull_request、workflow_dispatch；权限 contents: read；concurrency 取消旧任务。
- Job **offline-checks**（ubuntu-24.04, Python 3.12）：ruff E/F/I 基线 → compileall + bash -n + node --check → 72 离线测试（coverage run）→ coverage report/xml → scripts/check_repo.py；上传 coverage.xml artifact。
- Job **bpf-object-build**：apt 安装 clang/libbpf-dev/libelf-dev，make -C bpf bind_trace.bpf.o，验证 eBPF C 目标文件可编译（compile-only；完整 libbpf loader/ringbuf 运行需 VM，仍由真实 S03/S05 验收验证，不在 CI 假装执行）。
- CI 不依赖任何秘密、网络服务或 VM；私有仓库 Actions 正常可用（运行结果见 §3）。
- 注意：本仓库的 .github/modernize/ 是运行环境自动产生的无关 agent hooks，已由 .gitignore 忽略、不提交、不进入导出包；只有 .github/workflows/ci.yml 是项目 CI。

### 2.3 静态质量门禁
- 引入 pyproject.toml：项目元数据、Python>=3.12、MIT license、可选 dev 依赖 ruff/coverage、console script linuxtrace、web static package data、ruff 配置（select E4/E7/E9/F/I，忽略测试紧凑断言的 E701/E702）、coverage 配置。
- 修复 609 项 E/F/I 基线问题（其中 ruff 自动修 77 项：未使用 import、import 排序；手动修 17 项：未使用变量、死代码、lambda 赋值、ambiguous 名）。清理的真实死代码示例：S11 的 if False 无效 wait_new_snapshot 表达式、restore.py 的 if False 局部变量、engine/overview 未使用局部变量；行为测试全过。
- ruff 当前 **All checks passed!**；证据 artifacts/quality/ruff.txt。
- Makefile 增加 lint / syntax / repo-check / coverage / check / ci / prune-dryrun，修复重复 .PHONY 与过期 S01–S14 帮助文案。
- scripts/check_repo.py（stdlib）：必需文件、版本一致性、JSON/rule_version v2、48 个正式 run 目录与 873 断言完整性、相对 Markdown 链接、bash/node 语法、明显的私钥/token 字面量扫描；当前通过；证据 artifacts/quality/repo-check.txt。

### 2.4 测试与覆盖率
- 新增 tests/test_prune.py（3：dry-run 不改、确认只删未引用旧 probe、保留 evidence/incident/非 probe/近期、幂等、vacuum）；
- 新增 tests/test_web_security.py（4：static allowlist 与 traversal、安全响应头、HEAD 无正文/五种写方法 405/OPTIONS、超长 URI 414）；
- 单测 **65 → 72**（WSL 非 root：70 pass + 2 skip；VM root：72 OK）。
- 实测覆盖率（非 root WSL，coverage 7.18）：**总体 44%（4,922 stmts / 2,736 missed）**；核心引擎 **92%**、storage 85%、snapshots 87%、audit parser 85%、logs 88%、inotify 87%、server 74%、overview 79%；restore 32%（root 路径由 VM 真实验收覆盖）；scenarios/collector/journal 为 live-only（48 次真实验收覆盖，离线 mock 意义不大）。完整表与解释：[docs/COVERAGE.md](COVERAGE.md)、artifacts/quality/coverage.txt。没有用 exclude 美化数字。

### 2.5 数据生命周期：安全保留策略 linuxtrace prune
- Store.prune_probe_history(cutoff_us, dry_run, vacuum)：只删除“旧于阈值且未被任何 incident_evidence 引用”的 probe.result 事件及对应 probes 行；incident/candidates/evidence/revisions/snapshots/actions/audit/bpf/nginx/日志/state 全保留；FK + NOT EXISTS 双保护；幂等；vacuum 可选。
- CLI：linuxtrace prune --older-than-days N --dry-run | --confirm [--vacuum] [--json]；必须显式 dry-run 或 confirm；confirm 需 root，且先一致备份到 exports/prune-backups/linuxtrace-pre-prune-<UTC>.sqlite3；输出事件/probe 前后数、保护数、可删数、DB 字节变化。
- Makefile prune-dryrun（RETAIN_DAYS 默认 7）；docs/OPERATIONS.md 含 cron 示例、边界与排除项；docs/API.md 明确无 prune HTTP 端点（仅 CLI）。
- 实跑（VM，2026-12-23 20:56 CST）：生产 DB make prune-dryrun（7 天）：旧 probe 0、可删 0（数据均在 7 天内，不为了演示删真实证据）；生产数据未被修改。
- 真实规模验证（**DB 副本**，不动生产）：副本 events 8,491/probes 8,448、incidents 2/evidence 20/snapshots 4/actions 1；cutoff=now+1s 下旧 probe 8,448，其中受证据保护 3、可删 8,445；删除后 events 46/probes 3，incidents 2、evidence 20、snapshots 4、actions 1 全部保留，evidence probe 事件缺失 0；不 VACUUM 时文件仍 7.86MB（空闲页），加 --vacuum 后 DB **7,925,760 → 208,896 bytes（约 −97.4%）**，vacuum_error 无。证据 artifacts/quality/prune_live_copy.txt 与 PROGRESS。
- 边界：旧 solved incidents 在 900s lookback 外不会被迟到证据修订（已有的明确 trade-off）；prune 不会删除 evidence-referenced probe；不是通用日志轮转/归档系统。

### 2.6 Web 安全加固
- 响应头新增 Permissions-Policy（camera/mic/geolocation/payment 关闭）、Cross-Origin-Resource-Policy: same-origin；保留 CSP、nosniff、DENY、no-referrer、no-store。
- 新增 do_OPTIONS → 405 JSON（与写方法一致）；请求 URI >4096 → 414 uri_too_long；static allowlist 保持（traversal 404）。
- 新增 4 项安全契约测试；真实 VM Web 服务同步更新（重启后 smoke 11/11；待执行见 §3）。

### 2.7 文档与展示（开源可读性）
- 新增 LICENSE（MIT，2026 刘欢）、CONTRIBUTING.md（纪律/no fabricated numbers/规则变更流程/PR checklist）、SECURITY.md（威胁模型、报告渠道、in/out of scope）、CHANGELOG.md（1.0.0→1.3.0）、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md、本 UPGRADE4。
- README：CI/License/Python/Version/Tests badges；docs/images/ 真实界面截图（总览、S03 证据链、S09 反证、实时总览）；界面预览、Quality gates、API/运维/安全/贡献入口、v1.3 说明；tests 72 等数字更新。
- report/ 24 页草稿保持与 v1.2.0 规则实测一致；本轮不改规则/场景/正式 artifacts（R3 48 runs、873 断言、commit a3f1500 仍为最新验收记录）；仅在报告/文档注明 v1.3.0 为工程化加固（代码行为未改）。版本 __version__ 1.2.0→1.3.0，rule_version 仍 v2。

## 3. GitHub 配置与验证结果

- 仓库：https://github.com/kakalalaww/LinuxTrace （private）
- Topics / description：已配置（见 §2.1）。
- CI：push 19f93a5 后自动运行 **CI run 51337304408（completed/success，两个 job 全绿）**；详见下方 CI 运行记录。
- Release：**v1.3.0** annotated tag（指向 28decfa）与 **GitHub Release 已创建**：https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.3.0 （release id 494594907）；资产已上传：LinuxTrace_submission_20261223-210141.zip（16.8MB）、LinuxTrace_submission_20261223-210141.tar.gz（16.4MB）、LinuxTrace_report_draft_26pages.pdf（2.48MB）。后续 CI run **51338494404（28decfa）也 completed/success**。
- VM 验证（2026-12-23 20:56 CST，同步 v1.3.0 后重启 collector/web）：LinuxTrace 1.3.0；make test **72 OK**（root）；make smoke **11/11**；make prune-dryrun 生产 DB 预览 0 可删、未写；curl 检查响应头含 Permissions-Policy/Cross-Origin-Resource-Policy/CSP/no-store 等；OPTIONS /api/events → 405 JSON；/api/health 1.3.0/rule v2/events 8403/incidents 2；六服务 active。

### CI 运行记录

- 触发：push 19f93a5 → main（2026-12-23T12:54:45Z，CST 20:54:45）。
- **Run 51337304408 — CI — completed / success**：https://github.com/kakalalaww/LinuxTrace/actions/runs/51337304408
  - Job 158599379771 **lint + 72 offline tests + integrity — success**（12 steps 全部 success）：ruff E/F/I 通过；compileall/bash -n/node --check；72 离线测试 + coverage（上传 coverage.xml artifact）；repo-check 通过。
  - Job 158599380397 **eBPF bind object compiles (clang, compile-only) — success**（apt clang/libbpf-dev/libelf-dev；make -C bpf bind_trace.bpf.o 成功）。
- 后续提交 28decfa（v1.3.0 报告/CI/证据/文档收尾）再次触发 **run 51338494404 — completed/success**（同样两 job 全绿）。两次 CI 均一次通过，无失败重跑/修复；workflow 状态 active，path .github/workflows/ci.yml。
- 说明：CI 不运行真实 VM 场景（需要 root/nginx/auditd/eBPF 的专用 runner）；完整 48-run 验收记录见 EXPERIMENTS 第 11 节。

## 4. 仍未解决 / 不假装解决

- 隐私/可见性：仓库当前 private；README/报告含真实姓名/学号与内网实验 IP。是否公开、邀请老师 GitHub 账号需用户决定（我可执行改 public/加 collaborator）。公开前建议删学号或使用化名版本。
- 架构：lab/scenarios.py 1,724 行单文件仍是最大技术债；没有正式类型检查（mypy/pyright）与属性测试；真实 VM 验收不在 CI 自动跑（需要专用 runner/VM，成本高）；eBPF CI 仅编译目标文件，不加载运行。
- 覆盖率总体 44% 未达“高覆盖”标准；核心规则 92% 但 live harness 0% 离线。
- 静态质量只选 E/F/I 基线，未跑 mypy/bandit/semgrep 全量；shell 未跑 shellcheck 全量（仅 bash -n）。
- 保留策略只清旧 probe；未实现通用 TTL/归档/自动定时器（只给 cron 示例，未启用）。
- 外部：正式课程通知/模板/截止仍未知（与代码质量独立）；原计划书凭据需用户处理。
- 下一步优先级：拆分 scenarios.py → 加类型检查 → 真实环境 CI runner/离线回放 goldens → 公开仓库/Pages 演示页（需用户确认隐私）→ 完善 retention 定时器与自动化备份校验。
