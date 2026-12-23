# LinuxTrace 工作进度档案（PROGRESS）

> 真实记录，不补写历史。时间：Asia/Shanghai（UTC 同时标注，必要时）。工作目标与纪律见 [AGENTS.md](../AGENTS.md)。
>
> 状态标记：✅ 已完成/验证 ｜ 🟡 进行中/部分 ｜ ⛔ 未开始/受阻 ｜ ❌ 失败并保留原因
>
> 证据等级：**[已实现]** = 代码+离线测试；**[VM实测]** = 192.168.41.159 真实运行；**[离线]** = WSL/临时目录/fixture；**[待验证]**。

## 当前状态板（最近更新：2026-12-23 13:55 CST / 05:55 UTC）

| 里程碑 | 状态 | 说明 |
|---|---|---|
| 研判/方案 | ✅ | 2026-12-23 13:35–13:45 完成文件研判 + VM 只读体检；详见 ../LinuxTrace_综合研判报告.md |
| M0 仓库/上游/环境/独立服务 | 🟡 | 纪律/目录已建；VM 依赖已装（13:48 CST）；Nginx/后端/单元待部署 |
| M1 最小 CLI 演示 | ⛔ | 待实现 |
| M2 Audit/版本/日志/持久化 | ⛔ | 待实现 |
| M3 关联/故障生命周期/恢复保护 | ⛔ | 待实现 |
| M4 Web/CLI/证据导出 | ⛔ | 待实现 |
| M5 eBPF 增强与对照 | ⛔ | 环境能力已核实；源码/实验待做 |
| M6 复现/性能/文档/打包/报告 | ⛔ | 待做 |

## 记录（倒序或顺序追加；包含失败与修正）

### 2026-12-23 13:35–13:45 CST（05:35–05:45 UTC）— 研判与环境只读体检
- 阅读 PDF（2 页，25-26-1，须确认当前 24 级通知/模板）与计划书（748 行）；生成 ../LinuxTrace_综合研判报告.md。
- 只读登录 VM：Ubuntu 24.04.5 LTS；6.8.0-163-generic；x86_64；2 vCPU；7894 MiB；root 19G 余 11G；UTC；auditd/nginx/gcc/clang/pip/sqlite3 未装；BTF、sys_enter_bind、sys_exit_bind、CONFIG_AUDIT/BPF 能力在；apt 缓存 99 deb/174MB；无项目目录/用户/单元。
- 未改 VM，仅新增研判报告。

### 2026-12-23 13:46–13:48 CST（05:46–05:48 UTC）— 开发纪律与远程自动化
- 创建本仓库目录树、AGENTS.md、.gitignore；准备 Git 归档。
- WSL 生成专用 SSH key ~/.ssh/lt_ed25519 并加入 VM ~/.ssh/authorized_keys（仅本次自动化用）；口令仅保存于 WSL ~/.lt_vm_pass (600)，不入库。
- 写 WSL 管理脚本 ~/lt_vm_exec.py（非仓库内）：SSH 上传临时脚本并以 sudo -S bash 执行；不把口令写进命令/输出。

### 2026-12-23 13:48 CST（05:48 UTC）— M0：VM 依赖安装
- 命令：`wsl ... python3 /home/lh123456/lt_vm_exec.py --sudo /mnt/d/LinuxFinal/.dev/install_deps.sh`（退出码 0）。
- 结果：nginx 1.24.0、auditd 3.1.2(active)、python3-venv、python3-pip、gcc 13.3.0、clang 18.1.3、libbpf-dev 1.3.0、sqlite3 3.45.1 安装完成；发行版默认 nginx.service 已 disable --now；bpftool v7.4.0 既有；根盘 available 约 9.9G。
- 环境事实校准：auditctl -s 显示 enabled=1 failure=1（待复核 auditd 状态/规则配置）；当前监听仅 22/53。
- 下一步：deploy 脚本建用户/目录/单元/独立实验实例；随后核心包。

### 2026-12-23 13:55–14:12 CST（05:55–06:12 UTC）— M1 核心代码首版（离线）
- 新建核心包（stdlib-only）：config/timeutil/nginx_semantics/storage/snapshots/actions/restore/correlation.engine/replay/overview/cli；采集器（inotify/audit/nginx error log/journal/probes/state/ports/bpf_tail/collector）；只读 Web API+UI；lab backend/port_holder/nginx 配置渲染；部署脚本与 systemd 单元模板；测试。
- 编写 46 个离线单测：45 passed / 1 skipped（root 恢复被拦截测试在 WSL 非 root 跳过，留 VM 实测）；测试命令 `PYTHONPATH=src python3 -m unittest discover -s tests`。覆盖：配置拒未知字段/越权路径/重复端口；Nginx 语义抽取；快照基线/内容/权限/删除重建/symlink；S03/S04/S05/S06/S07/S08/S09/S14 合成事件；跨 boot/时间边界；Audit/日志/SS/探针解析；恢复保护（篡改对象、symlink、并发、删除、对象缺失、确认必需）；inotify 过滤。
- 状态：**[已实现] [离线通过]**；尚未上 VM 验证真实 Nginx/Audit/systemd 链路。下一步：同步到 VM 并跑 deploy/setup.sh → 真实链路冒烟。
