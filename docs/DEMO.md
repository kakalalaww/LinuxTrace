# 五分钟课堂演示与离线回放（DEMO）

> 演示用真实实验 VM（192.168.41.159）；若现场环境故障，切换到 artifacts/runs/ 的历史实测回放/记录。建议提前 `sudo make setup && make smoke` 并确认 Web 隧道已开。

## 0. 打开方式

- 浏览器：Windows/WSL 执行 `ssh -N -L 18765:127.0.0.1:18765 lh034@192.168.41.159`，打开 http://127.0.0.1:18765 。
- 终端：`cd /home/lh034/LinuxTrace && ./.venv/bin/linuxtrace status`。
- 投影前关闭无关终端与凭据；截图保留真实时间与服务名（真实界面在 artifacts/screenshots/）。

## 1. 五分钟脚本（建议）

0:00–0:30 **问题与健康基线**
- 页面总览：固定入口 /health ok、静态页 ok、后端直连 ok、候选 18081 未监听（正常）；磁盘/运行版本都是 config-0001，状态「基线配置运行中」；采集器存活、inotify/audit/nginx.log/journald/eBPF 源在线。
- 口头：Nginx active、nginx -t 成功、端口在听，都不能单独证明「新版生效」；我们分开看磁盘配置、重载动作、运行侧证据、业务结果。

0:30–2:00 **S02 → S03 同一磁盘版本在重载前后**
- 终端执行 `sudo ./.venv/bin/linuxtrace ...` 或直接用场景：`make scenario CASE=S02` 只改磁盘不重载 → 页面显示「已修改，未观察到生效（旧运行版本仍在服务）」：磁盘 config-0002（listen 18080→18081），运行版本仍 config-0001；入口仍 200；候选 18081 仍拒绝；无业务故障、无发布故障。快照差异页显示 listen diff 与 Audit 身份 auid=1000/euid=0。
- 然后重载（真实演示命令：`sudo ./.venv/bin/linuxtrace action check; sudo ./.venv/bin/linuxtrace action reload`）→ 旧入口失败、候选 18081 200 且正文匹配；故障详情：候选 #1 listen_port_changed 100/100 strong，五条证据：service_match +20、field_match +25、activation +20（重载后新 worker 代际）、independent_evidence +25（候选入口 200）、time_proximity +10；缺失 bpf/audit 视采集源；若 eBPF 开启可展示 bpf.bind success 18081 事件。
- 若用场景编排演示，`make scenario CASE=S03` 自动跑完并清理；截图/证据在 artifacts/runs/ 最新 S03 run。现场想停在故障态时用手工命令（先看 docs/PROGRESS 的真实手工流程）。

2:00–3:00 **S05 反例：发布失败 ≠ 业务中断**
- 运行 `make scenario CASE=S05`（或提前留好 artifacts 回放）。
- 页面/CLI incidents：业务域无 open；发布域 1 条 publish_failed，候选 bind_conflict 100（reload_requested 20 + bind_failed 50 + old_service_alive 30）。旧入口仍健康，旧 worker 代际未变；18081 被辅助进程占用（python），Nginx 改 18081 的 5 次 bind 均 ret=-98 EADDRINUSE（error.log + eBPF），最终 still could not bind；旧配置继续服务。
- 口头强调：nginx -t 通过、systemctl reload 返回 0 都不等于新版生效；发布失败单列，不误报业务中断；若占位在重试窗口内释放，Nginx 仍可能完成迁移（真实重试行为）。

3:00–4:00 **S09 反证：最近改动不是主因**
- 运行 `make scenario CASE=S09` 或看历史回放：先改注释→重载（新 worker 代际，业务仍健康），再停后端→入口 502/后端直连拒绝。
- 故障详情：候选 #1 backend_stopped 100（显式依赖+状态变化+直连/日志+时间）；#2 config_changed_unrelated 仅 30、证据不足、runtime=false、带反证「listen/upstream 未变，仅时间接近」。口头：时间近 ≠ 因果，最近改动被排除。

4:00–4:45 **恢复与复测**
- `./.venv/bin/linuxtrace incidents <S03 incident id>` 展示恢复动作：restore --dry-run → confirm（备份、候选 nginx -t、原子替换、重载、新 worker 代际验证）；恢复后探头连续 3 次 ok 才 resolved；配置哈希/mode 回到基线；S13 展示无效版本被候选校验拦截且原环境不变。
- 页面「配置版本与差异」：对比恢复后的 config 与基线；「只读回放」按原始时间回放故障窗口（候选冻结）。

4:45–5:00 **收尾与数字**
- 展示 `artifacts/runs.csv`：S01–S14 × 3 的通过/失败、assertions、alert_ms/recover_ms；说明 baseline 静默窗口不报故障、S02/S04/S05 不误报业务中断、S03/S06/S07/S09 首位符合预期、S14 单抖动不报、持续失败 1 条。
- 声明尚未验证/限制（若现场时间不够）：完整通知/模板未确认等。

## 2. 离线回放（现场故障兜底）

- `./.venv/bin/linuxtrace replay --input tests/fixtures/port-change-no-audit.jsonl`：真实 S03 事件去掉 audit 后回放，仍 top listen_port_changed 100 strong，missing_sources=[audit,bpf]，不显示操作者；对比 port-change-with-audit.jsonl 排序一致且 audit 不缺失。
- 页面「只读回放」选择历史故障：事件链按原始 ts 顺序，冻结候选/反证/缺失，不随自动刷新推进。
- 历史 run：artifacts/runs/<run_id>/events.jsonl 可再用 replay 输入（事件自带 payload），不依赖实时 VM。

## 3. 演示前检查

1. `make smoke` 11 项全 PASS；`make doctor` REQUIRED OK；五单元 active；18080/19090/18765 监听；18081 空闲。
2. Web 隧道工作；浏览器 viewport 1366×768 与 1920×1080 可读；关闭无关标签/终端/通知。
3. 演练一次 `make scenario CASE=S03` 确认当前代码；正式演示尽量用预录 artifacts 兜底。
