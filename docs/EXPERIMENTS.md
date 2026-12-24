# 实验设计与实测结果（EXPERIMENTS）

> 数据来源：artifacts/runs.csv、artifacts/runs/<run_id>/、artifacts/bpf/summary.json、artifacts/bench/bench_20261223-064413.csv。以下数字均取自真实 VM 运行记录；失败样本一并保留。

## 1. 实验环境（实测，2026-12-23）

- 实验 VM：192.168.41.159（hostname lh034），VMware；Ubuntu 24.04.5 LTS；内核 6.8.0-163-generic x86_64；2 vCPU；7894 MiB；根 19G（fetch 时约 7.7G 已用/9.9G 可用）；UTC 系统时区，界面按 Asia/Shanghai 显示。
- 独立 Nginx 1.24.0（包安装，但默认 nginx.service 已 disable --now；只运行 lt-nginx.service：/usr/sbin/nginx -c /etc/linuxtrace-lab/nginx.conf -p /run/linuxtrace-lab/nginx/）；后端 Python 3.12.3 独立服务 19090。
- auditd 3.1.2 active，规则仅 key=linuxtrace_lab 的两条目录 watch（/etc/linuxtrace-lab/ 与 /var/lib/linuxtrace-lab/www/static/，perm=wa）；auditctl -l 已核验。
- eBPF：BTF/sys_enter_bind/sys_exit_bind 存在；自编 C+libbpf 程序经 clang 18.1.3 编译、gcc 13.3 链接 -lbpf -lelf -lz；linuxtrace-bpf.service active。
- 软件版本以各 run 的 environment.json 为准（含 git commit=114516c、nginx_version、python、kernel 等）。

## 2. 正式验收协议（REPEAT=3，真实 VM）

- 时间：2026-12-23 06:48:18–06:53:36 UTC（14:48:18–14:53:36 CST），42 个 run 约 5 分 18 秒。
- 顺序：S01,S02,...,S14 每个重复 r=1,2,3。实现：src/linuxtrace/lab/scenarios.py；命令等价于 sudo make acceptance REPEAT=3。
- 独立性：每个 run 开始前 reset_operational_state()：停 collector/web/bpf → 只清理本项目运行态（SQLite/-wal/-shm、objects/、restore-backups/、heartbeat、bpf-events）→ 恢复受控基线配置/静态页 0644/后端与 nginx active → 重新启动 bpf、collector（重建 baseline 快照/探针）、web。不清理 artifacts 与系统 audit。每个 run 独立 run_id=<UTC时间>-<case>-r<repeat>-<4位随机>。
- 每场景：ensure baseline（直接 HTTP 独立确认 + DB 探针记录）→ setup → action → 条件等待观察 → assertions → cleanup（guard restore/chmod/systemctl/helper 身份清理）→ 必须健康且本 run 无 open incident 才标记 cleanup ok。
- 标准答案仅存在于 expected.json/assertions（scenarios.py 内），诊断引擎只接收 events；场景名/期望值不进入分析器。
- artifacts/runs/<run_id>/：environment.json、commands.log、events.jsonl、expected.json、actual.json、assertions.json、metrics.csv、probes.csv、db.sqlite3 备份、restore-backups/（如适用）、run.json、error.txt（仅异常 run）。
- 统计口径：
  - top1：首位候选 == 标准首位（仅 S03/S06/S07/S09/S14/S13 对有明确 top 期望的场景；空值不计）。
  - alert_ms = (detected_us − opened_us)/1000 = 第二次连续失败探针与首次失败探针的时间差；受 1s 采样节拍影响，约 1.00–1.04×1000ms 属正常。
  - recover_ms = (resolved_us − detected_us)/1000 = 达到第 3 次连续成功恢复的时间；受 1s 采样影响，约 4.0–5.2s（S13 恢复另加恢复流程等待约 3.1s）。
- 正式结果（2026-12-23 14:53 CST 完成，commit 114516c）：**42/42 run pass，0 failed assertions，42/42 cleanup ok，共 741 条断言全部通过**。详见第 3 节表。

## 3. 正式 REPEAT=3 结果（R1，commit 114516c；最终 R2 见第 10 节）

原始：artifacts/runs.csv（42 行）。每场景 3 次独立运行；下列延迟为中位数（最小–最大），单位 ms。

