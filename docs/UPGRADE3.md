# 第三轮深度审查与优化记录（UPGRADE3，v1.2.0，rule_version v2）

> 触发：用户 20:02 CST 再次要求“全面详细研判，继续深度优化升级迭代”。本轮从“规则覆盖、长稳真相、重启恢复、失败清理、测试”再审，新增两个诊断候选与两个真实场景，并实测整机重启；失败样本与真实输出均保留。

## 1. 研判：本轮发现的问题（G1–G9）

| 编号 | 问题/证据 | 影响 |
|---|---|---|
| G1 | **诊断盲区：独立 Nginx 服务本身停止时无对应候选**。现有候选只有 listen/upstream/backend/static_permission；S15 设计评审确认 lt-nginx stop 时 entry/static conn_refused、端口关闭、后端直连正常，却会落到无候选/无配置候选 | Web 服务宕机无法解释，核心盲区 |
| G2 | **诊断盲区：静态页内容被篡改/删除无候选**。static_permission 只触发 metadata；check.txt 正文被改（权限 0644、无重载）时探针 body_mismatch，但 snapshot content_changed 未被利用 | 静态内容故障/被删除无法定位 |
| G3 | **缺失来源误报**：_missing_sources_for 对任何 config/static 变更都要求 bpf；但 static.changed 不触发 bind，eBPF 本就不是预期来源（S08/S16 显示 missing bpf） | 污染证据完整性 |
| G4 | **Scenario 证据对象与 API/CLI 形状不一致**：get_incident_detail 的 reasons 只有 weight、无 points；S15 首次运行在 note 取 r["points"] 抛 **KeyError: 'points'** | 新场景崩溃；场景层漏修 |
| G5 | **cleanup_default 不够健壮**：S15 首次异常中止后 cleanup 未重启被停的 nginx，也未检测 bpf 被 Requires 连带停止；若 S16 在恢复前异常，cleanup 只 chmod 不恢复被篡改的 static 内容 → cleanup=False 并阻断后续 | 失败清理不完整 |
| G6 | **bpf 健康仍误报**：v1.1 只看 bpf-events 文件存在 + 心跳 tails；停止 linuxtrace-bpf 后文件仍在，healthy 仍 true | 健康状态说假话 |
| G7 | **整机重启未验证且旧 boot 的 open incident 可能永久悬挂**：analyze_live 只看当前 boot；旧 open incident 不再被分析/恢复，DB 中永远 open；重启自启也未验证 | 长稳/重启缺口 |
| G8 | 新候选加入但 rule_version 仍 v1、版本仍 1.1.0、文档未覆盖本轮 | 版本/可追溯性 |
| G9 | **正面证据**：v1.1.0 lookback 代码从 R2 后连续运行约 2h37m（12:03 UTC 审查；uptime 6:55 表明未重启；collector pid 1266225）——events 36,230、probes 36,208、DB 32MB+WAL4.1MB、collector RSS 38,988 KiB（VmHWM=38,988）、cycles 9052、五服务 active、无 warning/err；对比 R1 全量 2h 时 RSS 186,024 KiB | lookback 长期缓解（时长/代码不同，仅方向性） |

## 2. 本轮改动与真实验证

### 2.1 新候选 nginx_stopped（G1）
- engine.py：_candidate_nginx_stopped 触发：lt-nginx service.state previous_active_state active/reloading/activating → active_state inactive/failed/deactivating；窗口 port.state closed 含 expected_port(18080)；目标探针失败。证据：service_match +20（受影响服务本身）、field_match +25（状态转换 + 端口 closed）、activation +20（状态转换/旧 worker 退出）、independent_evidence +25（后端直连仍 200+正文匹配；否则 fallback 目标失败）、time_proximity +10；若窗口有语义配置变更加 counter config_change_present；后端也失败则加 counter backend_unhealthy。合计 100 strong。
- 真实场景 **S15**：仅 systemctl stop lt-nginx：
  - 采集到 service.state active→inactive、port.state closed 含 18080；entry/static 两故障均首位 **nginx_stopped 100 strong**（5 规则）；无 backend_stopped/config 候选、无 publish incident、无新配置快照；后端直连 ok、entry/static conn_refused；
  - systemctl start lt-nginx 后新 worker 代际，两个 incident 自动 resolved、健康恢复；随后启动 bpf（Requires 随 nginx stop 停）。
  - 首跑 20261223-121019-S15-r1-jjrp 因 G4 KeyError 失败（cleanup 暴露 G5；保留 dev-runs/pre-upgrade3）；修 G4/G5 后 20261223-121116-S15-r1-ep3b **pass=20 fail=0 cleanup=True**；R3 正式再 ×3。

