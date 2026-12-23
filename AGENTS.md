# LinuxTrace 开发纪律与工作约定（AGENTS）

> 本文件是 LinuxTrace 项目的施工纪律，所有参与者（人/Agent）在改动前先读；与计划书冲突时，以教师最新正式通知为准，并在 docs/PROGRESS.md 记录。

## 1. 目标与范围

- 目标：交付《Linux 管理与应用》期末大作业——LinuxTrace：基于 Linux Audit、inotify/快照、服务/端口/HTTP 探针、日志与可选 eBPF 的配置变更追踪与故障关联分析系统。
- 实验环境：Ubuntu 24.04.5 LTS VM（192.168.41.159，主机名 lh034；2 vCPU / ~7.7 GiB / 19G root）。计划书的 4 vCPU/40GB 只是建议，不当作实测。
- 规范文件：`docs/PROGRESS.md`（真实进度）、`docs/DESIGN.md`（架构/规则/数据表）、`docs/UPSTREAM.md`（来源/许可/复用边界）、`docs/EXPERIMENTS.md`（场景、真实结果、失败样本、口径）、`docs/WORKLOAD.md`（功能→文件→测试→证据→截图）、`docs/DEMO.md`、`docs/REFERENCES.md`。
- 不把任何计划、样例、估算写成实测结论。所有分数/耗时/性能/通过率必须能回溯到 `artifacts/` 原始文件。

## 2. 真实数据与证据等级（强制）

每次报告/进度必须标记：
- **已实现**：代码在仓库中并有自动化测试；
- **已在真实 VM 验证**：在 192.168.41.159 上由实际采集/服务产生的运行结果（evidence 路径、run_id、命令、退出码）；
- **仅离线测试/回放**：只经过临时目录、fixture 或 WSL 单元测试；
- **待验证/未完成**：必须如实标注。

禁止：手写/拼接/改数值冒充真实运行；用计划阈值冒充实测；把离线回放当性能实测；把第三方依赖/工具行数算个人贡献；把未运行的命令写成已通过。

## 3. 开发与提交纪律

1. 仓库根：`D:\LinuxFinal\LinuxTrace`（WSL 路径 `/mnt/d/LinuxFinal/LinuxTrace`）；VM 部署副本：`/opt/linuxtrace`；工作副本：`/home/lh034/LinuxTrace`。
2. 开发流程：先写最小实现 → 本地/WSL 离线测试 → 同步/部署到 VM → 真实场景验证 → 保存 artifacts → 更新 PROGRESS → Git 提交。失败也记录。
3. 每个 commit 只做一个内聚主题；message 写清：`feat/fix/docs/test/devops(scope): summary`。禁止无说明的大杂烩提交；不重写/伪造历史。
4. 每次工作结束（或阶段切换）在 `docs/PROGRESS.md` 追加：时间（Asia/Shanghai + UTC）、做了什么、改动文件、命令、真实结果/退出码、证据路径、失败/受阻、下一步。至少每个里程碑一次。
5. 测试优先：核心纯函数（解析、去重、状态机、评分、路径校验、恢复失败）必须有离线单测；真实场景必须留 run 目录。每修一个缺陷补回归测试。
6. 不直接在 VM 上“即兴改代码不落库”；任何 VM 上的脚本/配置修改都同步/记录到仓库。
7. 运行 ID 格式：`<YYYYMMDD-HHMMSS>-<case>-r<repeat>-<rand4>`，所有 artifacts 写入 `artifacts/runs/<run_id>/`。
8. 每个场景必须：`setup → baseline → action → observe → assert → cleanup`；清理失败要停后续并写明人工恢复步骤；所有临时进程记录 PID+启动时间，只清理本项目资源。
9. VM 变更范围：只动 `/etc/linuxtrace-lab`、`/var/lib/linuxtrace-lab`、`/var/lib/linuxtrace`、`/run/linuxtrace-lab`、`/var/log/linuxtrace-lab`、`/etc/linuxtrace`、`/opt/linuxtrace`、本项目 systemd 单元（`lt-*`/`linuxtrace-*`）与审计规则 key `linuxtrace_lab`；**禁止**动宿主机、SSH、防火墙、系统现有业务/审计策略。禁止停系统 auditd；禁止杀掉未知进程。
10. 凭据：VM 明文口令只存在于本地管理员临时文件（`~/.lt_vm_pass`，chmod 600）与原始计划书；**不得**写入仓库、脚本、报告、日志、截图、导出包。提交前全仓 grep 检查。
11. 备份/回滚：改配置前先有快照；恢复必须 preview → confirm；恢复失败要回滚并保留现场；不覆盖用户已有文件。
12. 端口/路径归属：实验实例为独立 Nginx（非发行版默认实例），端口 18080/18081/19090/18765；启动前确认端口归属；仅清理本项目创建的进程/单元。
13. 代码风格：Python 3.12 标准库优先、无强制第三方依赖；subprocess 一律数组参数，禁止把用户输入拼 shell；Web 只读、仅本机监听、输出转义；日志/导出脱敏。
14. 页面与文档：中文界面；UTC 存储、界面标注 Asia/Shanghai；状态不仅靠颜色，还配文字；截图保留真实时间/服务名，关闭无关终端与凭据。
15. 事实口径：实测 VM 为 Ubuntu 24.04.5、6.8.0-163、2 vCPU、7894 MiB、19G root（可用约 10G）；计划建议值不写成实际。
16. 范围管理：P0 主线优先（真实采集→关联→恢复→证据包→可复现实验→文档/报告）；eBPF/基准/装饰性 UI 可降级但必须诚实标注。已开工后若时间不足，按计划 L346 的削减顺序：主题美化 → 多服务扩展 → 额外图表；保留审计、状态判定、反例、复现实验。

## 4. 里程碑与状态

见 `docs/PROGRESS.md` 顶部；阶段 M0–M6 按计划书第 08 节，但以实际时间为准。

## 5. 当前环境事实（只读实测，2026-12-23）

- VM：192.168.41.159；lh034；Ubuntu 24.04.5 LTS；6.8.0-163-generic x86_64；2 vCPU；7894 MiB；19G root（余约 10G）；UTC；sudo 可用；PID1 systemd。
- 2026-12-23 13:48 CST 已安装：nginx 1.24.0、auditd 3.1.2、python3-venv、python3-pip、gcc 13.3、clang 18.1、libbpf-dev 1.3.0、sqlite3 3.45.1；已禁用发行版默认 nginx.service；auditd active（enabled 1, failure 1? 需复核）。
- BTF 可读；tracefs 挂载；sys_enter_bind / sys_exit_bind 存在；unprivileged_bpf_disabled=2；bpftool v7.4.0。
- 项目运行数据路径尚未建立（由部署脚本创建）。

## 6. 协作约定

- 若多个 Agent 并行：各自只改自己写作用域中的文件；共享任务先 claim；接口/数据模型变更先写 DESIGN 并在 PROGRESS 记录。
- 主负责人（root/lead）负责最终集成、审查 diff、跑验收与对外口径。
