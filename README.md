# LinuxTrace

**刘欢** · 学号 **121122024034** · 福建师范大学 · 2024 级网络空间安全一班  
《Linux 管理与应用》期末大作业

[![CI](https://github.com/kakalalaww/LinuxTrace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kakalalaww/LinuxTrace/actions/workflows/ci.yml)
[![Version](https://img.shields.io/badge/version-1.12.2-informational.svg)](CHANGELOG.md)
[![Release](https://img.shields.io/github/v/release/kakalalaww/LinuxTrace?sort=semver)](https://github.com/kakalalaww/LinuxTrace/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-134%20offline%20(132%2B2%20root%20skips)-brightgreen.svg)](#quality)
[![Coverage](https://img.shields.io/badge/coverage-55%25%20(threshold%2050%25)-brightgreen.svg)](docs/COVERAGE.md)
[![E2E](https://img.shields.io/badge/E2E-Chromium%20%2B%20Firefox%20(67%20checks)-blue.svg)](docs/TESTING.md)

> Configuration-change audit and explainable incident analysis for Linux.

LinuxTrace 将 Linux 配置变更从“磁盘文件修改”追踪到“线上是否真正生效”，并在故障发生时说明哪些变更与故障相关、哪些可以排除。它面向实验环境中的独立 Nginx 实例：采集 Audit、inotify 快照、服务与端口状态、HTTP 探针、Nginx 错误日志、systemd journal 以及可选的 eBPF bind 事件，由规则引擎输出带证据的候选原因、反证、缺失证据、恢复动作与修订历史。

项目提供只读 Web 控制台、CLI、可重复的现场验收场景（S01–S16）和基于历史运行记录的回放门禁。

## 界面

![LinuxTrace 态势总览](docs/images/screenshots/overview-light.png)

*态势总览：状态、未关闭故障、最近动态、探测与配置一致性、采集链路和 60 分钟活动趋势。*

![LinuxTrace 故障分析](docs/images/screenshots/incidents.png)

*故障分析：候选按证据权重排序，逐条理由绑定真实事件；同时段其他故障可直接跳转。*

![LinuxTrace 零候选故障](docs/images/screenshots/zero-candidate.png)

*未生成候选的故障单独说明，不展示无意义的 0 分结论。*

| 深色主题 | 移动端 390px |
|---|---|
| ![深色主题总览](docs/images/screenshots/overview-dark.png) | ![移动端总览](docs/images/screenshots/overview-mobile.png) |

更多截图见 [docs/images/screenshots](docs/images/screenshots)（时间线搜索、配置版本、只读回放）。

## 功能

- **变更追踪**：inotify 触发稳定快照；内容 SHA-256 与 uid/gid/mode 独立成版。相同内容重写不产生版本，权限变更会留下版本。
- **生效判定**：以磁盘版本、重载动作、新 worker 代际、入口与静态页探测结果分别判定，避免仅凭 `nginx -t` 成功或端口在听就认定生效。
- **故障归因**：业务故障与发布失败分域。规则输出 `listen_port_changed`、`backend_stopped`、`static_content_changed`、`bind_conflict` 等候选，逐条给出分值、事件引用、反证与缺失证据；分值表示规则权重，不是概率。
- **同时间窗关联**：详情页列出 15 秒内发生的其他故障，便于把一次变更引发的多条故障放在一起处理。
- **安全恢复**：仅 root CLI 可触发，接受白名单路径的配置或静态页快照；执行备份、`nginx -t` 候选校验、原子替换、重载、新 worker 代际与结果校验，失败回滚。
- **只读控制台**：五个视图（态势总览、事件时间线、配置版本、故障分析、只读回放），支持服务端全库搜索、hash 深链、JSON 导出、明暗主题与键盘操作；监听 127.0.0.1，无写接口。
- **回放与验收**：只读回放冻结判定时刻的候选与证据；S01–S16 场景在真实 VM 上执行并归档原始事件、断言、数据库备份。
- **证据保留**：`linuxtrace prune` 只清理未被故障证据引用的旧探针事件，执行前备份。

## 架构

~~~text
inotify ──► 稳定快照与对象库 (SHA-256, uid/gid/mode)
auditd  ──► Audit 事件归并（auid/euid/pid/paths）
systemd / proc / ss ──► 服务、进程代际与端口
HTTP 探针 ──► entry / static / backend / candidate（独立连接、正文校验）
Nginx error.log / journal / eBPF bind（可选）
                              │
                   标准化事件 · SQLite WAL · 幂等 ID
                              │
                     规则引擎（纯函数，可回放）
                              │
          候选原因 · 理由 · 反证 · 缺失证据 · 修订 · 恢复动作
                              │
        只读 Web / CLI / 回放     root CLI：check / reload / restore / prune
~~~

关键设计：

- **四个维度分离**：磁盘配置版本、发布动作、运行侧生效证据、业务探测结果各自记录，再由规则关联。
- **可回放**：规则是纯函数；`make replay-check` 将 48 次 R7 验收的事件日志重放两次，并核对 33 个已记录的候选/分数/分类结论；同时审计 51 个候选项的分值加和、运行时证据、事件存在性与因果顺序契约，并执行 192 项变质不变性检查。
- **读取安全**：Web 以普通用户运行于本机，所有动态文本通过 textContent 渲染，无外部资源；CSP、CORP、X-Frame-Options 等响应头由测试覆盖。

详细设计见 [docs/DESIGN.md](docs/DESIGN.md)。

## 快速开始

### 离线开发（Linux 或 WSL2）

~~~bash
git clone git@github.com:kakalalaww/LinuxTrace.git
cd LinuxTrace
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
make test          # 134 tests（非 root 环境跳过 2 项 root/bpf 用例）
make lint typecheck syntax
~~~

浏览器 E2E（无需 VM）：

~~~bash
python -m playwright install chromium firefox
make e2e                                     # Chromium，67 checks
LT_E2E_BROWSER=firefox make e2e              # Firefox，67 checks
~~~

### 实验 VM 部署（Ubuntu 24.04）

依赖：systemd、Nginx、auditd、Python 3.12；eBPF 可选，需要 clang 与 libbpf 头文件。

~~~bash
cd /home/lh034/LinuxTrace
sudo make setup          # 创建用户/目录/venv/配置/审计规则/systemd，构建 eBPF，启动服务
make doctor              # 环境与权限检查
make smoke               # 服务、HTTP、API 与 CLI 冒烟
make scenario CASE=S03   # 真实场景：切换 18080 → 18081 并归因
~~~

Web 控制台只监听 VM 本地 127.0.0.1:18765，通过 SSH 隧道访问：

~~~bash
ssh -N -L 18765:127.0.0.1:18765 lh034@<vm-host>
# 浏览器打开 http://127.0.0.1:18765
~~~

VM 地址与操作细节见 [docs/OPERATIONS.md](docs/OPERATIONS.md) 与 [docs/DEMO.md](docs/DEMO.md)。

## 使用

### Web 控制台

| 视图 | 说明 |
|---|---|
| 态势总览 | 当前状态、4 项 KPI、故障与最近动态、四路探测、配置版本、采集链路、活动趋势 |
| 事件时间线 | 配置、身份、服务/端口、探针、日志、eBPF 与动作；来源筛选、全库搜索、展开 payload、导出 JSON |
| 配置版本 | 快照列表与内容/元数据详情、相对上一版 diff、语义字段变化、Audit 操作身份 |
| 故障分析 | 候选与分值、逐条理由、反证、缺失证据、恢复动作、修订历史、同时段其他故障、JSON 下载 |
| 只读回放 | 冻结候选与证据，按原始事件时间逐步回放故障窗口 |

键盘操作：`1–5` 切换视图，`/` 聚焦时间线搜索，`P` 暂停/继续自动刷新，`R` 刷新，`T` 切换主题，`Esc` 清空搜索。

### CLI

~~~bash
./.venv/bin/linuxtrace status
./.venv/bin/linuxtrace events --limit 30
./.venv/bin/linuxtrace incidents
./.venv/bin/linuxtrace incidents <incident_id>
./.venv/bin/linuxtrace replay --input tests/fixtures/port-change-no-audit.jsonl --json
./.venv/bin/linuxtrace doctor

# 以下需要 root
sudo ./.venv/bin/linuxtrace action check
sudo ./.venv/bin/linuxtrace action reload
sudo ./.venv/bin/linuxtrace restore --snapshot config-0001 --dry-run
sudo ./.venv/bin/linuxtrace restore --snapshot config-0001 --confirm
sudo ./.venv/bin/linuxtrace prune --older-than-days 7 --dry-run
~~~

`restore` 仅接受 `config` 与 `static` 两个角色的快照；先执行 `--dry-run` 再 `--confirm`。其余常用入口（`make acceptance`、`make smoke`、`make benchmark`、`make export` 等）见 [Makefile](Makefile)。CLI 缺省读取 `/etc/linuxtrace/config.json`，可用 `--config` 或 `LINUXTRACE_CONFIG` 覆盖。

## 质量

| 检查 | 结果 |
|---|---|
| 离线测试 | **134**（WSL 132 通过 + 2 项 root/bpf 跳过；VM root 134 通过） |
| 行覆盖率 | **55%**（5,097 statements / 2,273 missed），阈值 **50%** |
| 类型检查 | mypy 全包 31 个文件通过，零模块豁免 |
| Lint | ruff 通过 |
| 浏览器 E2E | Chromium + Firefox 各 **67** 项，覆盖五视图、全库搜索、深链、修订、回放、a11y 与 WCAG 对比度 |
| 记录回放门禁 | 48 个 R7 run（2,577 events）两次重放结果一致，33 个候选/分数结论复现，51 个候选通过证据契约审计，192 项变质检查通过 |
| 现场验收（R7） | S01–S16 × 3 = 48/48 runs，873/873 断言（2026-12-24，VM，rule v3，commit `e098cd6`） |
| 构建与发布 | wheel/sdist 含前端与字体；push `v*` tag 自动生成 GitHub Release（含导出包与 SHA256SUMS） |

~~~bash
make check         # lint + mypy + syntax + tests + repo-check + replay-check
make coverage      # pytest coverage.py，fail-under=50
make e2e
~~~

测试分层与统计口径见 [docs/TESTING.md](docs/TESTING.md)、[docs/COVERAGE.md](docs/COVERAGE.md)、[docs/TYPECHECK.md](docs/TYPECHECK.md)。

## 项目结构

~~~text
src/linuxtrace/
  collectors/        inotify、audit、nginx 日志、journal、探针、服务/端口、eBPF tail、collector
  correlation/       可解释规则引擎与实时分析服务
  lab/               Nginx 基线配置、辅助进程、S01–S16 场景框架
  web/               只读 HTTP API 与前端（原生 JS/CSS，自托管字体）
  storage.py          SQLite WAL、对象库、检查点、保留策略
  snapshots.py        内容与元数据快照、差异
  nginx_semantics.py  受控配置语义抽取
  actions.py          记录式 check/reload
  restore.py          白名单恢复、校验与回滚
  replay.py           离线回放
  cli.py              命令行入口
configs/             配置、Nginx 模板、audit 规则、systemd 单元
deploy/              安装、卸载、启停脚本
bpf/                 bind 追踪器（C + libbpf loader）
scripts/             doctor、smoke、benchmark、report、export、UI E2E、R7 回放/证据契约与变质校验
tests/               134 个离线测试与 fixtures
artifacts/           验收运行、截图、基准、质量证据、导出包
docs/                设计、实验、运维、API、测试与开发记录
~~~

## 文档

- [docs/README.md](docs/README.md) — 文档总览
- [DESIGN](docs/DESIGN.md) · [API](docs/API.md) · [OPERATIONS](docs/OPERATIONS.md) · [EXPERIMENTS](docs/EXPERIMENTS.md) · [UPSTREAM](docs/UPSTREAM.md)
- [TESTING](docs/TESTING.md) · [COVERAGE](docs/COVERAGE.md) · [TYPECHECK](docs/TYPECHECK.md) · [DEMO](docs/DEMO.md)
- [RELEASING](docs/RELEASING.md) — versioning, evidence collection, tagging and Release workflow
- [CHANGELOG](CHANGELOG.md) · [CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [CODE_OF_CONDUCT](CODE_OF_CONDUCT.md)
- 开发记录（历史材料）：[PROGRESS](docs/development/PROGRESS.md) · [WORKLOAD](docs/development/WORKLOAD.md) · 迭代说明 `UPGRADE2`–`UPGRADE10`
- 实验报告草稿：[PDF](report/LinuxTrace_实验报告_草稿.pdf) · [DOCX](report/LinuxTrace_实验报告_草稿.docx) · [Markdown](report/LinuxTrace_实验报告_草稿.md)

## 适用范围与限制

- 实验环境为单台 Ubuntu 24.04 VM 上的独立 Nginx 实例；不适用于多租户或生产环境的通用变更管控。
- 语义解析只覆盖受控单文件内直接的 `listen` 与 `proxy_pass`；不展开 `include` 或变量，其余变化以原始 diff 展示。
- GitHub 托管的 CI 执行离线测试、R7 回放/证据契约/变质门禁、Chromium/Firefox E2E、打包与 eBPF 对象编译；完整的 48 次现场验收需要实验 VM，未在 GitHub Actions 中运行。
- 当前规则集的候选分值是确定性的证据权重，不代表统计概率；未引入机器学习模型。
- 实验报告草稿未套用课程官方模板，正式提交前需替换为指定模板并核对格式要求。

## 贡献、安全与许可

- 贡献流程：[CONTRIBUTING.md](CONTRIBUTING.md)
- 漏洞报告与部署边界：[SECURITY.md](SECURITY.md)
- 行为准则：[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- 许可证：[MIT](LICENSE)；第三方字体 Inter、JetBrains Mono 使用 SIL Open Font License 1.1（许可证位于 `src/linuxtrace/web/static/fonts/`）。

## 致谢

课程：《Linux 管理与应用》期末大作业。第三方字体与工具见 [docs/UPSTREAM.md](docs/UPSTREAM.md)。
