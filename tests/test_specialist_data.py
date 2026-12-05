"""Dependency-free tests of specialist Dasha source handling."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from engine import compute_chart as engine


class SpecialistDataTests(unittest.TestCase):
    def test_decoding_preserves_failed_systems_and_rows(self):
        raw = {
            "__status__": {"yogini": "not_available_in_this_pyjhora_build"},
            "yogini": {"status": "not_available_in_this_pyjhora_build"},
            "narayana": {"__error__": "missing"},
            "vimsottari": [None, [[99, 1], (2000,1,1,0), 1.0],
                           [[0, 1], (2001,1,1,0), 2.0]],
        }
        out = engine.build_dasha_decoded({}, None, 0, None, raw=raw)
        self.assertEqual(out["yogini"]["status"], "not_available_in_this_pyjhora_build")
        self.assertEqual(out["narayana"]["__error__"], "missing")
        data = out["vimsottari"]
        self.assertEqual(data["raw_row_count"], 3)
        self.assertEqual(data["rejected_rows"][0]["raw_index"], 0)
        self.assertEqual(data["rows"][0]["raw_chain"], [99, 1])
        self.assertEqual(data["rows"][0]["decoded"], "raw")
        self.assertEqual(data["rows"][1]["lords"], ["Sun", "Moon"])
        self.assertEqual(data["rows"][1]["raw_index"], 2)

    def test_non_integral_ids_not_coerced(self):
        self.assertEqual(engine._decode_dhasa_lord(1.5, "planet"), 1.5)
        self.assertIs(engine._decode_dhasa_lord(True, "planet"), True)

    def test_running_rejects_expired_or_future_rows(self):
        utils = SimpleNamespace(julian_day_number=lambda date, time: float(date[2]))
        def running(now, birth, place, dhasa_level_index):
            return [([0], (2000,1,1,0), (2000,1,2,0)),
                    ([1], (2000,1,2,0), (2000,1,3,0)),
                    ([2], (2000,1,3,0), (2000,1,4,0))]
        with patch.object(engine, "_import_dhasa", return_value=SimpleNamespace(get_running_dhasa_for_given_date=running)):
            out = engine.build_running_dashas({"utils":utils},None,0,None,2,systems=["vimsottari"])
        self.assertEqual(out["systems_attempted"], 1)
        self.assertEqual(out["vimsottari"]["status"], "partial")
        self.assertEqual(out["vimsottari"]["rows"][0]["deepest"], "Moon")
        self.assertEqual(len(out["vimsottari"]["rejected_rows"]), 2)

    def test_no_silent_signature_fallback(self):
        def running(now, birth, place):
            raise AssertionError("must not call a shallower API")
        with patch.object(engine,"_import_dhasa",return_value=SimpleNamespace(get_running_dhasa_for_given_date=running)):
            out=engine.build_running_dashas({},None,0,None,2,systems=["vimsottari"])
        self.assertEqual(out["vimsottari"]["status"], "unavailable")
        self.assertEqual(out["systems_computed"],0)


if __name__ == "__main__":
    unittest.main()
