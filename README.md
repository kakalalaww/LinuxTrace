# LinuxTrace

[![CI](https://github.com/kakalalaww/LinuxTrace/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kakalalaww/LinuxTrace/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![Version](https://img.shields.io/badge/version-1.9.0-informational.svg)](CHANGELOG.md)
[![Offline tests](https://img.shields.io/badge/offline%20tests-114%20(112%2B2%20root%20skips)-brightgreen.svg)](#quality-gates)

**基于 Linux Audit 与状态快照的配置变更追踪及故障关联分析系统**

《Linux 管理与应用》期末大作业项目（福建师范大学 · 2024 级网络空间安全一班 · 刘欢 · 121122024034）

> 核心问题：**一次配置修改有没有真正生效？它能否解释用户看到的故障？**
>
> LinuxTrace 在一台独立 Ubuntu 24.04 实验虚拟机上，把「磁盘配置版本 → 发布/重载动作 → 运行侧生效证据 → 业务健康结果」分开观测，围绕独立 Nginx 实例（18080→18081 备选，反向代理到 19090 的后端）产生真实配置变更、服务/端口/进程、Audit 身份、Nginx 日志、HTTP 探针与可选 eBPF bind 证据，用可解释规则给出候选原因排序、反证、缺失证据和恢复动作。

## 界面预览（v1.8 收敛版：更少装饰、故障优先、说人话）

![v1.8 态势总览：故障/动态优先，卡片行对齐](docs/images/ui-v1.8/overview-light.png)

*态势总览：Hero 一句话状态 → 4 KPI → **故障态势 + 最近动态**（首屏即见）→ 业务探测 + 版本与生效状态 → 采集链路 + 系统活动。已移除 Command Palette、英文 eyebrow、侧栏重复采集卡、假环境选择器、时钟等非必要设计（详见 [docs/UPGRADE9.md](docs/UPGRADE9.md)）。*

![v1.9 故障分析：中文候选名 + 中文理由优先 + 同时间窗关联故障 + 修复动作时间线](docs/images/ui-v1.9/incidents.png)

*故障分析：中文候选名（如 “Nginx 监听端口变更”）为主、raw rule id 降为小号可追溯标签；每条理由先读中文解释、第二行才是 rule_id/事件引用；反证/缺证/恢复动作（中文标签+真实命令）完整保留。v1.9 新增“同时间窗的其他故障（可能同一根因）”并让 0 候选故障不再显示伪 0/100（见 [zero-candidate.png](docs/images/ui-v1.9/zero-candidate.png)）。*

![v1.8 时间线全库搜索](docs/images/ui-v1.8/timeline-search.png)

*时间线：全库搜索（服务端 q）、来源 chips、类型/顺序/条数、展开 payload、导出 JSON；左侧只有 5 个中文导航 + 采集状态 + 一行上手指引。*

| 深色模式（中性 slate） | 移动端 390px（无横向溢出） |
|---|---|
| ![v1.8 深色总览](docs/images/ui-v1.8/overview-dark.png) | ![v1.8 移动端](docs/images/ui-v1.8/overview-mobile.png) |

> 全部为真实 VM + Windows Playwright Chromium 实拍（Inter / JetBrains Mono 自托管，console 0 error）；总览/时间线/快照/回放截图在 docs/images/ui-v1.8/，v1.9 真机关联故障与零候选证据在 docs/images/ui-v1.9/ 与 artifacts/screenshots/ui-v1.9-*.png。E2E Chromium + Firefox 各 **67 项**（全五视图无障碍/对比度扫描 + 中文候选 + 关联故障 + 动作时间线回归）通过。设计史：[UPGRADE8](docs/UPGRADE8.md)（v1.7 视觉重做）→ [UPGRADE9](docs/UPGRADE9.md)（v1.8 反过度设计）→ [UPGRADE10](docs/UPGRADE10.md)（v1.9 证据可信度/可用性/测试深度）。

**当前完成状态（以 2026-12-23 实测为准）**

| 里程碑 | 状态 | 说明 |
|---|---|---|
| M0 环境/独立服务 | ✅ 已在 VM 实测 | Ubuntu 24.04.5、6.8.0-163、2 vCPU/7.7 GiB/19G；独立 lt-nginx/lt-backend/collector/web/可选 BPF 全部 systemd 化并 active |
| M1 最小 CLI 演示 | ✅ | S02/S03、差异、端口、探测、恢复均已真实通过 |
| M2 Audit/版本/日志/持久化 | ✅ | 内容+元数据双轨快照、Audit 记录归并、Nginx error.log/journal 游标、SQLite WAL 幂等；S10–S12 通过 |
| M3 关联/故障生命周期/恢复保护 | ✅ | S01–S16（v1.2.0 新增 S15 nginx_stopped / S16 static_content_changed）均有自动断言；R3 正式 48 runs 见 docs/EXPERIMENTS.md 第 11 节与 artifacts/runs.csv |
| M4 Web/CLI/证据导出 | ✅ | 只读本地 Web（时间线/快照差异/故障详情/回放）、CLI、artifacts 证据包、导出脚本 |
| M5 eBPF 增强 | ✅ 已实测 | C+libbpf 自编程序跟踪 sys_enter_bind/sys_exit_bind，按 lt-nginx cgroup 过滤；S03 捕获成功 bind，S05 捕获 5 次 ret=-98 EADDRINUSE；不改变评分排序，提升证据完整性 |
| M6 复现/文档/报告/交付 | 🟡 | README/设计/实验/演示/参考/报告草稿已产出；**正式提交模板、当前学期通知与截止需向老师确认**（见文末「重要待确认」） |

> **v1.9.0 证据可信度与测试深度（2026-12-24 08:00 后）**：回到真实 VM 数据：一次端口改动后 VM 上有 4 条故障（2 条带 listen_port_changed 100，2 条 0 候选瞬态）。v1.9 ① 故障详情新增 **“同时间窗的其他故障（可能同一根因）”**（±15s 内其他故障，一键打开并同步 hash/列表），不再让 4 条故障看起来彼此无关；② **零候选不再伪装成“0/100 候选”**：显示“未生成达到门槛的候选（证据不足，不等于系统正常）”，解释两类常见原因并引导回放核对；③ E2E 新增 **全五视图逐可见文本 WCAG AA 对比度 + 控件可访问名/表单 label 扫描**（539 控件），第一遍抓到并修复 3 个真对比度问题（KPI 彩色●文字→CSS 圆点；状态 banner ✓ 白字亮绿底 2.62:1→深色底；回放当前行 faint 时间戳 4.39→muted），现五视图 0 违规；④ 离线测试 **91→114**（+timeutil 8、journal tail 5、state generation/ports 10），覆盖率 **48→52%**（4,949/2,399；journal 100%、timeutil 100%、state 98%），门禁 **47→50** 并补齐 Makefile 里缺失的 --fail-under；⑤ E2E **60→67** × Chromium/Firefox（+关联展示/+关联点击跳转/+5 视图 a11y 扫描）；⑥ 修正 CI 过时文案（mypy 早零豁免却仍写 gradual/exempt、E2E 57 项）；真 VM 截图 2 张 ui-v1.9；docs/UPGRADE10.md 记录“为什么做这些而不是继续换皮”与未做的边界（未合并 incident/未改规则、未做真实新生研究）。
>
> **v1.8.0 反过度设计 + 新生可用性收敛（2026-12-23 23:45 后）**：先问“一个新生/值班人真的会每天用它吗？”——**删除 v1.7 为“大厂感”加的 Command Palette（整块 HTML/CSS/130 行 JS/4 项 E2E）**，删除假 Workspace 控件、全站英文 eyebrow、侧栏重复采集卡/计数、重复 modePill、顶栏跳秒时钟、面包屑品牌重复、Hero kicker/光晕、侧栏键盘提示；总览顺序改为 **故障态势 + 最近动态优先**（首屏 y≈335，不再在折叠线下）；候选改中文主标题（Nginx 监听端口变更/后端进程停止…）并保留 raw id 小字；理由行改为中文解释优先、rule/event 降为第二行 meta；Audit 身份、快照角色、动作时间线补中文解释；侧栏加入一行真正上手提示（sudo make scenario CASE=S03）；刷新按钮不再占唯一主 CTA；非 SVG 可见字体与 AA 对比度保持；**代码 −15.6KB**（HTML −15.8%、CSS −11.1%、JS −7.1%）；E2E **60 项 × Chromium/Firefox** 全过（新增收敛/中文/动作回归断言）；真 VM 上额外抓到并修复 **动作时间线 [object HTMLElement] 显示 bug**（E2E fixture 未覆盖）；新截图 docs/images/ui-v1.8/；完整 KEEP/REMOVE 决策见 [docs/UPGRADE9.md](docs/UPGRADE9.md)。后端 API/规则/场景未变。
>
> **v1.7.0 UI 全面重设计：现代企业控制台（2026-12-23 23:00 后；部分装饰在 v1.8 被移除）**：对全部可感知界面——布局/结构/色彩/字体/组件/交互——做系统级重做，取代 v1.4“暖色编辑台×深林侧栏”。新体系：240px 近黑侧栏 + #f5f6f8 冷中性画布 + 纯白卡片/1px 细边/极轻阴影；**自托管 Inter Variable（48KB）+ JetBrains Mono Variable（40KB）**（SIL OFL，含许可证、@font-face/preload、静态 allowlist/wheel 断言），标题不再用衬线，数字全部 tabular-nums；**靛蓝 #4f46e5 唯一强调色**，语义色仅小面积（图标块/pill/点），移除整卡渐变/纸纹/编号 eyebrow/多色左条；重做 Hero（单句）、KPI、probe tiles、配置/采集卡、**区域+折线 SVG 活动图**（替代 60 柱）、行式故障/动态列表、时间线/快照/故障/回放/暗色主题；新增过 **Command Palette（v1.8 判定为过度设计已整体移除）** 与侧栏故障 badge；非 SVG 可见 <10px 文本 overview 78→12、timeline 626→1、incidents 69→9；当时 E2E 61 项×Chromium/Firefox 全过（a11y/对比度 0 违规；v1.8 为 60 项）；真实 VM 12 张新截图；docs/UPGRADE8.md 完整设计系统与旧版复盘。后端规则/API/场景未变（R3 48 runs/873 断言仍最新）。
>
> **v1.6.0 更深一层：类型零豁免、R3 回放门禁、双浏览器 E2E、Release 自动化（2026-12-23 22:20 后）**：① **mypy 全包零豁免**：v1.5 剩余的 lab/scenarios.py 104 项全部修复（ScenarioContext 非 Optional 包装、wait_* 返回类型、局部注解、restore 签名收紧等），删除 ignore_errors override → mypy **31 文件 Success**；仍非 strict，明确写在 TYPECHECK。② **R3 记录回放门禁进 CI**：scripts/verify_runs.py 把 48 个 R3 run 的真实 events.jsonl（45 live + 3 个 S12 fixture）重放进同一规则引擎、两次重放确定性、比对 actual.json 的 33 个候选/分数/分类结论 → **48/48 复现 0 失败**（artifacts/quality/replay_runs_r3.txt）。③ 单测 **79→91**（+tests/test_replay_engine 5、test_cli_commands 7），覆盖率 **45%→48%**（4,949 stmts；replay 100%、CLI 68%、engine 92%），gate 44→**47%**。④ **E2E 双浏览器 + 无障碍**：Chromium 与 Firefox 各 **57/57**（+6 项 a11y/对比度），调深 muted/faint 使 WCAG AA 对比度通过、加 sr-only h1；CI ui-e2e 同时装 Chromium+Firefox 实跑。⑤ **Release workflow**：tag v* 触发 build wheel/sdist + export.sh + sha256sum + gh release create（自动生成 notes/上传资产），v1.6.0 首次验证。⑥ 修复 E2E 正则 raw string SyntaxWarning；docs/UPGRADE7.md 记录路线图（P0 仍是 live-VM CI 与 scenarios 拆分；类型/覆盖率/发布自动化已推进）。规则/场景未改，R3 48 runs/873 断言仍最新规则验收记录。
>
> **v1.5.0 工程深度升级（2026-12-23 21:50 后）**：把“v1.4 还没进 CI 的验证”补齐——**Playwright Chromium 真浏览器 E2E 进入 GitHub Actions**（新 job ui-e2e；scripts/ui_e2e.py 用真实 VM reboot 快照 DB 作 fixture，51 项断言：五视图/全库搜索/深链/修订/JSON下载/回放368条/主题/390px，console 0 error）；**服务端全库事件搜索 /api/events?q=**（payload/kind/source/service/source_id/event_id，字面 instr + 120字符上限 + q响应字段；UI 320ms 防抖，audit 命中 10 条历史事件，替换原“仅过滤已加载120条”）；**hash 深链路由**（#/snapshots/id、#/incidents/id、#/replay/id，pushState/popstate 后退有效）与**时间线导出 JSON**；修复 E2E 抓到的搜索请求竞态与回放初始滚动；**打包门禁**（build sdist+wheel、断言 static 进 wheel、安装后 CLI version）；**mypy 渐进门禁**（初始 145→修复核心 41 项；mypy 31 文件 Success；lab/scenarios 104 项显式豁免并在 docs/TYPECHECK.md 追踪）；**coverage gate ≥44%**（实测 45%/4,931 stmts，78→79 单测）；**社区健康**（CODE_OF_CONDUCT、issue/PR 模板、Dependabot）；**docs/TESTING.md、docs/TYPECHECK.md、docs/UPGRADE6.md** 四层验证与 P0/P1/P2 路线图。规则/场景/验收未变（R3 48 runs/873 断言仍最新）。详见 [docs/UPGRADE6.md](docs/UPGRADE6.md)。
>
> **v1.4.0 UI/UX 全面重构（2026-12-23 21:20 后）**：界面整体重设计为「暖色编辑台 × 深林侧栏」——252px 持久导航 + 深/浅双主题（CSS 变量，localStorage）、Hero 状态叙事 + 4 KPI + 12 栏总览卡片（四路探测/配置双版本/采集健康/**真实 60 分钟系统脉搏 SVG**/故障态势/最新 7 条动态）；新增**证据修订历史 r1/r2**、**重启后未确认关闭**显式提示、**回放逐步播放/滑杆/焦点 payload**（并修复旧回放 200 条截断，entry 368 条完整回放）、时间线来源 chips/类型/顺序/搜索/展开 payload、故障 JSON 下载、主题与快捷键(1–5/P/R/T/空格/方向键)、skip-link/focus-visible/reduced-motion；修复 refresh DOM 重绘导致点击被 detach（故障列表签名稳定 + 时间线增量 prepend + 悬停/展开/搜索暂缓）、移动端侧栏 490px 溢出、脉搏图桶单位、revision “最新” 标记、CSS 类名冲突等真实缺陷。单测 72→**78**（+tests/test_web_ui 5 + overview version 1；VM root 78 OK），ruff clean，覆盖率 44%（核心不变）；规则/场景/正式验收未变（R3 48 runs/873 断言仍最新）。新截图 11 张 docs/images/ui-v1.4/；详见 [docs/UPGRADE5.md](docs/UPGRADE5.md)。
>
> **v1.3.0 工程化加固（2026-12-23 20:40 后）**：补齐 GitHub 开源工程质量——GitHub Actions CI（ruff / 语法 / 72 离线测试 / 覆盖率 / 仓库完整性 + eBPF 对象编译）、MIT LICENSE、CONTRIBUTING、SECURITY、CHANGELOG、pyproject.toml、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md；新增安全保留策略 linuxtrace prune --older-than-days N --dry-run/--confirm/--vacuum（只删未被 incident 证据引用的旧 probe 事件，先备份、FK/显式保护、幂等）；Web 增 Permissions-Policy/CORP/OPTIONS/URI 长度限制并加 4 项安全契约测试；单测 65→**72**（VM root 72 OK；WSL 70 pass + 2 root/bpf skips）；规则/场景未变，**R3 正式验收 48 runs / 873 断言（commit a3f1500）仍为最新验收记录**。详见 [docs/UPGRADE4.md](docs/UPGRADE4.md)。
>
> **v1.2.0 第三轮深度优化（2026-12-23 20:00 后，rule_version v2）**：新增两个真实故障候选与场景——**S15 lt-nginx 服务停止 → nginx_stopped 100**、**S16 静态页正文被篡改 → static_content_changed 100**（guarded static restore 恢复内容后 resolved）；static-only 变更不再误报缺 bpf；collector 检测 boot_id 变化把旧 boot 的 open incident 标为 resolved_by=boot_changed/unconfirmed 并发 collector.boot_changed（整机 reboot 实测见 UPGRADE3）；eBPF loader 增加心跳文件，bpf 健康不再把“文件还在但 loader 已死”当健康（实测 stop→healthy false→start→true）；cleanup_default 可在异常中止后重启 nginx/bpf 并恢复被篡改静态内容；单测 57→65；S01–S16×3 R3 验收 48 run 见 EXPERIMENTS 第 11 节。详见 [docs/UPGRADE3.md](docs/UPGRADE3.md)。
>
> **v1.1.0 第二轮深度优化（2026-12-23 17:00 后）**：修复 CLI 故障详情 KeyError/JSON、健康与 metrics 分桶语义；新增 900s 有界实时分析窗口（29,513 事件长库同库 A/B：每轮分析 ~0.33–0.40s→~0.04–0.05s，RSS 108→41MiB）；恢复扩展 role=static（S08 cleanup 走真实 guarded restore）；eBPF loader 自动跟随 cgroup 重建并加 ABI 静态断言；基准 v2 keep-alive（off 3.4k→5.4k rps，但客户端错误率仍 ~0.04–0.05%，不宣称精确开销）；单测 46→57。详见 [docs/UPGRADE2.md](docs/UPGRADE2.md)（问题证据、改动、A/B 与限制）与 PROGRESS。
>
> 详细真实过程与失败记录：[docs/PROGRESS.md](docs/PROGRESS.md)，开发纪律：[AGENTS.md](AGENTS.md)。

## 1. 一键开始（实验 VM 内）

前提：仓库位于 /home/lh034/LinuxTrace（/opt/linuxtrace 指向它）；lh034 可用 sudo。

~~~bash
cd /home/lh034/LinuxTrace
sudo make setup                         # 建用户/目录/venv/配置/Audit 规则/systemd，构建 eBPF，重置基线并启动全部服务
make doctor                             # 只读自检：必需/可选/服务/端口/BTF/审计规则
make smoke                              # 服务、HTTP 契约、API、CLI 冒烟
make status                             # 人类可读总览
make scenario CASE=S03                  # 真实场景（会先在独立运行态重置后执行）
sudo make acceptance REPEAT=3           # 正式 S01–S16 × 3（48 runs），写 artifacts/runs.csv（约 7–9 分钟）
make bpf-test                           # 从实测 artifacts 提取 eBPF 证据摘要
make profile-live                       # 当前 DB 全量 vs 900s 回看分析延迟/RSS（scripts/profile_live.py）
make benchmark                          # 采集开销/吞吐基准（默认 keep-alive；--no-keepalive 复现 v1；见 EXPERIMENTS）
make export                             # 脱敏交付/回放包到 artifacts/exports/
~~~

- **Web 只读查看（仅本机监听）**：在 Windows/WSL 做 SSH 本地转发，然后浏览器打开 http://127.0.0.1:18765 ：

  ~~~powershell
  ssh -N -L 18765:127.0.0.1:18765 lh034@192.168.41.159
  ~~~

  页面包含：总览卡片（业务/依赖探测、磁盘 vs 运行版本、采集健康、未关闭故障）、事件时间线（原始 payload 可展开）、配置版本与差异（含 Audit 操作身份）、故障分析（候选/分值/证据/反证/缺失）、只读回放。
- **独立 Nginx 实例**（非发行版默认实例）：/usr/sbin/nginx -c /etc/linuxtrace-lab/nginx.conf -p /run/linuxtrace-lab/nginx/，systemd 单元 lt-nginx.service；**不要**用 systemctl reload nginx 或裸 nginx -s reload。
- 端口：固定入口 127.0.0.1:18080，备选/新入口 127.0.0.1:18081，后端直连 127.0.0.1:19090，Web 127.0.0.1:18765。当前实测主机：2 vCPU / 7894 MiB / 根分区 19G（余约 10G）/ 时区 UTC（界面按 Asia/Shanghai 显示）。

## 2. 系统架构

~~~text
 inotify (父目录)                       Audit (auditd key=linuxtrace_lab)
        │                                          │
        ▼                                          ▼
 稳定快照/对象库 (SHA-256 + uid/gid/mode)   多记录归并(auid/euid/pid/paths)
        │                                          │
        ├─────────── 事件标准化/去重/稳定ID/SQLite WAL ──────────┐
        │                                          │              │
 服务/进程代际 (systemd + /proc)  端口 (ss)   HTTP 探针(entry/static/candidate/backend)   Nginx error.log/journal   eBPF bind(可选)
        │                                          │              │
        └──────────────────────┬───────────────────┘              │
                               ▼                                  ▼
                    规则关联引擎 (纯函数, 可回放)  ──► incidents/candidates/evidence (版本化修订)
                               │
                     ┌─────────┴──────────┐
                     ▼                    ▼
              只读 Web UI/API       CLI: status/events/incidents/replay/restore/action
                                           │
                                 Nginx -t 候选校验 → 备份 → 原子替换 → 重载 → 新 worker 代际验证 → 失败回滚
~~~

**四个维度严格分开：** 磁盘配置版本（快照）｜配置发布（check/reload/restore 动作）｜运行侧生效证据（新 worker 代际/端口迁移/权限立即生效）｜业务结果（HTTP 探针连续失败/恢复）。详见 [docs/DESIGN.md](docs/DESIGN.md)。

## 3. 场景矩阵（实测）

S01–S16 全部实现并在真实 VM 上运行；每个场景 setup → baseline → action → observe → assert → cleanup，默认每次 run 前重置运行态 DB（独立状态），证据归档到 artifacts/runs/<run_id>/。

| ID | 场景 | 期望要点 |
|---|---|---|
| S01 | 仅保存相同内容 | 不生成重复内容版本、不报故障 |
| S02 | 改 listen 未重载 | 新磁盘版本 config-0002；运行仍 18080；modified_unapplied；无故障 |
| S03 | 成功切换 18080→18081 | 旧入口失败、新入口 200；listen_port_changed 100 强候选；恢复后 resolved |
| S04 | 语法错误后检查 | nginx -t 失败被拦截；旧服务健康；发布域 invalid_configuration；无业务故障 |
| S05 | 备用端口被占后重载 | 5 次 bind EADDRINUSE（日志+eBPF）；旧服务继续；publish_failed 单列；无业务故障 |
| S06 | 上游改到未监听端口 | 入口 502、后端直连健康、日志 upstream connect failed；upstream_changed 100 |
| S07 | 仅停止后端 | 代理 502 + 直连拒绝；backend_stopped 100；无配置变更；不归咎配置 |
| S08 | 移除静态页读权限 | 仅 static 失败（403），入口仍健康；权限快照变化+拒绝日志；static_permission_changed 100 |
| S09 | 无关备注 + 停后端 | 最近注释修改只 30 分/证据不足，backend_stopped 100 居首 |
| S10 | rename 替换/删除/重建 | 记录 present→deleted→present；重建后继续监控；无故障 |
| S11 | 采集中断期间修改 | 心跳缺口事件；对账快照 gap=true，发生时刻未知；Audit 保留真实写入时间；无虚构时间 |
| S12 | 回放缺 Audit | 删除真实 S03 事件的 audit 来源后回放：排序不变、missing_sources=[audit,bpf]、操作者未知 |
| S13 | 正常恢复 + 再尝试无效版本 | 正常恢复 applied+验证；无效快照候选 nginx -t 失败被拦截、原环境不变 |
| S14 | 单次抖动 vs 连续失败 | 1 次失败探针不报故障；持续失败只开 1 条；恢复三次后 resolved |
| S15 | 仅停止 lt-nginx 服务本身（v1.2） | active→inactive、18080 closed、entry/static 同时失败而 backend 直连健康；两者 nginx_stopped 100 strong；重启后 resolved |
| S16 | 静态页正文被篡改（权限不变、无重载）（v1.2） | static.changed content_changed；static HTTP 200 但 body_mismatch；entry 仍健康；static_content_changed 100；guarded static restore 恢复内容后 resolved；missing_sources 不含 bpf |

**状态/结果**：R3 正式 S01–S16 × 3 = 48 runs；最终结果见 docs/EXPERIMENTS.md 第 11 节与 artifacts/runs.csv（该 CSV 为唯一最终口径）。历史 R1/R2 的 42 runs（v1 规则）保留于 dev-runs/。

**实测重要发现（比原计划更细）：** Nginx SIGHUP 后若新监听端口 bind() 失败，master 会按约 500ms 间隔重试 5 次（约 2.5s，error.log 有 try again to bind() after 500ms / 最终 still could not bind()）。若占位进程在重试窗口内释放，Nginx 仍可能完成迁移；S05 测试因此让占位保持超过重试窗口再释放，并验证旧 worker 代际/旧入口全程健康。eBPF 实测也捕获到同一次重载的 5 次 ret=-98。

## 4. 常用命令

~~~bash
# CLI（缺省读取 /etc/linuxtrace/config.json；也可 --config 或用 LINUXTRACE_CONFIG）
./.venv/bin/linuxtrace status
./.venv/bin/linuxtrace events --limit 30
./.venv/bin/linuxtrace incidents                 # 列表
./.venv/bin/linuxtrace incidents <incident_id>   # 候选/证据/反证/缺失
./.venv/bin/linuxtrace replay --input tests/fixtures/port-change-no-audit.jsonl [--json]
./.venv/bin/linuxtrace restore --snapshot config-0001 --dry-run
sudo ./.venv/bin/linuxtrace restore --snapshot config-0001 --confirm   # 恢复仅 CLI；--dry-run 预览必先看
sudo ./.venv/bin/linuxtrace action check
sudo ./.venv/bin/linuxtrace action reload
./.venv/bin/linuxtrace doctor
./.venv/bin/linuxtrace collector run --once        # 调试用单周期
./.venv/bin/linuxtrace web                         # 前台只读 Web（生产用 systemd）
~~~

### 目录

~~~text
src/linuxtrace/        config, storage, snapshots, nginx_semantics, actions, restore, overview, replay, cli
  collectors/          inotify, audit, nginx error tail, journal, probes, service state/ports, bpf tail, collector main
  correlation/engine.py  纯函数关联引擎（业务/发布候选、评分、反证、修订）
  lab/                 backend, port_holder, nginx_config, scenarios（S01–S16 验收框架）
  web/                 stdlib 只读 API + 原生 JS/CSS 前端（无 CDN）
configs/               config.json, nginx 基线渲染, audit rules, systemd units
deploy/                setup.sh / uninstall.sh / lab_up.sh / lab_down.sh
bpf/                   bind_trace.bpf.c, bind_trace.c（loader）, Makefile
tests/                 114 个离线 unittest + 真实 S03 导出回放 fixtures（v1.9.0；WSL 112 pass + 2 root/bpf skips，VM root 全过）
scripts/               doctor, smoke, bpf_test, benchmark, report, export
docs/                  设计、实验、进度、工作纪律、演示、参考、工作量
artifacts/runs/<run_id>/  environment/commands/events/expected/actual/assertions/metrics/probes + DB备份
artifacts/screenshots/  真实界面截图（见 docs/WORKLOAD.md）
artifacts/bench/       基准 CSV/摘要
artifacts/exports/     脱敏交付包（make export）
~~~

## 5. 关键设计摘要

- **稳定事件 ID 与幂等：** UNIQUE(boot_id, source, source_id)；游标与事件同事务；重复读取不制造重复事件；结果确定可回放。
- **内容+元数据双轨快照：** SHA-256 内容对象 + uid/gid/mode/state；同内容重写不产生版本，chmod 仅元数据变化也成版。
- **配置语义有限解析：** 只解析受控单文件直接的 listen 与 proxy_pass；不展开 include/变量，遇不支持结构仅展示原始 diff，明确不声称完整解析。
- **业务故障：** 监控目标 entry（/health）与 static（/static/check.txt）；连续失败 ≥2 打开，连续成功 ≥3 恢复；单次抖动不触发；同目标持续失败合并为一条。
- **发布失败（域 publish）单独处理：** nginx -t 非零 → config_check_failed；重载被绑定/应用阻塞 → publish_failed；与业务故障分开，S05 旧业务继续健康。
- **证据计分（排序权重非概率）：** service_match +20、field_match +25、activation +20、independent_evidence +25、time_proximity +10；≥75 且有运行证据 = strong；50–74 待核实；缺运行证据不得强候选；明确反证/限定单独展示；并列保留规则稳定顺序。
- **恢复保护：** 白名单精确路径的 config 与 static 两个角色；校验目标对象 sha、UTF-8、大小；拒绝符号链接/越界；当前磁盘必须匹配最新快照或显式期望 sha（并发保护）。config：候选先写同目录临时文件并 nginx -t → 备份 → 原子替换 → reload → 新 worker 代际验证 → 失败回滚再验证；static：无需 nginx -t/reload，备份内容+meta → 原子替换 → 校验 sha/mode/uid/gid → 失败回滚；每次尝试写 action.restore，二次失败保留现场。
- **Web 只读/非 root：** lt-web 普通用户运行，仅 127.0.0.1 监听；无命令/恢复接口；CSP、无外部资源、全部动态文本用 textContent；只读 SQLite 连接。
- **eBPF（可选、独立单元）：** tracepoint 上下文按本机 tracefs 实测 ABI；进入按线程 tid 存 sockaddr，退出按 tid 关联并清理；只记录 cgroup_filter 中 lt-nginx cgroup 的 bind；ringbuf 上报；loader 把 CLOCK_MONOTONIC 转为实时纳秒；报告 lost_events。无特权的普通运行不受影响。

更多规则、状态机、表结构、边界见 [docs/DESIGN.md](docs/DESIGN.md)。

## 6. 实验与证据

- 场景设计、原始指标、失败样本与统计口径：[docs/EXPERIMENTS.md](docs/EXPERIMENTS.md)；第二轮（v1.1.0）：[docs/UPGRADE2.md](docs/UPGRADE2.md)；第三轮（v1.2.0，rule v2）：[docs/UPGRADE3.md](docs/UPGRADE3.md)
- 每个 run 的原始证据：artifacts/runs/<run_id>/（environment.json, commands.log, events.jsonl, expected.json, actual.json, assertions.json, metrics.csv, probes.csv, db.sqlite3, restore-backups/）。
- 汇总表：artifacts/runs.csv；另有 artifacts/bench/、artifacts/bpf/、artifacts/screenshots/。
- 工作量证据（功能→文件→测试→结果）：[docs/WORKLOAD.md](docs/WORKLOAD.md)。
- 五分钟课堂讲解词：[docs/DEMO.md](docs/DEMO.md)。

## 报告草稿与交付包

- 实验报告草稿（**未套官方模板**，**30 页** PDF 恰在 ≤30 上限，含第二至八轮升级、工程化与 UI 重构章节；套用官方模板前请以模板分页复核，若超页可删附录/精简截图）：[report/LinuxTrace_实验报告_草稿.pdf](report/LinuxTrace_实验报告_草稿.pdf)、[.docx](report/LinuxTrace_实验报告_草稿.docx)、[.md](report/LinuxTrace_实验报告_草稿.md)。正式提交前请套用老师提供的 学生实验报告格式 - 期末大作业.doc，核对当前通知/命名/页码/参考清单/AI 与开源披露。
- 脱敏交付/回放包：artifacts/exports/LinuxTrace_submission_<时间戳>.zip / .tar.gz（含 1.实验报告、2.参考资料(MHTML)、3.项目文件、4.其他(42 个正式 run 的 events/assertions/DB 备份/截图/bench 等)）。原始 项目开发计划书（含明文凭据）**不进入**导出包。
- 交付前清单见 docs/WORKLOAD.md 第 5 节与根目录研判报告；正式通知仍需向老师/学委确认。

## Quality gates

~~~bash
pip install -e ".[dev]"          # ruff + mypy + coverage + build + playwright
python -m playwright install chromium   # once, for make e2e
make lint                        # ruff E/F/I baseline, clean
make typecheck                   # mypy (core modules; see docs/TYPECHECK.md)
make syntax                      # compileall, bash -n, node --check
make test                        # 114 offline unit + contract tests
make e2e                         # Playwright Chromium against committed VM DB fixture (67 checks incl. all-view a11y/contrast + related incidents); LT_E2E_BROWSER=firefox for cross-browser
make coverage                    # actual coverage + gate >=50% (see docs/COVERAGE.md; current 52%)
make repo-check                  # metadata/JSON/links/formal-run integrity/no credential literals
make check                       # lint + typecheck + syntax + tests + repo-check + R3 replay-check
~~~

GitHub Actions (ubuntu-24.04) runs **three jobs** on every push/PR:
1. **offline-checks** — ruff, mypy (zero module exemptions), compileall/bash/node syntax, 114 tests + coverage gate 50%, R3 recorded-replay gate (48 runs / 33 candidate pairs), repo integrity, wheel/sdist build + assert static assets/fonts in wheel + installed CLI version; uploads coverage.xml and dist artifacts.
2. **ui-e2e** — installs Playwright Chromium + Firefox + CJK fonts, runs scripts/ui_e2e.py
   twice (67 checks each incl. all-view accessibility/contrast sweeps, Chinese candidate labels, related incidents and action-timeline text) against the real committed VM
   snapshot fixture (artifacts/upgrade3/reboot_after.sqlite3), uploads screenshots + reports.
3. **bpf-object-build** — clang compiles bind_trace.bpf.o with libbpf headers
   (compile-only; full libbpf/ringbuf execution is verified on the VM).

Tag **v*** additionally triggers **.github/workflows/release.yml**: checks tag == package
version, builds wheel/sdist, runs scripts/export.sh, computes SHA256SUMS and publishes a
GitHub Release with all assets via gh.

Test layers / what each proves / limits: [docs/TESTING.md](docs/TESTING.md).
Live VM acceptance (S01–S16×3) still requires the lab VM; it is not run in
GitHub Actions (P0 roadmap in docs/UPGRADE6.md §5).

## 7b. 运维、保留策略与 API

- **v1.9 证据可信度 + 测试深度**：[docs/UPGRADE10.md](docs/UPGRADE10.md)；v1.9 真机截图：[docs/images/ui-v1.9/](docs/images/ui-v1.9/)；
- **v1.8 反过度设计研判 + 新生可用性**：[docs/UPGRADE9.md](docs/UPGRADE9.md)；新截图：[docs/images/ui-v1.8/](docs/images/ui-v1.8/)；
- v1.7 UI 全面重设计（历史）：[docs/UPGRADE8.md](docs/UPGRADE8.md)；v1.7 截图：[docs/images/ui-v1.7/](docs/images/ui-v1.7/)；
- v1.6 深度迭代与类型/回放/双浏览器/Release 记录：[docs/UPGRADE7.md](docs/UPGRADE7.md)；工程研判与 v1.5 升级：[docs/UPGRADE6.md](docs/UPGRADE6.md)；测试策略：[docs/TESTING.md](docs/TESTING.md)；类型检查：[docs/TYPECHECK.md](docs/TYPECHECK.md)；UI/UX 重构与设计复盘：[docs/UPGRADE5.md](docs/UPGRADE5.md)；新截图：[docs/images/ui-v1.4/](docs/images/ui-v1.4/)。
- HTTP API 参考：[docs/API.md](docs/API.md)（只读 GET/HEAD、端点、参数、错误码、游标）。
- 运维手册：[docs/OPERATIONS.md](docs/OPERATIONS.md)（服务、备份、probe 历史保留/清理 linuxtrace prune、恢复、重启语义、故障排查）。
- 安全策略：[SECURITY.md](SECURITY.md)；贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)；行为准则：[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)；变更记录：[CHANGELOG.md](CHANGELOG.md)；离线测试覆盖率：[docs/COVERAGE.md](docs/COVERAGE.md)。
- 保留清理示例：先 sudo make prune-dryrun 预览，再 sudo ./.venv/bin/linuxtrace prune --older-than-days 7 --confirm --vacuum；默认只清旧 probe，incident 证据/候选/快照/动作/审计/BPF 事件均保留并先写 SQLite 备份。

## 7. 限制与诚实声明

- **作业通知/模板未确认：** 文件夹里的是 25-26-1 往届 PDF（截止 2026-01-14）；本报告/文档不把它当 24 级正式要求。当前正式通知、学生实验报告格式 - 期末大作业.doc 模板、当前截止日期、班级打包命名、AI 辅助/开源政策仍需向老师/学委确认后才能最终提交。见 [docs/REFERENCES.md](docs/REFERENCES.md) 与根目录研判报告。
- **单机、单实例、单后端、单静态页**；不支持任意 Nginx 语法树、include/变量展开、多租户、跨机同步、全系统自动恢复。
- eBPF 仅 x86_64、需 BTF/tracefs/root；验证环境为 6.8.0-163-generic。未在所有发行版/内核验证。
- 当前结果来自一台 2 vCPU 的 VMware Ubuntu 24.04.5 实验 VM；基准 v1（新连接）与 v2（keep-alive）均为缩短口径（3s+12s×3×3）且与生成器同机竞争；v2 客户端错误仍约 0.04–0.05%，不宣称零错误或精确采集开销；不预设漂亮数字，详见 EXPERIMENTS/UPGRADE2。
- 实时分析默认 900s lookback（`analysis.live_lookback_seconds`）；仍 open 的旧 incident 会被拉回窗口，旧已解决 incident 的迟到证据不再修订（离线 replay 可全量）。恢复仅 config+static 两角色；后端/其他文件仍由受控场景脚本处理。
- Audit/日志/时间语义在文档中区分了事件发生时间、采集时间、检测时间；S11 对账发现的时间不假装等于真实修改时间。
- 本项目由 AI 编程助手按用户授权与计划书辅助开发；真实环境操作/运行/验证均来自该实验 VM，详细过程见 PROGRESS；提交前请确认课程对 AI 辅助的规则并如实披露。
- **凭据：** 原始计划书含明文 VM 口令；该口令未写入仓库/脚本/文档/导出。提交前请删除原计划书中的凭据，见研判报告。

## 8. 清理/卸载

~~~bash
sudo make lab-down                # 停服务，保留 DB/证据/日志
sudo bash deploy/uninstall.sh     # 移除单元/audit 规则/项目文件（默认保留 /var/lib/linuxtrace）
LT_PURGE_STATE=1 sudo bash deploy/uninstall.sh   # 连状态目录一起删
~~~

deploy/uninstall.sh 只删除本项目单元、我们添加的 audit key 规则、项目路径；不删除仓库、artifacts，不影响系统无关审计策略。卸载后可重新 sudo make setup 复现。
