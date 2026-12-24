# 《Linux 管理与应用》期末大作业实验报告（草稿）

**基于 Linux Audit 与状态快照的配置变更追踪及故障关联分析系统 —— LinuxTrace 设计与实现**

| 项目 | 内容 |
|---|---|
| 学校/学院 | 福建师范大学（按正式模板核对学院） |
| 专业/班级/姓名/学号 | 2024 级网络空间安全一班 · 刘欢 · 121122024034 |
| 课程 | 《Linux 管理与应用》 |
| 实验环境 | 实验 VM 192.168.41.159：Ubuntu 24.04.5 LTS / Linux 6.8.0-163-generic x86_64 / 2 vCPU / 7894 MiB / 根盘 19G |
| 完成日期 | 2026-12-23 |
| 正式验收（最终 R3，v1.2.0，rule v2） | **S01–S16 × 3：48/48 run 通过，873/873 断言通过，48/48 cleanup ok；commit a3f1500**（artifacts/runs.csv、docs/EXPERIMENTS.md 第11节；R2 42/744、R1 42/741 历史见 docs 与 dev-runs） |
| 升级迭代 | 首轮 v1.0.0（15:11 CST）；第二轮 v1.1.0（17:01–17:35，docs/development/UPGRADE2.md）；第三轮 **v1.2.0 / rule_version v2**（20:02–20:25，docs/development/UPGRADE3.md）：新候选 nginx_stopped/static_content_changed + 真实场景 S15/S16、eBPF 心跳健康、boot_id 变化旧 open 未确认关闭、cleanup 自愈、整机 reboot 实测、65 单测；第四轮 **v1.3.0 工程化发布**（20:40 后）：GitHub 私有仓库 + Actions CI 全绿、MIT/贡献/安全/变更文档、pyproject、ruff 基线与死代码清理、72 单测、实测覆盖率、安全 probe 保留清理 prune、Web 安全头/契约测试、API/运维文档与真截图 README（见第 10.5 节/UPGRADE4）；第五轮 **v1.4.0 UI/UX 全面重构**（21:20 后）：暖色编辑台×深林侧栏五视图、双主题、Hero+KPI+真实 60 分钟脉搏图、故障修订历史/未确认关闭提示、回放逐步播放+游标分页、时间线搜索/增量刷新、JSON 下载、快捷键与无障碍，78 单测 + Playwright 实测（见第 10.6 节/UPGRADE5）；第六轮 **v1.5.0 工程深度升级**（21:50 后）：Playwright 真浏览器 E2E 进 CI（51 断言）、服务端全库事件搜索 q、hash 深链/后退、时间线导出 JSON、wheel/sdist 打包门禁、mypy 渐进门禁（核心 41 项修复/31 文件干净，scenarios 104 项显式豁免）、coverage 门禁 44%（实测 45%）、社区健康文件与四层测试文档，79 单测（见第 10.7 节/UPGRADE6）；第七轮 **v1.6.0**（22:20 后）：mypy **全包零豁免**（scenarios 104 项修复）、**R3 48-run 记录回放门禁进 CI**（48/48 复现、33/33 候选对一致）、单测 91、覆盖率 **48%**（gate 47%）、E2E **Chromium+Firefox 各 57 项**（含无障碍/对比度审计与调色）、**tag 触发 Release workflow**（见第 10.8 节/UPGRADE7）；第八轮 **v1.7.0 UI 全面重设计**：现代企业控制台（240px 近黑侧栏、冷中性灰画布、白卡细边、Indigo 单一强调、Inter + JetBrains Mono 自托管、区域折线活动图、双主题、可读性字号审计）；第九轮 **v1.8.0 反过度设计+新生可用性**：删除 Command Palette/英文 eyebrow/重复侧栏采集卡/时钟等花瓶（代码 −15.6KB）、总览故障优先、中文候选名与理由优先、修复动作时间线 [object HTMLElement]、E2E 60 项×双浏览器（见第 10.9 节/UPGRADE8/UPGRADE9）；第十轮 **v1.9.0 证据可信度+测试深度**：同时间窗关联故障、零候选诚实呈现、全五视图 a11y/对比度扫描 0 违规、测试 91→114、覆盖率 48→52%（gate 50）、E2E 60→67×双浏览器（见第 10.10 节/UPGRADE10） |

> **模板声明：** 本稿为按实验事实整理的完整草稿，**尚未套用** 学生实验报告格式 - 期末大作业.doc（文件夹未提供；25-26-1 往届 PDF 的模板/日期不当作 24 级正式要求）。正式提交前请套用最新模板、核对封面/页码/命名/截止/参考归档/AI 与开源披露。文中所有成绩型数字来自 artifacts 实测，不把计划数当实测。

## 摘要

服务器“昨天正常、今天访问不了”时，信息散落在 Audit（谁动了文件）、inotify（文件变了）、Nginx error.log（连接被拒/权限拒绝）、systemctl（active）、端口（是否切换）等不同来源。LinuxTrace 在独立实验 Nginx 实例上，把「磁盘配置版本 → 发布重载动作 → 运行侧生效证据 → 业务健康结果」严格分层，融合快照/差异、Audit 身份、进程代际、端口、HTTP 契约探针、日志、journald 与可选 eBPF bind 跟踪，用可解释证据评分输出候选原因、反证、缺失证据与修订版本；恢复仅本地 CLI 预览后确认，经候选 nginx -t、备份、原子替换、重载、新 worker 代际验证与失败回滚。系统使用 Python 标准库实现采集/分析/SQLite/只读 Web，配套 16 个可重复真实场景的自动验收框架。

在 Ubuntu 24.04.5、2 vCPU/7894 MiB 实验 VM 上，S01–S16 × 3 次独立运行全部通过（最终 R3：48/48 run、873/873 断言、48/48 cleanup，commit a3f1500，rule v2；R2：42/744；R1：42/741）：S03 切换端口命中 listen_port_changed 100/100；S05 端口占用时业务误报为 0，单列 bind_conflict 发布失败并捕获 5 次 eBPF ret=-98；S09 最近注释改动仅 30 分（证据不足/带反证）被排除；S14 单个失败探针不告警、持续失败只开 1 条并在 3 次连续成功后恢复。eBPF 未改变本组排序分数，但使缺失来源 [bpf] 变空，并给出内核 ret=-98/EADDRINUSE 直接证据。第二轮深度审查修复了 CLI 故障详情 KeyError、健康/指标分桶语义，新增 900s 有界实时分析（长库同库 A/B 约 8–9× 加速、RSS 108→41MiB）、role=static 的受保护恢复、eBPF cgroup 自动跟随，以及 keep-alive 基准 v2（off 3.4k→5.4k rps；客户端错误仍约 0.05%，不宣称精确开销）。第三轮（v1.2.0，rule v2）再补两个诊断盲区：独立 Nginx 停止 → nginx_stopped 100、静态页正文篡改/删除 → static_content_changed 100，并新增真实场景 S15/S16；eBPF loader 以心跳文件让健康状态真实反映 bpf 存活（stop→false→start→true）；collector 检测 boot_id 变化，旧 boot 的 open incident 标 resolved_by=boot_changed/unconfirmed 并发 collector.boot_changed；真实整机 reboot 实测通过（六服务自启、审计规则/历史保留、旧 incident 未确认关闭、bpf cgroup/心跳正常）；单测 65。

**关键词：** Linux Audit；inotify；配置漂移；状态快照；故障关联；eBPF；Nginx；可解释规则；恢复验证

---

## 一、选题说明

### 1.1 对应章节知识与应用领域

本项目属于 Linux 系统管理 + 可观测性与安全运维交叉应用：

- **第 9 章 常用网络服务**：独立 Nginx 反向代理 18080→19090、备选 18081；listen/proxy_pass、worker、平滑重载、错误日志、端口绑定；
- **第 10 章 进程管理与系统监控**：systemd 单元、主/工作进程代际、端口、HTTP 探针与自建监控闭环；
- **Shell/自动化、系统日志与审计、用户与权限**：Makefile/CLI 自动化、Audit/inotify/journald/error.log、auid/euid、mode/uid/gid 权限语义；
- **前沿：** eBPF tracepoint 观测 bind 失败；Linux 可观测性、故障溯源、主机审计方向。

### 1.2 为什么是当下有发展前景的 Linux 应用方向

1. **eBPF 是可观测性与安全的主流技术之一。** 本实验用自编 C+libbpf 程序在 sys_enter_bind/sys_exit_bind 上按 Nginx cgroup 采集，5 次 ret=-98(EADDRINUSE) 直接解释“为什么没切过去”（libbpf 概览、BPF ring buffer 参考 R05/R06）。
2. **配置漂移与故障溯源是运维/安全的长期刚需。** Audit 提供操作主体与系统事件（R04），inotify 事件不带进程/用户需与 Audit 关联（R03），Nginx 重载有“命令成功≠生效”的语义（R01/R02）。把这些分散机制整合为证据链，而非又一个孤立的日志面板，价值明确。
3. **恢复是否真的恢复需要可验证：** 预览→确认→候选校验→备份→原子替换→重载→新 worker 代际→连续 3 次成功；发布失败和业务中断分域。
4. **低依赖、离线可复现：** 后端/分析/Web/测试使用 Python 3.12 标准库 + 原生前端；单台 Ubuntu 24.04 LTS VM（R08）即可完整复现（非 Ubuntu 20.04 的理由：需在 6.8 内核/较新 clang/libbpf 上验证 BTF/tracepoint/cgroup v2 与 Audit；下载见 R08）。

计划书中的 etckeeper/Wazuh/osquery/watchdog/Cockpit 仅作为方案调研参考；自编核心是受控快照、事件标准化、可解释规则+反证/修订、恢复验证与实验框架；开源组件只是运行时依赖（见 docs/UPSTREAM.md）。

### 1.3 实际要回答的问题

只改磁盘不重载（S02）应显示“已修改未生效”而非故障；成功重载（S03）旧入口失败、新入口正常且正文匹配、诊断首位 listen_port_changed；语法错检查（S04）被拦截；端口占用（S05）发布失败单列且旧服务仍健康；上游改错/停后端/静态权限（S06/S07/S08）各归其因；无关备注+停后端（S09）不能把最近改动列主因；采集中断（S11）不编造修改时间；恢复/无效版本（S13）可验证/被拦截；单抖动不告警、持续失败只一条（S14）。

## 二、实验内容

### 2.1 针对的章节知识与应用领域

如 1.1：第 9 章网络服务配置、第 10 章进程管理与系统监控、Shell 自动化、系统日志与审计、用户权限与文件属性、eBPF 新技术探索；属于 Linux 系统可观测性与故障溯源领域。

### 2.2 具体实验内容

