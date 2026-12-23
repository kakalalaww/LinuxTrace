# 第二轮深度审查与优化记录（UPGRADE2，v1.1.0）

> 触发：用户要求“全面详细研判，继续深度优化升级迭代”。时间：2026-12-23 17:01–17:35 CST（09:01–09:35 UTC）。原则不变：先审查真实系统与代码，再改；每项以真实运行/测试佐证；不把计划或预期写成结果；旧数据保留在 artifacts 与 dev-runs。

## 1. 深度研判：发现了什么

| 编号 | 问题/缺口 | 证据（改前） | 严重度/影响 |
|---|---|---|---|
| F1 | **CLI 故障详情崩溃**：linuxtrace incidents <id> 在 _print_incident 里取 r["points"]，而 storage 行只有 weight；且 incidents <id> --json 不输出 JSON | VM 复现：KeyError: 'points'（Traceback cli.py:145），仅打印 #1 标题即中断；--json 输出文本 | 真实用户会看到崩溃，必须修 |
| F2 | **API 证据字段不一致**：/api/incidents/<id> 的 reasons 缺 points/ts_us（前端显示 +undefined、时间—）；CLI 与 API 行形状不同 | 15:00 前 UI 截图文本/浏览器 innerText 发现 | 解释链核心展示不可用；15:05 已修展示层，但 CLI 仍崩（F1）且无契约测试 |
| F3 | **采集健康语义不准**：audit/nginx_error 游标只在有新事件时 updated_us 更新，空闲时 last_poll_age 很大；configured 表达式复杂易错；bpf 只按文件存在判断 | 长期运行 2h 后源年龄误报，UI chip 依据 cursor_present 而非真实轮询 | 可能把正常空闲误判不健康 |
| F4 | **/api/metrics 分桶 incidents_opened 恒 0**：代码按 event.kind=="incident.opened" 计数，但系统从未写这种事件（incidents 在表里）；probe_ok/errors 桶也没填 | 读取 server.py _api_metrics 与真实 API 输出（buckets 中 incidents_opened 全 0） | 监控指标 API 给出错误数据 |
| F5 | **长期运行分析成本随历史事件线性增长**：collector 每轮 fetch/analyze 整 boot 全部事件；web overview/health 同样全量 | 2h 后 DB 29,513 events/26MB；实测每轮 fetch 0.19–0.23s + analyze 0.11–0.18s（RSS 108MB 过程）；旧 collector RSS 186MB | 本轮基准（短 DB）未暴露；长期 CPU/延迟/内存变差，违反持续运行目标 |
| F6 | **重启游标回归无自动化测试**：15:40 修的 checkpoint 嵌套 bug 只靠人工清 DB 验证 | 若再改 tail，旧日志重放/journal TypeError 可能复发 | 必须有回归测试 |
| F7 | **恢复仅 config 角色**：static 权限故障只能由场景脚本 chmod，CLI restore static-xxxx 被判 target_not_allowed | DESIGN §11 限制；S08 cleanup 用 ctx.chmod_static | 恢复闭环不完整，S08 贴近生产时仍需人工命令 |
| F8 | **eBPF cgroup 目标静态**：loader 启动时 stat cgroup inode 后不再更新；systemd Requires 会随 nginx 重启，但手工/其他方式重建 cgroup 时过滤器失效（旧目标不再匹配） | 旧 bind_trace.c 仅启动设置一次；DESIGN §10 写明需重启 bpf 服务 | 可用性/鲁棒性缺口 |
| F9 | **基准生成器自身开销/连接噪声**：v1 每请求新建 TCP 连接，2vCPU VM 上客户端开销大、约 0.06–0.08% 错误、RPS 仅 3.2–3.4k | artifacts/bench/bench_20261223-064413.csv | 基准难以反映采集器真实开销，需改进方法并保持旧数据 |
| F10 | 文档未覆盖上述升级；版本仍 1.0.0；单测 46 对新功能无覆盖 | git/test 记录 | 交付一致性 |

**通过审查确认没有问题/保留的行为：** 读请求分页/参数校验（limit 0/9999/cursor bad→422、404、POST 405）实测正常；Web 只读与 CSP 未变；恢复 config 路径 S13 仍通过；tail resume 逻辑本身在 15:40 后已修（本次补测试确认）；eBPF tracepoint offset/静态断言新增保护。

## 2. 做了什么（逐项与验证）

