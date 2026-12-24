# 第五轮：UI/UX 全面重构（v1.4.0，暖色编辑台 × 深林侧栏）

> 用户要求：“继续深度优化啊 UI界面 布局 颜色配比 展示的内容 功能模块 全面详细优化啊”。本轮不再加规则/后端能力，专注把只读界面从“能用”升级为有设计感、信息层级清晰、可逐步复盘的操作台。所有界面数据均来自真实 VM（v1.4.0 / rule v2）；截图与 QA 记录在 artifacts/screenshots/ui-v1.4-*.png 与 artifacts/quality/ui_qa_v1.4.txt。

## 1. 之前界面的问题（设计复盘）

| 维度 | v1.3 界面 | 问题 |
|---|---|---|
| 布局 | 顶栏 + 标签页 + 纵向卡片；总览始终在标签页上方 | 无持久导航层级；左/右空间未利用；视图切换靠 tabs，信息密度与浏览动线一般 |
| 色彩 | 通用浅蓝灰底 + 深蓝顶栏；大量硬编码色值 | 缺乏品牌识别；状态色与背景色对比平庸；无深色模式 |
| 展示内容 | 总览为卡片堆叠，KPI 不突出；无时间趋势；Pulse/曲线缺失 | 新访客不知道“现在到底健康吗”；未把 metrics 与最近动态变成一眼可读的叙事 |
| 功能模块 | 时间线仅来源/条数下拉；快照列表+diff；故障详情展示候选；回放只能静态看事件 | 无全文筛选/顺序切换；故障修订历史未暴露；回放不能逐步播放；无 JSON 下载 |
| 交互质量 | 每 2 秒整页重绘，ticks 可能打断阅读/点击；回放只取 limit=200 | 展开/悬停被刷新打断；回放事件可能截断 |
| 响应式/无障碍 | 基础断点；无 skip link/focus/reduced-motion | 手机/窄屏与键盘体验不足 |

## 2. 设计语言与颜色配比（Warm Editorial Ops Desk）

- **主视觉**：深海松林侧栏（#0c201c → #081512，带细网格与青色光晕）配暖象牙纸面（#f2eee5）与米白卡片（#fffdf8）；像一本“运行值班日志”，区别于通用 SaaS 模板。
- **强调色**：主青绿 #0b766c（accent，浅底 #e2f4f0）；语义色：正常绿 #0b7750、关注琥珀 #9d530d、危险绯红 #b0382d、发布/信息蓝 #2f5c99、规则/动作紫 #5d4a9c。
- **字体层级**：标题用衬线（Noto Serif SC/Songti/SimSun/Georgia）营造编辑感；数字/时间/哈希/规则用等宽（Cascadia/Consolas）；正文用系统无衬线；全部本地字体，无外部资源。
- **深色主题**：html[data-theme=dark] 整套 CSS 变量重定义（纸面 #0b1412、卡片 #14201d、文字 #edf4ef、青绿提亮 #3cc7b7），通过侧/顶栏 ◐ 按钮切换并写入 localStorage；默认为浅色，可用 T 键切换。
- **状态不靠颜色单独表达**：每个探针/故障/候选同时有文字（正常/异常/待核实/强候选/重启后未确认关闭）、图标（✓/!/–）与形状；保留 focus-visible、skip link、aria-live、prefers-reduced-motion。

## 3. 布局与信息架构（5 个持久视图）

- **固定侧栏 252px**：品牌脉冲标记 + 5 个带编号/图标/副标题的导航（态势总览 / 事件时间线 / 配置版本 / 故障分析 / 只读回放）；底部采集链路卡（心跳、五源状态、事件/快照/故障计数、版本与端口）；“只读观察 · 无写入/恢复入口”安全声明；键盘提示 1–5 / P / R。
- **顶部上下文栏**：面包屑 + 当前视图说明；实时同步指示（脉冲点/暂停/回放冻结）、模式与规则 pill、采集器 pill、时钟、主题、暂停、刷新。
- **总览**：
  - 状态 Hero：由真实 overview 计算（未关闭故障 > 发布异常 > 已改未生效 > 业务目标异常 > 采集心跳异常 > 平稳），大标题 + 叙述性说明 + 快捷动作（查看故障/配置差异/历史回放）+ 更新时间。
  - 4 个 KPI：业务目标 2/2、配置一致性、未关闭故障（业务/发布/近1h新开）、采集链路（心跳/周期/缺口）。
  - 12 栏卡片：四路探测（业务目标/诊断/生效验证分角色；候选入口 refused 用中性预期样式）、配置双版本（磁盘 vs 运行 + 生效判据说明 + 最近发布）、采集健康（五源 pill + 心跳/PID/周期/过期阈值/计数）、系统脉搏（60 分钟 SVG 柱状图：事件/分钟 + 红点 nginx 错误 + 琥珀点新开故障）、故障态势（未关闭 + 最近已解决；重启未确认关闭标注）、最新动态 7 条。
