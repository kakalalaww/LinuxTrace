# 参考资料与归档（REFERENCES）

> 作业要求：网页用 Google Chrome 保存为 .mhtml；非网页提供图片或扫描件(PDF)。本目录 references/mhtml/ 为真实 Chrome 内核（Playwright 控制 Chrome）通过 CDP Page.captureSnapshot 保存的 MHTML，标题/字节数可复核。所有归档时间：2026-12-23（Asia/Shanghai 约 14:45–14:48），来自实验环境外网访问。

## 1. 已归档网页（.mhtml）

| 编号 | 标题 / 用途 | URL | 归档文件 (references/mhtml/) | 字节 |
|---|---|---|---|---:|
| R01 | Controlling nginx — HUP 重载语义：先检查语法、尝试应用并打开监听；失败回滚旧配置继续工作；成功后新 worker、旧 worker 优雅退出 | https://nginx.org/en/docs/control.html | nginx-control.mhtml | 43,930 |
| R02 | Command-line parameters — nginx -t/-c/-p 校验/前缀语义（受控实例校验用） | https://nginx.org/en/docs/switches.html | nginx-switches.mhtml | 36,887 |
| R03 | inotify(7) — 文件事件边界：事件不携带触发进程/用户信息，需 Audit 关联；队列/重命名语义 | https://man7.org/linux/man-pages/man7/inotify.7.html | inotify-man7.mhtml | 77,927 |
| R04 | auditctl(8) — 审计规则、watch、key、权限 perm=wa | https://man7.org/linux/man-pages/man8/auditctl.8.html | auditctl-man8.mhtml | 68,573 |
| R05 | libbpf Overview — libbpf 生命周期、BPF 程序/对象、CO-RE 概念 | https://docs.kernel.org/bpf/libbpf/libbpf_overview.html | libbpf-overview.mhtml | 204,201 |
| R06 | BPF ring buffer — ringbuf 语义/保留提交/背压/丢失计数 | https://docs.kernel.org/bpf/ringbuf.html | bpf-ringbuf.mhtml | 201,309 |
| R07 | journalctl(1) — JSON 输出、--after-cursor、游标 | https://www.freedesktop.org/software/systemd/man/latest/journalctl.html | journalctl-man.mhtml | 107,435 |
| R08 | Ubuntu 24.04 (Noble Numbat) 发布页 — 选 Ubuntu 24.04 LTS 的官方下载/版本说明 | https://releases.ubuntu.com/24.04/ | ubuntu-24.04-releases.mhtml | 30,140 |

归档校验：文件头含 `From: <Saved by Blink>` 与 `Snapshot-Content-Location: <URL>`；由 Chrome CDP Page.captureSnapshot(format=mhtml) 生成，保存了页面资源快照。可用 Chrome/Edge 打开核验。

## 2. 非网页/本地资料

- 课程通知：`D:\LinuxFinal\25-26-1期末大作业(Linux).pdf`（2 页；往届参考，当前正式通知待确认）。
- 项目计划书：`D:\LinuxFinal\LinuxTrace_项目开发计划书.md`（748 行，内部施工参考）。
- 本机实测 tracefs 格式：/sys/kernel/tracing/events/syscalls/sys_{enter,exit}_bind/format（未单独存档；关键字段在 docs/DESIGN.md 第 10 节与 artifacts/bpf/ 记录）。
- 系统版权/许可证：/usr/share/doc/nginx/copyright、/usr/share/doc/auditd/copyright、/usr/share/doc/libbpf1/copyright 等（VM 本地）。
- 本仓库文档：docs/DESIGN.md（设计）、docs/EXPERIMENTS.md（场景/实测）、docs/UPSTREAM.md（来源/许可）、docs/PROGRESS.md（真实过程）等。

## 3. 计划书「优先查阅」但未在本报告直接引用的来源（阅读清单）

以下仅作为设计/方案调研参考，**最终报告不直接引用为论据**；若要在最终报告引用，需按作业要求先用 Chrome 存为 .mhtml/图片/扫描 PDF 后再列入正式参考：
- auditd 规则/日志格式参考 R04；journalctl R07；libbpf R05；ringbuf R06；nginx R01/R02；Ubuntu R08。
- Wazuh、osquery、etckeeper、watchdog、Cockpit、BCC 等（计划书 L417–425 阅读清单）未复制其代码；本实现未直接引用其文档为技术事实。若最终报告要写「开源借鉴」，请补存对应 .mhtml 后再引用。
- 计划书中带 utm_source=chatgpt.com 的两条链接已在正式归档中去掉跟踪参数（本表 URL 为官方原始地址）。

## 4. 引用规范（最终提交前）

1. 报告「参考资料」按 R01–R08 列出，附 .mhtml 文件路径；每页/每条与正文引用编号对应。
2. 网页必须在 Chrome 中保存为 .mhtml（本归档即 Chrome Blink 保存格式），不能用「改扩展名」的 HTML。
3. 非网页材料（PDF 通知等）保留原件/扫描件；外部图片/PDF 在引用时放 references/ 并写来源/访问日期。
4. 提交前清点 references/mhtml/ 与报告引用编号是否一一对应；不得把未归档资料列为参考。