### 2.1 修复 F1/F2：CLI 证据归一化 + JSON + API 契约测试
- cli.py：_print_incident 使用 r.get('points', r.get('weight')) 与 r.get('event_kind')；incidents <id> 归一化 points/ts_us，并支持 --json 输出完整 incident（含 reasons、counter_evidence、missing_sources）；missing_sources 从 summary 取。
- 新增 tests/test_api_cli.py：真实 ThreadingHTTPServer + 临时 DB：
  - /api/incidents/<id> 每条 reason 含 points==weight、ts_us==event_ts_us、event.ts_iso；
  - POST /api/events→405；limit=0/cursor bad→422；未知→404；全部 GET 路由 200；
  - CLI incidents <id> 输出 +25 [field_match]、无异常；--json 可解析且含 points；
  - /api/overview 的 mode/rule_version/open_total、tail=1 最新 N 升序、metrics incidents_opened>=1 且 bucket 求和一致。
- 实跑（VM root）：修复前 linuxtrace incidents <id> Traceback KeyError；修复后正常列出 5 条证据/反证/缺失，rc=0；WSL 非 root 单测通过。

### 2.2 修复 F3/F4：健康语义与指标分桶
- collector 心跳增加 tails: {audit, nginx_error, journal, bpf}（本轮轮询是否实际可达/启用；bpf 还要求 events 文件存在）；heartbeat 保留原字段兼容。
- overview._source_health 重写：configured 显式映射；healthy = configured && 本轮 tail_active && heartbeat 未 stale；last_poll_age 在活跃时用心跳年龄（真实轮询 freshness），否则回退游标年龄；新增 tail_active/heartbeat.tails；保留 cursor_present。
- 前端 sources chip 使用 healthy（兼容旧字段），不再用 cursor_present 推断。
- /api/metrics：incidents_opened 从 incidents 表 opened_us 分桶；probe_ok/probe_errors 从 probes JOIN events 分桶；新增 nginx_errors 桶与 probe_ok_rate；仍返回 totals。
- 实测（benchmark v2 后）：/api/overview heartbeat age≈135ms，audit/nginx_error/journal/bpf healthy=true 且 last_poll_age≈135ms（不再因日志空闲显示旧年龄）；bpf tails=true；/api/metrics probe_results {ok:393, conn_refused:137(candidate 正常拒绝), timeout:18} ok_rate 71.72%（含 candidate 常态失败，不是故障率）。指标含 incidents 的测试见 2.1。

### 2.3 修复 F5：有界实时分析窗口（lookback=900s）与可复算 profile
- 新增 config analysis.live_lookback_seconds=900（校验 ≥ window_seconds；生产 configs/config.json 与 /etc/linuxtrace/config.json 同步）。
- 新增 src/linuxtrace/correlation/service.py：live_window_bounds / load_live_events / analyze_live。默认仅加载近 900s 事件；**若存在任何 status=open 的旧 incident，将其 opened_us−window_seconds 也纳入加载下界**，保证长期未恢复故障仍能继续收集证据并恢复；已 resolved 且超出窗口的旧事件不重复分析，库中历史 incident/revision 保持不变；离线 replay 仍全量、确定性不变。
- collector 循环改用 analyze_live；web /api/health、/api/overview、CLI status、overview.derive_overview 默认走有界加载（传入 incidents 时沿用）。
- 同库 A/B（真实 VM，2026-12-23 17:05–17:06 CST，旧 DB 29,513 events/26MB，readonly 进程连续 6 轮；改前/改后分别测量，非正式多重复基准）：

| 指标 | 改前（全量） | 改后（lookback 900s） | 观察 |
|---|---:|---:|---|
| 加载事件数 | 29,513 | 3,484 | 仅窗口内约 11.8% |
| fetch_events 中位 | ~0.195 s（0.192–0.226） | ~0.0185 s（0.017–0.024） | ~10× 降低 |
| analyze 中位 | ~0.144 s（0.113–0.182） | ~0.020 s（含另一次加载；总计时约 0.038–0.048 s） | 合计 0.33–0.40s → ~0.04–0.05s，约 8–9× |
| 进程 RSS 峰值 | 108,164 KiB | 40,564 KiB | 同负载下约 −62% |
| 旧 collector 进程 RSS | 186,024 KiB（运行约 2h） | 新 collector 进程 30,556 KiB（v2 benchmark 后约 3min） | 时长不同，仅作方向性观察；窗口上限是根因控制 |