| 场景 | 通过/3 | 每 run 断言数 | top1 | alert_ms 中位(范围) | recover_ms 中位(范围) | 备注 |
|---|---:|---:|---:|---|---|---|
| S01 同内容重写 | 3/3 | 6 | — | — | — | 无新 config 版本/无故障 |
| S02 改 listen 未重载 | 3/3 | 17 | — | — | — | modified_unapplied，无故障；Audit 身份正确 |
| S03 成功切换 18080→18081 | 3/3 | 26 | 3/3 | 1025.7 (1012.0–1030.6) | 4109.1 (4100.7–4111.6) | listen_port_changed 100 strong；恢复 applied |
| S04 语法错检查 | 3/3 | 22 | — | — | — | check rc≠0；publish check_failed；无业务故障 |
| S05 端口占用重载失败 | 3/3 | 27 | — | — | — | publish_failed bind_conflict 100；无业务故障；eBPF 5×-98 |
| S06 上游改错端口 | 3/3 | 24 | 3/3 | 1039.9 (1037.8–1040.5) | 4120.4 (4097.1–4162.6) | upstream_changed 100 strong；后端直连 ok |
| S07 仅停后端 | 3/3 | 18 | 3/3 | 1023.5 (1022.6–1034.9) | 4103.4 (4081.9–4112.8) | backend_stopped 100 strong；无配置变更 |
| S08 静态页权限 0600 | 3/3 | 21 | — | — | — | static_permission_changed 100 strong；entry 仍 ok；仅 static 失败 |
| S09 无关备注+停后端 | 3/3 | 20 | 3/3 | 1031.6 (1030.0–1038.6) | 4111.0 (4048.1–4146.2) | #1 backend_stopped 100；#2 unrelated 30 insufficient |
| S10 替换/删除/重建 | 3/3 | 16 | — | — | — | present→deleted→present；重建后继续监控 |
| S11 采集中断+对账 | 3/3 | 12 | — | — | — | gap 事件 + reconcile gap=true；audit 保留真实时间 |
| S12 离线缺 Audit 回放 | 3/3 | 11 | — | — | — | 与完整回放排序一致；missing audit/bpf |
| S13 正常恢复后再试无效 | 3/3 | 13 | 3/3 | 1008.1 (1007.8–1008.6) | 3090.6 (3088.1–3097.5) | 正常恢复 applied+verify；无效快照 blocked，环境不变 |
| S14 单抖动 vs 持续失败 | 3/3 | 14 | 3/3 | 1001.9 (1000.4–1008.4) | 5103.0 (5018.6–5181.6) | 单次失败探针恰 1 个不报；持续只开 1 条后 resolved |

- 42 run 的 assertions_pass 合计 741，assertions_fail=0；全部断言来自真实运行数据（expected 只做比较）。
- 3 次重复之间端口/时序有自然差异，断言全部稳定通过；更多原始值见 runs.csv 与各 run metrics.csv/probes.csv。
- S03/S06/S07/S09/S13/S14 的 alert/recover 受 1s 采样节拍量化；不把 ms 小数当微秒级精确度；报告为「基于 1s 探针周期的检测/恢复延迟」。

## 4. 各场景关键真实证据（示例）

以下 run_id 为正式 r3 的 artifacts/runs 目录（完整 r1–r3 见 runs.csv）：

- **S01** 20261223-064827-S01-r3-aw8q：同内容重写后 config 快照数不增、无 config.changed、entry 直连仍 ok、0 故障。
- **S02** 20261223-064842-S02-r3-g5m8：config-0001→config-0002 listen [18080]→[18081]；audit 身份 auid=1000(lh034)/euid=0(root)/exe=/usr/bin/python3.12/rename；运行 sha 仍 6510872ca9c0、磁盘 64c96233c73d；overview modified_unapplied；无故障。
- **S03** 20261223-064903-S03-r3-ud22：Audit 身份正确；nginx -t rc0；reload 后新 worker 代际 + 候选 18081 200 正文匹配；entry/static 均 top listen_port_changed 100 strong（五条规则 20+25+20+25+10）；eBPF 捕获 nginx bind 18081 ret0（另有恢复时 bind 18080 ret0）；缺失来源 []；guarded restore applied+verified；连续成功后 resolved，配置回到基线 sha。
- **S04** 20261223-064921-S04-r3-umj4：bad snapshot 785cd…；nginx -t rc=1 unknown directive "this_directive_is_not_valid"；无 reload、worker generation 不变、entry/static ok；publish check_failed，invalid_configuration 100；无 business incident；guarded restore 从坏磁盘状态 applied，check incident resolved。
- **S05** 20261223-064951-S05-r3-ygfc：nginx -t rc0；reload signal rc0；error.log bind() to 127.0.0.1:18081 failed (98: Address already in use) 5 次 + still could not bind；eBPF 捕获 5×ret=-98 errno=98 pid=nginx master；18081 由 helper python pid 持有（非 nginx），18080 仍 nginx；worker gen 不变、entry/static 仍 200；publish 域 bind_conflict 100 strong（reload_requested20+bind_failed50+old_service_alive30），无 business incident；保持占位超过 4.8s 重试窗口再释放，释放后仍旧代际健康；helper 按 pid+start_ticks 身份清理；restore 后 publish resolved。
- **S06** 20261223-065019-S06-r3-nrnj：upstream 19090→19091；entry 502、backend 19090 直连 200、static ok；error.log connect() failed (111: Connection refused) while connecting to upstream, upstream http://127.0.0.1:19091/health；upstream_changed 100 strong；restore resolved。
- **S07** 20261223-065043-S07-r3-c6ae：stop backend→service.state active→inactive；entry 502、backend conn_refused、static ok；无 config.changed/无新版本；worker gen 不变；backend_stopped 100 strong（日志 upgrade connect failed + 直连失败 + 状态转换 + time）；restart backend→resolved。
- **S08** 20261223-065107-S08-r3-y8gh：static-0001→static-0002 mode 0644→0600（同 sha 09…）；static.changed metadata_changes=["mode"], content_changed=false；error.log Permission denied (13) 路径 check.txt；audit chmod uid/euid/auid 匹配；static direct 403、entry direct 200；static_permission_changed 100 strong，无 entry/publish incident；chmod 回 0644→resolved。
- **S09** 20261223-065132-S09-r3-aeqt：comment-only config sem_changed=false；check/reload 成功、新 worker 代际；stop backend 后 entry 502/backend refused；backend_stopped 100 strong，#2 config_changed_unrelated 30 insufficient/no runtime/带 counter non_semantic_change；时间临近（5s 内）但被排除。
- **S10** 20261223-065153-S10-r3-h5d6：temp replace→config-0002 present(listen diff)；unlink→config-0003 deleted(sha null)；recreate→config-0004 present(sha=baseline)；再写 V2→config-0005 present(diff)；重建后继续监控；旧运行健康/无故障/worker gen 不变；cleanup restore applied。
- **S11** 20261223-065219-S11-r3-cbdk：collector stop→写 listen 18081→4.3s+后 start；collector.gap gap_ms≥3000（本 run 约 5.5s，见 actual）；reconcile config.changed source=reconcile, gap=true, occurred_unknown=true, inotify_observed=false, event ts=检测时间（比实际 write 晚数秒）；audit.file_write ts≈实际写入时间（早于检测）；overview gaps≥1 + modified_unapplied + collector 不 stale；无业务故障。
- **S12** 20261223-065232-S12-r3-u3te：fixture port-change-no-audit.jsonl（33 events，sources action/inotify/port/probe/state，无 audit）来自真实 S03；回放 entry 仍 listen_port_changed 100 strong；missing=[audit,bpf]；all evidence event ids 存在于 fixture；逆序输入同结果；full-audit fixture 排序相同且 audit 不缺。
- **S13** 20261223-065249-S13-r3-br3r：先切 18081+reload+展开 incident；guarded restore baseline applied+verified、entry resolved/ok；再写 bad snapshot（785cd…）并尝试 restore 该快照：stage=blocked、candidate nginx -t rc=1、当前 sha/bytes/worker gen 不变、entry/static 仍 ok；action.restore result=blocked_candidate_invalid；无新 publish incident。
- **S14** 20261223-065323-S14-r3-7uyr：抖动阶段恰好 1 个 entry 失败探针、无 incident；持续阶段多个失败探针（4 个）只开 1 条 inc-entry-…，再等 2.5s 仍 1 条 open；start backend 后 3 次成功→resolved；全 run 仅 1 条 incident。

