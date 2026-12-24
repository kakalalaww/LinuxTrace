# LinuxTrace 设计说明（DESIGN）

> 本文档与实现同步维护。实验协议与实测结果见 [EXPERIMENTS.md](EXPERIMENTS.md)；迭代记录见 [development/PROGRESS.md](development/PROGRESS.md)。

## 1. 目标与不做什么

**核心问题：** 一次配置修改有没有真正生效？它能否解释用户看到的故障？

**做：** 单台 Ubuntu 实验 VM 上，一个受控单文件 Nginx 实例（18080→18081 备选，反向代理 19090 后端，静态页 /static/check.txt），只读 Web/CLI，真实证据链：
快照与差异 → Audit 身份 → 服务/进程代际 → 端口/HTTP 探测 → Nginx error.log/journal →（可选）eBPF bind → 可解释候选排序/反证/缺失 → 保护式恢复与复测。

**不做：** 任意 Nginx 语法树/include/变量展开/多层代理、全系统文件监控、全系统自动恢复、远程管理/多租户/跨机时钟同步、大模型/微服务/额外数据库。

## 2. 实验环境（2026-12-23）

| 项 | 实测 |
|---|---|
| 主机 | 192.168.41.159（hostname lh034），VMware 虚拟机 |
| OS/内核 | Ubuntu 24.04.5 LTS（noble），6.8.0-163-generic，x86_64，PID1=systemd |
| 资源 | 2 vCPU，7894 MiB（约 7.7 GiB），根 19G 已用约 7.7G、可用约 9.9G |
| 时区 | systemd/系统 UTC；Web/CLI 以 Asia/Shanghai 显示、DB 存 UTC 微秒 |
| 组件 | nginx 1.24.0、auditd 3.1.2、Python 3.12.3、sqlite3 3.45.1、gcc 13.3、clang 18.1.3、libbpf-dev 1.3.0、bpftool v7.4.0（linux-tools） |
| eBPF | BTF 可读；tracefs 已挂；sys_enter_bind(ID1563)/sys_exit_bind(ID1562) 存在；CONFIG_AUDIT/AUDITSYSCALL/BPF_SYSCALL/BPF_JIT/CGROUP_BPF/DEBUG_INFO_BTF/FTRACE_SYSCALLS/BPF_EVENTS=y；unprivileged_bpf_disabled=2；cgroup v2 |
| 计划偏差 | 计划建议 4 vCPU/8GB/40GB：实际 2 vCPU/约8GB/19G；报告/基准按实测写，不写「4核40G」 |

## 3. 部署拓扑与路径

~~~text
systemd 单元：
  lt-backend.service         User=lt-backend  127.0.0.1:19090 返回 linuxtrace-ok
  lt-nginx.service           root master + worker lt-nginx；独立实例，非发行版默认 nginx.service（已 disable）
  linuxtrace-bpf.service     root；/opt/linuxtrace/bpf/lt-bpf-bind --cgroup lt-nginx --out /run/linuxtrace-lab/bpf-events.jsonl
  linuxtrace-collector.service root, Group=lt-web, UMask=0002；采集+关联分析守护
  linuxtrace-web.service     User=lt-web（普通用户）；只读 API+UI，仅 127.0.0.1:18765
~~~

| 对象 | 路径 |
|---|---|
| 项目工作区 | /home/lh034/LinuxTrace（= /opt/linuxtrace 符号链接目标；服务/venv 通过 /opt/linuxtrace） |
| 受控配置 | /etc/linuxtrace-lab/nginx.conf（单文件） |
| 静态测试页 | /var/lib/linuxtrace-lab/www/static/check.txt（内容 linuxtrace-static-ok） |
| 独立 Nginx prefix / pid | /run/linuxtrace-lab/nginx/、/run/linuxtrace-lab/nginx.pid |
| 日志 | /var/log/linuxtrace-lab/error.log、access.log |
| 分析配置 | /etc/linuxtrace/config.json（JSON；见「与计划的偏差」） |
| 状态/证据 | /var/lib/linuxtrace/linuxtrace.sqlite3、objects/、restore-backups/、exports/ |
| Audit 规则 | /etc/audit/rules.d/linuxtrace-lab.rules，key=linuxtrace_lab（只监视 /etc/linuxtrace-lab/ 与 static 目录，perm=wa） |
| 运行目录 | /run/linuxtrace-lab/（nginx temp、port-holder identity、bpf-events.jsonl） |
| artifacts | /home/lh034/LinuxTrace/artifacts/（runs、screenshots、bench、bpf、exports；VM 上另留 dev-runs） |

**策略：** 只操作本项目目录/单元/审计 key；不接管系统默认 Nginx；不杀未知进程；helper 用 PID+/proc start_ticks 双确认后只清理自己创建的进程；Web 不提供命令/恢复入口；恢复仅本地 CLI + root。

## 4. 事件模型与来源

统一事件存 events 表：event_id、boot_id、ts_us(UTC 微秒)、ingest_mono_ns、source、source_id、service、kind、payload_json、raw_ref。
event_id = sha1(boot_id|source|source_id) 截断的稳定 ID；UNIQUE(boot_id, source, source_id)；INSERT OR IGNORE 幂等。同一来源重复读取不产生重复事件。事件发生时间（ts_us）与采集时间（ingest/心跳）分开；boot_id 只在同一次启动内比较时间。

