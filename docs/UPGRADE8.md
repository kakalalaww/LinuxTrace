> 历史文档（v1.7 记录）：其中的 Command Palette、英文 eyebrow、工作区 chip、侧栏采集卡、顶部时钟、Hero kicker/光晕等已在 v1.8 反过度设计审查中整体移除；当前设计请以 [docs/UPGRADE9.md](UPGRADE9.md) 与代码为准。

# 第八轮：UI 全面重设计 —— 从“暖色编辑台”到“现代企业控制台”（v1.7.0）

> 用户反馈：当前设计“太次、太垃圾”，要求对全部 UI 布局、结构、构造、颜色配比、字体选择以及所有能直接看到的元素做全面详细研判和升级，要“大厂风高级风”，看起来舒服、用起来也舒服。本轮不涉及后端规则/采集逻辑，全部精力用于视觉与交互体系重构；此前的 v1.4“暖色编辑台×深林侧栏”被整体取代，而非小修小补。

## 1. 对 v1.6 旧设计的逐项复盘（为什么显得“次”）

| 维度 | 旧设计（v1.4–v1.6） | 问题诊断 |
|---|---|---|
| 风格定位 | 暖象牙纸面 + 深林绿侧栏 + 衬线中文标题 + 青色光晕 + 点阵纹理的“编辑台” | 风格化强但不像现代 SaaS/云厂商控制台；纸质感、仿古衬线、装饰性光晕与“Linux 运维工具”的专业、精确气质冲突，第一眼容易显得像课程展示页而非大厂产品 |
| 字体 | 标题用 Noto Serif/Songti/SimSun；正文系统无衬线；数字/标签用等宽；大量 8–9.5px 微型文字（旧 overview 78 处 <10px，timeline 626 处） | 中文衬线在 Windows 上笔画粗细与 Inter/等宽混排不协调；标题 serif + 正文 sans + 大量异形小字，层级靠“把字缩小”实现；8.5px 的 meta/时间戳在 1440p 真实屏幕上费眼 |
| 颜色配比 | 暖纸 #f2eee5、深林 #0c201c、青绿 #0b766c、蓝/琥珀/绯红/紫/绿同时出现；探针卡有整块绿/红渐变底；Hero 有青色辐射光斑；卡片带彩色左边条；状态 banner 又有整块语义底色 | 色相过多、饱和区域过大、装饰性渐变与语义色混用；视觉注意力被多处小色块/光斑/色条分散；信息（尤其状态）不够克制；暗色主题仍是绿调而非真正中性 |
| 字体层级 | hero 29px serif、页面 27px serif、卡 18px serif、正文 13px、meta 8.5–11px、eyebrow 全大写 9.5px 带 01/02 编号 | 标题与正文之间跨度大但卡片内部层级混乱；大量装饰性大写编号与说明文字抢占视线；重要数字没有形成稳定的“数据字体”规范 |
| 页面结构 | 252px 侧栏：品牌+编号导航+副标题+采集卡+只读声明+版本+快捷键；顶栏塞入 mode/rule/collector/live/clock/theme/pause/refresh 8 个元素；总览 Hero 文案把配置/采集重复两遍；卡片行高不齐（row1 381 vs 282、row2 233 vs 198 留白） | 视觉噪音大；顶栏拥挤；信息重复；“扫描路径”不清晰，不知道先看哪里；卡片留白不均显得拼凑 |
| 内容排布 | 6 张卡片各带编号 eyebrow（01 / SIGNALS…）；probe 卡使用渐变填充；incident/recent 列表仍像临时表格；KPI 无图标/状态语义较弱；hero 行动按钮 ghost 样式不突出 | 缺乏统一 spacing、hover、focus 层级；主操作（刷新）不突出；卡片标题“四路探测，各司其职”等文案偏口号化；数据密度与留白没有形成呼吸感 |
| 交互 | 快捷键 1–5/P/R/T；无全局搜索/跳转；主题切换图标不清；按钮文字 “暂停自动刷新/继续自动刷新” 占宽；列表选中态用彩色 box-shadow；缺少现代控制台的 Command Palette | 操作可发现性弱；高频操作没有统一入口；缺少“大厂工具”标志性的 Cmd/Ctrl K 快速跳转；按钮语义层级（primary/secondary/ghost）不清晰 |
| 响应式/可访问性 | 390px 可用但字号更显小；断点粗糙；暗色主题 token 混有旧绿色；对比度虽达标但靠后期压暗 | 小屏信息可读性差；缺乏统一的 token、spacing、组件规格；不同卡片像不同人拼出来的 |