- 说明与边界：改前/改后数字来自实时 stdout 捕获（见 PROGRESS）；scripts/profile_live.py / make profile-live 为后续可复算工具（修复其 bounded 分支重复 fetch 后，在小 DB 1,005 events 上 full/bounded 中位 fetch 0.0049/0.0044s、analyze 0.0004/0.0003s，两者相同合理因为全在窗口内）。有界窗口使超出 15min 的旧 incident 不再被迟到证据修订（离线 replay 不受限；长期开放 incident 已特别纳入）；这是明确 trade-off，写入限制。
- 新增 tests/test_live_window.py：旧事件被排除、旧 open incident 被拉回并保持 100 分、旧 resolved 不重放且存储保留。

### 2.4 修复 F6：游标恢复回归测试
- 新增 tests/test_tail_resume.py（3 个）：真实 Audit 行（复用 parser fixtures）写入临时 audit.log；Nginx error.log 两行；BPF JSONL 两行。验证：首次 poll 在 EOF 不读旧；追加新行只发新事件；**重建 Tail 对象（模拟 collector 重启）后不重放旧行，再追加仅发新事件**，DB 总数=2。同时断言 get_checkpoint 返回嵌套 cursor。
- 这直接覆盖 15:40 的重放/journal TypeError 根因；VM root/WSL 均通过。

### 2.5 修复 F7：受保护静态页恢复（role=static）
- restore.plan_restore 现支持且仅支持白名单内 config 与 static 两个角色（精确路径、role 与路径必须匹配；父目录非 symlink；目标 state=present；对象 sha/UTF-8/大小校验；当前需匹配最新 snapshot 或 expected sha）。
- restore()：static 分支不跑 nginx -t/HUP（静态文件不需要），而是：重新并发检查 → 备份当前内容+meta → 同目录临时文件原子 os.replace → 校验安装后 sha256 与 mode/uid/gid → 成功 applied+verified；失败回滚（备份原子写回并校验）或删除新建；每步写 action.restore（payload 含 role=static、candidate_check.skipped、new_mode/new_uid/new_gid、backup；无 reload_action_id）；成功不依赖 reload 代际，由探针自然 3 次成功 resolve incident。
- CLI：restore --snapshot static-xxxx --dry-run/--confirm 可用；预览显示 role 并说明 static 无需重载；config 路径与 S03/S13 行为不变。
- 场景 S08：cleanup 由 ctx.chmod_static 改为 restore(..., static_before snapshot, confirm=True)（真实走 CLI 库路径），新增断言 static_restore_via_cli_applied（role=static/stage=applied/verified=true/new_mode=420→0644）与 note；S08 断言 21→22。
- 实跑：单元 root 测试 test_static_restore_applies_content_and_metadata OK；2026-12-23 17:15 CST VM 真实 S08 run 20261223-091540-S08-r1-xjvr **pass=22 fail=0 cleanup=True**（该 run 归档 dev-runs/pre-upgrade2；正式 R2 再复验全矩阵，见 EXPERIMENTS）。
- 限制更新：只恢复 config/static 两类快照；后端进程/其他文件仍由场景 systemctl 等；静态恢复有校验/备份/失败回滚，但无 nginx generation 语义。

### 2.6 修复 F8：eBPF loader 自动跟随 cgroup 重建 + ABI 静态断言
- bind_trace.c：启动时 target 仍 stat cgroup inode；默认（非 --all 且未显式 --cgroup-id）循环每 ≥0.25s stat cgroup_path，inode 变化则更新 cgroup_filter map 并 stderr 日志 [lt-bpf] cgroup target refreshed: 旧 -> 新；--all/--cgroup-id 不受影响。服务单元仍有 Requires=lt-nginx（systemd restart nginx 会重启 bpf），自动刷新作为非 systemd/手工/不触发 Requires 场景的防御。
- bind_trace.bpf.c：新增 _Static_assert 校验本机 tracefs 布局的 enter fd/umyaddr/addrlen/syscall_nr、exit ret 偏移，错误布局编译期失败而非静默错读。
- 真实 VM 验证（手工 loader 独立于 systemd bpf 服务，/tmp 输出；归档 artifacts/bpf/upgrade_cgroup_refresh/）：
  - 启动 loader 目标 inode 26954；systemctl restart lt-nginx → 新 inode 27304；loader 日志出现 refreshed 26954 -> 27304；
  - HUP 改变 listen 18080→18081：捕获 nginx pid 563569 bind 18081 fd=10 ret=0 cgroup_id=27304 success=true；
  - guarded restore 回 18080：捕获 bind 18080 fd=7 ret=0 cgroup_id=27304；
  - 退出 lost_events=0；服务 restart 后在 09:14 的日志也显示新 target=26954（systemd Requires 重启）。