### 2.2 新候选 static_content_changed + 静态恢复内容（G2）
- engine.py：仅 static 目标；static.changed content_changed=true 或 state=deleted → 目标探针失败。service_match +20、field_match +25（sha 前 12 位变化或 state deleted，与 body_mismatch/404 一致）、activation +20（无需重载即时生效）、independent_evidence +25（entry /health 仍 200+正文匹配；fallback 静态探针）、time_proximity +10；若同时有 mode/uid/gid 变化加 counter metadata_change_present。合计 100 strong；不误报到 entry。
- 真实场景 **S16**：check.txt 改为 linuxtrace-static-BROKEN（保持 0644/root、无 reload）：
  - 新 static sha 30afb4090f24…、mode 0644、state present、content_changed=true、metadata 无 mode 变化；config 快照不变；audit auid=1000/euid=0/exe=python；
  - static 探针 HTTP 200 但 body_mismatch、body_match=false；entry ok；worker 代际不变；
  - static 故障首位 **static_content_changed 100 strong**（5 规则），唯一候选；missing_sources=[]；用 guarded static restore 基线 static 快照：stage=applied、role=static、verified_sha=基线 sha、new_mode=0644；incident resolved，static 200+正文匹配，内容等于基线。
  - 首跑 20261223-121132-S16-r1-3uaw **pass=23 fail=0 cleanup=True**；R3 正式再 ×3。

### 2.3 G3：missing_sources 语义修正
- _missing_sources_for：窗口有 config.changed/static.changed → audit 仍需；仅当窗口存在 config.changed 时才要求 bpf（bind 证据）；static-only 不要求 bpf。S08/S16 missing 由 ["bpf"] 变 []；S12 config 缺 audit 仍 [audit,bpf]；评分不变；test_engine_v2 校验。

### 2.4 G4：场景证据归一化
- ScenarioContext.get_incident_detail 给 evidence rows 补 points=points or weight、ts_us=ts_us or event_ts_us，与 API/CLI 一致；修复后 S15/S16 note 正常。

### 2.5 G5：cleanup_default 失败自愈增强
- ensure_lab_baseline 记录 baseline_static_snapshot_id；cleanup_default 新增：nginx 不 active → start + wait_nginx_health；确保 bpf 服务启动（若二进制存在）；wait_static_snapshot_matches_disk；若 static 内容 != STATIC_TEXT → guarded static restore 恢复内容+meta；再 chmod 0644/等健康；随后原 config restore/健康/no-open 检查。S15/S16 cleanup 均 ok=true。

### 2.6 G6：eBPF 心跳与真实健康
- bpf/bind_trace.c：指定 --out 时加载器写 out + ".heartbeat"：启动 started、循环每 ≥0.5s 写 alive 时间与 target；优雅退出 unlink；SIGKILL 则 mtime 变旧。
- 实测（12:10 UTC）：heartbeat 每 0.5s 更新（started/alive target=27304）；停止 linuxtrace-bpf 3.2s 后 API bpf healthy=false、tails.bpf=false；重新 start 后 healthy=true、tails.bpf=true、poll age≈267ms。
- collector heartbeat tails.bpf 要求 events 文件存在且 heartbeat mtime ≤2.5s；reset 清理 bpf_events 与 .heartbeat；UI/API 不再把“文件还在但 loader 已死”当健康。

### 2.7 G7：boot_id 变化处理（重启）
- Store.close_stale_open_incidents(now, reason)：旧 boot 仍 open 的 incidents 置 resolved、resolved_us=now，summary 加 resolved_by=boot_changed / resolution_confirmed=false / resolved_reason；保留 candidates/evidence/revisions；幂等。
- collector 启动 _handle_boot_change：仅当 prev_hb.cursor.boot_id 存在且 != 当前 boot：关闭旧 open incidents + 发 collector.boot_changed（previous_boot_id、boot_id、closed_open_incident_ids、reason），并按 gap 处理（collector.gap 带 boot_changed=true）；同 boot 正常重启不触发；首次启动无 prev_hb 不触发。
- 单测 tests/test_boot_change.py（2）：close 保留证据/幂等/标记；_handle_boot_change 只 boot 不同触发且只发一次事件。
- **整机重启实测结果见第 4 节**（完成后回填）。

### 2.8 版本/测试
- __version__ 1.1.0 → **1.2.0**；DEFAULT_CONFIG/configs/config.json analysis.rule_version **v1 → v2**（新增候选属规则变化；旧 R1/R2 artifacts 保持 v1）；overview/replay fallback 改 v2。
- 新增 tests/test_engine_v2.py（6：nginx_stopped entry/static 100 与 5 规则、backend_down 不误报、无 port closed 不报；static content mismatch/deleted/metadata-only）与 tests/test_boot_change.py（2）。单测 57 → **65**（VM root 65 OK @12:13 UTC；WSL 非 root 63 pass+2 skip）。
- R3 正式验收（commit a3f1500，2026-12-23 12:14:06–12:20:13 UTC / 20:14:06–20:20:13 CST，约 6m07s）：**48/48 runs pass、0 failed assertions、48/48 cleanup ok、873/873 断言通过**；runs.csv 48 行 commit 均 a3f1500、rule v2；每场景断言数 S01 6, S02 17, S03 26, S04 22, S05 27, S06 24, S07 18, S08 22, S09 20, S10 16, S11 12, S12 11, S13 13, S14 14, S15 20, S16 23。S03/S05 eBPF R3：S03 r3 = 20261223-121452-S03-r3-dvne（2 条，bind 18081 ret=0）；S05 r3 = 20261223-121541-S05-r3-gprf（5×-98）；missing=[]；make bpf-test PASS。S15 r1/r2/r3：20261223-121926-S15-r1-juw4 / 121934-r2-75rw / 121941-r3-ewq6；S16 r1/r2/r3：20261223-121949-S16-r1-v34a / 121957-r2-dr2v / 122005-r3-98ju；详见 EXPERIMENTS 第 11 节。

