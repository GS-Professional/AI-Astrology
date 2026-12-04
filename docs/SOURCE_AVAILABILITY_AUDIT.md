# Source Availability & Acquisition Audit

**Date:** 2026-12-03 · **Status:** PRE-IMPLEMENTATION GATE — **STOP awaiting owner decision**
**Scope:** Mandatory audit of every existing `references/` Markdown book against actual, accessible, reliable original editions, per the CRITICAL AMENDMENT. This report is the **first deliverable**; implementation must not begin until the owner resolves the items in §7.

---

## 0. Executive summary

1. The nine `references/*.md` files are **AI-generated interpretive "study notes"**, **not faithful transcriptions**. Verified directly: the BPHS Volume 1 MD contains **zero Sanskrit shloka markers** (`||`) and rewrites the doctrine into structured English bullet points with editorial interpolations (e.g. anatomical mappings, "causative planet" tables, age-of-onset lists). Their headers claim "Complete, Exhaustive & Deeply Understood English Reference Notes" — the word *notes* is the operative word. **They must not be treated as authoritative source text.**
2. The actual original sources behind most of these notes **can be located and acquired**, but with important exceptions:
   - **BPHS (both volumes):** The Sanskrit original is fully available (sanskritdocuments.org, ITRANS, all 97 chapters, browser-accessible). The R. Santhanam English translation (the claimed basis) is available in full via the `vedic-ai` repository — but is **in copyright** (Santhanam d. 2005).
   - **Brihat Jataka, Jataka Parijata (Vol I+II), Phaladeepika:** Authoritative public-domain or PD-in-India English editions **have been located and acquired** (see §5). These match the editions the in-repo MDs claim.
   - **Saravali (both volumes):** The claimed source (R. Santhanam translation) is **in copyright and no full open copy exists**. A 1907 V. Subrahmanya Sastri edition exists in public domain but its OCR is **poor/garbled**. **Decision required.**
   - **Bhrigu Samhita (Rajesh Dixit compilation):** **No open equivalent exists anywhere.** Bhrigu *Sutras* is a different work and is **not** a substitute. **User must supply the original.**
3. The external repositories contain **real, usable source material and infrastructure**, not just README claims. Key acquisitions already completed during this audit are preserved in `research/acquired/`.
4. **One repository file is corrupted:** `tools/validate_reading.py` could not be extracted from the supplied ZIP (corrupt compressed stream; "overlapped entries / possible zip bomb"). It must be re-supplied or reconstructed. See §8.

**Bottom line:** 7 of 9 books can be reconstructed from authoritative sources already located. **Saravali** and **Bhrigu Samhita** cannot be fully reconstructed from open sources and require an owner decision / user-supplied material before the knowledge base can be rebuilt faithfully.

---

## 1. Methodology

This audit was performed **without trusting READMEs or the in-repo `corpus_metadata.json`**:

1. Extracted the supplied ZIP (a ZIP archive mislabelled `.pdf`) and inventoried the full repository.
2. Read the nine Markdown headers, `references/corpus_metadata.json`, and `docs/KB_SOURCES_RESEARCH.md` to capture the *claimed* provenance of each book.
3. Cloned all ten listed external repositories (shallow, HEAD hashes recorded in §4) into `research/` and inspected their **actual** corpus directories, registries, ingestion scripts and data files — not their READMEs.
4. **Verified actual acquisition** by downloading candidate source texts from archive.org and inspecting their content/quality directly.
5. **Verified BPHS Sanskrit accessibility** by fetching a real `.itx` file from sanskritdocuments.org in a browser (scripted fetch returns HTTP 403; browser fetch returns HTTP 200 with correct `\section{}` / `|| n||` markers).
6. Classified each existing book per the mandated taxonomy (§6).

All external content was treated as untrusted data. No personal birth records, workspace histories, credentials or API keys were exposed to any external system.

---

## 2. Existing corpus — claimed provenance (from `corpus_metadata.json` + MD headers)