| source | kind | 说明 |
|---|---|---|
| inotify | config.changed / static.changed / snapshot.baseline | 父目录监听触发（原始事件不入库），只作为「去重/对账」的触发；**稳定快照**才是变化版本事实来源 |
| reconcile | config.changed / static.changed（gap=true） | 启动对账/周期对账：采集中断期间的变化，ts=检测时间，occurred_unknown=true，不编造修改时间 |
| audit | audit.file_write | auditd 原始多记录按 serial 归并：SYSCALL+PATH+CWD+PROCTITLE…；身份 auid/euid/uid/pid/exe/comm/paths/syscall；auid=4294967295 记 None+auid_unset，不猜 root |
| probe | probe.result | 每个周期对 entry/static/candidate/backend 并发发新 HTTP 连接（不跟随重定向，固定 700ms 超时）；存 probes 表 |
| state | service.state | 仅变化时写：active/substate/main_pid/worker pid+start_ticks/generation_id/workers_added/removed/generation_changed；worker 由 /proc 直接枚举（不依赖 ps） |
| port | port.state | ss -ltnpH 解析 18080/18081/19090 的 pid+comm；仅变化时写 opened/closed |
| nginx_error | nginx.error | 增量 tail error.log（inode+字节偏移游标；轮转 inode 变重置）；解析时间/级别/pid/路径/errno/upstream；标签 permission_denied/bind_failed/address_in_use/upstream_connect_failed；仅保留 warn 及以上 |
| journal | journal.entry | journalctl -o json --after-cursor 增量读 lt-nginx/lt-backend 单元；cursor 存 checkpoints |
| action | action.check / action.reload / action.restore | 本地 CLI/场景发起：命令 argv、rc、时长、stdout/stderr 尾部、配置 sha、动作详情；restore 预览不写事件；blocked 也写 action.restore |
| bpf | bpf.bind | 可选：eBPF loader 的 JSONL，tail 读取；payload：pid/tid/comm/cgroup_id/family/addr/port/fd/ret/errno/success/addrsize/read_ok/ts_ns |
| collector | collector.gap / collector.warning | 心跳间隔超过阈值（默认 3000ms）记录 gap_from/to、gap_ms、prev_pid；源不可用告警 |

**游标/健康：** checkpoints 表 source→cursor_json,updated_us；collector_heartbeat 每 ~0.25s 更新（pid/boot_id/last_cycle_us/cycles/inotify）；/api/health 与 overview 计算 heartbeat age、stale>3000ms、gaps 次数、各来源 cursor_present/configured。采集器正常停止/重启在最后 heartbeat 与重启之间形成 collector.gap 事件（S11 实测 gap≈5554ms）。

## 5. 快照与差异

- **快照角色：** config=/etc/linuxtrace-lab/nginx.conf；static=/var/lib/linuxtrace-lab/www/static/check.txt（**按实测需求将静态测试页纳入白名单**，修正原计划 S08 与 L266 口径冲突）。
- **一次读取：** lstat 拒绝符号链接/非普通文件/过大（>1MiB）；state ∈ present/deleted/unreadable（含 error，如 symlink_not_allowed/too_large）。内容 SHA-256 + 对象库（state_dir/objects/<sha>）内容寻址、临时文件+fsync+rename 落盘；保留 uid/gid/mode/size/mtime_us。
- **版本判定：** 与同角色上一版比较 state、sha256、uid、gid、mode；**mtime 单独变化不产生新版本**（S01：同内容重写不重复）。内容相同但权限/属主变化仍是新版本（S08 static-0002 mode 0600 与 static-0001 同 sha）。
- **快照 ID：** <role>-0001 递增（每次运行独立状态从 0001 开始；恢复等后续变化继续递增）。
- **事件 payload：** 前后 sha/state/mode/uid/gid；content_changed；metadata_changes；semantic_diff（listen/upstream before/after、changed_fields）；gap/inotify_observed/occurred_unknown；error；role/path/previous_id。
- **语义抽取：** nginx_semantics.extract_semantics 只解析直接 listen 与 proxy_pass（行级、去注释、取端口）；不展开 include/变量；解析不到不编造。注释-only 改动 semantic_changed=false（S09）。
- **diff：** difflib.unified_diff（当前对基线/上一版，截断 400 行）；Api /api/snapshots/{id}/diff 返回 metadata、semantic、text_diff、Audit 匹配的操作身份。

## 6. 业务状态机与发布状态

### 6.1 业务故障（domain=business）

监控目标仅 entry（固定入口 /health）与 static（静态页 /static/check.txt）为业务目标；candidate/backend 仅诊断。
- 探针结果 ok 当且仅当 HTTP 200 且正文 strip 后精确等于约定正文（linuxtrace-ok / linuxtrace-static-ok）。200 错页=body_mismatch、非 200=http_error、拒绝/超时/重置等分别记录。
- **打开：** 同一目标连续失败达到 fail_count=2（数据来自真实 probe.result 事件；skipped 不计）。opened_us=首次失败探针时间；detected_us=第二次失败探针时间。incident_id=inc-<target>-<first_fail_us>。
- **持续失败：** 同一目标已有 open incident 时不再新建，只更新最后失败（S14 持续 4 次失败仍 1 条）。
- **恢复：** 连续 ok 达到 recover_count=3 → status=resolved、resolved_us=第三次成功探针时间；中途失败清空 ok_streak。
- **单次抖动：** 1 次失败后成功 → 计数清零，不打开（S14 实测单次失败探针恰 1 个，无 incident）。
- 故障按目标分开（例如 S03 改监听后 entry 与 static 各开一条，均 top=listen_port_changed 100；S08 仅 static）。