1. **独立受控实验服务：** 安装后禁用发行版默认 nginx.service；自建 lt-nginx.service（独立 prefix/pid/log，18080、备选 18081，proxy_pass 19090）、lt-backend.service（Python 返回 linuxtrace-ok）、静态页 check.txt（linuxtrace-static-ok）、只读 Web 127.0.0.1:18765（lt-web 普通用户）、collector 与可选 bpf 服务。
2. **配置快照与差异：** 对 /etc/linuxtrace-lab/nginx.conf 与静态页做 SHA-256 内容 + uid/gid/mode 元数据双轨版本；同内容重写不重复、chmod 也记录；inotify 只作触发、稳定快照为事实；支持 rename 替换/删除/重建，拒绝 symlink/过大/不可读；提供 diff 与 listen/upstream 语义 diff。
3. **Audit 身份：** 仅添加 key=linuxtrace_lab 的两条目录 watch；增量读 audit.log，按 serial 归并 SYSCALL/PATH/CWD/PROCTITLE；提取 auid/euid/uid/pid/exe/comm/syscall/paths；auid 未设置显示未知不猜 root；S12 缺 Audit 回放时操作者未知且其余证据/排序不变。
4. **运行状态采集：** systemd 状态、main PID、worker 代际（/proc start_ticks）；ss 端口及 comm；每秒 4 个新连接 HTTP 探针（entry /health、static /static/check.txt、candidate 18081、backend 19090），校验 200+精确正文；Nginx error.log 以 inode+offset 游标增量解析 bind/permission/upstream 等；journald cursor；心跳/缺口。
5. **可解释关联与故障生命周期：** 业务目标连续失败 2 次打开、连续成功 3 次恢复、单抖动不报、持续失败合并一条；候选由显式字段/依赖/权限触发；按 service/field/activation/independent/time = 20/25/20/25/10 评分并给出反证、缺失、稳定排序与修订快照；publish 域单独处理 check_failed/bind_conflict。
6. **保护式恢复（仅本地 CLI）：** --dry-run 预览；--confirm 经白名单 config/精确路径/对象 sha/UTF-8/大小/非 symlink/并发当前版本，同目录候选 nginx -t，备份、原子替换、重载、新 worker 代际验证；失败回滚并再验证；每次尝试写 action.restore。
7. **eBPF：** 自编 C+libbpf tracepoint 程序，cgroup 过滤、tid 入口/退出关联、ring buffer、端口/地址/fd/ret/errno/success、lost 计数；做正常/冲突/语法错对照并如实评估收益/代价。
8. **16 个真实场景自动验收：** S01 同内容重写；S02 未重载；S03 成功切换；S04 语法错；S05 端口占用；S06 上游错；S07 停后端；S08 静态权限；S09 无关备注+停后端；S10 替换/删除/重建；S11 采集中断对账；S12 缺 Audit 回放；S13 恢复+无效拦截；S14 单抖动 vs 持续失败；S15 lt-nginx 服务停止（v2 新）；S16 静态页正文被篡改（v2 新）。每场景 setup→baseline→action→observe→assert→cleanup。
9. **只读 Web/CLI/证据包：** 总览、时间线、配置差异与 Audit 身份、故障候选/证据/反证/缺失、只读回放；CLI status/events/incidents/replay/restore/action/doctor；Makefile；MHTML 参考归档。

### 2.3 说明属于当下最流行或有发展前景的 Linux 应用

技术栈为当前 Linux 可观测性与安全的主干：eBPF/libbpf+BTF/ring buffer（R05/R06）、Linux Audit（R04）、inotify（R03）、systemd/journald（R07）、Nginx（R01/R02）、Ubuntu 24.04 LTS（R08）；方向契合从“看板监控”走向“证据驱动的配置变更与故障溯源”；自编覆盖内核态到用户态采集、存储、规则、恢复、界面、验收全链路，方法可迁移到生产并可扩展多服务/Prometheus 等。

## 三、实验环境与部署

| 项 | 实测值 |
|---|---|
| 虚拟机 | VMware 192.168.41.159/lh034；2 vCPU；7894 MiB；根 19G（约 7.7G 用/9.9G 余） |
| OS/内核 | Ubuntu 24.04.5 LTS；6.8.0-163-generic x86_64；systemd PID1；系统 UTC，界面 UTC+8 显示 |
| 组件 | nginx 1.24.0；auditd 3.1.2；Python 3.12.3；sqlite3 3.45.1；gcc 13.3.0；clang 18.1.3；libbpf-dev 1.3.0；bpftool v7.4.0 |
| eBPF 能力 | BTF 可读；tracefs 已挂；sys_enter_bind/sys_exit_bind 存在；CONFIG_AUDIT/AUDITSYSCALL/BPF_SYSCALL/BPF_JIT/CGROUP_BPF/DEBUG_INFO_BTF/FTRACE_SYSCALLS/BPF_EVENTS=y；unprivileged_bpf_disabled=2；cgroup v2 |
| 与计划偏差 | 计划建议 4 vCPU/8GB/40GB；实际 2 vCPU/7.7GB/19G，报告与基准按实测；Ubuntu 24.04 理由/下载 R08 |

**systemd 单元：** lt-backend.service（19090）、lt-nginx.service（独立 root master+lt-nginx worker）、linuxtrace-bpf.service（root，cgroup=/system.slice/lt-nginx.service）、linuxtrace-collector.service（root, Group=lt-web）、linuxtrace-web.service（lt-web 普通用户，127.0.0.1:18765）。

| 对象 | 路径/端口 |
|---|---|
| 源码/工作区 | /home/lh034/LinuxTrace（/opt/linuxtrace 符号链接） |
| 受控配置 | /etc/linuxtrace-lab/nginx.conf（单文件） |
| 静态页 | /var/lib/linuxtrace-lab/www/static/check.txt（基线 0644 root） |
| 运行/日志 | /run/linuxtrace-lab/（nginx prefix/pid、bpf-events.jsonl、helper identity）；/var/log/linuxtrace-lab/error.log |
| 状态 | /var/lib/linuxtrace/linuxtrace.sqlite3（WAL）、objects/（SHA-256 对象）、restore-backups/ |
| Audit 规则 | /etc/audit/rules.d/linuxtrace-lab.rules：-w /etc/linuxtrace-lab/ -p wa -k linuxtrace_lab；-w /var/lib/linuxtrace-lab/www/static/ -p wa -k linuxtrace_lab |

**一键复现：** cd /home/lh034/LinuxTrace；sudo make setup；make doctor；make smoke；make status；sudo make acceptance REPEAT=3。Web：Windows/WSL 执行 ssh -N -L 18765:127.0.0.1:18765 lh034@192.168.41.159，浏览器打开 http://127.0.0.1:18765 。

## 四、系统设计与开发步骤

### 4.1 总体架构与关键机制

~~~text
inotify(父目录) → 稳定快照/对象库(SHA256+uid/gid/mode) ─┐
auditd(key)    → 多记录归并(auid/euid/pid/paths) ────────┤
systemd+/proc  → 服务/worker代际 ─────────────────────────┤
ss             → 端口(pid/comm) ───────────────────────────┤→ 标准化事件/稳定ID → SQLite WAL
nginx_error/journal → 日志游标事件 ────────────────────────┤
HTTP 4目标探针(1s) → 业务/诊断结果 ────────────────────────┤
eBPF bind(可选) → 内核 ret/errno/port/pid ─────────────────┘
                 │
       纯函数关联引擎（确定性、可回放）→ incidents/candidates/evidence(revision)
                 │
   只读 Web（127.0.0.1:18765, lt-web） / CLI / artifacts
                 │
   本地 CLI 恢复：预览→候选 nginx -t→备份→原子替换→HUP→新 worker代际验证→失败回滚
~~~

- **四维度不混淆：** 磁盘版本、发布动作、运行生效证据、业务结果；总览输出 baseline/applied/modified_unapplied/publish_failed/check_failed 等，不以 active 或 nginx -t 代替“生效”。
- **稳定事件与幂等：** event_id 由 boot_id/source/source_id 哈希；唯一约束+INSERT OR IGNORE；游标与事件同事务；原始 raw_ref 保留；对象按 sha 存储。
- **两个域：** business（entry/static 连续失败阈值）与 publish（check_failed/publish_failed），S05 旧业务健康时发布失败单列、不误报业务中断。
- **证据评分不是概率：** service_match +20、field_match +25、activation +20、independent_evidence +25、time_proximity +10；≥75 且有运行证据才 strong；每条理由绑定 event_id；反证/限定/缺失显式；并列稳定；恢复不参与首次排名。
- **候选触发：** listen 端口变化且移除固定入口；proxy_pass 上游替换原后端；后端 active→inactive/failed 且直连失败；static mode/uid/gid 变化且 static 失败；否则最近无关 config 仅 service+time=30 且带反证，不足以判故障。
- **修订/回放：** 首次 revision=1；指纹变化 revision+1 并保留旧证据；离线 replay 用原始 ts_us，按 (ts_us,event_id) 排序，同输入/逆序一致。
- **eBPF：** 独立可选服务；tracepoint 上下文按本机 tracefs format；tid 暂存 sockaddr，退出取回并删 map；cgroup_filters；ring buffer JSONL；monotonic→realtime；lost_events；collector tail 写标准事件。
- **安全：** Web 只读、非 root lt-web、CSP、textContent；恢复仅 root CLI 带 guard/回滚；audit 仅本项目 key；helper 按 pid+start_ticks 清理；不泄露原始凭据。

### 4.2 开发步骤（真实时间线）

| 时间(CST) | 工作 | 结果/证据 |
|---|---|---|
| 13:35–13:45 | 研判 PDF/计划书、只读体检 VM | 往届/24级时间线风险；24.04.5/2vCPU 等事实；研判报告 |
| 13:46–13:48 | 纪律/目录/Git/SSH/初始提交 | AGENTS.md、PROGRESS.md、Git |
| 13:48 | 安装依赖/禁用默认 nginx | nginx/auditd/clang/libbpf-dev/venv/sqlite3；余盘约9.9G |
| 13:50–14:09 | 核心代码：配置/存储/快照/语义/采集/引擎/CLI/Web/场景；46 单元测试 | Python 约6.4k行；离线 45+1skip→VM root 46/46 |
| 14:09–14:10 | 首次 setup、手工 S02→S03→restore | 独立服务启动；S03 100 strong、restore applied+resolved |
| 14:10–14:27 | S01–S14 逐个真实调试/修 bug | 单次全过；保留 dev-runs 失败样本；提交 af4aeee 等 |
| 14:27–14:45 | eBPF 自编/编译/实测/集成；基准；文档/MHTML/截图 | S03 bind成功；S05 5×-98；bench CSV；8 MHTML；UI 修复 |
| 14:48–14:53 | 首轮正式验收 R1（commit 114516c） | 42/42 pass，741/741 断言，cleanup 全 ok |
| 17:01–17:35 | 第二轮深度审查/优化 v1.1.0（UPGRADE2）；17:20–17:26 正式验收 R2（commit c3d86c9） | R2 42/42 pass，744/744 断言，cleanup 全 ok；57 单测；详见第 9 节 |
| 20:02–20:25 | 第三轮深度审查/优化 v1.2.0（UPGRADE3）：新增候选/场景 S15/S16、eBPF 心跳、boot 变化处理、cleanup 自愈；20:14–20:20 正式验收 R3（commit a3f1500，rule v2） | **R3 48/48 pass，873/873 断言，cleanup 全 ok**；65 单测；20:21–20:22 整机 reboot 实测通过；详见第 10 节 |
| 14:55–15:05 | 手工演示 S02→S03→S05→S09，Playwright 16 截图；Web 字段修复 | 截图已存；无 undefined；演示 DB 与正式 42 runs 分开 |
| 15:05–… | EXPERIMENTS/WORKLOAD/报告/导出/复核 | 本稿与 artifacts |