**根因**：旧版是“风格先行”的装饰性设计，缺少一套可扩展的设计系统（type scale、spacing、color roles、surface elevation、component states）。因此小修小补只会继续显乱；本轮改为**系统先行**：先定 tokens/scale/原则，再按统一规则重建每个组件与页面。

## 2. 新设计方向：Modern Enterprise Console（大厂风）

**关键词：克制、精确、高对比、有限色相、中性基座、单一强调色、清晰层级、充足留白、细节一致。**

- 参考气质：现代开发者工具/可观测性控制台（Linear、Vercel、Stripe、Datadog 一类产品的共同规则：中性 canvas、白卡片、细描边、少阴影、紧凑但不拥挤、等宽数据、靛蓝/紫强调、Command Palette）。
- 原则：
  1. 80% 画面是中性色（灰白表面 + 深灰文字），约 5% 靛蓝强调，约 3% 语义色（绿/琥珀/红），其余留给留白。
  2. 语义色只出现在小面积：状态圆点、图标方块、pill、少量 alert banner；不再整卡铺渐变。
  3. 所有标题用无衬线 Inter（中文回退 PingFang/YaHei），数据/哈希/ID 用 JetBrains Mono；数字全部 tabular-nums。
  4. 统一 4/8 间距体系、统一圆角 14/10/8/7、统一 1px 描边 + 极轻阴影；hover/focus/active 三态一致。
  5. 可读性优先：非 SVG 正文/元数据基本 ≥10px（含侧栏）；关键正文 12.5–13px；主要数字 26–27px；页/卡片标题 24/15px。
  6. 一屏一焦点：Hero 给状态，KPI 给结论，卡片给证据；同屏只保留一个靛蓝主按钮。

## 3. 设计系统（v1.7 tokens）

### 3.1 字体（自托管、无外部请求）
- **Inter Variable**（latin, wght 100–900，48KB woff2）+ **JetBrains Mono Variable**（latin, wght 100–800，40KB woff2），来自 @fontsource-variable，SIL Open Font License 1.1，许可证随包放入 static/fonts/；CSS @font-face + HTML preload；纳入静态 allowlist、MIME font/woff2、package-data、wheel 断言、check_repo 二进制跳过。
- 中文回退栈：PingFang SC → Microsoft YaHei UI → Microsoft YaHei → Noto Sans CJK SC（CI 安装 fonts-noto-cjk）；英文/数字由 Inter/JetBrains Mono 呈现，消除了 serif 与等宽混排的割裂。
- 字号规范：Hero 26px/680（桌面 1440 实测）；页面 H2 24px/680；故障标题 20px/660；卡片标题 15px/620；正文 13px；事件摘要 12.5px；卡片副文案 11.5–12px；KPI 数值 26px tabular；标签/元数据 10–11.5px；仅极少数装饰（score “/100” 9px、状态点等）保持 <10px。
- 字距：大标题 -0.025~-0.03em；中文标题不使用负字距过大；元数据等宽字体 0；数字 tabular-nums。
- 实测字体加载：document.fonts.check('13px Inter') / ('10px "JetBrains Mono"') 均为 true。

