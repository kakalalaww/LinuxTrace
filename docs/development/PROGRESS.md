# LinuxTrace 工作进度档案（PROGRESS）

> 真实记录，不补写历史。时间：Asia/Shanghai（UTC 同时标注，必要时）。工作目标与纪律见 [AGENTS.md](../AGENTS.md)。
>
> 状态标记：✅ 已完成/验证 ｜ 🟡 进行中/部分 ｜ ⛔ 未开始/受阻 ｜ ❌ 失败并保留原因
>
> 证据等级：**[已实现]** = 代码+离线测试；**[VM实测]** = 192.168.41.159 真实运行；**[离线]** = WSL/临时目录/fixture；**[待验证]**。

## 当前状态板（最近更新：2026-12-23 13:55 CST / 05:55 UTC）

| 里程碑 | 状态 | 说明 |
|---|---|---|
| 研判/方案 | ✅ | 2026-12-23 13:35–13:45 完成文件研判 + VM 只读体检；详见 ../LinuxTrace_综合研判报告.md |
| M0 仓库/上游/环境/独立服务 | 🟡 | 纪律/目录已建；VM 依赖已装（13:48 CST）；Nginx/后端/单元待部署 |
| M1 最小 CLI 演示 | ⛔ | 待实现 |
| M2 Audit/版本/日志/持久化 | ⛔ | 待实现 |
| M3 关联/故障生命周期/恢复保护 | ⛔ | 待实现 |
| M4 Web/CLI/证据导出 | ⛔ | 待实现 |
| M5 eBPF 增强与对照 | ⛔ | 环境能力已核实；源码/实验待做 |
| M6 复现/性能/文档/打包/报告 | ⛔ | 待做 |

## 记录（倒序或顺序追加；包含失败与修正）

### 2026-12-23 13:35–13:45 CST（05:35–05:45 UTC）— 研判与环境只读体检
- 阅读 PDF（2 页，25-26-1，须确认当前 24 级通知/模板）与计划书（748 行）；生成 ../LinuxTrace_综合研判报告.md。
- 只读登录 VM：Ubuntu 24.04.5 LTS；6.8.0-163-generic；x86_64；2 vCPU；7894 MiB；root 19G 余 11G；UTC；auditd/nginx/gcc/clang/pip/sqlite3 未装；BTF、sys_enter_bind、sys_exit_bind、CONFIG_AUDIT/BPF 能力在；apt 缓存 99 deb/174MB；无项目目录/用户/单元。
- 未改 VM，仅新增研判报告。

### 2026-12-23 13:46–13:48 CST（05:46–05:48 UTC）— 开发纪律与远程自动化
- 创建本仓库目录树、AGENTS.md、.gitignore；准备 Git 归档。
- WSL 生成专用 SSH key ~/.ssh/lt_ed25519 并加入 VM ~/.ssh/authorized_keys（仅本次自动化用）；口令仅保存于 WSL ~/.lt_vm_pass (600)，不入库。
- 写 WSL 管理脚本 ~/lt_vm_exec.py（非仓库内）：SSH 上传临时脚本并以 sudo -S bash 执行；不把口令写进命令/输出。

### 2026-12-23 13:48 CST（05:48 UTC）— M0：VM 依赖安装
- 命令：`wsl ... python3 /home/lh123456/lt_vm_exec.py --sudo /mnt/d/LinuxFinal/.dev/install_deps.sh`（退出码 0）。
- 结果：nginx 1.24.0、auditd 3.1.2(active)、python3-venv、python3-pip、gcc 13.3.0、clang 18.1.3、libbpf-dev 1.3.0、sqlite3 3.45.1 安装完成；发行版默认 nginx.service 已 disable --now；bpftool v7.4.0 既有；根盘 available 约 9.9G。
- 环境事实校准：auditctl -s 显示 enabled=1 failure=1（待复核 auditd 状态/规则配置）；当前监听仅 22/53。
- 下一步：deploy 脚本建用户/目录/单元/独立实验实例；随后核心包。

### 2026-12-23 14:09–14:27 CST（06:09–06:27 UTC）— M0/M1/M2/M3 首轮 VM 实测与 S01–S14 单次通过
- **部署成功**：deploy/setup.sh（root）建用户 lt-nginx/lt-backend/lt-web、目录、venv、配置、audit rules（key linuxtrace_lab，已验证 auditctl -l）、4 个 systemd 单元；独立 nginx 1.24.0 实例（18080→19090）、backend、collector、只读 web 18765 均 active。首次 setup 因 CLI 全局 --config 位置失败，已修为 `linuxtrace --config ... collector run` 并记 20:09 的失败为真实调试记录。
- **真实链路验证**：手工 S03 风格变更（listen 18081）→ inotify 快照 config-0002 + Audit 事件 auid=1000/euid=0/exe=/usr/bin/python3.12 + nginx -t 成功 + HUP 后新 worker/端口迁移 + 2 个业务故障 top=listen_port_changed 100 strong；CLI restore --dry-run/--confirm 经候选 nginx -t、原文件备份、原子替换、重载、新 worker 代际验证成功，两次业务故障 resolved，config-0003（内容=基线）恢复，状态 applied。
- **重要实测修正**：Nginx 收到 HUP 后若新监听端口被占，会在约 2.5–3s 内重试 bind；若在重试窗口内释放占位进程，Nginx 仍可完成迁移（首次 S05 在清理时提前释放导致 2 个瞬时业务故障）。S05 已改为：占位保持超过 4.8s 重试窗口 → 确认旧代际/旧入口健康 → 释放后仍无业务故障 → 再 guarded restore；复跑 27/27 通过。该现象已写入 EXPERIMENTS/DESIGN 素材，是比计划书更细的真实发现。
- **发现并修复**：Web SIGTERM 在 serve_forever 同线程调 shutdown() 死锁，导致 stop 很慢；改后台线程 shutdown 后 stop 约 300ms。collector stop 约 105ms。
- **场景框架**：`src/linuxtrace/lab/scenarios.py`（root，setup→baseline→action→observe→assert→cleanup；artifacts/runs/<run_id>/ 含 environment/commands/events/expected/actual/assertions/metrics/probes/db备份/restore备份等）。验收模式每次 run 前 `reset_operational_state()` 清空运行态 DB/objects/backups/心跳（保留 artifacts 与系统 audit），用独立 run_id；`--no-reset` 留给连续演示。修了若干框架/引擎问题：最新探针查询方向、runtime_evidence bool 化、replay summary 缺 reasons、S14 等待谓词等。
- **S01–S14 单次实测（各独立 reset）**：
  - S01 6/6 pass；S02 17/17；S03 26/26；S04 22/22；S05 27/27（复跑）；S06 24/24；S07 18/18（隔离状态后）；S08 21/21；S09 20/20（bool 修复后）；S10 16/16；S11 12/12；S12 11/11（离线 replay，真实 S03 事件去掉 audit 的 fixture）；S13 13/13；S14 14/14（单次抖动1个失败探针不报故障；持续失败只开1条，恢复3次后 resolved）。
  - 失败样本（均保留于 artifacts/dev-runs 并在本文件记录）：S05 首轮 top=70/100（旧服务存活证据尚未入库即断言，改等待完整证据）；S07 首轮共享 DB 旧场景 config 事件落入 120s 窗口导致多候选/反证（改每 run 独立状态并清理）；S09 首轮 runtime_evidence 0/False 断言、S14 两次框架等待谓词错误。均非数据造假，修复后复跑通过。
- 当前运行态：最后一次 S12 后为基线 config-0001；formal 验收前会把 dev-runs 归档，重跑 ALL×3。
- 下一步：eBPF bind 采集（M5）；正式 acceptance REPEAT=3；Web 截图；文档/报告/交付；Workload 与参考文献归档。

### 2026-12-23 13:55–14:12 CST（05:55–06:12 UTC）— M1 核心代码首版（离线）
- 新建核心包（stdlib-only）：config/timeutil/nginx_semantics/storage/snapshots/actions/restore/correlation.engine/replay/overview/cli；采集器（inotify/audit/nginx error log/journal/probes/state/ports/bpf_tail/collector）；只读 Web API+UI；lab backend/port_holder/nginx 配置渲染；部署脚本与 systemd 单元模板；测试。
- 编写 46 个离线单测：45 passed / 1 skipped（root 恢复被拦截测试在 WSL 非 root 跳过，留 VM 实测）；测试命令 `PYTHONPATH=src python3 -m unittest discover -s tests`。覆盖：配置拒未知字段/越权路径/重复端口；Nginx 语义抽取；快照基线/内容/权限/删除重建/symlink；S03/S04/S05/S06/S07/S08/S09/S14 合成事件；跨 boot/时间边界；Audit/日志/SS/探针解析；恢复保护（篡改对象、symlink、并发、删除、对象缺失、确认必需）；inotify 过滤。
- 状态：**[已实现] [离线通过]**；尚未上 VM 验证真实 Nginx/Audit/systemd 链路。下一步：同步到 VM 并跑 deploy/setup.sh → 真实链路冒烟。

### 2026-12-23 14:27–14:50 CST（06:27–06:50 UTC）— M5 eBPF、M6 基准/文档/UI 修复
- **eBPF 实现/实测**：新增 bpf/bind_trace.bpf.c（sys_enter/exit_bind tracepoint）、bind_trace.c（libbpf loader/ringbuf/cgroup filter/实时时间/lost报告）、bind_trace.h、Makefile；VM clang18 编译成功，链接 lbpf/lelf/lz。实测：S03 捕获 nginx bind 18081 ret=0 success；S05 捕获 5 次 ret=-98 EADDRINUSE（间隔~500ms、pid nginx master、cgroup 匹配）；--all 诊断会看到 systemctl/ss 等非目标 bind，cgroup 过滤有效。已集成 linuxtrace-bpf.service、config enable_bpf=true、collector BpfEventTail、reset 重启 bpf；S03/S05 完整场景在 bpf 开启下通过。
- **真实状态 bug 修复**：重启 collector 后旧 Audit/Nginx 日志重放、journal tail TypeError 的根因是 Store.get_checkpoint 返回外层 {"source","cursor","updated_us"} 而各 tail 直接取顶层；已统一 unwrap 内层 cursor（audit/logs/bpf/journal）。清理运行态 DB 后重启验证无重放/无 traceback；UI 最新事件/计数正常，overview 缺 mode 字段已补，/api/events 新增 tail=1 供实时时间线取最新 N 条（默认保持升序分页）。
- **基准（真实 VM，范围缩短，见 artifacts/bench）**：warmup=3s、measure=12s、repeat=3、concurrency=8、3 组轮换；off rps中位 3409.18/p95 2.57ms/host 152.41%；collector 3234.22/2.68/127.08%，collector CPU 2.75%，RSS 28.96MiB；collector_bpf 3201.30/2.75/124.99%，BPF loader RSS 2.89MiB，CPU 低于 0.01%（显示0.0）；DB增长 off 32KiB/collector ~1.6MB/BPF ~3.0MB，三组错误数 70/89/91（~0.06–0.08% 客户端高连接 churn 错误，基线也有；本轮未做更细分解）。如实报告：负载生成器与 2vCPU 同机竞争近饱和，不能宣称通用性能提升/无损。
- **文档/参考**：README、docs/DESIGN、UPSTREAM、DEMO、REFERENCES、Makefile、deploy/lab_up/down、scripts/doctor/smoke/bpf_test/benchmark/report 完成；用 Chrome CDP 实测保存 8 份 .mhtml 参考（nginx control/switches、inotify7、auditctl8、libbpf overview、bpf ringbuf、journalctl、Ubuntu24.04）到 references/mhtml/。
- **截图/UI**：Playwright 已打开 http://127.0.0.1:18765（Windows SSH 本地转发），1366x768 测试截图已存 artifacts/screenshots/test-overview.png；UI 仍继续做场景截图（正式验收后统一补）。
- 下一步：归档 dev artifacts → 同步 .git 到 VM → 正式 ALL×3（独立 reset、含 eBPF）→ 截图/报告/工作量/导出。

