# 第六轮：更深一层的工程研判与 v1.5.0 升级（真实浏览器 CI · 全库搜索 · 深链路由 · 打包/类型/社区健康）

> 背景：用户再次要求“全面详细研判，继续深度优化升级迭代”，并强调老师是 GitHub 社区知名专家。v1.4 解决了 UI 观感与主要交互，但按开源专家标准仍有硬伤：浏览器测试不在 CI、搜索只限已加载 120 条、无深链/导出、打包未验证、无类型检查门禁、覆盖率无门禁、社区健康文件缺失、scenarios.py 架构债与 mypy 145 项错误未量化。本轮逐项研判，能落地的落地，不能一次解决的写进路线图，不把 CI 绿等同于“完美”。

## 1. 研判：v1.4 之后还差什么（专家视角）

| 维度 | v1.4 现状 | 专家可能的质疑 | v1.5 处理 |
|---|---|---|---|
| 浏览器自动回归 | 只有开发侧 Playwright 手动脚本/截图，CI 不跑真浏览器 | “UI 合同测试只 string-match；真浏览器破了 CI 照样绿” | **新增 CI job ui-e2e：Playwright Chromium + 真实 VM DB fixture，51 项断言，全绿** |
| 全历史检索 | 时间线搜索只过滤已加载 120/300 条 | “用户搜历史 nginx/audit 事件搜不到” | **GET /api/events?q= 服务端全库搜索（payload/kind/source/service/source_id/event_id，字面 instr，最长 120），UI 320ms 防抖搜索，实测 audit 命中 10 条历史事件** |
| 可分享/可回退 | 刷新/后退都回总览；无深链 | “不能把某次故障/快照/回放链接发给别人；后退失效” | **hash 路由 #/overview, #/timeline, #/snapshots/{id}, #/incidents/{id}, #/replay/{id}; pushState/popstate；刷新/直达/后退实测** |
| 数据带走 | 只有故障 JSON，时间线结果不能导出 | “筛出来的事件只能看不能导出” | **时间线「导出 JSON」按钮：当前结果 + 过滤条件/条数/导出时间；E2E 实测下载 120 条** |
| 打包发布 | pyproject 但未 build；无 wheel/sdist 检查 | “仓库里能跑，用户 pip install 呢？static 进 wheel 了吗？” | **CI 构建 sdist+wheel，断言 wheel 含 index/app/style + console entry，安装后 linuxtrace --version；PEP 639 license** |
| 类型检查 | 无 mypy；未量化 | “全动态 dict，重构容易炸” | **首次 mypy 审计 145 项：修复核心 41 项；mypy 31 文件 Success；scenarios 104 项显式豁免并追踪（docs/TYPECHECK.md）** |
| 覆盖率门禁 | 报告 44%，无 CI 失败阈值 | “覆盖率掉了没人管” | **coverage report --fail-under=44 + Makefile 门禁；新增测试后实测 45%（4,931 statements / 2,725 missed）** |
| 社区健康 | 无 CoC/Issue/PR 模板/Dependabot | “贡献流程/行为准则/依赖更新呢？” | **CODE_OF_CONDUCT、bug/feature issue templates、PR template、dependabot（pip + github-actions）** |
| 用户可发现性 | 文档散落 | “怎么跑 E2E/类型检查/新增测试？” | **docs/TESTING.md（四层验证+CI 分工+限制）、docs/TYPECHECK.md、UPGRADE6** |
| 仍存架构债 | scenarios.py 1.7k 行；总覆盖率 45% | “核心还行，live harness 没类型/没离线覆盖；CI 仍不跑真 VM” | **不假装解决：写入 §5 路线图，拆 scenarios + 自托管 VM runner 为下阶段 P0** |

## 2. 产品/UI 新能力（v1.5.0，均在真实浏览器验证）

### 2.1 全库事件搜索（服务端 q）
- GET /api/events 增 q 参数：在 payload_json/kind/source/service/source_id/event_id 上做字面 substring（instr(lower(...), lower(?))），不把 %/_ 当通配符；可与 source/kind/from/to/limit/cursor/tail 组合（AND）；响应增加 q 字段；q >120 字符 → 422 invalid_parameter。
- 时间线输入框改为全库搜索（320ms 防抖，按 / 聚焦，Esc 清空）；移除前端的“已加载子集过滤”；结果仍遵守 120/300 上限与顺序切换；meta 显示“全库搜索 “x” · 匹配 N 条（最新匹配在前，上限 N 条）· 服务端 q”；搜索/展开/悬停时自动刷新暂缓。
- 防竞态：loadEvents 增加请求序号 eventsReqSeq；过期响应不覆盖新搜索（E2E 抓到的真实 bug，见 §4）。搜索期间不再走增量 prepend。
- 实测（fixture DB）：最新 120 条全是 probe，搜索 audit 返回 10 条 audit 历史事件（此前客户端搜索必然 0）；搜索 connection_refused 可匹配 probe payload；% 返回 0（非通配符）；q + source=probe + kind=probe.result 组合正确。

