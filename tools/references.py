#!/usr/bin/env python3
"""Passage-classified, edition-traceable, multilingual search over the classical Jyotish corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = ROOT / "references"
CORPUS_META_PATH = SOURCE_DIR / "corpus_metadata.json"
VERIFIED_RULES_PATH = ROOT / "instructions" / "verified_rules.json"
WORKSPACE = Path(os.environ.get("JYOTISH_WORKSPACE", ROOT / "workspace")).resolve()
DEFAULT_DB = WORKSPACE / "cache" / "references.sqlite3"
INDEX_SCHEMA_VERSION = "3"

REFERENCE_ID = re.compile(r"\b[A-Z][A-Z0-9]{0,23}:L[0-9]{6}\b")

SOURCES = [
    ("BPHS1", "Bphs Volume 1 Complete Notes.md", "Brihat Parashara Hora Shastra — Volume 1 notes"),
    ("BPHS2", "Bphs Volume 2 Complete Notes.md", "Brihat Parashara Hora Shastra — Volume 2 notes"),
    ("BJ", "Brihat Jataka Complete Notes.md", "Brihat Jataka — complete notes"),
    ("SAR1", "Saravali Vol 1 Complete Notes.md", "Saravali — Volume 1 notes"),
    ("SAR2", "Saravali Vol 2 Complete Notes.md", "Saravali — Volume 2 notes"),
    ("JP1", "Jataka Parijata Vol 1 Complete Notes.md", "Jataka Parijata — Volume I notes"),
    ("JP2", "Jataka Parijata Vol 2 Complete Notes.md", "Jataka Parijata — Volume II notes"),
    ("PHALA", "Phaladeepika Complete Notes.md", "Phaladeepika — English notes"),
    ("BHR", "Bhrigu Samhita Complete English Notes.md", "Bhrigu Samhita — English notes"),
]

BOOK_EDITIONS: dict[str, dict[str, Any]] = {
    "BPHS1": {
        "work": "Brihat Parashara Hora Shastra, Vol. 1 (Ch. 1–45)",
        "author": "Maharishi Parashara",
        "translator": "R. Santhanam",
        "edition": "Ranjan Publications, New Delhi, 1984 (Book pp. 1–483 / PDF pp. 1–495)",
        "tradition": "parashari",
    },
    "BPHS2": {
        "work": "Brihat Parashara Hora Shastra, Vol. 2 (Ch. 46–97)",
        "author": "Maharishi Parashara",
        "translator": "Girish Chand Sharma / G. S. Kapoor",
        "edition": "Ranjan Publications, New Delhi, 1984 (Book pp. 491–1000+)",
        "tradition": "parashari",
    },
    "BJ": {
        "work": "Brihat Jataka (Ch. I–XXVIII)",
        "author": "Varahamihira (c. 6th c. CE)",
        "translator": "N. Chidambaram Iyer, B.A., F.T.S.",
        "edition": "Thompson & Co. / Foster Press, Madras (with Bhattotpala commentary refs)",
        "tradition": "classical-crosscheck",
    },
    "SAR1": {
        "work": "Saravali, Vol. I (Ch. 1–26)",
        "author": "Kalyana Varma (c. 6th c. CE)",
        "translator": "R. Santhanam",
        "edition": "Ranjan Publications, New Delhi (Book pp. 1–360)",
        "tradition": "classical-crosscheck",
    },
    "SAR2": {
        "work": "Saravali, Vol. II (Ch. 27–55)",
        "author": "Kalyana Varma (c. 6th c. CE)",
        "translator": "R. Santhanam",
        "edition": "Ranjan Publications, New Delhi (Book pp. 361–846)",
        "tradition": "classical-crosscheck",
    },
    "JP1": {
        "work": "Jataka Parijata, Vol. I (Adhyayas I–IX)",
        "author": "Vaidyanatha Dikshita (c. 1425–1450 CE)",
        "translator": "V. Subrahmanya Sastri, B.A.",
        "edition": "V. B. Soobbiah & Sons, Bangalore (Vol. I)",
        "tradition": "classical-crosscheck",
    },
    "JP2": {
        "work": "Jataka Parijata, Vol. II (Adhyayas X–XVIII)",
        "author": "Vaidyanatha Dikshita (c. 1425–1450 CE)",
        "translator": "V. Subrahmanya Sastri, B.A.",
        "edition": "V. B. Soobbiah & Sons, Bangalore (Vol. II)",
        "tradition": "classical-crosscheck",
    },
    "PHALA": {
        "work": "Phaladeepika (Ch. 1–28)",
        "author": "Mantreswara (13th c. CE)",
        "translator": "Dr. G. S. Kapoor / V. Subrahmanya Sastri",
        "edition": "Ranjan Publications, New Delhi (English translation & notes)",
        "tradition": "classical-crosscheck",
    },
    "BHR": {
        "work": "Bhrigu-Samhita Phalit-Darpan (Phalit-Prakash)",
        "author": "Traditional Bhrigu compilation",
        "translator": "Rajesh Dixit (compiler & commentator)",
        "edition": "638 pp., 3 Khandas, 1,635 Kundali case entries",
        "tradition": "bhrigu",
    },
}

APPROVED_BOOKS = tuple(code for code, _, _ in SOURCES)

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
    "get", "have", "how", "i", "if", "in", "is", "it", "me", "my", "mine", "of", "on", "or",
    "should", "suit", "suits", "best", "that", "the", "their", "this", "to", "what", "when",
    "where", "which", "who", "will", "with", "would", "effect", "effects", "result", "results",
    "chapter", "sloka", "verse", "about", "tell", "give", "show", "likely", "going",
}

# Devanagari -> canonical Jyotish Latin vocabulary so Devanagari queries resolve directly.
DEVANAGARI_LEXICON: dict[str, list[str]] = {
    "लग्न": ["lagna", "ascendant", "tanu"],
    "चन्द्र": ["chandra", "moon"],
    "चंद्र": ["chandra", "moon"],
    "सूर्य": ["surya", "sun"],
    "मंगल": ["mangala", "mars", "kuja"],
    "कुज": ["kuja", "mars", "manglik"],
    "बुध": ["budha", "mercury"],
    "गुरु": ["guru", "jupiter", "brihaspati"],
    "बृहस्पति": ["brihaspati", "jupiter", "guru"],
    "शुक्र": ["shukra", "venus"],
    "शनि": ["shani", "saturn"],
    "राहु": ["rahu"],
    "केतु": ["ketu"],
    "भाव": ["bhava", "house"],
    "राशि": ["rasi", "sign"],
    "नवांश": ["navamsa", "ninth"],
    "दशमांश": ["dasamsa", "tenth", "profession"],
    "षष्ट्यंश": ["shashtiamsa"],
    "प्रथम": ["first", "tanu", "lagna"],
    "द्वितीय": ["second", "dhana", "wealth"],
    "तृतीय": ["third", "sahaja", "bhratri", "siblings"],
    "चतुर्थ": ["fourth", "sukha", "mother", "property"],
    "पंचम": ["fifth", "putra", "progeny", "children"],
    "षष्ठ": ["sixth", "satru", "roga", "enemies"],
    "सप्तम": ["seventh", "kalatra", "yuvati", "marriage", "spouse"],
    "अष्टम": ["eighth", "randhra", "ayus", "longevity"],
    "नवम": ["ninth", "dharma", "bhagya", "father", "fortune"],
    "दशम": ["tenth", "10th", "karma", "profession", "livelihood"],
    "एकादश": ["eleventh", "labha", "gains", "income"],
    "द्वादश": ["twelfth", "vyaya", "expenditure", "foreign"],
    "कर्म": ["karma", "10th", "tenth", "profession", "livelihood"],
    "आजीविका": ["livelihood", "profession", "karma", "10th", "occupation"],
    "व्यवसाय": ["profession", "livelihood", "trade", "commerce", "10th"],
    "नौकरी": ["service", "profession", "livelihood", "10th"],
    "विवाह": ["vivaha", "marriage", "kalatra", "7th", "spouse", "wife"],
    "कलत्र": ["kalatra", "7th", "marriage", "wife", "spouse"],
    "उपपद": ["upapada", "marriage", "spouse"],
    "धन": ["dhana", "wealth", "2nd", "11th", "gains"],
    "लाभ": ["labha", "gains", "11th", "wealth"],
    "संतान": ["putra", "progeny", "children", "5th"],
    "पुत्र": ["putra", "progeny", "children", "5th"],
    "शिक्षा": ["vidya", "education", "learning", "4th", "5th"],
    "विद्या": ["vidya", "learning", "education", "4th", "5th"],
    "संपत्ति": ["property", "landed", "sukha", "4th", "house"],
    "भूमि": ["landed", "property", "4th", "sukha"],
    "वाहन": ["conveyance", "vehicles", "4th", "sukha"],
    "माता": ["mother", "matri", "4th", "sukha"],
    "पिता": ["father", "pitru", "9th", "10th", "sun"],
    "भ्राता": ["bhratri", "sahaja", "brothers", "siblings", "3rd"],
    "विदेश": ["foreign", "distant", "country", "12th", "9th", "travel"],
    "यात्रा": ["journey", "travel", "foreign", "3rd", "9th", "12th"],
    "दशा": ["dasa", "mahadasa", "antardasa", "vimsottari"],
    "महादशा": ["mahadasa", "dasa", "vimsottari"],
    "अन्तर्दशा": ["antardasa", "bhukti", "vimsottari"],
    "अंतर्दशा": ["antardasa", "bhukti", "vimsottari"],
    "विंशोत्तरी": ["vimsottari", "mahadasa", "antardasa"],
    "नारायण": ["narayana", "chara", "rasi", "dasa"],
    "चर": ["chara", "rasi", "dasa"],
    "गोचर": ["gochara", "transit", "transits", "vedha"],
    "अस्त": ["astangata", "combust", "combustion", "rays"],
    "अस्तंगत": ["astangata", "combust", "combustion", "orbs"],
    "वक्री": ["retrograde", "vakra", "cheshta"],
    "नीचभंग": ["neechabhanga", "debilitation", "cancellation"],
    "राजयोग": ["rajayoga", "raja", "kingship", "kendra", "trikona"],
    "षड्बल": ["shadbala", "strength", "rupa", "virupas"],
    "अष्टकवर्ग": ["ashtakavarga", "bindus", "rekhas"],
    "शांति": ["shanti", "remedies", "mantra", "dana"],
    "उपाय": ["shanti", "remedies", "mantra", "propitiation"],
    "मोक्ष": ["moksha", "emancipation", "pravrajya", "asceticism"],
    "संन्यास": ["pravrajya", "asceticism", "renunciation"],
    "स्वास्थ्य": ["health", "disease", "roga", "6th", "arishta"],
    "रोग": ["roga", "disease", "6th", "8th"],
    "कुंडली": ["horoscope", "lagna", "bhava"],
    "मिलान": ["compatibility", "marriage", "kalatra", "7th"],
}

# English/Sanskrit query aliases (fixes spelling variants + everyday user phrasing).
TERM_SYNONYMS: dict[str, list[str]] = {
    "career": ["profession", "livelihood", "karmabhava", "10th"],
    "job": ["profession", "livelihood", "service", "10th"],
    "work": ["profession", "livelihood", "10th"],
    "promoted": ["profession", "10th", "elevation", "rajayoga"],
    "promotion": ["profession", "10th", "elevation", "rajayoga"],
    "profession": ["livelihood", "karmabhava", "10th"],
    "livelihood": ["profession", "karmabhava", "10th"],
    "karma": ["10th", "karmabhava", "profession"],
    "business": ["trade", "commerce", "livelihood", "profession", "10th"],
    "entrepreneur": ["trade", "commerce", "independent", "livelihood"],
    "marriage": ["kalatra", "7th", "wife", "spouse", "marital"],
    "married": ["marriage", "kalatra", "7th", "marital"],
    "spouse": ["wife", "husband", "kalatra", "7th", "marital"],
    "partner": ["kalatra", "7th", "marital", "spouse"],
    "relationship": ["kalatra", "7th", "marital", "upapada"],
    "divorce": ["separation", "loss", "marital", "kalatra", "7th"],
    "breakup": ["separation", "kalatra", "7th", "upapada"],
    "remarriage": ["plurality", "marriages", "kalatra", "7th"],
    "kalatra": ["7th", "marriage", "marital", "wife"],
    "vivaha": ["marriage", "marital", "kalatra", "7th"],
    "upapada": ["marital", "wife", "12th"],
    "money": ["wealth", "dhana", "gains", "2nd", "11th"],
    "wealth": ["dhana", "dhanabhava", "gains", "2nd", "11th"],
    "finance": ["wealth", "dhana", "2nd", "11th", "loss"],
    "income": ["gains", "labha", "11th", "wealth"],
    "debt": ["debts", "6th", "loss", "daridra"],
    "dhana": ["wealth", "2nd", "11th"],
    "labha": ["gains", "11th", "wealth"],
    "abroad": ["foreign", "country", "distant", "12th", "9th"],
    "relocate": ["foreign", "country", "residence", "12th", "4th"],
    "relocation": ["foreign", "country", "residence", "12th", "4th"],
    "settle": ["residence", "country", "4th", "12th"],
    "foreign": ["country", "distant", "12th", "livelihood"],
    "property": ["landed", "sukhabhava", "4th", "houses", "conveyances"],
    "home": ["houses", "landed", "sukhabhava", "4th"],
    "vehicle": ["conveyances", "vehicles", "4th", "sukhabhava"],
    "education": ["learning", "vidya", "sukhabhava", "4th", "5th"],
    "study": ["learning", "sastras", "4th", "5th"],
    "children": ["progeny", "putra", "putrabhava", "5th", "sons"],
    "child": ["progeny", "putra", "5th"],
    "mother": ["matri", "sukhabhava", "4th", "moon"],
    "father": ["pitru", "paternal", "9th", "10th", "sun"],
    "parents": ["mother", "father", "4th", "9th", "paternal"],
    "sibling": ["brothers", "sisters", "bhratribhava", "sahaja", "3rd"],
    "siblings": ["brothers", "sisters", "bhratribhava", "sahaja", "3rd"],
    "brother": ["bhratribhava", "sahaja", "coborn", "3rd"],
    "sister": ["bhratribhava", "sahaja", "coborn", "3rd"],
    "dasha": ["dasa", "vimsottari", "mahadasa", "antardasa"],
    "dasa": ["vimsottari", "mahadasa", "antardasa"],
    "vimshottari": ["vimsottari", "mahadasa", "antardasa"],
    "bhukti": ["antardasa", "mahadasa"],
    "antardasha": ["antardasa", "bhukti"],
    "mahadasha": ["mahadasa", "dasa"],
    "narayana": ["chara", "rasi", "dasa", "paka", "bhoga"],
    "gochara": ["transit", "transits", "vedha"],
    "transit": ["transits", "gochara", "vedha"],
    "combust": ["combustion", "astangata", "rays", "orbs"],
    "combustion": ["astangata", "combust", "orbs"],
    "astangata": ["combustion", "combust", "orbs"],
    "navamsha": ["navamsa"],
    "dashamsha": ["dasamsa", "10th"],
    "dasamsa": ["10th", "profession", "varga"],
    "neechabhanga": ["debilitation", "cancellation", "rajayoga"],
    "rajayoga": ["kingship", "sovereignty", "kendra", "trikona"],
    "bhanga": ["rajayogabhanga", "cancellation", "obstruction", "futile"],
    "remedy": ["shanti", "remedies", "mantra", "dana"],
    "remedies": ["shanti", "mantra", "havan", "dana"],
    "spiritual": ["moksha", "emancipation", "pravrajya", "asceticism"],
    "spirituality": ["moksha", "emancipation", "pravrajya", "asceticism"],
    "compatibility": ["marital", "kalatra", "7th", "moon", "nakshatra"],
}

# Simple Devanagari syllable transliteration fallback for words outside DEVANAGARI_LEXICON.
_DEVA_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v",
    "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
_DEVA_VOWEL = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
}
_DEVA_MATRA = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "m", "ः": "h", "ँ": "n",
}
_VIRAMA = "्"

# OCR corruption signatures (catches garbled scans like SAR2:L000621 without touching clean math/sanskrit).
_OCR_DIGIT_IN_WORD = re.compile(r"\b[A-Za-z]+[0-9]+[A-Za-z]+\b")
_OCR_GARBLE_TOKEN = re.compile(
    r"(?:\b(?:thc|ttre|anrt|rratlve|wiII|wlll|w1ll|stren9th|oc\.cuples|cpntfadlctory|"
    r"llbidtnous|cllgestlvc|dlgcstlve|frrirrl|attrtbute|accordlng|shotrlcl|l44rs|"
    r"marrta4ps|de8th|c10thes|po5thon|exalta6on|min1ster|min1stership)\b|"
    r"[A-Za-z]+\][A-Za-z]+|[A-Za-z]+\^[A-Za-z]+|\b[Il1]['`][a-z]{2,}\b)"
)
_PAGE_META_LINE = re.compile(
    r"^[*_ ]*(?:Book Pages?|PDF Pages?|Shlokas?|Slokas?|Verses?|Chapters?|Scope|Author|Translator|Edition)\b",
    re.I,
)
_NAV_HEADING = re.compile(
    r"table of contents|descriptive contents|preface|prolegomena|editorial|errata|"
    r"index synthesis|directory|glossary|structural overview|authorial identity|"
    r"translator.s introduction|foundational philosophy|note on south indian",
    re.I,
)
_EXAMPLE_HEADING = re.compile(
    r"worked (?:horoscopic|mathematical) example|illustrative chart|kundali\s*#?\d+|sample chart",
    re.I,
)
_SUMMARY_HEADING = re.compile(
    r"conceptual synthesis|executive .*overview|master architecture|overview of the text",
    re.I,
)
_EXCEPTION_HEADING = re.compile(
    r"\b(?:bhanga|cancellation|exception|obstruction|vedha|combust|astangata|afflict|annihilation|nasa|neutraliz|counter)\b",
    re.I,
)


def transliterate_devanagari(word: str) -> str:
    out: list[str] = []
    n = len(word)
    for i, ch in enumerate(word):
        if ch in _DEVA_CONS:
            out.append(_DEVA_CONS[ch])
            nxt = word[i + 1] if i + 1 < n else ""
            if nxt != _VIRAMA and nxt not in _DEVA_MATRA and i + 1 < n:
                out.append("a")
        elif ch in _DEVA_VOWEL:
            out.append(_DEVA_VOWEL[ch])
        elif ch in _DEVA_MATRA:
            out.append(_DEVA_MATRA[ch])
    return "".join(out)


def _strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def detect_ocr_damage(text: str) -> tuple[int, list[str]]:
    """Return `(ocr_score, sample_tokens)` measuring unresolved OCR damage in a chunk."""
    # Strip LaTeX math `$...$` and fenced code blocks before scanning for OCR noise.
    scrubbed = re.sub(r"```.*?```", " ", text, flags=re.S)
    scrubbed = re.sub(r"\$[^$\n]+\$", " ", scrubbed)
    hits: list[str] = []
    for m in _OCR_DIGIT_IN_WORD.finditer(scrubbed):
        tok = m.group(0)
        # Allow legitimate domain identifiers like A12, D60, H10, V4
        if re.fullmatch(r"[ADHLVQ]\d+[a-z]?", tok):
            continue
        hits.append(tok)
    for m in _OCR_GARBLE_TOKEN.finditer(scrubbed):
        hits.append(m.group(0))
    # Deduplicate order-preserving for sample list while keeping total count as score
    samples: list[str] = []
    for h in hits:
        if h not in samples:
            samples.append(h)
    return len(hits), samples[:8]


def _extract_citation_fields(heading: str, text: str) -> dict[str, str | None]:
    chapter = None
    cm = re.search(r"\b((?:Chapter|Adhyaya)s?\s+[0-9IVXLCDM]+(?:[–-][0-9IVXLCDM]+)?(?:\s*:\s*[^>|]+)?)", heading, re.I)
    if cm:
        chapter = cm.group(1).strip()
    verses = None
    vm = re.search(
        r"\b((?:Shlokas?|Slokas?|Verses?|Stanzas?|v\.)\s*[0-9]+(?:\s*[–.,& -]\s*[0-9]+)*)",
        heading + "\n" + "\n".join(text.splitlines()[:4]),
        re.I,
    )
    if vm:
        verses = vm.group(1).strip()
    book_pages = None
    pm = re.search(r"(?:Book\s+)?Pages?\s*[:*]?\s*\*?\*?\s*([0-9]+(?:[–-][0-9]+)?)", text[:500], re.I)
    if pm:
        book_pages = pm.group(1).strip()
    pdf_pages = None
    ppm = re.search(r"PDF\s+Pages?\s*[:*]?\s*\*?\*?\s*([0-9]+(?:[–-][0-9]+)?)", text[:500], re.I)
    if ppm:
        pdf_pages = ppm.group(1).strip()
    return {
        "chapter": chapter,
        "verses": verses,
        "book_pages": book_pages,
        "pdf_pages": pdf_pages,
    }


def _extract_table_headers(lines: list[str]) -> list[str]:
    """Extract Markdown table header lines (`| Col1 | Col2 |`) appearing in `lines`."""
    headers: list[str] = []
    for idx in range(len(lines) - 1):
        cur = lines[idx].strip()
        nxt = lines[idx + 1].strip()
        if cur.startswith("|") and cur.endswith("|") and re.match(r"^\|\s*:?-+[:\s|-]*\|$", nxt):
            if cur not in headers:
                headers.append(cur)
    return headers


def is_metadata_only_line(line: str) -> bool:
    s = line.strip()
    if not s or s in ("---", "***", "___"):
        return True
    if _PAGE_META_LINE.match(s) and "|" in s and len(s) < 220:
        return True
    if re.fullmatch(
        r"[*_ ()A-Za-z0-9.,:;–—/|&-]*\b(?:Book Pages?|PDF Pages?|Shlokas?|Slokas?|Chapters?)\s*:\s*[*_ 0-9–—-]+[*_ ()A-Za-z0-9.,:;–—/|&-]*",
        s, re.I,
    ) and len(s) < 200:
        return True
    return False


def classify_passage(
    code: str,
    heading: str,
    text: str,
    verified_ids: set[str],
    chunk_id: str,
) -> dict[str, Any]:
    """Classify a chunk into passage_class, verification_status, anchorable, and OCR stats."""
    raw_lines = text.splitlines()
    body_lines = [ln.strip() for ln in raw_lines if ln.strip() and not ln.lstrip().startswith("#")]
    substantive_lines = [ln for ln in body_lines if not is_metadata_only_line(ln)]
    leaf = heading.rsplit(" > ", 1)[-1]
    ocr_score, ocr_samples = detect_ocr_damage(text)

    if not body_lines:
        return {
            "passage_class": "heading_only",
            "verification_status": "navigation_only",
            "anchorable": 0,
            "ocr_score": 0,
            "ocr_samples": [],
        }
    if not substantive_lines or _NAV_HEADING.search(leaf) or _NAV_HEADING.search(heading):
        return {
            "passage_class": "metadata_only",
            "verification_status": "navigation_only",
            "anchorable": 0,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }
    if substantive_lines[0].startswith("*(") and re.search(r"reconstructed from", substantive_lines[0], re.I):
        return {
            "passage_class": "reconstruction",
            "verification_status": "reconstructed",
            "anchorable": 0,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }
    if ocr_score >= 3:
        return {
            "passage_class": "unresolved_ocr",
            "verification_status": "unresolved_ocr",
            "anchorable": 0,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }
    if code == "BHR" or _EXAMPLE_HEADING.search(leaf):
        return {
            "passage_class": "worked_example",
            "verification_status": "verified_edition" if chunk_id in verified_ids else "worked_example",
            "anchorable": 1 if code == "BHR" else 0,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }
    # Pure commentary check
    non_comm = [
        ln for ln in substantive_lines
        if not ln.startswith(">") and not re.match(r"^[*_ ]*(?:commentary|translator.s note|editor.s note)\b", ln, re.I)
    ]
    if not non_comm or re.search(r"^(?:commentary|translator.s note|editor.s note)\b", leaf, re.I):
        return {
            "passage_class": "commentary",
            "verification_status": "commentary_only",
            "anchorable": 0,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }
    if _SUMMARY_HEADING.search(leaf):
        table_lines = sum(1 for ln in non_comm if ln.startswith("|") and ln.endswith("|"))
        pclass = "table_rule" if table_lines >= 4 else "editorial_summary"
        vstat = "verified_edition" if chunk_id in verified_ids else "editorial_summary"
        return {
            "passage_class": pclass,
            "verification_status": vstat,
            "anchorable": 1,
            "ocr_score": ocr_score,
            "ocr_samples": ocr_samples,
        }

    table_lines = sum(1 for ln in non_comm if ln.startswith("|") and ln.endswith("|"))
    pclass = "table_rule" if table_lines >= 4 and table_lines >= len(non_comm) // 2 else "attributed_rule"
    vstat = "verified_edition" if chunk_id in verified_ids else "attributed_unverified"
    return {
        "passage_class": pclass,
        "verification_status": vstat,
        "anchorable": 1,
        "ocr_score": ocr_score,
        "ocr_samples": ocr_samples,
    }


def load_verified_rules() -> dict[str, dict[str, Any]]:
    if not VERIFIED_RULES_PATH.is_file():
        return {}
    try:
        data = json.loads(VERIFIED_RULES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rules = data.get("rules") if isinstance(data, dict) else []
    out: dict[str, dict[str, Any]] = {}
    for row in rules or ():
        if isinstance(row, dict) and isinstance(row.get("ref_id"), str):
            out.setdefault(row["ref_id"], row)
    # Also index each rule under its legacy redirect key(s) so callers that
    # still cite the original (redirect) reference id resolve to the same rule.
    # get_chunk transparently resolves legacy keys to anchorable targets, so the
    # rule's ref_id is the target; map every legacy key pointing at that target
    # back to the rule.
    try:
        meta = load_corpus_metadata()
        redirects = (meta or {}).get("legacy_citation_redirects") or {}
        by_target: dict[str, list[str]] = {}
        for key, target in redirects.items():
            if isinstance(target, dict):
                t = target.get("default")
            else:
                t = target
            if isinstance(t, str):
                by_target.setdefault(t, []).append(key)
        for ref_id, row in list(out.items()):
            for legacy in by_target.get(ref_id, []):
                out.setdefault(legacy, row)
    except Exception:
        pass
    return out


def load_corpus_metadata() -> dict[str, Any]:
    if not CORPUS_META_PATH.is_file():
        return {}
    try:
        return json.loads(CORPUS_META_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _fast_stat_signature() -> str:
    """Sub-millisecond stat signature across references/*.md and verified_rules.json."""
    entries = []
    for path in sorted(SOURCE_DIR.glob("*.md")):
        st = path.stat()
        entries.append((path.name, st.st_size, st.st_mtime_ns))
    if VERIFIED_RULES_PATH.is_file():
        st = VERIFIED_RULES_PATH.stat()
        entries.append(("__verified_rules__", st.st_size, st.st_mtime_ns))
    entries.append(("__schema__", INDEX_SCHEMA_VERSION, 0))
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def source_manifest() -> list[dict[str, Any]]:
    rows = []
    for code, filename, title in SOURCES:
        path = SOURCE_DIR / filename
        if not path.is_file():
            raise FileNotFoundError(f"Missing reference text: {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        ed = BOOK_EDITIONS.get(code, {})
        rows.append({
            "code": code, "file": filename, "title": title,
            "sha256": digest, "bytes": path.stat().st_size,
            "author": ed.get("author"), "translator": ed.get("translator"),
            "edition": ed.get("edition"), "tradition": ed.get("tradition"),
        })
    known = {filename for _, filename, _ in SOURCES}
    for path in sorted(SOURCE_DIR.glob("*.md")):
        if path.name in known:
            continue
        code = re.sub(r"[^A-Z0-9]", "", path.stem.upper())[:16] or "BOOK"
        preferred = {"phaladeepika": "PHALA", "phaladipika": "PHALA",
                     "jatakaparijata": "JP", "jatakaparijitha": "JP"}
        code = next((value for prefix, value in preferred.items() if code.lower().startswith(prefix)), code)
        if any(row["code"] == code for row in rows):
            code = f"{code[:15]}{hashlib.sha256(path.name.encode()).hexdigest()[:8].upper()}"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append({"code": code, "file": path.name, "title": path.stem, "sha256": digest, "bytes": path.stat().st_size})
    return rows


def manifest_signature(manifest: list[dict[str, Any]]) -> str:
    vr_sha = hashlib.sha256(VERIFIED_RULES_PATH.read_bytes()).hexdigest() if VERIFIED_RULES_PATH.is_file() else ""
    payload = {"schema": INDEX_SCHEMA_VERSION, "manifest": manifest, "verified_rules_sha256": vr_sha}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


_SESSION_INDEX_CACHE: dict[str, tuple[str, int, int]] = {}


def invalidate_session_cache() -> None:
    """Clear in-process verified index generation cache (used for cold-start benchmarks & tests)."""
    _SESSION_INDEX_CACHE.clear()


def current_index_count(db_path: Path, manifest: list[dict[str, Any]] | None = None) -> int:
    if not db_path.is_file():
        return 0
    db_key = str(db_path.resolve())
    fast_sig = _fast_stat_signature() if manifest is None else None
    if fast_sig is not None:
        db_mtime = db_path.stat().st_mtime_ns
        cached = _SESSION_INDEX_CACHE.get(db_key)
        if cached and cached[0] == fast_sig and cached[1] == db_mtime:
            return cached[2]
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            schema = conn.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
            if not schema or schema[0] != INDEX_SCHEMA_VERSION:
                return 0
            if manifest is None:
                stat_row = conn.execute("SELECT value FROM meta WHERE key='stat_signature'").fetchone()
                if stat_row and stat_row[0] == fast_sig:
                    count = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
                    _SESSION_INDEX_CACHE[db_key] = (fast_sig, db_path.stat().st_mtime_ns, count)
                    return count
                manifest = source_manifest()
            old = conn.execute("SELECT value FROM meta WHERE key='signature'").fetchone()
            if old and old[0] == manifest_signature(manifest):
                count = int(conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])
                _SESSION_INDEX_CACHE[db_key] = (_fast_stat_signature(), db_path.stat().st_mtime_ns, count)
                return count
    except sqlite3.Error:
        pass
    _SESSION_INDEX_CACHE.pop(db_key, None)
    return 0


def parse_chunks(code: str, title: str, path: Path, *, verified_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Split at Markdown headings (keeping exact immutable :L000000 IDs), classify passages,
    preserve active Markdown table headers, and build parent/child/exception navigation links."""
    vset = verified_ids if verified_ids is not None else set(load_verified_rules())
    lines = path.read_text(encoding="utf-8").splitlines()
    heading_stack: dict[int, str] = {}
    id_stack: dict[int, str] = {}
    chunks: list[dict[str, Any]] = []
    current_lines: list[str] = []
    current_heading = title
    current_level = 1
    current_start = 1

    def flush(end_line: int) -> None:
        nonlocal current_lines, current_start
        if not current_lines:
            return
        parts: list[tuple[int, list[str], str | None]] = []
        part: list[str] = []
        part_start = current_start
        size = 0
        active_table_header: str | None = None
        for offset, line in enumerate(current_lines):
            line_no = current_start + offset
            s = line.strip()
            if s.startswith("|") and s.endswith("|"):
                if (part and part[-1].strip().startswith("|")
                        and re.match(r"^\|\s*:?-+[:\s|-]*\|$", s)):
                    active_table_header = part[-1].strip()
            elif s and not s.startswith("|"):
                active_table_header = None
            part.append(line)
            size += len(line) + 1
            if size >= 7000 and not s:
                parts.append((part_start, part, active_table_header))
                part = []
                part_start = line_no + 1
                size = 0
        if part:
            parts.append((part_start, part, active_table_header))

        inherited_header: str | None = None
        for idx, (start, part_lines, carry_header) in enumerate(parts):
            txt = "\n".join(part_lines).strip()
            if not txt:
                continue
            cid = f"{code}:L{start:06d}"
            if idx == 0:
                id_stack[current_level] = cid
                for deeper in list(id_stack):
                    if deeper > current_level:
                        del id_stack[deeper]
            parent_levels = [lv for lv in sorted(id_stack) if lv < current_level]
            parent_id = id_stack[parent_levels[-1]] if parent_levels else None

            tbl_headers = _extract_table_headers(part_lines)
            # If a continuation chunk starts mid-table without repeating the header line, carry it!
            first_nonempty = next((ln.strip() for ln in part_lines if ln.strip()), "")
            if not tbl_headers and inherited_header and first_nonempty.startswith("|"):
                tbl_headers = [inherited_header]
            if tbl_headers:
                inherited_header = tbl_headers[-1]
            elif carry_header:
                inherited_header = carry_header

            cls = classify_passage(code, current_heading, txt, vset, cid)
            cit = _extract_citation_fields(current_heading, txt)
            chunks.append({
                "id": cid,
                "code": code,
                "source": title,
                "heading": current_heading,
                "heading_level": current_level,
                "line_start": start,
                "line_end": start + len(part_lines) - 1,
                "text": txt,
                "content_sha256": hashlib.sha256(txt.encode("utf-8")).hexdigest(),
                "passage_class": cls["passage_class"],
                "verification_status": cls["verification_status"],
                "anchorable": cls["anchorable"],
                "ocr_score": cls["ocr_score"],
                "ocr_samples": cls["ocr_samples"],
                "chapter": cit["chapter"],
                "verses": cit["verses"],
                "book_pages": cit["book_pages"],
                "pdf_pages": cit["pdf_pages"],
                "table_headers": tbl_headers,
                "parent_id": parent_id,
                "child_ids": [],
                "prev_id": None,
                "next_id": None,
                "exception_ids": [],
            })
        current_lines = []

    for line_no, line in enumerate(lines, 1):
        match = re.match(r"^(#{1,4})\s+(.+?)\s*$", line)
        if match:
            flush(line_no - 1)
            level = len(match.group(1))
            heading_stack[level] = match.group(2).strip()
            for deeper in list(heading_stack):
                if deeper > level:
                    del heading_stack[deeper]
            current_heading = " > ".join(heading_stack[k] for k in sorted(heading_stack))
            current_level = level
            current_start = line_no
            current_lines = [line]
        else:
            if not current_lines:
                current_start = line_no
            current_lines.append(line)
    flush(len(lines))

    # Populate prev/next, eligible descendant children, and chapter-local exception links
    by_id = {c["id"]: c for c in chunks}
    chapter_exceptions: dict[str, list[str]] = {}
    for i, c in enumerate(chunks):
        if i > 0:
            c["prev_id"] = chunks[i - 1]["id"]
        if i + 1 < len(chunks):
            c["next_id"] = chunks[i + 1]["id"]
        # Bubble anchorable descendant IDs up to enclosing parent/navigation headings
        if c["anchorable"] and c["passage_class"] in ("attributed_rule", "table_rule", "worked_example"):
            cur_parent = c["parent_id"]
            while cur_parent and cur_parent in by_id:
                pnode = by_id[cur_parent]
                if len(pnode["child_ids"]) < 12 and c["id"] not in pnode["child_ids"]:
                    pnode["child_ids"].append(c["id"])
                cur_parent = pnode["parent_id"]
        # Propagate chapter page numbers from metadata parent when child omits them
        if not c["book_pages"] and c["parent_id"] and c["parent_id"] in by_id:
            c["book_pages"] = by_id[c["parent_id"]].get("book_pages")
            c["pdf_pages"] = c["pdf_pages"] or by_id[c["parent_id"]].get("pdf_pages")
        chap_key = c.get("chapter") or c["heading"].split(" > ", 2)[1] if " > " in c["heading"] else c["heading"]
        if c["anchorable"] and _EXCEPTION_HEADING.search(c["heading"]):
            chapter_exceptions.setdefault(chap_key, []).append(c["id"])

    for c in chunks:
        chap_key = c.get("chapter") or c["heading"].split(" > ", 2)[1] if " > " in c["heading"] else c["heading"]
        ex_ids = [eid for eid in chapter_exceptions.get(chap_key, ()) if eid != c["id"]][:6]
        c["exception_ids"] = ex_ids

    return chunks


def build_index(db_path: Path = DEFAULT_DB, quiet: bool = False, *, force: bool = False) -> dict[str, Any]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if not force:
        count = current_index_count(db_path, manifest=None)
        if count:
            return {"status": "current", "chunks": count, "database": str(db_path)}

    manifest = source_manifest()
    signature = manifest_signature(manifest)
    if not force:
        count = current_index_count(db_path, manifest=manifest)
        if count:
            # Refresh fast stat signature if contents matched
            with closing(sqlite3.connect(db_path)) as conn:
                conn.execute("INSERT OR REPLACE INTO meta VALUES ('stat_signature',?)", (_fast_stat_signature(),))
                conn.commit()
            return {"status": "current", "chunks": count, "database": str(db_path)}

    verified_ids = set(load_verified_rules())
    fd, name = tempfile.mkstemp(prefix=f".{db_path.name}-", suffix=".tmp", dir=db_path.parent)
    os.close(fd)
    tmp = Path(name)
    conn = sqlite3.connect(tmp)
    total = 0
    class_counts: dict[str, int] = {}
    try:
        conn.executescript("""
            CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE documents(
                code TEXT PRIMARY KEY, file TEXT, title TEXT, sha256 TEXT, bytes INTEGER,
                author TEXT, translator TEXT, edition TEXT, tradition TEXT
            );
            CREATE TABLE chunks(
                id TEXT PRIMARY KEY, code TEXT, source TEXT, heading TEXT,
                line_start INTEGER, line_end INTEGER, text TEXT,
                content_sha256 TEXT, passage_class TEXT, verification_status TEXT,
                anchorable INTEGER, ocr_score INTEGER, ocr_samples TEXT,
                chapter TEXT, verses TEXT, book_pages TEXT, pdf_pages TEXT,
                table_headers TEXT, parent_id TEXT, child_ids TEXT,
                prev_id TEXT, next_id TEXT, exception_ids TEXT
            );
            CREATE INDEX chunks_code_line ON chunks(code, line_start);
            CREATE INDEX chunks_class ON chunks(passage_class, anchorable);
            CREATE VIRTUAL TABLE chunks_fts USING fts5(
                id UNINDEXED, heading, text, tokenize='unicode61 remove_diacritics 2'
            );
        """)
        for doc in manifest:
            path = SOURCE_DIR / doc["file"]
            chunks = parse_chunks(doc["code"], doc["title"], path, verified_ids=verified_ids)
            conn.execute(
                "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
                (doc["code"], doc["file"], doc["title"], doc["sha256"], doc["bytes"],
                 doc.get("author"), doc.get("translator"), doc.get("edition"), doc.get("tradition")),
            )
            for c in chunks:
                pclass = c["passage_class"]
                class_counts[pclass] = class_counts.get(pclass, 0) + 1
                conn.execute(
                    "INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        c["id"], c["code"], c["source"], c["heading"],
                        c["line_start"], c["line_end"], c["text"],
                        c["content_sha256"], pclass, c["verification_status"],
                        c["anchorable"], c["ocr_score"], json.dumps(c["ocr_samples"], ensure_ascii=False),
                        c["chapter"], c["verses"], c["book_pages"], c["pdf_pages"],
                        json.dumps(c["table_headers"], ensure_ascii=False),
                        c["parent_id"], json.dumps(c["child_ids"]),
                        c["prev_id"], c["next_id"], json.dumps(c["exception_ids"]),
                    ),
                )
                fts_text = c["text"]
                if c["table_headers"]:
                    fts_text = "\n".join(c["table_headers"]) + "\n" + fts_text
                conn.execute(
                    "INSERT INTO chunks_fts(id, heading, text) VALUES (?,?,?)",
                    (c["id"], f'{c["code"]} {_strip_diacritics(c["heading"])}', _strip_diacritics(fts_text)),
                )
            total += len(chunks)
            if not quiet:
                print(f"Indexed {doc['code']}: {len(chunks)} sections")
        conn.execute("INSERT INTO meta VALUES ('signature',?)", (signature,))
        conn.execute("INSERT INTO meta VALUES ('stat_signature',?)", (_fast_stat_signature(),))
        conn.execute("INSERT INTO meta VALUES ('schema',?)", (INDEX_SCHEMA_VERSION,))
        conn.execute("INSERT INTO meta VALUES ('class_counts',?)", (json.dumps(class_counts, sort_keys=True),))
        conn.commit()
        conn.close()
        os.replace(tmp, db_path)
    except Exception:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    return {"status": "built", "chunks": total, "class_counts": class_counts, "database": str(db_path)}


def _extract_raw_tokens(query: str) -> list[str]:
    """Extract ASCII, IAST-diacritic, and Devanagari tokens without dropping Indic scripts."""
    tokens: list[str] = []
    # 1. Devanagari sequences (including combining vowel signs / virama / anusvara)
    for m in re.finditer(r"[\u0900-\u097F]+", query):
        deva = m.group(0)
        if deva in DEVANAGARI_LEXICON:
            tokens.extend(DEVANAGARI_LEXICON[deva])
        else:
            # Try stem without trailing matra/halant, else transliterate
            matched = False
            for k, vals in DEVANAGARI_LEXICON.items():
                if len(k) >= 3 and deva.startswith(k):
                    tokens.extend(vals)
                    matched = True
                    break
            if not matched:
                tr = transliterate_devanagari(deva)
                if len(tr) >= 2:
                    tokens.append(tr)
    # 2. Latin + IAST diacritic words
    folded = _strip_diacritics(query).lower()
    for word in re.findall(r"[a-z0-9_]+", folded):
        if len(word) < 2 or word in STOPWORDS:
            continue
        tokens.append(word)
    # Deduplicate preserving order
    out: list[str] = []
    for t in tokens:
        t = re.sub(r"[^a-z0-9_]", "", t.lower())
        if len(t) >= 2 and t not in STOPWORDS and t not in out:
            out.append(t)
    return out


def terms(query: str, *, expand: bool = False) -> list[str]:
    """Return normalized search terms (including Devanagari & IAST resolution, plus optional synonyms)."""
    primary = _extract_raw_tokens(query)
    if not expand:
        return primary[:18]
    expanded = list(primary)
    for tok in primary:
        for syn in TERM_SYNONYMS.get(tok, ()):
            if syn not in expanded:
                expanded.append(syn)
    return expanded[:24]


def make_snippet(text: str, query_terms: list[str], width: int = 1300, *, table_headers: list[str] | None = None) -> str:
    """Create a readable excerpt, preserving active Markdown column & row headers on table slices."""
    if len(text) <= width:
        snippet = text
    else:
        lower = text.lower()
        positions = [lower.find(term) for term in query_terms if lower.find(term) >= 0]
        center = min(positions) if positions else 0
        start = max(0, center - width // 4)
        end = min(len(text), start + width)
        start = max(0, end - width)
        if start > 0:
            line_start = text.rfind("\n", 0, start) + 1
            line_end = text.find("\n", start)
            cur_line = text[line_start: len(text) if line_end < 0 else line_end]
            if cur_line.lstrip().startswith("|"):
                center_line_start = text.rfind("\n", 0, center) + 1
                center_line_end = text.find("\n", center)
                center_line_end = len(text) if center_line_end < 0 else center_line_end
                start = center_line_start if text[center_line_start:center_line_end].lstrip().startswith("|") else line_start
                end = min(len(text), max(start + width, center_line_end))
            else:
                boundary = text.find("\n", start)
                if 0 <= boundary < start + 160:
                    start = boundary + 1
        if end < len(text):
            boundary = text.rfind("\n", max(start, end - 180), end)
            if boundary > start:
                end = boundary
        snippet = ("…\n" if start else "") + text[start:end].strip() + ("\n…" if end < len(text) else "")

    # If the excerpt starts mid-table without its column header row, prepend the table header!
    if table_headers:
        content_lines = [ln.strip() for ln in snippet.splitlines() if ln.strip() and ln.strip() != "…"]
        if content_lines and content_lines[0].startswith("|") and table_headers[0] not in snippet:
            col_count = max(1, table_headers[0].count("|") - 1)
            sep = "| " + " | ".join(["---"] * col_count) + " |"
            snippet = f"{table_headers[0]}\n{sep}\n{snippet}"
    return snippet


def _quality_adjustment(passage_class: str, verification_status: str, anchorable: int) -> float:
    """Rank bonus (more negative is better in FTS5 BM25 ordering) favoring verified classical rules."""
    bonus = 0.0
    if verification_status == "verified_edition":
        bonus -= 4.0
    if passage_class in ("attributed_rule", "table_rule"):
        bonus -= 2.5
    elif passage_class == "editorial_summary":
        bonus -= 0.5
    elif passage_class in ("heading_only", "metadata_only"):
        bonus += 8.0
    elif passage_class == "unresolved_ocr":
        bonus += 10.0
    elif passage_class in ("commentary", "reconstruction"):
        bonus += 6.0
    if not anchorable:
        bonus += 4.0
    return bonus


def search(
    query: str,
    *,
    books: list[str] | None = None,
    limit: int = 8,
    anchorable_only: bool = False,
    db_path: Path = DEFAULT_DB,
) -> list[dict[str, Any]]:
    build_index(db_path, quiet=True)
    primary_terms = terms(query, expand=False)
    expanded_terms = terms(query, expand=True)
    if not expanded_terms:
        raise ValueError("Search needs at least one meaningful word.")
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        candidates: dict[str, sqlite3.Row] = {}
        queries_to_run: list[str] = []
        if primary_terms:
            queries_to_run.append(" AND ".join(f'"{t}"*' for t in primary_terms[:8]))
        queries_to_run.append(" OR ".join(f'"{t}"*' for t in expanded_terms))

        for expression in queries_to_run:
            sql = """
                SELECT c.*, bm25(chunks_fts, 0.0, 3.0, 1.0) AS rank
                FROM chunks_fts f JOIN chunks c ON c.id=f.id
                WHERE chunks_fts MATCH ?
            """
            params: list[Any] = [expression]
            if anchorable_only:
                sql += " AND c.anchorable = 1"
            if books:
                normalized = [b.upper() for b in books]
                sql += " AND c.code IN (%s)" % ",".join("?" for _ in normalized)
                params.extend(normalized)
            sql += " ORDER BY rank LIMIT ?"
            params.append(max(limit * 8, 48))
            try:
                fetched = conn.execute(sql, params).fetchall()
            except sqlite3.OperationalError as exc:
                raise RuntimeError(f"Reference search failed: {exc}") from exc
            for r in fetched:
                rid = r["id"]
                if rid not in candidates or float(r["rank"]) < float(candidates[rid]["rank"]):
                    candidates[rid] = r

        output = []
        for row in candidates.values():
            text = str(row["text"])
            heading = str(row["heading"])
            hay = f"{heading.lower()}\n{text.lower()}"
            head_low = heading.lower()
            prim_cov = sum(1 for t in primary_terms if t in hay)
            exp_cov = sum(1 for t in expanded_terms if t in hay)
            head_hits = sum(1 for t in expanded_terms if t in head_low)
            pclass = row["passage_class"] or "attributed_rule"
            vstat = row["verification_status"] or "attributed_unverified"
            anch = int(row["anchorable"] or 0)
            tbl_headers = json.loads(row["table_headers"] or "[]")
            child_ids = json.loads(row["child_ids"] or "[]")
            ex_ids = json.loads(row["exception_ids"] or "[]")
            bm = float(row["rank"])
            composite = (
                bm
                - 2.2 * prim_cov
                - 1.35 * exp_cov
                - 1.6 * head_hits
                + _quality_adjustment(pclass, vstat, anch)
            )
            output.append({
                "id": row["id"],
                "book": row["code"],
                "source": row["source"],
                "heading": heading,
                "lines": [row["line_start"], row["line_end"]],
                "passage_class": pclass,
                "verification_status": vstat,
                "anchorable": bool(anch),
                "chapter": row["chapter"],
                "verses": row["verses"],
                "book_pages": row["book_pages"],
                "eligible_children": child_ids,
                "exception_ids": ex_ids,
                "matched_terms": prim_cov + exp_cov,
                "rank": round(composite, 5),
                "excerpt": make_snippet(text, expanded_terms, table_headers=tbl_headers),
            })
        output.sort(key=lambda r: (r["rank"], -r["matched_terms"]))
        return output[:limit]
    finally:
        conn.close()


def _hydrate_chunk_row(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for jkey in ("ocr_samples", "table_headers", "child_ids", "exception_ids"):
        raw = d.get(jkey)
        if isinstance(raw, str):
            try:
                d[jkey] = json.loads(raw)
            except ValueError:
                d[jkey] = []
    d["anchorable"] = bool(d.get("anchorable", 0))
    return d


def get_chunk(
    ref_id: str,
    context: int = 0,
    db_path: Path = DEFAULT_DB,
    *,
    descend_navigation: bool = False,
) -> dict[str, Any]:
    build_index(db_path, quiet=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM chunks WHERE id=?", (ref_id,)).fetchone()
        if not row:
            # Resolve legacy redirect keys (stale BPHS chunk boundaries) to their
            # current default target so old citations keep working transparently.
            cmeta = load_corpus_metadata()
            redirect = (cmeta.get("legacy_citation_redirects") or {}).get(ref_id)
            if isinstance(redirect, dict) and redirect.get("default"):
                ref_id = redirect["default"]
                row = conn.execute("SELECT * FROM chunks WHERE id=?", (ref_id,)).fetchone()
        if not row:
            raise KeyError(f"Unknown reference ID: {ref_id}")
        entries = conn.execute(
            "SELECT id, heading FROM chunks WHERE code=? ORDER BY line_start", (row["code"],)
        ).fetchall()
        index = next(i for i, entry in enumerate(entries) if entry["id"] == ref_id)
        first = last = index
        while first > 0 and entries[first - 1]["heading"] == row["heading"]:
            first -= 1
        while last + 1 < len(entries) and entries[last + 1]["heading"] == row["heading"]:
            last += 1
        lower = entries[max(0, first - context)]["id"]
        upper = entries[min(len(entries) - 1, last + context)]["id"]
        rows = conn.execute(
            "SELECT * FROM chunks WHERE code=? AND id BETWEEN ? AND ? ORDER BY line_start",
            (row["code"], lower, upper),
        ).fetchall()
        primary = _hydrate_chunk_row(row)
        # Keep `chunks` core fields stable while carrying classification & table headers
        chunks = [_hydrate_chunk_row(r) for r in rows]
        child_previews = []
        if descend_navigation and primary["child_ids"]:
            qmarks = ",".join("?" for _ in primary["child_ids"][:6])
            crows = conn.execute(
                f"SELECT id, heading, passage_class, verification_status, verses, book_pages FROM chunks WHERE id IN ({qmarks}) ORDER BY line_start",
                primary["child_ids"][:6],
            ).fetchall()
            child_previews = [dict(cr) for cr in crows]
        vrules = load_verified_rules()
        cmeta = load_corpus_metadata()
        redirect = (cmeta.get("legacy_citation_redirects") or {}).get(ref_id)
        return {
            "id": ref_id,
            "book": row["code"],
            "source": row["source"],
            "edition": BOOK_EDITIONS.get(row["code"], {}),
            "passage_class": primary["passage_class"],
            "verification_status": primary["verification_status"],
            "anchorable": primary["anchorable"],
            "navigation": {
                "parent_id": primary["parent_id"],
                "prev_id": primary["prev_id"],
                "next_id": primary["next_id"],
                "eligible_children": primary["child_ids"],
                "child_previews": child_previews,
                "exception_ids": primary["exception_ids"],
                "legacy_redirect": redirect,
            },
            "verified_rule": vrules.get(ref_id),
            "chunks": chunks,
        }
    finally:
        conn.close()


def lookup_rules(
    query: str,
    *,
    topic: str | None = None,
    phase: str | None = None,
    books: list[str] | None = None,
    tradition: str | None = None,
    verified_only: bool = False,
    include_exceptions: bool = True,
    limit: int = 6,
    db_path: Path = DEFAULT_DB,
) -> list[dict[str, Any]]:
    """Structured book-retrieval interface returning rule, frame, conditions, exceptions & edition anchor."""
    vrules = load_verified_rules()
    q_terms = set(terms(query, expand=True))
    book_set = {b.upper() for b in books} if books else None
    results: list[dict[str, Any]] = []

    # 1. Score curated verified edition rules first
    scored_verified: list[tuple[int, dict[str, Any]]] = []
    for ref_id, rule in vrules.items():
        book_code = ref_id.split(":", 1)[0]
        if book_set and book_code not in book_set:
            continue
        if phase and rule.get("phase") != phase:
            continue
        if tradition and rule.get("tradition") not in (tradition, "parashari", "classical-crosscheck"):
            continue
        hay = json.dumps(rule, ensure_ascii=False).lower()
        score = sum(2 for t in q_terms if t in hay)
        if topic and topic in (rule.get("domains") or ()):
            score += 6
        if score > 0:
            scored_verified.append((score, rule))
    scored_verified.sort(key=lambda pair: -pair[0])
    seen_ids: set[str] = set()
    for _, rule in scored_verified[:limit]:
        ref_id = rule["ref_id"]
        seen_ids.add(ref_id)
        book = ref_id.split(":", 1)[0]
        ex_refs = list(rule.get("exception_refs", [])) if include_exceptions else []
        results.append({
            "ref_id": ref_id,
            "verification_status": "verified_edition",
            "passage_class": "attributed_rule",
            "tradition": rule.get("tradition"),
            "phase": rule.get("phase"),
            "edition": {
                **BOOK_EDITIONS.get(book, {}),
                "chapter": rule.get("chapter"),
                "verses": rule.get("verses"),
                "book_pages": rule.get("book_pages"),
                "content_sha256": rule.get("content_sha256"),
            },
            "verbatim_anchor": rule.get("verbatim_anchor"),
            "rule_summary": rule.get("rule_summary"),
            "reference_frame": rule.get("reference_frame"),
            "period_system": rule.get("period_system"),
            "required_conditions": rule.get("required_conditions"),
            "exceptions": rule.get("exceptions") if include_exceptions else None,
            "exception_refs": ex_refs,
            "applicable_outcomes": rule.get("applicable_outcomes", []),
            "domains": rule.get("domains", []),
        })

    if verified_only or len(results) >= limit:
        return results[:limit]

    # 2. Fill remaining slots with anchorable classical rule passages from FTS search
    allowed_books = list(book_set) if book_set else (
        [b for b in APPROVED_BOOKS if b != "BHR"] if tradition != "bhrigu" else list(APPROVED_BOOKS)
    )
    hits = search(query, books=allowed_books, limit=limit * 2, anchorable_only=True, db_path=db_path)
    for h in hits:
        if h["id"] in seen_ids:
            continue
        seen_ids.add(h["id"])
        book = h["book"]
        results.append({
            "ref_id": h["id"],
            "verification_status": h["verification_status"],
            "passage_class": h["passage_class"],
            "tradition": BOOK_EDITIONS.get(book, {}).get("tradition", "classical-crosscheck"),
            "heading": h["heading"],
            "edition": {
                **BOOK_EDITIONS.get(book, {}),
                "chapter": h.get("chapter"),
                "verses": h.get("verses"),
                "book_pages": h.get("book_pages"),
                "lines": h["lines"],
            },
            "excerpt": h["excerpt"],
            "exception_refs": list(h.get("exception_ids", [])) if include_exceptions else [],
            "eligible_children": h.get("eligible_children", []),
        })
        if len(results) >= limit:
            break
    return results


def print_results(query: str, results: list[dict[str, Any]]) -> None:
    print(f"# Reference search: {query}\n")
    if not results:
        print("No matching sections. Try Sanskrit and English synonyms separately.")
        return
    for index, result in enumerate(results, 1):
        tag = f"[{result.get('passage_class', 'passage')} | {result.get('verification_status', '')}]"
        print(f"## {index}. {result['id']} — {result['source']} {tag}")
        print(f"Section: {result['heading']}")
        cit = " · ".join(
            x for x in (
                f"Lines {result['lines'][0]}–{result['lines'][1]}",
                result.get("verses"),
                f"pp. {result['book_pages']}" if result.get("book_pages") else None,
            ) if x
        )
        print(cit)
        if result.get("eligible_children") and not result.get("anchorable", True):
            print(f"Eligible rule children: {', '.join(result['eligible_children'][:5])}")
        if result.get("exception_ids"):
            print(f"Neighboring qualification/exception sections: {', '.join(result['exception_ids'][:4])}")
        print()
        print(result["excerpt"])
        print()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search the bundled Jyotish reference notes")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)
    idx_p = sub.add_parser("index", help="Build or validate the local reference index")
    idx_p.add_argument("--force", action="store_true")
    sub.add_parser("sources", help="List indexed books and edition metadata")
    search_parser = sub.add_parser("search", help="Ranked heading-aware search")
    search_parser.add_argument("query")
    search_parser.add_argument("--book", action="append", help="Book code, e.g. BPHS1, JP1, or JP2; repeatable")
    search_parser.add_argument("--limit", type=int, default=8)
    search_parser.add_argument("--anchorable-only", action="store_true")
    search_parser.add_argument("--json", action="store_true")
    search_parser.add_argument("--save", type=Path, help="Also write the Markdown results to this file")
    rules_parser = sub.add_parser("rules", help="Structured classical rule retrieval with frames & exceptions")
    rules_parser.add_argument("query")
    rules_parser.add_argument("--topic")
    rules_parser.add_argument("--tradition")
    rules_parser.add_argument("--verified-only", action="store_true")
    rules_parser.add_argument("--limit", type=int, default=6)
    get_parser = sub.add_parser("get", help="Read a complete section by reference ID")
    get_parser.add_argument("ref_id")
    get_parser.add_argument("--context", type=int, default=0)
    get_parser.add_argument("--children", action="store_true", help="List eligible rule children under a navigation heading")
    get_parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "index":
        print(json.dumps(build_index(args.db, force=args.force), indent=2))
        return 0
    if args.command == "sources":
        print(json.dumps(source_manifest(), indent=2, ensure_ascii=False))
        return 0
    if args.command == "search":
        results = search(
            args.query, books=args.book, limit=max(1, min(args.limit, 30)),
            anchorable_only=args.anchorable_only, db_path=args.db,
        )
        if args.json:
            rendered = json.dumps({"query": args.query, "results": results}, indent=2, ensure_ascii=False)
        else:
            import io
            buffer = io.StringIO()
            stdout = sys.stdout
            try:
                sys.stdout = buffer
                print_results(args.query, results)
            finally:
                sys.stdout = stdout
            rendered = buffer.getvalue()
        print(rendered, end="" if rendered.endswith("\n") else "\n")
        if args.save:
            args.save.parent.mkdir(parents=True, exist_ok=True)
            args.save.write_text(rendered, encoding="utf-8")
        return 0
    if args.command == "rules":
        rows = lookup_rules(
            args.query, topic=args.topic, tradition=args.tradition,
            verified_only=args.verified_only, limit=max(1, min(args.limit, 20)), db_path=args.db,
        )
        print(json.dumps({"query": args.query, "rules": rows}, indent=2, ensure_ascii=False))
        return 0
    if args.command == "get":
        try:
            result = get_chunk(
                args.ref_id, context=max(0, min(args.context, 20)),
                db_path=args.db, descend_navigation=args.children or True,
            )
        except KeyError as exc:
            print(exc.args[0], file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            nav = result.get("navigation") or {}
            for chunk in result["chunks"]:
                print(f"# {chunk['id']} — {chunk['heading']}")
                meta_bits = [
                    f"Lines {chunk['line_start']}–{chunk['line_end']}",
                    f"class={chunk.get('passage_class')}",
                    f"status={chunk.get('verification_status')}",
                ]
                if chunk.get("verses"):
                    meta_bits.append(str(chunk["verses"]))
                if chunk.get("book_pages"):
                    meta_bits.append(f"book pp. {chunk['book_pages']}")
                print(" · ".join(meta_bits))
                if not chunk.get("anchorable") and nav.get("eligible_children"):
                    print(f"Navigation node — open eligible rule children: {', '.join(nav['eligible_children'][:8])}")
                if chunk.get("passage_class") == "unresolved_ocr":
                    print("WARNING: Unresolved OCR corruption in this passage; do not anchor classical claims here until reconciled against the print edition.")
                if nav.get("exception_ids"):
                    print(f"Related exceptions/qualifications: {', '.join(nav['exception_ids'][:5])}")
                if chunk.get("table_headers") and chunk["text"].lstrip().startswith("|") and chunk["table_headers"][0] not in chunk["text"]:
                    print(f"Table header context: {chunk['table_headers'][0]}")
                print()
                print(chunk["text"])
                print()
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
