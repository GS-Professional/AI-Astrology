"""Step 4 verification: passage classification, edition provenance, anchor guards & semantic routes."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import references, source_policy  # noqa: E402


def _first_clean_anchor(chunk_text: str) -> str:
    fenced = False
    for raw in chunk_text.splitlines():
        s = raw.strip()
        if s.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if (fenced or not s or s.startswith(("#", ">"))
                or references.is_metadata_only_line(s)
                or re.match(r"^[*_ ]*(?:commentary|translator.s note|editor.s note)\b", s, re.I)
                or re.search(r"reconstructed from", s, re.I)
                or re.fullmatch(r"[\s|:-]+", s)):
            continue
        norm = source_policy.normalize(s)
        if len(norm) >= 24 and not source_policy.is_non_rule_anchor_text(norm):
            if len(norm) > 180:
                cut = norm.rfind(" ", 50, 180)
                norm = norm[:cut if cut > 0 else 175].strip()
            return norm
    raise AssertionError(f"No clean anchor found in:\n{chunk_text[:240]}")


class TestStep4CorpusAndSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        references.build_index(quiet=True)

    def test_immutable_corpus_snapshots_and_verified_rules_registry(self) -> None:
        meta = references.load_corpus_metadata()
        live = {row["code"]: row for row in references.source_manifest()}
        saved = {row["code"]: row for row in meta["books"]}
        self.assertEqual(set(live), set(saved))
        for code, row in live.items():
            self.assertEqual(row["sha256"], saved[code]["sha256"], code)
            self.assertTrue(row.get("author") and row.get("translator") and row.get("edition"), code)

        vr_doc = json.loads((ROOT / "instructions" / "verified_rules.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(vr_doc["rules"]), 35)
        for rule in vr_doc["rules"]:
            ref_id = rule["ref_id"]
            src = references.get_chunk(ref_id)
            ch = next(c for c in src["chunks"] if c["id"] == ref_id)
            self.assertEqual(ch["verification_status"], "verified_edition", ref_id)
            self.assertEqual(ch["content_sha256"], rule["content_sha256"], ref_id)
            self.assertNotEqual(rule["verbatim_anchor"], rule["rule_summary"], ref_id)
            self.assertTrue(rule["author"] and rule["translator"] and rule["edition"], ref_id)
            self.assertTrue(rule["reference_frame"] and rule["required_conditions"] and rule["exceptions"], ref_id)
            source_policy.verify_anchor(src, rule["verbatim_anchor"], phase=rule["phase"])
            for ex_ref in rule.get("exception_refs", ()):
                ex_src = references.get_chunk(ex_ref)
                self.assertTrue(ex_src["anchorable"], f"Exception ref {ex_ref} on {ref_id} must be anchorable")

    def test_every_curated_lead_is_anchorable_and_semantically_relevant(self) -> None:
        all_leads: set[str] = set()
        for topic in source_policy.TOPIC_ROUTES:
            for _, refs, _ in source_policy.study_route(topic, list(range(1, 13)), True):
                all_leads.update(refs)
        self.assertGreaterEqual(len(all_leads), 50)
        for ref_id in sorted(all_leads):
            src = references.get_chunk(ref_id)
            ch = next(c for c in src["chunks"] if c["id"] == ref_id)
            self.assertTrue(ch["anchorable"], f"{ref_id} ({ch['passage_class']}) must be anchorable")
            self.assertNotIn(ch["passage_class"], ("heading_only", "metadata_only", "unresolved_ocr", "reconstruction", "commentary"))
            anchor = _first_clean_anchor(ch["text"])
            # Unverified books (Saravali I/II, Bhrigu) surface only in the comparison
            # phase; verified books validate in the application phase.
            phase = "comparison" if ref_id.split(":", 1)[0] in ("BHR", "SAR1", "SAR2") else "application"
            source_policy.verify_anchor(src, anchor, phase=phase)

        # Semantic domain alignment checks (including JP2:L000254 property vs siblings distinction!)
        prop_refs = source_policy.TOPIC_ROUTES["property"].split()
        self.assertIn("JP2:L000271", prop_refs)
        self.assertNotIn("JP2:L000254", prop_refs)
        self.assertNotIn("JP2:L000256", prop_refs)  # 3rd house siblings must NOT be property route!
        prop_text = " ".join(references.get_chunk(r)["chunks"][0]["text"].lower() for r in prop_refs)
        self.assertTrue(any(w in prop_text for w in ("landed", "property", "houses", "conveyances")))

        sib_refs = source_policy.TOPIC_ROUTES["siblings"].split()
        self.assertIn("JP2:L000256", sib_refs)
        self.assertIn("BPHS1:L000823", sib_refs)

        career_refs = source_policy.TOPIC_ROUTES["career"].split()
        self.assertIn("PHALA:L000552", career_refs)
        self.assertNotIn("SAR2:L000621", career_refs)

        # Topic-aware legacy redirect check on JP2:L000254
        nav_254 = references.get_chunk("JP2:L000254", descend_navigation=True)["navigation"]
        self.assertIn("JP2:L000256", nav_254["eligible_children"])
        self.assertIn("JP2:L000271", nav_254["eligible_children"])
        self.assertEqual(nav_254["legacy_redirect"]["by_topic"]["property"], "JP2:L000271")
        self.assertEqual(nav_254["legacy_redirect"]["by_topic"]["siblings"], "JP2:L000256")

    def test_verify_anchor_rejects_metadata_headings_ocr_examples_and_paraphrases(self) -> None:
        # 1. Release blocker BPHS2:L000070 page-range header rejected & offers child BPHS2:L000073!
        s70 = references.get_chunk("BPHS2:L000070")
        with self.assertRaisesRegex(ValueError, "metadata_only.*BPHS2:L000073"):
            source_policy.verify_anchor(s70, "**Book Pages:** 491–545 | **PDF Pages:** 496–550 | **Shlokas:** 1–180")

        # 2. Page-range line embedded inside an otherwise valid rule chunk is ALSO rejected!
        s920 = references.get_chunk("BPHS1:L000920")
        with self.assertRaisesRegex(ValueError, "page numbers, navigation, or metadata"):
            source_policy.verify_anchor(s920, "**Book Pages:** 131–137 | **PDF Pages:** 159–165 | **Shlokas:** 1–39")

        # 3. Heading-only chapter stub rejected with eligible children listed
        s1050 = references.get_chunk("PHALA:L001050")
        with self.assertRaisesRegex(ValueError, "heading_only.*PHALA:L001052"):
            source_policy.verify_anchor(s1050, "Chapter 10: Effects Relating to the 7th House")

        # 4. Quarantined OCR passage SAR2:L000621 rejected!
        s621 = references.get_chunk("SAR2:L000621")
        self.assertEqual(s621["passage_class"], "unresolved_ocr")
        with self.assertRaisesRegex(ValueError, "unresolved_ocr"):
            source_policy.verify_anchor(s621, "One will win even the mightiest of his enemies")

        # 5. Illustrative worked example chart rejected as rule anchor
        sex = references.get_chunk("PHALA:L000563")
        with self.assertRaisesRegex(ValueError, "example"):
            source_policy.verify_anchor(sex, "Determining Profession from 10th Lord")

        # 6. Paraphrase not verbatim in PHALA:L000552 rejected!
        s552 = references.get_chunk("PHALA:L000552")
        with self.assertRaisesRegex(ValueError, "verbatim rule anchor"):
            source_policy.verify_anchor(s552, "Always check the career from whichever of Ascendant or Moon is stronger.")

        # 7. BHR blocked outside comparison phase, allowed inside comparison phase!
        sbhr = references.get_chunk("BHR:L000591")
        anch_bhr = _first_clean_anchor(sbhr["chunks"][0]["text"])
        with self.assertRaisesRegex(ValueError, "comparison"):
            source_policy.verify_anchor(sbhr, anch_bhr, phase="application")
        source_policy.verify_anchor(sbhr, anch_bhr, phase="comparison")

    def test_table_headers_preserved_and_multilingual_search_ranks_career_rule_top5(self) -> None:
        # Table header preservation on mid-table snippet slice
        s1033 = references.get_chunk("BPHS1:L001033")
        ch = s1033["chunks"][0]
        self.assertTrue(ch["table_headers"])
        header = ch["table_headers"][0]
        self.assertIn("Lord of House", header)
        snip = references.make_snippet(ch["text"], ["10th lord"], width=450, table_headers=ch["table_headers"])
        self.assertIn("Lord of House", snip)
        self.assertIn("10th Lord", snip)
        snip_mid_hdr = references.make_snippet(ch["text"], ["10th"], width=450, table_headers=ch["table_headers"])
        self.assertIn("Lord of House", snip_mid_hdr)

        # BQ01: "What career suits me best?" hits PHALA:L000552 in top 5!
        career_hits = references.search("What career suits me best?", limit=5, anchorable_only=True)
        hit_ids = [h["id"] for h in career_hits]
        self.assertIn("PHALA:L000552", hit_ids, f"Expected PHALA:L000552 in top 5, got {hit_ids}")

        # BQ06: Devanagari searches resolve directly to classical passages!
        deva_career = references.search("दशम भाव कर्म आजीविका", limit=5, anchorable_only=True)
        self.assertGreaterEqual(len(deva_career), 3)
        self.assertIn("PHALA:L000552", [h["id"] for h in deva_career])

        deva_marriage = references.search("सप्तम भाव विवाह कलत्र", limit=5, anchorable_only=True)
        self.assertGreaterEqual(len(deva_marriage), 3)
        self.assertTrue(
            {"PHALA:L001052", "BPHS1:L000920", "JP2:L000358"} & {h["id"] for h in deva_marriage},
            [h["id"] for h in deva_marriage],
        )

        # Structured book retrieval returns frame, conditions, exceptions & verbatim anchor
        rules = references.lookup_rules("career livelihood tenth house", topic="career", limit=4)
        self.assertEqual(rules[0]["verification_status"], "verified_edition")
        self.assertIn("PHALA:L000552", [r["ref_id"] for r in rules])

        # Strong classical claim gating: editorial_summary fails strong, verified_edition succeeds
        self.assertFalse(source_policy.passage_supports_strong_claim(references.get_chunk("SAR2:L001283")))
        self.assertFalse(source_policy.passage_supports_strong_claim(references.get_chunk("BHR:L000591")))
        self.assertFalse(source_policy.passage_supports_strong_claim(references.get_chunk("SAR2:L000621")))
        self.assertTrue(source_policy.passage_supports_strong_claim(references.get_chunk("PHALA:L000552")))
        self.assertTrue(source_policy.passage_supports_strong_claim(references.get_chunk("BPHS1:L001033")))

    def test_unverified_saravali_bhrigu_enforced_in_reading_policy(self) -> None:
        """Owner decision (UNVERIFIED) is enforced in code, not just file labels.

        Saravali I/II and the Bhrigu compilation stay retrievable but can never
        anchor a strong claim or a non-comparison-phase anchor.
        """
        # An attributed_unverified Saravali rule chunk must NOT support strong claims,
        # even though it is clean attributed_rule prose.
        sar1 = references.get_chunk("SAR1:L000001")
        ch1 = next(c for c in sar1["chunks"] if c["id"] == "SAR1:L000001")
        self.assertEqual(ch1["verification_status"], "attributed_unverified")
        self.assertFalse(source_policy.passage_supports_strong_claim(sar1),
                         "Unverified Saravali must never anchor a strong claim")

        # verify_anchor rejects a Saravali anchor in a decisive phase.
        anchor = _first_clean_anchor(ch1["text"])
        with self.assertRaisesRegex(ValueError, "unverified Saravali"):
            source_policy.verify_anchor(sar1, anchor, phase="application")
        # ...but permits it in the comparison phase.
        try:
            source_policy.verify_anchor(sar1, anchor, phase="comparison")
        except ValueError:
            self.fail("Saravali should be allowed in the comparison phase")

        # The Bhrigu compilation is likewise quarantined from decisive phases.
        bhr = references.get_chunk("BHR:L000591")
        with self.assertRaisesRegex(ValueError, "Bhrigu compilation"):
            source_policy.verify_anchor(bhr, "documented matching case", phase="application")

        # study_route surfaces Saravali only as a labelled unverified secondary lead,
        # never in the primary application/qualification authority routes.
        route = source_policy.study_route("career", list(range(1, 13)), True)
        app_lead = next(h for h, _, _ in route if "application" in h)
        app_refs = next(refs for h, refs, _ in route if "application" in h)
        self.assertFalse(any(r.startswith("SAR") for r in app_refs),
                         "Saravali must not appear in the decisive application route")
        unv_lead = next((refs for h, refs, _ in route if "Unverified secondary" in h), [])
        self.assertTrue(any(r.startswith("SAR") for r in unv_lead),
                        "Saravali must remain retrievable as a labelled unverified secondary lead")


if __name__ == "__main__":
    unittest.main()
