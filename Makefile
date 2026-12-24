# LinuxTrace — 常用操作入口（在实验 VM 的仓库根目录执行；sudo make acceptance 等需 root）
SHELL := /bin/bash
ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
PY := $(ROOT)/.venv/bin/python
CLI := $(ROOT)/.venv/bin/linuxtrace
CONFIG ?= /etc/linuxtrace/config.json
RUFF ?= ruff
COVERAGE ?= coverage
MYPPY ?= mypy
REPEAT ?= 3
CASE ?= S03
LIMIT ?= 30
RETAIN_DAYS ?= 7
SCENARIO_ARGS ?=

.PHONY: help doctor setup test smoke scenario acceptance lab-up start lab-down bpf-build bpf-test profile-live benchmark report export status events incidents prune-dryrun reset lint typecheck syntax repo-check replay-check coverage e2e check ci

help:
	@echo 'LinuxTrace targets:'
	@echo '  sudo make setup                安装/重置实验环境（用户、目录、配置、audit 规则、systemd、eBPF 构建、启动）'
	@echo '  make doctor                    环境自检（必需/可选/权限/服务/端口/BTF）'
	@echo '  make test                      离线单元测试（不需要 root/真实服务）'
	@echo '  make lint | typecheck | syntax | repo-check | replay-check | coverage | check   开发质量门禁（ruff/mypy/语法/完整性/R3回放/覆盖率；需 dev 工具）'
	@echo '  make e2e                       Playwright 真浏览器 E2E（fixture DB，无需 VM/root；需 dev+chromium）'
	@echo '  make smoke                     服务/HTTP/API/CLI 冒烟检查'
	@echo '  make lab-up | start | lab-down 启动实验服务 / 启动追踪栈 / 停止（保留证据）'
	@echo '  sudo make scenario CASE=S03    运行单个真实场景（默认每 run 独立重置运行态）'
	@echo '  sudo make acceptance REPEAT=3  运行 S01–S16 × REPEAT 正式验收，写 artifacts/runs.csv'
	@echo '  make bpf-build | sudo make bpf-test 构建/实测 eBPF bind 采集对照'
	@echo '  make profile-live              当前 DB 上对比全量/回看窗口分析延迟与 RSS（scripts/profile_live.py）'
	@echo '  sudo make benchmark            采集开销/吞吐基准（见 docs/EXPERIMENTS.md）'
	@echo '  make prune-dryrun             预览清理超过 RETAIN_DAYS(默认7) 的旧 probe 事件（保护 incident 证据）'
	@echo '  make report                    从 artifacts 生成本地汇总报告（Markdown）'
	@echo '  make export                    生成脱敏交付/回放包到 artifacts/exports/'
	@echo '  make status | events | incidents   查看运行状态/事件/故障'

lint:
	$(RUFF) check $(ROOT)/src $(ROOT)/tests $(ROOT)/scripts

typecheck:
	$(MYPPY) $(ROOT)/src/linuxtrace

syntax:
	python3 -m compileall -q $(ROOT)/src/linuxtrace $(ROOT)/scripts && echo 'compileall OK'
	bash -n $(ROOT)/deploy/*.sh $(ROOT)/scripts/*.sh && echo 'bash -n OK'
	@if command -v node >/dev/null 2>&1; then node --check $(ROOT)/src/linuxtrace/web/static/app.js && echo 'node --check OK'; else echo 'SKIP node --check (node not installed)'; fi

repo-check:
	PYTHONPATH=$(ROOT)/src python3 $(ROOT)/scripts/check_repo.py

replay-check:
	PYTHONPATH=$(ROOT)/src python3 $(ROOT)/scripts/verify_runs.py

coverage:
	rm -f $(ROOT)/.coverage
	PYTHONPATH=$(ROOT)/src $(COVERAGE) run --source=linuxtrace -m unittest discover -s $(ROOT)/tests
	$(COVERAGE) report -m --fail-under=50

e2e:
	PYTHONPATH=$(ROOT)/src $(PY) $(ROOT)/scripts/ui_e2e.py

check: lint typecheck syntax test repo-check replay-check

ci: check

doctor:
	bash scripts/doctor.sh

setup:
	bash -c 'test "$$(id -u)" -eq 0 || { echo "请运行: sudo make setup"; exit 1; }; bash deploy/setup.sh'

test:
	PYTHONPATH=$(ROOT)/src python3 -W ignore::ResourceWarning -m unittest discover -s $(ROOT)/tests -v

smoke:
	CONFIG=$(CONFIG) bash scripts/smoke.sh

scenario:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) -m linuxtrace.lab.scenarios --case $(CASE) --repeat 1 $(SCENARIO_ARGS)

acceptance:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) -m linuxtrace.lab.scenarios --case ALL --repeat $(REPEAT) $(SCENARIO_ARGS)

lab-up:
	sudo bash deploy/lab_up.sh

start:
	sudo systemctl start lt-backend.service lt-nginx.service linuxtrace-bpf.service linuxtrace-collector.service linuxtrace-web.service
	@echo 'started (bpf is optional; status: make status)'

lab-down:
	sudo bash deploy/lab_down.sh

bpf-build:
	$(MAKE) -C $(ROOT)/bpf all

bpf-test:
	sudo env PYTHONPATH=$(ROOT)/src $(PY) scripts/bpf_test.py

prune-dryrun:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) -m linuxtrace --config $(CONFIG) prune --older-than-days $(RETAIN_DAYS) --dry-run

profile-live:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) scripts/profile_live.py

benchmark:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) scripts/benchmark.py

report:
	PYTHONPATH=$(ROOT)/src $(PY) scripts/report.py

export:
	bash scripts/export.sh

status:
	$(CLI) --config $(CONFIG) status

events:
	$(CLI) --config $(CONFIG) events --limit $(LIMIT)

incidents:
	$(CLI) --config $(CONFIG) incidents

reset:
	sudo env PYTHONPATH=$(ROOT)/src LINUXTRACE_CONFIG=$(CONFIG) $(PY) -c 'from linuxtrace.lab.scenarios import reset_operational_state; print(reset_operational_state())'
