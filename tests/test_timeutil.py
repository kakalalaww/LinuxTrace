"""Unit tests for time/ID helpers used by every collector, engine, API and CLI."""
from __future__ import annotations

import unittest
from unittest import mock

from linuxtrace import timeutil


class TimeUtilTests(unittest.TestCase):
    def test_boot_id_reads_proc_and_tolerates_missing_file(self):
        self.assertTrue(len(timeutil.boot_id()) >= 8)
        with mock.patch("builtins.open", side_effect=OSError("no proc")):
            self.assertEqual(timeutil.boot_id(), "unknown-boot")

    def test_now_and_monotonic_are_positive_integer_microseconds(self):
        self.assertGreater(timeutil.now_us(), 0)
        self.assertIsInstance(timeutil.now_us(), int)
        self.assertGreater(timeutil.mono_ns(), 0)

    def test_iso_utc_and_parse_roundtrip(self):
        self.assertIsNone(timeutil.iso_utc(None))
        ts = 1_700_000_000_000_000  # 2023-11-14T22:13:20Z
        self.assertEqual(timeutil.iso_utc(ts), "2023-11-14T22:13:20.000Z")
        self.assertEqual(timeutil.parse_iso_utc("2023-11-14T22:13:20Z"), ts)
        self.assertEqual(timeutil.parse_iso_utc("2023-11-14T22:13:20.500+00:00"), ts + 500_000)
        self.assertEqual(timeutil.parse_iso_utc(" 2023-11-14T22:13:20 "), ts)
        self.assertEqual(timeutil.iso_utc(ts + 123_000), "2023-11-14T22:13:20.123Z")

    def test_local_time_uses_requested_zone_and_falls_back_to_utc(self):
        self.assertIsNone(timeutil.local_time(None))
        self.assertEqual(timeutil.local_time(0), "1970-01-01 08:00:00")
        self.assertEqual(timeutil.local_time(0, "UTC"), "1970-01-01 00:00:00")
        self.assertEqual(timeutil.local_time(0, "Not/AZone"), "1970-01-01 00:00:00")

    def test_stable_ids_and_hashes(self):
        a = timeutil.stable_event_id("boot-1", "probe", "probe:entry:1")
        self.assertEqual(a, timeutil.stable_event_id("boot-1", "probe", "probe:entry:1"))
        self.assertTrue(a.startswith("evt-") and len(a) == 24)
        self.assertNotEqual(a, timeutil.stable_event_id("boot-2", "probe", "probe:entry:1"))
        self.assertEqual(timeutil.sha256_text("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(timeutil.sha256_bytes(b"abc"), timeutil.sha256_text("abc"))
        self.assertEqual(len(timeutil.short_hash("value")), 10)
        self.assertEqual(len(timeutil.short_hash("value", 6)), 6)

    def test_rand_suffix_shape_and_json_helpers(self):
        s = timeutil.rand_suffix(12)
        self.assertEqual(len(s), 12)
        self.assertTrue(set(s) <= set("abcdefghjkmnpqrstuvwxyz23456789"))
        self.assertEqual(timeutil.json_dumps({"b": 1, "a": "中"}), '{"a":"中","b":1}')
        self.assertEqual(timeutil.json_loads('{"x":1}'), {"x": 1})
        self.assertEqual(timeutil.json_loads(None, {}), {})
        self.assertEqual(timeutil.json_loads("", default="d"), "d")
        self.assertEqual(timeutil.json_loads("{broken", default=7), 7)
        self.assertEqual(timeutil.json_loads("null", default=7), None)

    def test_parse_nginx_time(self):
        self.assertEqual(timeutil.parse_nginx_time("1970/01/01 00:00:00"), 0)
        self.assertEqual(timeutil.parse_nginx_time("2023/11/14 22:13:20"), 1_700_000_000_000_000)

    def test_uptime_clock_ticks_from_proc_and_edges(self):
        ok = timeutil.uptime_clock_ticks(__import__("os").getpid())
        self.assertIsNotNone(ok)
        self.assertTrue(isinstance(ok[0], int) and isinstance(ok[1], int))
        self.assertIsNone(timeutil.uptime_clock_ticks(999_999_999))
        with mock.patch("builtins.open", side_effect=OSError("gone")):
            self.assertIsNone(timeutil.uptime_clock_ticks(12345))
        with mock.patch("builtins.open", mock.mock_open(read_data="123 (weird name) X")):
            self.assertIsNone(timeutil.uptime_clock_ticks(12345))
        # comm containing spaces and parentheses: split only after the final ')'
        raw = "42 (nginx (worker)) S " + " ".join(str(i) for i in range(20)) + "\n"
        with mock.patch("builtins.open", mock.mock_open(read_data=raw)):
            ticks = timeutil.uptime_clock_ticks(42)
        self.assertIsNotNone(ticks)
        self.assertEqual(ticks[1], int(raw[raw.rindex(")") + 2:].split()[1]))
        self.assertEqual(ticks[0], int(raw[raw.rindex(")") + 2:].split()[19]))


if __name__ == "__main__":
    unittest.main()