## 5. eBPF 对照（M5）

- 设计/实现见 docs/DESIGN.md 第 10 节。正式验收中 enable_bpf=true、linuxtrace-bpf.service active；不改变评分表（无额外加分），仅作为证据来源/完整性：
  - S03 r3（20261223-064903-S03-r3-ud22）：bpf events=2：nginx pid 绑定 127.0.0.1:18081 fd=10 ret=0 success=true（cgroup 匹配）；恢复 HUP 又 bind 18080 ret=0；entry incident missing_sources=[]（audit+bpf 均有）。
  - S05 r3（20261223-064951-S05-r3-ygfc）：bpf events=5，全部 comm=nginx、cgroup 匹配、port=18081、ret=-98、errno=98、success=false，间隔约 500ms；publish incident top bind_conflict 100 strong、missing_sources=[]。
  - 对照消融（同一真实 events.jsonl 删除 source=bpf 后离线回放）：S03 entry/static 仍 listen_port_changed 100、status resolved，仅 missing_sources 变 ["bpf"]；S05 仍 bind_conflict 100，missing_sources ["bpf"]。→ **本实验集上 eBPF 没有改变 top1/分数**；它增加的是内核直接证据（errno=-98/EADDRINUSE、pid/fd/时间粒度）、缺失来源消失、以及对「为什么没切过去」的解释；代价：额外 root 服务、9–17KB 事件/次（S05 5 events）、基准中 BPF loader RSS≈2.89MiB、CPU 低于 0.01% 显示精度，cgroup 目录重建/服务重启时需要随 lt-nginx 重启。不宣称 eBPF 提升了准确率。
  - 手工 --all 诊断（未混入正式结果）：看到 systemctl/ss 等 AF_UNIX 等非目标 bind；cgroup 过滤后 S03/S05 只含 nginx 目标 cgroup 记录，证明过滤与 family 解析有效。
  - lost_events：多次实测 stderr 均 lost_events=0；ringbuf 满时 per-CPU 计数逻辑存在但未在正常负载触发。

## 6. 基准：采集与 eBPF 开销（缩短范围，真实 VM）

- 原始文件：artifacts/bench/bench_20261223-064413.csv、summary_20261223-064413.json（以及 bench.csv/summary.json）。
- 命令：python scripts/benchmark.py（Makefile: sudo make benchmark）；真实时间约 06:44:13–06:46:49 UTC（约 2.6 min）。
- 口径（**缩短**）：warmup=3s、measure=12s、重复=3、并发=8、三组轮换顺序；计划原建议 30s+120s×3 组×3，本次未执行完整时长，故结果只作方向性/本机局限，不是生产容量结论。负载：8 线程对 http://127.0.0.1:18080/health 每次新连接 GET，校验 200+linuxtrace-ok；同机 2 vCPU 运行生成器，故 host CPU% 可 >100%（两核合计），负载与采集争抢 CPU。
- 中位数（3 次）与观察：