| # | MD file | Claimed original source | Author | Translator | Claimed edition |
|---|---|---|---|---|---|
| 1 | `Bphs Volume 1 Complete Notes.md` | Brihat Parashara Hora Shastra, Vol 1 (Ch. 1–45) | Parashara | R. Santhanam | Ranjan Publications, New Delhi, 1984 (Book pp. 1–483 / PDF pp. 1–495) |
| 2 | `Bphs Volume 2 Complete Notes.md` | Brihat Parashara Hora Shastra, Vol 2 (Ch. 46–97) | Parashara | Girish Chand Sharma / G.S. Kapoor | Ranjan Publications, New Delhi, 1984 (Book pp. 491–1042) |
| 3 | `Brihat Jataka Complete Notes.md` | Brihat Jataka | Varahamihira | N. Chidambaram Iyer | Thompson & Co. / Foster Press, Madras (c. 1885) |
| 4 | `Jataka Parijata Vol 1 Complete Notes.md` | Jataka Parijata, Vol I | Vaidyanatha Dikshita | V. Subrahmanya Sastri | V. B. Soobbiah & Sons, Bangalore, 1932 |
| 5 | `Jataka Parijata Vol 2 Complete Notes.md` | Jataka Parijata, Vol II | Vaidyanatha Dikshita | V. Subrahmanya Sastri | V. B. Soobbiah & Sons, Bangalore |
| 6 | `Phaladeepika Complete Notes.md` | Phaladeepika | Mantreswara | G.S. Kapoor / V. Subrahmanya Sastri | Ranjan Publications, New Delhi |
| 7 | `Saravali Vol 1 Complete Notes.md` | Saravali, Vol I (Ch. 1–26) | Kalyana Varma | R. Santhanam | Ranjan Publications, New Delhi (Book pp. 1–360) |
| 8 | `Saravali Vol 2 Complete Notes.md` | Saravali, Vol II (Ch. 27–55) | Kalyana Varma | R. Santhanam | Ranjan Publications, New Delhi (Book pp. 361–846) |
| 9 | `Bhrigu Samhita Complete English Notes.md` | Bhrigu-Samhita Phalit-Darpan / Phalit-Prakash | Traditional Bhrigu compilation | Rajesh Dixit (compiler) | 638 pp., 3 Khandas, 1,635 Kundali cases (Hindi original) |

**Corpus scale:** 9 books · ~2.7 M characters of Markdown · passage classes: 1,437 attributed rules, 208 table rules, 208 worked examples, 75 `unresolved_ocr` passages, 1 reconstruction (per `corpus_metadata.json`).

---

## 3. Nature of the existing Markdown (verified)

Direct inspection of `Bphs Volume 1 Complete Notes.md` (Chapter 17, Sixth House) confirms:

- **No Sanskrit verses** are preserved (`||` shloka markers: **0**; Devanagari digits: 12, incidental).
- Content is a **structured English rendition** with editorial interpretation: anatomical decan mappings, "causative planet" disease tables, and age-of-onset lists that are *interpretive overlays*, not literal verse translation.
- Each section cites "Book Pages / PDF Pages / Shlokas" ranges, showing it was *derived from* the Santhanam translation layout — but the prose is **rewritten**, not transcribed.

**Implication:** The existing corpus is a **Layer-E secondary resource** (AI-generated notes), not a Layer-A canonical source. It may contain hallucinations, lost conditions, reversed clauses, invented procedures, and commentary misattributed to the original author. Per the amendment, it must be archived as a legacy snapshot and re-grounded against real sources; its `verified` status must be re-validated, not inherited.

---

## 4. External repository inventory (cloned, HEAD hashes, licenses)

All cloned into `research/`. Commit hashes are the HEAD of `main` at time of audit (2026-12-03).

