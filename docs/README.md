# Documentation

**刘欢** · 学号 **121122024034** · 福建师范大学 · 2024 级网络空间安全一班

LinuxTrace 的文档入口。项目概览与快速开始见 [README](../README.md)。

## 使用

| 文档 | 内容 |
|---|---|
| [DEMO](DEMO.md) | 五分钟演示流程与离线回放 |
| [OPERATIONS](OPERATIONS.md) | 服务、备份、保留策略、恢复、重启与日常检查 |
| [API](API.md) | 只读 HTTP API 与安全约定 |

## 设计

| 文档 | 内容 |
|---|---|
| [DESIGN](DESIGN.md) | 数据模型、采集器、规则引擎、状态机、恢复保护 |
| [EXPERIMENTS](EXPERIMENTS.md) | 实验协议、实测结果、失败样本与统计口径 |
| [UPSTREAM](UPSTREAM.md) | 上游来源、复用边界与许可证 |

## 质量与维护

| 文档 | 内容 |
|---|---|
| [TESTING](TESTING.md) | 测试分层、CI 流程、验收与故障回放门禁 |
| [COVERAGE](COVERAGE.md) | 覆盖率数据、统计口径与低覆盖模块说明 |
| [TYPECHECK](TYPECHECK.md) | mypy 配置、历史与当前边界 |
| [CHANGELOG](../CHANGELOG.md) | 版本记录 |
| [RELEASING](RELEASING.md) | 版本、证据收集、tag 与 GitHub Release 流程 |
| [CONTRIBUTING](../CONTRIBUTING.md) | 开发环境、提交与 PR 约定 |
| [SECURITY](../SECURITY.md) | 漏洞报告与部署边界 |

## 开发记录

[development/](development/) 保留按时间顺序记录的开发日志，用于追溯决策与验证过程：

- [PROGRESS](development/PROGRESS.md) — 逐轮开发、实测与发布记录
- [WORKLOAD](development/WORKLOAD.md) — 功能与实现、测试、证据的对应表
- [UPGRADE2](development/UPGRADE2.md) … [UPGRADE10](development/UPGRADE10.md) — 各轮工程与界面迭代说明

这些记录是历史材料，其中的版本号、测试数与当前文档不一致时，以当前文档与代码为准。