| 组 | rps 中位 | p95 ms 中位 | host CPU% 中位（全核合计） | collector CPU% 中位 | collector RSS MiB 中位 | BPF loader RSS MiB | DB Δ bytes 中位 | 错误数合计 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| off（停 collector/web/bpf） | 3409.18 | 2.57 | 152.41 | 0 | 0 | 0 | 32,768 | 70 |
| collector（collector+web） | 3234.22 | 2.68 | 127.08 | 2.75 | 28.96 | 0 | 1,597,936 | 89 |
| collector_bpf（+bpf） | 3201.30 | 2.75 | 124.99 | 2.67 | 27.88 | 2.89 | 2,982,136 | 91 |

- 解读/限制：三组错误率约 0.06–0.08%（70/89/91 于约 11.4–11.9 万请求）且 off 也有，不能归因于采集器；本次未细分客户端关闭/端口 TIME_WAIT/超时原因；吞吐差约 5–6% 与 host CPU 下降同时出现，生成器与采集器同机竞争使该差不能直接外推为 collector 落地开销；collector 自身 CPU 中位约 2.7%（一核百分比量级），RSS 约 29 MiB；BPF loader RSS≈2.9 MiB、CPU 观测 <0.01%（0.0 显示）；DB 增长 collector≈1.6MB/12s、+bpf≈3.0MB/12s（含 4 探针/秒 + 事件/日志/DB WAL）。结论：应报告为「在本 2vCPU 同机饱和负载下可观测到小幅吞吐/延迟变化与额外存储增长，无法证明无损或通用开销」，后续需要独立负载机与完整时长再测。

## 7. 失败样本与修正

| 阶段 | 现象 | 根因/处理 | 结果 |
|---|---|---|---|
| setup | collector/Web 启动参数错误 | CLI 全局 --config 需在子命令前；修正 5 个 unit ExecStart | 重跑 setup 成功，五单元 active |
| 手工 S03/S05 | 第一次 S05 清理时提前释放占位后出现 2 条瞬时业务故障 | Nginx 重载 bind 失败会 500ms×5 重试；占位提前释放→Nginx 完成迁移；调整 S05 保持占位>4.8s 并验证旧代际健康 | S05 27/27 通过；如实保留在 dev-runs |
| S05 | top=70/100 即断言失败 | 旧服务存活探针证据晚于首轮分析；改等待完整证据(_wait_diagnosis) | 100 strong 通过 |
| S07 | 首轮失败：top 正确但多 config_changed_unrelated + counter | 连续场景共享 DB，前序 S06 的 120s 内 config 事件落入窗口；验收改为每 run 独立重置运行态 | 18/18 通过；单场景语义明晰 |
| S09 | 首轮 runtime_evidence 断言 0 is False | storage 返回 int 0/1；统一转 bool | 20/20 通过 |
| S14 | 两次失败均为测试代码：等待谓词用了 payload 不存在的 ts_us；ok_ev 列表索引 | 改查 store fetch / 取 [0] | 14/14 通过 |
| Web | stop linuxtrace-web 很慢（reset 50s） | SIGTERM handler 在 serve_forever 同线程调用 srv.shutdown() 死锁；改后台线程 shutdown | stop≈300ms；collector stop≈105ms |
| 重启重放 | 重启 collector 后旧 Audit/Nginx 日志被重放、journal TypeError | Store.get_checkpoint 返回外层 {source,cursor,updated_us}，各 tail 误当顶层；统一 unwrap 内层 cursor | 清空 DB 重启后无重放/无 traceback；正式 r3 全部正常 |
| Web | 模式 pill 显示 undefined；故障理由显示 +undefined/时间— | /api/overview 缺 mode/rule_version；API 证据行缺 points/ts_us 顶层字段 | 已补；15 张正式截图时 DOM 文本复核无 undefined |
| eBPF | make 用了内置 CC=cc 不认 -target bpf；缺 asm/types.h | BPFCC=clang、加 -I/usr/include/x86_64-linux-gnu | 编译成功；真实捕获成功 |
| eBPF | cgroup filter 在 systemctl restart lt-nginx 后失效 | 重启可能重建 cgroup 目录 inode；HUP 重载不重建；服务需随 nginx 重启 | S03/S05 HUP 场景 cgroup id 匹配；文档注明 |

## 8. 可复算与复现

- 正式一次重跑：sudo make acceptance REPEAT=3（会重置每 run 运行态 DB，约 5–6 分钟）；单场景：sudo make scenario CASE=S03；离线：./.venv/bin/linuxtrace replay --input tests/fixtures/port-change-with-audit.jsonl。
- 独立复算脚本：scripts/report.py 从 runs.csv 生成 artifacts/SUMMARY.md；scripts/bpf_test.py 从 events/actual 重新提取 eBPF 对照；scripts/benchmark.py 从 /proc 与 CSV 原始值算中位数。所有原始文件在 artifacts/ 下可核；无手工改数。
- S12 fixture 生成：取 S03 r3（或早期真实 S03 run）events.jsonl 中 [opened−25s, detected+0.5s] 的事件，保留全部 source=audit 为 with-audit，删除所有 audit 为 no-audit；fixture 文件时间戳/事件 ID 保持原样（tests/fixtures/）。
- 正式实验完成后 DB 状态留在最后 S14/base；UI 截图演示另做手工序列（S02→S03→S05→S09，见 artifacts/screenshots 与 docs/development/WORKLOAD.md）；演示 DB 与正式 42 runs 不混，正式结果以 runs.csv 为准。

## 9. 限制（与结论边界）

