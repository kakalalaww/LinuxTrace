# LinuxTrace — 常用操作入口（在实验 VM 的仓库根目录执行；sudo make acceptance 等需 root）
SHELL := /bin/bash
ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
PY := $(ROOT)/.venv/bin/python
CLI := $(ROOT)/.venv/bin/linuxtrace
CONFIG ?= /etc/linuxtrace/config.json
REPEAT ?= 3
CASE ?= S03
LIMIT ?= 30
SCENARIO_ARGS ?=

.PHONY: help doctor setup test smoke scenario acceptance lab-up start lab-down bpf-build bpf-test profile-live benchmark report export status events incidents reset

help:
	@echo 'LinuxTrace targets:'
	@echo '  sudo make setup                安装/重置实验环境（用户、目录、配置、audit 规则、systemd、eBPF 构建、启动）'
	@echo '  make doctor                    环境自检（必需/可选/权限/服务/端口/BTF）'
	@echo '  make test                      离线单元测试（不需要 root/真实服务）'
	@echo '  make smoke                     服务/HTTP/API/CLI 冒烟检查'
	@echo '  make lab-up | start | lab-down 启动实验服务 / 启动追踪栈 / 停止（保留证据）'
	@echo '  sudo make scenario CASE=S03    运行单个真实场景（默认每 run 独立重置运行态）'
	@echo '  sudo make acceptance REPEAT=3  运行 S01–S14 × REPEAT 正式验收，写 artifacts/runs.csv'
	@echo '  make bpf-build | sudo make bpf-test 构建/实测 eBPF bind 采集对照'
	@echo '  make profile-live              当前 DB 上对比全量/回看窗口分析延迟与 RSS（scripts/profile_live.py）'
	@echo '  sudo make benchmark            采集开销/吞吐基准（见 docs/EXPERIMENTS.md）'
	@echo '  make report                    从 artifacts 生成本地汇总报告（Markdown）'
	@echo '  make export                    生成脱敏交付/回放包到 artifacts/exports/'
	@echo '  make status | events | incidents   查看运行状态/事件/故障'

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
