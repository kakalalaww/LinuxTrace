# LinuxTrace 开发约定（AGENTS）

本文件供在本仓库工作的开发者与编码代理参考。项目说明见 [README](README.md)，文档索引见 [docs/README.md](docs/README.md)。

## 范围

- 项目：LinuxTrace — Linux 配置变更追踪与可解释故障分析（Linux 管理与应用课程项目）。
- 实验环境：单台 Ubuntu 24.04 LTS VM（主机名 lh034），独立 Nginx 实例、Python 后端、只读 Web、可选 eBPF bind 追踪。
- 架构与数据模型见 docs/DESIGN.md；API 见 docs/API.md；运维见 docs/OPERATIONS.md；实验协议与结果见 docs/EXPERIMENTS.md。

## 数据与陈述

- 所有性能、覆盖率、通过率与分值结论必须能追溯到 artifacts/ 中的原始文件或已记录的 VM 命令。
- 区分四种状态：已实现并有自动化测试；已在真实 VM 验证；仅离线测试或回放；待验证。
- 不把计划值写成实测，不把离线回放写成现场性能，不把未运行的命令写成通过。
- 开发过程记录在 docs/development/PROGRESS.md；工作对应表见 docs/development/WORKLOAD.md。

## 工作流程

1. 先写最小实现，再补离线测试（tests/），通过后同步到 VM 做真实验证（需要时），保留 artifacts 证据，最后更新文档并提交。
2. 一个提交只处理一个主题：feat / fix / docs / test / chore / ci(scope): summary；完整规则遵守 CHANGELOG 与 CONTRIBUTING。
3. 每次修复缺陷都补一条回归测试；修改规则、权重、阈值或窗口语义时提升 analysis.rule_version，并重新记录相关验收。
4. 不直接修改 VM 上的代码而不落库；所有部署变更来自仓库。
5. 场景 run 写入 artifacts/runs/<run_id>/；场景按 setup → baseline → action → observe → assert → cleanup 执行，清理失败须停止后续并记录人工恢复步骤。

## 环境与安全

- VM：192.168.41.159（lh034），Ubuntu 24.04，2 vCPU / ~7.7 GiB / 19G root，系统时区 UTC，界面显示 Asia/Shanghai。
- 独立 Nginx：/usr/sbin/nginx -c /etc/linuxtrace-lab/nginx.conf -p /run/linuxtrace-lab/nginx/，systemd 单元 lt-nginx.service。不要使用发行版默认 nginx 服务或裸 nginx -s reload。
- 端口：入口 18080，候选/新入口 18081，后端 19090，Web 127.0.0.1:18765。
- 仅可改动本项目路径（/etc/linuxtrace*、/var/lib/linuxtrace*、/run/linuxtrace-lab、/var/log/linuxtrace-lab、/opt/linuxtrace、/home/lh034/LinuxTrace）、本项目 systemd 单元与审计规则 key linuxtrace_lab；不要操作系统 auditd、无关服务、防火墙或 SSH 配置。
- 凭据不得写入仓库、文档、日志、截图或导出包；提交前运行 scripts/check_repo.py 并检查敏感文件。原始计划书中的明文凭据不属于仓库，公开前须脱敏。
- 恢复仅通过 root CLI：先 --dry-run 再 --confirm；受保护路径白名单、备份、候选校验、原子替换与失败回滚必须保留。Web 保持只读且仅监听 127.0.0.1。
- 保留策略 prune 仅删除未被故障证据引用的旧 probe 结果；执行前备份。

## 验证

~~~bash
make check         # ruff + mypy + 语法 + 134 离线测试 + repo-check + R6 回放/证据契约/变质门禁
make coverage      # 行覆盖率阈值 50%
make e2e           # Chromium E2E（67 checks）
LT_E2E_BROWSER=firefox make e2e
~~~

- 真实验收需要 VM：sudo make setup && make doctor && make smoke；sudo make acceptance REPEAT=3 为当前正式验收（R6，48 runs，rule v3）。
- 浏览器 E2E 使用仓库内的 VM 快照 fixture；日常离线开发不需要 VM 或 root。
- CI 见 .github/workflows/ci.yml；tag v* 由 .github/workflows/release.yml 构建并发布 Release。