### 2026-12-23 14:50–15:05 CST（06:50–07:05 UTC）— 正式验收 REPEAT=3、界面截图、文档
- **正式验收**：commit 114516c；06:48:18–06:53:36 UTC 在真实 VM 执行 ALL×3（每 run reset 运行态、enable_bpf=true）。**42/42 run pass，0 失败断言，42/42 cleanup ok，断言合计 741/741 通过**。runs.csv 42 行 commit 均 114516c；原始 artifacts 已同步回 Windows artifacts/runs（42 dirs）、artifacts/runs.csv、SUMMARY.md、bpf/summary.json、bench。
- **eBPF 对照**：正式 S03 r3 捕获 nginx bind 18081 ret=0（+恢复 18080 ret=0），missing=[]；S05 r3 捕获 5×ret=-98 errno=98；将同一真实 events.jsonl 去掉 source=bpf 后离线回放，排名/分数不变、仅 missing_sources 加 bpf → 如实结论：eBPF 不提升本实验集 top1/分数，提升证据完整性与解释粒度；bench 中 BPF loader RSS≈2.89MiB，CPU<0.01%显示，额外 DB 增长约 1.4MB/12s。
- **UI/截图**：Playwright（Chrome）通过 Windows SSH 隧道访问 18765；修复 overview mode/rule_version、证据 reasons 的 points/ts_us 归一化、/api/events tail=1（实时时间线取最新 N 条）；旧/新数据、无 undefined 复核。手工演示序列 S02→S03→S05→S09 真实运行并截 15 张正式 1366×768 / 1920×1080 图到 artifacts/screenshots/（基线、S02 未生效、快照+Audit 身份、S03 活动故障/详情、S05 发布失败/详情、eBPF 时间线、S09 反证、历史、只读回放、时间线）；test-overview.png 为测试图已删除/弃用。
- **文档/汇总**：docs/EXPERIMENTS.md（正式 42 run 表、eBPF 对照、bench 表、失败样本、限制）、docs/WORKLOAD.md、README/DESIGN/UPSTREAM/DEMO/REFERENCES 完成；scripts/report.py 生成 artifacts/SUMMARY.md；8 份 MHTML 已入库 references/mhtml/。
- 当前 VM 状态：手工演示后基线 config-0007/运行一致，0 open incidents，4 resolved（演示 DB；非正式 42 runs 数据）。正式 42 runs 保留在 artifacts/runs。
- 下一步（收尾）：报告草稿/Word/PDF 尝试、export 打包、本地/VM worktree 清理临时文件、最终复核提交与交付说明。

### 2026-12-23 15:05–15:15 CST（07:05–07:15 UTC）— 报告草稿、导出、最终提交
- 报告：report/LinuxTrace_实验报告_草稿.md（约 31.9k 字符，含 9 张真实截图）；用 python-docx 构建 DOCX（scripts/build_report_docx.py）并转 PDF 18 页（<30 页，但字体/模板为草稿版；缺 Courier 仅等宽字体提示，不影响中文正文）。PDF/DOCX 已加入 report/。
- artifacts：本地 artifacts/runs 已清为正式 42 dirs（非正式 r1/开发 run 在 artifacts/dev-runs/local-archive；VM 在 artifacts/dev-runs）；artifacts/runs.csv 42 行（commit 114516c），SUMMARY.md/bpf/summary.json/bench 均为正式/实测；screenshots 15 张正式图（test-overview 弃用）；references/mhtml 8 份。
- 代码/文档最终提交 c8093cf（含报告、截图、正式 artifacts、UI evidence normalization、EXPERIMENTS/WORKLOAD/README 更新）；114516c 为正式验收时 commit，之后只有展示层归一化/文档/产物变动（不改变引擎/实测数据）。
- 本地最终检查：compileall OK、node --check OK、unittest 46（45 pass + 1 skip on WSL non-root；VM root 46 OK 早前）；.gitignore 排除 .venv/bpf build/DB备份/restore-backups/exports/dev-runs，正式 events/assertions/截图/报告可复算。
- 导出：scripts/export.sh 生成 artifacts/exports/LinuxTrace_submission_<timestamp>/（1.实验报告、2.参考资料 MHTML、3.项目文件、4.其他 artifacts 42 runs+截图+bench+bpf+runs.csv+SUMMARY）以及同名 .zip/.tar.gz（约 14MB）；导出不含原始计划书/凭据/.venv/.git/build产物/临时身份密钥。最终包以 artifacts/exports/ 最新时间戳为准。
- 结束状态：VM 运行态为手工演示 S02→S03→S05→S09 后的基线（config-0007 内容=基线 sha 6510872…、运行一致、0 open、4 resolved 演示历史；非正式 42 runs 数据），五服务 active；WSL/Windows .dev 临时管理文件待最终清理（含私钥副本，不属于交付）。
- 待向老师/学委确认：当前 24 级/26-27-1 正式通知、学生实验报告格式 - 期末大作业.doc、截止/命名/班级打包、AI 辅助与开源引用政策；本报告草稿/导出包仅为技术交付与待套模板版本，不代表已完成正式报名式提交。

### 2026-12-23 17:01–17:35 CST（09:01–09:35 UTC）— 第二轮深度审查与优化（v1.1.0，commit c3d86c9）
- **审前状态**：暂停约 1h50 后复检：五服务 active；collector 已连续运行约 2h，DB 29,133→29,513 events/26MB，collector RSS 186,024 KiB；/api/health、/api/overview、事件分页/422/404/POST 405 实测正常；发现/复现多处真实缺陷（详见 docs/UPGRADE2.md 第1节）：CLI incidents <id> KeyError: 'points'（cli.py:145）且 --json 无输出；/api/metrics 分桶 incidents_opened 恒 0；overview 源 poll age 在日志空闲时失真；全量分析随历史增长；恢复仅 config；eBPF 目标 cgroup inode 静态；基准 v1 新连接开销大；46 测试无新功能覆盖。
- **有界实时窗口**：新增 analysis.live_lookback_seconds=900（默认/生产 config 生效）；src/linuxtrace/correlation/service.py（live_window_bounds/load_live_events/analyze_live）：只加载近 900s，仍 open 的旧 incident 自动纳入 opened−window；collector、web /api/health、/api/overview、CLI status、overview 改用；离线 replay 仍全量。同 29,513-event 库实测（17:05–17:06）：加载 3,484；fetch+analyze 从 0.33–0.40s → ~0.04–0.05s（约8–9×）；进程 RSS 峰值 108,164 → 40,564 KiB；新 collector 在 benchmark v2 后 RSS 30,556 KiB（旧进程 2h 186,024 KiB，时长不同仅方向性）。
- **CLI/健康/指标/测试**：cli.py 归一化 points/ts_us，支持 incidents <id> --json，missing_sources 取 summary（修复后 VM 输出正常，rc=0）；collector 心跳加 tails{audit,nginx_error,journal,bpf}；overview._source_health 重写（configured/healthy/tail_active/last_poll_age，心跳 tails/age）；Web chip 用 healthy；/api/metrics 修 incidents_opened（incidents 表）、probe_ok/errors（probes JOIN events）、nginx_errors、probe_ok_rate；新增 tests/test_api_cli.py（4）、test_live_window.py（3）、test_tail_resume.py（3，覆盖重启不重放）；更新 test_restore_guards static 角色。本地 WSL 57 运行 55 pass+2 skip；VM root **57 OK**（17:15 CST）。新增 scripts/profile_live.py + make profile-live（修正重复 fetch 后复测 1,005 events 全在窗口 full/bounded fetch 0.0049/0.0044s、analyze 0.0004/0.0003s；artifacts/perf/lookback_profile_20261223-091957.json）。
- **静态恢复**：restore.py plan_restore/restore 扩展 role=static（精确白名单/父目录/对象 sha/UTF-8/大小/并发当前版本；static 不 nginx -t/不 reload；备份→原子替换→校验 sha+mode/uid/gid→applied+verified，失败回滚；写 action.restore；CLI preview 显示 role）；S08 cleanup 改为真实 guarded static restore + 新断言 static_restore_via_cli_applied。VM 真实 S08（17:15:40–48）：run 20261223-091540-S08-r1-xjvr **pass=22 fail=0 cleanup=True**，static_restore_result applied/verified mode 0644；root 单测 test_static_restore_applies_content_and_metadata OK。
- **eBPF 自动跟随**：bind_trace.c 每 ≥0.25s stat cgroup、inode 变化即更新 map 并日志 refreshed（--all/显式 id 除外）；bind_trace.bpf.c 加 _Static_assert ABI 偏移；VM 重编译通过（clang18/gcc）。手工 loader 真实验证（17:15 CST；归档 artifacts/bpf/upgrade_cgroup_refresh/）：26954→27304 refreshed；HUP 18081→捕获 nginx pid 563569 fd=10 ret=0 cgroup_id=27304；restore 18080 fd=7 ret=0 cgroup_id=27304；lost_events=0。systemd Requires 仍会随 nginx 重启 bpf（09:14 日志 target=26954）。
- **基准 v2（keep-alive）**：17:16:21–17:18:59 CST；3s+12s×3×3、并发8、同 VM；bench_20261223-091621.csv/summary；off rps 5409.34/p95 1.93ms/errors 71(0.037%)；collector 5172.58/1.91/errors90(0.049%)、collector CPU 2.75%、RSS 27.61MiB、DBΔ1,639,208B；collector_bpf 4843.55/1.98/errors95(0.054%)、BPF RSS 2.89MiB、DBΔ2,908,216B。对比 v1（同 3s+12s×3×3 新连接，原文件保留）：off 3409→5409、collector 3234→5173、bpf 3201→4844；错误仍 ~0.04–0.05%（v1 0.058–0.079%），未根除/未细分，同机 2vCPU 竞争仍在；不宣称精确开销。v1/v2 两套原始 CSV 均保留。
- **正式验收 R2**：先 commit c3d86c9（code/tests/configs/scripts；同步 .git 到 VM；旧 run 归档 VM dev-runs/pre-upgrade2）；09:20:32–09:25:53 UTC 执行 S01–S14 × 3（独立 reset、eBPF enabled）。**42/42 run pass、0 fail、42/42 cleanup ok、744/744 断言通过**（S08 每 run 22，其余同 R1；总断言 741→744）；runs.csv 42 行 commit 均 c3d86c9；make bpf-test 过（S03 r3 20261223-092117-S03-r3-xdqc bpf=2；S05 r3 20261223-092205-S05-r3-s6n9 5×-98；missing=[]）；make report 重生成 SUMMARY.md；artifacts 已 rsync 到本地（旧本地 formal-r3 移 dev-runs/formal-r3-prev；local artifacts/runs 清为 R2 42 dirs；bench v1+v2、perf、bpf upgrade 均在）。
- **文档更新**：新增 docs/UPGRADE2.md（F1–F10、逐项改动/证据/限制）；DESIGN/README/EXPERIMENTS（第10节 R2）/WORKLOAD 已更新；报告/导出下一步重生成（预计页数略增）；v1.1.0（rule_version 仍 v1）。