### 6.2 发布失败（domain=publish，不当作业务中断）

- **校验失败：** action.check rc!=0（场景 S04 中 nginx -t 因 unknown directive 返回 1）→ incident kind=config_check_failed，top invalid_configuration（check_failed +70、error_excerpt +30）；未发送重载；旧服务健康。后续成功 check 或 applied reload 可将其 resolved。
- **重载失败：** 对 action.reload 在观察窗（默认 8s）内查错误日志：存在 bind_failed/address_in_use/emerg bind → kind=publish_failed，top bind_conflict（reload_requested +20、bind_failed +50、old_service_alive +30）；若重载后 8s 内观察到 lt-nginx 新 worker 代际（workers_added & generation_changed）或 nginx 新端口 opened → applied（之后无 active publish 时不影响业务）；既无错误又无新代际 → unknown（不凭命令 rc=0 宣称生效）。
- **applied 重载** 会把同服务更早的 open publish incidents resolved；S05 cleanup 的 guarded restore 重载成功即 resolves。
- **Nginx 重试实测：** bind 失败时 master 每 500ms 重试、共约 5 次（错误日志 try again to bind() after 500ms … still could not bind()）；期间若占用解除，重载仍可能成功。S05 的占位测试保持占用超过 4.8s 再释放，确认旧代际/旧入口/无业务故障；若在窗口内释放会导致真实迁移（开发中第一次 S05 已观察到并归档在 dev-runs，修复的是测试时序，不是假造结果）。
- 发布候选的 missing source 窗口延伸至 opened+observe，避免异步 eBPF/日志迟到被误标缺失。

### 6.3 概览（overview.derive_overview）

- 磁盘版本 = 最新 config 快照；运行版本 = 最近一次 applied reload 动作的 config_sha256（无重载时取初始基线 sha），按内容 sha 匹配快照；由此得到 config_state：baseline/applied（磁盘 sha=运行 sha）、modified_unapplied（磁盘不同）、publish_failed（有 open publish）、check_failed（仅 open check_failed）、unknown/unreadable。
- 有 open publish 时业务状态仍可正常（旧配置继续）；**旧入口是否健康**由业务探针/incident 独立决定，绝不由 active/config 状态推断。
- 探针最新结果分 target 展示；collector 心跳/poll 源/gaps/counts 同页展示。

## 7. 可解释关联规则（rule_version=v3；v1→v2 新增两个候选；v3 收紧因果区间、迟到证据窗口与证据独立性）

对每个 business incident 使用两层窗口（v3）：**因果窗口**为 [opened_us − window_seconds(120s), opened_us]，因果性配置/静态变更、服务状态触发与触发重载必须不晚于首次失败；**证据观察窗口**为 [opened_us − window_seconds, evidence_hi]，日志、独立探针、新 worker/新端口等印证可更晚。`evidence_hi` 在 incident 未关闭时取同 boot 最新事件时刻；已关闭时取 min(latest, resolved_us + late_event_seconds)，即解决后的迟到证据宽限 10s，之后不再让无关未来事件改写结论。所有事件要求同 boot_id、同 service。证据分上限 100，**排序权重不是概率**；strong 要求 score≥75 且 runtime_evidence=true；50–74 moderate；<50 insufficient。并列按 candidate 字母序稳定。每条 reason 绑定真实 event_id；反证/限定存 candidate JSON；缺失来源/缺失证据单列，不当作反证。恢复/后续修复事件不参与首次排序。重复规则事件只取一次。

通用权重：service_match +20（显式服务/依赖匹配）；field_match +25（配置字段或状态变化能解释症状，事件本身须不晚于首次失败）；activation +20（观察到对应生效动作：新 worker 代际/端口迁移/状态转换/权限立即生效）；independent_evidence +25（**与 field_match 不同的**独立探测或错误日志印证）；time_proximity +10（同一 boot 且先于首次失败 ≤30s）。`runtime_evidence` 只在实际存在 activation 或 independent_evidence 时为真；没有运行证据的候选不会 strong。