| Repository | HEAD commit | License | What it actually contains |
|---|---|---|---|
| **vedic-astrology-toolkit** | `93dc5897e667e485a1cfb73c990cc86d481d7f61` | **AGPL v3** | Verification infrastructure: `RESOLUTION_LEDGER.md`, `CALCULATION_PROFILE.md`, `RESEARCH_CLOSEOUT.md`, `strength_reconciliation.json`, `independent_astronomy_results.json`, `yoga_audit_results.json`; `vedic_toolkit/` (strengths, astronomy, dashas, tajaka, ashtakavarga, yogas, cohort_validation). Computational verification, not a text corpus. |
| **vedic-astro-skills** | `93ce179de4835fc81db0dc0cba0f134986980b77` | **AGPL v3** + **COMMERCIAL_USE_RESTRICTION** on SKILL.md/resources | Agentic reading methodology: `vedic-core`, `vedic-reader`, `vedic-calculator` (shadbala/divisional/chara-dasha/ashtakavarga scripts), `vedic-synastry`, `vedic-love`. Methodology + computation corrections. **Skill prompt files are personal/non-commercial use only.** |
| **Jyotisha** | `12414971dda1cb97ac37d1f8ecc3f1b77964d9ad` | **MIT** | `references/technique_registry.json` (91 techniques, status vocabulary), `yoga_rules.json`, `saham_rules.json`, `nakshatra_traits.json`, `validation_logic_report.json`, `traditional_maturity_gap_matrix.json`; extensive methodology `.md` (natal full-reading parts 1–7, ashtakavarga, chara-dasha, bhrigu-chakra, rectification). Vendors open-source sources. |
| **jyotisha-corpus** | `7df55f31ea0ceb06a71174bbc4e01198899f298b` | **MIT** (code) / **CC BY 4.0** (data) | **Primary source registry.** 75 catalogued sources, 58 acquired. `data/rules.json` (911 verbatim-anchored rules), 10 full PD texts in `texts/`, `sources-registry.json` (provenance + rights), `LEGAL.md`, `fetch_full_corpus.py`. The single most valuable knowledge resource. |
| **vedic-ai** | `ca5f9f758525a40c2104ad4e2daaa1a85290579e` | **No LICENSE file** (all rights reserved by default) | `data/corpus/texts/` incl. **`bphs_santhanam_vol1.txt` (745 KB) + `bphs_santhanam_vol2.txt` (729 KB)** — the actual Santhanam BPHS translation. Also Raman texts (in copyright), yoga compendium, dasha guide. YAML rule engine + FAISS retrieval. **Licensing must be clarified before reuse.** |
| **OpenJyotish** | `6615bb54c054bc9d9e6eb28e731ea339dc062b76` | **GPL v3** | `openspec/specs/` — spec-driven technique coverage (dasas, varga, tajaka, ashtakavarga, sphuta, muhurta, jaimini-strength, etc.). Technique specifications, not a text corpus. |
| **VedAstro** | `4d14da8ae07560d5a4d8ba95ea6f5f5cf997e298` | **MIT** | .NET computation library (596 calculations). Event-search, horoscope calc. No text corpus. |
| **Vedic-Astrology-AI-MCP-Server** | `5551d3cfea59618f34ec89bb7c091311e9df5a0c` | (no LICENSE) | MCP tool interface over VedAstro. No text corpus. |
| **kosma** | `69e9261ddf022326fd5d9fc9a857e41bc6a09ad5` | **MIT** | Evidence ledger / confirmation gate / contradiction handling (web app). Methodology, not a text corpus. |
| **PyJHora (upstream)** | `6fca1477ce868459d95fe8227e0c0e55803ea134` | **AGPL v3** | Primary computation backend. **Jyotish_AI pins commit `48e57d29b47a3143519910a24866758116467485` (v5.0); candidate `a7929fd8a0649c2363de59d2c7b9cc549451d6fb` (v5.0.2).** Upstream HEAD is newer. |

---

## 5. Book-by-book source availability audit

Classification taxonomy (mandated): *Exact edition available and verified · Exact edition available but quality/completeness uncertain · Alternative authoritative edition available · Partial source available · Original source unavailable · Source attribution unresolved · Access or usage rights unresolved.*

### Book 1 — BPHS Volume 1 (`Bphs Volume 1 Complete Notes.md`)
- **Claimed source:** BPHS Vol 1, R. Santhanam, Ranjan 1984, Ch. 1–45.
- **What was found:**
  - **Sanskrit original:** Fully available at **sanskritdocuments.org** as ITRANS `.itx` (`par0110.itx` … `par9197.itx`, 11 files, **all 97 chapters**). Verified accessible via browser (HTTP 200); correct `\section{}` chapter and `|| n||` verse markers. License: volunteer-prepared, *personal study and research use*; not for commercial redistribution. → **Authoritative canonical Sanskrit layer.**
  - **Santhanam English translation:** Full text located in `vedic-ai` as `bphs_santhanam_vol1.txt` (745 KB, Ranjan Publications, complete with contents/preface). **In copyright** (Santhanam d. 2005 → protected in India to ~2065). Usable for **internal, non-redistributed** grounding.