### 2026-12-23 17:26–17:32 CST（09:26–09:32 UTC）— R2 收尾与最终交付（v1.1.0）
- R2 正式验收 42/42、744 断言、commit c3d86c9 完成后：make bpf-test/report 重生成（S03 20261223-092117-S03-r3-xdqc；S05 20261223-092205-S05-r3-s6n9）；artifacts 全部拉回本地，本地 artifacts/runs 清为 R2 42 dirs（旧 local formal-r3 移至 dev-runs/formal-r3-prev）；bench v1/v2、bpf upgrade_cgroup_refresh、perf profile 归档；docs/UPGRADE2.md 新增；DESIGN/README/EXPERIMENTS/WORKLOAD/report 更新；报告重建 **20 页 PDF**（含第九章；<30 页；草稿未套官方模板，缺 Courier 仅等宽字体提示）；单测 57（VM root 57 OK；WSL 55+2skip）；VM 最终 smoke 11/11、五服务 active、collector RSS 29,324KiB（R2 后约6min）、0 open。
- Git：c3d86c9（upgrade2 code/tests） → 2a5b388（R2 artifacts/docs/report）；导出 artifacts/exports/LinuxTrace_submission_<时间戳>.zip/.tar.gz（以 artifacts/exports/ 最新时间戳为准；约15MB，含 perf 证据；旧导出已移除）；导出不含 .git/.github/.venv/原计划书/临时密钥。
- 最终状态：本地工作区 commit 2a5b388（+本收尾文档提交）；VM 运行态为 R2 后基线；旧 formal 42 与失败样本保留 dev-runs；待仍只有外部正式模板/当前通知/截止/命名/AI 政策确认。

### 2026-12-23 20:02–20:25 CST（12:02–12:25 UTC）— 第三轮深度审查与优化（v1.2.0，rule_version v2，commit a3f1500）
- **恢复访问+长稳审查**：重新创建开发 SSH 辅助（交付前再次清理）。20:03 UTC 复检：R2 后约 2h37m 未重启（uptime 6:55），collector pid 1266225、RSS 38,988 KiB（VmHWM 同）、cycles 9052、events 36,230/probes 36,208、DB 32MB+WAL4.1MB、五服务 active、无 warning/err；API 五源 healthy=true；对比 R1 2h 时 RSS 186,024 KiB（仅方向性）。研判发现 G1–G9 见 docs/UPGRADE3.md：缺 nginx 停止/static 内容候选、static 误报缺 bpf、场景证据形状缺 points、cleanup 不重启 nginx/bpf、bpf 健康只看文件、boot 变化旧 open 悬挂、版本/文档。
- **规则 v2 新候选**：engine.py 增 _candidate_nginx_stopped（service lt-nginx active→inactive + port 18080 closed + 目标失败 + 后端直连健康；100 strong）与 _candidate_static_content（仅 static；content_changed 或 deleted + static 探针 body_mismatch/404；100 strong）；missing_sources：bpf 仅对 config.changed 要求，static-only 不要求；rule_version 默认/config v1→v2、__version__ 1.2.0；overview/replay fallback v2；新增 tests/test_engine_v2.py（6）。
- **新真实场景 S15/S16**：S15 停 lt-nginx→service/port 事件、entry/static 均 nginx_stopped 100 strong、backend 直连健康、无配置候选/发布故障、重启后 resolved；S16 check.txt 改为错误正文（0644 无 reload）→static 200/body_match=false、content_changed、static_content_changed 100 唯一候选、missing=[]、Audit 身份、guarded static restore 恢复内容后 resolved。首次 S15 20261223-121019-S15-r1-jjrp 因 get_incident_detail reasons 无 points（KeyError）+cleanup 未重启 nginx 失败（保留 dev-runs/pre-upgrade3）；修 ScenarioContext 归一化 points/ts_us；cleanup_default 增强：nginx 不 active 则 start、启动 bpf、static 内容偏离基线则 guarded static restore、再 chmod/健康；修后 20261223-121116-S15-r1-ep3b pass=20、20261223-121132-S16-r1-3uaw pass=23，均 cleanup=True。CASE_IDS/SCENARIOS/meta/expected_top/help 扩到 S01–S16。
- **eBPF 心跳健康**：bind_trace.c 指定 --out 时写 out+".heartbeat"（启动 started；≥0.5s alive target；优雅退出 unlink）；collector tails.bpf 要求 heartbeat mtime≤2.5s；reset 清 events+.heartbeat；重编译 VM loader。12:10 UTC 实测：heartbeat 正常；stop linuxtrace-bpf 3.2s 后 API bpf healthy=false/tails.bpf=false；start 后 healthy=true/tails.bpf=true/poll age≈267ms。
- **boot_id 变化处理**：storage.close_stale_open_incidents；collector._handle_boot_change（prev boot→new 才触发；关闭旧 open 为 resolved+summary resolved_by=boot_changed/resolution_confirmed=false/resolved_reason；发 collector.boot_changed；gap boot_changed=true）；新增 tests/test_boot_change.py（2）；VM root **65 tests OK** @12:13 UTC（WSL 63 pass+2skip）。
- **正式验收 R3**：commit a3f1500（同步 .git 到 VM；旧 45 runs 归档 dev-runs/pre-upgrade3）；12:14:06–12:20:13 UTC 执行 S01–S16 × 3。**48/48 run pass、0 failed assertions、48/48 cleanup ok、873/873 断言通过**；runs.csv 48 行 commit a3f1500、rule v2（S15 20 断言/run、S16 23；S03 r3 20261223-121452-S03-r3-dvne 2 bpf；S05 r3 20261223-121541-S05-r3-gprf 5×-98；bpf-test PASS；make report 重生成 SUMMARY.md）。R3 各场景延迟：S03 1031.7/4103.6；S06 1034.7/4142.0；S07 1029.3/4110.5；S09 1006.9/4103.1；S13 1014.0/3101.2；S14 1002.7/5046.2；S15 1003.9/4037.1（中位 ms）；S16 static-only 无 entry 指标（断言验证）。artifacts 拉回本地（旧本地 formal-r2 42 移 dev-runs/formal-r2-prev；local runs 清为 R3 48 dirs）。
- **整机重启实测**：20:21:34 准备（停 lt-backend 产生 open inc-entry-1798028493228666，top backend_stopped 100，证据10；boot_before f052cded-28c4-4e2c-b910-ee7ebfce9c7d；events=356）。20:21:46 systemctl reboot；SSH 约 8s 后恢复；boot_id=7620e41c-5dfa-47e8-95a3-29e4d2a60d01；uptime 0min。验证（20:22:26）：六服务 enabled+active；auditctl 两条 linuxtrace_lab 规则加载；bpf target_cgroup_id=2734=新 cgroup inode，heartbeat alive；collector 自启 log: start pid=966 boot=7620e41c gap=True；旧 incident status=resolved、resolved_by=boot_changed、resolution_confirmed=false、resolved_reason 记录、候选2/证据10保留；open now=0、total incidents=2；collector.boot_changed 1（evt-525f5f2440b93d9a7000，closed=[inc-entry-1798028493228666]）与 collector.gap 1（boot_changed=true, gap_ms=16261.6）；历史 events by boot f052cded 428/7620e41c 100→528；snapshots 4 保留；API rule v2/baseline（sha 6510872c）/五源 healthy/business entry/static/backend ok/heartbeat age≈221ms；无 warning/err；smoke 11/11。证据：VM+本地 artifacts/upgrade3/{reboot_before.json, incident_before.txt, reboot_after.txt, reboot_after.sqlite3, reboot_journal.txt}。VM 留在重启后健康状态（旧 incident 为 unconfirmed closed，open 0）。
- **文档收尾**：UPGRADE3/EXPERIMENTS 第11节/WORKLOAD/README/DESIGN/PROGRESS 已写；报告追加第十章并重建 PDF/DOCX；导出最终包；最终提交与清理（.dev/SSH key）。

### 2026-12-23 20:25–20:32 CST（12:25–12:32 UTC）— 第三轮收尾与最终交付（v1.2.0）
- 报告重建：追加第十章（第三轮 v1.2.0/rule v2 + reboot 实测），PDF **24 页**（<30；草稿未套官方模板，缺 Courier 仅等宽字体提示）；README 页面标注更新 24 页；DESIGN/README/EXPERIMENTS 第11节/WORKLOAD/UPGRADE3 完成。
- Git：a3f1500（code/tests/rule v2）→ a33610a（R3 48-run artifacts、reboot 证据、docs/report）；export.sh 加入 artifacts/upgrade3 后重导出；最终导包见 artifacts/exports/ 最新时间戳（约 15MB，含 R3 48 runs、report 24 页、UPGRADE3、upgrade3 reboot 证据、bench v1/v2、perf、eBPF refresh、screenshots、MHTML）。
- 最终检查：65 tests VM root OK / WSL 63+2skip；R3 48/48 pass、873 断言、cleanup 全 ok、commit a3f1500、rule v2；整机 reboot 实测通过；smoke 11/11；本地 artifacts/runs 清为 R3 48 dirs（旧 R2 42 → dev-runs/formal-r2-prev）；artifacts/upgrade3 本地/VM 同步；临时 .dev 与自动化 SSH key 再次清理（结束前）。
- 待外部确认仍为：正式通知/官方 .doc 模板/截止/命名/班级打包/AI 政策；原计划书凭据仍由用户处置。本轮无未完成代码项。

### 2026-12-23 20:35–21:05 CST（12:35–13:05 UTC）— 第四轮：GitHub 开源工程化加固（v1.3.0）
- 用户授权：我们有 GitHub 且本机存有密钥，自行推送/配置；并指出老师是 GitHub 社区知名专家、要求更高。按开源仓库标准复审前三轮短板：无远程/CI/Release、无 LICENSE/CONTRIBUTING/SECURITY/CHANGELOG/pyproject、无 API/运维文档、无 lint/覆盖率证据、无 retention、Web 安全契约无测试、README 无截图/badge、死代码/未用 import 等（详见 docs/UPGRADE4.md）。
- **GitHub**：用本机凭据（不落仓库/日志）创建私有仓库 https://github.com/kakalalaww/LinuxTrace（账号 kakalalaww；含姓名/学号/内网 IP，暂 private，公开/邀请老师由用户定）。推送历史 0a5544a→main；配置 description/topics（linux/auditd/ebpf/nginx/observability/configuration-management/fault-localization/sre/python）与 merge 设置。
- **v1.3.0 提交**：e936003 feat(ops)（prune/web 加固/ruff 基线/check_repo/pyproject/Makefile/CI/workflow）；19f93a5 docs（LICENSE/CONTRIBUTING/SECURITY/CHANGELOG/API/OPERATIONS/COVERAGE/UPGRADE4/README badges+截图/artifacts quality）；推送后 CI 自动触发。
- **CI 首跑成功**：GitHub Actions run 51337304408 completed/success（2026-12-23T12:54:45Z）：Job 158599379771 lint + 72 offline tests + integrity（ruff、compileall、bash -n、node --check、72 测试+coverage、repo-check、upload artifact）12 步全 success；Job 158599380397 eBPF bind object compiles（clang/libbpf-dev 编译 bind_trace.bpf.o）全 success。workflow: .github/workflows/ci.yml；.github/modernize 运行环境钩子已 gitignore 不提交。
- **质量标准**：pyproject（1.3.0/Python≥3.12/MIT/dev deps/console script/web package data/ruff+coverage）；ruff E/F/I 基线 609 项→0（自动修 77 + 手动修 17：未用 import/变量、lambda、死代码，含 S11 if False 死表达式、restore/engine/overview 未用变量）；ruff check 通过；make lint/syntax/repo-check/coverage/check 新增；scripts/check_repo.py 校验必需文件、版本/JSON/rule v2、48 run+873 断言、40 相对链接、bash/node、凭据字面量，通过。新增 tests/test_prune.py（3）与 tests/test_web_security.py（4），单测 65→**72**（WSL 70 pass+2skip；VM root 72 OK）。coverage 实测 44% 总体（4,922/2,736 missed）：engine 92%、storage 85%、snapshots 87%、audit 85%、logs 88%、inotify 87%、server 74%、overview 79%、restore 32%（root live 覆盖）、scenarios/collector/journal live-only；artifacts/quality/coverage.txt、docs/COVERAGE.md（未用 exclude 美化）。
- **数据保留能力**：Store.prune_probe_history + linuxtrace prune（--older-than-days/--dry-run/--confirm/--vacuum/--json；证据 FK+NOT EXISTS 保护；confirm 需 root 并先备份 exports/prune-backups/；幂等）；Makefile prune-dryrun；docs/OPERATIONS.md 保留策略/cron/恢复/重启/排查；Web 新增 Permissions-Policy/CORP、OPTIONS 405、URI>4096 414；docs/API.md。VM 生产 DB 7 天 dry-run：旧 probe 0/可删 0（未改）；**副本真实验证**（20:58 CST）：events 8,491→46、删 8,445 旧 probe，3 个证据 probe 保留，incidents 2/evidence 20/snapshots 4/actions 1 保留、证据缺失 0；不 vacuum 7.86MB，加 vacuum 7,925,760→208,896B（−97.4%）；artifacts/quality/prune_live_copy.txt。
- **VM 实检（20:56 CST，同步并重启 collector/web）**：linuxtrace --version 1.3.0；make test **72 OK**（root）；make smoke 11/11；prune dry-run 0；curl 响应头含 Permissions-Policy/CORP/CSP 等，OPTIONS /api/events 405 JSON，/api/health 1.3.0/rule v2/events 8403/incidents 2；六服务 active。
- **文档/展示**：LICENSE（MIT）、CONTRIBUTING、SECURITY（威胁模型/报告渠道/隐私边界）、CHANGELOG（1.0.0–1.3.0）、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md、docs/UPGRADE4.md；README badges（CI/License/Python/Version/Tests）+ docs/images 4 张真实截图；报告追加 10.5 节与附录并重建 **26 页 PDF**（<30；未套模板）；artifacts/quality 5 份；export.sh 加 artifacts/quality 与 .github/workflows/ci.yml。
- **Release**：打 tag v1.3.0 + GitHub Release（zip 与报告 PDF 资产），见 GitHub Releases；最终导包 artifacts/exports 最新时间戳（含 R3 48 runs、quality、upgrade3、bench v1/v2、perf、UPGRADE4、26页报告）。
- 待收尾：提交推送 26 页报告/UPGRADE4 更新 → 确认 CI 再次绿 → 建 release/上传 → 重建导包 → 最终清理 .dev/自动化 SSH key（用户 UI 隧道使用临时 key 在 Temp；不放入仓库）。外部仍待：正式课程通知/模板/截止；仓库是否公开/邀请老师由用户决定。