- 14 场景 ×3=42 次是在单一 VM、单一 Nginx 配置形态、规则 v1 上；不能宣称通用诊断准确率。统计中 top1 仅对设计有明确首位期望的场景计数；S01/S02/S04/S05/S08/S10/S11/S12 等是行为/防误报/合规类断言，无 top1 列。
- 无独立负载机与完整基准时长；benchmark 只是本机方向性参考；错误率需后续分解。
- eBPF 仅验证 x86_64/6.8.0-163；BTF/tracepoint/cgroup 依赖；未验证其他 arch/内核；未做 bpf 丢失注入测试。
- 未验证整机重启、长时间运行、时钟漂移、更多 Nginx 语法；恢复只覆盖 config 快照；静态/后端恢复由场景脚本操作。
- 报告模板/当前正式通知未拿到；最终提交前需换模板/核对命名/日期/参考归档/AI 披露。

## 10. 升级迭代 R2 正式验收（v1.1.0，commit c3d86c9，2026-12-23 17:20–17:26 CST）

> 第 3–5 节为 R1（commit 114516c，2026-12-23 14:48–14:53 CST，42/42、741 断言）历史结果；本节为第二轮优化后在同一 VM 上重跑的最终结果。R1 的 42 个 run 归档在 VM artifacts/dev-runs/pre-upgrade2 与本地 artifacts/dev-runs/formal-r3-prev（不混入当前 artifacts/runs）；当前 artifacts/runs.csv 为 R2 的 42 行。

- 时间：2026-12-23 09:20:32–09:25:53 UTC（17:20:32–17:25:53 CST），约 5 分 20 秒；commit c3d86c9；eBPF enabled；每 run 独立 reset 运行态。
- 结果：**42/42 run pass，0 failed assertions，42/42 cleanup ok，断言合计 744/744 通过**；runs.csv 42 行 commit 均 c3d86c9。
- 相对 R1 的唯一断言数量变化：S08 由 21→22（新增 static_restore_via_cli_applied，cleanup 改为真实 guarded static restore）；总断言 741→744。规则 rule_version 仍 v1，未改评分权重。

| 场景 | 通过/3 | 每 run 断言 | top1/关键结果 | alert_ms 中位(最小–最大) | recover_ms 中位(最小–最大) |
|---|---:|---:|---|---|---|
| S01 | 3/3 | 6 | 无重复版本/无故障 | — | — |
| S02 | 3/3 | 17 | modified_unapplied；无故障；Audit 身份正确 | — | — |
| S03 | 3/3 | 26 | listen_port_changed 100 strong；eBPF 捕获 bind 18081 | 1034.3 (1026.3–1036.5) | 4132.4 (4130.9–4140.1) |
| S04 | 3/3 | 22 | config_check_failed 100；无业务故障 | — | — |
| S05 | 3/3 | 27 | bind_conflict 100；无业务故障；eBPF 5×-98 | — | — |
| S06 | 3/3 | 24 | upstream_changed 100 strong | 1033.2 (1018.4–1034.4) | 4121.6 (4102.1–4127.9) |
| S07 | 3/3 | 18 | backend_stopped 100 strong | 1032.8 (1023.8–1037.4) | 4080.7 (4078.5–4122.8) |
| S08 | 3/3 | 22 | static_permission_changed 100 strong；cleanup 经 guarded static restore applied+verified | — | — |
| S09 | 3/3 | 20 | backend_stopped 100；unrelated 30 insufficient+反证 | 1037.9 (1024.1–1039.4) | 4122.5 (4118.1–4140.0) |
| S10 | 3/3 | 16 | present→deleted→present；重建后继续监控 | — | — |
| S11 | 3/3 | 12 | collector.gap + reconcile occurred_unknown；audit 真实时间 | — | — |
| S12 | 3/3 | 11 | 缺 Audit 回放排序不变；missing=[audit,bpf] | — | — |
| S13 | 3/3 | 13 | 正常恢复 applied+verified；bad 快照 blocked、环境不变 | 1032.5 (1028.8–1037.7) | 3096.6 (3092.1–3102.3) |
| S14 | 3/3 | 14 | 单失败不报；持续只1条；3次成功 resolved | 1035.3 (1027.5–1037.5) | 5143.5 (5139.6–5161.6) |

- eBPF R2（make bpf-test，artifacts/bpf/summary.json）：S03 r3 = 20261223-092117-S03-r3-xdqc，bpf_events=2，nginx bind 18081 ret=0 success=true（另有恢复 bind 18080）；missing=[]。S05 r3 = 20261223-092205-S05-r3-s6n9，bpf_events=5，5×ret=-98 errno=98（EADDRINUSE），publish bind_conflict 100、missing=[]。与 R1 结论一致：评分不变、证据完整性提升。
- 新增/升级项均在正式 R2 中通过：S08 static restore（22 断言）；collector 心跳 tails/healthy 在 S03/S05/S08/S11 等运行期间正常（环境/状态由 API 与 events 记录）；lookback=900s 不改变短场景（窗口足以包含 S11 的 gap 事件）；eBPF refresh 的正式场景走 SIGHUP（cgroup 不变）；独立手工 cgroup 重建验证见 UPGRADE2 §2.6 与 artifacts/bpf/upgrade_cgroup_refresh/。
- benchmark v2（keep-alive）为独立基准，不混入 S01–S14 断言；结果见 UPGRADE2 §2.7 与 artifacts/bench/bench_20261223-091621.csv。R1 基准 v1 原始文件保留并作为对照。
- 升级后正式 run 目录示例：S03 20261223-092117-S03-r3-xdqc、S05 20261223-092205-S05-r3-s6n9、S08 20261223-092306-S08-r1-u3t9 / r2 20261223-092313-S08-r2-vthd / r3 20261223-092322-S08-r3-3dzm、S09 20261223-092346-S09-r3-5usa、S14 20261223-092539-S14-r3-kuy9。
- 正式结果完成后服务回到基线（S14 cleanup），五服务 active；随后可再 reset 保持干净。