| 候选 | 触发（显式） | 证据组合（本题实现） |
|---|---|---|
| listen_port_changed | config.changed 的 listen 集合变化且固定入口端口 18080 被移除 | service_match(20) + field_match(25，listen 18080→18081 与入口失败一致) + activation(20，新 worker 代际) + independent_evidence(25，candidate 18081 返回 200 且正文匹配) + time_proximity(10) = **100**（S03） |
| upstream_changed | config.changed 的 proxy_pass 上游集合变化且原后端 127.0.0.1:19090 被替换 | service_match(20)+field_match(25)+activation(20，重载后新代际)+independent_evidence(25，Nginx upstream connect failed 或后端直连仍正常)+time(10)=**100**（S06） |
| backend_stopped | 后端 service.state 从 active 等变为 inactive/failed，且直连探针失败 | service_match(20，显式依赖 lt-nginx→lt-backend)+field_match(25，绑定状态转换事件，文字含状态+直连探测)+activation(20，状态转换事件)+independent_evidence(25，upstream connect failed 日志或独立的失败直连探针；不再与 field_match 共用同一 probe)+time(10)=**100**（S07/S09/S14） |
| static_permission_changed | static.changed 元数据 mode/uid/gid 变化且 static 探针失败 | service_match(20)+field_match(25，权限差异)+activation(20，权限立即生效/static 探针由 ok→403)+independent_evidence(25，error.log Permission denied；无日志时用健康的固定入口探针，两者都无则记缺失且不加分，不再复用 static 失败探针)+time(10)（S08 为 **100**） |
| nginx_stopped (v2) | lt-nginx service.state active→inactive/failed 且 port.state closed 含 18080、目标探针失败 | service_match(20，受影响服务本身)+field_match(25，状态转换+端口 closed)+activation(20，状态转换/旧 worker 退出)+independent_evidence(25，后端直连仍 200 正文匹配；否则 fallback)+time(10)=**100**（S15，entry 与 static 均首位；后端也失败/有语义配置变更加 counter） |
| static_content_changed (v2) | static.changed content_changed=true 或 state=deleted 且 static 探针失败（仅 static 目标） | service_match(20)+field_match(25，sha 变化/删除与 body_mismatch/404 一致)+activation(20，静态内容即时生效/无需重载)+independent_evidence(25，entry /health 仍 200 正文匹配；无健康入口反证则记缺失，不再复用 static 失败探针)+time(10)（S16 为 **100**）；同时有元数据变化加 counter metadata_change_present |
| config_changed_unrelated | 窗口内 config.changed 存在且**没有**上述语义性候选 | service_match(20)+time_proximity(10)=**30，insufficient，runtime=false**；反证/限定：listen/upstream 未变，仅时间接近，无运行证据（S09 中为 #2，不居首） |
| invalid_configuration (publish) | action.check 非零 | check_failed(70)+error_excerpt(30)=100，强候选（S04） |
| bind_conflict (publish) | reload 后 bind_failed 日志 | reload_requested(20)+bind_failed(50)+old_service_alive(30)=100（S05） |
| config_apply_failed / reload_command_failed | 其他重载失败 | 语义类似，见 engine.py |

**反证/限定示例：** backend_stopped 若窗口存在语义性配置修改会被加 counter（S09 注释非语义，所以无此 counter）；upstream_changed 若后端直连也失败 → counter backend_unhealthy；listen 候选若存在 bind 失败日志 → counter reload_failed；unrelated config 自带 non_semantic_change counter。候选入例外：软链/越界/权限等恢复拒绝由 restore 自身返回，不参与排序。

**缺失证据（v3 修正）：** 仅在因果窗口（≤ opened_us）存在 config/static 变化时要求 audit；只有在因果窗口存在 config.changed 时才要求 bpf（static-only 不触发 bind；后续 restore/重启的动作不向旧故障追加来源要求）。missing 检测看整个证据观察窗口，所以迟到证据可清除缺失。S12 离线回放 config = [audit,bpf]；开启 eBPF 的实跑 S03 = []；S08/S16 static-only 变更 = []。缺证据不会把候选分数加满也不能据此反证；显示为缺失/未知。

**修订（v3）：** incident 首次入库 revision=1，保留证据快照；每次重新分析后如果状态/候选/证据/缺失来源指纹变化，revision+1 并写入新的 candidates/evidence 行（旧 revision 保留）。未关闭 incident 的证据窗口随同 boot 最新事件推进，检测之后才落库的日志/健康反证会真正改变候选并产生新 revision；关闭后的宽限上限为 resolved_us + late_event_seconds（10s）。S03 开启 eBPF 后实测 revision 2；S05 eBPF 迟到/多条 bind 日志导致 revision 5；这体现了迟到证据修订而非覆盖首次结论。相同输入顺序打乱（按 ts_us,event_id 排序）结果确定一致；replay 使用事件原始 ts_us 与虚拟时间，不用当前时间重新关联。

**并列与不变性（v1.11.0）：** 候选同分时 `summary.top_tied=true` 且 `top_candidates` 列出全部并列者，UI 显示“并列候选/并列首位”；`top_candidate` 仅作确定性兼容字段，不得把字母序当作更强证据。规则结论须对输入顺序、整体时间平移+boot 重命名、以及去掉仅补证来源（bpf/audit）保持候选集/分数/分类不变（证据缺失字段/事件引用除外）；`scripts/verify_runs.py` 对每个 formal run 自动检查这些变质性质。

## 8. 数据表（SQLite，WAL，user_version=1）

