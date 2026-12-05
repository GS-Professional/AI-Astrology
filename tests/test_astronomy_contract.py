"""Isolated actual-call provenance and whole-sign geometry checks (no PyJHora/corpus)."""
import unittest
from engine.astronomy_contract import trace_calc_ut, summarize_core_trace, whole_sign_ascendant, whole_sign_ascendant_speed
import swisseph as swe


class ContractTests(unittest.TestCase):
    def test_trace_restores_and_reports_real_call(self):
        original = swe.calc_ut
        with trace_calc_ut(swe) as calls:
            actual = swe.calc_ut(2451545.0, swe.SUN, swe.FLG_MOSEPH | swe.FLG_SPEED)
        self.assertIs(swe.calc_ut, original)
        self.assertEqual(calls, [(2451545.0, swe.SUN, swe.FLG_MOSEPH | swe.FLG_SPEED, actual[1])])
        report = summarize_core_trace(swe, calls, 2451545.0, node_id=swe.TRUE_NODE)
        self.assertFalse(report["verified"])
        self.assertTrue(report["moshier_fallback"])

    def test_trace_full_and_mixed_flags(self):
        bodies = list(range(swe.SUN, swe.SATURN+1)) + [swe.TRUE_NODE]
        flags = swe.FLG_SWIEPH | swe.FLG_SIDEREAL
        rows = [(2451545.0, b, flags | (swe.FLG_SPEED if b==swe.MOON else 0), flags) for b in bodies]
        report = summarize_core_trace(swe, rows, 2451545.0, node_id=swe.TRUE_NODE)
        self.assertTrue(report["verified"])
        self.assertIsNone(report["requested_flags"])
        self.assertFalse(summarize_core_trace(swe, rows[:-1], 2451545.0, node_id=swe.TRUE_NODE)["verified"])
        self.assertFalse(summarize_core_trace(swe, rows, 2451546.0, node_id=swe.TRUE_NODE)["verified"])

    def test_trace_exception_restores(self):
        original = swe.calc_ut
        with self.assertRaises(RuntimeError):
            with trace_calc_ut(swe):
                raise RuntimeError("test")
        self.assertIs(swe.calc_ut, original)

    def test_polar_geometry_and_ut(self):
        swe.set_sid_mode(swe.SIDM_LAHIRI)
        for lat in (69.6492, -69.6492, 75, -75):
            jd=2451545.0
            self.assertAlmostEqual(whole_sign_ascendant(swe, jd+1/24, lat, 18.9553, 1), whole_sign_ascendant(swe, jd, lat, 18.9553, 0), places=7)
            speed = whole_sign_ascendant_speed(swe, jd, lat, 18.9553, 0)
            self.assertNotAlmostEqual(speed, 360.9856, places=2)
        with self.assertRaises(ValueError):
            whole_sign_ascendant(swe, 2451545, 90, 0, 0)


if __name__ == "__main__":
    unittest.main()
