# 第七轮：把 P0/P1 变成可验证的工程资产（v1.6.0）

> 承接 v1.5.0 的路线图：mypy 从“核心 31 文件干净 + scenarios 104 项豁免”推进到**全包零豁免**；把 R3 的 48 份真实 VM 事件日志变成 **CI 里持续重放的验收回归门禁**；用 12 个新测试把覆盖率从 45% 抬到 **48%**；E2E 从 Chromium 扩到 **Chromium + Firefox 双浏览器并加无障碍/对比度审计**；新增 **tag 触发的 Release workflow**；同时修复 v1.5 发布后仍存在的高对比度/可访问性细节。仍未解决的两项硬 P0（真机 48-run 验收进 CI、scenarios.py 拆分）明确留在路线图，不冒充完成。

## 1. 本轮针对的残留问题

| 问题（v1.5 遗留） | 专家会怎么问 | v1.6 处理 |
|---|---|---|
| mypy 仍有 scenarios.py 104 项豁免 | “你说类型检查，怎么把最大文件排除了？” | **全部修复 104 项**：为 ScenarioContext 增加非 Optional 包装 (latest_snapshot/require_snapshot/require_incident)、返回类型、局部变量注解、restore 签名收紧、csv 变量重命名等；删除 [tool.mypy.overrides]；mypy 全包 31 文件 Success、零豁免 |
| R3 验收记录只是静态 artifacts，规则改动/回归不会被 CI 发现 | “48 个 run 是不是只给老师看的死数据？” | 新增 **scripts/verify_runs.py + CI Replay gate**：把 48 个 R3 run 的 events.jsonl（45 个 live 事件日志 + 3 个 S12 离线回放 fixture）喂回同一个规则引擎，两次重放断言确定性；从 actual.json 提取 33 个候选/分数/分类结论逐一比对；**48/48 复现，0 失败**；写入 artifacts/quality/replay_runs_r3.txt |
| 覆盖率 45%，CLI/replay 覆盖低 | “CLI 和回放引擎测了吗？” | 新增 tests/test_replay_engine.py（5：缺 audit 回放/顺序无关/完整 audit 不改排序/payload_json 解析/坏输入）、tests/test_cli_commands.py（7：status/events/incidents/replay/prune 预览与守卫/restore/action/坏配置）；测试 79→**91**；覆盖率 **45%→48%**（4,949 stmts / 2,584 missed）；cli 30%→68%，replay 0%→100%，engine 92%；gate 44→**47%** |
| E2E 仅 Chromium、缺无障碍/对比度验证 | “其他浏览器呢？WCAG 呢？” | scripts/ui_e2e.py 支持 LT_E2E_BROWSER（chromium/firefox/webkit）；CI 同时跑 **Chromium + Firefox**，均 **57/57** 通过（原 51 + 6 项 a11y/对比度检查）；加入 skip-link/h1/main/nav landmark、可访问名称、表单 label、9 类关键文本 WCAG AA 对比度计算；新增隐藏 h1 与 .sr-only；调深 muted/faint 色使 canvas/surface 均 ≥4.5:1（#5c6861 / #626e66） |
| 发布仍手工 API 上传 | “发版自动化呢？” | 新增 **.github/workflows/release.yml**：push tag v* 触发，校验 tag==package version → build wheel/sdist → 运行 scripts/export.sh 生成脱敏包 → 复制 PDF/DOCX → sha256sum → gh release create --generate-notes 上传全部资产；本轮 v1.6.0 首跑验证（见 §4） |
| 类型/回放/覆盖率没有写入 CI 与文档一致性 | “服务端 q 的测试、门禁阈值、badge 数字对得上吗？” | CI offline-checks 增 R3 replay gate；job 名 91 tests；README badge/Quality gates/CHANGELOG/COVERAGE/TESTING/TYPECHECK 同步；check_repo 增 release.yml 与 verify_runs.py；pyproject dev 增 pyyaml（workflow YAML 校验） |

## 2. 具体改动与验证

### 2.1 mypy 全包零豁免（P0 的“类型”部分完成）
- 初始审计 145 项；v1.5 修核心 41 项，scenarios 104 项豁免；v1.6 逐个类型化：
  - ScenarioContext：latest_snapshot() -> dict、require_snapshot(id) -> dict、require_incident(id) -> dict（缺失抛 ScenarioFailure，不改变成功路径行为）；wait_* 返回 dict；baseline_sha/baseline_worker_gen 显式 Optional；reset_info 声明。
  - cleanup_default 的 info dict、get_incident_detail 的 by dict、incs_detail 列表、CSV writer、backup_file 变量等注解；restore 签名允许 snapshot_id: str | None 并在入口抛结构化 RestoreError（更安全，不是放松检查）。
  - 删除 pyproject 中 scenarios 的 ignore_errors override；mypy 全包 **Success: no issues found in 31 source files**。
