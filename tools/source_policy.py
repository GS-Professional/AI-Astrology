"""The approved reference corpus, curated rule routes, and passage-level anchor verification."""

from __future__ import annotations

import re
from typing import Any

from tools.references import (
    APPROVED_BOOKS,
    REFERENCE_ID,
    detect_ocr_damage,
    is_metadata_only_line,
)

VERSION = 5
PHASES = {
    "foundation": ("BPHS1",),
    "application": ("BPHS1", "JP2", "BJ", "PHALA"),
    "qualification": ("BPHS1", "JP1", "BJ", "BPHS2", "JP2", "PHALA"),
    "timing": ("BPHS2", "JP2", "PHALA"),
    "comparison": APPROVED_BOOKS,
}

# Owner decision (2026-12-03): Saravali Vol I/II and the Bhrigu (Dixit) compilation
# are UNVERIFIED. They remain *retrievable* as secondary research, but the reading
# code must enforce that they can never anchor a strong (decisive) claim and may
# only be cited in the comparison phase. Labelling the files alone leaves the
# SAR1/SAR2 topic routes and strong-claim gate open, so the policy below closes
# them at search-time gates, anchor verification and strong-claim evaluation.
UNVERIFIED_BOOKS = frozenset({"SAR1", "SAR2", "BHR"})

# Every single house ref resolves directly to an attributable rule passage (zero heading/metadata stubs).
HOUSE_REFS = (719, 803, 823, 844, 865, 889, 920, 951, 968, 988, 1002, 1017)
JP_HOUSES = (216, 230, 256, 271, 309, 349, 358, 372, 378, 388, 422, 422)

# Every topic route entry is verified for BOTH anchorability AND domain semantic relevance.
# Note: SAR2:L000621 (unresolved OCR, Mars in 6th) removed; JP2:L000254 replaced with JP2:L000271
# (4th bhava property/vehicles/education/mother) or JP2:L000256 (3rd bhava journeys/siblings) by topic.
TOPIC_ROUTES = {
    "nature": "PHALA:L000985 BJ:L001149 BJ:L001185 SAR1:L004515 SAR2:L002507",
    "marriage": "PHALA:L001052 PHALA:L001076 PHALA:L001086 BPHS1:L000920 BPHS1:L001370 JP2:L000358",
    "career": "PHALA:L000552 PHALA:L000583 PHALA:L000595 JP2:L000388 BJ:L000886 SAR2:L001283 SAR2:L001336 BPHS1:L001809",
    "business": "PHALA:L000552 PHALA:L000583 JP2:L000388 BJ:L000886 JP2:L000358 SAR2:L001283 BPHS1:L001809 BPHS1:L001839",
    "money": "BPHS1:L001839 BPHS1:L000803 BPHS1:L001002 JP2:L000230 JP2:L000422 PHALA:L001583 BJ:L000886",
    "children": "PHALA:L001163 BPHS1:L000865 JP2:L000309",
    "health": "BPHS1:L000889 BPHS1:L000674 JP2:L000349 JP1:L000701",
    "education": "BPHS1:L000844 BPHS1:L000865 JP2:L000271 PHALA:L001583",
    "property": "BPHS1:L000844 JP2:L000271 PHALA:L001583",
    "travel": "PHALA:L000595 BPHS1:L001017 BPHS1:L000968 JP2:L000256 JP2:L000378 JP2:L000422",
    "parents": "BPHS1:L000844 BPHS1:L000968 BPHS1:L000988 JP2:L000271 JP2:L000378",
    "siblings": "BPHS1:L000823 JP2:L000256 BPHS1:L001391",
    "compatibility": "BPHS1:L000920 PHALA:L001052 JP2:L000358 BPHS1:L001370 BJ:L001149",
    "spirituality": "PHALA:L002557 BPHS1:L001545 JP2:L000388 BJ:L001120 SAR1:L003563",
    "remedies": "BPHS2:L000857",
    "general": "PHALA:L001468 PHALA:L001583 BJ:L001284 SAR2:L000452",
    "timing": "BPHS2:L000073 BPHS2:L000195 PHALA:L001794 PHALA:L002375",
}


