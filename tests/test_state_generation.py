"""Tests for service/worker generation identity and ports state helpers.

Generation ids are the evidence behind "activation: 新 worker 代际" and service
restart / port-move attribution, so they need direct coverage beyond the happy
path in test_parsers.
"""
from __future__ import annotations

import io
import unittest
from unittest import mock

from linuxtrace.collectors import state


def proc_stat(comm: str, ppid: int, start_ticks: int) -> str:
    fields = ["S", str(ppid)] + [str(i) for i in range(2, 20)]
    fields[19] = str(start_ticks)  # after[19] is starttime
    return "123 (" + comm + ") " + " ".join(fields) + "\n"


class GenerationTests(unittest.TestCase):
    def test_generation_of_nginx_and_backend_variants(self):
        self.assertEqual(state.generation_of({"service": "lt-nginx", "workers": [{"pid": 2101, "start_ticks": 1000}, {"pid": 2102, "start_ticks": 1001}]}), "workers:2101:1000,2102:1001")
        self.assertEqual(state.generation_of({"service": "lt-nginx", "workers": [], "main_pid": 2100, "main_start_ticks": 100}), "main:2100:100")
        self.assertEqual(state.generation_of({"service": "lt-nginx", "workers": [], "main_pid": 0, "main_start_ticks": None}), "down")
        self.assertEqual(state.generation_of({"service": "lt-backend", "active_state": "active", "main_pid": 3100, "main_start_ticks": 200}), "main:3100:200")
        self.assertEqual(state.generation_of({"service": "lt-backend", "active_state": "inactive", "main_pid": 3100, "main_start_ticks": 200}), "down:inactive")
        self.assertEqual(state.generation_of({"service": "lt-backend", "active_state": "active", "main_pid": 0, "main_start_ticks": None}), "down:active")

    def _nginx(self, workers):
        return {"service": "lt-nginx", "unit": "lt-nginx.service", "active_state": "active", "sub_state": "running", "main_pid": 2100,
                "main_start_ticks": 100, "workers": workers, "worker_count": len(workers), "fragment_path": "/etc/systemd/system/lt-nginx.service"}

    def test_state_payload_changed_fields_and_worker_added_removed(self):
        old = self._nginx([{"pid": 2101, "start_ticks": 1000}, {"pid": 2102, "start_ticks": 1001}])
        new = dict(old, active_state="inactive", sub_state="dead", main_pid=2100, workers=[])
        p = state.state_payload(new, old)
        self.assertTrue(p["generation_changed"])
        self.assertEqual(p["workers_removed"], old["workers"])
        self.assertEqual(p["workers_added"], [])
        self.assertEqual(p["changed_fields"], ["active_state", "sub_state", "workers"])
        self.assertEqual(p["previous_active_state"], "active")
        self.assertEqual(p["previous_main_pid"], 2100)
        self.assertEqual(p["previous_worker_count"], 2)
        self.assertFalse(p["initial"])
        self.assertEqual(p["previous_sub_state"], "running")

    def test_state_payload_main_pid_change_with_same_workers(self):
        old = self._nginx([{"pid": 2101, "start_ticks": 1000}])
        new = dict(old, main_pid=2200, main_start_ticks=500)
        p = state.state_payload(new, old)
        self.assertEqual(p["changed_fields"], ["main_pid"])
        self.assertFalse(p["generation_changed"])  # generation_of uses the worker list when workers exist; main pid alone is not the generation

    def test_state_payload_backend_generation_only(self):
        old = {"service": "lt-backend", "unit": "lt-backend.service", "active_state": "active", "sub_state": "running", "main_pid": 3100,
               "main_start_ticks": 200, "workers": [], "worker_count": 0}
        new = dict(old, main_start_ticks=300)
        p = state.state_payload(new, old)
        self.assertEqual(p["changed_fields"], ["generation"])
        self.assertTrue(p["generation_changed"])
        self.assertEqual(state.state_payload(dict(new), new)["changed_fields"], [])


