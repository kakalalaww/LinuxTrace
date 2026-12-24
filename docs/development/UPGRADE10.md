# 第十轮：从“删花瓶”到“让证据可信、让阅读无歧义、让测试兜底”（v1.9.0）

> 用户要求“再次深度思考、发挥智能、全面详细优化”。这一轮不再做视觉换皮（v1.7 设计系统保留），而是回到真实 VM 数据与工程底层，处理三件更值钱的事：**① 真实事故为什么出现 4 条故障、其中 2 条没有候选，界面会不会误导人；② 全五视图的 WCAG/无障碍是否真的都达标；③ 核心采集/时间/代际证据的测试缺口与覆盖率。** 全部改动均有真 VM 实测或离线测试证据。

## 1. 站在真实 VM 数据上看到的三个问题（不是臆想）

- **同一根因显示为多条彼此无关的故障**：23:39 用户跑 S03/重置时，VM 上出现 4 条已恢复 incident：entry + static 各一条（top candidate=listen_port_changed 100），随后 entry + static 各有 1 条 **candidate_count=0** 的瞬态 incident。对新手：左边列着 4 条“故障”，不知道哪条才是根因、为什么还有“无候选”的；此前 UI 只在每条详情里孤立展示，没有把它们联系起来。
- **零候选被当成“0 分候选”展示**：旧版显示“首位 无候选 0/100”“候选 0 · 首位 无候选 0/100”，列表右侧也是“0/100”、mini 列表也是 0/100 —— 容易让新手误以为“系统给了一个 0 分结论”，而不是“证据不足、未生成候选”。
- **全视图无障碍/对比度只审了总览**：E2E 的 a11y/对比度审计只跑 overview 的 18 类选择器；真实检查（新增全五视图逐可见文本扫描）第一遍就抓到 3 个真问题：KPI 状态点用彩色“●”文字（绿/黄/红对白 2.62:1 等，虽 aria-hidden 但按文本算不合规）；状态 banner 的 ✓ 白字在亮绿底（2.62:1），⚠/! 同理；回放当前事件行使用 accent-soft 淡靛蓝底，其 faint 时间戳 4.39:1（低于 4.5）。这些都不是“新增功能”，而是已有页面的真实缺陷。
- **底层证据链测试缺口**：coverage 48% 时 journal collector 仅 12%、timeutil 53%、state 52%（worker generation 证据一半没测）——而“重载后新 worker 代际”“journal 日志证据”“时间/ID 归一化”正是规则判定 activation / time_proximity 的关键；这里出错比 UI 错位更严重。另发现 Makefile 的 coverage target 实际没有 --fail-under（文档声称有；只有 CI 有），已补齐。

## 2. 这轮具体改造

### 2.1 同时间窗关联故障（只读、诚实、无后端重构）
- 新增前端 relatedIncidents(inc)：从当前已加载故障列表中取 opened_us 与当前故障相差 ≤15 秒的其他故障（最多 4 条），在故障详情时间条下方显示“**同时间窗的其他故障（可能同一根因）**”；每条一行：中文标题 + 状态（未关闭/已恢复/重启后未确认关闭）+ 中文首要候选与分数（或“未生成候选”）+ 箭头；点击调用 openIncident(id)，同步列表选中与 hash 深链。
- 明确写“**可能**同一根因”：没有伪造后端因果关系、没有合并 incident 记录、没有改规则/API；只是把同时发生的多条故障放到一起让用户一眼看懂。没有同窗故障时整块不渲染（没有新增常驻视觉负担）。
- 真实 VM：点开 listen_port_changed 的那条，立刻看到另外 3 条（2 条无候选瞬态 + 1 条 entry）同窗；零候选那条也能看到同组带候选的根因条目。E2E 用临时 fixture 副本插入 1 条同窗伴随 incident（不改 tracked fixture），验证展示、点击与选中同步。

