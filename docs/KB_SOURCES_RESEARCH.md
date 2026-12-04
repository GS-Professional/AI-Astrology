# Knowledge-Base Source Research (Open / Free Alternatives to the In-Repo MD Corpus)

Date: 2026-11-30 · Scope: the 9 reference books of `references/` + candidate additions
for the RAG upgrade. Companion decision doc for the KB phase.

---

## 1. TL;DR verdict

1. **No ready-made open-source jyotisha knowledge base exists that we can adopt
   wholesale.** The only public "astrology RAG" project found
   ([ASTROLOGY-AI-RAG](https://github.com/shradayshakya/ASTROLOGY-AI-RAG)) ingests a
   single BPHS PDF into Pinecone, states no license, and is years behind our corpus.
   `vedastro-org` (HuggingFace) is a chart-computation API, not a classical-text KB.
   Our 9-book, passage-classified, SQLite-indexed corpus is already the strongest
   private KB found anywhere in this survey.
2. **Open raw material is abundant and should be pulled in directly** — as Sanskrit
   originals (verse-anchored canonical layer) and as public-domain English
   translations (OCR cross-check layer). Exact sources in §3–§4.
3. **Two texts have no open replacement**: *Saravali* (both English translations are
   in copyright; no machine-readable Sanskrit edition found) and *Bhrigu Samhita*
   (a modern compiled case-database, not a classical open text). For these we keep
   the in-repo MDs and flag them clearly as internal-use-only sources.
4. **The RAG upgrade** should be a *layered hybrid*: keep the existing FTS5 BM25
   index, add a dense vector layer over the same chunks, and ingest the Sanskrit
   originals as a second, verse-aligned layer. Details in §6.

---

## 2. Current corpus and its copyright status

| Code | Book | Translator / edition (from `references/corpus_metadata.json`) | Copyright status |
|---|---|---|---|
| BPHS1 | Brihat Parashara Hora Shastra I | R. Santhanam, Ranjan 1984 | **In copyright** (internal use) |
| BPHS2 | Brihat Parashara Hora Shastra II | Girish Chand Sharma / G.S. Kapoor, Ranjan 1984 | **In copyright** |
| BJ | Brihat Jataka | N. Chidambaram Iyer, Madras **1885** | **Public domain** |
| SAR1/2 | Saravali | R. Santhanam, Ranjan | **In copyright** |
| JP1/2 | Jataka Parijata | V. Subrahmanya Sastri, Bangalore **1932** (Vol I) | Likely **public domain** (see §4 caveat) |
| PHALA | Phaladeepika | V. Subrahmanya Sastri 1950 ed. / G.S. Kapoor | Sastri 1950 ed. likely **PD**; Kapoor notes in copyright |
| BHR | Bhrigu Samhita | Rajesh Dixit (compiler), 638 pp. | **In copyright** (modern compilation) |

Consequence: the English MD corpus is a **mixed-licensing** asset — fine for
private agent grounding, but it cannot be open-sourced or redistributed as-is.
The additions in §3–§4 reduce that risk where possible.

---

## 3. Sanskrit originals — machine-readable, free

### 3.1 sanskritdocuments.org (primary Sanskrit layer)

ITRANS `.itx` files, chapter (`\section{}`) and verse (`|| n||`) markers, ASCII
machine-readable. Terms: volunteer-prepared, **personal study & research use**;
no promotional/commercial redistribution without permission — i.e. fine for an
internal RAG index, not for republishing the corpus.

Full jyotisha catalogue (`doc_z_misc_sociology_astrology/`):

| Text | File(s) | Coverage |
|---|---|---|
| **Brihat Parashara Hora Shastra** | `par0110…par9197.itx` (11 files) | **complete, all 97 chapters** |
| Brihat Jataka | `brihajjAtakam.itx` | complete |
| Jataka Parijata | `jAtakapArijAtaH.itx` | complete |
| **Phaladipika** | `phaladIpika.itx` | complete |
| Brihat Samhita | `bRRihatsaMhitA.itx` | complete |
| Bhrigu Sutras | `bhrigusUtram.itx` | complete |
| Camatkara Chintamani | `chamatkarachintamani.itx` | complete |
| Vriddha Yavana Jataka | `vriddhayavanajataka1.itx` | vol 1 |
| Laghu Jataka, Daivajnya Vallabha, Shat Panchashika (Prashna), Yajusha Jyotisha, Archajyotisha, Shiva Svarodaya | various | complete |
| BPHS English fragment | `horaashaastraEng34-45.itx` | chapters 34–45 only |

Note: site blocks scripted bulk fetch (Mod_Security); one-at-a-time browser
fetches work. There is **no Saravali `.itx`**.

### 3.2 GRETIL (gretil.sub.uni-goettingen.de)

Scholarly, standardized, free-for-research etexts. Jyotisha-relevant holdings
(`1_sanskr/6_sastra/8_jyot/`): Bṛhajjātakam, Bṛatsaṃhitā, Sūryasiddhānta,
Āryabhaṭīya (+bhāṣya), Bījagaṇita, Līlāvatī, Brahmasphuṭasiddhānta, Vivāhapaṭala,
Yogayātrā. **No BPHS / Saravali / Phaladipika / Jataka Parijata.** Also mirrored
on GitHub (`INDOLOGY/GRETIL-mirror`, snapshot lags the live site). Value to us:
authoritative Brihat Jataka Sanskrit to cross-check sanskritdocuments.

### 3.3 Sanskrit Wikisource (sa.wikisource.org)

- **Phaladipika — complete, 28 chapters** as subpages, Devanagari, standard
  Wikisource licensing (CC BY-SA / PD). The best *openly licensed* Sanskrit
  Phaladipika.
- **Tājikanīlakaṇṭhī with the Mahīdhara bhāṣāṭīkā** — bonus: a Tajika text, useful
  for the `tajaka`/`tajaka_deep` compute sections.
- Saravali: main page only (no subpages — incomplete stub). Jataka Parijata:
  partial chapters.
- No BPHS, no Brihat Jataka, no Jaimini Sutras.

---

## 4. Public-domain English translations (archive.org, OCR full text)

All verified to have `_djvu.txt` full text (OCR) unless noted:

| Translation | archive.org item | Year | PD status |
|---|---|---|---|
| **Phaladeepika** (Sastri, 2nd ed.) | `Phaladeepika2ndEd.1950ByVSubrahmanyaSastri` (also `in.ernet.dli.2015.92117`, gov PDF at `ignca.gov.in/Asi_data/6945.pdf`) | 1950 | Likely PD — Sastri died mid-20th c.; **verify death year** before treating as PD (60-year pma rule, India) |
| **Jataka Parijata Vol I** (Sastri) | `JatakaParijata1932` | 1932 | Same caveat; Vol II scan exists without confirmed OCR text |
| **Jaimini Sutras** (B. Suryanarain Rao) | `Jaiminisutras1955EditionByBSRao`; `in.ernet.dli.2015.486584` | 1955 printing | **PD** (Rao died 1937) |
| **Brihat Jataka** (N. Chidambaram Iyer) | `b2488442x` (Wellcome), `wg1079`, community scan | 1885 | **PD** — matches our BJ MD source |
| Saravali chs 1–10 (unattributed compilation) | `KalyanaVarmasSaravali_201707` | 2017 | CC BY-ND 3.0 — partial only; ND clause makes it a poor fit for derived indexes |

**Saravali conclusion:** no open English translation exists (Santhanam and
M. Ramakrishna Bhat both in copyright; Toronto scan `saravali00kalyuoft` is
Sanskrit-only, no OCR). Keep the in-repo Santhanam MDs for Saravali.

**Bhrigu Samhita conclusion:** the in-repo BHR MD (Rajesh Dixit's compiled
1,635-kundali case database) has no open equivalent anywhere; keep, internal use.

Bonus pointer: archive.org item `LinksForAllAstrologyDocumentsByTopics` — a
curated index of 6000+ jyotish scans, useful for future acquisition hunting.

---

## 5. Existing RAG / KB projects (evaluated, not adopted)

| Project | What it is | Assessment |
|---|---|---|
| `shradayshakya/ASTROLOGY-AI-RAG` | Single BPHS PDF → Pinecone, OpenAI/Gemini/Titan embeddings, agent tool `search_bphs(query)` | Reference architecture only. One text, no license stated, no verse alignment, no rule verification. Our corpus is strictly richer. |
| `vedastro-org` (HuggingFace/GitHub) | Open-source .NET Vedic astrology API + AI chat | Compute engine, not a classical KB. No reusable text data. |
| wisdomlib.org | Structured per-verse Phaladeepika (and other) reading pages | Good for spot-checks; site terms block bulk reuse — do not scrape. |
| Wikipedia/wikisource EN | Overviews only | No full English translations of our texts on en.wikisource. |

**Bottom line: nothing to adopt directly; plenty to ingest.**

---

## 6. Recommended RAG architecture (what "best performance" means here)

The current retrieval (`tools/references.py`) is **FTS5 BM25** over
classified chunks with verified-rule rank bonuses — already a solid lexical
half of a hybrid system. Upgrade path:

1. **Keep the MD English corpus as the primary grounding layer** (internal use;
   never republish). Chunks, citations `BOOK:Lnnnnnn`, and OCR-quarantine flags
   stay authoritative.
2. **Add the Sanskrit originals as a canonical verse-anchored layer**:
   ingest sanskritdocuments `.itx` (BPHS complete, Brihat Jataka, Jataka
   Parijata, Phaladipika, Brihat Samhita, Bhrigu Sutras, Camatkara Chintamani)
   + sa.wikisource Phaladipika (open license). Parse `\section{}` /
   `|| n||` markers into (book, chapter, verse) tuples. English MD passages
   then gain Sanskrit verse cross-references — the single biggest quality
   lever for rule precision.
3. **Add PD English OCR texts as a cross-check layer** (Iyer Brihat Jataka,
   Sastri Phaladeepika/Jataka Parijata, Rao Jaimini Sutras) — deduplicated
   against the MDs, they de-risk copyright and fill OCR-quarantined gaps
   (75 `unresolved_ocr` passages currently).
4. **Dense vector layer over the same chunk IDs**: local embeddings via
   `sqlite-vec` in the existing `workspace/cache/references.sqlite3` (no new
   service). Model: a **multilingual** embedder (Sanskrit terms + English
   queries code-switch), e.g. `bge-m3` or `multilingual-e5-large`, selected by
   the existing `retrieval_eval.py` harness — measure exception recall and
   latency before/after; BM25 stays the fallback and recall guard.
5. **Hybrid query path**: BM25 ∪ vector top-k → provenance filters (book,
   chapter, passage class, OCR flags) → rerank → return passages with
   `BOOK:Lnnnnnn` citations + scores, exposed as the agent tool
   `search_knowledge(query, book?, chapter?, k)`.
6. **Fill the Jaimini gap**: we compute Jaimini features (chara karakas, karaka
   dasha, arudhas) but hold no Jaimini text — Rao's PD Jaimini Sutras is the
   obvious first acquisition.

### Acquisition checklist (exact sources)

- [ ] sanskritdocuments `.itx`: `par0110`–`par9197` (BPHS Sanskrit, 97 ch)
- [ ] sanskritdocuments `.itx`: `brihajjAtakam`, `jAtakapArijAtaH`, `phaladIpika`, `bRRihatsaMhitA`, `bhrigusUtram`, `chamatkarachintamani`
- [ ] sa.wikisource Phaladipika (28 ch, open license) — cleanest licensed copy
- [ ] archive.org djvu.txt: Phaladeepika 1950, Jataka Parijata 1932, Jaimini Sutras (Rao), Brihat Jataka 1885 (Wellcome `b2488442x`)
- [ ] Verify V. Subrahmanya Sastri's death year before labeling his translations PD

### Risks / caveats

- Saravali & Bhrigu Samhita stay copyright-restricted (internal use only).
- Sanskrit OCR/ITRANS parsing is real work: ITRANS → Devanagari/IAST conversion
  exists in-repo (`references.transliterate_devanagari`), extend for `.itx`.
- Embedding model choice must be validated on `retrieval_eval.py` metrics, not
  vibes; keep BM25-only as the always-available degraded mode.