## 11. 升级迭代 R3 正式验收（v1.2.0，rule_version v2，commit a3f1500，2026-12-23 20:14–20:20 CST）

> 第 3–5 节为 R1（v1，commit 114516c，42/42、741 断言）；第 10 节为 R2（v1，commit c3d86c9，42/42、744 断言）；本节为第三轮优化后的 R3 历史结果（v1.2.0）。R1/R2 artifacts 保留在 VM artifacts/dev-runs（本地 dev-runs/formal-r3-prev、formal-r2-prev）；当前 artifacts/runs.csv 为 v1.10.0 的 R5（见第 13 节），R3/R4 原包归档在 artifacts/dev-runs/formal-r3-20261224-prev、formal-r4-20261224-prev。

- 时间：2026-12-23 12:14:06–12:20:13 UTC（20:14:06–20:20:13 CST），约 6 分 07 秒；commit a3f1500；rule_version **v2**；eBPF enabled；每 run 独立 reset 运行态。
- 结果：**48/48 run pass（S01–S16 × 3），0 failed assertions，48/48 cleanup ok，断言合计 873/873 通过**；runs.csv 48 行 commit 均 a3f1500、rule v2。
- 相对 R2：规则新增 nginx_stopped、static_content_changed 两个候选（rule v1→v2，权重不变）；新增 S15、S16 各 3 run（20 与 23 断言/run）；S01–S14 断言数不变；总 run 42→48、断言 744→873。static-only 变更（S08/S16）不再要求 bpf 来源（missing_sources 变 []），评分不变。

| 场景 | 通过/3 | 每 run 断言 | top1/关键结果 | alert_ms 中位(最小–最大) | recover_ms 中位(最小–最大) |
|---|---:|---:|---|---|---|
| S01 同内容重写 | 3/3 | 6 | 无重复版本/无故障 | — | — |
| S02 只改未重载 | 3/3 | 17 | modified_unapplied；旧入口健康；Audit 身份正确 | — | — |
| S03 切 18080→18081 | 3/3 | 26 | listen_port_changed 100 strong；eBPF bind 18081 | 1031.7 (1029.6–1034.6) | 4103.6 (4084.4–4130.4) |
| S04 语法错检查 | 3/3 | 22 | config_check_failed 100；无业务故障 | — | — |
| S05 端口占用重载 | 3/3 | 27 | bind_conflict 100；无业务故障；eBPF 5×-98 | — | — |
| S06 上游改错端口 | 3/3 | 24 | upstream_changed 100 strong | 1034.7 (1028.6–1037.8) | 4142.0 (4127.6–4142.6) |
| S07 仅停后端 | 3/3 | 18 | backend_stopped 100 strong | 1029.3 (1020.2–1044.8) | 4110.5 (4086.0–4117.4) |
| S08 静态权限 0600 | 3/3 | 22 | static_permission_changed 100 strong；cleanup guarded static restore applied+verified | — | — |
| S09 无关备注+停后端 | 3/3 | 20 | backend_stopped 100；unrelated 30 insufficient+反证 | 1006.9 (1006.8–1029.4) | 4103.1 (4063.6–4138.0) |
| S10 替换/删除/重建 | 3/3 | 16 | present→deleted→present；重建后继续监控 | — | — |
| S11 采集中断对账 | 3/3 | 12 | collector.gap + reconcile occurred_unknown；audit 真实时间 | — | — |
| S12 缺 Audit 回放 | 3/3 | 11 | 排序不变；missing=[audit,bpf]；操作者未知 | — | — |
| S13 恢复+无效拦截 | 3/3 | 13 | 正常恢复 applied+verified；bad 快照 blocked、环境不变 | 1014.0 (1007.8–1014.2) | 3101.2 (3093.7–3107.0) |
| S14 单抖动 vs 持续 | 3/3 | 14 | 单失败不报；持续只1条；3次成功 resolved | 1002.7 (1002.4–1009.2) | 5046.2 (5044.0–5053.1) |
| **S15 lt-nginx 服务停止（新，v2）** | 3/3 | 20 | entry/static 均 **nginx_stopped 100 strong**（5 规则）；18080 closed、服务 inactive、后端直连健康；无配置/发布故障；start 后新代际、两 incident resolved | 1003.9 (1001.7–1006.3) | 4037.1 (4034.5–4089.1) |
| **S16 静态正文被篡改（新，v2）** | 3/3 | 23 | static HTTP 200 但 body_mismatch；entry 健康、无 reload；**static_content_changed 100 strong** 唯一候选；missing=[]；guarded static restore 恢复内容后 resolved | —（static-only 无 entry incident；top1 断言在 assertions.json） | — |