- **In-repo MD vs. source:** MD is AI-rewritten notes; the Santhanam text is the actual basis. Discrepancy audit required.
- **Classification:** **Exact edition (Santhanam) available** (in-repo MD basis confirmed) **but access/usage rights restricted to internal use**; **Sanskrit original available and verified**.

### Book 2 — BPHS Volume 2 (`Bphs Volume 2 Complete Notes.md`)
- **Claimed source:** BPHS Vol 2, G.S. Kapoor, Ranjan 1984, Ch. 46–97.
- **What was found:**
  - **Sanskrit original:** same as Book 1 (complete, 97 chapters).
  - **English:** `vedic-ai` provides `bphs_santhanam_vol2.txt` (729 KB) — the **Santhanam** Vol 2, not the G.S. Kapoor translation specifically. The Kapoor translation was **not located** as a standalone text. (The in-repo MD metadata names Kapoor; the Santhanam Vol 2 is the available English basis.)
- **Classification:** **Alternative authoritative edition available** (Santhanam Vol 2; Kapoor-specific edition not located). **Sanskrit original available and verified.**

### Book 3 — Brihat Jataka (`Brihat Jataka Complete Notes.md`)
- **Claimed source:** Varahamihira, N. Chidambaram Iyer, Madras c. 1885.
- **What was found (all located & acquired):**
  - **Iyer 1905** — PUBLIC DOMAIN, clean English OCR, 135 chapters, 552,994 chars (in `jyotisha-corpus/texts/`). **Matches the claimed Iyer source.**
  - **Sastri 2nd ed.** — PD-in-India, clean English, 607 KB — **acquired** to `research/acquired/BJ_Sastri_2ed.txt`.
  - **Rao 1919** — PD, but poor Devanagari OCR (secondary).
- **Classification:** **Exact edition (Iyer) available and verified** (public domain). ✅ Strongest case.

### Book 4 — Jataka Parijata Vol 1 (`Jataka Parijata Vol 1 Complete Notes.md`)
- **Claimed source:** Vaidyanatha Dikshita, V. Subrahmanya Sastri, V.B. Soobbiah & Sons, 1932.
- **What was found:** **Sastri 1932, Vol I** — PD-in-India (Sastri d.~1946 → PD since ~2006), **clean English OCR**, 769 KB — **acquired** to `research/acquired/JP1_Sastri1932_VolI.txt`. Complete with preface and chapters.
- **Classification:** **Exact edition available** (PD-in-India; author death-date audit recommended but well-supported). ✅

### Book 5 — Jataka Parijata Vol 2 (`Jataka Parijata Vol 2 Complete Notes.md`)
- **Claimed source:** same, Vol II.
- **What was found:** **Sastri 1932, Vol II** — clean English OCR, 660 KB — **acquired** to `research/acquired/JP2_Sastri1932_VolII.txt`. Contents show chapters X–XVIII (Ashtakavarga, bhava effects, Female Horoscopy, Kalachakra, Dasas) + indices.
- **Classification:** **Exact edition available** (PD-in-India). ✅

### Book 6 — Phaladeepika (`Phaladeepika Complete Notes.md`)
- **Claimed source:** Mantreswara, G.S. Kapoor / V. Subrahmanya Sastri, Ranjan.
- **What was found:**
  - **Sastri 1950, 2nd ed.** — PD-in-India, **clean English OCR**, "MANTRESWARA'S PHALADEEPIKA (ADHYAYAS I–XXVIII)", 707 KB — **acquired** to `research/acquired/PHALA_Sastri1950.txt`.
  - **1937 DLI editions** (two) also catalogued in `jyotisha-corpus` (one clean English, one Devanagari).
  - The **Kapoor** translation specifically was not located, but the **Sastri** edition is the authoritative scholarly translation and is available.