- 边界：仍非 strict（tests/scripts 不在 files；ignore_missing_imports=true；无 disallow_untyped_defs）；不宣称“fully typed”，只宣称“全包 mypy clean、零模块豁免”。

### 2.2 R3 记录回放门禁（让真实验收数据持续生效）
- scripts/verify_runs.py：读取 artifacts/runs/*/events.jsonl（真实 VM R3 事件）；S12 按场景定义使用 tests/fixtures/port-change-no-audit.jsonl（其 actual.json 的 replay_incident 来自该 fixture，不是 live log）；replay_events 两次，比较 summary JSON 完全一致；递归收集 actual.json observations 中所有带 candidate/score 的字典（33 对），要求重放候选包含相同 candidate+score+classification；输出逐 run PASS 与汇总。
- **实测：runs=48, events_replayed=2,538, recorded_candidate_pairs=33, cases_with_pairs={S03:3,S06:3,S07:3,S08:3,S09:6,S12:3,S14:3,S15:6,S16:3}, failures=0。**
- 接入 Makefile replay-check（含入 check）与 CI offline-checks；check_repo 保留 48 run/873 断言完整性；仍不替代现场采集/恢复（live VM acceptance 仍是 P0）。
- 效果：任何规则/引擎改动若破坏了 R3 已记录的候选/分数/分类，CI 会在无 VM 的离线环境立即失败。

### 2.3 覆盖率与测试
- 91 tests（WSL 89 pass + 2 skip；VM root 待最终确认 91 OK）：新增 12 个测试如 §1；test_replay_engine 覆盖 replay.py 100%；CLI 覆盖 68%（status/events/incidents 人类与 JSON 输出、过滤/缺参、replay、prune 预览及 root/参数守卫、restore not_found、action 非 root、坏配置）。
- coverage：**48%**（4,949 statements / 2,584 missed；engine 92%、storage 85%、snapshots 87%、server 74%、overview 79%、replay 100%、cli 68%、restore 32% 非 root、scenarios 0% live-only）；--fail-under=47 写入 Makefile+CI。没有 exclude 美化；JS/CSS 由 E2E 覆盖。

### 2.4 无障碍与跨浏览器 E2E
- 调色：--muted #66736b→#5c6861（canvas 5.03:1 / surface 5.73:1）；--faint #748078→#626e66（canvas 4.60:1 / surface 5.24:1）；保留 v1.4 视觉主色/深色主题；index 新增 sr-only h1 + .sr-only；所有链接/按钮/输入 accessible name 检查。
- E2E 新增 6 项：lang/h1/main、skip-link→#main、nav aria-label + theme aria-label、buttons/links 名称、inputs/selects label、关键文本对比度（.hint/.card-sub/... 18 类选择器 computed style 对比度；正面 0 违规）。
- **57 checks Chromium 0 fail（console 0/page 0/API 0）**；**57 checks Firefox 0 fail**；本地 Playwright Chromium 161 / Firefox 162；CI ui-e2e 同时安装并运行两种浏览器（需在 Actions 上首跑验证，见 §4）。
- 边界：DOM 级对比度只抽查当前浅色 overview 的关键文本类，不等价于 axe 全量/全主题 WCAG 审计；没有像素基线；webkit 未纳入 CI；色盲/屏幕阅读器人工测试未做。

### 2.5 Release workflow
- .github/workflows/release.yml：tag v* → 校验 tag==v+__version__ → build sdist/wheel → bash scripts/export.sh → cp 28 页 PDF/DOCX 到 dist（ASCII 名 LinuxTrace_report_draft.pdf/.docx）→ sha256sum → gh release create --generate-notes 上传 zip/tar/wheel/sdist/report/checksums。
- 需 tag 触发后在 Actions 验证；若 runner 缺 zip/rsync 已在 workflow apt 安装；export.sh 需 git（checkout 提供）。

## 3. VM 与本地结果

- 本地 WSL：91 tests OK（89+2 skip）；ruff clean；mypy 31 files Success；coverage 48% gate 47 通过；R3 replay 48/48 & 33/33；Chromium 57/57；Firefox 57/57。
- 真实 VM（2026-12-23 22:38 CST，同步并重启 web）：LinuxTrace **1.6.0**；make test（root）**91 OK**；smoke **11/11**；六服务 active；/api/overview version=1.6.0、rule v2、events 32,315、open 0、state baseline；/、app.js(79,730B)、style.css(55,517B) 200。R3 规则/场景未改，仍为最新规则实测记录。
- 报告：新增 10.8 并重建 **30 页 PDF**（恰在 ≤30 上限，套官方模板前需复核/精简）；README/CHANGELOG/COVERAGE/TESTING/TYPECHECK 同步。

## 4. CI / Release 实测记录（回填）

- **CI 首次提交（908b326）run 51358793898 失败**：offline-checks、bpf 均 success；ui-e2e 的 Chromium 步骤 57/57 通过，但 **Firefox 步骤 1 项失败**：`collector pill reports alive (seeded heartbeat)` — fixture 的 heartbeat 只在启动时 seed 一次（3s 过期阈值），CI 冷启动/加载超过 3s 后 dashboard 正确显示“心跳异常”。这是 E2E fixture 的**真实冷启动稳定性缺陷**，不是产品 bug。修复 commit **4a17952**：make_fixture 增 0.5s 周期心跳写线程（仅刷新 collector_heartbeat updated_us，真实 events/snapshots/incidents 不变），并在 finally 停止；本地 Chromium+Firefox 复测仍 57/57。
- **修复后 CI 全绿**：run **51359720753** — completed/success（commit 4a17952）：Job 158676499422 lint + mypy + 91 offline tests + R3 replay + integrity + packaging success；Job 158676499193 Playwright browser E2E — **Chromium + Firefox 两浏览器均在 GitHub Actions 实跑 57/57 通过**（含 a11y/对比度）success；Job 158676498568 bpf-object-build success。
- **Release workflow v1.6.0**：tag v1.6.0（指向最终 docs commit）自动触发 .github/workflows/release.yml：tag==package version → build wheel/sdist → export.sh → PDF/DOCX + SHA256SUMS → gh release create；发布页 https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.6.0 （资产为 LinuxTrace_submission_*.zip/.tar.gz、linuxtrace-1.6.0-*.whl/.tar.gz、report PDF/DOCX、SHA256SUMS.txt）。
- 本地导包仍为 artifacts/exports/LinuxTrace_submission_<时间戳>.zip（与 CI 自动生成包内容同源，同一 export.sh；最终答复给出具体时间戳）。
- 已知 Dependabot 动态 run 的 github_actions ecosystem 在本地网络拉镜像失败（v1.5 已记录，非项目 CI；pip ecosystem 成功），本轮不改写该事实；如继续失败可考虑只保留 pip 或等待重试。

## 5. 路线图更新（v1.6.0 后）

| 优先级 | 剩余项 | 状态 |
|---|---|---|
| P0 | live VM 验收自动进 CI | 仍未做：需自托管 Ubuntu 24.04 VM runner；本轮以 R3 replay gate 作为离线补偿，但不能证明真实采集/恢复链路 |
| P0 | scenarios.py 1.7k 行单文件拆分 | **类型已全包清零**，但模块仍是单文件；下一步 Protocol/按 S01-04、S05-08、S09-12、S13-16 拆模块并跑 R4 正式验收 |
| P1 | 覆盖率总体 48% | 提升 3 个点（replay 100/CLI 68）；restore/collector/journal/lab 仍低；下一批补 restore dry-run/collector 状态机/CLI action |
| P1 | E2E 深度 | Chromium+Firefox 57 检查 + DOM 对比度；仍缺 axe 全量、webkit、像素基线、性能预算、视觉回归 |
| P1 | 类型严格化 | 全包 clean 零豁免，但非 strict、tests/scripts 未纳入；下一步 strict + scripts/tests |
| P2 | 发布/分发 | Release workflow 已加入，待 tag 实跑；PyPI/Docker/SBOM/签名仍待 |
| P2 | 安全/搜索/前端 | CodeQL/OSV（private 计划限制待确认）、搜索 total/分页/虚拟列表、i18n/打印/axe 全量仍待 |
| 外部 | private 仓库含个人信息；正式模板/通知/截止；原计划书凭据 | 用户决定公开/邀请老师；模板/通知未知 |

## 6. v1.6.1 补丁：Firefox CI 暴露的时间线刷新竞态

- **CI 再次抓出真实竞态（run 51360424356，仅 docs commit bb65bf3 的 ui-e2e Firefox 步骤失败 1 项）**：Chromium 57/57 通过，Firefox 在 “expanded row pauses timeline auto-refresh” 失败——展开行后 meta 仍显示“每 2 秒自动拉取最新”。根因：fixture 无新事件，展开时恰有在途 silent load；其响应到达后 changed=false 分支调用 updateTimelineStats() 覆盖了“展开中暂缓”meta（若新事件存在还会重绘打断）。本地快速跑未撞上，CI Firefox 冷启动更慢使其必现——这正是跨浏览器 E2E 的价值。
- **修复（v1.6.1）**：loadEvents 中 !changed 时仅在未展开/未搜索时更新 meta；silent 在途响应在 expanded/search 激活时直接丢弃，不覆盖状态。Chromium/Firefox 复测各 57/57（本地实测版本 1.6.1）。
- **版本/发布**：1.6.0→1.6.1（__init__/pyproject/README/CHANGELOG）；tag **v1.6.1** 触发 Release workflow（tag 校验通过），发布页 https://github.com/kakalalaww/LinuxTrace/releases/tag/v1.6.1 ；v1.6.0 的 Release（run 51360466489 success，7 资产：wheel/sdist/zip/tar/PDF/DOCX/SHA256SUMS）保留为上一版。报告 30 页保持 v1.6.0 内容；补丁说明写入 CHANGELOG/UPGRADE7/PROGRESS。