- S15 说明：alert/recover 由 entry incident 计算（static incident 同时打开/恢复）；恢复延迟含 nginx 启动 + 探针 3 次成功。S15 首跑 dev-run 20261223-121019-S15-r1-jjrp 因场景证据 points KeyError+cleanup 缺口失败（保留 dev-runs/pre-upgrade3）；修复后首跑 121116-ep3b pass=20；R3 正式 3/3 pass 见上。
- S16 说明：CSV top1/alert 列仅对 entry incident 统计（沿用既有规则；S08/S05/S16 等 static-only/publish 场景为空白），S16 首位 static_content_changed 100 由 assertions/top1 期望与 incident detail 断言验证；属于既有 CSV 口径，不是漏测。
- eBPF R3：S03 r3 20261223-121452-S03-r3-dvne，bpf_events=2，bind 18081 ret=0 success=true（另 binds 18080 on restore）；missing=[]。S05 r3 20261223-121541-S05-r3-gprf，bpf_events=5，5×ret=-98 errno=98；publish bind_conflict 100、missing=[]。make bpf-test PASS。
- R3 新场景关键 run：S15 r1 121926-juw4 / r2 121934-75rw / r3 121941-ewq6；S16 r1 121949-v34a / r2 121957-dr2v / r3 122005-98ju；S03 r3 121452-dvne；S05 r3 121541-gprf。完整 runs.csv 48 行。
- 新候选/health/boot 变化对正式结果的影响：rule v2 评分权重未变；S01–S14 全部继续通过且断言数不变（证明新候选不干扰旧场景）；S08 static-only missing 从 [bpf] 变 [] 不影响断言；S15/S16 各 3 次稳定通过。
- 整机重启实测（独立于 48 runs 的验收证据）：见 docs/development/UPGRADE3.md 第 4 节与 artifacts/upgrade3/：boot f052cded→7620e41c，六服务 enabled/active，audit 规则、bpf cgroup=2734 心跳、旧 open incident resolved_by=boot_changed/unconfirmed、collector.boot_changed 与 gap(boot_changed=true)、历史/快照保留、API 五源 healthy、smoke 11/11。
- 长稳观察：v1.1 lookback 代码运行约 2h37m（至 12:03 UTC）：36,230 events/32MB、collector RSS 38,988KiB（HWM 同）、cycles 9052、无 warning/err；R1 2h 时 RSS 186,024KiB。时长/代码不同，仅方向性。

## 12. v1.9.2 R4 正式验收（rule_version v2，commit 7a526b4，2026-12-24 12:48:36–12:54:58 CST）

R4 是在 v1.9.2 正确性修复（跨 boot 回放隔离、重启后运行版本历史、counter-evidence 的 prune 保护）之后，对当前代码做的完整现场复验。

- 时间与范围：2026-12-24 04:48:36–04:54:58 UTC；S01–S16 × 3；rule_version **v2**（权重、阈值未改）；eBPF enabled；每 run 独立 reset 运行态。
- 结果：**48/48 run pass，873/873 断言，48/48 cleanup ok**；runs.csv 48 行全部 commit **7a526b4**、rule v2。每场景断言数与 R3 相同，检测/恢复延迟见 `artifacts/SUMMARY.md`（S03 1016.2/4126.4ms，S16 static 无 entry 延迟）。
- 变更影响：v1.9.2 只修正确性；单 boot 场景的规则输出和断言与 R3 一致。R4 证明 16 个现场场景在最终代码上仍全部通过，并作为离线回放门禁的新基线（48 runs、2,570 events、33/33 候选/分数对）。
- eBPF R4：S03 r3 **20261224-044923-S03-r3-h3tj**，bpf_events=2，nginx bind 18081 ret=0 success=true，missing=[]；S05 r3 **20261224-045014-S05-r3-2y7a**，bpf_events=5，5×ret=-98 errno=98，bind_conflict 100，missing=[]；`scripts/bpf_test.py` PASS。
- 新回归测试：118 tests（WSL 116 pass+2 skip；VM root 118 pass）；coverage 52%（4,964/2,383；engine 93%、overview 93%）；ruff/mypy 31 files passed。
- 说明：R3 的规则 v2 历史结果仍完整保存在 `artifacts/dev-runs/formal-r3-20261224-prev`（未进 Git）；本文件第 3–11 节是历史记录，不代表当前 artifacts/runs。

## 13. v1.10.0 R5 正式验收（rule_version v3，commit a7d4e4d，2026-12-24 17:42:48–17:48:59 CST）

R5 是在 rule v3（因果截止、迟到证据 horizon、证据独立性）与 v1.10.0 audit 轮转修复后的完整现场复验（历史基线，当前为第 15 节 R7）。

