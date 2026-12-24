# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/) 与语义化版本。更早的逐轮开发记录见 [docs/development](docs/development)。

## [1.12.2] - 2026-12-24

### Fixed
- Live VM workflow 的部署 `rsync --delete` 会删除未被 Git 跟踪的已构建 `bpf/lt-bpf-bind`。原成功 run 51583045583 的 smoke 依赖旧的仍在运行进程，且 repeat=1 acceptance 未断言 eBPF，因此未覆盖 eBPF。现在保留 `bpf/lt-bpf-bind`、`*.o`、`*.skel.h`，部署后重启 collector/web 并检查 eBPF active，验收后运行 `scripts/bpf_test.py`，artifact 上传 `lt-live-bpf.log`/`summary.json`。
- 修正后 live dispatch **51584936645**（commit 615be6e）success：16/16 runs、291/291 断言、16/16 cleanup，eBPF S03/S05 evidence PASS；伴随 CI 见 Actions。

## [1.12.1] - 2026-12-24

### Added
- `.github/workflows/live-vm.yml`：`workflow_dispatch` 的 self-hosted live VM 验证。将 dispatch 的 main commit 部署到 `/home/lh034/LinuxTrace`，运行 root 单测+smoke，可按 `repeat=1|3` 跑 S01–S16 真实验收，上传 `live-vm-<run_id>` artifact（日志+runs.csv+SUMMARY.md）。workflow 限 canonical repo/main；runner `linuxtrace-lab-vm` 为 VM 上的专用 root service。

### Fixed
- systemd 启动的 runner 默认 audit loginuid 未设置，导致 S02/S03/S04 等 AuID 身份断言失败（首次 dispatch 51582346111：7/16 pass）。live-vm acceptance step 在 root shell 中写入 `/proc/self/loginuid`=lh034 uid，模拟人工 sudo 登录上下文（euid 仍 root）；dispatch 51583045583 全通过。

### CI
- Live VM run **51583045583**（`fb220db`）success：16/16 runs、291/291 断言、16/16 cleanup、rule v3；artifact `live-vm-51583045583`；伴随 CI 51583023949 success。一次失败 dispatch 保留在 Actions 历史。
- 本地 134 tests、coverage 55%、ruff/mypy、repo-check、R7 回放/证据契约/变质门禁不变。

## [1.12.0] - 2026-12-24

### Fixed
- 恢复回滚统一走 `_rollback_config`：恢复前先读取当前 worker 代际，回滚实际重新安装后必须验证内容哈希、mode/uid/gid 全部回到原值，且 reload rc=0 并观察到新 worker 代际才返回 rolled_back。rollback 安装异常、reload 异常/非零、内容不匹配都捕获进 action.restore payload，不再以未记录异常逃逸或误报成功。
- static 回滚改为验证恢复内容+元数据，删除回滚也验证目标确实消失；备份失败在校验后、安装前即 blocked 并写 action.restore 记录；初始 reload 异常也进入同一回滚流程。

### Tests
- 新增 `tests/test_restore_rollback.py` 5 项故障注入：apply 失败后完整回滚、回滚安装抛错仍留痕、回滚 reload 非零不报成功、回滚内容不匹配不报成功、备份失败阻断。
- 离线 129 → 134 tests；coverage 53% → 55%（5,097 statements / 2,273 missed），restore.py 32% → 67%。
- 真 VM：root 134 tests OK、smoke 11/11、六服务 active、API 1.12.0/rule v3；R7（commit e098cd6）48/48 run、873/873 断言、48/48 cleanup；回放 48 runs/2,577 events、33/33 候选/分数对、51 证据契约、192 变质检查全过；eBPF S03/S05 PASS。

## [1.11.0] - 2026-12-24

### Changed
- 多因并列不再伪装单根因：incident summary 增加 `top_tied` / `top_candidates`；UI 在总览故障卡、故障列表、详情、回放和候选项对比中显示“并列候选 / 并列首位”，并列候选卡均标 top；`top_candidate` 仅保留为确定性兼容字段。
- 单候选/无并列场景的文案不变；历史 summary 缺新字段时按单候选兼容读取。

