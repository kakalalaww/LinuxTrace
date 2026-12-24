# 上游来源、复用边界与许可证（UPSTREAM）

## 1. 结论：原创实现 + 系统组件复用

LinuxTrace 业务代码（Python、C/eBPF、前端、测试、脚本、文档）为本项目自编；没有 fork 或复制第三方业务仓库源码。计划书给出的 etckeeper/Wazuh/osquery/watchdog/Cockpit 只作为设计参考（尤其借鉴「配置版本管理/文件监控/主机状态查询」思路），未搬运其代码。系统与库仅作为运行时依赖（发行版包或 libbpf 头文件/动态库）。

## 2. 候选方案对比（计划要求至少两个）

| 候选 | 可借鉴 | 不采用为底座的理由 |
|---|---|---|
| etckeeper | git 驱动的 /etc 版本管理、提交钩子 | 只做版本管理，没有运行侧生效/端口/探针/故障关联；依赖 git，演示场景需额外拼装 |
| Wazuh / osquery | 文件完整性监控、主机审计状态查询、安全告警 | 体量/部署重，偏主机安全与查询；课程要求 4 节课以上、单 VM，全量 fork 会喧宾夺主且难以解释自编贡献 |
| watchdog（Python） | 目录事件监听 | 仅作为 inotify 设计参照；本实现用 ctypes 直接接 inotify，避免额外依赖并严格过滤白名单 |
| 自编 LinuxTrace（采用） | 借鉴上述思路，自己实现受控快照+证据链+可解释规则+恢复 | 单文件、stdlib 优先、可在 2 vCPU VM 复现；核心贡献（规则、反例、恢复、实验）可解释、可测 |

## 3. 运行时依赖与复用边界

| 组件（VM 实测版本） | 用途 | 来源/许可证（以发行版包为准） | 我们是否改源码 |
|---|---|---|---|
| Nginx 1.24.0 (Ubuntu) | 被观测的独立反向代理实例 | 上游 nginx.org，BSD-2-Clause（Ubuntu 包版权文件 /usr/share/doc/nginx/copyright） | 否；只写配置，不改 Nginx 源码 |
| auditd/auditctl/ausearch 3.1.2 | 内核 Audit 事件落盘 | Linux Audit 用户态工具，GPL-2.0（见 /usr/share/doc/auditd/copyright） | 否；只加本项目 key 的目录规则，不接管系统策略 |
| systemd / journald | 服务管理与日志 | LGPL-2.1（系统组件） | 否；只增 lt-*/linuxtrace-* 单元 |
| libbpf 1.3.0 / 头文件 bpf_helpers.h | 加载 eBPF、ring buffer、tracepoint attach | libbpf，LGPL-2.1 或 BSD-2-Clause 双许可（见 /usr/share/doc/libbpf1/copyright） | 否；只 include 头文件、链接 -lbpf |
| bpftool v7.4.0（linux-tools） | 生成 skeleton（bpftool gen skeleton） | Linux 内核 tools，GPL-2.0 | 否 |
| clang 18.1.3 / LLVM | 编译 BPF 目标文件 | Apache-2.0 with LLVM-exception | 否 |
| gcc 13.3 / make | 构建 userspace loader | GPL-3.0 / GPL-2.0 | 否 |
| Python 3.12.3 标准库（sqlite3/http.server/unittest/difflib/ctypes/zoneinfo/subprocess…） | 全部后端、采集、分析、Web、测试 | PSF License；SQLite public domain | 自编代码使用标准库，不 vendor 第三方 Python 包 |
| 浏览器/前端 | 原生 HTML/CSS/JS | 自编；无 CDN、无第三方 JS 库 | 是（自编） |

- 我们的自编代码：src/linuxtrace/**（Python，约 5k+ 行）、bpf/bind_trace.bpf.c + bind_trace.c + bind_trace.h、tests/**、scripts/**、deploy/** 等；详见 docs/development/WORKLOAD.md 的逐文件统计。
- 没有将上游源码/整仓复制进项目；未修改上游源码，因此无 fork diff 交付。许可证说明仅列依赖，不把第三方行数算作个人贡献。
- 明确署名/引用：Nginx 官方文档（控制/信号）、Linux man pages（inotify、auditctl）、systemd journalctl、libbpf 文档、BPF ring buffer 文档、Ubuntu 24.04 镜像；详见 docs/REFERENCES.md 与实际 .mhtml 归档。
- eBPF tracepoint 上下文结构依据本机 /sys/kernel/tracing/events/syscalls/sys_{enter,exit}_bind/format 实测字段偏移编写，不是复制 BCC 样例；skeleton 由 bpftool 自动生成（生成物不入库，make bpf-build 重现）。
- S12 离线 fixture 来自本项目 S03 真实运行 events.jsonl，删除 source=audit 后导出（原始生成过程可复算）；测试 helpers 的合成事件只用于离线单测，不混入 VM 实测 artifacts。

## 4. AI 辅助范围声明（如实披露，待按老师口径调整）

本项目由用户授权 AI 编程助手（DeepSeek Harness / Agent Teams）参与分析、编码、文档与实验运行；全部真实运行发生在用户指定的课程实验虚拟机 192.168.41.159 上，原始事件/日志/DB 备份在 artifacts/ 可复查。计划书 L146 声称「教师允许 AI 辅助」在作业 PDF 中没有依据：**提交前必须向老师确认课程对 AI 辅助/开源复用的具体政策并按要求披露；若不允许，请如实说明工具使用范围，避免以 AI 生成内容冒充完全手写。** 所有外部资料须按作业要求用 Chrome 保存 .mhtml / 图片 / 扫描 PDF。