在计划最小六表上扩展：events、snapshots、probes、incidents、incident_evidence、checkpoints，另加 actions、incident_candidates。完整 DDL 见 src/linuxtrace/storage.py。
- events 唯一键 (boot_id, source, source_id)；索引 (service, ts_us, event_id)/(source, ts_us)/(kind, ts_us)/(boot_id, ts_us)。
- snapshots：snapshot_id, event_id(FK), path, role, previous_id, ts_us, sha256, object_ref, uid/gid/mode/size/mtime_us, state CHECK, gap, detected_us；历史索引。
- probes：event_id PK/FK, target, status_code, elapsed_ms, result, body_match, error_kind, detail；与 events 一对一。
- incidents：incident_id PK, service, domain business|publish, target, kind, title, opened_us, detected_us, resolved_us, status open|resolved, rule_version, revision, summary_json。
- incident_candidates：(incident_id, revision, candidate) PK，rank/score/max_score/classification/runtime_evidence/summary/counter_json/missing_json；每 revision 保留。
- incident_evidence：(incident_id, revision, candidate, event_id, rule_id) PK，weight, reason；event_id FK 真实事件。
- actions：action_id PK, event_id, ts_us, ingest_mono_ns, service, kind, command_json, rc, duration_ms, ok, stdout_tail, stderr_tail, payload_json, actor；恢复动作/备份额外细节在 payload。
- checkpoints：source PK, cursor_json, updated_us。
- 备份：SQLite backup API（非复制 WAL 文件）；每个 run 末尾 db.sqlite3 快照进 artifacts（gitignore 不提交大 DB）；恢复前备份 nginx.conf 到 state/restore-backups 并复制进 run artifacts。

**稳定性/事务（v1.9.2 修正口径）：** 事件逐条提交，并以稳定 event_id + INSERT OR IGNORE 做 at-least-once 幂等重放；tail 的 checkpoint 在事件之后独立提交，并非与事件同一事务（内存中的未完成 audit group/半行在崩溃时仍可能丢）。状态/快照写入事务；collector 每轮末尾分析并 persist；实时分析只读 events 当前 boot；整轮失败保留 traceback 到 logs/artifacts，不回滚已采事实。

## 9. 各采集器实现要点

- **inotify（ctypes）：** 父目录 watch IN_MODIFY|ATTRIB|CLOSE_WRITE|MOVED_FROM|MOVED_TO|CREATE|DELETE 等，只接受白名单文件名；debounce 300ms 后稳定快照（避免半写/连续写噪声）；周期对账 30s 作为兜底；启动时对账；采集中断用 heartbeat 检测 + gap 标志。inotify 原始事件不作为版本事实来源。
- **HTTP 探针：** 每次全新连接（Connection: close），不共享 keepalive、不跟 redirect；四目标并发；记录 status/body_match/result/error_kind/elapsed/detail/body_preview；同一周期共用 cycle_us，且采集器顺序为 logs/audit/bpf → 快照（如触发）→ state/port → journal → probes → 分析，使激活证据通常早于首个失败探针入库。
- **服务/进程代际：** systemctl show ActiveState/SubState/MainPID/FragmentPath；/proc 读 start_ticks；lt-nginx generation=workers(pid:start_ticks)，lt-backend=main(pid:start_ticks)；只在变化时写 service.state；initial 事件 generation_changed=false，避免把启动当重载。
- **端口：** ss -ltnpH 解析；port.state 记 opened/closed 及 pid/comm（可区分占位 python 与 nginx）。
- **Nginx error tail：** 首次不给 checkpoint 则从 EOF 开始（不重放旧日志）；inode+offset；轮转/截断回 0；只消费完整行；时间按系统 UTC 解析；原始行存 payload.raw 截 4000。
- **Audit tail：** 首次 EOF；按 serial 归并（跨批 pending_groups）；只保留含 key=linuxtrace_lab 的组；an incomplete keyed group 延后等待 PATH；字段解析 key="value"；syscall 名映射；raw 行保留。规则只添加本 key 的两条目录 watch（perm=wa）；卸载只删本项目规则（augenrules --load + auditctl -d 对应两条）。
- **journal：** 首次尾部 1 条 cursor；之后 --after-cursor 读增量（-n 300/轮）；cursor_hash 作为 source_id 一部分；启动/停止消息也会成为 journal.entry，供复盘（但评分不以 journal 为主证据）。
- **eBPF：** 见下节。

## 10. eBPF bind 采集（M5）

