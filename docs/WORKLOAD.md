# 工作量与贡献证据（WORKLOAD）

> 原则：不把第三方行数/依赖数当个人贡献；所有数字可由仓库与 artifacts 复核。生成时间：2026-12-23。

## 1. 自编代码规模（不含依赖、构建物、artifacts、文档）

统计命令：`find src/linuxtrace -name '*.py' | xargs wc -l`、`wc -l bpf/*.c bpf/*.h bpf/Makefile`、`wc -l src/linuxtrace/web/static/*`、`wc -l tests/*.py scripts/* deploy/*`。

| 模块 | 文件 | 行数约 |
|---|---|---:|
| 配置/时间/语义 | config.py 306、timeutil.py 114、nginx_semantics.py 112 | 532 |
| 存储/快照/动作/恢复/概览/回放 | storage.py 445、snapshots.py 277、actions.py 122、restore.py 360、overview.py 167、replay.py ~45 | ~1,416 |
| 采集器 | collector.py 246、state.py 209、audit.py 201、logs.py 137、probes.py 125、inotify.py 122、journal.py 115、bpf_tail.py ~75 | ~1,230 |
| 关联引擎 | correlation/engine.py 676 | 676 |
| CLI/Web 后端 | cli.py 336、web/server.py 462 | 798 |
| 场景/验收框架 | lab/scenarios.py 1562、nginx_config.py ~50、backend.py ~60、port_holder.py ~85 | ~1,757 |
| Python 合计 |  | **约 6,456 行**（如脚本打印） |
| 前端 | index.html 111、style.css 186、app.js ~469 | ~766 行 |
| eBPF | bind_trace.bpf.c 124、bind_trace.c 143、bind_trace.h 39、bpf/Makefile 22 | 328 行 |
| 测试 | tests/*.py（helpers + 12 test 文件：+test_engine_v2/test_boot_change/test_prune/test_web_security，共 72 用例 v1.3.0） | 约 2,500+ 行，72 个用例（WSL 70 pass+2 root/bpf skip；VM root 72 OK） |
| 部署/运维 | deploy/setup.sh 145、uninstall.sh 22、lab_up.sh 12、lab_down.sh 22、lab scripts、scripts/*、Makefile 82 | ~1,000+ 行 |
| 文档 | README + docs/* + report/* | 见 docs |

> 注：行数会随文档/截图/报告更新略变；以上来自 2026-12-23 约 14:48 的 `wc -l`，不是估算。第三方：Nginx、auditd、systemd、libbpf/bpftool、clang/gcc、Python stdlib 不计入自编。

## 2. 功能 → 文件 → 测试 → 证据 → 截图

| 功能 | 主要自编文件 | 自动化测试 | 真实 VM 证据（run） | 截图 |
|---|---|---|---|---|
| 配置接口/范围/端口/路径校验 | config.py | test_config_snapshots: 5 cases | setup/doctor/smoke；各 run environment | — |
| Nginx listen/upstream 语义抽取 | nginx_semantics.py | 4 cases + S03/S06/S09 | S03/S06/S09 events.jsonl | snapshot-diff |
| 内容+元数据快照/差异/删除重建/软链拒绝 | snapshots.py, storage.py | 快照 5 cases；S01/S02/S08/S10 | S01/S02/S08/S10; events/objects/db | snapshot-diff, s02-overview |
| SQLite WAL/幂等/事件 ID/版本迁移 | storage.py | StorageTests + 修订测试 | 全部 runs；db.sqlite3；runs.csv | — |
| inotify 触发/防抖/白名单 | collectors/inotify.py | test_inotify | 各变更 run 的 inotify config.changed | timeline |
| Audit 多记录归并/身份/auid 未知 | collectors/audit.py | 2 parser cases | S02–S13：auid=1000/euid=0；S12 缺 audit 回放 | snapshot-diff actor |
| Nginx error.log tail/标签 | collectors/logs.py | 3 cases | S05 bind 5次、S06 upstream、S08 permission denied | incident detail |
| journald cursor | collectors/journal.py | 实跑集成 | collector 日志；S07 服务停/启 | timeline |
| HTTP 四目标探针/契约 | collectors/probes.py | ProbeTests 4 结果 + 契约 | S01–S14；S08 200/403；S06 502 | overview |
| 服务/进程代际 | collectors/state.py | state payload + 实跑 | S03/S04/S05/S13 代际；S07/S14 后端状态 | overview/incident |
| 端口状态/占位进程区分 | collectors/state.py + port_holder.py | parse_ss + S05 | S05 18081 helper vs nginx；S03 端口迁移 | overview/incident |
| 业务故障状态机（fail2/recover3/单次抖动/单 incident） | correlation/engine.py | S03/S06/S07/S08/S09/S14 测试 | S14 抖动 1 失败不报；持续只 1 条；resolved | incident detail |
| 规则评分/反证/缺失/修订/回放 | correlation/engine.py, replay.py | S03/S06/S07/S08/S09 + 边界/修订/确定性 | S03 100、S05 100、S06 100、S07 100、S08 100、S09 100 vs 30；revisions | incident detail/replay |
| 发布状态（check/reload/失败单列） | engine.py, actions.py | S04/S05 测试 | S04 check_failed；S05 publish_failed 无业务故障 | overview/incident |
| 保护式恢复（preview/confirm/backup/candidate t/stub/rollback；v1.1.0 + static role） | restore.py, cli.py | test_restore_guards 10 cases（含 static apply/root）+ S13 + S08 | R2 S03/S04/S05/S06/S10/S11/S13 config；R2 S08 3 次真实 static restore applied+verified | snapshot-diff/incidents |
| eBPF bind（cgroup 过滤/ringbuf/时间/lost） | bpf/* | bpf_test.py + S03/S05 | S03 成功 bind；S05 5×-98；artifacts/bpf/summary.json | (终端/证据) |
| 只读 Web API/UI | web/server.py, static/* | 手工 Playwright + curl；API 445/422/404 测试? | 本地 18765；screenshots | 所有截图 |
| CLI/Makefile/doctor/smoke | cli.py, Makefile, scripts/* | make test/doctor/smoke 实测 | v1.3.0：make test **72 OK**（VM root；WSL 70+2skip）；smoke 11/11；doctor REQUIRED OK；CI run 51337304408 两 job 全绿 | — |
| S01–S16 验收框架/独立运行态/证据包 | lab/scenarios.py | R3 16×3（见 EXPERIMENTS 第11节） | artifacts/runs/<run_id>/；runs.csv（48 行，commit a3f1500，rule v2，873 断言）；S15/S16 见 UPGRADE3 | — |
| v1.2.0：规则 v2 新候选 nginx_stopped/static_content_changed + S15/S16 + eBPF 心跳 + boot 变化关闭旧 open + cleanup 自愈 | engine.py、snapshots/collector、bind_trace.c、scenarios.py、storage.py、tests/test_engine_v2.py、test_boot_change.py | 65 tests；S15 20 断言、S16 23 断言各3次通过 | artifacts/runs/20261223-1219*-S15/1219*-S16；artifacts/upgrade3/（整机 reboot 实测）；docs/UPGRADE3.md | — |
| v1.3.0：GitHub 开源工程化 — CI/license/contributing/security/changelog/API/ops/coverage/badges/screenshots；ruff 基线与死代码清理；**安全 probe 保留清理 prune**；Web 安全头/OPTIONS/URI 长度测试；repo 完整性检查 | pyproject.toml、LICENSE、CONTRIBUTING.md、SECURITY.md、CHANGELOG.md、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md、.github/workflows/ci.yml、scripts/check_repo.py、storage.py、cli.py、web/server.py、tests/test_prune.py、test_web_security.py | 72 tests；ruff clean；CI 51337304408 两 job success | GitHub kakalalaww/LinuxTrace；artifacts/quality/{coverage,ruff,repo-check,tests,prune_live_copy}.txt；docs/UPGRADE4.md；Release v1.3.0 | README + docs/images/ |
| v1.1.0 升级：有界实时窗口/健康指标/API 契约/静态恢复/eBPF cgroup跟随/keep-alive基准 | correlation/service.py、restore.py、overview.py、server.py、cli.py、bpf/*、benchmark.py、profile_live.py | 57 tests；UPGRADE2 证据 | artifacts/perf、artifacts/bpf/upgrade_cgroup_refresh、artifacts/bench/bench_20261223-091621.csv、docs/UPGRADE2.md | — |
| 基准/总结/报告/参考归档 | scripts/benchmark.py, report.py, docs/*, references/mhtml/* | 运行实测 | artifacts/bench; SUMMARY; 8 MHTML | — |

## 3. 真实工时与开发过程（如实）

- 起点：2026-12-23 13:35 CST 接到任务并开始研判；13:35–13:45 研判/VM 只读体检；13:46 起开发纪律/SSH/依赖安装；14:09 首次部署成功；14:10 手工 S03+restore；14:15–14:27 场景框架与 S01–S14 逐个调试通过；14:27–14:50 eBPF、基准、文档/参考、UI、状态 bug 修复、提交；14:50 起正式 REPEAT=3 验收与截图/报告/打包。
- 实际耗时以消息时间戳与 artifacts 时间戳为准：首轮约 13:35–15:11 CST，第二轮深度优化 17:01–17:35 CST；约 **2 小时级** AI 代理墙钟（含自动化等待）；不等同于人工投入；报告/答辩不要把 AI 墙钟写成个人手写工时。计划书 40–64h 为预计人工投入，实际只记录可核对的时间戳（commands.log、run environment、git log）。
- 开发过程保留了失败与修复（不是只呈现成功）：见 docs/PROGRESS.md，例如 setup 参数顺序失败、S05 首次占位提前释放导致迁移、S07 共享状态窗口污染、S09 bool断言、S14 测试谓词、Web stop 死锁、checkpoint 嵌套导致旧日志重放/journal TypeError、eBPF make 变量/头文件路径问题等；dev-runs 保留原始失败 run（VM 上 artifacts/dev-runs/）。
- 外部协助：AI 编程助手（见 UPSTREAM 声明）；无第三方人工代码贡献。

## 4. 原始证据与可复算性

- 每个正式 run：`artifacts/runs/<run_id>/`：environment.json（git commit/OS/硬件/版本）、commands.log、events.jsonl（全部原始标准化事件，可重放）、expected.json（标准答案仅验收用）、actual.json、assertions.json、metrics.csv、probes.csv、db.sqlite3（SQLite 一致备份，gitignore 不提交）、restore-backups/（本次恢复前配置副本，gitignore 不提交）。`events.jsonl` + `runs.csv` 已提交/可离线复算。
- 汇总：`artifacts/runs.csv`、`artifacts/SUMMARY.md`（由 scripts/report.py 生成）、`artifacts/bpf/summary.json`、`artifacts/bench/bench_*.csv + summary_*.json`。
- 截图：`artifacts/screenshots/` 15 张（真实浏览器 1366×768/1920×1080；均为 15:00 前 R1/演示序列；v1.1/R3 仅修展示/健康语义与新增候选，主界面视觉未变，未重拍；S15/S16/reboot 为文本/JSON/DB 证据）。
- 第三轮升级证据：artifacts/runs 中 S15（20261223-121926-S15-r1-juw4 / 121934-r2-75rw / 121941-r3-ewq6）与 S16（20261223-121949-S16-r1-v34a / 121957-r2-dr2v / 122005-r3-98ju）；artifacts/upgrade3/（reboot_before.json、incident_before.txt、reboot_after.txt、reboot_after.sqlite3、reboot_journal.txt）；failure S15 121019 保留在 VM dev-runs/pre-upgrade3；UPGRADE3 记录。
- 参考归档：`references/mhtml/*.mhtml` 8 份 Chrome CDP 保存；见 docs/REFERENCES.md。

## 5. 尚未完成/未验证（必须如实列出）

- 正式作业通知/模板/当前截止日期未取得；未套官方模板；报告是草稿（见 report/）。
- GitHub 仓库当前为 private（含姓名/学号/内网实验 IP）；是否 public/邀请老师需用户决定。无正式类型检查(mypy/pyright)、属性测试、shellcheck 全量；CI 只跑离线（真实 VM 48-run 验收不在 CI）；覆盖率总体 44%（核心 92%，live harness 离线 0%）；scenarios.py 单文件仍是架构债。
- 未验证跨发行版/其他内核（含 eBPF tracepoint 布局差异）、未做多日/多次重启/断电/内核升级、未做大规模准确率、未验证多租户/远程管理；无 include/变量解析。
- **整机重启已实测 1 次（v1.2.0，2026-12-23 20:21 CST）**：boot f052cded→7620e41c；六服务 enabled+active、audit 规则加载、bpf cgroup=2734 心跳、collector 自动启动；旧 open incident 标 resolved_by=boot_changed/unconfirmed（证据保留）；collector.boot_changed 与 gap(boot_changed=true)；历史/快照保留；API 五源 healthy、smoke 11/11；详见 UPGRADE3 第4节与 artifacts/upgrade3/。
- 基准为缩短版（3s+12s×3×3 groups），且负载生成器与 2vCPU VM 同机竞争；无离线回放性能替代；误差/客户端错误需看原始 CSV，不可把结果泛化。
- 恢复支持 config/static 两类；S16 已验证 static 内容恢复；后端进程/其他文件仍由场景受控 systemctl 完成；静态恢复无 reload 代际语义。
- 有界实时窗口 lookback=900s；旧于窗口的已解决 incident 的迟到证据不再修订（离线 replay 全量）；基准 v2 错误率 ~0.04–0.05% 未根除、同机竞争仍在。
- 旧 boot open incident 只能标 resolved_by=boot_changed/unconfirmed，不能算恢复确认；新候选仅覆盖 lt-nginx 停止、static 内容/删除，未覆盖 Nginx 卡死但 active、上游慢超时、磁盘满等；详见 UPGRADE3。
- 报告已追加第二/三/四轮升级与工程化章节并重生成（**26 页**；v1.3.0 内容见第 10.5 节/README/UPGRADE4/CHANGELOG）；当前 WORKLOAD 若有出入以最终 artifacts/report 为准。