### Added
- `scripts/verify_runs.py` 增加 4 类变质检查：输入倒序、时间整体平移+换 boot、去 bpf、去 audit 后的结论不变性；R5 48 runs × 4 = 192 项，全部通过。
- 前端合同测试补充 tie 展示契约；`test_engine_semantics.py` 增加双根因 100/100 并列回归测试。
- 开源发布元数据：`src/linuxtrace/py.typed`（PEP 561）、`pyproject.toml` 的 Homepage/Repository/Issues/Changelog URL、`.gitattributes` 行尾策略、`docs/RELEASING.md` 发布清单，CI 校验 wheel 含 `py.typed`；SECURITY 支持版本表更新至 1.11.x。

### Fixed
- 重载证据匹配改为按 action 的 `start_us..end_us` 窗口：collector 可能在 `systemctl reload` 返回（action end）前几毫秒就采样到新 worker 代际；此前只看 `ts_us >= action.ts` 会判 unknown，导致 S04 恢复后发布故障不关闭。`_applied_after_reload`、`_reload_outcome`、overview 的 applied 历史均统一修正；新增回归测试。

### Tests
- 本地离线 126 → 129 tests；coverage 53%（5,059 statements / 2,388 missed）；ruff、mypy 31 files 通过。
- 真 VM：root 129 tests OK、smoke 11/11、六服务 active；R6（commit e19a7b4，rule v3）48/48 run、873/873 断言、48/48 cleanup；回放 48 runs/2,580 events、33/33 候选/分数对、51 候选证据契约、192 项变质检查全过。

## [1.10.0] - 2026-12-24

### Changed
- 关联规则升级到 `rule_version v3`，权重/阈值不变：因果触发（配置/静态变更、状态转换及触发重载）必须不晚于首次失败；证据观察窗口在 incident 未关闭时随同 boot 最新事件推进，关闭后保留 `resolved_us + late_event_seconds`（10s）的迟到证据宽限。
- 缺失来源只依据因果窗口中的变更类型；后续恢复/无关变更不再向旧故障追加 audit/bpf 要求。

### Fixed
- 迟到日志/探针在检测之后到达可真正修订候选分数与证据（未关闭 incident 的观察窗口）；`late_event_seconds` 首次被使用。
- `runtime_evidence` 由实际 activation/independent 证据推导，不再在未观察到运行证据时先置真；`independent_evidence` 与 `field_match` 复用同一个失败 probe 的问题已消除（backend_stopped 绑定状态事件；static 无日志时使用健康入口反证，均缺失则记为 missing 不加分）。
- Web 服务拒绝非本机 Host 头（阻断浏览器 DNS rebinding 读取本机 API），并设置 15s 处理超时避免慢连接长期占线程。
- `AuditTail` 处理 auditd 轮转：切换新 inode 前先读完旧 inode 的未读尾部（audit.log → audit.log.1），避免恰好在轮转瞬间写入的 Audit 身份事件丢失；checkpoint 改为“已读字节”而不是“已消费完整行”，修复半行被重复拼接；带 key 但尚未收到 PATH 的组保持 pending，不再发出缺路径的半组。

### Added
- `scripts/verify_runs.py` 增加逐候选的证据契约审计：分值加和、分类/runtime 一致、reason/counter 事件存在、business field_match 不晚于 opened、field_match 与 independent_evidence 不共用事件。
- 新增 `tests/test_engine_semantics.py`（因果截止、迟到证据修订 revision、非复用证据、runtime 真实性）与 Host 头回归测试。
- 新增 Audit 轮转清空旧 inode 尾部、半行重读不重复两项回归测试。

### Tests
- 本地离线 118 → 126 tests；coverage 53%（5,031 statements / 2,383 missed）；ruff、mypy 31 files 通过。
- 真 VM：root 126 tests OK、smoke 11/11、六服务 active；R5 完整验收（commit a7d4e4d，rule v3）48/48 run、873/873 断言、48/48 cleanup；回放 48 runs/2,577 events，33/33 候选/分数对复现，51 候选证据契约 0 失败。

## [1.9.2] - 2026-12-24