def _resolve_route_refs(refs: list[str]) -> list[str]:
    """Resolve legacy redirect keys to their current default chunk IDs.

    The BPHS Markdown files were re-anchored (2026-12-03 baseline fix), so some
    route references point at old chunk boundaries that are now redirect keys.
    get_chunk() requires a *direct* chunk ID, so every ref must be resolved to its
    default target here. This centralizes re-anchoring so route definitions never
    need to be hand-edited on every line shift.
    """
    from tools.references import load_corpus_metadata

    redir = (load_corpus_metadata().get("legacy_citation_redirects") or {})
    out = []
    for ref in refs:
        entry = redir.get(ref)
        if isinstance(entry, dict) and entry.get("default"):
            out.append(entry["default"])
        else:
            out.append(ref)
    return out


def study_route(topic: str, houses: list[int], timing: bool) -> list[tuple[str, list[str], str]]:
    """Return ordered, anchorable classical rule leads with stable local IDs and purpose.

    Saravali I/II and the Bhrigu compilation are surfaced in a separate, explicitly
    labelled *unverified secondary research* lead. They stay retrievable but are
    never part of the decisive-authority application/qualification/timing routes,
    which enforces the owner's UNVERIFIED decision in the reading code itself.
    """
    route_str = TOPIC_ROUTES.get(topic, TOPIC_ROUTES["general"])
    route_refs = list(dict.fromkeys(route_str.split()))
    # Partition topic-route refs into decisive-authority vs unverified-secondary.
    verified_route = [r for r in route_refs if r.split(":", 1)[0] not in UNVERIFIED_BOOKS]
    unverified_route = [r for r in route_refs if r.split(":", 1)[0] in UNVERIFIED_BOOKS]
    lead = []
    lead.append(("Foundation — BPHS I", [
        "BPHS1:L000693", "BPHS1:L000710", "BPHS1:L001033",
        *(f"BPHS1:L{HOUSE_REFS[house - 1]:06d}" for house in houses if 1 <= house <= 12),
    ], "Establish the houses, ruler and baseline judgment before deriving an outcome."))
    lead.append(("Question-specific application — Jataka Parijata II, Phaladeepika or Brihat Jataka", [
        *(f"JP2:L{JP_HOUSES[house - 1]:06d}" for house in houses if 1 <= house <= 12),
        *verified_route,
    ], "Choose the exact house, occupation, relationship or other rule. Compare matching chart frames."))
    lead.append(("Qualification — BPHS I, Jataka Parijata I, Phaladeepika, Brihat Jataka", [
        "BPHS1:L000511", "BPHS1:L000532", "BPHS1:L000553", "BPHS1:L001246",
        "BPHS1:L001285", "BPHS1:L001981",
        "JP1:L000343", "JP1:L000354", "JP1:L000701",
        "PHALA:L000230", "PHALA:L000343", "PHALA:L000915", "PHALA:L001468",
    ], "Check divisions, combustion, strength, aspects, prerequisites and cancellation where they matter."))
    if timing:
        lead.append(("Timing — BPHS II, then Jataka Parijata II or Phaladeepika", [
            "BPHS2:L000073", "BPHS2:L000195", "BPHS2:L000215", "BPHS2:L000247", "BPHS2:L000256", "BPHS2:L000275",
            "JP2:L000555", "JP2:L000610", "JP2:L000130",
            "PHALA:L001630", "PHALA:L001757", "PHALA:L001794", "PHALA:L002375",
        ], "Confirm the approved period system (Vimshottari or BPHS Rasi/Narayana) and applicable trigger; keep clocks separate."))
    lead.append(("Unverified secondary research — Saravali I/II (labelled; never decisive)",
                 unverified_route,
                 "Retrieved for cross-reference only. Saravali is an unverified resource and "
                 "cannot anchor a strong claim or a decisive conclusion; use a verified edition instead."))
    lead.append(("Optional tradition-specific comparison — Bhrigu compilation", ["BHR:L000591"],
                 "Use only a documented matching case as a labelled comparison."))
    # Resolve any legacy redirect keys to direct chunk IDs before returning.
    return [(heading, list(dict.fromkeys(_resolve_route_refs(refs))), purpose)
            for heading, refs, purpose in lead if refs]