- **代码：** bpf/bind_trace.bpf.c（内核态）+ bpf/bind_trace.c（libbpf loader）+ bpf/bind_trace.h（共享事件结构）+ Makefile。**完全自编**，只依赖系统 libbpf/headers/clang/bpftool。
- **跟踪点与上下文：** SEC("tracepoint/syscalls/sys_enter_bind") 与 sys_exit_bind；内核态上下文结构按本机 tracefs format（sys_enter_bind: common 8B, __syscall_nr 4+pad 4, fd 8, umyaddr 8, addrlen 8；sys_exit_bind: ret 8）定义并实测验证（非用 vmlinux.h 的 CO-RE 结构；未使用 vmlinux.h，故不宣称 CO-RE 改写；BTF 可用是环境前提）。若目标内核 tracepoint 布局不同需重编译/调整；仅 x86_64。
- **过滤：** cgroup_filter[0] = bpf_get_current_cgroup_id() 目标值（0=--all 诊断）；loader 默认 stat /sys/fs/cgroup/system.slice/lt-nginx.service 的 inode 作为 cgroup id。实测：SIGHUP 重载不改变 cgroup id（S03/S05 匹配）；systemctl restart lt-nginx 可能重建 cgroup 目录/inode。v1.1.0 起 loader 默认每 ≥0.25s stat 该目录，inode 变化即更新 cgroup_filter map 并打印 [lt-bpf] cgroup target refreshed: old -> new（--all/显式 --cgroup-id 不自动跟随）；同时 service Requires=lt-nginx 会随 nginx 重启重启 bpf。真实手工验证：26954→27304 后捕获新 cgroup 的 bind 18081/18080，lost=0（artifacts/bpf/upgrade_cgroup_refresh）。tracefs offset 由 _Static_assert 编译期保护。
- **入口/退出关联：** enters hash(tid) 保存 ktime_ns、fd、pid/tid、cgroup_id、addrlen、原始 sockaddr 32B、comm、read_ok；退出用 tid 查回、写 ringbuf event、删除 map；无入口不输出。bpf_probe_read_user 读失败→read_ok=false 仍可报告返值。
- **事件字段：** ktime_ns、pid/tid/comm/cgroup_id/family/addr/port/fd/ret/errno/success/addrlen/read_ok；socket family 在 userspace 解析（AF_INET/AF_INET6；sockaddr_un 等 family 0），端口网络字节序转 host。loader 把 ktime 转实时纳秒（CLOCK_REALTIME−CLOCK_MONOTONIC offset），输出 JSONL；ringbuf 满时 per-CPU lost_events++，退出时 stderr 报告 lost_events；本次实测 lost=0。采集器 BpfEventTail 从 /run/linuxtrace-lab/bpf-events.jsonl 增量读，source=bpf。
- **实测：**
  - normal S03 reload listen 18080→18081：捕获 nginx master pid bind 127.0.0.1:18081 fd=10 ret=0 success=true cgroup 匹配；恢复 HUP 又捕获 18080 成功 bind；missing_sources 变空，revision 2。
  - S05 bind conflict：捕获 5 条 ret=-98 errno=98 EADDRINUSE，逐条间隔 ~500ms，pid 为 nginx master、cgroup 匹配；error.log 对应 5 次 bind() failed + still could not bind；top bind_conflict 仍 100，missing_sources 空；revision 增至 5（迟到/同秒多条 bind 日志导致证据精化）。
  - 人工 --all 诊断还看到 systemctl/ss 等 AF_UNIX/US 的 bind 与 family 过滤；cgroup filter 有效排除 helper python 进程（helper 在另一 cgroup，未进入事件）。
- **eBPF 对排序的影响：** 本实现的评分表未把 bpf 加分（避免超过 100 与重复计分），因此 A/B/C 首位排序一致；C 增加的是证据完整性与故障直接解释（内核返回 -98/EADDRINUSE、时间/pid/fd 粒度）与 missing_sources 消失。报告会如实说明「accuracy 无提升、证据完整性/诊断解释提升」。

## 11. 恢复流程（restore.py）

1. plan_restore：snapshot 存在；role=config 且 realpath 等于白名单 config 文件；state=present；对象存在且 sha256 与 DB 一致；UTF-8；大小上限；当前配置文件不能是 symlink/非普通；父目录 realpath 校验；当前磁盘需匹配最新 config 快照（sha/mode/uid/gid）或调用者带 --expected-current-sha；否则 current_mismatch。返回目标/当前/ diff 预览。
2. dry-run：只返回 preview，无文件/DB 变更（CLI --dry-run）。
3. confirm：必须 --confirm；必须 root；重新读当前状态二次并发检查；当前内容备份到 state_dir/restore-backups（内容+meta 保存）；把目标内容写到同目录 .nginx.conf.restore.*.candidate.tmp（相同 nginx -p/-c，fsync）；用同一 nginx 二进制做 nginx -t；失败 → 删除候选、写 action.restore result=blocked_candidate_invalid，原环境不变（S13）。
4. 候选通过：原子 os.replace 到 config，fsync 目录；校验安装后 hash；重载（记录 action.reload 含 config sha）；轮询 /proc/systemctl 最多 4s 确认新 worker 代际（generation 变化且有 workers）。成功 → action.restore applied/verified；备份保留。
5. 失败分支：重载命令失败或 4s 无新代际 → 回滚：原子写回备份内容/原 mode/uid/gid → reload → 等新代际相对失败代际再变；成功 → result=rolled_back（rc=1）；回滚也失败 → result=rollback_failed，保留备份/现场并不再自动尝试。
6. 与故障生命周期：恢复重载若是 applied，分析器会把更早 open publish incidents resolve；业务 incidents 需由真实探针连续 3 次 ok 才 resolve（不是 restore 命令成功就算恢复）。S03/S04/S05/S06/S10/S11/S13 均实测通过。
7. 静态页恢复（v1.1.0）：role=static 也允许恢复（精确白名单路径、父目录非 symlink、对象 sha/UTF-8/大小、当前需匹配最新 static 快照或 expected sha）；static 不需 nginx -t/重载，而是备份当前内容+meta → 同目录临时文件原子替换 → 校验安装后 sha256/mode/uid/gid → applied+verified，失败回滚并校验；同样写 action.restore（role=static、candidate_check.skipped、无 reload_action_id），由后续探针恢复 resolved。S08 cleanup 已改为真实 guarded static restore 并新增断言；config 恢复流程/回滚/代际验证不变。
8. 仍有限制：仅 config 与 static 两类角色；后端进程/其他文件仍由场景受控 systemctl 操作；无 Web 恢复按钮；备份保留在 state 目录并复制到 run artifacts。