### 3.2 颜色配比（Light / Dark 双主题）
| role | Light | Dark | 用途 |
|---|---|---|---|
| canvas | #f5f6f8 | #090b10 | 页面底色（冷中性灰） |
| surface | #ffffff | #11141b | 卡片/面板 |
| surface-2 / 3 | #f8f9fb / #f1f3f6 | #151922 / #1b202c | 次级块等 |
| ink / ink-2 | #0f172a / #344054 | #f4f6fa / #c6cedb | 主/次文字 |
| muted / faint | #5c687a / #667085 | #929caf / #748095 | 辅助文字/元数据（AA 对比度） |
| line / strong | #e6e9ef / #d4d9e2 | #1e2430 / #2d3545 | 1px 描边 |
| accent / hover | #4f46e5 / #4338ca | #818cf8 / #a5b4fc | 唯一主强调（靛蓝）与主按钮 |
| green | #12b76a / soft #ecfdf3 / ink #067647 | #3ccb7f / rgba / #6ee7b7 | 正常/恢复 |
| amber | #f79009 / #fffaeb / #b54708 | #fdb022 / rgba / #fec84b | 待核实/警告 |
| red | #f04438 / #fef3f2 / #b42318 | #f97066 / rgba / #fda29b | 故障/危险 |
| blue | #2e90fa / #eff8ff / #175cd3 | #53b1fd / rgba / #84caff | 发布/信息/静态快照 |
| violet | #7a5af8 / #f4f3ff / #5925dc | #a48fff / rgba / #c3b5fd | 动作/静态角色/规则轻标 |
| code | bg #0d1117 / ink #e6edf3 | #080a0f / #e6edf3 | payload/diff 等深色代码块（两主题统一） |
| sidebar | #0e121a→#0b0e14（固定） | 同左 | 始终近黑的品牌侧栏；indigo→violet 渐变仅用于 36px logo 方块 |
- 颜色比例：卡片 100% 白/深表面 + 细线；状态色只占小图标/pill/进度环；Hero 只有极淡靛蓝径向 tint（≤7.5% opacity）；图表只有一条 2px 靛蓝线 + 淡渐变填充；无整块红/绿/黄填充，无彩色左边条堆叠。
- 对比度：正文 ink 14:1+；muted #5c687a 对白 ≈5.9:1；faint #667085 对白 4.88:1（E2E 自动检查 18 类关键文本，0 违规）；暗色 muted/faint 对深表面均 ≥4.5:1。
- 阴影：xs 1px、sm 1px/3px、md 8px/20px、lg 24px/48px；常规卡片只用 xs；Hero 用 sm；Command Palette/Toast 用 lg。

### 3.3 布局与结构
- 侧栏 240px（旧 252px）：品牌 36px 渐变 mark + Inter 16.5px 字标 + 字距 .1em 的 Operations Console 小字；环境 chip（绿色状态点 + Lab environment + single-node·IP + LAB 标签）；分组标签“工作区 / Monitor”；5 个导航项（图标 16px + 13px 中文 + 故障未关闭数 badge）；底部 Telemetry 卡（采集器状态、五源 chips、事件/快照/故障/未关闭计数）；底部仅留 mode/rule 与 collector 两个小 pill、只读声明、版本/IP、快捷键。移除了 01–05 编号与副标题，减少噪音。
- 顶栏 63px：左面包屑（LinuxTrace / 当前视图）+ 单行说明；右侧：Command Palette 触发器（搜索图标 + “快速跳转…” + Ctrl K kbd）、实时同步指示、等宽时钟、主题图标、暂停 ghost、刷新 primary（唯一亮色按钮）。mode/rule/collector 不再挤占顶栏。
- 内容：padding 24–28px，max-width 1560px；12 栏 grid，gap 14px；overview 六卡全部 stretch 对齐：row1 probes=config 351px，row2 collector=pulse 300px，row3 incidents=recent 329px（旧版 381/282、233/198 不齐）。
- 模板/分区：总览 Hero → 4 KPI → 12 栏卡片；时间线标题+说明+工具条（搜索/类型/顺序/条数/导出）→ 来源 chips → meta → 列表；快照/故障左右 split（300px 列表 + 详情白卡）；回放工具条 → banner → controls → 焦点卡 → 左右双栏。
- 响应式：1260（卡片折行顺序不变）、1080（侧栏变顶部横条，仅品牌+横向导航；内容 padding 20）、860（单列、列表横向滑动、回放双栏改单栏、reason 折行）、600（KPI 2 列、probe 单列、隐藏命令按钮、更紧凑 padding）。390px 全五视图无横向溢出；1440/1920 无溢出。
- 层级：所有页面标题/卡片标题/标签严格三层；去掉 01/02 编号式 eyebrow；卡片标题改为实际内容名（业务与依赖探测 / 版本与生效状态 / 采集链路 / 系统活动 · 近 60 分钟 / 故障态势 / 最近动态）；页面标题（事件时间线/配置版本/故障分析/只读回放）保持中文功能名。