- 时间与范围：2026-12-24 09:42:48–09:48:59 UTC（17:42:48–17:48:59 CST），约 6 分 11 秒；S01–S16 × 3；**rule_version v3**；eBPF enabled；每 run 独立 reset。
- 结果：**48/48 run pass，873/873 断言，48/48 cleanup ok**；runs.csv 48 行 commit 均 **a7d4e4d**、rule v3；每场景断言数与 R3/R4 相同。S03 检测/恢复中位 1011.6/4044.3ms，S06 1014.1/4048.8ms，S15 1065.8/4162.6ms（完整见 `artifacts/SUMMARY.md`）。
- 回放/证据契约：48 runs、2,577 events、33/33 候选/分数结论复现；新增证据契约审计对 51 个候选项逐项检查 分值加和、runtime/classification、reason/counter 事件存在、business field_match ≤ opened、field_match 与 independent_evidence 不复用事件，failures=0。
- eBPF R5：S03 r3 **20261224-094334-S03-r3-b7p8**（bpf_events=2，bind 18081 ret=0 success=true，missing=[]）；S05 r3 **20261224-094425-S05-r3-zxzq**（bpf_events=5，5×ret=-98 errno=98，bind_conflict 100，missing=[]）；bpf_test PASS。
- 首次 R5 尝试（09:31–09:37 UTC，commit 4facc1f）S06-r1 唯一失败：审计身份事件未在 6s 内出现（47/48 pass、870/873）。根因是 auditd 在该次写入瞬间把 audit.log 轮转为 audit.log.1；旧 AuditTail 只看新 inode，丢掉了旧文件未读尾部。修复 `AuditTail`（切换前按 inode 找并读完旧文件、checkpoint 按已读字节、缺失 PATH 的 keyed 组保持 pending）后同版本重跑 48/48；失败包保留在 VM `artifacts/dev-runs/formal-r5-flaky-*`，未混入正式 R5。
- 验证边界：R5 在真实 VM 运行 126 tests（root，OK）、smoke 11/11、六服务 active；API version=1.10.0、rule_version=v3、config_state=baseline。当前 R4/R3 原始证据分别归档 `artifacts/dev-runs/formal-r4-20261224-prev`、`formal-r3-20261224-prev`（gitignored）。

## 14. v1.11.0 R6 正式验收（rule_version v3，commit e19a7b4，2026-12-24 18:12:37–18:18:54 CST）

R6 验证并列候选显式化（top_tied/top_candidates + UI 并列显示）、192 项变质检查，以及重载命令窗口修复（state 证据可出现在 action 结束前）。R6 为 v1.11.0 历史基线；当前 `artifacts/runs.csv` 为第 15 节 R7。

- 时间与范围：2026-12-24 10:12:37–10:18:54 UTC（18:12:37–18:18:54 CST），约 6 分 17 秒；S01–S16 × 3；rule_version v3；eBPF enabled；每 run 独立 reset。
- 结果：**48/48 pass，873/873 断言，48/48 cleanup ok**；全部 commit **e19a7b4**、rule v3；S03 1007.6/4104.1ms、S06 1009.5/4027.3ms、S15 1056.3/4118.9ms。回放：48 runs、2,580 events、33/33 候选/分数对、51 候选证据契约审计通过、192 项变质检查通过。
- eBPF R6：S03 r3 **20261224-101325-S03-r3-zh9k**（2条，bind 18081 ret=0）；S05 r3 **20261224-101416-S05-r3-3end**（5×ret=-98）；missing=[]，bpf_test PASS。
- 首次 R6 尝试（10:06:52–10:07:58 UTC）在 S04-r3 超时：restore `applied` 后发布故障仍 open；checks 12 runs（11 pass）后 cleanup 失败停止。根因：collector 采样到新 worker 代际（10:08:02.742923）比 action.reload 事件 end 时间（10:08:02.748395）早 5.5ms；旧匹配只接受 state.ts >= action.ts，故判 unknown。修复：`_reload_start_us` 使用 action payload 的 start_us..end_us，用于 `_applied_after_reload`、`_reload_outcome` 与 overview applied 历史；新增回归测试。失败包保留 VM `artifacts/dev-runs/formal-r6-flaky-*`。
- R5（v1.10.0）原始证据归档本地 `artifacts/dev-runs/formal-r5-20261224-prev`；VM 也保留 formal-r5-prev-*；并非当前 artifacts。真实 VM 129 tests（root）OK、smoke 11/11、六服务 active、API version 1.11.0/rule v3/config_state baseline。

## 15. v1.12.0 R7 正式验收（rule_version v3，commit e098cd6，2026-12-24 19:51:54–19:58:11 CST）

R7 验证回滚强化（内容/元数据/代际校验、失败留痕）与 5 项故障注入测试后的完整现场回归；当前 `artifacts/runs.csv` 为 R7。

- 时间与范围：2026-12-24 11:51:54–11:58:11 UTC（19:51:54–19:58:11 CST），约 6 分 17 秒；S01–S16 × 3；rule_version v3；eBPF enabled；每 run 独立 reset。
- 结果：**48/48 pass，873/873 断言，48/48 cleanup ok**；全部 commit **e098cd6**、rule v3；S03 与 S16 完整断言通过（S16 static_content_changed+guarded restore）。回放：48 runs、2,577 events、33/33 候选/分数对、51 候选证据契约、192 变质检查全过。
- eBPF R7：S03 r3 **20261224-115241-S03-r3-f6ck**（2条，bind 18081 ret=0）；S05 r3 **20261224-115333-S05-r3-aesf**（5×ret=-98）；missing=[]，bpf_test PASS。
- 测试：本地 134 tests（132 pass+2 skip）与真实 VM root 134 tests OK；smoke 11/11；六服务 active；API version 1.12.0/rule v3/config_state baseline。coverage 55%（5,097 statements / 2,273 missed），restore.py 32%→67%。
- R6（v1.11.0）原始证据归档本地 `artifacts/dev-runs/formal-r6-20261224-prev`；并非当前 artifacts。