### 2.2 Hash 深链与后退/前进
- 路由：#/overview、#/timeline、#/snapshots/<snapshot_id>、#/incidents/<incident_id>、#/replay/<incident_id>。
- 导航/点选故障/快照/回放选择会 history.pushState；初始化/刷新/直达解析并加载对应视图与对象；popstate（浏览器后退）恢复上一路由；加载后用 replaceState 规范化无效/空 id。
- 实测：直达 #/snapshots/static-0003 显示快照差异；直达 #/incidents/<entry> 选中 entry 并显示 boot_changed 提示、r1/r2、5 条理由；直达 static incident 显示 static_content_changed + 1 个恢复动作；总览点 mini-incident → #/incidents/... → go_back() 回 #/overview 且 Hero 仍在。
- 回放深链初始焦点不再滚动页面（loadReplay 初始 setReplayIndex(0,false)），避免移动端误滚动/首屏丢失 banner。

### 2.3 时间线导出 JSON
- 新增「导出 JSON」：导出当前顺序与过滤条件（source/kind/q/order/limit）下的已加载事件，含 exported_at_us/iso、filters、count、events；客户端 Blob 下载，不新增任何写接口。
- E2E 实测下载 linuxtrace-events-<UTC>.json，count=120 且 events 长度 120。

### 2.4 其他
- 斜杠 / 快捷键：从任意视图跳到时间线并聚焦搜索框；Esc 清空并重新加载；原有 1–5/P/R/T/空格/方向键保留。
- 搜索输入法/中文、API 错误提示保持原样；静态 CSP/无外部资源不变；界面布局/配色沿用 v1.4（本轮不改审美主视觉，避免视觉回归）。
- /api/overview 的 version 字段已在 v1.4 引入；v1.5 升级为 1.5.0，侧栏/健康检查显示。

## 3. 测试与 CI 升级（本轮核心）

### 3.1 Playwright E2E 进入 GitHub Actions（ui-e2e job）
- 新增 scripts/ui_e2e.py：临时目录复制 artifacts/upgrade3/reboot_after.sqlite3（真实 VM reboot 后 DB：528 events/4 snapshots/2 incidents×2 revisions/20 evidence/1 action），用 configs/config.json 但仅替换 db_path/state_dir/exports_dir；只刷新 collector_heartbeat 时间戳与 cycle（让仪表盘显示存活），其他数据原样；标准只读 Handler 在随机 loopback 端口启动；无需 VM/root/网络。
- 51 项断言（2026-12-23 22:00 CST 本地 WSL Chromium 161）：overview 结构/版本/采集存活/卡片；timeline 120 行/服务端 audit 搜索 10 行/展开/导出下载；snapshot 深链；entry incident 深链/boot_changed 提示/5 理由/r1 不误标最新/r2/JSON 下载；static incident 深链/候选/恢复动作；push/back 路由；replay 深链 368 条/冻结/播放推进/暂停保持/next+1；主题/暂停/键盘/斜杠聚焦；390px 五视图无横向溢出且侧栏非 sticky；console 0/page error 0/API>=400 0。
- 产物：artifacts/ui-e2e/e2e-report.txt（51 passed/0 failed 入库）；8 张截图由 CI 上传 ui-e2e-screenshots artifact；本地无 CJK 字体截图不用于文档（CI 安装 fonts-noto-cjk）。
- CI 新 job：ubuntu-24.04 + Python 3.12 + pip playwright + playwright install --with-deps chromium + fonts-noto-cjk → PYTHONPATH=src python3 scripts/ui_e2e.py → 上传产物；timeout 20 分钟。
- E2E 抓到的真实 bug（已修复并复测）：① 请求竞态：用户在初始/自动刷新请求在途时输入搜索，旧的无过滤响应晚到覆盖搜索结果 → 增加 eventsReqSeq，过期响应直接 return；② 回放初始 setReplayIndex(0,true) 触发 scrollIntoView，可能滚离 banner/导致移动端 sidebar 被滚出视野 → 初始 false；③ E2E 自身等待条件误把“正在全库搜索…”当最终态 → 改为等待“匹配”且非“正在全库搜索”。这体现 E2E 不是摆设。