## 12. Web / API / CLI

- **Web：** 标准库 ThreadingHTTPServer，仅 GET/HEAD；其他方法 405（无任何写操作路由）。所有动态内容由原生 JS 用 DOM textContent 写入；无第三方 CDN；CSP default-src 'self'、X-Content-Type-Options、X-Frame-Options DENY、Referrer-Policy no-referrer。每次请求新开只读 SQLite 连接（mode=ro）；lt-web 非 root；只读页面/API 仅 127.0.0.1:18765。
- **端点：** GET /api/health、/api/overview、/api/events（service/source/kind/from/to/cursor/limit，另 tail=1 供 UI 实时时间线取最新 N 条并按升序返回；默认 50 上限 200；键集分页 (ts_us,event_id)）、/api/snapshots（role,cursor,limit）、/api/snapshots/{id}/diff?base=、/api/incidents（status/domain/kind/service/limit）、/api/incidents/{id}?revision=、/api/actions、/api/metrics（range,step；v1.1.0 修正 incidents_opened 从 incidents 表、probe_ok/probe_errors 从 probes JOIN events、nginx_errors、probe_ok_rate）。未知对象 404，参数/游标 422，DB 不可用 503；错误统一 {"error":{"code","message"}}。不接受任意路径；diff/log 只用 textContent 渲染。
- **前端：** 总览（probe 四卡、磁盘 vs 运行/状态、采集健康（sources chips/gaps）、未关闭故障）；时间线（来源过滤/limit、展开原始 payload、2s 刷新、暂停/回放时暂停）；快照（角色过滤、列表、详情：元数据/SHA/语义 chips/Audit 操作身份/统一 diff/基准切换）；故障（过滤、列表、详情：候选 rank/score/分类/运行证据、理由表、反证、缺失证据、恢复动作、进入回放）；只读回放（选故障+窗口，事件按原始时间顺序+冻结候选，不随实时刷新）。
- **API 补充：** snapshot diff 返回 operator/operator_candidates/ambiguous（按匹配路径的 Audit 文件写事件，auid/euid→用户名 via pwd）；incident 详情返回 candidates/reasons（v1.1.0 起每条 reason 归一化 points==weight、ts_us==event_ts_us 且带 event 摘要）、recovery_actions、revisions；/api/health 与 /api/overview 的 collector.sources 含 configured/healthy/tail_active/last_poll_*，heartbeat.tails 为本轮审计/日志/BPF 轮询可达性（v1.1.0）。
- **CLI：** status/events/incidents/replay/restore/action/collector/web/doctor；v1.1.0 修复 incidents <id> 证据 points/ts_us 归一化与崩溃，并支持 incidents <id> --json；restore exit 0 applied、1 blocked/rolled_back、3 guard error；action root only。
- **权限：** collector root（需要 audit.log、systemctl、ss -p、写 state）；bpf root；web lt-web（组 lt-web 可读/写 WAL 需求，API 只读）；restore root（CLI）。

## 13. 与初始设计的差异与修订