**失败样本（保留并修正）：** setup 参数顺序；S05 占位提前释放触发 Nginx 重试成功→调整保持占位>4.8s；S05 top 70 即断言→等待完整证据；S07 共享 DB 前序 config 落入 120s 窗口→每 run 独立重置运行态；S09 runtime_evidence 0 is False→bool；S14 测试谓词错误；Web SIGTERM 同线程 shutdown 死锁→后台线程；checkpoint 嵌套导致重启重放/journal TypeError→unwrap 内层 cursor；eBPF Makefile 变量/asm 头路径；详见 EXPERIMENTS 第7节与 PROGRESS。

## 五、实验场景与结果

### 5.1 正式验收（最终 R3：S01–S16 × 3，独立运行态，v1.2.0，rule v2）

时间 2026-12-23 20:14:06–20:20:13 CST；commit a3f1500；48 行 runs.csv；rule_version v2。**48/48 pass，873/873 断言，48/48 cleanup ok。**（R2：17:20–17:25，commit c3d86c9，42/42、744 断言；R1：14:48–14:53，commit 114516c，42/42、741 断言；R1/R2 原始 run 在 VM artifacts/dev-runs 与本地 dev-runs/formal-r*-prev。R2→R3 新增 S15/S16 各 3 run 与新候选，旧 14 场景断言数不变。）

| 场景 | 通过/3 | 每 run 断言 | 关键结果 | alert_ms 中位 | recover_ms 中位 |
|---|---:|---:|---|---:|---:|
| S01 同内容重写 | 3/3 | 6 | 不生成重复版本、无故障 | — | — |
| S02 只改未重载 | 3/3 | 17 | modified_unapplied；旧入口健康；Audit auid=1000/euid=0 | — | — |
| S03 切 18080→18081 | 3/3 | 26 | listen_port_changed 100 strong（5证据）；恢复 applied+verified | 1031.7 | 4103.6 |
| S04 语法错检查 | 3/3 | 22 | nginx -t rc1；publish invalid_configuration 100；无业务故障 | — | — |
| S05 端口占用重载 | 3/3 | 27 | publish bind_conflict 100；无业务故障；eBPF 5×-98 | — | — |
| S06 上游改错端口 | 3/3 | 24 | upstream_changed 100 strong；入口502/后端直连200 | 1034.7 | 4142.0 |
| S07 仅停后端 | 3/3 | 18 | backend_stopped 100 strong；无配置变更 | 1029.3 | 4110.5 |
| S08 静态权限0600 | 3/3 | 22 | static_permission_changed 100 strong；entry仍健康；cleanup 走 guarded static restore（applied+verified） | — | — |
| S09 无关备注+停后端 | 3/3 | 20 | #1 backend_stopped 100；#2 config_changed_unrelated 30 insufficient | 1006.9 | 4103.1 |
| S10 替换/删除/重建 | 3/3 | 16 | present→deleted→present；重建后继续监控；无故障 | — | — |
| S11 采集中断对账 | 3/3 | 12 | collector.gap + reconcile gap=true/occurred_unknown；audit真实时间 | — | — |
| S12 缺 Audit 回放 | 3/3 | 11 | 排序不变；missing=[audit,bpf]；操作者未知 | — | — |
| S13 恢复+无效拦截 | 3/3 | 13 | 正常恢复 applied+verified；bad快照 blocked、环境不变 | 1014.0 | 3101.2 |
| S14 单抖动 vs 持续 | 3/3 | 14 | 单失败不报；持续只1条；3次成功→resolved | 1002.7 | 5046.2 |
| **S15 lt-nginx 服务停止（新）** | 3/3 | 20 | entry/static 均 **nginx_stopped 100 strong**（5规则）；18080 closed、服务 inactive、后端直连健康；无配置/发布故障；start 后 resolved | 1003.9 | 4037.1 |
| **S16 静态正文被篡改（新）** | 3/3 | 23 | 200 但 body_mismatch；entry 健康、无 reload；**static_content_changed 100 strong** 唯一候选；missing=[]；guarded static restore 后 resolved | — | — |

> alert_ms=第二次失败−首次失败；recover_ms=第三次成功(resolved)−detected；1s 采样节拍下约 1s/4–5s 属正常量化，S13 含恢复流程等待约3.1s。原始值见 runs.csv 与各 run probes.csv/metrics.csv。

### 5.2 典型分析

> 说明：本节具体 run_id 为 R1 示例（其原始目录归档于 VM artifacts/dev-runs/pre-upgrade2；当前 artifacts/runs 为 R2）；R2 对应的关键 run_id 见第 5.1 节下方/第 9 节与 artifacts/runs.csv。两轮场景语义一致，R1→R2 仅 S08 增加 guarded static restore 断言。

**S02→S03（同一磁盘版本在重载前后）：** S02 写 listen 18081 只产生 config-0002 磁盘版本（listen 18080→18081），Audit auid=1000(lh034)→euid=0(root)、exe=/usr/bin/python3.12、syscall rename；运行仍是 config-0001，entry/static 仍 200、候选 18081 conn_refused、worker 代际不变、无故障；overview modified_unapplied。S03 重载后 nginx -t rc0、新 worker 代际、18080 关闭、18081 nginx 监听且候选 18081 返回 200+正文匹配；entry/static 打开故障，首位 listen_port_changed 100/100 strong：service_match +20（配置属 lt-nginx）、field_match +25（listen 移除了固定入口端口，与入口失败一致）、activation +20（新 worker 代际 workers_added=1）、independent_evidence +25（候选 18081 返回 200 正文匹配而 18080 失败）、time_proximity +10（配置早于首次失败约7.7s≤30s，同 boot）；无 counter，缺失来源空，eBPF bind 18081 ret=0。guarded restore applied+verified，连续成功→resolved，sha 回基线。图2/3/4。

**S05（发布失败≠业务中断 + Nginx 重试真实行为）：** 占位 helper 先绑 18081，配置改 18081 后 nginx -t rc0、reload 返回 0，但 error.log 记录 5 次 bind() to 127.0.0.1:18081 failed (98: Address already in use)+try again after 500ms+still could not bind；eBPF 捕获 5×nginx master ret=-98 errno=98、~500ms 间隔、cgroup 匹配。发布域 bind_conflict 100 strong：reload_requested20+bind_failed50+old_service_alive30；无 business incident；旧 worker 代际/旧入口/静态健康；18081 属于 python helper 非 nginx、18080 仍 nginx；overview publish_failed。**重要发现：** Nginx 重载 bind 失败会在约 2.5s 内重试（5×500ms）；若占位在窗口内释放仍可能完成迁移（首轮 S05 清理提前释放曾导致瞬时业务故障，dev-runs 保留）；S05 测试保持占位超过4.8s 再释放并验证旧代际健康，再 restore 使 publish resolved。图5/6/7。

**S09（最近无关改动不是主因）：** 注释-only 改动 sem_changed=false，check+reload 成功（新 worker代际、业务健康无故障）；随后停后端→entry 502/后端直连 conn_refused/日志 upstream connect failed。候选 #1 backend_stopped 100 strong（显式依赖20 + 状态/直连失败25 + 状态转换20 + 日志/直连25 + time10）；#2 config_changed_unrelated 仅 30/100、insufficient、runtime=false，带 non_semantic_change 反证「listen/upstream 未变，仅时间接近」。时间近≠因果；图8。正式 r3 独立运行无前序事件，演示序列截图因真实历史窗口可带一条 config_change_present 限定，公开说明。

**S08（静态权限即时生效）：** check.txt 0644→0600：static-0002 mode0600、sha 同 static-0001（内容未变、元数据变）；Nginx worker lt-nginx 对 root:root 0600 无读权限→static 403、error.log Permission denied(13)；entry /health 仍 200。static_permission_changed 100 strong：服务20+字段25（mode/uid/gid）+activation20（权限即时生效/static 探针转403，无需reload）+independent25（错误日志）+time10；无 entry/publish 故障；chmod回0644→resolved。原计划 S08 必须把静态路径纳入快照白名单才可记录权限差异（已修正并测试）。

**S11（缺口对账不编造时间）：** 停 collector 期间写 listen18081（旧服务健康）；4s+ 后启动：collector.gap（gap_ms≈5.5s）、reconcile config.changed gap=true/occurred_unknown=true/inotify_observed=false，event ts=检测时间（比写入晚约4.4s）；Audit 保留真实写入时间（≈写入时刻，早于检测）；差异 listen18080→18081，无业务故障；overview gaps≥1+modified_unapplied、collector 存活。

**S14（抖动 vs 持续）：** 抖动阶段短停后端后立刻恢复：恰 1 个 entry 失败探针、无 incident；持续阶段停后端：4 个连续失败仅 1 条 inc-entry-…，继续失败仍1条 open；恢复后3次成功→resolved；全run仅1条 incident。

### 5.3 真实界面截图

（Playwright 控制 Chrome，经 SSH 本地转发访问 VM 127.0.0.1:18765；演示序列 S02→S03→S05→S09，演示 DB 与正式 42 runs 分开；原图 artifacts/screenshots/）

![图1 基线总览 1366×768](../artifacts/screenshots/01-baseline-overview-1366x768.png)

*图1：基线总览——业务/依赖四探针、磁盘 vs 运行版本、采集健康（inotify/audit/nginx.log/journald/eBPF 全亮）、无未关闭故障。*

![图2 S02 已修改未生效](../artifacts/screenshots/03-s02-modified-unapplied.png)

*图2：S02 只改磁盘未重载——磁盘 config-0002/运行 config-0001、“已修改，未观察到生效”、入口/静态仍正常、无故障。*

![图3 快照差异与 Audit 身份](../artifacts/screenshots/04-snapshot-diff-operator.png)

*图3：配置差异页——listen 18080→18081、统一 diff、SHA/mode/uid/gid、Audit 身份 auid=1000(lh034)→euid=0(root)、exe=/usr/bin/python3.12、rename。*