class ProcAndSystemctlTests(unittest.TestCase):
    def test_proc_table_and_worker_pids_filter_children_and_sort(self):
        files = {
            "100": proc_stat("nginx", 1, 50),
            "101": proc_stat("nginx", 100, 51),
            "102": proc_stat("nginx", 100, 52),
            "103": proc_stat("python3", 1, 60),
            "bad": "ignored",
        }
        def fake_open(path, *a, **k):
            pid = path.rsplit("/", 2)[-2]
            return io.StringIO(files[pid])
        with mock.patch("linuxtrace.collectors.state.os.listdir", return_value=list(files)), mock.patch("builtins.open", side_effect=fake_open):
            table = state._proc_table()
        self.assertEqual(set(table), {100, 101, 102, 103})
        self.assertEqual(table[101]["ppid"], 100)
        self.assertEqual(table[101]["comm"], "nginx")
        self.assertEqual(table[101]["start_ticks"], 51)
        with mock.patch("linuxtrace.collectors.state.os.listdir", return_value=list(files)), mock.patch("builtins.open", side_effect=fake_open):
            workers = state.worker_pids_of(100)
        self.assertEqual([w["pid"] for w in workers], [101, 102])
        self.assertEqual(workers[0], {"pid": 101, "start_ticks": 51})
        self.assertEqual(state.worker_pids_of(0), [])
        with mock.patch("linuxtrace.collectors.state.os.listdir", side_effect=OSError("no proc")):
            self.assertEqual(state._proc_table(), {})

    def test_show_unit_parses_properties_and_survives_errors(self):
        out = mock.Mock(stdout="ActiveState=active\nSubState=running\nMainPID=100\nFragmentPath=/etc/systemd/system/lt-nginx.service\nweird line\n", returncode=0)
        with mock.patch("linuxtrace.collectors.state.subprocess.run", return_value=out):
            props = state._show_unit("lt-nginx.service")
        self.assertEqual(props["ActiveState"], "active")
        self.assertEqual(props["MainPID"], "100")
        self.assertEqual(props["FragmentPath"], "/etc/systemd/system/lt-nginx.service")
        self.assertNotIn("weird line", props)
        with mock.patch("linuxtrace.collectors.state.subprocess.run", side_effect=OSError("no systemctl")):
            self.assertEqual(state._show_unit("x"), {})
        with mock.patch("linuxtrace.collectors.state.subprocess.run", side_effect=TimeoutError("slow")):
            self.assertEqual(state._show_unit("x"), {})

    def test_collect_service_state_active_with_workers_and_unavailable(self):
        props = {"ActiveState": "active", "SubState": "running", "MainPID": "100", "FragmentPath": "/f"}
        table = {100: {"ppid": 1, "start_ticks": 50, "comm": "nginx"}, 101: {"ppid": 100, "start_ticks": 51, "comm": "nginx"}, 102: {"ppid": 100, "start_ticks": 52, "comm": "nginx"}}
        with mock.patch("linuxtrace.collectors.state._show_unit", return_value=props), mock.patch("linuxtrace.collectors.state._proc_table", return_value=table):
            st = state.collect_service_state("lt-nginx.service", "lt-nginx")
        self.assertTrue(st["available"]); self.assertEqual(st["active_state"], "active"); self.assertEqual(st["main_pid"], 100)
        self.assertEqual(st["main_start_ticks"], 50); self.assertEqual(st["worker_count"], 2)
        self.assertEqual([w["pid"] for w in st["workers"]], [101, 102])
        with mock.patch("linuxtrace.collectors.state._show_unit", return_value={}):
            st2 = state.collect_service_state("x", "svc")
        self.assertFalse(st2["available"]); self.assertEqual(st2["active_state"], "unknown"); self.assertEqual(st2["main_pid"], 0)
        self.assertEqual(st2["worker_count"], 0); self.assertIsNone(st2["main_start_ticks"])
        bad = {"ActiveState": "active", "SubState": "running", "MainPID": "not-a-pid"}
        with mock.patch("linuxtrace.collectors.state._show_unit", return_value=bad), mock.patch("linuxtrace.collectors.state.worker_pids_of", return_value=[]):
            st3 = state.collect_service_state("x", "svc")
        self.assertEqual(st3["main_pid"], 0); self.assertTrue(st3["available"]); self.assertIsNone(st3["main_start_ticks"])


class PortsHelperTests(unittest.TestCase):
    def test_flatten_ports_and_no_change_payload(self):
        portmap = {"19090": [{"pid": 3100, "comm": "python3"}], "18080": [{"pid": None, "comm": ""}, {"pid": 2100, "comm": "nginx"}]}
        flat = state.flatten_ports(portmap)
        self.assertEqual([(x["port"], x["pid"]) for x in flat], [(18080, None), (18080, 2100), (19090, 3100)])
        payload = state.ports_payload(portmap, portmap)
        self.assertFalse(payload["changed"]); self.assertEqual(payload["opened"], []); self.assertEqual(payload["closed"], []); self.assertFalse(payload["initial"])

    def test_parse_ss_edge_lines_duplicates_and_processless_listener(self):
        text = "\n".join([
            "garbage",
            "LISTEN 0 1 short",
            "LISTEN 0 1 127.0.0.1:9999 0.0.0.0:*",  # not watched
            "LISTEN 0 1 127.0.0.1:18081 0.0.0.0:*",  # no users -> pid None
            'LISTEN 0 1 127.0.0.1:18080 0.0.0.0:* users:(("nginx",pid=2100,fd=6),("nginx",pid=2100,fd=7))',
        ])
        parsed = state.parse_ss(text, [18080, 18081])
        self.assertEqual(parsed["18081"], [{"pid": None, "comm": ""}])
        self.assertEqual(parsed["18080"], [{"pid": 2100, "comm": "nginx"}])

    def test_collect_ports_runs_ss_and_falls_back_on_error(self):
        sample = "LISTEN 0 511 127.0.0.1:18080 0.0.0.0:* users:(('nginx',pid=2100,fd=6))\n".replace("'", '"')
        out = mock.Mock(stdout=sample, returncode=0)
        with mock.patch("linuxtrace.collectors.state.shutil.which", return_value="/usr/bin/ss"), mock.patch("linuxtrace.collectors.state.subprocess.run", return_value=out) as run:
            got = state.collect_ports([18080, 18081])
            self.assertEqual(got["18080"][0]["pid"], 2100); self.assertEqual(got["18081"], [])
            self.assertEqual(run.call_args.args[0], ["/usr/bin/ss", "-ltnpH"])
        with mock.patch("linuxtrace.collectors.state.subprocess.run", side_effect=OSError("no ss")):
            got2 = state.collect_ports([18080, 18081])
            self.assertEqual(got2, {"18080": [], "18081": []})


if __name__ == "__main__":
    unittest.main()
