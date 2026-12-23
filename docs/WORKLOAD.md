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
| 测试 | tests/*.py（helpers + 8 test 文件：+test_api_cli/test_live_window/test_tail_resume） | 约 1,700+ 行，57 个用例（v1.1.0） |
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
| CLI/Makefile/doctor/smoke | cli.py, Makefile, scripts/* | make test/doctor/smoke 实测 | R2：make test 57 OK（VM root，WSL 55+2skip）；smoke 11/11；doctor REQUIRED OK | — |
| S01–S14 验收框架/独立运行态/证据包 | lab/scenarios.py | R2 14×3（见 EXPERIMENTS 第10节） | artifacts/runs/<run_id>/；runs.csv（42 行，commit c3d86c9，744 断言） | — |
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
- 截图：`artifacts/screenshots/`（真实浏览器 1366×768/1920×1080；文件名与场景对应，见下节/EXPERIMENTS）。
- 参考归档：`references/mhtml/*.mhtml` 8 份 Chrome CDP 保存；见 docs/REFERENCES.md。

## 5. 尚未完成/未验证（必须如实列出）

- 正式作业通知/模板/当前截止日期未取得；未套 `学生实验报告格式 - 期末大作业.doc`；报告是草稿（见 report/）。
- 未验证跨发行版/其他内核（含 eBPF tracepoint 布局差异）、未验证整机重启后的自动续采（仅验证 collector 进程停止/重启 S11）、未做长时间稳定性/大样本准确率、未验证多租户/远程管理；无 include/变量解析。
- 基准为缩短版（3s+12s×3×3 groups），且负载生成器与 2vCPU VM 同机竞争；无离线回放性能替代；误差/客户端错误需看原始 CSV，不可把结果泛化。
- 恢复支持 config/static 两类（v1.1.0 起 static 也可 CLI preview/confirm）；后端进程/其他文件仍由场景受控 systemctl 完成；静态恢复无 reload 代际语义。
- 有界实时窗口 lookback=900s；旧于窗口的已解决 incident 的迟到证据不再修订（离线 replay 全量）；基准 v2 错误率 ~0.04–0.05% 未根除、同机竞争仍在；详见 UPGRADE2 与 EXPERIMENTS 第10/11节。
- 报告正式排版、截图补充、打包成 .rar 等交付收尾在首轮完成；v1.1.0 后报告已追加升级章节并重生成（页数以最终 PDF 为准）；当前 WORKLOAD 若有出入以最终 artifacts/report 为准。