![图4 S03 故障详情](../artifacts/screenshots/06-s03-incident-detail-1366x768.png)

*图4：S03 故障详情——listen_port_changed 100/100 strong，五条证据逐条绑定时刻/事件 ID，恢复动作留痕。*

![图5 S05 发布失败总览](../artifacts/screenshots/08-s05-publish-failed-overview-1366x768.png)

*图5：S05 发布失败单列，业务仍健康、旧运行版本未变。*

![图6 S05 bind_conflict 详情](../artifacts/screenshots/09-s05-bind-conflict-detail-1366x768.png)

*图6：S05 发布故障详情——bind_conflict 100 strong（reload_requested20+bind_failed50+old_service_alive30），无业务故障。*

![图7 eBPF bind 事件时间线](../artifacts/screenshots/10-ebpf-bind-events-timeline.png)

*图7：时间线筛选 source=bpf——5 条 nginx bind 18081 ret=-98 success=False（EADDRINUSE）。*

![图8 S09 反证：无关改动仅30分](../artifacts/screenshots/12-s09-anti-evidence-detail-1366x768.png)

*图8：S09 故障详情——#1 backend_stopped 100 strong；#2 config_changed_unrelated 仅30、证据不足、带反证与缺失证据。*

![图9 只读回放](../artifacts/screenshots/14-readonly-replay.png)

*图9：只读回放——按原始时间回放窗口事件链与冻结候选/反证/缺失，不随实时采集推进。*

## 六、eBPF 对照与性能基准

### 6.1 eBPF bind 对照

- 自编 bpf/bind_trace.bpf.c + bind_trace.c（libbpf loader/ringbuf）；sys_enter/exit_bind；cgroup 过滤；tid 入口/退出关联；JSONL（pid/tid/comm/cgroup/family/addr/port/fd/ret/errno/success）；lost 计数；monotonic→实时时间。
- 首轮 R3：S03（20261223-064903-S03-r3-ud22）捕获 nginx bind 18081 ret=0（+恢复时 bind 18080 ret=0），missing=[]；S05（20261223-064951-S05-r3-ygfc）5×comm=nginx、port=18081、ret=-98、errno=98、success=false，与 error.log 逐条对应。最终 R2 仍捕获（S03 20261223-092117-S03-r3-xdqc，2 条；S05 20261223-092205-S05-r3-s6n9，5 条；artifacts/bpf/summary.json）。
- 消融（同一真实 events.jsonl 去掉 source=bpf 回放）：S03 仍 listen_port_changed 100/resolved、仅 missing 变 ["bpf"]；S05 仍 bind_conflict 100、missing ["bpf"]。**结论：本组实验 eBPF 不改变 top1/分数（评分表不加 bpf 分，避免重复计分）；增加的是内核直接证据（-98/EADDRINUSE、pid/fd/ms 时序）、消除缺失来源、提供日志之外的独立解释。代价：root 服务、额外事件/存储（S05 5条；bench DB 约 +1.4MB/12s）、cgroup 目录重建时需随 nginx 重启。不宣称提升准确率。**

### 6.2 基准 v1（R1，新连接模式；缩短范围，真实 VM）

原始：artifacts/bench/bench_20261223-064413.csv（9行=3组×3重复）+ summary_...json。**口径较计划 30s+120s×3组 缩短**：warmup=3s、measure=12s、repeat=3、concurrency=8；8 线程每请求新连接 GET /health；生成器与 2vCPU VM 同机竞争（host CPU% 两核合计可>100%），仅方向性参考，不外推生产。

| 组 | rps 中位 | p95 ms 中位 | host CPU% 中位 | collector CPU% | collector RSS MiB | BPF RSS MiB | DB Δ bytes | 错误数 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| off | 3409.18 | 2.57 | 152.41 | 0 | 0 | 0 | 32,768 | 70 |
| collector | 3234.22 | 2.68 | 127.08 | 2.75 | 28.96 | 0 | 1,597,936 | 89 |
| collector_bpf | 3201.30 | 2.75 | 124.99 | 2.67 | 27.88 | 2.89 | 2,982,136 | 91 |

- collector 自身 CPU 中位约 2.7%（一核百分比量级）、RSS≈29MiB；BPF loader RSS≈2.9MiB、CPU<0.01%显示精度；DB 每12s +1.6MB(collector)/+3.0MB(+bpf)。三组错误率约0.06–0.08%（off 也有70），本轮未细分客户端/TIME_WAIT；吞吐差5–6%与host CPU下降并存，不能直接归因 collector。需独立负载机+完整时长再测；未把计划设想写成实测性能。

## 七、复现性、恢复与安全

- 每 run 开始前 reset 运行态（停 collector/web/bpf→清 SQLite/objects/backups/heartbeat/bpf-events→基线配置/静态0644/后端/nginx→重启 bpf/collector/web）；不删 artifacts/系统 audit；run_id 独立；标准答案只在验收脚本，分析器仅看 events；S12 fixture 为真实 S03 事件去 audit（with-audit 对照排序一致）。
- 恢复仅在本地 CLI：--dry-run 预览；--confirm 校验白名单/精确路径/对象 sha/UTF-8/大小/非symlink/当前版本或期望 sha；同目录候选 nginx -t→备份→原子替换→HUP→4s 新 worker 代际验证；失败回滚并再验证；blocked 也写 action.restore；S13 无效版本 blocked 且磁盘 sha/worker gen 不变、旧入口健康；恢复后仍需探针 3 次成功才 resolved。
- 安全：Web 非 root lt-web、只读 SQLite、仅127.0.0.1、CSP、无命令/恢复 API；collector/bpf root 只写项目状态；Audit 仅本项目 key；helper 身份清理；原始明文口令未写入仓库/报告/导出（原始计划书凭据提交前需自行删除）。

## 八、问题、局限与总结

- **失败与修正：** 见 4.2 与 EXPERIMENTS 第7节（setup 参数、S05 重试窗口、S07 共享状态窗口、S09 bool、S14 测试谓词、Web shutdown 死锁、checkpoint 嵌套重放、eBPF 构建/ cgroup inode 等）；失败 run 保留在 VM artifacts/dev-runs，不混正式 42 runs；不伪造/不挑选成功结果。
- **局限：** 单 VM/单 Nginx 单文件/单后端/单静态页；无 include/变量解析；14×3 为自建小样本，不宣称通用准确率；eBPF 仅 x86_64/6.8.0-163，未验证其他 arch/内核/丢事件注入，且未改变本实验集分数；基准 v1/v2 均缩短且与生成器同机竞争；整机重启已实测 1 次（v1.2.0，见第10节；未做多日/多次重启/断电），未验证多日长稳/多租户/Prometheus；v1.1.0 起恢复支持 config+static 两类，后端/其他仍由受控场景 systemctl 处理；实时分析采用 900s lookback（旧已解决 incident 迟到证据不再修订，开放中的旧 incident 已纳入，离线 replay 全量）；v2 客户端错误仍约 0.04–0.05% 未根除；v1.2 新候选仅覆盖 lt-nginx 停止与 static 内容/删除，未覆盖 Nginx 卡死但 active、上游慢超时、磁盘满等；旧 boot open incident 只能标 resolved_by=boot_changed/unconfirmed（不是恢复确认）；正式通知/模板/当前截止未确认，本稿为草稿，正式提交前需套模板/核对命名/参考归档/AI 与开源披露/页数≤30。
- **总结：** LinuxTrace 将磁盘版本、发布动作、运行生效、业务结果分层成可观测、可解释、可回测的闭环；42 次独立真实运行证明能正确归因（S03/S06/S07/S08/S09）、避免误报（S02/S04/S05/S14）、诚实未知（S11/S12）与安全恢复（S03/S13）。eBPF 给出与日志一致但更细的内核证据，其收益与代价如实量化。方法、证据与可复算材料（runs/events/assertions/bench/MHTML）可直接复现与继续扩展。

## 九、第二轮深度优化（v1.1.0，2026-12-23 17:00 后）

> 承接用户“全面详细研判，继续深度优化升级迭代”。先对真实运行系统、代码与 API 做第二轮审查，再逐项修复并以真实运行/测试佐证；完整问题清单与原始证据见 docs/development/UPGRADE2.md。规则 rule_version 仍为 v1（评分权重未改）；首轮 R1 的 42 个 run 保留在 VM artifacts/dev-runs/pre-upgrade2，最终 R2 的 42 个 run 在当前 artifacts/runs。

### 9.1 审查发现的主要问题与修复

| # | 发现（改前证据） | 修复/验证 |
|---|---|---|
| 1 | CLI incidents <id> 崩溃：KeyError 'points'（storage 返回 weight，无 points；cli.py:145）；incidents <id> --json 也只输出文本 | CLI 归一化 points/ts_us、补 --json、missing_sources 取 summary；修复前真实 Traceback → 修复后正常输出 5 条证据/反证/缺失；tests/test_api_cli.py 契约测试覆盖 |
| 2 | API 证据 reasons 缺 points/ts_us（UI 曾显示 +undefined/时间—）；无 API/CLI 契约测试 | 服务端归一化 points==weight、ts_us==event_ts_us；测试逐条校验；CLI/Web 共用形状 |
| 3 | 健康语义失真：audit/error.log 空闲时 updated_us 旧→last_poll_age 误报；configured 表达式复杂；UI chip 依据 cursor_present | collector 心跳增 tails{audit,nginx_error,journal,bpf}；overview 重写 configured/healthy/tail_active/last_poll_age；真实 API 复核 audit/nginx_error/journal/bpf healthy=true、poll age≈心跳 135ms；UI 使用 healthy |
| 4 | /api/metrics 分桶 incidents_opened 恒 0（按不存在的 incident.opened 事件）；probe_ok/errors 桶空 | incidents 从 incidents 表 opened_us 分桶；probes JOIN events 分桶 probe_ok/probe_errors；新增 nginx_errors、probe_ok_rate；API/单测验证 bucket 求和≥1 |
| 5 | 长期运行分析成本线性增长：2h 后 29,513 events/26MB，每轮全量 fetch 0.19–0.23s + analyze 0.11–0.18s、过程 RSS 108MB；collector RSS 186MB | 新增 analysis.live_lookback_seconds=900 与 correlation/service.py；只加载近 900s，任何 open 旧 incident 会拉回 opened−window；collector/web/CLI/overview 采用；离线 replay 仍全量；同库 A/B 见 9.2 |
| 6 | 重启游标 bug（15:40 已修）无回归测试，再改 tail 可能复发 | 新增 tests/test_tail_resume.py：audit（真实行）、nginx error.log、bpf JSONL 分别验证首次 EOF、追加只发新行、重建 Tail 对象后不重放旧行；3 项通过 |
| 7 | 恢复仅 role=config；S08 权限故障只能由场景 chmod | restore 支持 role=static（精确白名单/父目录/对象 sha/UTF-8/大小/并发检查；备份→原子替换→校验 sha+mode/uid/gid→applied+verified；失败回滚；不 nginx -t/不 reload；写 action.restore）；S08 cleanup 走真实 guarded static restore 并新增断言；VM S08 run pass=22 |
| 8 | eBPF loader 启动后目标 cgroup inode 静态；手工/非 systemd 重建 cgroup 时过滤失效 | 默认每 ≥0.25s stat cgroup 并更新 map（--all/显式 id 除外）；tracefs 偏移 _Static_assert；手工 loader 真实验证 26954→27304 后捕获 18081/18080 bind、lost=0（artifacts/bpf/upgrade_cgroup_refresh） |
| 9 | 基准 v1 每请求新连接，客户端开销/连接噪声大（错误 0.06–0.08%，RPS 3.2–3.4k） | 基准 v2 默认 keep-alive 持久连接（--no-keepalive 可复现 v1）；v1/v2 原始 CSV 均保留；结果/限制见 9.3 |
| 10 | 文档/测试落后于升级 | __version__ 1.0.0→1.1.0；单测 46→57（VM root 57 OK；WSL 55+2skip）；新增 UPGRADE2.md，更新 DESIGN/README/EXPERIMENTS/WORKLOAD/PROGRESS 与本报告 |

