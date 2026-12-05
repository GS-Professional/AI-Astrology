import argparse
import unittest
from engine.compute_chart import technique_catalog, DASHA_CATALOG, _VARGAS_ALL
from engine.specialist_registry import add_options, flags, snapshot_routes


class SpecialistRegistryTests(unittest.TestCase):
    def test_registry_covers_catalog(self):
        rows=technique_catalog()
        ids={r["id"] for r in rows}
        self.assertEqual(len(ids),len(rows))
        self.assertTrue({"dasha."+r[0] for r in DASHA_CATALOG} <= ids)
        self.assertTrue({"varga.D"+str(f) for f in _VARGAS_ALL} <= ids)

    def request(self, argv, sections):
        parser=argparse.ArgumentParser()
        add_options(parser)
        return flags(parser.parse_args(argv),sections,technique_catalog())

    def test_selective_flags(self):
        out=self.request(["--varga-factors","10","9","9","--dasha-systems","yogini","vimsottari",
                          "--narayana-depth","4","--transit-no-events"],
                         ["vargas_all","dasha_decoded","narayana","transits"])
        self.assertIn("9,10",out)
        self.assertIn("vimsottari,yogini",out)
        self.assertIn("--transit-no-events",out)

    def test_invalid_or_irrelevant(self):
        for argv,sections in [
            (["--varga-factors","9"],["core"]),
            (["--varga-factors","999999"],["vargas_all"]),
            (["--dasha-systems","unknown"],["all_dashas"]),
            (["--narayana-depth","7"],["narayana"]),
            (["--transit-no-events"],["core"]),
        ]:
            with self.subTest(argv=argv),self.assertRaises(ValueError):
                self.request(argv,sections)

    def test_representation_states(self):
        entries=[r for r in technique_catalog() if r["id"] in ("dasha.yogini","dasha.vimsottari","varga.D9","varga.D10")]
        doc={"__computation__":{"requested_outputs":["all_dashas","dasha_decoded","vargas_all"],
                               "varga_factors":[9],"dasha_systems":["yogini"]},
             "all_dashas":{"yogini":[1]},"vargas_all":{"D9":{"__error__":"bad"}}}
        rows={r["id"]:r["routes"] for r in snapshot_routes(doc,entries)}
        self.assertEqual(rows["dasha.yogini"][0]["state"],"stored")
        self.assertEqual(rows["dasha.yogini"][1]["state"],"requested_but_missing")
        self.assertEqual(rows["dasha.vimsottari"][0]["state"],"not_requested")
        self.assertEqual(rows["varga.D9"][0]["state"],"error")
        self.assertEqual(rows["varga.D10"][0]["state"],"not_requested")


if __name__=="__main__":
    unittest.main()