### 2026-12-23 21:00–21:05 CST（13:00–13:05 UTC）— v1.3.0 Release、最终导包与收尾
- 第二次 CI：run 51338494404（commit 28decfa）completed/success（两 job 全绿）；tag v1.3.0（annotated，指向 28decfa）已推送；GitHub Release id 494594907 创建：https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.3.0；上传资产 submission zip 16,824,275B、tar.gz 16,434,029B、报告 PDF 2,484,416B。仓库 private + topics/description 已配置。
- 最终脱敏导包 artifacts/exports/LinuxTrace_submission_20261223-210141.{zip,tar.gz}（zip 17MB）：含 R3 48 runs、26 页报告、UPGRADE2/3/4、quality 证据、upgrade3 reboot 证据、bench v1/v2、perf、eBPF refresh、screenshots、MHTML、LICENSE/README/CI workflow。
- 最终校验：VM 1.3.0 72 tests OK、smoke 11/11、prune dry-run 0 可删（不改生产）、副本 prune 验证 8,491→46 events/证据 0 缺失、VACUUM 7.9MB→0.21MB；Web 新头/OPTIONS/API 健康实测；ruff/lint/repo-check 通过；报告 26 页（<30；未套官方模板）；GitHub CI 2 次 success、Release 3 资产 uploaded。
- 清理：临时 .dev/WSL 自动化 SSH key 与 VM authorized_keys 记录再次移除（UI 查看用隧道仍运行，使用 Windows Temp 临时 key）；原计划书凭据仍待用户处理。仓库当前 private（含个人信息），公开/邀请老师由用户决定；外部正式通知/模板/截止仍待确认。

### 2026-12-23 21:18–21:45 CST（13:18–13:45 UTC）— 第五轮：UI/UX 全面重构（v1.4.0）
- 用户要求继续深度优化 UI 布局、颜色配比、展示内容、功能模块。复盘 v1.3 界面：通用模板感、无持久导航层级、缺状态叙事/趋势/修订/回放播放/筛选、2s 整页重绘打断阅读、移动端弱等。
- **重设计**：暖色编辑台 × 深林侧栏（侧栏 #0c201c→#081512 252px；纸面 #f2eee5；卡片 #fffdf8；青绿 #0b766c；语义绿/琥珀/绯红/蓝/紫）；衬线标题 + 等宽数据；CSS 变量双主题（light/dark，localStorage 持久化）；五持久视图（总览/时间线/配置版本/故障分析/只读回放）；顶部上下文栏（面包屑/实时同步/暂停/回放冻结、模式/规则/采集器、时钟、主题、暂停、刷新）；移动端横向导航。文件：web/static/index.html（重写，11.9KB）、style.css（重写，55KB）、app.js（重写，~76KB）；web/server.py 仅 /api/overview 加 version；规则/引擎/场景未改。
- **总览**：状态驱动 Hero（未关闭故障＞发布异常＞已改未生效＞业务目标异常＞采集异常＞平稳）；4 KPI；12 栏卡片（四路探测分角色 + 候选拒绝中性预期；磁盘 vs 运行配置 + 生效判据 + 最近发布；采集五源/心跳/PID/周期/缺口；**真实 60 分钟系统脉搏 SVG**——60 槽事件柱 + nginx 错误红点 + 新开故障琥珀点，实测 13,779 事件/60min、峰值 239/分；故障态势未关闭+历史/未确认重启；最新 7 条动态）。
- **模块**：时间线来源 chips/类型/顺序/60-120-300/实时搜索/展开 payload/增量 prepend 刷新（悬停/展开/搜索暂缓）；快照版本卡+Audit 身份+SHA/mode/uid/gid+语义 chips+diff；故障详情修订历史 r1/r2、boot_changed 未确认关闭提示、检测延迟/候选对比/分数环/理由逐条绑定事件/反证/缺失证据/恢复动作/下载 JSON/跳转回放，列表签名稳定不再每 2s 重绘；回放首/上/播/下/末+滑杆+850ms 步进+焦点 payload，游标分页修复旧 200 条截断（entry 368 条/static 25 条完整）；快捷键 1–5/P/R/T、回放空格/方向键；skip-link/focus-visible/reduced-motion；全部动态文本 textContent/文本节点、零外部资源。
- **实测抓出并修复的真实缺陷**：① ev-src 的 probe 类名撞 .probe 卡 CSS（131 误匹配→4 探针）；② 脉搏图桶时间戳多乘 1000（0 柱→60 柱真实数据）；③ 查看旧 revision 时 API 把 incident.revision 返回为所选版，r1 被误标“最新”→用排序后的 inc.revisions；④ 每 2s 整页重绘使故障/时间线点击 detach →故障列表签名稳定（2.6s DOM identity 不变、点击成功）+ 时间线增量 prepend + 悬停/展开/搜索暂缓；⑤ 390px 侧栏 min-content 撑到 490px→min-width:0，390/320 全视图无横向溢出；⑥ 规则 id/recent 时间截断、总览卡片留白已修（stretch + 换行/加宽）。
- **测试/质量**：__version__ 1.3.0→**1.4.0**；pyproject 同步；新增 tests/test_web_ui.py（5 项前端合同：五视图/模块钩子、无外部/内联脚本、DOM 安全、功能函数、主题/响应式/无障碍 CSS）+ test_web_security overview version 断言；单测 72→**78**（WSL 76 pass+2 skip；VM root **78 OK**）；ruff clean；coverage 44% 总体（4,923 stmts/2,736 missed；engine 92% 等核心不变；UI 由 Playwright 单独验证）；CI job 名更新 78；check_repo 要求新增 UPGRADE5/test_web_ui。
- **真实 VM 验证（21:36 CST，同步+重启 web）**：LinuxTrace 1.4.0；make test 78 OK；make smoke 11/11；六服务 active；/api/overview version=1.4.0/rule v2；/、app.js(73KB)、style.css(55KB) 200。**Playwright Chromium via tunnel**：console 0 error/0 warning；viewports 1920×1080、1440×1050、1366×768、1024×768、768×1024、390×844、320×700 无页面横向溢出；五视图交互实测（audit chip 10 条、搜索 static 30 条、展开 payload、快照 role=config 1 项、故障 r1/r2、下载 JSON、回放 368 条播放/暂停保持位置/步进、主题切换、暂停/恢复、键盘 2/1）全部通过；证据 artifacts/quality/ui_qa_v1.4.txt；新截图 11 张 artifacts/screenshots/ui-v1.4-*.png；docs/images/ui-v1.4/ 收录 9 张。
- **文档/报告**：新增 docs/UPGRADE5.md；README 徽章 1.4.0/78、界面预览换 v1.4 真截图（浅/深/移动/故障/回放）、v1.4 说明、Quality gates 78；CHANGELOG 1.4.0；docs/API overview version/静态资源说明；COVERAGE/WORKLOAD 更新；报告追加 10.6 节与附录并重建 **27 页 PDF**（<30；未套模板）；artifacts/quality/{tests,coverage,ruff,repo-check,ui_qa_v1.4}.txt。
- 收尾：提交推送 v1.4 代码与文档 → CI 全绿 → tag v1.4.0 + Release（新导包/PDF）→ 重建最终导包 → 清理自动化 key/.dev；用户 Chrome 旧页面需刷新即可看到 v1.4（本地 18765 继续可访问）。仍未解决同前：仓库 private/个人信息（用户决定 public/邀请老师）、正式模板/通知/截止、原计划书凭据；Playwright 未纳入 CI、搜索限已加载 N 条、无虚拟列表/多语言。

### 2026-12-23 21:45–21:50 CST（13:45–13:50 UTC）— v1.4.0 CI 绿、Release 与最终导包
- v1.4 提交 **de0c7cc**（feat(ui)，包含 UI 重构、server overview version、78 tests、UPGRADE5/README/CHANGELOG/COVERAGE/WORKLOAD/PROGRESS/27 页报告/11 新截图/QA 证据）已推送 main；GitHub Actions **run 51347444846 completed/success**（两 job 全绿，一次通过，2026-12-23T13:45:57Z）。
- tag **v1.4.0** + GitHub Release（资产：最新脱敏 submission zip / tar.gz / 27 页报告 PDF）；导出包在 artifacts/exports/ 最新时间戳（含 v1.4 UI 源码、docs/images/ui-v1.4、UPGRADE5、ui_qa_v1.4、27页报告、R3 48 runs、upgrade3、quality、bench/perf）。
- VM 仍在运行 v1.4.0（78 tests OK、smoke 11/11、六服务 active）；/api/overview version=1.4.0；Playwright QA 0 error；截图/QA 已入库。用户 Chrome 旧页面刷新后即可看到 v1.4 新界面（隧道仍在 18765）。
- 清理：自动化 WSL SSH key 与 VM authorized_keys 记录再次移除、删除 .dev 临时脚本（UI 隧道仍用 Windows Temp key，保持运行）；仓库仍 private（个人信息待用户决定公开/邀请老师）；原计划书凭据仍待用户处理；外部正式模板/通知/截止未变。