### 9.2 有界实时分析同库 A/B（真实 VM，17:05–17:06 CST）

同一 2h 长期库（29,513 events/26MB），readonly 进程连续 6 轮；改前/改后分别实测（非正式多重复基准，完整值见 UPGRADE2 §2.3）：

| 指标 | 改前全量 | 改后 lookback=900s | 观察 |
|---|---:|---:|---|
| 加载事件 | 29,513 | 3,484 | 约 11.8% |
| fetch_events 中位 | 0.195 s（0.192–0.226） | 0.0185 s（0.017–0.024） | ~10× |
| fetch+analyze 每轮 | 0.33–0.40 s | ~0.04–0.05 s | 约 8–9× |
| 进程 RSS 峰值 | 108,164 KiB | 40,564 KiB | 约 −62% |
| collector 进程 RSS | 186,024 KiB（约 2h） | 30,556 KiB（benchmark 后约 3min） | 时长不同，仅方向性；窗口上限是根因 |

脚本 scripts/profile_live.py / make profile-live 可复算（修复重复 fetch 后，在 1,005 events 小库全在窗口内，full/bounded 基本一致：fetch 0.0049/0.0044s、analyze 0.0004/0.0003s）。New trade-off：900s 外的已解决旧 incident 的迟到证据不再修订；开放中的旧 incident 已按 opened−window 纳入；离线 replay 仍全量。

### 9.3 基准 v2（keep-alive）与 v1 对照

v2 实跑 17:16:21–17:18:59 CST，口径同 v1（warmup 3s、measure 12s、repeat 3、concurrency 8，同 2vCPU VM，仍缩短 vs 计划）；原始 artifacts/bench/bench_20261223-091621.csv + summary_20261223-091621.json。

| 组（v2 keepalive） | rps 中位 | p95 ms 中位 | host CPU% 中位 | collector CPU% | collector RSS MiB | BPF RSS MiB | DB Δ bytes 中位 | 错误/总请求 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| off | 5409.34 | 1.93 | 144.41 | 0 | 0 | 0 | 32,768 | 71/194,331 (0.037%) |
| collector | 5172.58 | 1.91 | 138.50 | 2.75 | 27.61 | 0 | 1,639,208 | 90/184,253 (0.049%) |
| collector_bpf | 4843.55 | 1.98 | 164.08 | 2.67 | 27.00 | 2.89 | 2,908,216 | 95/175,837 (0.054%) |

- 对照 v1（新连接）：off 3409→5409 rps（+58.7%）、p95 2.57→1.93ms；collector 3234→5173（+60%）、2.68→1.91ms；bpf 3201→4844（+52%）、2.75→1.98ms。说明客户端每请求新连接开销显著。
- 但错误率仍约 0.04–0.05%（v1 为 0.058–0.079%，并未消除；本轮未细分客户端超时/重连原因）；三组吞吐差 −4.4%/−6.4%、host CPU 波动与同机 2vCPU 竞争仍在，**不据此宣称 collector 精确开销或零错误**。collector 自身 CPU 中位仍约 2.7%（一核%量级）、RSS≈27–28MiB、BPF loader RSS≈2.89MiB；DB 每 12s +1.6MB(collector)/+2.9MB(+bpf)。结论仍为方向性参考。

### 9.4 升级后正式验收 R2 与结论

- 2026-12-23 17:20:32–17:25:53 CST，commit c3d86c9，S01–S14 × 3（独立 reset、eBPF enabled）：**42/42 run pass、744/744 断言、42/42 cleanup ok**；仅 S08 断言 21→22（guarded static restore），其余场景断言数与 R1 一致，规则 v1 未改。eBPF R2：S03 r3（20261223-092117-S03-r3-xdqc）2 条 bind success；S05 r3（20261223-092205-S05-r3-s6n9）5×-98；missing=[]；make bpf-test PASS。
- 单测 57（VM root 57 OK）；新增/修改测试覆盖 CLI/API 契约、有界窗口、tail 重启恢复、static plan/apply；旧 46 测试全部保留。
- 升级未推翻首轮结论：归因/防误报/未知/恢复均复验；同时修复了真实用户可见的 CLI 崩溃、错误指标、健康误报、长期成本与恢复缺口。R2 后的第三轮优化（v1.2.0）与整机重启实测见第 10 节；剩余限制见 8.2 与 UPGRADE2/UPGRADE3。


## 十、第三轮深度优化（v1.2.0，rule_version v2，2026-12-23 20:00 后）

> 用户再次要求“全面详细研判，继续深度优化升级迭代”。本轮从规则覆盖、长期状态真相、整机重启恢复、失败清理与测试入手：新增 2 个诊断候选与 2 个真实场景，规则 v1→v2（权重不变），并完成 1 次真实整机 reboot 验证。完整问题表 G1–G9、证据与限制见 docs/development/UPGRADE3.md。

### 10.1 发现与修复

| # | 研判发现 | 修复/验证 |
|---|---|---|
| G1 | **诊断盲区：lt-nginx 服务本身停止无候选**。entry/static conn_refused、18080 关闭、后端直连健康，但原 5 类候选无法解释 | 新增 **nginx_stopped**（service_match20 + field_match25[状态 active→inactive + 18080 closed] + activation20 + independent_evidence25[后端直连 200 正文匹配] + time10 = **100 strong**；有语义配置变更加 counter config_change_present，后端也失败加 counter backend_unhealthy；不产生 config/publish 候选） |
| G2 | **诊断盲区：static 正文被篡改/删除无候选**。权限未变、无 reload 时 static 探针 body_mismatch/404，content_changed 未被利用 | 新增 **static_content_changed**（仅 static 目标；content_changed 或 state deleted + 探针失败）：20+25+20+25+10=**100 strong**；同时有元数据变化加 counter metadata_change_present；S16 还验证 guarded static restore 恢复内容（不只 chmod） |
| G3 | static-only 变更误报 missing bpf（static 不会 bind，本就不需 bpf） | 仅窗口存在 config.changed 才要求 bpf；audit 仍要求；S08/S16 missing=[]，S12 config 缺 audit 仍 [audit,bpf]，评分不变 |
| G4 | ScenarioContext evidence reasons 只有 weight 无 points，S15 首跑 KeyError 'points' | 场景证据归一化 points/ts_us，与 API/CLI 一致；失败 run 20261223-121019 留 dev-runs/pre-upgrade3 |
| G5 | cleanup_default 在异常中止后不重启被停 nginx/bpf、不恢复被篡改 static 内容 | cleanup 增加：nginx 不 active→start+健康；确保 bpf 启动；static 内容≠基线→guarded static restore；再 chmod/健康/无 open 检查；S15/S16 正式 cleanup 全 ok |
| G6 | bpf 健康只看 events 文件存在：停 linuxtrace-bpf 后文件仍在，healthy 仍 true | loader 写 out+".heartbeat"（启动+每≥0.5s，优雅退出删除）；collector 要求 heartbeat mtime≤2.5s；实测 stop bpf 3.2s 后 API healthy=false/tails.bpf=false，start 后 true；reset 清理心跳 |
| G7 | 整机重启未验证；旧 boot open incident 会永久悬挂（analyze_live 只看当前 boot） | 新增 Store.close_stale_open_incidents 与 collector._handle_boot_change：仅 boot_id 改变时，旧 open→resolved 且 summary.resolved_by=boot_changed / resolution_confirmed=false / resolved_reason；发 collector.boot_changed + collector.gap(boot_changed=true)；候选/证据保留；同 boot 重启不误触发；单测 2 项 |
| G8 | 新候选后 rule_version/版本/文档未更新 | 1.1.0→**1.2.0**；rule_version v1→**v2**（旧 R1/R2 artifacts 保留 v1）；新增 UPGRADE3、更新 README/DESIGN/EXPERIMENTS/WORKLOAD/PROGRESS/报告 |
| G9 | 长期运行正面证据 | v1.1 lookback 代码运行约 2h37m（至 20:03 CST，VM 未重启）：events 36,230、probes 36,208、DB 32MB+WAL4.1MB、collector RSS 38,988 KiB（VmHWM 同）、cycles 9052、五服务 active、无 warning/err、API 五源 healthy；R1 全量 2h 时 RSS 186,024 KiB（时长/代码不同，仅方向性） |

### 10.2 新增场景 S15/S16 与真实结果

- **S15（仅停 lt-nginx）**：service.state active→inactive、port.state closed 含 18080；entry/static 同时故障，两个 incident 首位均 **nginx_stopped 100 strong**（5 规则，无 counter）；无 backend_stopped/config 候选、无 publish incident、无新配置快照；后端直连仍 ok。restart lt-nginx 后新 worker 代际，两个 incident 自动 resolved、entry/static 健康；bpf 被 Requires 连带停止，随后显式 start。R3 3/3，每 run 20 断言；首跑失败（121019）与修复后用例（121116-ep3b）见 UPGRADE3。
- **S16（静态正文篡改）**：check.txt 改为 linuxtrace-static-BROKEN，保持 0644/root、无 reload：新 static sha 30afb4090f24…、content_changed=true、metadata 无 mode 变化、config 快照不变、Audit auid=1000/euid=0；static 探针 HTTP 200 但 body_mismatch；entry ok、worker 代际不变；唯一候选 **static_content_changed 100 strong**（5 规则）、missing=[]；guarded static restore 目标基线 static 快照 → stage=applied、role=static、verified_sha=基线、mode 0644；incident resolved、内容等于基线。R3 3/3，每 run 23 断言；首次真实 121132-3uaw 通过。
- R3 新场景 run：S15 20261223-121926-juw4 / 121934-75rw / 121941-ewq6；S16 121949-v34a / 121957-dr2v / 122005-98ju。
- 新候选对旧场景无干扰：S01–S14 在 R3 全部 3/3 通过、断言数与 R2 相同；规则权重未变。S15 的 alert/recover 中位 1003.9 / 4037.1 ms（entry incident；含 nginx 启动与 3 次成功）；S16 为 static-only，CSV 的 entry-only top1/延迟列为空（沿用既有口径，首位由 3 次 assertions 验证）。