### 2.2 零候选：不再假装“0 分”，诚实解释 + 引导核对原始事件
- 时间条：候选 0 时显示“未生成达到门槛的候选”，不再显示“首位 无候选 0/100”；有候选时保持“首位 中文候选名 100/100”。
- 故障列表候选行：无 top_candidate 时显示“未生成达到门槛的候选 · 证据不足”，不渲染 0/100 进度条；mini 故障卡右侧显示“—”，meta 显示“未生成达到门槛的候选 · 证据不足”。
- 详情空态改为有边框的说明块：**“未生成达到门槛的候选（证据不足，不等于系统正常）”** + 两种常见原因（时间窗内无匹配的配置/服务状态变化；故障落在启动/恢复的瞬态窗口）+ 引导使用上方“在只读回放中打开”核对原始事件；明确“没有候选不代表归因结论”。
- 真实 VM：两条 0 候选 incident 现在这样显示；两条带 listen_port_changed 的正常显示不变；截图 ui-v1.9-incident-zero-candidate-1440.png。
- 边界：没有在规则层修复“启动/恢复瞬态为何也开故障”的根因（那会改变故障语义/验收记录，需要 R4 真机重跑）；当前先让界面不再误导，并保留真实记录。

### 2.3 全五视图 a11y + WCAG 对比度自动扫描（E2E）
- 新增 sweep：依次进入 overview / timeline / snapshots / incidents / replay，等真实数据渲染后，对 active view 内**所有可见、含直接文本的元素**：计算 computed color 对最近不透明背景色的 WCAG 对比度（普通文本 ≥4.5、大字 ≥3.0）；同时检查该视图全部可见按钮/链接有可访问名称、input/select 有 label/aria-label。结果逐视图断言，输出违规数/未命名数/未标注数/控件数。
- 第一遍抓到 3 类真实违规并修复：
  1. KPI 状态点由“彩色 ● 文本”改成 6px CSS 圆点（装饰不再进入文本对比度；语义仍不靠颜色：标签文字+数值/“正常/未生效/存活”）。
  2. 状态 banner 的 sb-icon 背景由亮语义色改为深色 #067647 / #b54708 / #b42318 + 白字（两主题均 ≥4.5）。
  3. 回放当前事件行 .event-row.replay-active 的 .ev-time/.ev-sub 改用 --muted（不再用 --faint），对 accent-soft 底达标。
- 第二遍：**五视图全部 0 违规、0 未命名控件、0 未标注输入**；overview controls=13、timeline=137、snapshots=5、incidents=8、replay=376（共 539 个控件被扫）。
- 边界：仍是浏览器 computed style/DOM 级审计（无 axe-core 规则库、无人工读屏测试）；只审当前浅色主题；不是 WCAG 认证。

### 2.4 测试与覆盖率：91 → 114，48% → 52%，门禁 47 → 50
- tests/test_timeutil.py（8）：boot_id 读/缺失回退；now/mono；iso_utc/parse_iso_utc 往返、带毫秒、无时区按 UTC；local_time 时区/非法时区回退；stable_event_id/sha/short_hash；rand_suffix 字符集/长度、json_dumps/loads 默认值；nginx 日志时间；/proc stat 解析（comm 内空格与括号、缺文件、畸形内容、真实 /proc/self/stat）。
- tests/test_journal_tail.py（5）：_run 的 spawn 异常/非零退出/超时/坏 JSON 行/有效 JSON 数组过滤；首次 poll 在尾部初始化 cursor 不回放历史；空 journal 不写 checkpoint；游标续读传 --after-cursor；无关 unit 过滤；二进制 MESSAGE 字节解码；坏 timestamp→now、坏 priority→6；4000 字符截断；c5 cursor 持久化；重启新实例从 checkpoint 续读；空 poll 保留 cursor+更新时间。
- tests/test_state_generation.py（10）：nginx workers/main/down generation；backend main/start ticks 与 down 变体；state_payload active_state/sub_state/workers/main_pid 变化、worker added/removed、previous_* 字段、backend generation-only；同 workers 时 main_pid 变化不改变 generation；/proc 表构建与 worker 子进程过滤排序；systemctl show 解析与 OSError/Timeout；collect_service_state active/空/非法 MainPID；parse_ss 边界（无用户监听→pid None、重复去重、未监视端口/垃圾行）；flatten_ports/ports_payload 无变化；collect_ports 成功/异常回退。
- 结果：Ran 114 tests OK（WSL 112 pass + 2 root/bpf skips）；coverage **52%（4,949 statements / 2,399 missed）**；journal 100%、timeutil 100%、state 98%；ci workflow --fail-under=50，Makefile coverage 也补上 --fail-under=50。
- CI 文案纠正：job 名 91→114 tests；mypy step 名从过时的“gradual gate — core modules clean, live harness exempt”改为“full package, zero module exemptions”（v1.6 起已零豁免，旧文案误导）；E2E 步骤 57→67 checks。