### 3.4 组件重做清单（外观）
- **Logo/品牌**：36px 圆角 10 的 indigo→violet 渐变方块 + 白色脉冲折线（SVG），轻微内高光与外阴影；favicon 同步更新。
- **KPI**：白卡 + 11.5px 标签 + 右侧微小状态点；数值 26px Inter 650，tabular；foot 11.5px；hover 提升 1 级阴影与描边。
- **Hero**：白卡；左上极淡靛蓝光晕；状态小圆点 + 全大写 “SYSTEM STATUS”；26px 标题（非 serif）+ 34px 方形状态图标；一行精简叙述（不再把配置/采集重复两遍）；右侧两个小按钮 + 等宽更新时间/规则。
- **Probe tiles**：由“彩色渐变底卡片”改为纯白 tile + 28px 圆角图标块（绿底勾/红底叹号/琥珀底叹号/中性灰横线）+ 标签 + 右侧结果 + 底部等宽延迟/时间；hover 变 surface-2；候选入口基线拒绝用中性灰而非红色。
- **配置卡**：两个浅灰版本块 + 箭头；状态 banner 淡绿/淡琥珀/淡红；“生效判据”降为 10.5px 说明；底部最近发布 + 查看差异；整体撑满行高。
- **采集卡**：18px “实时采集中”；五源小 pill；心跳/PID/周期/阈值等宽 meta；底部分隔线 facts 行；stretch 与脉搏卡同高。
- **系统活动图**：从 60 根柱状图重做为**区域+折线 SVG**：渐变面积（indigo 26%→0）、2px 靛蓝平滑折线、末端点、nginx 错误红点/新开故障琥珀点、三条极浅水平网格线、起点/现在/峰值轴标、每点透明 hover 命中区 + title；空窗口显示虚线空状态；同时显示事件/错误/新开/峰值四统计与图例。
- **故障/最近动态列表**：去掉每项小盒子边框，改为行式列表 + 底部 1px 分隔 + hover 行底色；badge 缩小且降饱和；行内 top 候选/分数/操作；空故障显示淡绿勾圆 + 一句话。
- **时间线**：工具栏白卡 + 圆角搜索框（focus 靛蓝描边 + 3px focus ring）、select 去除系统外观并加自定义 chevron；来源 chips 白底细边、激活为深墨底白字；事件行 96/84/1fr/20 网格，hover 淡灰底；展开 payload 为 11px 深色圆角代码块；当前回放事件用 2px 靛蓝左边线 + 淡靛蓝底。
- **快照/故障**：列表卡 10px 圆角，active 为靛蓝描边 + 3px 外环；详情白卡；incident badge 淡色；时间条三格浅灰；boot_changed 提示淡琥珀；候选卡 12px 圆角 + 极轻阴影，top 候选仅 2.5px 靛蓝左边线；分数环 52px、内圈 42px、tabular 数值；理由行 38/128/1fr/145 网格、规则名浅灰 pill、反证琥珀/缺失中性；恢复动作时间线细线 + 靛蓝小点。
- **回放**：白底 banner + 靛蓝小标签；控制条白卡；播放主按钮靛蓝实心；滑块 accent-color；焦点卡 + 深色 payload 代码块；两栏白卡列表。
- **Command Palette（全新）**：Ctrl/⌘K 或顶栏触发；深色毛玻璃遮罩 + 560px 白/深色对话框 14px 圆角 + lg 阴影；搜索输入（自动聚焦、aria-modal/dialog）；按“页面/故障/快照”分组结果；每项 26px 图标方块 + 标题 + 等宽副标题 + 类型标签；↑↓ 选择、Enter 打开、Esc/点遮罩关闭；hover/active 高亮；搜索结果可直达对应故障/快照 hash 深链。E2E 新增 4 项（搜索/聚焦/跳转/关闭）。
- **Footer/Toast**：页脚一条细分隔线 + 左右两组 10px 文本；Toast 墨色胶囊，暗色主题反转为浅色胶囊。
- **暗色主题**：从旧绿调改为纯中性 slate 深色（canvas #090b10、surface #11141b、line #1e2430、ink #f4f6fa、accent #818cf8），所有卡片/输入/代码块/阴影/焦点环全部重定；E2E 验证切换后 body rgb(9,11,16)、card rgb(17,20,27)。

### 3.5 交互与可读性
- 主按钮唯一（刷新，靛蓝实心）；暂停 ghost 文案缩为“暂停/继续/回放中”，减少顶栏宽度；侧栏可发现的 Ctrl K 提示；键位 1–5/P/R/T 保留；按钮 title 加键位提示。
- Hover：卡片/KPI 提边与轻阴影；列表行淡底；按钮/图标/输入 focus-visible 统一 3px 靛蓝 focus ring。
- 字号可读性审计（真实 VM，1440×1000，非 SVG）：overview 可见 <10px 文本 **78→12**（主要是侧栏 9.5px 计数与装饰点），timeline **626→1**，incidents **69→9**（仅 ID/reason 事件引用/“/100”等装饰）；正文 12.5–13px，主要元数据 10–11.5px。
- 文案精简：Hero 只保留一条完整句；卡片 eyebrow 去编号；标题从口号改为功能名；空状态/提示一致语气；只读安全提示移到侧栏底部，不抢主视线。
- 动效：仅 view 淡入 0.18s、hover 0.14s、breathe 2.4s、palette 0.16s；prefers-reduced-motion 全关。