### 10.3 真实整机重启验证（20:21:46–20:22:26 CST）

- 重启前制造真实 open incident：停 lt-backend → **inc-entry-1798028493228666**（backend_stopped 100，候选 2、证据 10）；记录 boot_id **f052cded-28c4-4e2c-b910-ee7ebfce9c7d**、events=356。
- 执行 systemctl reboot；SSH 约 8s 后恢复；boot_id 变为 **7620e41c-5dfa-47e8-95a3-29e4d2a60d01**、uptime 0 min。
- 实测通过项：lt-backend/lt-nginx/linuxtrace-bpf/linuxtrace-collector/linuxtrace-web/auditd **六个服务全部 enabled 且 active**；auditctl 两条 linuxtrace_lab 规则自动加载；bpf loader 自启 target_cgroup_id=2734（=新 cgroup inode）、心跳 alive；collector 自启（start pid=966 boot=7620e41c gap=True）；历史 events（旧 boot 428 条）与 4 个快照保留；新 boot 写入 100+ 事件；无 warning/err；smoke 11/11；API rule v2、config_state=baseline（running/disk sha 6510872c 一致）、五源 healthy=true、entry/static/backend_ok=true、candidate 正常拒绝。
- **旧 open incident 处理**：status=resolved、resolved_us=1798028523117847、summary.resolved_by=boot_changed、resolution_confirmed=false、resolved_reason 明确记录；候选 2/证据 10 保留；open=0、总 incidents=2。新 boot 产生 collector.boot_changed 1 条（closed_open_incident_ids 含旧 id）与 collector.gap 1 条（boot_changed=true、gap_ms≈16261.6）；无 config.changed/action.reload，不伪造恢复。证据 artifacts/upgrade3/{reboot_before.json, incident_before.txt, reboot_after.txt, reboot_after.sqlite3, reboot_journal.txt}。
- 结论：重启后的自启、审计规则、eBPF/cgroup/心跳、历史与快照持久化、boot 变化事件、旧 incident 未确认关闭均真实验证；旧 boot 故障不冒充“已恢复”，其证据完整保留供审计/回放。

### 10.4 R3 正式验收与结论

- 2026-12-23 20:14:06–20:20:13 CST，commit a3f1500，S01–S16 × 3（独立 reset、eBPF enabled、rule v2）：**48/48 run pass、873/873 断言、48/48 cleanup ok**；runs.csv 48 行 commit 均 a3f1500；S03 r3 20261223-121452-S03-r3-dvne（2 bpf events）、S05 r3 20261223-121541-S05-r3-gprf（5×-98）missing=[]；bpf_test PASS。
- 单测 57→**65**（新增 test_engine_v2 6、test_boot_change 2；VM root 65 OK，WSL 非 root 63 pass+2 skip）；版本 1.2.0、rule_version v2；历史 R1/R2（v1）保留于 dev-runs。
- 总结：第三轮补齐了“Web 服务本身宕机”和“静态内容损坏/删除”两个核心诊断盲区，统一 static 证据完整性语义，修复失败清理与 bpf 健康真相，并以真实 reboot 验证重启持久化与旧 open 的谨慎处理。仍未覆盖 Nginx 卡死但 active、上游慢超时、磁盘满、多日/多次重启/断电、跨发行版/内核、正式模板/当前通知；详见 UPGRADE3/EXPERIMENTS。


### 10.5 v1.3.0 工程化发布与 GitHub 开源质量（20:40 后）

- **触发/研判**：按 GitHub 社区专家标准复审，前三轮存在远程托管缺失、无 CI、无 LICENSE/贡献/安全/变更文档、无 pyproject/API/运维文档、无 lint/覆盖率证据、无数据保留策略、Web 安全契约无测试、README 无截图/badge 等工程短板；逐项补齐并如实记录剩余架构债（docs/development/UPGRADE4.md）。
- **GitHub**：仓库 **https://github.com/kakalalaww/LinuxTrace**（账号 kakalalaww；因含姓名/学号/内网实验地址，当前设为 **private**，可改 public 或邀请老师；公开前请确认隐私）；已配置描述与 topics（linux/auditd/ebpf/nginx/observability/configuration-management/fault-localization/sre/python）；历史提交已推送，v1.3.0 以 tag/release 发布（含 zip 与报告 PDF 资产）。
- **CI（.github/workflows/ci.yml）**：GitHub Actions run **51337304408 — completed/success**（2026-12-23 20:54 CST 首推一次通过）：Job lint + 72 offline tests + integrity（ruff E/F/I、compileall、bash -n、node --check、72 测试 + coverage、repo-check）12 步全 success；Job eBPF bind object compiles（clang/libbpf-dev 编译 bind_trace.bpf.o，compile-only）全 success。CI 不假装跑真实 VM 验收（那需 root/nginx/auditd/eBPF 专用 runner；48-run 实测记录独立保留）。
- **静态质量**：pyproject.toml（版本 1.3.0、Python≥3.12、MIT、dev 依赖、console script、web package data、ruff/coverage 配置）；ruff E/F/I 基线从 609 项→0（自动修 import/未用 import 77 项 + 手动修未用变量/死代码/lambda 赋值等 17 项，含 if False 死代码）；ruff check 全部通过。scripts/check_repo.py 校验必需文件、版本/JSON/rule v2、48 run 目录与 873 断言完整性、40 个相对 Markdown 链接、bash/node 语法、明显凭据字面量；通过。
- **测试/覆盖率**：单测 65→**72**（新增 tests/test_prune 3、tests/test_web_security 4；VM root **72 OK**，WSL 70 pass+2 skip）；实测离线覆盖率 **44% 总体**（4,922 stmts/2,736 missed）：规则引擎 **92%**、storage 85%、snapshots 87%、audit parser 85%、logs 88%、inotify 87%、server 74%、overview 79%；restore 32%（root 路径由 VM 验收覆盖）；scenarios/collector/journal 为 live-only（48 真实运行覆盖，不做虚假 mock 覆盖率），详见 docs/COVERAGE.md 与 artifacts/quality/coverage.txt。
- **数据生命周期（新能力）**：Store.prune_probe_history + linuxtrace prune --older-than-days N --dry-run|--confirm [--vacuum] [--json]：只删“旧于阈值且未被 incident_evidence 引用”的 probe.result 事件及 probes 行，incident/候选/证据/快照/动作/audit/bpf/nginx/日志/state 全保留，FK+NOT EXISTS 双保护；confirm 需 root 且先备份到 exports/prune-backups/；幂等、可 VACUUM。VM 生产 DB 7 天 dry-run：旧 probe 0、可删 0（数据均在窗口内，未改生产）；**真实规模副本验证**：events 8,491→46、删除 8,445 旧 probe，3 个证据引用 probe 保留，incidents 2/evidence 20/snapshots 4/actions 1 全保留、证据缺失 0；无 vacuum 时 DB 仍 7.86MB，加 vacuum 后 7,925,760→208,896 bytes（约 −97.4%）。证据 artifacts/quality/prune_live_copy.txt。
- **Web 安全**：新增 Permissions-Policy、Cross-Origin-Resource-Policy；OPTIONS→405；URI>4096→414；静态 allowlist/traversal 保持 404；新增 4 项安全契约测试；VM 实测响应头/OPTIONS/API health（1.3.0/rule v2/events 8403）通过，smoke 11/11。
- **文档/展示**：MIT LICENSE、CONTRIBUTING、SECURITY（威胁模型/报告渠道/边界）、CHANGELOG（1.0.0–1.3.0）、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md、docs/development/UPGRADE4.md；README badges（CI/License/Python/Version/Tests）+ docs/images 真实截图（总览、S03 证据链、S09 反证、实时总览）+ Quality gates/运维入口。版本 1.3.0；规则/场景/正式 artifacts 未变（rule v2，R3 48 runs/873 断言/commit a3f1500 仍为最新规则实测记录）。
- **仍未解决（不假装解决）**：仓库 private/个人信息待用户决定；scenarios.py 1,724 行单文件、无 mypy/pyright/属性测试、无 shellcheck 全量；CI 无法自动启动真实 VM 验收；覆盖率总体 44%；prune 只清旧 probe、未启用定时任务；外部正式模板/通知/截止仍待确认。


### 10.6 v1.4.0 UI/UX 全面重构与真实浏览器验证（21:20 后）