### 2026-12-23 21:50–22:12 CST（13:50–14:12 UTC）— 第六轮：v1.5.0 真浏览器 CI、全库搜索、深链、打包/类型/覆盖率门禁
- 再次研判（docs/UPGRADE6.md）：v1.4 后专家仍会质疑浏览器测试不在 CI、搜索仅已加载 120 条、无深链/导出、打包未验证、无类型/覆盖率门禁、社区健康缺失、scenarios 架构债。逐项补齐并在 §5 列 P0/P1/P2 路线图（不把 CI 绿等同完美）。
- **产品/UI**：① GET /api/events?q= 服务端全库搜索（payload_json/kind/source/service/source_id/event_id 字面 instr；%/_ 非通配符；q 回显；>120 字符 422；与 source/kind/from/to/cursor/tail AND）；UI 搜索 320ms 防抖 + / 聚焦 + Esc 清空，移除前端子集过滤；meta/提示更新。② hash 深链 #/overview,#/timeline,#/snapshots/<id>,#/incidents/<id>,#/replay/<id>；pushState/popstate 后退、直达/刷新恢复；初始回放不滚动。③ 时间线导出 JSON（当前排序/过滤/120 条+导出时间，客户端 Blob）。④ loadEvents 请求序号 eventsReqSeq 修复 E2E 发现的搜索竞态（旧响应晚到覆盖新 q 结果）。⑤ 版本 1.4.0→**1.5.0**（__init__/pyproject）。
- **E2E 进 CI**：新增 scripts/ui_e2e.py（Playwright Chromium）：临时复制 artifacts/upgrade3/reboot_after.sqlite3（真实 VM reboot DB：528 events/4 snapshots/2 inc×2 rev/20 evidence/1 action），仅刷新 collector_heartbeat 时间戳/cycle；标准只读 Handler 随机 loopback；无 VM/root/网络。**本地 WSL Chromium 161：51/51 检查通过，console 0 error、page error 0、API>=400 0**；断言覆盖五视图、audit 全库搜索 10 历史事件（最新 120 均 probe 之外）、展开/导出 120 条 JSON、snapshot/incidents 深链、r1/r2 不误标、boot_changed 提示、JSON 下载、push/back、回放 368 条播放/暂停/步进、主题/暂停/键盘/斜杠、390px 五视图无溢出非 sticky 侧栏、0 error。产物 artifacts/ui-e2e/e2e-report.txt（入库；8 图由 CI 上传，本地无 CJK 字体不入文档）；新增 CI job ui-e2e（playwright install --with-deps chromium + fonts-noto-cjk → python3 scripts/ui_e2e.py → artifact）。
- **测试/门禁**：① 新增 tests/test_api_cli.test_event_search_full_history；单测 78→**79**（WSL 77+2skip；VM root **79 OK**、smoke 11/11、六服务 active、API version=1.5.0、q=audit/connection_refused/nginx/无结果 live 实测）。② coverage **45%**（4,931 stmts/2,725 missed）；--fail-under=44 写入 Makefile+CI。③ 打包：python -m build sdist+wheel；断言 wheel 含 3 static + console entry；安装后 linuxtrace --version；PEP 639 license。④ mypy：首次 145 错误（scenarios 104 + server 20/restore 10/snapshots 7/cli 2/timeutil 1/storage 1）→修复全部非 scenarios 41 项→**mypy 31 文件 Success**；scenarios 豁免写 overrides + docs/TYPECHECK.md；Makefile typecheck 纳入 check；CI 执行 mypy。⑤ 社区：CODE_OF_CONDUCT、issue/feature 模板、PR 模板、dependabot（pip/actions）；docs/TESTING.md、TYPECHECK.md、UPGRADE6.md；README/CHANGELOG/API/COVERAGE/WORKLOAD/UPGRADE5 说明同步；报告新增 10.7 并重建 **28 页 PDF**。
- **文档/证据**：artifacts/quality/{coverage,ruff,mypy,tests,repo-check}.txt（待最终再生成一次）；artifacts/ui-e2e/e2e-report.txt + 本地截图（ignore png）；report 28 页；check_repo required 增 UPGRADE6/TESTING/TYPECHECK/CoC/模板/dependabot/ui_e2e；export.sh 加 artifacts/ui-e2e。
- **待收尾**：commit/push → 观察 3 job CI（含新 ui-e2e 首次在 Actions 跑）→ 记录 run 并修复若失败 → tag v1.5.0 + Release（新导包/28页 PDF）→ 发 topic 补 playwright/e2e → 清理自动化 key/.dev；VM 保持 v1.5.0。仍未解决（UPGRADE6 §5）：live VM 验收不在 CI（P0，自托管 runner）、scenarios.py 1.7k 行/104 mypy 豁免（P0，Protocol+拆分+R4）、覆盖 45% 待升、E2E 单 Chromium/无 axe/像素基线、类型非 strict、发布手工、仓库 private/课程外部信息。

### 2026-12-23 22:07–22:16 CST（14:07–14:16 UTC）— v1.5.0 CI 排障、三 job 全绿、Release 与最终导包
- 初推 68cb7aa 的 CI run **51351988652** 在启动前失败（0 jobs）：新增 mypy step 名含未加引号冒号 → workflow YAML 非法。真实记录在 UPGRADE6 §6；修复 commit **1499372**（step 名去冒号/加引号；check_repo 新增 workflow/dependabot YAML 解析检查；pyproject dev 加 pyyaml；CI 安装 pyyaml）。
- 修复后 run **51352404895** completed/success（1499372）：offline-checks（ruff/mypy/79 tests/coverage gate/repo-check/wheel+sdist+install check）success；**ui-e2e（Playwright Chromium + fonts-noto-cjk，51/51）首次在 GitHub Actions success**；bpf-object-build success。Dependabot 动态 run：pip 成功、github_actions 拉镜像失败（非项目 CI；已在 UPGRADE6 注明，后续可重试/关闭该 ecosystem）。
- tag **v1.5.0** + GitHub Release（新版导包 zip/tar + 28 页 PDF）；最终导包 artifacts/exports/LinuxTrace_submission_<最新时间戳>（含 artifacts/ui-e2e/e2e-report.txt、UPGRADE6/TESTING/TYPECHECK、CODE_OF_CONDUCT/模板/dependabot、28 页报告、R3/upgrade3/quality/bench/perf）。
- VM：v1.5.0 运行中（79 tests OK、smoke 11/11、六服务 active、API version=1.5.0、live q 实测 audit/connection_refused/nginx/无结果），规则 v2 未变，R3 48 runs/873 断言仍最新规则验收记录。
- 收尾：仓库 topics 补 playwright/e2e/ci-cd/mypy 等；自动化 WSL key 与 VM authorized_keys 移除、.dev 清理（UI 隧道仍运行，用户刷新浏览器即 v1.5.0 界面，新搜索/导出/深链生效）；仍待用户：仓库 private（含个人信息）公开/邀请老师、正式模板/通知/截止、原计划书凭据；路线图 P0/P1/P2 见 UPGRADE6 §5（live VM 验收进 CI、scenarios 拆分+104 mypy、覆盖提升等）。

### 2026-12-23 22:20–22:45 CST（14:20–14:45 UTC）— 第七轮：v1.6.0 全包类型零豁免、R3 回放门禁、覆盖率、双浏览器 E2E 与 Release 自动化
- **mypy 全包零豁免**：v1.5 豁免的 lab/scenarios.py 104 项全部修复（ScenarioContext latest_snapshot/require_snapshot/require_incident 非 Optional 包装；wait_* 返回 dict；baseline_sha/worker_gen/reset_info Optional；CSV/备份变量改名；restore(snapshot_id: str|None) 入口结构化拒绝空值；局部注解）；删除 pyproject [tool.mypy.overrides]；mypy **Success: no issues found in 31 source files**、无 type: ignore；仍未 strict/tests/scripts 未纳入（TYPECHECK 更新）。
- **R3 记录回放门禁**：新增 scripts/verify_runs.py：48 个 R3 run（45 live events.jsonl + S12 用 port-change-no-audit.jsonl）重放两次确定 + actual.json 递归提取 33 个 candidate/score/classification 比对；**48/48, events=2,538, pairs=33, failures=0**；接 Makefile replay-check + CI offline-checks；证据 artifacts/quality/replay_runs_r3.txt。
- **测试/覆盖率**：新增 tests/test_replay_engine.py 5 + tests/test_cli_commands.py 7；单测 79→**91**（WSL 89 pass+2 skip；VM root **91 OK**）；覆盖率 45→**48%**（4,949 stmts/2,582 missed；replay 100%、cli 68%、engine 92%、server 74%）；gate 44→**47%**；未用 exclude。
- **无障碍与双浏览器 E2E**：调深浅色 muted/faint（#5c6861/#626e66；canvas 5.03/surface 5.73、canvas 4.60/surface 5.24）通过 WCAG AA；隐藏 h1 + .sr-only；ui_e2e.py 支持 LT_E2E_BROWSER=chromium/firefox/webkit，新增 lang/h1/main、skip-link、aria-label/buttons/links/input/select 可访问名、18 类关键文本 computed 对比度共 6 项；修复 JS 正则 raw string SyntaxWarning；**Chromium 57/57、Firefox 57/57，console/page/API 0 error**；CI ui-e2e 装 Chromium+Firefox 两跑（首次在 Actions 跑 Firefox 待验证）；样例本地 e2e-report.txt / e2e-report-firefox.txt。
- **Release 自动化**：新增 .github/workflows/release.yml（tag v* → tag==version 校验 → build sdist/wheel → export.sh → PDF/DOCX ASCII staging + SHA256SUMS → gh release create --generate-notes 上传 zip/tar/wheel/sdist/pdf/docx/checksums）；export.sh 增加复制 release.yml/dependabot.yml；check_repo 校验 3 个 YAML；ci job 名 91 tests/coverage gate 47。
- **VM 实测（22:38 CST）**：v1.6.0；91 tests OK；smoke 11/11；六服务 active；API version=1.6.0/rule v2/events 32,315/open 0/state baseline；assets 200。
- **文档/报告**：UPGRADE7、TYPECHECK 重写（零豁免）、TESTING/COVERAGE/WORKLOAD/README/CHANGELOG；报告新增 10.8 并重建 **30 页**（恰在 ≤30 上限；套模板前需复核）；quality 证据 tests/coverage/ruff/mypy/replay_runs_r3/repo-check 重生成。
- 待收尾：commit/push → CI 三 job（含 Chromium+Firefox ui-e2e、R3 replay、91 tests、mypy/packaging）→ tag v1.6.0 触发 Release workflow 实跑（失败则修再重试）→ 记录 run/release/资产 → 本地导包 → 清理自动化 key/.dev。未解决 P0：live VM 验收不在 CI（自托管 runner）、scenarios.py 1.7k 行未拆（已全包类型干净）；P1/P2 见 UPGRADE7 §5。