### Fixed
- 离线回放（`analyze(..., boot=None)` / CLI replay）现在按 boot 独立分析并合并结果，不再把跨重启的连续探针失败合并成一条故障；跨 boot 输入不再污染时间证据。
- 总览的运行版本判定现在用「重载动作自身 boot 的 service.state」核对 applied 历史；重启后此前成功生效的非基线配置仍显示为 disk==running（applied），不再误报 modified_unapplied。无代际证据的重载仍保持 unknown。
- `prune` 现在同时保护 `incident_candidates.counter_json` 中引用的 probe 事件；只被反证引用的 probe 不再被保留策略删除，避免故障详情中的 event_id 悬空。
- 纠正文档中「游标与事件同事务」的不实表述：事件逐条提交并靠稳定 event_id 幂等重放，checkpoint 独立提交。

### Tests
- 新增 4 项回归测试：双 boot 同类失败不合并、旧 boot 成功重载跨重启保留运行 SHA、无代际证据不判 applied（test_overview.py）、只被 counter-evidence 引用的 probe 经 prune 保留。
- 本地离线 114 → 118 tests；coverage 52%（4,964 statements / 2,383 missed；engine 93%、overview 93%）。
- 真 VM root 118 tests、smoke 11/11、六服务 active；R4 完整验收 S01–S16 ×3 在 commit 7a526b4 上 48/48 pass、873 断言、48/48 cleanup（R3 归档，当前 artifacts 为 R4）。

## [1.9.1] - 2026-12-24

### Changed
- 重写 README：按标准开源项目结构组织（概览、截图、功能、架构、快速开始、使用、质量、目录结构、文档、限制、贡献与许可）；迭代历史与内部状态表移入 CHANGELOG 与 docs/development。
- 文档信息架构调整：docs/ 仅保留使用、设计、实验与质量文档，新增 docs/README.md 索引；PROGRESS、WORKLOAD、UPGRADE2–UPGRADE10 归档到 docs/development/。
- 重写 CHANGELOG、CONTRIBUTING、SECURITY、TESTING、COVERAGE、TYPECHECK，更新版本、命令与当前数据；清理过期说明与版本表。
- 界面文案精简：移除装饰性解释与重复措辞；状态说明、空状态、筛选与回放标题改为直接表述；错误提示与操作说明统一为短句。
- 修正「暂无候选」故障在列表中的显示，与详情页、概览列表保持一致。
- 清理 CI 步骤与 job 名称中的历史遗留措辞。

### Fixed
- 修复 0 候选故障在故障列表中仍显示 “首要候选 无候选 · 0/100” 的问题。

## [1.9.0] - 2026-12-24

### Added
- 故障详情新增「同时段的其他故障」：列出 15 秒内发生的其他故障及其状态、首要候选与分值；点击可直接打开并同步列表与 URL hash。
- 无候选故障改为明确的空状态与说明，不再显示 0/100 分值。
- 全五视图可访问性与 WCAG AA 对比度扫描进入 E2E，覆盖所有可见文本、按钮/链接可访问名及表单标签。
- 新增离线测试：timeutil（8）、journal tail（5）、state generation/ports（10）。

### Changed
- 测试 91 → 114；覆盖率 48% → 52%，阈值 47% → 50%；Makefile 的 coverage 目标补齐 fail-under。
- E2E 60 → 67 项（Chromium 与 Firefox 均通过）。
- CI job/步骤名称更新为当前测试数、覆盖率阈值与零豁免类型检查。

### Fixed
- 修复三处对比度问题：KPI 状态点彩色文本、状态图标白字亮色背景、回放当前行次要文字。
- 修复故障列表 0 候选显示伪分值与部分缺少中文的界面文案。

## [1.8.0] - 2026-12-23

### Removed
- 移除命令面板、工作区 chip、英文 eyebrow、侧栏重复采集卡、时钟、面包屑品牌重复、Hero kicker 与光晕等装饰及对应代码、样式与测试。
- 简化顶栏与侧栏，保留导航、采集状态、版本、上手指引与核心操作。

### Changed
- 总览顺序调整为「故障态势 → 最近动态 → 业务探测 → 版本与生效状态 → 采集链路 → 系统活动」。
- 候选卡以中文名称为主标题并保留规则标识；理由行以中文说明为主，规则与事件引用移至次级信息。
- 无关配置候选、静态/配置角色、动作时间线及 Audit 身份补充中文说明；侧栏加入演示命令提示。
- E2E 60 项（Chromium 与 Firefox）。

### Fixed
- 修复动作时间线显示 [object HTMLElement] 的问题并补充回归断言。