- **触发与设计复盘**：用户要求继续深度优化 UI 布局、颜色配比、展示内容与功能模块。v1.3 界面虽可用，但存在通用浅蓝灰模板感、无持久导航层级、总览缺乏“现在健康吗”的叙事、时间趋势缺失、修订历史/搜索/回放播放未暴露、每 2 秒整页重绘打断阅读与点击、移动端基础薄弱等真实问题（详见 docs/development/UPGRADE5.md 第 1 节）。本轮只改 UI/前端契约与 /api/overview 的 version 字段，不改规则/场景/正式验收。
- **视觉与布局**：重设计为「暖色编辑台 × 深林侧栏」：252px 深海松林侧栏（#0c201c→#081512）配暖象牙纸面（#f2eee5）与米白卡片（#fffdf8），主青绿 #0b766c，语义绿/琥珀/绯红/蓝/紫；衬线标题 + 等宽数据；深/浅两套 CSS 变量主题（localStorage 持久化）。5 个持久视图：态势总览 / 事件时间线 / 配置版本 / 故障分析 / 只读回放；顶部上下文栏含面包屑、实时同步/暂停/回放冻结指示、模式/规则/采集器 pill、时钟、主题、暂停、刷新。
- **总览新内容**：状态驱动 Hero（未关闭故障＞发布异常＞已改未生效＞业务目标异常＞采集异常＞平稳）+ 叙述性说明；4 KPI（业务目标 2/2、配置一致性、未关闭故障、采集链路）；12 栏卡片：四路探测（业务/诊断/生效验证角色区分，候选拒绝为中性预期）、磁盘 vs 运行双版本 + 生效判据 + 最近发布、采集健康（五源/心跳/PID/周期/缺口）、**近 60 分钟系统脉搏 SVG**（/api/metrics 真实分桶：60 槽事件柱 + nginx 错误红点 + 新开故障琥珀点；实测 13,779 事件/60 分钟、峰值 239/分）、故障态势（未关闭 + 最近已解决/重启未确认关闭）、最新 7 条动态。
- **模块新能力**：时间线来源 chips/类型/顺序/60-120-300/实时搜索/展开 payload/增量 prepend 自动刷新（悬停、展开、搜索时暂缓）；配置快照版本卡 + Audit 操作身份 + SHA/mode/uid/gid + 语义 chips + 统一 diff；故障详情新增**证据修订历史 r1/r2**、**重启后未确认关闭**显式提示、检测延迟/候选对比/分数环/理由逐条绑定事件/反证/缺失证据/恢复动作时间线/**下载 JSON**/跳转回放，故障列表签名稳定不再每 2s 重绘；**回放逐步播放**（首/上/播/下/末 + 滑杆 + 850ms 步进 + 焦点 payload），并修复旧实现只拉 200 条——游标分页后 entry 事件 368 条完整回放、static 25 条；快捷键 1–5/P/R/T、回放空格/方向键；skip-link/focus-visible/prefers-reduced-motion、动态文本全部 textContent/文本节点。
- **实测与质量**：VM v1.4.0；make test **78 OK**（root；WSL 76 pass+2 skip）；smoke 11/11；六服务 active；/api/overview version=1.4.0。单测 72→78（+tests/test_web_ui.py 5 项前端合同测试：五视图/模块钩子、无外部资源/无内联脚本、DOM 安全、功能函数、主题/响应式/无障碍 CSS；+overview version 断言）；ruff clean；覆盖率重测总体 44%（4,923 stmts，核心引擎 92% 等不变；UI 由 Playwright 单独验证，不混入 Python 覆盖率）。**真实浏览器 QA（Playwright Chromium 经隧道访问 VM）**：0 error/0 warning；1920×1080、1440×1050、1366×768、1024×768、768×1024、390×844、320×700 全部无页面横向溢出；五视图逐一操作：审计 chip 10 条、搜索 static 30 条、展开 payload、配置角色筛选、故障 r1/r2 切换、下载 inc-entry-1798028493228666.json、回放 368 条播放/暂停/步进、主题切换（浅色 rgb(242,238,229) ↔ 深色 rgb(11,20,18)）、暂停/恢复、键盘切视图。证据 artifacts/quality/ui_qa_v1.4.txt，截图 11 张 artifacts/screenshots/ui-v1.4-*.png，README 用图 docs/images/ui-v1.4/。
- **本轮抓出并修复的真实缺陷**：ev-src 的 probe 类名与 .probe 探针卡 CSS 冲突（131 误匹配→4 个探针）；脉搏图桶时间戳换算多乘 1000 导致 0 柱（修复后 60 柱/真实数据）；查看旧 revision 时 API 返回所选版导致 r1 误标“最新”（改用排序后的 inc.revisions）；每 2s 重绘使故障列表/时间线点击被 DOM detach（故障签名稳定 + 时间线增量 prepend + 悬停/展开/搜索暂缓，复测 DOM 稳定可点击）；390px 侧栏 min-content 撑到 490px（min-width:0 修复，390/320 全视图无溢出）；规则 id/recent 时间截断与总览卡片行高留白修复。
- **边界/未做**：Playwright 实测由开发侧脚本完成，未纳入 CI（CI 只跑离线合同测试/lint；完整浏览器 CI 需装 Chromium）；搜索仅限已加载最近 N 条，非全库检索；回放固定 850ms/步、wide 窗口上限 1600 条；无虚拟列表/多语言/打印样式/外部可用性测试；最终审美仍需人眼确认（截图已提供）。仓库 public/邀请老师、正式模板/通知/截止、原计划书凭据仍待用户确认。


### 10.7 v1.5.0 更深一层：真实浏览器 CI、全库搜索、深链路由、打包/类型/覆盖率门禁（21:50 后）

- **再次研判（不把 v1.4 当终点）**：专家会继续追问——浏览器测试仍不在 CI；搜索只过滤已加载 120 条；刷新/后退丢视图、无深链；时间线结果不能导出；wheel/sdist 未验证；无类型检查门禁；覆盖率无 CI 失败阈值；社区健康文件缺失；scenarios.py 架构债未量化。本轮按“能落地的落地、不能的写清 P0/P1/P2 路线图”处理（docs/development/UPGRADE6.md）。
- **产品能力**：① **服务端全库搜索 GET /api/events?q=**：payload_json/kind/source/service/source_id/event_id 字面 substring（instr，%/_ 非通配符），可与 source/kind/时间/游标/tail 组合，q 回显、>120 字符 422；UI 搜索 320ms 防抖、/ 聚焦、Esc 清空、结果仍遵守条数上限；fixture 中最新 120 条全为 probe，搜 audit 命中 10 条历史 audit 事件。② **hash 深链路由**：#/overview、#/timeline、#/snapshots/<id>、#/incidents/<id>、#/replay/<id>；pushState/popstate 后退有效，刷新/直达可恢复；修复回放深链初始自动滚动。③ **时间线导出 JSON**（当前结果 + 过滤条件 + 导出时间，客户端 Blob，无写接口）。④ 搜索请求竞态修复：E2E 发现旧的无过滤响应晚到会覆盖新搜索结果 → loadEvents 加 eventsReqSeq，过期响应丢弃（真实 bug，非理论）。
- **Playwright E2E 进 CI（新 job ui-e2e）**：scripts/ui_e2e.py 用真实 VM reboot 后 DB 快照 artifacts/upgrade3/reboot_after.sqlite3（528 events、4 snapshots、2 incidents×2 revisions、20 evidence、1 action）临时复制；仅刷新 collector_heartbeat 时间戳；标准只读 Handler 随机 loopback 端口；无 VM/root/网络。**51 项断言全过**（WSL 本地 Chromium 161）：overview 结构/版本/采集存活；timeline 120 行/服务端 audit 搜索 10 行/展开/导出下载；snapshot 深链；entry 故障深链/boot_changed 提示/5 理由/r1 不误标最新/r2/JSON 下载；static 深链/候选/恢复动作；push/back；回放深链 368 条/冻结/播放推进/暂停保持/next+1；主题/暂停/键盘/斜杠；390px 五视图无溢出且侧栏非 sticky；console 0 error、page error 0、API>=400 0；8 张截图由 CI artifact 上传。
- **质量门禁**：① **离线单测 78→79**（test_api_cli.test_event_search_full_history：payload 命中、字面 %、空结果、listen_changed、q+source+kind AND、q 长度 422）；前端合同测试增强（routing/search/export hooks）；VM root **79 OK**、smoke 11/11、六服务 active。② **覆盖率 45%**（4,931 statements / 2,725 missed；engine 92%、storage 85%、snapshots 87%、server 74%、overview 79%）；CI/Makefile 新增 --fail-under=44 门禁。③ **打包**：python -m build 生成 sdist/wheel；断言 wheel 含 3 个 static 文件 + console entry；安装 wheel 后 linuxtrace --version；PEP 639 license 清理。④ **mypy 渐进门禁**：首次 145 错误/7 文件 → 修复核心 41 项（server 20/restore 10/snapshots 7/cli 2/timeutil 1/storage 1）→ mypy 31 文件 Success；唯一豁免 lab/scenarios.py 104 项（动态 ctx）写入 overrides 并在 docs/TYPECHECK.md 追踪；不宣称全量 strict。⑤ **社区健康**：CODE_OF_CONDUCT、bug/feature issue 模板、PR 模板、Dependabot（pip+actions）；docs/TESTING.md 四层验证与限制、UPGRADE6 深度研判与路线图。
- **仍未解决/路线图（详见 UPGRADE6 §5）**：P0 = live VM 验收进 CI（需自托管 VM runner）、scenarios.py 1.7k 行拆分 + 类型化 + R4 验收；P1 = 覆盖率继续提升、E2E 加 axe/多浏览器/像素基线、类型 strict 化；P2 = Release 自动化/PyPI/容器/SBOM、CodeQL/OSV 安全扫描、搜索 total/分页/虚拟滚动、i18n/打印；外部 = 仓库 public/邀请老师（当前 private 含个人信息）、正式模板/通知/截止、计划书凭据。规则/场景/验收未变：rule v2，R3 48 runs/873 断言（a3f1500）仍是最新规则实测记录。


### 10.8 v1.6.0：全包类型零豁免、R3 记录回放门禁、双浏览器 E2E 与 Release 自动化（22:20 后）

- **mypy 全包零豁免**：v1.5 仍豁免 lab/scenarios.py 104 项；本轮为 ScenarioContext 增 latest_snapshot/require_snapshot/require_incident 非 Optional 包装、wait_* 返回类型、Optional 注解、restore 接受 snapshot_id: str | None 并结构化拒绝空值、清理 CSV/备份变量遮蔽等，**104 项全部修复并删除 [tool.mypy.overrides]**；mypy 报 **Success: no issues found in 31 source files**，无 type: ignore/模块豁免；仍未 loose strict（tests/scripts 未纳入、ignore_missing_imports=true），边界写入 docs/TYPECHECK.md。行为验证：91 tests OK、ruff clean、R3 replay 48/48 与 33/33 一致。
- **R3 记录回放门禁（把真实验收数据变成 CI 回归资产）**：新增 scripts/verify_runs.py：读 48 个 R3 run 的真实事件日志（45 live events.jsonl + S12 场景按实际证据源用 tests/fixtures/port-change-no-audit.jsonl），每 run 用同一规则引擎 replay 两次断言确定性；从 actual.json observations 递归提取 33 个带 candidate/score/classification 的结论并逐一比对。实测 **runs=48, events_replayed=2,538, recorded_candidate_pairs=33, failures=0**；接入 Makefile replay-check 与 CI offline-checks（artifacts/quality/replay_runs_r3.txt）。它让规则/引擎回归在无 VM 的 CI 即刻暴露；但不能证明真实采集/恢复链路，live VM acceptance 仍是 P0。
- **测试与覆盖率**：新增 tests/test_replay_engine.py 5 项（缺 audit 回放/listen_port_changed 100 strong/顺序无关/完整 audit 不改排序/payload_json 混合/损坏输入）与 tests/test_cli_commands.py 7 项（status/events/incidents/replay 的人类与 JSON 输出、过滤、prune 预览及 root/参数守卫、restore not_found、action 非 root、坏配置）；单测 **79→91**（WSL 89 pass+2 skip；VM root 见 §10.8 验证回填）。覆盖率 **45%→48%**（4,949 statements/2,584 missed）；replay 100%、CLI 30%→68%、engine 92%、storage 85%、snapshots 87%、server 74%；gate 44→**47%**。未用 exclude。
- **E2E 双浏览器 + 无障碍**：scripts/ui_e2e.py 支持 LT_E2E_BROWSER（chromium/firefox/webkit）；新增 6 项 DOM 无障碍审计（zh-CN lang/单一 h1/main landmark、skip-link→#main、导航 aria-label 与主题按钮名称、全部按钮/链接可访问名称、全部 input/select 有 label、18 类关键文本 computed WCAG AA 对比度）；新增 sr-only h1/.sr-only；调深浅色 muted #66736b→#5c6861（canvas 5.03:1/surface 5.73:1）与 faint #748078→#626e66（4.60/5.24:1）；修复 E2E 正则 raw string 的 Python SyntaxWarning。实测 **Chromium 57/57、Firefox 57/57，console 0/page 0/API 0**；CI ui-e2e 同时安装并运行两浏览器。未做 axe 全量、WebKit、像素基线、色盲/读屏人工测试（已列边界）。
- **Release 自动化**：新增 .github/workflows/release.yml（tag v* 触发）：校验 tag==v+__version__ → build sdist/wheel → scripts/export.sh 脱敏导包 → 复制 ASCII 名 PDF/DOCX + SHA256SUMS.txt → gh release create --generate-notes 上传全部资产。v1.6.0 tag 首次实跑验证（见 §10.8 验证回填）；导出脚本同步复制 release.yml/dependabot.yml；check_repo 增 UPGRADE7/release.yml/verify_runs.py 且校验全部 workflow YAML。
- **仍未解决（UPGRADE7 §5）**：P0 = live VM 48-run 验收进 CI（需自托管 VM runner；本轮 replay gate 为离线补偿而非替代）、scenarios.py 仍 1.7k 行单文件（已全包类型干净，拆分更安全；计划 Protocol+按家族拆分后跑 R4）；P1 = 覆盖率 48% 仍低（restore/collector/journal/lab）、类型非 strict、E2E 仍缺 axe 全量/WebKit/像素基线/性能预算；P2 = PyPI/Docker/SBOM、CodeQL/OSV（private 计划限制待确认）、搜索 total/分页/虚拟滚动、i18n/打印；外部 = 仓库 private 含个人信息、正式模板/通知/截止、原计划书凭据。规则/场景/acceptance 未变：R3 48 runs/873 断言（a3f1500）仍最新规则实测记录；本轮回放门禁持续验证其结论。