### 2026-12-23 22:45–22:56 CST（14:45–14:56 UTC）— v1.6.0 CI 排障（Firefox 冷启动心跳）、全绿、Release workflow 首次实跑
- 初推 908b326 → CI run **51358793898**：offline-checks（mypy 0 豁免/91 tests/R3 replay 48·33/coverage gate 47/packaging）success、bpf success；ui-e2e 的 Chromium 57/57 success，**Firefox 步骤 1 项失败**：seeded heartbeat 3s 过期阈值在 CI 冷启动/加载超过 3s 后变 stale，collector pill 显示心跳异常（E2E fixture 稳定性缺陷，非产品 bug）。
- 修复 commit **4a17952**（fix(e2e)）：make_fixture 起 0.5s 心跳写线程（只刷新 checkpoints.collector_heartbeat updated_us；真实 events/snapshots/incidents 原样），finally 停止；本地 Chromium/Firefox 各 57/57；测试文档同步。**CI run 51359720753 completed/success**（4a17952）：offline-check（91 tests/mypy 零豁免/R3 replay/packaging）success；**ui-e2e Chromium + Firefox 两浏览器均在 Actions 实跑 57/57** success；bpf success。
- 文档 commit 记录 CI 结果；打 **v1.6.0** tag → 触发新 **release.yml**（tag==version → build wheel/sdist → export.sh → PDF/DOCX ASCII staging + SHA256SUMS → gh release create --generate-notes 上传资产）；Release 页 https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.6.0 ，资产为 zip/tar/wheel/sdist/PDF/DOCX/SHA256SUMS；CI 的 release workflow 结果与自动导包时间戳以 GitHub Actions/Release 为准。
- VM v1.6.0 已实测：91 tests OK（root）、smoke 11/11、六服务 active、API 1.6.0/rule v2。R3 48 runs/873 断言仍最新规则验收；新增 replay gate 持续验证 48/48 与 33/33 候选对。规则/场景未改。
- 收尾：本地最终导包 artifacts/exports/（export.sh）、报告 30 页、README/CHANGELOG/UPGRADE7/TYPECHECK/TESTING/COVERAGE/WORKLOAD/PROGRESS 同步；清理自动化 WSL/VM key 与 .dev；用户 Chrome 刷新即 v1.6.0。
- 仍待/未解决：live VM 验收进 CI（自托管 runner，P0）；scenarios.py 1.7k 行拆分（已全包类型干净，P0）；覆盖率 48%、strict typing、axe 全量/WebKit/像素基线（P1）；PyPI/Docker/SBOM、CodeQL/OSV、搜索 total/分页/虚拟滚动（P2）；仓库 private/个人信息、正式模板/通知/截止、原计划书凭据（外部）。


### 2026-12-23 22:56–23:02 CST — v1.6.1：Firefox CI 抓出的时间线刷新竞态修复与自动发布再验证
- Release workflow v1.6.0 首次实跑**成功**：run **51360466489**（tag v1.6.0@bb65bf3）9 steps 全 success；Release https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.6.0 7 资产：wheel 164,732B、sdist 188,571B、PDF 2,563,803B、DOCX 2,467,674B、submission zip 23,215,598B、tar.gz 22,884,522B、SHA256SUMS.txt 762B。
- 但主分支 docs commit bb65bf3 的 CI run **51360424356**：offline/bpf success，ui-e2e Chromium 57/57 success，**Firefox 56/57**（expanded row pauses timeline auto-refresh meta 被在途 silent 刷新覆盖）。真实竞态：fixture 无新事件 → changed=false 分支 updateTimelineStats() 覆盖展开中的 meta。修复：loadEvents 在 !changed 且 expanded/search 时不更新 meta；silent 在途结果遇 expanded/search 直接丢弃（v1.6.1，app.js）。本地 Chromium/Firefox 各 57/57（版本 1.6.1）。
- 版本 1.6.0→**1.6.1**（__init__/pyproject/README badge/CHANGELOG）；报告 30 页保持 v1.6.0 内容（补丁见 CHANGELOG/UPGRADE7）；tag **v1.6.1** 推 main 后触发 Release workflow（tag==version 校验）→ 自动发布 v1.6.1；CI 重跑双浏览器；最终本地导包/清理/交付以最新为准。
### 2026-12-23 23:00–23:30 CST — 第八轮：v1.7.0 UI 全面重设计（现代企业控制台 / 大厂风）
- 用户反馈旧设计太次，要求全面研判并升级所有可见 UI（布局/结构/颜色配比/字体/组件/交互），目标大厂风高级感、好看好用。
- 旧版复盘（UPGRADE8 §1）：暖纸 + 深林绿 + 衬线中文 + 青色光晕 + 点阵/编号 eyebrow + 整卡渐变/多色左条/8–9px 微型文字（overview 78 处、timeline 626 处 <10px）、252 侧栏 + 顶栏 8 元素拥挤、Hero 重复两遍、卡片行高不齐（381/282、233/198）。
- 新设计系统：240px 近黑 #0b0e14 侧栏 + #f5f6f8 冷中性画布 + 纯白卡片/1px #e6e9ef 细边/极轻阴影；唯一靛蓝 #4f46e5 强调 + 语义色仅小面积（图标块/pill/点）；自托管 Inter Variable 48KB + JetBrains Mono Variable 40KB（@fontsource-variable，SIL OFL LICENSE 入库，@font-face/preload；静态 allowlist/MIME/package-data/wheel 断言）；标题全无衬线、数字 tabular-nums；暗色主题重定为纯中性 slate（#090b10/#11141b/#1e2430/#818cf8）。
- 布局/组件重做：侧栏（品牌渐变 mark/环境 chip/5 图标导航+故障 badge/Telemetry 卡/状态 pills/只读/版本/快捷键）；顶栏 63px（面包屑/Command Palette 触发/实时/时钟/主题/暂停 ghost/刷新 primary）；Hero 单句（去掉重复）+ 34px 状态图标；KPI 26px；纯白 probe tiles（28px 语义图标块，去除渐变底）；配置双版本/生效判据/最近发布；采集链路+五源 pill；区域+折线 SVG 活动图（渐变面积、2px 线、末端点、错误/故障标记、hover title）；行式故障/最近动态；时间线/快照/故障/回放全按 tokens 重绘；卡片 stretch 对齐（351/300/329）；Command Palette（Ctrl/⌘K）分组搜索页面/故障/快照、↑↓/Enter/Esc、直达深链（E2E +4 项）。
- 可读性/无障碍：正文字号 12.5–13px；非 SVG 可见 <10px 文本 overview 78→12、timeline 626→1、incidents 69→9；light muted #5c687a / faint #667085 通过 AA；E2E a11y/对比度 0 违规；主题深色 body rgb(9,11,16)/card rgb(17,20,27)；sidebar 240 更新断言。
- 实测：VM v1.7.0（六服务 active，/api/overview version=1.7.0；字体 200；style 65.7KB/app 86.7KB）；Windows Playwright Chromium 真 VM：console 0 error/warning，Inter/JetBrains Mono 加载 true；1440×1000：sidebar 240、topbar 63、hero 1129×136、KPI 4×273×102、cards 351/300/329、sh 1436、无横向溢出；390 sw=390、sh 2973；E2E 本地 Chromium + Firefox 61/61；真实 VM 新截图 12 张 artifacts/screenshots/ui-v1.7-*.png；docs/images/ui-v1.7/ 10 张。
- 文档/报告：docs/UPGRADE8.md（逐项复盘/设计系统 tokens/组件清单/实测/边界）；README 预览换 v1.7 新图 + v1.7 条目 + 徽章 1.7.0；CHANGELOG 1.7.0；TESTING/COVERAGE 61 项；check_repo 增 UPGRADE8；报告重排仍 30 页（新增 10.9）；quality 证据与 e2e-report 待最终重生成。
- 待收尾：重跑 91 tests/coverage/mypy/ruff/R3 replay/E2E 双浏览器 → commit/push → CI 三 job → tag v1.7.0 触发 Release workflow（自动 build/export/checksums/gh release）→ 本地最终导包 → 清理自动化 key/.dev；用户 Chrome 刷新即见 v1.7。未变 P0：live-VM CI、scenarios 拆分；P1/P2 见 UPGRADE7/8 §5；报告 30 页已上限，若要求报告突出新 UI 可替换 10.6。