def book_for(ref: str) -> str:
    if not isinstance(ref, str) or not REFERENCE_ID.fullmatch(ref):
        raise ValueError(f"Use an exact local reference ID, got {ref!r}.")
    book = ref.split(":", 1)[0]
    if book not in APPROVED_BOOKS:
        raise ValueError(f"{ref} is outside the approved Vedic books for readings.")
    return book


def normalize(value: str) -> str:
    return " ".join(value.split())


def is_non_rule_anchor_text(excerpt: str) -> bool:
    """Reject page ranges, PDF headers, shloka count lines, and bare table borders as anchors."""
    norm = normalize(excerpt)
    if is_metadata_only_line(norm):
        return True
    # Catch substring slices of page-range headers like "Book Pages: 491–545 | PDF Pages: 496–550"
    if re.search(r"\b(?:Book Pages?|PDF Pages?)\b", norm, re.I):
        # Reject unless substantive rule prose beyond page/shloka citations is present
        stripped = re.sub(
            r"[*_ ()|–—/:.,;-]|\b(?:Book|PDF|Pages?|Shlokas?|Slokas?|Verses?|Chapters?|Total)\b|\d+",
            "", norm, flags=re.I,
        )
        if len(stripped) < 25:
            return True
    # Reject Markdown table separator strings like "| :--- | :--- | :--- |"
    if re.fullmatch(r"[\s|:-]+", norm):
        return True
    return False


def passage_supports_strong_claim(source: dict[str, Any]) -> bool:
    """Return True when `source` is verified or clean attributed rule prose eligible for 'strong' claims.

    Unverified books (Saravali I/II, the Bhrigu/Dixit compilation) are retrievable
    as secondary research but never eligible for decisive strong claims — this
    enforces the owner's UNVERIFIED decision in the reading code itself.
    """
    chunk = next((row for row in source.get("chunks", ()) if row["id"] == source.get("id")), None)
    if not chunk:
        return False
    book = source.get("book") or source.get("id", "").split(":", 1)[0]
    if book in UNVERIFIED_BOOKS:
        return False
    vstat = chunk.get("verification_status") or source.get("verification_status")
    pclass = chunk.get("passage_class") or source.get("passage_class")
    if vstat == "verified_edition":
        return True
    return pclass in ("attributed_rule", "table_rule") and int(chunk.get("ocr_score") or 0) == 0