### 2.5 E2E：60 → 67 项（Chromium + Firefox）
- + related incident shown（entry 与 static 同窗伴随示例）；
- + clicking related incident opens it & syncs list/hash；
- + 5 条 all-view a11y+contrast sweep（overview/timeline/snapshots/incidents/replay）。
- 原 60 项全部保留；console/page/API 0 error 仍检查。

## 3. 实测与验证

- **真 VM（重新开机后 08:32 CST 同步部署）**：LinuxTrace **1.9.0**；make test（root）**114 OK**；smoke **11/11**；六服务 active；/api/overview version=1.9.0 rule v2；counts/open 以当时为准。真 VM 数据（4 条已恢复 incident：2 条 0 候选、2 条 listen_port_changed 100）验证：关联块正确显示 3 条同窗条目；0 候选显示“未生成达到门槛的候选”不显示 0/100；动作时间线中文标签+真实命令无 [object]；截图 2 张 ui-v1.9-*.png（真实 VM，Windows Playwright）。
- **离线**：114 tests OK（WSL 112 pass + 2 skip）；coverage **52%（4,949 statements / 2,399 missed）**；ruff clean；mypy 31 files Success；R3 replay 48/48 & 33 pairs；repo-check OK（43 required files, 65 links, 3 YAML）；**Chromium + Firefox E2E 各 67/67**，console/page/API 0，五视图 a11y/对比度 0 违规。
- **CI（commit 3c5d44d）**：run **51474078122 completed/success** — offline-checks（ruff、mypy 零豁免、114 tests、coverage gate 50%、R3 replay、repo-check、wheel/sdist 含字体打包）success；ui-e2e（GitHub Actions 上 Chromium + Firefox 各 **67/67**，含五视图 a11y/对比度与关联故障）success；bpf-object-build success。
- **Release（tag v1.9.0 → release.yml 自动）**：run **51474569612 completed/success**（约 4.5 分钟，6 大资产后补上 SHA256SUMS 并发布）；https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.9.0 ，7 资产均 uploaded：linuxtrace-1.9.0 wheel 262,300B、sdist 308,349B、report PDF 2,595,195B（30 页）、DOCX 2,470,300B、submission zip 34,254,345B、tar.gz 33,915,641B（CI 时间戳 20261224-003802）、SHA256SUMS.txt 762B。
- **本地最终导包**：artifacts/exports/LinuxTrace_submission_20261224-083334.zip（v1.9.0 源码/UI/新测试/UPGRADE10/v1.9 截图/30 页报告/质量证据；tar.gz 同目录；docs commit 后最终时间戳以 artifacts/exports 最新为准）。
- **收尾**：VM 已在线并运行 v1.9.0（114 tests OK、smoke 11/11）；保留重开的 SSH UI 隧道供查看；VM authorized_keys 中两条自动化公钥与本地 ~/.lt_vm_pass、~/.ssh/lt_ed25519*、~/lt_vm_exec.py、.dev 在收尾时清理（隧道已建立的会话继续有效）。

## 4. 这轮没有做（及原因）

- **没有在规则/数据层合并同根因 incident**：会改变 incident 语义、需要真机 R4 重跑与验收口径调整；风险高。当前用前端同窗提示 + 诚实文案解决“看不懂”，不伪装成后端已做根因聚类。
- **没有根治“启动/恢复瞬态也开故障”**：这是真 VM 观察到的 0 候选来源之一（重置/重载窗口）；可能是预期敏感度取舍（宁可多报不漏报），需要和规则验收一起改；本轮先消除界面误导。
- **没有做 5 人真实新生可用性测试**：这仍是下一步最有价值的验证；本轮新增关联/零候选/对比度是数据驱动修复，不是继续堆功能。
- **未变**：P0 live-VM 验收不进 CI、scenarios.py 1.7k 行未拆分；类型非 strict；无像素基线/axe 全量/WebKit；仓库 private/个人信息、课程模板/通知/截止、原计划书凭据。
- 真 VM 过夜会离线；每次开机后网页需重开 ssh 隧道；自动化 key 用后即删（v1.9 收尾已清理）。