### 2026-12-23 23:26–23:31 CST — v1.7.0 收尾实测：CI 全绿、自动 Release、最终导包与清理
- 本地最终门禁：91 tests OK（89+2 skip）；coverage 48%（4,949 / 2,584 missed，gate 47）；ruff clean；mypy 31 files Success；R3 replay 48/48、33/33；repo-check OK（41 required files、55 links、3 YAML）；修复并更新 test_web_ui 断点/新字体 token 契约；E2E 本地 Chromium+Firefox 各 61/61；真实 VM v1.7.0 截图 12 张 & docs/images/ui-v1.7/ 10 张。
- 提交 **cc39f8a** feat(ui): v1.7 modern enterprise console redesign；推送 main。**CI run 51368421225 completed/success**：offline-checks（91 tests/mypy 零豁免/R3 replay/coverage gate/含字体 wheel 打包）success；ui-e2e（Chromium + Firefox 各 61/61）success；bpf success。
- tag **v1.7.0** → **Release run 51368978382 completed/success**：https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.7.0 7 资产 uploaded（wheel 262,767B、sdist 300,009B、PDF 2,584,418B 30 页、DOCX 2,469,047B、submission zip 29,365,922B、tar.gz 29,034,126B、SHA256SUMS.txt 762B）。
- 最终本地导包 LinuxTrace_submission_20261223-232633（zip，含 v1.7 新 UI/字体/UPGRADE8/截图/30 页报告）；报告重排仍 30 页。收尾：保留 VM 运行 v1.7.0、移除自动化 authorized_keys/WSL key/helper/.dev；UI 隧道保留供用户刷新体验；用户 Chrome F5 即见 v1.7.0 新界面。
### 2026-12-23 23:45–00:05 CST — 第九轮：v1.8.0 反过度设计研判 + 新生可用性收敛（删除 Command Palette 等花瓶、真 VM bug 修复）
- 用户追问：是否冗余没用、不做花瓶/过度设计、一切贴合实战、新生会不会用得舒服。先承认 v1.7 有明显为“大厂感”加的东西，逐项按“直接回答 5 个真实任务吗”筛选，结果写入 docs/UPGRADE9.md（KEEP/REMOVE/MERGE/REORDER/CLARIFY 表）。
- **删除**：Command Palette 整体（HTML/CSS/130 行 JS/4 E2E/当前文档宣称）；假 Workspace chip（不可点击）；全站英文 eyebrow（PROBES/CONFIGURATION/… 与 4 个页面 eyebrow）；侧栏重复采集卡+计数+modePill；顶栏跳秒时钟（updateClock/dtClock/定时器）；面包屑品牌重复；Hero kicker+光晕；侧栏键盘提示；刷新主按钮改普通白底（不再占唯一 CTA）；pulse 峰值重复统计；mini 故障分数重复；配置卡 S02 长例压缩；反证标题 raw rule id 可见化删除。
- **重排/说人话**：总览顺序改 故障态势+最近动态 → 业务探测+配置版本 → 采集链路+活动图（首屏 y≈335 可见故障卡；hero 136→111px、页面 1436→1353px）；候选卡中文主标题（Nginx 监听端口变更/后端进程停止/静态页内容变更…13 个映射）raw candidate 小号等宽保留；mini/inc 列表 top 候选中文；理由行改 42px+1fr：+分｜中文理由主，第二行小号 meta rule_id · event_kind · 时间 · event_id；Audit 身份加“登录用户 → 有效用户”说明；快照角色加中文后缀；动作时间线中文标签（校验配置/重载 Nginx/恢复配置）+ 真实命令；侧栏一行上手提示 sudo make scenario CASE=S03；顶栏只留当前页名+sub+实时同步+主题/暂停/刷新。
- **真 VM 抓到的 bug**：在真实 VM（数据与此前不同：近期 4 条已恢复 incident，含 reset 期间 0 候选）/incidents 复查时发现动作时间线显示 [object HTMLElement]（字符串 + h('b') 拼接；E2E fixture 只断言 action 数量没断言文案）。修复：拆成独立文本节点/元素，加中文 actionLabel；新增 E2E 回归断言 actionText 含“恢复配置”且无 [object；真 VM 复测显示 校验配置/重载 Nginx/恢复配置 + 真实命令。
- **代码/测试**：index 13,522→11,383B（−15.8%）、app.js 86,657→80,486B（−7.1%）、style.css 65,691→58,374B（−11.1%），合计 −15.6KB；grep 确认被删标识 0 命中；contract test 断言这些过度设计 ID 不再出现；E2E 删 4 个 palette、加 2 个收敛/1 个中文候选/1 个动作回归 = 60 项；本地 Chromium 60/60（v1.8.0）、Firefox/其他最终门禁见收尾。
- **版本/文档**：1.8.0；CHANGELOG 1.8.0；README 徽章/预览换 ui-v1.8 截图 + v1.8 条目 + v1.7 历史标注；TESTING/COVERAGE 60 项；UPGRADE8 顶部历史提示；UPGRADE9 新建；check_repo 增 UPGRADE9；报告重排仍 30 页（10.9 更新为 v1.7→v1.8 + cover）；真 VM 新截图 8 张 artifacts/screenshots/ui-v1.8-* 与 docs/images/ui-v1.8/ 8 张。
- 待收尾：91 tests/coverage/mypy/ruff/R3 replay/E2E 双浏览器最终重跑 → commit/push → CI → tag v1.8.0 触发 Release workflow → 本地最终导包 → 清理自动化 key/.dev；VM 已运行 v1.8.0（events 3,644/open 0/六服务 active；系用户侧重置/触发后的当前真实状态）。仍 P0 live-VM CI/scenarios 拆分，P1/P2 边界不变；下一步建议做真实新生 5 人任务观察而非继续加功能。

### 2026-12-24 07:56–08:05 CST — v1.8.0 收尾（次日晨）：CI 全绿、自动 Release v1.8.0、VM 离线说明与清理
- 隔夜恢复检查：commit **82c7abb**（v1.8 反过度设计收敛）的 CI run **51376108902 completed/success**：offline-checks（91 tests/mypy 零豁免/R3 replay/coverage gate/含字体 wheel）success；ui-e2e（Chromium + Firefox 各 60/60，含新收敛/中文候选/动作回归断言）success；bpf success。
- tag **v1.8.0** → Release run **51468281604 completed/success**；https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.8.0 7 资产 uploaded：wheel 260,688B、sdist 299,716B、PDF 2,586,162B（30 页）、DOCX 2,469,294B、CI submission zip 33,232,325B / tar.gz 32,899,031B（20261223-235730）、SHA256SUMS 762B。
- 本地最终导包 **LinuxTrace_submission_20261224-000223.zip**（v1.7 之后已生成；含 v1.8 新 UI/中文字段/字体/ui-v1.8 截图/UPGRADE9/30 页报告/quality 证据）。
- **实验室 VM 过夜后离线**：Windows SSH 隧道进程在会话暂停时被结束/连接拒绝；WSL 探测 192.168.41.159:22 超时（lab VM 可能已关机/休眠）。v1.8.0 在离线前已同步并实测（version=1.8.0、六服务 active、截图与真 VM bug 复验完成）。当前网页 18765 打不开是 VM/隧道不在线，不是 v1.8 回退。待 VM 重新开机后重开隧道即可；远端自动化 key 未能在线删除，需 VM 上线后清理；本地 ~/.lt_vm_pass、~/.ssh/lt_ed25519*、~/lt_vm_exec.py 与 D:/LinuxFinal/.dev 已删除。
- 记录更新：UPGRADE9 §7 交付/CI/Release/VM 离线说明；本 PROGRESS；最终 docs commit 后重新导出（最终时间戳以 artifacts/exports 最新目录为准）；CI 对 docs commit 再跑一次确认绿。
### 2026-12-24 08:05–08:40 CST — 第十轮：v1.9.0 证据可信度深化（关联故障/零候选诚实呈现/全视图对比度审计/114 tests·52% coverage·67 E2E）
- 用户要求“再次深度思考、发挥智能、全面详细优化”。不再换皮；基于真 VM 数据与工程底层：
- **同时间窗关联故障**：故障详情新增 relatedIncidents（当前列表内 opened_us 相差 ≤15s，最多 4 条）→ 列表块“同时间窗的其他故障（可能同一根因）”，含中文标题/状态/中文候选+分数；点击 openIncident 并同步列表与 hash；明确“可能”，不改后端规则/不合并 incident；无同窗不渲染。真 VM 上带候选根因立刻带出另 3 条（2 条 0 候选瞬态 + entry）。
- **零候选诚实呈现**：不再显示“首位 无候选 0/100”/列表 0/100 进度条/mini 0/100；改“未生成达到门槛的候选（证据不足，不等于系统正常）”，说明两类原因（无匹配配置/服务状态变化；启动/恢复瞬态），引导回放核对；inc 列表/mini 同步。真 VM 两条 0 候选 incident 验证。
- **E2E 全五视图 a11y+WCAG 扫描**：对 active view 所有可见含文本元素按实际背景计算对比度（正常 ≥4.5/大字 ≥3.0），检查可见按钮/链接可访问名、input/select label；第一遍抓到 3 个真问题并修：KPI 彩色●文本→CSS .kpi-dot（不再算文本）；.sb-icon 白字亮绿/琥珀/红（2.62 等）→固定深色 #067647/#b54708/#b42318；回放当前行 faint 时间戳 4.39→muted。第二遍五视图 0 违规（539 控件：13/137/5/8/376）。
- **E2E 60→67 项**：+关联展示 +关联点击/列表/hash 同步 +5 视图扫描；临时 fixture 副本插入 1 条同窗伴随 incident（tracked fixture 未改）；Chromium + Firefox 各 67/67，console/page/API 0。
- **测试 91→114 / 覆盖率 48→52%**：新增 tests/test_timeutil.py 8、tests/test_journal_tail.py 5、tests/test_state_generation.py 10；最终 WSL 114 tests（112 pass+2 skip）；coverage **52%（4,949/2,399 missed）**（journal 100%、timeutil 100%、state 98%）；ruff clean；mypy 31 files Success；R3 replay 48/48 & 33 对。门禁 47→**50**；Makefile coverage 补上 --fail-under=50（之前只有 CI 有）；CI 过时文案修正：job 91→114、mypy step gradual/core exempt→full package zero exemptions、E2E 57→67、coverage gate 50。
- **真 VM**：08:32 CST 同步 v1.9.0、重启 web；root make test **114 OK**、smoke 11/11、六服务 active、version=1.9.0；真机截图 ui-v1.9-incidents-1440.png、ui-v1.9-incident-zero-candidate-1440.png（docs/images/ui-v1.9/ 2 张）。VM 重新开机后重开了 WSL SSH UI 隧道。
- **文档/报告**：UPGRADE10.md、README（1.9.0 徽章/114 tests/67 E2E/52%/v1.9 bullet/预览换 ui-v1.9 incidents）、CHANGELOG 1.9.0、TESTING、COVERAGE 重写、TYPECHECK、check_repo 增 UPGRADE10；报告加 10.10 + cover/appendix 仍 **30 页**；E2E 报告 version 1.9.0 / 67 checks；quality artifacts 重生成。
- 待收尾：commit/push → CI → tag v1.9.0 → Release workflow → 最终导出 → 清理 WSL/VM 自动化 key 与 .dev（保留 UI 隧道供用户查看 v1.9.0）。未变：P0 live-VM CI / scenarios 拆分；规则层未合并/未改瞬态开故障语义；无真实新生用户研究/axe 全量/WebKit。

### 2026-12-24 08:33–08:45 CST — v1.9.0 收尾：CI 全绿、自动 Release、最终导包与清理
- **CI run 51474078122 completed/success**（commit 3c5d44d）：offline-checks（ruff clean、mypy 31 files 零豁免、114 tests、coverage gate 50%（实测 52%）、R3 replay 48/48、repo-check 43 files/65 links、wheel/sdist 含字体）success；ui-e2e（Chromium + Firefox 各 **67/67**，含关联故障与五视图 a11y/对比度）success；bpf-object-build success。
- **Release run 51474569612 completed/success**（tag v1.9.0 → release.yml）：https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.9.0 7 资产 uploaded：wheel 262,300B、sdist 308,349B、PDF 2,595,195B（30 页）、DOCX 2,470,300B、submission zip 34,254,345B、tar.gz 33,915,641B（20261224-003802）、SHA256SUMS.txt 762B。
- **真 VM 在线**：v1.9.0；root make test 114 OK、smoke 11/11、六服务 active、/api/overview version=1.9.0；重开 WSL SSH UI 隧道，http://127.0.0.1:18765/ 可访问 v1.9.0；真机数据 4 条 incident 关于联/零候选验证，截图 ui-v1.9-*.png。
- 最终本地导包 LinuxTrace_submission_20261224-083334（最终 docs commit 后重新导出，时间戳以最新目录为准）；报告 30 页（10.10 v1.9）。收尾：清理 VM authorized_keys 两条自动化公钥（旧+新；用户仍可密码登录）、WSL ~/.lt_vm_pass ~/.ssh/lt_ed25519* ~/lt_vm_exec.py、D:/LinuxFinal/.dev；隧道保持运行。
### 2026-12-24 08:50–09:10 CST — 第十一轮（v1.9.1）：面向标准 GitHub 项目的文档与文案重构
- README 重写（35KB → 8.4KB）：按标准开源项目结构（概览/截图/功能/架构/快速开始/使用/质量/目录结构/文档/适用范围/贡献与许可/致谢），移除逐轮迭代长文、内部状态表、说明性废话与重复叙述；截图改为 docs/images/screenshots/ 当前界面。
- docs/ 结构整理：UPGRADE2–10、PROGRESS、WORKLOAD 移至 docs/development/（保留原始开发记录）；新增 docs/README.md 文档索引与 docs/development/README.md；公开文档仅保留使用/设计/实验/质量类。check_repo 必需文件同步（50 files，74 links OK）。
- 重写 CHANGELOG（Keep a Changelog 格式，全部版本精简条目；新增 1.9.1）；重写 CONTRIBUTING、SECURITY、TESTING、COVERAGE、TYPECHECK、AGENTS.md；清理 DESIGN/EXPERIMENTS/REFERENCES 的元叙述与过期路径；更新 PR 模板测试数。
- UI 文案精简：标题/侧栏/顶栏/五个页面说明与空状态、Hero、卡片副标题、候选/理由/快照/回放/回放条幅等；去掉括号式解释、重复强调与口语；修复 0 候选故障在列表仍显示“首要候选 无候选 · 0/100”的残留显示（改为“暂无候选 · 证据不足”，与详情一致）；E2E 回放条幅断言同步。
- CI job/step 名称改为标准简洁命名；pyproject description 精简；version 1.9.0 → **1.9.1**。
- 真 VM 重新部署 v1.9.1（08:56 CST）；真机重拍 9 张截图（overview light/dark/mobile、incidents、zero-candidate、timeline、timeline-search、snapshots、replay）；真实数据验证新文案与列表 0 候选显示（events 14,064→…、4 条已恢复 incident）；root 114 tests 待最终命令复核（此前 v1.9.0 已 114 OK）。
- 待收尾：重跑 114 tests/coverage/ruff/mypy/R3 replay/E2E 双浏览器 → 重建 30 页报告（路径更新）→ commit/push → CI → tag v1.9.1 → Release → 最终导出 → 清理自动化 key/.dev，保留 UI 隧道。
- **v1.9.1 收尾（09:05 CST）**：本地最终门禁 114 tests OK（112+2 skip）、coverage 52%（4,949/2,399，门禁 50）、ruff clean、mypy 31 files、R3 replay OK、Chromium+Firefox E2E 各 67/67、repo-check OK（50 files/74 links）。真 VM：v1.9.1 root 114 tests OK、smoke 11/11、六服务 active。CI run **51478208453 completed/success**（新 job 名：Offline checks / Browser E2E / eBPF object build）；tag v1.9.1 → Release run **51478597646 completed/success**，7 资产：wheel 250,719B、sdist 271,120B、PDF 2,595,298B（30 页）、DOCX 2,470,328B、submission zip 38,365,681B、tar.gz 38,022,644B（20261224-010244）、SHA256SUMS 762B。GitHub 仓库 description 更新为 "Configuration-change auditing and explainable incident analysis for Linux. Audit + snapshots + Nginx probes + optional eBPF + guarded restore."（topics 保留 15 个）。报告重建仍 30 页；截图 docs/images/screenshots/ 9 张（v1.9.1 真机）。最终导包见 artifacts/exports 最新 LinuxTrace_submission_20261224-*；清理 VM authorized_keys 自动化公钥与本地 key/.dev，UI 隧道保留。

### 2026-12-24 12:38–13:00 CST — v1.9.2：独立复核后的正确性修复
- 复核发现并修复：离线 `analyze(boot=None)` 按每个 boot 独立分析再合并（双 boot 同类失败不再合并）；总览用重载动作自身 boot 的 `service.state` 核对 applied，使非基线配置在重启后仍显示 disk==running；`prune` 同时保护 `incident_candidates.counter_json` 引用的 probe；纠正「游标与事件同事务」文档口径（逐条提交 + 幂等重放，checkpoint 独立）。
- 回归测试 114 → 118（新增 `tests/test_overview.py` 2 项、`test_engine.py` 双 boot 1 项、`test_prune.py` counter-evidence 1 项）；本地/VM root 门禁通过：ruff、mypy 31 files、coverage 52%（4,964 statements / 2,383 missed，engine 93%、overview 93%）、repo-check（51 files/74 links）、R3→R4 回放门禁。
- 真 VM（v1.9.2，重启 collector/web）：118 tests root OK、smoke 11/11、六服务 active；`/api/health` 与 `/api/overview` 返回 version 1.9.2、rule v2、config_state applied。
- **R4 完整现场验收**（2026-12-24 12:48:36–12:54:58 CST，commit 7a526b4，rule v2）：**S01–S16 ×3，48/48 pass，873/873 assertions，48/48 cleanup ok**；每场景断言数与 R3 相同；eBPF S03/ S05 通过（5×-98）；`artifacts/runs.csv` 现为 R4 48 行，旧 R3 归档 `artifacts/dev-runs/formal-r3-20261224-prev`；`artifacts/SUMMARY.md`、`artifacts/bpf/summary.json`、`artifacts/quality/replay_runs_r4.txt` 已更新。
- 本轮只做正确性与证据收口，不改规则权重、阈值或 rule_version。

### 2026-12-24 17:20–17:55 CST — v1.10.0（rule_version v3）：因果证据窗口、独立证据与 Audit 轮转修复
- 根因改造：business incident 的因果触发（config/static change、service.state、触发 reload）收紧到 [opened−window, opened]；证据观察窗口在未关闭时延伸到同 boot 最新事件、关闭后保留 resolved+late_event_seconds(10s)，`late_event_seconds` 首次生效。检测之后到达的日志/探针现在能真正修订候选 rev。
- 证据真实性：runtime_evidence 只由实际 activation/independent 推导；backend_stopped 的 field_match 改用状态事件，static 的 independent fallback 使用健康入口探针；无独立证据则记 missing，不再复用同一失败 probe 计分。missing sources 按因果窗口的变更类型计算，restore/无关后续变更不再追加 audit/bpf 要求。rule_version v2→v3，权重/阈值不变。
- 证据契约审计：scripts/verify_runs.py 对回放的所有候选逐项审计（score 加和、classification/runtime、reason/counter 事件存在、business field_match ≤ opened、field_match≠independent 事件）；R5 的 51 个候选审计 0 违规。
- Web 加固：Host 头只接受 127.0.0.1/localhost/::1/配置 host（DNS rebinding 403），Handler timeout=15s。
- 测试：新增 test_engine_semantics.py（5）与 Host 回归（1）、Audit 轮转/半行回归（2）；离线 118→126 tests，coverage 53%（5,031/2,383），ruff/mypy 31 files、repo-check、R5 replay 通过。
- 真 VM：126 tests root OK、smoke 11/11、六服务 active、API version 1.10.0/rule v3；**R5 最终验收**（09:42:48–09:48:59 UTC，commit a7d4e4d，rule v3）：**48/48 pass、873/873 assertions、48/48 cleanup**；eBPF S03 20261224-094334-S03-r3-b7p8 / S05 20261224-094425-S05-r3-zxzq PASS；回放 48 runs/2,577 events/33 pairs、51 candidates audit 0 fail。
- 发现并修复的首跑失败：首次 R5（09:31–09:37 UTC，commit 4facc1f）S06-r1 `audit_identity_present` 超时（47/48，870/873）。`auditd` 恰在写入瞬间把 audit.log 轮转为 audit.log.1；旧 AuditTail 只看新 inode，丢了旧文件未读尾部。修复：轮转时按 inode 查找并读尽旧文件尾部；checkpoint 按已读字节（修复半行被重复拼接）；keyed SYSCALL 缺 PATH 时保持 pending。失败包保留 VM `artifacts/dev-runs/formal-r5-flaky-*`。
- 证据归档：R4（v1.9.2，rule v2）移入 `artifacts/dev-runs/formal-r4-20261224-prev`，R3 保留 `formal-r3-20261224-prev`；当前 `artifacts/runs.csv` R5 48 行 commit a7d4e4d rule v3。

### 2026-12-24 17:59–18:20 CST — v1.11.0：并列强候选显式化、变质评估与重载时序竞态
- 不确定性：incident summary 新增 `top_tied`/`top_candidates`；UI 总览/列表/详情/回放显示“并列候选/并列首位”，并列候选卡都标 top，不再让字母序充当更强证据。历史 summary 兼容。
- 评估：verify_runs 增加 4 类变质检查（倒序、整体时间平移+换 boot、去 bpf、去 audit）对 48 runs 共 192 项全过；新增双根因 100/100 tie 回归与前端合同断言。
- 真 VM 新发现：首次 R6（10:06:52–10:07:58 UTC，commit df44453）在 S04-r3 失败（12 runs 中 11 pass，cleanup=False，随后停止）。根因：collector 在 systemctl reload 返回前 5.5ms 已观察到新 worker 代际；旧逻辑只接受 state.ts >= action.ts 而判 unknown，restore 后发布故障不关闭。修复：action payload start_us..end_us 窗口用于 applied_after_reload / reload_outcome / overview；新增回归测试。失败包保留 VM dev-runs/formal-r6-flaky-*。
- 修后重跑 R6：2026-12-24 10:12:37–10:18:54 UTC（commit e19a7b4）**48/48 pass、873/873 assertions、48/48 cleanup**，rule v3；eBPF S03 20261224-101325-S03-r3-zh9k / S05 20261224-101416-S05-r3-3end PASS；回放 2,580 events/33 pairs/51 audit/192 metamorphic 检查全过。
- VM 129 tests root OK、smoke 11/11、六服务 active、API 1.11.0/v3/baseline。R5 归档 `artifacts/dev-runs/formal-r5-20261224-prev`；当前 artifacts/runs.csv 为 R6 48 行 commit e19a7b4。本地离线 129 tests，coverage 53%（5,059 statements / 2,388 missed）。

### 2026-12-24 19:43–20:10 CST — v1.12.0：恢复回滚的故障注入与证据闭环
- restore 重构：`_rollback_config` 在 apply 失败/安装哈希不符/初始 reload 异常时统一回滚；回滚前记录当前 worker 代际，回滚后校验内容 sha、mode/uid/gid、reload rc=0 以及新代际，四项都成立才 rolled_back。rollback 安装/重载失败/内容不匹配被捕获进 action.restore 的 rollback payload 并留痕，不再以未处理异常逃逸或误报成功；备份失败在安装前 blocked；static 回滚同样验证内容/元数据/删除结果。
- 新增 `tests/test_restore_rollback.py` 5 项故障注入（完整回滚、回滚安装抛错、reload 非零、哈希不符、备份失败）；离线 129→134 tests，coverage 53%→55%（5,097/2,273），restore.py 32%→67%。
- 真 VM root 134 tests OK、smoke 11/11、六服务 active、API 1.12.0/v3/baseline；R7（19:51:54–19:58:11 CST，commit e098cd6，rule v3）**48/48 pass、873/873 assertions、48/48 cleanup**；回放 48 runs/2,577 events/33 pairs/51 audit/192 metamorphic 全过；eBPF S03 20261224-115241-S03-r3-f6ck、S05 20261224-115333-S05-r3-aesf PASS。R6 归档 `artifacts/dev-runs/formal-r6-20261224-prev`。
- **GitHub 发布收尾（v1.11.0）**：`docs/RELEASING.md`、PEP 561 `py.typed`、`pyproject[project.urls]`、`.gitattributes`、SECURITY 版本表与 CI wheel 断言；提交 `cb228d2` 已推送，annotated tag `v1.11.0` 已推送。CI run **51573511561** completed/success（commit cb228d2，三 job：offline checks / Chromium+Firefox E2E 67×2 / eBPF object build）；Release run **51573518379** completed/success；GitHub Release v1.11.0（published 11:16:51 UTC）发布 7 资产：wheel 254,051B、sdist 278,060B、PDF 2,595,298B、DOCX 2,470,328B、submission zip 38,405,766B、tar.gz 38,059,373B、SHA256SUMS 764B。
- **v1.12.0 发布**（2026-12-24 12:01 UTC）：tag `v1.12.0` / 提交 `ba51a5b`；CI run **51580622963** completed/success（三 job），Release run **51580632361** completed/success，Release 7 资产：wheel 254,515B、sdist 279,658B、PDF 2,595,298B、DOCX 2,470,328B、zip 38,412,531B、tar.gz 38,066,072B、SHA256SUMS 764B。

### 2026-12-24 20:00–20:25 CST — v1.12.1：self-hosted Live VM CI 真正跑通
- 在 VM 注册 GitHub Actions runner `linuxtrace-lab-vm`（root systemd service；labels self-hosted/Linux/X64/linuxtrace-vm），新增 `.github/workflows/live-vm.yml`（只允许 workflow_dispatch、main、canonical repo；checkout → 部署到 /home/lh034/LinuxTrace → root 单测+smoke → 可选 S01–S16 acceptance → 上传 live-vm-<run_id> artifact；不写回 main）。
- 第一次 dispatch **51582346111**（commit 5c001ef）7/16 pass：9 个失败全都只是 `audit_identity_auid_known`，因为 systemd 启动的 root runner 的 audit loginuid 未设置（4294967295），与人工 sudo 会话不同。修复：acceptance step 写入 `/proc/self/loginuid`=lh034 uid（uid 仍 root），push fb220db。
- 第二次 dispatch **51583045583**（fb220db）**success：16/16 runs、291/291 断言、16/16 cleanup、rule v3**，artifact live-vm-51583045583；伴随 CI **51583023949** success；失败 run 保留在 Actions 历史未删除。版本 1.12.1（纯 CI/docs patch，R7 代码仍 e098cd6）。
- **发现并修正 live VM CI 的 eBPF 盲点**：workflow 的 `rsync --delete` 删除未被 Git 跟踪的 `bpf/lt-bpf-bind`；51583045583 的 smoke 依赖旧的运行中进程且 repeat=1 acceptance 不断言 eBPF，因此该成功未覆盖 eBPF。修复：排除 built bpf 输出、部署后重启 collector/web、检查 eBPF active、验收后跑 `scripts/bpf_test.py` 并上传 `lt-live-bpf.log`+`summary.json`。第三次 dispatch **51584936645**（commit 615be6e）success：16/16、291/291、16/16 cleanup，eBPF S03/S05 evidence PASS；版本 **1.12.1→1.12.2**。
- **v1.12.2 发布**（2026-12-24 12:34:43 UTC）：CI **51585893019** success，Release **51585900312** success，tag `v1.12.2` 7 资产（wheel/sdist/report/submission/SHA256）。发布后 VM 已恢复 R7 48-run 原始 artifacts 并同步至 `6966c87`，API 1.12.2/rule v3/baseline，七服务（含 runner）active。