### 3.2 离线测试与覆盖率
- 新增 test_api_cli.test_event_search_full_history：q payload 命中、字面 %、无结果、listen_changed、q+source+kind AND、121 字符 422；单测 78→**79**。
- UI 合同测试增强（tests/test_web_ui.py 仍 5 项）：必须含 exportEvents、parseRoute/syncHash/applyRouteFromLocation/exportCurrentEvents、history.pushState/popstate、q.set('q')。
- 覆盖率重测（非 root WSL，coverage 7.18）：**45% 总体**（4,931 statements / 2,725 missed；v1.4 44%/4,923）；engine 92%、storage 85%、snapshots 87%、server 74%、overview 79%；新增 q 搜索分支与请求守卫；coverage gate --fail-under=44 写入 CI 和 Makefile；JS/CSS 由 E2E 覆盖，不混入 Python 数字。docs/COVERAGE.md 同步。

### 3.3 打包发布验证
- pyproject：PEP 639 license = "MIT" + license-files；dev extras 增 mypy/playwright/build；移除旧 License classifier 警告。
- CI offline-checks：python -m build --sdist --wheel --outdir dist → 断言 wheel 含 linuxtrace/web/static/{index.html,app.js,style.css} 与 entry_points → pip install --force-reinstall --no-deps dist/*.whl → linuxtrace --version；dist 与 coverage.xml 作为 artifacts 上传。本地实测 wheel linuxtrace-1.5.0：40 entries，3 个 static 文件齐全，console script 齐全。

### 3.4 类型检查（渐进门禁，详见 docs/TYPECHECK.md）
- 首次基线 145 错误/7 文件；修复非 scenarios 全部 41 项（server 20：_qint 重载/args、setattr verbose；restore 10：Optional 收窄/旧代可选；snapshots 7：dict 注解；cli 2；timeutil 1；storage 1）→ mypy 31 文件 Success。
- 唯一豁免 linuxtrace.lab.scenarios（104 项动态 ctx 错误）写入 [tool.mypy.overrides] 并在 TYPECHECK §Known gap 详述；CI 激活，Makefile 新增 typecheck 并纳入 check；不宣称 full strict typing。

### 3.5 社区健康
- CODE_OF_CONDUCT.md（Contributor Covenant 2.1 改编，GitHub 私密报告渠道）；
- .github/ISSUE_TEMPLATE/{bug_report,feature_request}.md；.github/PULL_REQUEST_TEMPLATE.md（含规则/验收影响、无秘密 checklist）；
- .github/dependabot.yml（pip + github-actions 每周，chore(deps)/chore(ci) 前缀）；
- README/check_repo/docs 关联；仓库 topics 可补充 playwright/ci-cd/e2e（后续配置）。

## 4. 本地验证结果（2026-12-23 22:00 CST）

- 离线：79 tests OK（WSL 77 pass + 2 skip）；ruff clean；mypy 31 files Success；coverage 45%（gate 44）；node --check OK；package build wheel/sdist OK（static 入 wheel）。
- E2E：本地 Playwright Chromium 161.0.8219.4，51/51 检查通过，console 0 error、page error 0、API>=400 0；报告 artifacts/ui-e2e/e2e-report.txt。
- VM：v1.5.0 同步并重启后验证（make test 79 OK、smoke 11/11、API version=1.5.0、六服务 active）；v1.5 规则/引擎/场景/验收未变，R3 48 runs/873 断言（a3f1500）仍是最新规则实测记录。
- GitHub CI：见 §6（推送后回填 run id/结论）。

## 5. 仍未解决 / 路线图（不假装够到顶配）

| 优先级 | 剩余问题 | 现状/影响 | 下一步 |
|---|---|---|---|
| P0 | live VM 验收不在 CI | CI 只能证明离线/E2E fixture；root/nginx/auditd/eBPF 真实验收仍需人工在 VM 跑 48 runs | 自托管 runner（专用 Ubuntu 24.04 VM）自动跑 make acceptance 并上传 artifacts；隔离网络/快照回滚；成本/安全审批 |
| P0 | scenarios.py 架构债 | 1.7k 行单文件；mypy 104 项被豁免；离线覆盖 0%；改场景回归成本高 | 先定义 ScenarioContext Protocol → 按 S01-04/S05-08/S09-12/S13-16 拆模块 + 类型检查 → 再跑 R4 正式验收 |
| P1 | 覆盖率总体 45% | 核心 85-92%，但 CLI/restore/collector/journal/lab 低；离“高覆盖率”仍有距离 | 增加 CLI 命令/restore dry-run/回放纯函数/collector gap-boot 单测；把 root 测试在 VM 上跑 coverage 记录；设合理 ramp gate |
| P1 | E2E 边界 | 只 Chromium；历史 fixture（pulse 为空是预期，不代表实时图表无数据——实时图表已在 VM v1.4 实测 60 柱）；无像素基线/axe 无障碍自动扫描；不做性能 | CI 跑 axe-core + 多浏览器（firefox/webkit）；截图 diff 仅作人工 review；用 Playwright trace 排查 flaky；定期从真实 VM 刷新 fixture |
| P1 | 类型检查非全量 | 渐进门禁，scenarios/tests/scripts 未覆盖；ignore_missing_imports；无 strict | 完成 scenarios 拆分后移除 override；逐步 strict；tests/scripts 纳入 mypy |
| P2 | 发布自动化/分发 | Release 资产目前手工 API 上传；未发 PyPI；无容器镜像/签名/SBOM | GitHub Release workflow（tag 触发 build+attestation）、可选 PyPI Trusted Publishing、Dockerfile（只读演示模式）与 SBOM/provenance |
| P2 | Web/安全深度 | loopback 只读无认证（设计如此）；无 SAST/DAST/依赖审计 CI；无分支保护签字 | CodeQL/OSV-Scanner workflow；SECURITY 已定义边界；明确威胁模型；对私有仓库评估 branch protection/2FA |
| P2 | 全库搜索/大数据 | q 结果上限当前 120/300；无结果总数/排序相关性；无分页加载更早；时间线无虚拟滚动 | 搜索返回 total 计数/分面；cursor「加载更早」；300+ 行虚拟列表；FTS5 可选 |
| P2 | 产品/前端 | 无 i18n、打印视图、无障碍完整审计（axe）、触屏手势、通知/AI 未接入（外部政策未知） | 先 axe/i18n；通知/AI 按课程允许范围另行设计，不虚构 |
| 外部 | 仓库 private 含姓名/学号/内网 IP；正式模板/通知/截止；原计划书凭据 | 由用户决定公开/邀请老师；公开前需脱敏；课程外部信息仍未知 | 用户确认后执行改 public、补 LICENSE 页脚/隐私说明、套模板并重新导出 |

**结论**：本轮把“开源专家最可能一眼质疑”的可验证性缺口补上真材实料——浏览器 E2E 进 CI、全库搜索、深链、导出、打包、类型门禁、覆盖率门禁、社区健康；同时把不能一次解决的 live-VM CI 与 scenarios 架构债明确排在 P0，而不是用“CI 全绿”掩盖。

## 6. CI、Release 与交付（实测记录）

- **CI 首次运行失败（真实记录，不抹掉）**：push 68cb7aa → run **51351988652** 在启动阶段失败、0 jobs；原因是我新增的 mypy step 名中未加引号的冒号（"mypy (gradual: all core modules...)"）让 workflow YAML 非法，Actions 直接拒绝。修复：1499372 给 step 名加引号/去冒号；并给 scripts/check_repo.py 增加 **workflow/dependabot YAML 解析检查**（pyyaml dev 依赖，CI 与本地 repo-check 执行，防止再次推送 0-job 的坏 workflow；本次修复后 repo-check 输出 "workflow/dependabot YAML parses (2 files, jobs checked)"）。
- **CI 修复后全绿**：run **51352404895** — completed/success（commit 1499372；https://github.com/kakalalaww/LinuxTrace/actions/runs/51352404895）：
  - Job **158651148301 lint + mypy + 79 offline tests + integrity + packaging — success**（ruff、mypy 31 files、compileall/bash/node、79 测试 + coverage gate 44%、repo-check、wheel/sdist 构建 + wheel 静态资源断言 + 安装 wheel/linuxtrace --version、上传 coverage.xml/dist）
  - Job **158651147619 Playwright browser E2E (fixture DB, five views) — success**（**首次真实在 GitHub Actions 上跑 Playwright Chromium**：安装 Chromium + fonts-noto-cjk，51/51 检查通过，上传 ui-e2e-screenshots 工件）
  - Job **158651148603 eBPF bind object compiles — success**
- **Release**：annotated tag **v1.5.0** + GitHub Release：https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.5.0 （附最新脱敏导包 zip/tar.gz 与 28 页报告 PDF）。
- **导包**：artifacts/exports/LinuxTrace_submission_<最新时间戳>.zip（含 v1.5 新源码、artifacts/ui-e2e/e2e-report.txt、UPGRADE6/TESTING/TYPECHECK、CODE_OF_CONDUCT/issue/PR 模板/Dependabot、**28 页报告**、R3 48 runs、upgrade3、quality、bench/perf 等）；README/CHANGELOG/WORKLOAD/COVERAGE/API 同步。
- 备注：Dependabot 自动动态 run 中 pip 更新 job 成功，github_actions 更新 job 在本网络环境拉取镜像失败（与项目 CI 无关，Actions 页可能出现红色动态检查；不伪造成功，后续可重试或视需要关闭该 ecosystem）。