- **事件时间线**：来源 chips（全部/探针/inotify/reconcile/audit/nginx.log/action/eBPF/state/port/journal/collector）+ 类型下拉 + 最新/升序 + 60/120/300 + 实时搜索（摘要/来源/payload）；120 行实时流；展开原始 payload；元信息与统计 chips。
- **配置版本**：左侧版本卡（角色/状态/哈希/mode/前版），右侧详情（操作身份 Audit、SHA/mode/uid/gid、语义 chips、统一 diff、截断说明）。
- **故障分析**：左侧列表（域、状态含“重启后未确认关闭”、top 候选 + 分数条 + 修订）；右侧详情（时间条 opened/detected/resolved + 检测延迟/候选数/首位/修订、boot_changed 未确认警告、缺失来源、证据修订选择 r1/r2、候选对比 pills、候选卡：分数环 + 强/待核实/证据不足 + 运行证据 + 证据理由行 + 反证 + 缺失证据、恢复动作时间线、下载 JSON、跳回放）。
- **只读回放**：故障与窗口选择（判定时刻/恢复时刻/至今）；控件（首条/上一条/播放暂停/下一条/末条 + 进度滑杆 + 位置）；当前焦点事件摘要与原始 payload；左侧 event 链 + 右侧冻结候选与动作；点击任意事件可跳转焦点；自动刷新冻结。
- **响应式**：≥1240px 侧栏+12栏；≤1240 卡片重排；≤1080 侧栏变顶部品牌+横向可滚动导航，KPI 2 列；≤860 单列/列表横向滑动；≤560 探针单列、顶栏精简。测试覆盖 1920/1440/1366/1024/768/390/320。

## 4. 功能模块新能力（真实可用，不是装饰）

1. **系统脉搏图**：从 /api/metrics?range=3600&step=60 生成完整 60 槽 SVG（不是只画有数据的桶），柱=事件/分，红点=nginx_errors，琥珀点=incidents_opened，带悬浮 title 与峰值/轴标签；实证 13,779 事件/60 分钟、峰值 239/分。
2. **证据修订历史**：利用 inc.revisions 动态渲染 r1/r2 按钮，可查看迟到/更完整证据触发的旧版候选；修复了 API 返回 selected revision 导致把 r1 误标“最新”的问题；显示“当前显示 rN / 最新 rM”与不覆盖旧版说明。
3. **重启后未确认关闭提示**：显式展示 resolved_by=boot_changed、resolution_confirmed=false 与原因；列表/总览同步用不同 badge 文本，不把“关闭”冒充“恢复确认”。
4. **回放真正可播放**：首/上/播/下/末 + 范围滑杆 + 850ms 自动步进 + 当前事件 payload 焦点；并修正旧回放只取 200 条的问题（改用 /api/events 游标分页，entry 事件 368 条完整回放，static 25 条）。
5. **时间线全文筛选/顺序切换/展开**：搜索 'static' 实测 30 条匹配；audit chip 10 条；升序首末 21:32:59→21:33:29；展开 payload 1 行 316 字符；类型筛选 config.changed 等。
6. **只读交互稳定性**：故障列表签名变化才重绘（2.6s 内 DOM 节点 identity 保持，可稳定点击）；时间线采用增量 prepend 新事件 + 悬停/展开/搜索时暂缓自动刷新，不打断阅读；展开/搜索提示自动刷新暂缓。
7. **JSON 证据下载**：故障详情按钮用 Blob 下载当前 revision 的完整 JSON（实测 inc-entry-1798028493228666.json），纯客户端、无写接口。
8. **主题持久化 + 快捷键**：1–5 切视图、P 暂停、R 刷新、T 主题、回放 space/←/→；暂停/回放/实时状态同步到顶栏指示与按钮文本。
9. **总览故障直达**：mini incident 按钮直接跳转并选中对应故障（pendingIncident），列表/历史/未确认状态一眼可见。
10. **API 小增强**：/api/overview 增加 version 字段（供界面显示与测试断言），后端其余契约不变；旧测试全过。

## 5. 验证与证据（真实 VM + Playwright Chromium）