def verify_anchor(source: dict[str, Any], excerpt: str, *, phase: str | None = None) -> None:
    """Verify `excerpt` is a verbatim, attributable, non-OCR, non-metadata classical rule anchor."""
    chunk = next(row for row in source["chunks"] if row["id"] == source["id"])
    ref_id = source["id"]
    leaf = chunk["heading"].rsplit(" > ", 1)[-1]
    pclass = chunk.get("passage_class")
    nav = source.get("navigation") or {}
    children = chunk.get("child_ids") or nav.get("eligible_children") or []
    child_hint = f" Open eligible rule child sections instead: {', '.join(children[:5])}." if children else ""

    if pclass in ("heading_only", "metadata_only"):
        raise ValueError(f"{ref_id} is a {pclass} navigation/header entry, not a classical rule.{child_hint}")
    if pclass == "unresolved_ocr":
        samples = ", ".join((chunk.get("ocr_samples") or [])[:4])
        raise ValueError(
            f"{ref_id} is flagged as unresolved_ocr ({samples}) and cannot anchor classical claims "
            "until reconciled against the print edition."
        )
    if pclass == "reconstruction":
        raise ValueError(f"{ref_id} is marked as reconstructed in the notes. Find a directly attributed passage.")
    if pclass == "commentary":
        raise ValueError(f"{ref_id} contains commentary/notes only, not a directly attributed classical rule.")
    if pclass == "worked_example" and source.get("book") != "BHR":
        raise ValueError(f"{ref_id} is an illustrative/worked example chart; cite the governing classical rule section.")
    book = source.get("book") or ref_id.split(":", 1)[0]
    if book == "BHR" and phase not in (None, "comparison"):
        raise ValueError(f"{ref_id} from the Bhrigu compilation may only be used in the comparison phase.")
    if book in ("SAR1", "SAR2") and phase not in (None, "comparison"):
        raise ValueError(
            f"{ref_id} is from an unverified Saravali volume and may only be cited in the "
            "comparison phase as secondary research; it cannot anchor a decisive classical claim."
        )

    if re.search(
        r"table of contents|preface|editorial|errata|index synthesis|directory|glossary|"
        r"worked (?:horoscopic|mathematical) example|illustrative chart",
        leaf, re.I,
    ):
        raise ValueError(f"{ref_id} is a navigation, editorial, or example section. Cite the actual rule section.{child_hint}")

    if not isinstance(excerpt, str) or not 12 <= len(normalize(excerpt)) <= 240:
        raise ValueError(f"Give a short exact text anchor (12–240 characters) for {ref_id}.")
    norm_excerpt = normalize(excerpt)
    if is_non_rule_anchor_text(norm_excerpt):
        raise ValueError(
            f"Anchor for {ref_id} cites page numbers, navigation, or metadata rather than a classical rule.{child_hint}"
        )
    ocr_score, ocr_tokens = detect_ocr_damage(norm_excerpt)
    if ocr_score >= 1:
        raise ValueError(
            f"Anchor for {ref_id} contains unresolved OCR corruption ({', '.join(ocr_tokens)}); "
            "reconcile against the print edition or cite a clean classical passage."
        )

    lines = [
        line.strip() for line in chunk["text"].splitlines()
        if line.strip() and not line.lstrip().startswith("#") and not is_metadata_only_line(line)
    ]
    if not lines:
        raise ValueError(f"{ref_id} contains no attributable rule text beyond headings and page metadata.{child_hint}")
    reconstructed = re.compile(r"reconstructed from", re.I)
    if lines[0].startswith("*(") and reconstructed.search(lines[0]):
        raise ValueError(f"{ref_id} is marked as reconstructed in the notes. Find a directly attributed passage.")

    # Build attributable rule spans, excluding headings, page-range metadata lines, blockquotes,
    # commentary/translator/editor notes, fenced diagrams, and reconstructed remarks.
    bodies: list[str] = []
    current: list[str] = []
    fenced = False
    for raw_line in chunk["text"].splitlines():
        line = raw_line.strip()
        if line.startswith(("```", "~~~")):
            fenced = not fenced
            bodies.append(normalize(" ".join(current)))
            current = []
            continue
        if (fenced or not line
                or line.startswith(("#", ">"))
                or is_metadata_only_line(line)
                or re.match(r"^[*_ ]*(?:commentary|translator.s note|editor.s note|noter?:)\b", line, re.I)
                or reconstructed.search(line)):
            if current:
                bodies.append(normalize(" ".join(current)))
                current = []
        else:
            current.append(line)
    if current:
        bodies.append(normalize(" ".join(current)))
    if not any(norm_excerpt in body for body in bodies if body):
        raise ValueError(
            f"The exact verbatim rule anchor does not occur in attributable rule text of {ref_id} "
            "(paraphrases, metadata lines, and commentary notes cannot substitute for verbatim rule anchors)."
        )