## [1.7.0] - 2026-12-23

### Added
- 新界面与设计系统：240px 深色侧栏、冷中性灰画布、白色卡片、靛蓝强调色与语义色；深色主题重新设计。
- 自托管 Inter Variable 与 JetBrains Mono Variable 字体（SIL OFL），包含预加载与 wheel 打包校验。
- 趋势区域折线图、可访问性检查（单一 h1、skip link、可访问名称、对比度）。

### Changed
- 重写样式与页面结构：统一按钮、输入、标签、卡片、列表、时间线、快照、故障、回放与响应式布局。
- 引入命令面板；该功能在 1.8.0 中移除。

### Fixed
- 修复 E2E 中 Python 非法转义警告；调高 muted/faint 文本对比度。

## [1.6.1] - 2026-12-23

### Fixed
- 修复 Firefox 下时间线在途静默刷新覆盖展开/搜索状态的问题：展开或搜索期间不再用静默响应更新列表与 meta。

## [1.6.0] - 2026-12-23

### Added
- R3 记录回放门禁（scripts/verify_runs.py）：重放 48 个验收 run 的 2,538 条事件，两次结果一致，并复核 33 个候选/分数结论。
- 回放引擎与 CLI 测试（+12）；E2E 支持 Chromium 与 Firefox。
- 无障碍/对比度审计与隐藏 h1。
- Release workflow：推送 v* tag 自动构建 wheel/sdist、导出包、校验和与 GitHub Release。

### Changed
- mypy 移除 scenarios.py 豁免，31 个源文件零豁免；修复 104 项类型问题。
- 测试 79 → 91，覆盖率 45% → 48%，阈值 44% → 47%。

### Fixed
- E2E 夹具心跳过期导致 Firefox 冷启动失败；改为运行期间持续刷新采集器心跳。

## [1.5.0] - 2026-12-23

### Added
- 服务端全库事件搜索 /api/events?q=（payload/kind/source/service/source_id/event_id，120 字符上限）。
- hash 深链 #/overview、#/timeline、#/snapshots/<id>、#/incidents/<id>、#/replay/<id>，支持前进/后退。
- 时间线 JSON 导出；Playwright Chromium E2E 进入 CI（51 项）；wheel/sdist 打包校验。
- 社区健康文件与 issue/PR 模板、Dependabot 配置。

### Changed
- 覆盖率门禁 44%；mypy 逐文件收敛；文档与截图更新。

## [1.4.0] - 2026-12-23

### Added
- 新控制台：五视图、深/浅主题、总览 KPI、60 分钟活动图、故障修订历史（r1/r2）、开机后未确认关闭提示。
- 只读回放支持逐步播放、滑杆与完整事件链；故障 JSON 下载；时间线筛选、搜索与 payload 展开；键盘操作与移动端适配。

## [1.3.0] - 2026-12-23

### Added
- GitHub Actions CI、MIT LICENSE、CONTRIBUTING、SECURITY、CHANGELOG、pyproject.toml、docs/API.md、docs/OPERATIONS.md、docs/COVERAGE.md。
- 探针事件保留策略 linuxtrace prune（--dry-run/--confirm/--vacuum）。
- Web 安全响应头与契约测试。

### Changed
- 测试 65 → 72；ruff 清理。

## [1.2.0] - 2026-12-23

### Added
- 规则 v2：新增 nginx_stopped、static_content_changed 候选与场景 S15/S16。
- eBPF loader 心跳；开关机 boot_id 变化时旧 open 故障标记为 resolved_by=boot_changed。
- 静态页受保护恢复与清理自愈；真实重启验证。

### Changed
- 规则版本 v1 → v2；正式验收 S01–S16 × 3：48/48 runs，873/873 断言。

## [1.1.0] - 2026-12-23

### Added
- 900 秒有界实时分析窗口；静态页角色受保护恢复；eBPF cgroup 自动跟随。
- 采集器心跳与 tail 状态；指标分桶修正；CLI 故障详情与 --json。
- keep-alive 基准与 profile-live 脚本；测试 46 → 57。

## [1.0.0] - 2026-12-23

- 初始版本：采集器、规则关联、SQLite 快照存储、只读 Web、受保护配置恢复、S01–S14 场景、可选 eBPF bind 追踪器、报告与参考资料。