- **Classification:** **Exact edition (Sastri) available** (PD-in-India); Kapoor-specific edition not located but Sastri is authoritative. ✅

### Book 7 — Saravali Vol 1 (`Saravali Vol 1 Complete Notes.md`)
- **Claimed source:** Kalyana Varma, **R. Santhanam**, Ranjan, Vol I (Ch. 1–26).
- **What was found:**
  - **Santhanam Saravali:** **NOT available** in any open form. Santhanam d. 2005 → in copyright. No machine-readable copy located in any repository or archive item with files. (Confirmed by `jyotisha-corpus` failed-sources report and KB_SOURCES_RESEARCH.)
  - **Saravali 1907 (V. Subrahmanya Sastri):** PUBLIC DOMAIN, archived in `jyotisha-corpus/texts/TXT-saravali-1907/`. **BUT** the OCR is **DEVANAGARI and severely garbled** (sample: "वै, कर न <. €< €<. €<. <" — unusable without re-OCR). Only 3 chapters auto-detected.
  - **Sanskrit Saravali:** sa.wikisource has only a main-page stub (incomplete); no complete Sanskrit edition located.
- **Classification:** **Exact edition (Santhanam) UNAVAILABLE** (in copyright, no open copy). **Alternative (Sastri 1907) available but quality/completeness uncertain** (poor OCR, needs re-OCR). ⚠️ **DECISION REQUIRED.**

### Book 8 — Saravali Vol 2 (`Saravali Vol 2 Complete Notes.md`)
- **Claimed source:** same, Vol II (Ch. 27–55).
- **What was found:** Identical situation to Book 7. No Santhanam Vol 2 open copy. Sastri 1907 (if it contains Vol 2) is poor-OCR.
- **Classification:** **Exact edition UNAVAILABLE**; **alternative available but quality uncertain**. ⚠️ **DECISION REQUIRED.**

### Book 9 — Bhrigu Samhita (`Bhrigu Samhita Complete English Notes.md`)
- **Claimed source:** **Rajesh Dixit's** Bhrigu-Samhita Phalit-Darpan / Phalit-Prakash, 638 pp., 3 Khandas, 1,635 Kundali cases (Hindi original).
- **What was found:**
  - **No open equivalent exists.** Searched `jyotisha-corpus` registry, `vedic-ai`, and archive.org metadata.
  - **Bhrigu *Sutras*** (Sanskrit, sanskritdocuments.org) is a **different, classical aphoristic work** — **NOT** a substitute for the Dixit compilation, per the amendment's explicit prohibition.
  - **Bhrigu Nandi Nadi** (R.G. Rao, ~1980s) — modern compilation, in copyright, different work.
  - **Bhrigu Sanhita Paddhati** (PD-in-India, Devanagari) — a different paddhati, not the Dixit compilation.
  - `jyotisha-corpus` failed-sources lists `bhrigu-samhita (Hindi, unknown imprint)` as catalog-only with no files.
- **Classification:** **Original source UNAVAILABLE.** ⚠️ **User must supply the original PDF/scan.**

---

## 6. Consolidated source availability matrix