## 3. 长期运行证据（补充 G9）

- R2 后至本轮审查约 2h37m：collector pid 1266225，RSS 38,988 KiB（VmHWM 同），cycles 9052，events 36,230、probes 36,208、DB 32MB+WAL4.1MB，无 warning/err，API 五源 healthy=true，VM uptime 6:55 未重启。R1 同实验 2h 时 RSS 186,024 KiB。时长/代码不同，仅方向性，不替代多日长稳。
- 本轮新代码首跑 S15 失败（121019）保留 dev-runs/pre-upgrade3；不是成功数据；修复后 S15/S16 首跑通过；R3 重跑 flush 正式数据。

## 4. 整机重启实测

- 步骤：R3 正式验收后，先制造 open incident（停 lt-backend 等 entry 打开并记录 boot_id）→ systemctl reboot → 等 VM 回来 → 验证 boot_id 改变、五服务自启、audit 规则加载、collector 自动采集、旧 open incident 被 close 且 summary.resolved_by=boot_changed/resolution_confirmed=false、证据保留、API open=0/healthy、bpf heartbeat 正常、历史保留且无重放。
- **结果：整机重启实测成功（2026-12-23 12:21:46–12:22:26 UTC；CST 20:21–20:22）**：
  - 重启前：真实停 lt-backend 产生 open entry incident **inc-entry-1798028493228666**（top backend_stopped 100，候选 2、证据 10），记录 boot_id **f052cded-28c4-4e2c-b910-ee7ebfce9c7d**、events=356、incidents=1；archive 证据见 artifacts/upgrade3/reboot_before.json、incident_before.txt。
  - systemctl reboot 后约 8s SSH 恢复；boot_id 变为 **7620e41c-5dfa-47e8-95a3-29e4d2a60d01**；uptime 0 min。
  - **六服务（lt-backend/lt-nginx/linuxtrace-bpf/linuxtrace-collector/linuxtrace-web/auditd）全部 enabled 且 active**；auditctl -l 两条 linuxtrace_lab 规则自动加载；bpf loader 自启并 target_cgroup_id=2734 = 新 cgroup inode，heartbeat 更新（alive target=2734）；collector 自动启动（log: start pid=966 boot=7620e41c gap=True）；web/backend healthy。
  - **旧 open incident 被正确关闭为未确认**：inc-entry-1798028493228666 → status=resolved、resolved_us=1798028523117847、summary.resolved_by=boot_changed、resolution_confirmed=false、resolved_reason="host reboot or boot id changed (f052cded -> 7620e41c); prior open incidents closed as unconfirmed (no recover_count confirmation)"；候选 2 条、证据 10 条保留；open incidents now=0、total incidents=2。
  - 新 boot 发出 **collector.boot_changed 1 条**（event evt-525f5f2440b93d9a7000，previous_boot_id/boot_id/closed_open_incident_ids=[inc-entry-1798028493228666]/reason）与 **collector.gap 1 条**（boot_changed=true，gap_ms=16261.6，gap_from_us=1798028506856265，reason="system reboot / boot_id changed; reconcile detects changes"）；新 boot 无 action.reload/config.changed，无伪造恢复。
  - 历史保留：events by boot f052cded=428、7620e41c=100（随后 528），snapshots config-0001/static-0001..0003 保留，incidents 2；API rule_version v2、mode lab、config_state=baseline（running/disk sha 6510872ca9c0 一致）、heartbeat age≈221ms/stale=false/cycles 23、五源 healthy=true、business entry/static/backend_ok=true、candidate_ok=false（基线正常）；无 warning/err logs；make smoke 11/11。
  - 证据归档：artifacts/upgrade3/{reboot_before.json, incident_before.txt, reboot_after.txt, reboot_after.sqlite3, reboot_journal.txt}。
- 结论：整机重启自启、审计规则、eBPF cgroup/心跳、历史/快照持久化、旧 open 关闭未确认、缺口/boot_changed 事件均真实验证；关闭旧 incident 是 unconfirmed bookkeeping，不是“已恢复”假象（新 boot 入口/静态探针健康是事实，但旧 boot 故障恢复未被连续成功确认）。VM 当前停在该重启后健康状态（open 0，旧 incident resolved_by=boot_changed，证据 DB 备份已归档）。
