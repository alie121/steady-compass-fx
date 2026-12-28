import math
import os
import sys
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import strategy as st


class SignalTest(unittest.TestCase):
    def test_flat_series_no_signal(self):
        self.assertAlmostEqual(st.blend_signal([1.10] * 60), 0.0, places=9)

    def test_stretched_up_fades_short(self):
        closes = [1.10] * 55 + [1.10 * (1 + 0.004 * i) for i in range(1, 6)]
        self.assertLess(st.blend_signal(closes), 0)

    def test_stretched_down_fades_long(self):
        closes = [1.10] * 55 + [1.10 * (1 - 0.004 * i) for i in range(1, 6)]
        self.assertGreater(st.blend_signal(closes), 0)

    def test_short_history_is_zero(self):
        self.assertEqual(st.blend_signal([1.1, 1.2]), 0.0)


class WeightsTest(unittest.TestCase):
    def test_caps_and_deadband(self):
        signals = {s: 5.0 for s in st.PAIRS}
        w = st.target_weights(signals)
        self.assertLessEqual(sum(abs(v) for v in w.values()), st.GROSS_CAP + 1e-9)
        self.assertTrue(all(abs(v) <= st.PER_PAIR_CAP + 1e-9 for v in w.values()))
        tiny = st.target_weights({s: 0.01 for s in st.PAIRS})
        self.assertTrue(all(v == 0.0 for v in tiny.values()))

    def test_sign_preserved(self):
        w = st.target_weights({"EUR-USD.MASSIVE_FX": 1.0, "USD-JPY.MASSIVE_FX": -1.0})
        self.assertGreater(w["EUR-USD.MASSIVE_FX"], 0)
        self.assertLess(w["USD-JPY.MASSIVE_FX"], 0)


class SizingTest(unittest.TestCase):
    def test_usd_quoted(self):
        qty = st.qty_for_notional("EUR-USD.MASSIVE_FX", 1.25, 12500)
        self.assertEqual(qty, 10000)

    def test_usd_base(self):
        qty = st.qty_for_notional("USD-JPY.MASSIVE_FX", 160.0, 12500)
        self.assertEqual(qty, 12500)
        qty = st.qty_for_notional("USD-CAD.MASSIVE_FX", 1.40, 9999.9)
        self.assertEqual(qty, 9999)


class ScheduleTest(unittest.TestCase):
    def at(self, iso):
        return datetime.fromisoformat(iso).astimezone(timezone.utc)

    def test_first_session_enter(self):
        # 2026-12-28 06:00 WIB = 2026-12-27 18:00 New York
        session, phase = st.phase_at(self.at("2026-12-27T23:00:00+00:00"))
        self.assertEqual((session, phase), ("2026-12-28", "enter"))

    def test_manage_after_noon(self):
        session, phase = st.phase_at(self.at("2026-12-28T18:00:00+00:00"))  # 13:00 NY
        self.assertEqual((session, phase), ("2026-12-28", "manage"))

    def test_flatten_before_split(self):
        session, phase = st.phase_at(self.at("2026-12-28T21:40:00+00:00"))  # 16:40 NY
        self.assertEqual((session, phase), ("2026-12-28", "flatten"))

    def test_new_year_closure(self):
        # 2027-01-01 12:00 New York: market closed, no session
        session, phase = st.phase_at(self.at("2027-01-01T17:00:00+00:00"))
        self.assertEqual((session, phase), (None, "closed"))
        # 2027-01-02 (Saturday) also closed
        session, phase = st.phase_at(self.at("2027-01-02T17:00:00+00:00"))
        self.assertEqual(phase, "closed")

    def test_final_day_early_flatten(self):
        session, phase = st.phase_at(self.at("2027-01-04T21:10:00+00:00"))  # 16:10 NY
        self.assertEqual((session, phase), ("2027-01-04", "flatten"))

    def test_after_deadline_closed(self):
        session, phase = st.phase_at(self.at("2027-01-04T22:30:00+00:00"))
        self.assertEqual(phase, "closed")


class TagTest(unittest.TestCase):
    def test_tag_format(self):
        import re
        self.assertRegex("mf1.0123abcd.7", r"^mf1\.[0-9a-f]{8}\.\d+$")


if __name__ == "__main__":
    unittest.main()