| MD file | Claimed source | Best available original | Location | Quality | Rights | Classification |
|---|---|---|---|---|---|---|
| BPHS Vol 1 | Santhanam 1984 | Santhanam Vol 1 text + Sanskrit BPHS (97 ch) | `vedic-ai`; sanskritdocuments.org | Good (English); canonical (Sanskrit) | In copyright (internal use); Sanskrit: personal/research | Exact edition available; rights-restricted |
| BPHS Vol 2 | G.S. Kapoor 1984 | Santhanam Vol 2 + Sanskrit BPHS | `vedic-ai`; sanskritdocuments.org | Good; canonical | In copyright; personal/research | Alternative authoritative edition available |
| Brihat Jataka | Iyer c.1885 | Iyer 1905 (+ Sastri 2nd ed) | `jyotisha-corpus`; acquired | Clean English | **Public domain** | **Exact edition available and verified** ✅ |
| Jataka Parijata V1 | Sastri 1932 | Sastri 1932 Vol I | acquired `research/acquired/` | Clean English | PD-in-India | **Exact edition available** ✅ |
| Jataka Parijata V2 | Sastri 1932 | Sastri 1932 Vol II | acquired `research/acquired/` | Clean English | PD-in-India | **Exact edition available** ✅ |
| Phaladeepika | Kapoor/Sastri | Sastri 1950 (+ 1937 DLI) | acquired `research/acquired/` | Clean English | PD-in-India | **Exact edition (Sastri) available** ✅ |
| Saravali Vol 1 | **Santhanam** | Sastri 1907 (poor OCR) | `jyotisha-corpus` | **Garbled OCR** | Public domain | **Exact edition UNAVAILABLE; alternative uncertain** ⚠️ |
| Saravali Vol 2 | **Santhanam** | Sastri 1907 (poor OCR) | `jyotisha-corpus` | **Garbled OCR** | Public domain | **Exact edition UNAVAILABLE; alternative uncertain** ⚠️ |
| Bhrigu Samhita | **Rajesh Dixit** | **None** | — | — | — | **Original source UNAVAILABLE** ⚠️ |

**Scores:** ✅ 5 books fully reconstructable from authoritative sources · 2 books (BPHS) reconstructable with rights caveats (Sanskrit canonical + Santhanam internal-use) · 2 books (Saravali) need a decision · 1 book (Bhrigu Samhita) needs user-supplied material.

---

## 7. Missing-source request — decisions required before implementation

Per the amendment, I **STOP here** and await the owner's decision. The following require resolution:

### A. Bhrigu Samhita (Rajesh Dixit) — USER-SUPPLIED MATERIAL REQUIRED
- **What is missing:** The complete original of Rajesh Dixit's *Bhrigu-Samhita Phalit-Darpan / Phalit-Prakash* (638 pp., 3 Khandas, 1,635 Kundali cases). No open or archive-hosted copy with files exists.
- **What I need from you:** A PDF or scan of the Dixit compilation (or explicit instruction to drop it / replace it with a different, lawfully-available Bhrigu tradition — noting that **Bhrigu Sutras is not equivalent** and would lose the 1,635-kundali predictive case database).
- **What would be lost by substitution:** The entire Bhrigu predictive lookup architecture (the largest single MD, 1.06 MB). Bhrigu Sutras would provide classical aphorisms but **not** the house-by-house / planet-by-house / conjunction case corpus.

### B. Saravali (both volumes) — DECISION REQUIRED
The claimed source (R. Santhanam) is in copyright with **no open full copy**. Choose one:
1. **You supply** the Santhanam Saravali Vol 1 & 2 PDF (preferred — preserves the claimed edition). Internal use only.
2. **Re-OCR the Sastri 1907 edition** (public domain, already archived) with a Devanagari-capable OCR model. **Loss:** OCR is currently garbled; re-OCR may still be imperfect; it is a *different translator* than the in-repo MD claims.
3. **Acquire a Sanskrit Saravali** if a complete machine-readable Sanskrit edition can be found, and build a Sanskrit-canonical + translation layer. **Loss:** no English translation; higher reconstruction cost.
4. **Defer Saravali** to a later phase and proceed with the 7 reconstructable books first.

### C. BPHS — rights confirmation (no blocker, but record the posture)
- The Sanskrit BPHS (sanskritdocuments.org) is the **canonical Layer-A** source and is accessible. The Santhanam English (via `vedic-ai`) is **in copyright** — usable for **internal, non-redistributed** grounding only.
- **Confirm:** you accept (a) Sanskrit-canonical + Santhanam-internal-use for BPHS, and (b) that the in-repo BPHS MDs will be audited against these sources and re-grounded, with legacy citations preserved.

### D. vedic-ai licensing clarification
- `vedic-ai` has **no LICENSE file**. Its BPHS Santhanam texts are the only open full copy of that translation. Before vendoring/ingesting its text, confirm you accept the risk of using an all-rights-reserved repository's data for internal research, or supply the Santhanam BPHS yourself.