- 回归：S03/S05 正式 R2 仍须捕获（见 EXPERIMENTS 表）；旧事件/评分不受影响；成本每 0.25s 一次 stat，忽略量级。

### 2.7 修复 F9：基准 v2（keep-alive）并保留 v1
- scripts/benchmark.py：LoadRunner 增加 keep-alive（每 worker 持久 HTTPConnection；resp.will_close/错误时重连；--no-keepalive 可复现 v1 新连接模式）；CSV 增 connection_mode；metadata 标注 v2；其他 CPU/RSS/DB/延迟统计保持。
- 实跑 v2（2026-12-23 17:16:21–17:18:59 CST，warmup 3s、measure 12s、repeat 3、concurrency 8、同 VM 2vCPU；原始 artifacts/bench/bench_20261223-091621.csv + summary_20261223-091621.json；v1 原文件保留）：

| 组（v2 keepalive） | rps 中位 | p95 ms 中位 | host CPU% 中位 | collector CPU% | collector RSS MiB | BPF RSS MiB | DB Δ bytes 中位 | 错误/总请求 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| off | 5409.34 | 1.93 | 144.41 | 0 | 0 | 0 | 32,768 | 71/194,331 (0.037%) |
| collector | 5172.58 | 1.91 | 138.50 | 2.75 | 27.61 | 0 | 1,639,208 | 90/184,253 (0.049%) |
| collector_bpf | 4843.55 | 1.98 | 164.08 | 2.67 | 27.00 | 2.89 | 2,908,216 | 95/175,837 (0.054%) |

- 与 v1（新连接）对照：off rps 3409→5409 (+58.7%)、p95 2.57→1.93ms；collector 3234→5173 (+60%)、p95 2.68→1.91ms；bpf 3201→4844 (+51%)、p95 2.75→1.98ms。说明客户端新连接开销显著；但**错误仍约 0.04–0.05%**（v1 0.058–0.079%，并未消除；本轮未细分客户端超时/重连原因，keepalive 下仍有 timeout/重连，不能宣称零错误）；三组吞吐差异 -4.4%/-6.4%、host CPU 波动/同机 2vCPU 竞争仍在，**不据此宣称 collector 精确开销**。collector 自身 CPU 中位仍约 2.7%（一核%量级）、RSS≈27–28MiB、BPF loader RSS≈2.89MiB；DB 增长 +约1.6MB(collector)/+2.9MB(+bpf)/12s。基准仍为缩短口径（3s+12s×3×3），不外推生产。
- make benchmark 默认使用 keepalive，--no-keepalive 复现 v1 口径。

### 2.8 版本与测试
- __version__ 1.0.0 → 1.1.0（仅标识升级迭代；rule_version 仍 v1，规则未变，所以旧正式 run 的评分语义不变）。
- 单元测试：46 → **57**（新增 test_api_cli 4、test_live_window 3、test_tail_resume 3、restore static apply 1 root-only；另 static plan 测试替换原拒绝测试）。本地 WSL 非 root：57 运行，55 pass + 2 skip（inotify/static-apply root 条件）；VM root：**57 OK**（09:15 UTC）。
- git diff --check 无空白错误；compileall/node --check 通过。

## 3. 升级后正式验收与残余限制

- 正式验收 R2 在 commit c3d86c9 上重跑 S01–S14 × 3（独立 reset、eBPF enabled；2026-12-23 17:20:32–17:25:53 CST）。**结果：42/42 run pass、0 failed assertions、42/42 cleanup ok、744/744 断言通过**（S08 每 run 22 断言，其余 13 场景与 R1 相同断言数）；runs.csv 42 行 commit 均 c3d86c9；详见 docs/EXPERIMENTS.md 第 10 节与 artifacts/runs.csv。
- 仍未解决/明确限制：外部正式模板/通知；静态恢复仅内容+meta；有界窗口外的迟到证据不修订（离线 replay 可全量）；基准错误率未根除、同机竞争；未验证多日长稳/整机重启；bpf 依赖 x86_64/6.8 布局（已有静态断言）；原 46 单测/旧 741 断言的文档口径已更新为 57 单测（VM root 57 OK）与 R2 744 断言；报告已追加第九章并重生成（20 页 PDF，未套官方模板）。
- 归档：旧 formal r3 与升级前 S08 在 VM artifacts/dev-runs/pre-upgrade2；本地旧 formal 在 artifacts/dev-runs/（upgrade2 后本地 runs 用新 R2 替换）；benchmark v1/v2 都保留；eBPF refresh 与 perf profile 在 artifacts 下。