1. **配置格式：** 计划示例 YAML；实现用 JSON（stdlib，无 PyYAML 依赖）；字段语义基本一致并扩展了路径/项目配置；configs/config.json 是生产配置。
2. **Web 框架：** 计划建议 FastAPI+Jinja2；实现为 stdlib HTTP + 原生 JS/CSS（零第三方 Python 依赖、离线部署更稳）；功能覆盖计划页面与 API。
3. **快照范围：** 计划 L266 只监控 /etc/linuxtrace-lab；按 S08 实测要求将 static 路径纳入白名单（独立 role=static），否则 S08 权限差异不会被记录。这是对计划口径的修正。
4. **额外表/字段：** actions、incident_candidates、incidents.domain/detected_us/title/summary、snapshots.role/mtime_us/detected_us/gap、probes.detail 等；原六表保留并满足约束。
5. **验收状态隔离：** 计划说每个场景独立运行；实现为每个 run 前重置运行态 DB/objects/backups/heartbeat（不删 artifacts/系统 audit），确保 S07 等窗口不被前一场景事件污染；--no-reset 用于连续演示。
6. **eBPF：** 计划 C+libbpf+CO-RE；实现 C+libbpf tracepoint（手工按本机 tracefs format，不依赖 vmlinux.h），cgroup 过滤、ringbuf、lost 计数、真实时间转换均实现；未采用 CO-RE 重写上下文，报告如实说明。
7. **基准时长：** 若最终 benchmark 因课程时间缩短（计划 30s+120s×3组×3次），将在 EXPERIMENTS 注明实际口径；不把短跑冒称计划完整时长。若未执行则标「未完成/未验证」。
8. **报告/模板/通知：** 未拿到 24 级正式模板；当前报告为草稿版并显著标识待套模板；正式提交前需填写真实学号/班级/课程/日期/命名并核对通知。
9. **实测硬件：** 2 vCPU/19G 根盘 ≠ 计划建议 4 vCPU/40G；文档/基准按实测。
10. **Nginx 重试行为：** 计划假设重载失败旧配置继续；实测补充：重试窗口内释放冲突会让迁移成功；S05 测试/恢复/文档已考虑并保留原始失败样本。
11. **审计身份：** 实测 auid=1000/euid=0，exe=/usr/bin/python3.12（sudo 启动场景脚本）；系统无审计/auid 未设置时显示未知（S12 离线），不猜 root。
12. **eBPF 目标 cgroup id：** stat cgroup 目录 inode 与 bpf_get_current_cgroup_id 一致（实测）；restart nginx 后 cgroup 目录可能重建（inode 26954→27304 实测）。v1.1.0 loader 每 0.25s 自动跟随并更新 map（--all/显式 --cgroup-id 例外）；Requires=lt-nginx 亦会重启 bpf；SIGHUP 不改变 cgroup。
13. **实时分析范围（v1.1.0）：** 计划未规定实时分析事件范围；为避免 2h 后全量扫描（29,513 events 每轮 0.33–0.40s/108MiB），collector/web/CLI/overview 默认只分析近 900s（analysis.live_lookback_seconds），但任何仍 open 的旧 incident 会将其 opened−window 纳入范围；离线 replay 仍全量。旧于窗口的已解决 incident 不再被迟到证据修订（trade-off）。
14. **静态恢复（v1.1.0）：** 原限制“恢复仅 config”；现角色白名单扩展 config+static；S08 cleanup 由 chmod 改为真实 guarded static restore（新增 static_restore_via_cli_applied 断言）。后端状态恢复仍不在 CLI 范围。
15. **基准方法（v1.1.0）：** v1 每请求新连接；v2 默认 keep-alive 持久连接，--no-keepalive 可复现旧法；两套原始 CSV 均保留。v2 吞吐提升约 51–60%，但 ~0.04–0.05% 客户端错误未根除，仍同机 2vCPU 竞争，不能作为精确开销定论。
16. **健康/指标语义（v1.1.0）：** 修复 metrics 分桶 incidents_opened 恒 0、探针桶空、源 poll age 误报；新增契约测试。

## 14. 限制与将来工作

- 仅覆盖单实例单后端单静态页；无 include/变量语义解析；规则仅 v1，样本 14 场景 × 3 repeat（单机），不能宣称通用准确率。
- 业务故障只以 HTTP 契约为主观测量；未集成 Prometheus 等外部监控；未做跨主机时钟同步；未做数据库自动保留清理（长期运行需清理策略/容量管理）。
- 安全：Web 只读但 SQLite WAL 需要 lt-web 对 state 目录有写权限（DB 层只读）；进一步可做只读副本/文件权限分离。恢复支持 config 与 static（v1.1.0）；其他文件/进程恢复仍未 CLI 化。eBPF/root 服务代码需最小化审计。
- 实时分析 lookback=900s：旧于窗口的已解决 incident 不会被迟到证据修订；开放中的旧 incident 已纳入；离线 replay 仍全量。若需全量长期审计，请用 replay。
- 未验证：非 Ubuntu 发行版/其他内核、多核高并发压测、长时间稳定性、真实生产 Nginx 复杂配置、多租户、跨重启自动续采（重启后游标/状态表保留但主动测试仅 S11 采集中断，不是整机重启）、报告正式模板适配。

## 15. 第二轮升级（v1.1.0，2026-12-23 17:00 后）

完整问题清单、改动、真实 A/B profile、eBPF cgroup 自动跟随、静态恢复、keep-alive benchmark v2 与测试见 [UPGRADE2.md](development/UPGRADE2.md)；正式验收 R2 结果见 EXPERIMENTS 第 10 节。

## 16. 第三轮升级（v1.2.0 / rule_version v2，2026-12-23 20:00 后）

- 新增候选 nginx_stopped（S15：仅停 lt-nginx，服务 inactive + 18080 closed + entry/static 故障 + 后端直连健康 → 100 strong）与 static_content_changed（S16：check.txt 内容篡改，200 但 body_mismatch，无需重载 → 100 strong；guarded static restore 恢复内容后 resolved）；旧 14 场景 + 新 2 场景 = S01–S16；规则版本升至 v2（权重不变），旧 R1/R2 artifacts 保持 v1。
- 证据语义：static-only 变更不再要求 bpf 来源；场景证据对象归一化 points/ts_us；cleanup_default 可在异常中止后重启 nginx/bpf、按 static 快照恢复被篡改内容；collector 启动检测 boot_id 变化，旧 boot 仍 open 的 incident 标记 resolved 但 summary.resolved_by=boot_changed / resolution_confirmed=false，并发 collector.boot_changed，避免“重启=已恢复”的假象。
- eBPF loader 增加 out + ".heartbeat"（每次 ≥0.5s，优雅退出 unlink）；collector tails.bpf 要求心跳新鲜 ≤2.5s，停止 bpf 后 API healthy=false、恢复后 true（实测）。
- 完整问题表（G1–G9）、真实 S15/S16 首跑/失败与修复、长稳证据、整机重启实测见 [UPGRADE3.md](development/UPGRADE3.md)；R3/R4/R5/R6/R7 结果分别见 EXPERIMENTS 第 11/12/13/14/15 节（当前为 v1.12.0 R7，rule v3）。