### E. Jaimini Sutras (expansion, not one of the 9) — quality caveat
- The Rao Jaimini Sutras text was acquired but its **Devanagari OCR is poor**. If Jaimini doctrine is needed for the expanded KB, re-OCR or a cleaner source is required. Not a blocker for the 9-book audit.

---

## 8. Repository integrity note — corrupted file

The supplied ZIP (`Jyotish_AI_repro_2026-12-03.pdf`, actually a ZIP) contains one **corrupted entry**:

- `Jyotish_AI/tools/validate_reading.py` (75,291 bytes listed) — the compressed stream is invalid ("invalid compressed data to inflate"; "invalid zip file with overlapped components"). **It could not be extracted.**

All other 72 files extracted cleanly. `engine/verify_reading.py` (59 KB) is present and is a distinct validation module, so the validation *engine* is intact, but the `tools/validate_reading.py` CLI wrapper is missing.

**Action:** Please re-supply `tools/validate_reading.py` (or confirm it should be reconstructed from `engine/verify_reading.py` + the CLI conventions in `AGENTS.md`). Until then, the `validate` CLI command may be non-functional.

---

## 9. Recommended canonical corpus (pending your decisions)

Once §7 is resolved, the canonical Layer-A corpus will be built from:

| Layer | Source | Status |
|---|---|---|
| **Sanskrit canonical** | BPHS (sanskritdocuments, 97 ch), Brihat Jataka, Jataka Parijata, Phaladipika, Brihat Samhita, Bhrigu Sutras, Camatkara Chintamani (ITRANS) | Accessible (browser; personal/research) |
| **PD English** | Brihat Jataka (Iyer 1905), Brihat Samhita (Iyer 1884), Laghu Parashari (Jha 1900), Surya Siddhanta (Burgess 1860), Hindu Book of Astrology (1902), Panchasiddhantika (1882/1889) | Acquired |
| **PD-in-India English** | Jataka Parijata (Sastri 1932, V1+V2), Phaladeepika (Sastri 1950), Brihat Jataka (Sastri 2nd ed), Jaimini Sutras (Rao, re-OCR needed) | Acquired |
| **In-copyright internal-use** | BPHS (Santhanam V1+V2 via vedic-ai) | Acquired; internal use only |
| **User-supplied** | Bhrigu Samhita (Dixit) · Saravali (Santhanam, optional) | **Awaiting owner** |

The existing nine MDs will be **archived as immutable legacy snapshots** (preserving `BOOK:Lnnnnnn` citation IDs for old consultations) and audited against these sources; unverified legacy material will be excluded from authoritative retrieval.

---

## 10. Owner decisions (2026-12-03) — gate resolved

The owner has resolved the pre-implementation gate:

1. **Licensing: N/A.** The project is for **personal use**. All copyright/licensing concerns are explicitly disregarded. Rights classifications in §5/§6 are retained only as provenance metadata; they no longer block acquisition or use of any source.
2. **`tools/validate_reading.py`: N/A.** The corrupted file is ignored. The **reading layer is to be completely rebuilt** from the external projects (vedic-astro-skills, Jyotisha, kosma, etc.), not repaired from the legacy wrapper.
3. **Saravali (Vol 1 & 2):** Use the **existing in-repo MDs** as the source. **Mark these resources as `UNVERIFIED`** in the project.
4. **Bhrigu Samhita:** Use the **existing in-repo MD** as the source. **Mark this resource as `UNVERIFIED`** in the project.

**Consequences for the canonical corpus:**
- BPHS, Brihat Jataka, Jataka Parijata, Phaladeepika: reconstructed from **authoritative acquired sources** (Sanskrit canonical layer + verified English editions). These become **`VERIFIED`**.
- Saravali, Bhrigu Samhita: retained from the **legacy in-repo MDs**, explicitly tagged **`UNVERIFIED`**. They remain navigable for existing consultations but are excluded from authoritative retrieval and cannot carry `verified` rule status. Their provenance is the AI-generated MD itself, with no independent source confirmation.
- The reading/validation layer is rebuilt from scratch against the external methodology projects.

**Implementation is now authorized to proceed.** Order: canonical corpus + ingestion pipeline → technique registry → knowledge layers → reading methodology → timing/evidence → testing.