## 4. 验证与证据（真实 VM + Playwright 双浏览器）

- VM 部署：v1.7.0；六服务 active；/api/overview version=1.7.0、rule v2；/、style.css 65.7KB、app.js 86.7KB、Inter/JetBrains Mono 字体均 200；Playwright Windows Chromium 真实 VM：console 0 error/warning。
- **E2E（Chromium + Firefox）**：新增 Command Palette 4 项 → **61 checks × 2 browsers 全通过**，console/page/API 0 error，a11y 0 违规；E2E 继续覆盖搜索/展开/导出/深链/修订/JSON/回放播放/主题/暂停/键盘/390px；新增 .woff2 字体进入静态 allowlist 与 wheel 断言（CI 构建检查）。
- 真实 VM 截图（Windows Playwright，含中文字体）：artifacts/screenshots/ui-v1.7-*.png：overview light/dark/1366×768/1920×1080/390 mobile、timeline、timeline-search（audit 10 条全库命中）、snapshots、incidents、replay、command-palette 共 12 张；docs/images/ui-v1.7/ 收录 10 张供 README 预览。
- 实测布局：1440×1000：sidebar 240、topbar 63、hero 1129×136、KPI 4×273×102、cards row 351/300/329 对齐；无横向溢出；页面高度 1436（比 v1.4 1479 更紧凑）；390px sw=390=vw，高度 2973。
- 字体/对比度：Inter & JetBrains Mono 均加载成功；a11y/对比度 0 违规。
- 离线门禁（最终）：**91 tests OK（89 pass + 2 root/bpf skip）**；coverage **48%（4,949 stmts / 2,584 missed；gate 47）**；ruff clean、mypy 31 files Success；R3 replay 48/48 & 33/33 候选对；contract test 更新为 1260/1080/860/600 断点并断言 @font-face/Inter/JetBrains 本地字体与靛蓝/画布 token。
- **CI（v1.7.0 提交 cc39f8a）**：run **51368421225** completed/success，三 job 全绿：offline-check（91 tests、coverage gate、mypy 零豁免、R3 replay、repo-check、wheel/sdist 含字体打包校验）、ui-e2e（GitHub Actions 上 Chromium + Firefox 各 **61/61**，新 UI/字体/palette/a11y 全过）、bpf-object-build。
- **Release（tag v1.7.0 → release.yml）**：run **51368978382** completed/success；https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.7.0 ，7 资产全部 uploaded：linuxtrace-1.7.0 wheel 262,767B、sdist 300,009B、report PDF 2,584,418B、DOCX 2,469,047B、submission zip 29,365,922B、tar.gz 29,034,126B、SHA256SUMS.txt；wheel 已含新字体与许可证。报告仍 30 页。
- 说明：报告草稿重排后仍为 **30 页**（新增 10.9 节概述 v1.7 现代企业控制台，完整设计系统以本文档 + README + CHANGELOG 为准）。

## 5. 仍可继续精进 / 边界

- 本轮是视觉体系重构，不是像素级人工评审的终点：截图已提供，仍需人眼在真实 Windows 字体下确认观感；未做自动像素 diff/视觉回归基线，未跑 axe 全量（仅 DOM 级 a11y+对比度审计），未覆盖 WebKit。
- Inter/JetBrains Mono 仅 Latin 子集（48/40KB）；中文使用系统字体（Windows 为 YaHei/PingFang；CI 依赖 fonts-noto-cjk）；若需完全统一中文观感，可再内嵌 Noto Sans SC 子集（体积较大，需权衡）。
- 未变：live-VM 验收不在 CI（P0，自托管 runner）；scenarios.py 1.7k 行未拆分（P0）；覆盖率 48%、类型非 strict、E2E 边界、PyPI/Docker/SBOM/CodeQL 等均见 UPGRADE7 §5/UPGRADE6 §5；仓库 private 含个人信息、课程模板/通知/截止、原计划书凭据等外部事项仍未变。