### 10.9 v1.7→v1.8：现代企业控制台重设计 → 反过度设计收敛与新生可用性（23:00 后）

针对旧界面“太次”的反馈，v1.7 先做系统级重设计：240px 近黑侧栏 + #f5f6f8 冷中性画布 + 纯白卡片/1px 细边/极轻阴影；靛蓝 #4f46e5 唯一强调，语义色仅小面积图标块/pill；自托管 Inter Variable（48KB）+ JetBrains Mono Variable（40KB）（SIL OFL，@font-face/preload/静态 allowlist/wheel 断言），标题无衬线、数字 tabular-nums；重做 Hero/KPI/纯白 probe tiles/配置双版本/采集链路/**区域+折线 SVG 活动图**/行式列表/时间线/快照/故障/回放/中性 slate 暗色主题。随后按“不要花瓶、只做实战有用、新生也要用得舒服”做 v1.8 减法审计（UPGRADE9）：**删除**刚加的 Command Palette（5 页面+已有快捷键足以覆盖，整块 HTML/CSS/130 行 JS/4 项 E2E）、假 Workspace chip、全站英文 eyebrow、侧栏重复采集卡/计数、modePill、顶栏时钟、面包屑品牌重复、Hero kicker/光晕、键盘提示；**重排**总览为故障态势+最近动态优先（首屏 y≈335；hero 136→111px、页面 1436→1353px）；**说人话**：候选中文主标题（Nginx 监听端口变更/后端进程停止…）保留 raw id 小字、理由行中文解释优先并把 rule/event 降为第二行 meta、Audit 身份解释登录/有效用户、快照角色与动作时间线加中文；侧栏一行真实上手提示（sudo make scenario CASE=S03）；刷新按钮不再占唯一主 CTA；代码 −15.6KB（HTML −15.8%/CSS −11.1%/JS −7.1%）。真实 VM 复查又抓到并修复 **动作时间线 [object HTMLElement] 显示 bug**（字符串拼接 DOM 节点；E2E fixture 未断言动作文案而漏过），新增回归断言。实测：E2E 当时 E2E 60 项 × Chromium/Firefox 全过（a11y/对比度 0 违规）、91 单测、48% 覆盖（v1.9 见 10.10）、mypy 零豁免、R3 回放 48/48；新截图 docs/images/ui-v1.8/ 8 张，docs/images/ui-v1.7/ 保留历史对比。边界：未做真实新生用户研究/像素基线/axe 全量/WebKit；Inter 仅 Latin、中文走系统字体；报告 30 页；P0（live-VM 验收进 CI、scenarios 拆分）未变。

### 10.10 v1.9.0：证据可信度、全视图无障碍与测试深度（12-24 上午）

回到真实 VM 数据（一次端口改动后 4 条故障：2 条 listen_port_changed 100、2 条 0 候选瞬态）做三项深化：① **同时间窗关联故障**：故障详情列出 ±15s 内其他故障（中文标题+状态+中文候选/分数），点击打开并同步列表/hash；明确“可能同一根因”，不伪造后端合并、不改规则，无同窗时不渲染；真 VM 上一条带候选根因立刻带出另外 3 条。② **零候选不再显示伪 0/100**：时间条/列表/mini 卡改为“未生成达到门槛的候选（证据不足，不等于系统正常）”，解释两类常见原因并引导回放原始事件核对。③ **E2E 全五视图 a11y+WCAG AA 扫描**：对每个视图所有可见文本按实际背景算对比度并查控件可访问名/表单 label（共 539 控件）；抓到并修复 3 个真问题——KPI 彩色 ● 文本→CSS 圆点、banner 图标白字亮底 2.62:1→深底、回放当前行 faint 时间戳 4.39→muted；现五视图 0 违规。④ **测试 91→114、覆盖率 48→52%**（4,949/2,399；journal 100%、timeutil 100%、state 98%；新增 timeutil 8、journal-tail 5、state-generation/ports 10），门禁 47→50（CI 与 Makefile 都真正执行；修正 Makefile 此前缺少 --fail-under 与 CI 过时文案 mypy “gradual/exempt”/E2E 57 项）；E2E 60→67 × Chromium/Firefox（关联展示+点击、5 视图扫描）。真 VM 截图 ui-v1.9-incidents / ui-v1.9-incident-zero-candidate。边界：规则层未合并/未改瞬态开故障语义；无真实新生用户研究、无 axe 全量；P0 未变。


## 参考资料

（网页均由 Chrome 保存为 MHTML，位于 references/mhtml/；编号与正文一致，访问日期 2026-12-23）

1. Controlling nginx — https://nginx.org/en/docs/control.html — nginx-control.mhtml（43,930B）
2. Command-line parameters（nginx -t/-c/-p）— https://nginx.org/en/docs/switches.html — nginx-switches.mhtml（36,887B）
3. inotify(7) — https://man7.org/linux/man-pages/man7/inotify.7.html — inotify-man7.mhtml（77,927B）
4. auditctl(8) — https://man7.org/linux/man-pages/man8/auditctl.8.html — auditctl-man8.mhtml（68,573B）
5. libbpf Overview — https://docs.kernel.org/bpf/libbpf/libbpf_overview.html — libbpf-overview.mhtml（204,201B）
6. BPF ring buffer — https://docs.kernel.org/bpf/ringbuf.html — bpf-ringbuf.mhtml（201,309B）
7. journalctl(1) — https://www.freedesktop.org/software/systemd/man/latest/journalctl.html — journalctl-man.mhtml（107,435B）
8. Ubuntu 24.04 (Noble Numbat) — https://releases.ubuntu.com/24.04/ — ubuntu-24.04-releases.mhtml（30,140B）

完整来源/用途/阅读清单见 docs/REFERENCES.md。归档方式：Chrome 内核 CDP Page.captureSnapshot 保存 MHTML（From: <Saved by Blink> / Snapshot-Content-Location），非改扩展名。

## 附录：交付物与证据索引

| 交付物 | 路径 |
|---|---|
| 源码 | /home/lh034/LinuxTrace（Windows D:\LinuxFinal\LinuxTrace）；src、bpf、configs、deploy、tests、scripts、Makefile、README |
| 正式验收（R3） | artifacts/runs.csv（48行，commit a3f1500，rule v2，873 断言）；artifacts/runs/<run_id>/（48 dirs；events.jsonl、assertions、expected/actual、commands、metrics、probes、db.sqlite3、restore-backups）；artifacts/upgrade3/（整机 reboot 前后证据与 DB 备份） |
| 汇总/对照 | artifacts/SUMMARY.md（R3）；artifacts/bpf/summary.json（R3）；artifacts/bench/bench_20261223-064413.csv（v1）+ bench_20261223-091621.csv/summary（v2）；artifacts/perf/lookback_profile_*.json；artifacts/bpf/upgrade_cgroup_refresh/；artifacts/upgrade3/；artifacts/quality/{coverage,ruff,repo-check,tests,prune_live_copy}.txt；GitHub Actions run 51337304408 |
| 截图 | artifacts/screenshots/ 15张；参考 references/mhtml/ 8份 |
| 文档 | README、AGENTS、LICENSE、CONTRIBUTING、SECURITY、CODE_OF_CONDUCT、CHANGELOG、pyproject.toml、docs/{API,OPERATIONS,COVERAGE,UPGRADE4,UPGRADE5,UPGRADE6,UPGRADE7,TESTING,TYPECHECK,WORKLOAD,EXPERIMENTS,DESIGN,UPGRADE2,UPGRADE3,UPSTREAM,DEMO,REFERENCES,PROGRESS}；UPGRADE2–7 为迭代审查记录；docs/images/ui-v1.4/ 9 张界面截图；.github/{workflows/ci.yml,workflows/release.yml,dependabot.yml,ISSUE_TEMPLATE/*,PULL_REQUEST_TEMPLATE.md} |
| 复现 | sudo make setup；make doctor/smoke/test（114 单测）；make lint/typecheck/syntax/repo-check/replay-check/coverage/e2e/check；sudo make acceptance REPEAT=3（S01–S16×3=48 runs）；make bpf-test/profile-live/benchmark/report/export；linuxtrace prune --older-than-days 7 --dry-run；E2E 报告 artifacts/ui-e2e/e2e-report.txt + e2e-report-firefox.txt（各 67/67）；R3 回放 artifacts/quality/replay_runs_r3.txt（48/48, 33 对）；真实 VM QA artifacts/quality/ui_qa_v1.4.txt |
| GitHub | https://github.com/kakalalaww/LinuxTrace （private）；CI v1.6 三 job（offline-checks/ui-e2e/bpf-object-build，ui-e2e 跑 Chromium+Firefox）；Release workflow（tag v* 自动 build+export+checksums+gh release create）；topics/描述；Release v1.3.0–v1.6.0；CODE_OF_CONDUCT、issue/PR 模板、Dependabot |
| 待办 | 正式 .doc 模板套用、当前通知/截止确认、.rar 打包、报告页数复核 |