- VM：v1.4.0；make test **78 OK**（root；WSL 76 pass + 2 skip）；make smoke **11/11**；services 6 active；/api/overview version=1.4.0 / rule v2。
- 测试 +6：tests/test_web_ui.py 5 项（视图/模块钩子、无外部资源/无内联脚本、DOM 安全、功能函数存在、主题/响应式/无障碍 CSS）+ test_web_security 的 overview version 断言；单测 72→**78**。
- 覆盖率重测：总体 44%（4,923 stmts / 2,736 missed；engine 92%、storage 85%、snapshots 87%、server 74%、overview 79%）；不因 UI 重写而下降；未用 exclude。
- 浏览器 QA（artifacts/quality/ui_qa_v1.4.txt）：控制台 0 error/0 warning；1920/1440/1366/1024/768/390/320 均无页面横向溢出；5 视图功能逐项检查；9 张新截图在 artifacts/screenshots/ui-v1.4-*.png 与 docs/images/ui-v1.4/。
- **本轮发现并修复的真实缺陷（都有复测）**：
  - ev-src 的 probe 源类名与 .probe 探针卡 CSS 冲突（131 个误匹配）→ 改 src-probe 前缀，probe 节点恢复 4；
  - 脉搏图桶时间戳换算多乘 1000 → 0 事件/0 柱；修复后 60 柱、真实 13,779 事件；
  - 查看旧 revision 时“最新”标记错误（API 将 incident.revision 返回为所选版）→ 用排序后的 inc.revisions 判最新；
  - 每 2 秒整页重绘导致故障列表/时间线点击被 detach → 故障列表签名稳定 + 时间线增量 prepend + 悬停/展开/搜索暂缓；复测 DOM 稳定、可点击；
  - 390px 下侧栏/导航 min-content 撑到 490px → min-width:0/max-width:100%；复测 390/320 全视图无横向溢出；
  - 规则 id 与 recent 时间列截断 → 加宽并允许 rule id 换行；
  - 总览卡片行高不等导致留白 → 卡片按行 stretch + 配置/脉搏/最近动态内部弹性对齐。

## 6. CI、Release 与交付

- v1.4 UI/服务端小改动提交：**de0c7cc**（feat(ui)）；push main 后 GitHub Actions **run 51347444846 — completed/success**（2026-12-23T13:45:57Z / CST 21:45:57）：Job “lint + 78 offline tests + integrity” 与 “eBPF bind object compiles” 全绿；新测试/前端合同测试/ruff/repo-check 在 CI 通过。
- 仓库：https://github.com/kakalalaww/LinuxTrace （private，含个人信息；公开/邀请老师由用户决定）；tag **v1.4.0** + GitHub Release（附最新脱敏导包 zip/tar.gz 与 27 页报告 PDF）。
- 最终导包 artifacts/exports/LinuxTrace_submission_<时间戳>.zip（含 v1.4 界面源码/新截图/UPGRADE5/QA 证据/27 页报告/R3 48 run/upgrade3/quality 等）；VM 192.168.41.159 运行中 v1.4.0（78 tests OK、smoke 11/11、六服务 active）；本地 UI 隧道 http://127.0.0.1:18765/ 保持可用，刷新浏览器即可看到新界面。
- 测试流程：本地 WSL → 同步 VM → VM root 78 OK/smoke → Playwright Chromium 真浏览器 QA（0 error、7 视口、五视图交互）→ 截图/QA 证据落盘 → CI 绿 → Release。

## 7. 未做/边界（不假装；注：v1.5.0 已把 Playwright E2E 接入 CI，见 UPGRADE6/TESTING；仍只 Chromium/无像素基线）

- 浏览器自动化（Playwright）本轮由开发侧脚本实测，暂未纳入 GitHub Actions（CI 仍跑离线单测/前端契约测试/lint；要跑真浏览器需装 Chromium）；新增 5 项 UI 合同测试只检查静态契约与安全性，不是像素级视觉回归。
- 搜索仅作用于“已加载的最近 N 条事件”（120/300 默认），不是全库全文检索；类型下拉为固定常用 kind 列表。
- 回放逐事件播放（850ms/步），未做时间轴速度倍率/剪切；焦点事件 payload 最长 210px 可滚动；wide 窗口上限 1600 条（防止浏览器一次渲染过多）。
- 没有多语言、打印样式、分页虚拟滚动（300 行直接渲染）；颜色为设计审美选择，未做外部用户可用性测试；最终审美仍需人眼确认（截图已提供）。
- 单页原生 JS 无框架/构建链（维持零外部依赖与 CSP 兼容）；样式 55KB、脚本 73KB，体积可接受但未做压缩/拆分。
- 仍需用户确认：仓库是否公开/邀请老师；正式课程模板/通知/截止；原计划书凭据。
