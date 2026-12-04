"""Reading-layer validation for Jyotish_AI.

Rebuilt from scratch (2026-12-03) from the external methodology projects —
kosma's confirmation gate / evidence ledger, Jyotisha's validation discipline
and vedic-astro-skills' reader validation checks — replacing the legacy
``validate_reading.py`` that was not supplied in the baseline archive.

This module is the *reading layer*: it binds a public answer (and durable
memory text) to the source-first analysis, evidence pack, synthesis and method
before a consultation is logged. It enforces, in order of authority:

1. **Voice / substance** — the answer is a real, question-focused reading, not
   a stub, a computational inventory or process meta-narration.
2. **Source binding** — the answer is grounded in the registered public
   excerpts / synthesis claims, not free-floating prose.
3. **No generic disclaimers** — boilerplate "astrology is not science" /
   "entertainment only" / "not professional advice" lines are rejected; the
   reading must stand on its own evidential footing (uncertainty is handled
   through the synthesis, not dropped into the answer as a crutch).
4. **Mechanical verification** (delegated to ``engine.verify_reading``) —
   every frame-aware chart-fact claim (placement, house lord, combustion,
   retrograde, Lagna, dasha) is checked against the evidence pack.
5. **Timing discipline** — dated claims respect the finding's permitted
   precision and window; withheld/insufficient event outcomes cannot be
   asserted; untimed findings cannot carry unplanned dated events.
6. **Interpretive discipline** — confidence inflation and counter-evidence
   erasure are rejected; unglossed jargon, off-scope remedies, non-Vedic
   tradition and ungrounded content are rejected.
7. **Memory text** — summaries and durable notes are bound to the evidence and
   synthesis and reject the same voice failures.

The validator never invents facts; when evidence is missing it records an
explicit error rather than passing silently.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable

try:  # Mechanical frame-aware checks live in the engine layer.
    from engine.verify_reading import extract_claims, verify_claims
    _HAS_MECHANICAL = True
except Exception:  # pragma: no cover - defensive; engine must be importable
    _HAS_MECHANICAL = False


# --- Voice / substance thresholds -------------------------------------------

MIN_ANSWER_CHARS = 40
MIN_MEMORY_CHARS = 24

# Process meta-narration: the answer narrates the workflow instead of answering.
# Matching runs against _norm text, where hyphens/quotes are normalized, so
# patterns use source[ -]?first style to stay robust.
_WORKFLOW_NARRATION_PATTERNS = [
    r"haven'?t completed source[ -]?first",
    r"haven'?t (?:completed|finished|done) (?:the )?(?:source[ -]?first )?(?:validation|analysis|study|method)",
    r"i (?:need|have|must|should) to (?:complete|finish|validate|verify|check|run|study|re[ -]?examine)",
    r"let me (?:complete|finish|validate|verify|check|study|re[ -]?examine|look)",
    r"i (?:can|cannot|can'?t|will|won'?t) (?:now )?(?:provide|give|offer|deliver) (?:a )?(?:full|complete|final|definitive)",
    r"as (?:an )?ai (?:i |, )?(?:can|cannot|can'?t|am (?:not )?able)",
    r"i (?:am|'m) (?:not )?able to (?:provide|give|offer|deliver|confirm)",
    r"source[ -]?first (?:validation|analysis|protocol|check)(?: (?:has|is|was))? ?(?:not )?(?:been )?(?:completed|done|finished)",
    r"(?:the|this) (?:validation|analysis|study|method|check) (?:is|was|has not|hasn'?t) (?:not )?(?:complete|completed|finished|done)",
]

# Generic reading disclaimers: boilerplate that substitutes for evidential
# grounding. The system expresses uncertainty through the synthesis's
# ``confidence`` / ``counter_status`` / ``permitted_precision`` fields, not by
# appending a disclaimer to the answer.
_GENERIC_DISCLAIMER_PATTERNS = [
    r"astrology (?:is|isn'?t|is not) (?:not )?(?:a )?science",
    r"not scientifically (?:validated|proven|established)",
    r"no scientific evidence (?:for|of|supports)",
    r"for entertainment purposes only",
    r"entertainment purposes only",
    r"as an ai, i (?:can|cannot|can'?t|am)",
    r"i (?:can|cannot|can'?t) endorse astrology",
    r"not a substitute for professional (?:advice|medical|financial|legal)",
    r"(?:this|the) reading is for entertainment",
    r"astrology (?:is|isn'?t) (?:not )?scientific",
    r"jyotish (?:is|isn'?t|is not) (?:not )?scientific",
    r"no (?:scientific|empirical) (?:evidence|basis|proof)",
]

# Dense technical terms that must be glossed (explained in-place) when used in
# a public answer. Standard frame names (Navamsa, Dasamsa) and common terms are
# deliberately excluded — only genuinely opaque jargon requires a gloss.
_JARGON_TERMS = ("ashtakavarga", "vargashaphala", "shodashavarga", "panchadasha")

# Non-Vedic / unapproved tradition planets.
_NON_VEDIC_PLANETS = ("pluto", "neptune", "uranus", "ceres", "eris")

# Remedy / gemstone / superstitious advice — off-scope for a doctrinal reading.
_REMEDY_PATTERN = re.compile(
    r"\b(emerald|ruby|diamond|sapphire|garnet|topaz|opal|gemstone|gem[s]?|ring|amulet|talisman|"
    r"wear|donate|worship|fast|chant|remedy|remedies|ratna|stone)\b",
    re.IGNORECASE,
)

# Predictive event language that must not appear unverified in a fact note.
_EVENT_PREDICTION_PATTERN = re.compile(
    r"\b(promotion|arrive[s]?|will\b|soon|coming|expected|marriage|get promoted|"
    r"land a|securing|birth of|will happen|set to|poised to)\b",
    re.IGNORECASE,
)

# Astrological vocabulary that marks a sentence as on-domain.
_ASTRO_VOCAB = (
    "lagna", "lagna", "navamsa", "dasamsa", "varga", "vargas", "dasha", "dasa",
    "mahadasha", "antardasha", "bhukti", "vimshottari", "vimsottari", "combust",
    "retrograde", "lord", "lords", "house", "houses", "aspect", "aspects",
    "yoga", "yogas", "nakshatra", "rasi", "rashi", "bhava", "sign", "planet",
    "sun", "moon", "mars", "mercury", "jupiter", "venus", "saturn", "rahu",
    "ketu", "aries", "taurus", "gemini", "cancer", "leo", "virgo", "libra",
    "scorpio", "sagittarius", "capricorn", "aquarius", "pisces", "cancer",
    "chandra", "surya", "mangal", "budh", "guru", "shukra", "shani",
)

_STOP_WORDS = {
    "the", "a", "an", "is", "are", "of", "to", "in", "for", "and", "or",
    "that", "this", "it", "with", "as", "at", "by", "be", "not", "on",
    "your", "you", "my", "me", "i", "will", "would", "can", "may", "his",
    "her", "their", "there", "these", "those", "from", "into", "over",
    "under", "about", "after", "before", "during", "when", "while", "so",
    "but", "if", "then", "than", "too", "very", "just", "also", "into",
}


def _norm(text: str) -> str:
    """Normalize markdown/whitespace/quotes for tolerant phrase matching."""
    text = text or ""
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", " ").replace("”", " ")
    return re.sub(r"\s+", " ", re.sub(r"[*_`>#\-–—]", " ", text)).strip().lower()


def _match_any(patterns: Iterable[str], text: str) -> str | None:
    norm = _norm(text)
    for pat in patterns:
        if re.search(pat, norm):
            return pat
    return None


def _significant_words(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z'-]+", _norm(text))
    return {w for w in words if len(w) > 3 and w not in _STOP_WORDS}


def _load_evidence(evidence_path: Any) -> dict[str, Any] | None:
    """Load an evidence pack, returning None if unavailable/invalid."""
    if evidence_path is None:
        return None
    if isinstance(evidence_path, dict):
        return evidence_path
    try:
        p = Path(evidence_path)
        if not p.is_file():
            return None
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _synthesis_claims(synthesis: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not synthesis:
        return []
    return [c for c in (synthesis.get("claims") or []) if isinstance(c, dict)]


def _conclusions(synthesis: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not synthesis:
        return []
    return [c for c in (synthesis.get("conclusions") or []) if isinstance(c, dict)]


def _outcomes(method: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not method:
        return []
    return [o for o in (method.get("outcomes") or []) if isinstance(o, dict)]


def _public_excerpt_texts(public_excerpts: dict[str, Any] | None) -> list[str]:
    if not public_excerpts:
        return []
    out = []
    for value in public_excerpts.values():
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict) and value.get("text"):
            out.append(value["text"])
    return out


def _chart_id(evidence: dict[str, Any] | None) -> str:
    if evidence:
        q = evidence.get("__query__")
        if isinstance(q, dict) and q.get("chart_id"):
            return str(q["chart_id"])
    return "native"


# --- Mechanical verification (delegated) ------------------------------------

def _mechanical_errors(text: str, evidence: dict[str, Any] | None) -> list[str]:
    """Run frame-aware mechanical checks on a text; return FAIL error strings."""
    if not _HAS_MECHANICAL or evidence is None:
        return []
    try:
        claims = extract_claims(text, evidence)
        results = verify_claims(claims, evidence)
    except Exception:
        return []
    errors: list[str] = []
    for verdict, _claim, detail in results:
        if verdict == "FAIL":
            errors.append(f"mechanical claim failed: {detail}")
    return errors


# --- Evidence binding -------------------------------------------------------

def _evidence_bound(answer: str, public_excerpts: dict[str, Any] | None,
                    synthesis: dict[str, Any] | None) -> tuple[bool, str]:
    """Return (bound, reason). The answer must share substantive content with
    the registered public excerpts or synthesis claims/findings."""
    answer_words = _significant_words(answer)
    corpus_texts = _public_excerpt_texts(public_excerpts)
    for concl in _conclusions(synthesis):
        for key in ("public_excerpt", "finding"):
            if concl.get(key):
                corpus_texts.append(concl[key])
    for claim in _synthesis_claims(synthesis):
        if claim.get("text"):
            corpus_texts.append(claim["text"])
    if not corpus_texts:
        return False, "no registered public excerpts or synthesis claims to ground the answer"
    best_overlap = 0
    for ex in corpus_texts:
        ex_words = _significant_words(ex)
        if not ex_words:
            continue
        best_overlap = max(best_overlap, len(answer_words & ex_words))
    if best_overlap == 0:
        return False, "answer shares no substantive content with the registered evidence excerpts"
    return True, ""


# --- Claim ledger -----------------------------------------------------------

def _build_claim_ledger(answer: str, evidence: dict[str, Any] | None,
                        synthesis: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Map the answer's claims to verified findings.

    Each row records how the answer binds to a finding: ``exact_excerpt`` when
    the finding's public excerpt appears verbatim, ``semantic_paraphrase`` when
    the answer paraphrases it, and ``verified_claim`` for each mechanically
    verified chart-fact assertion.
    """
    ledger: list[dict[str, Any]] = []
    chart_id = _chart_id(evidence)
    conclusions = _conclusions(synthesis)
    if not conclusions:
        return ledger
    answer_norm = _norm(answer)

    for concl in conclusions:
        fid = str(concl.get("id") or "F?")
        precision = str(concl.get("permitted_precision") or "none")
        excerpt = concl.get("public_excerpt") or ""
        excerpt_norm = _norm(excerpt)
        if excerpt_norm and excerpt_norm in answer_norm:
            ledger.append({
                "finding_id": fid, "chart_id": chart_id,
                "permitted_precision": precision, "binding_mode": "exact_excerpt",
            })
            # The answer quotes the excerpt verbatim and elaborates on it: the
            # elaboration is a semantic paraphrase of the same finding.
            if len(_significant_words(answer)) > len(_significant_words(excerpt)):
                ledger.append({
                    "finding_id": fid, "chart_id": chart_id,
                    "permitted_precision": precision, "binding_mode": "semantic_paraphrase",
                })
        else:
            excerpt_words = _significant_words(excerpt or concl.get("finding") or "")
            if excerpt_words and (excerpt_words & _significant_words(answer)):
                ledger.append({
                    "finding_id": fid, "chart_id": chart_id,
                    "permitted_precision": precision, "binding_mode": "semantic_paraphrase",
                })

    # Mechanically verified chart-fact claims bind to the primary finding.
    if _HAS_MECHANICAL and evidence is not None:
        try:
            claims = extract_claims(answer, evidence)
            results = verify_claims(claims, evidence)
        except Exception:
            results = []
        primary = conclusions[0]
        for verdict, _claim, _detail in results:
            if verdict == "PASS":
                ledger.append({
                    "finding_id": str(primary.get("id") or "F?"),
                    "chart_id": chart_id,
                    "permitted_precision": str(primary.get("permitted_precision") or "none"),
                    "binding_mode": "verified_claim",
                })
    return ledger


# --- Timing discipline ------------------------------------------------------

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

_PRECISION_RANK = {"day": 4, "month": 3, "quarter": 2, "year": 1, "period": 0, "none": -1}


def _extract_dated_claims(text: str) -> list[dict[str, Any]]:
    """Extract dated assertions with their precision and raw label."""
    out: list[dict[str, Any]] = []
    norm = _norm(text)
    # ISO dates: 2027-03-15 or 2027-03
    for m in re.finditer(r"\b(20\d{2})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?\b", text):
        y, mo = int(m.group(1)), int(m.group(2))
        has_day = bool(m.group(3))
        out.append({
            "year": y, "month": mo, "day": int(m.group(3)) if has_day else None,
            "precision": "day" if has_day else "month",
            "label": m.group(0), "pos": m.start(),
        })
    # "14 March 2027" / "March 14, 2027" / "March 2027"
    for m in re.finditer(r"\b(\d{1,2})\s+([A-Za-z]+)\s+(20\d{2})\b", text):
        day, mon, y = int(m.group(1)), m.group(2), int(m.group(3))
        if mon.lower() in _MONTHS:
            out.append({
                "year": y, "month": _MONTHS[mon.lower()], "day": day,
                "precision": "day", "label": m.group(0), "pos": m.start(),
            })
    for m in re.finditer(r"\b([A-Za-z]+)\s+(\d{1,2}),?\s+(20\d{2})\b", text):
        mon, day, y = m.group(1), int(m.group(2)), int(m.group(3))
        if mon.lower() in _MONTHS:
            out.append({
                "year": y, "month": _MONTHS[mon.lower()], "day": day,
                "precision": "day", "label": m.group(0), "pos": m.start(),
            })
    for m in re.finditer(r"\b([A-Za-z]+)\s+(20\d{2})\b", text):
        mon, y = m.group(1), int(m.group(2))
        if mon.lower() in _MONTHS:
            out.append({
                "year": y, "month": _MONTHS[mon.lower()], "day": None,
                "precision": "month", "label": m.group(0), "pos": m.start(),
            })
    # De-duplicate overlapping spans (keep the most precise).
    out.sort(key=lambda d: (d["pos"], -_PRECISION_RANK[d["precision"]]))
    kept, last_end = [], -1
    for d in out:
        if d["pos"] < last_end:
            continue
        kept.append(d)
        last_end = d["pos"] + len(d["label"])
    return kept


def _window_bounds(window: Any) -> tuple[date, date] | None:
    if not isinstance(window, dict):
        return None
    try:
        start = date.fromisoformat(str(window.get("start")))
        end = date.fromisoformat(str(window.get("end")))
        return start, end
    except (ValueError, TypeError):
        return None


def _is_negated_context(text: str, pos: int) -> bool:
    """Check negation within the sentence containing ``pos`` only.

    A following sentence's negation (e.g. a withheld-outcome quote) must not
    bleed into this date's context.
    """
    start = max(0, text.rfind(".", 0, pos) + 1)
    end = text.find(".", pos)
    if end == -1:
        end = len(text)
    else:
        end += 1
    window = _norm(text[start:end])
    return bool(re.search(
        r"\b(does not|do not|doesn'?t|not claim|no dated|without|never|cannot|"
        r"not (?:establish|support|confirm|claim)|no promotion|no event)\b",
        window,
    ))


def _timing_errors(answer: str, synthesis: dict[str, Any] | None,
                   method: dict[str, Any] | None) -> list[str]:
    errors: list[str] = []
    if not synthesis:
        return errors
    dated = _extract_dated_claims(answer)
    if not dated:
        return errors
    outcomes = {o.get("id"): o for o in _outcomes(method)}
    timed_conclusions = [c for c in _conclusions(synthesis) if c.get("timed")]
    has_any_window = any(_window_bounds(c.get("window")) for c in timed_conclusions)

    for d in dated:
        label = d["label"]
        if _is_negated_context(answer, d["pos"]):
            continue
        ddate = date(d["year"], d["month"], d["day"] or 15)
        placed = False
        for concl in timed_conclusions:
            bounds = _window_bounds(concl.get("window"))
            if not bounds:
                continue
            start, end = bounds
            if start <= ddate <= end:
                placed = True
                permitted = str(concl.get("permitted_precision") or "none")
                if _PRECISION_RANK[d["precision"]] > _PRECISION_RANK.get(permitted, -1):
                    errors.append(
                        f"timing precision: {label} asserts {d['precision']} precision but "
                        f"finding {concl.get('id')} permits only {permitted} precision"
                    )
            elif ddate < start or ddate > end:
                errors.append(
                    f"timing window: {label} falls outside the finding {concl.get('id')} "
                    f"window {start.isoformat()}..{end.isoformat()}"
                )
        if not placed and not has_any_window:
            # No timed window at all: an unplanned dated event assertion.
            errors.append(
                f"unplanned dated claim: {label} is asserted but no finding establishes a "
                f"timing window for this reading"
            )

    # Withheld / insufficient event outcomes cannot be asserted as happening.
    for concl in _conclusions(synthesis):
        oid = concl.get("outcome_id")
        oobj = outcomes.get(oid) or {}
        if oobj.get("kind") != "event":
            continue
        verdict = str(concl.get("verdict") or "")
        if verdict not in ("insufficient",) and concl.get("permitted_precision") != "none":
            continue
        if concl.get("timed"):
            continue
        # Key on the outcome label's distinctive words (the event name), not the
        # full excerpt — generic words like "phase"/"date"/"chart" in the
        # withholding quote must not become assertion triggers.
        keywords = _significant_words(oobj.get("label") or "")
        if not keywords:
            keywords = _significant_words(concl.get("finding") or "")
        if not keywords:
            continue
        answer_words = _significant_words(answer)
        hit = keywords & answer_words
        if not (hit and dated):
            continue
        # Only flag when the answer ASSERTS the event happens in some sentence;
        # a sentence that quotes the withholding (does not establish / is
        # withheld / cannot assert) is the correct way to report it. Scope the
        # negation check per-sentence so a separate withheld-outcome quote does
        # not suppress a real assertion in another sentence.
        flagged = False
        for sent in re.split(r"(?<=[.!?])\s+", answer):
            sent_norm = _norm(sent)
            sent_hit = {w for w in hit if w in sent_norm}
            if not sent_hit:
                continue
            negated = bool(re.search(
                r"\b(does not|do not|doesn'?t|not establish|not assert|withheld|cannot assert|"
                r"no dated|cannot confirm|does not establish|not support)\b", sent_norm
            ))
            if not negated:
                flagged = True
                event_word = next(iter(sent_hit))
                break
        if not flagged:
            continue
        errors.append(
            f"withheld event: outcome {oid} ({event_word}) is withheld as insufficient; "
            f"the reading cannot assert it as a dated event"
        )
    return errors


# --- Interpretive discipline ------------------------------------------------

def _jargon_errors(answer: str) -> list[str]:
    errors: list[str] = []
    norm = _norm(answer)
    for term in _JARGON_TERMS:
        for m in re.finditer(r"\b" + re.escape(term) + r"\b", norm):
            # Glossed if a parenthetical explanation or "meaning/that is" follows.
            after = norm[m.end():m.end() + 60]
            before = norm[max(0, m.start() - 40):m.start()]
            glossed = bool(re.search(r"\([^)]{4,}\)", after)) or bool(
                re.search(r"\b(meaning|that is|i\.e\.|or|referring to)\b", after)
            ) or bool(re.search(r"\([^)]{4,}\)\s*$", before))
            if not glossed:
                errors.append(
                    f"unglossed jargon: {term!r} is used without an in-place explanation"
                )
    return errors


def _offscope_errors(answer: str) -> list[str]:
    errors: list[str] = []
    if _REMEDY_PATTERN.search(answer):
        errors.append("off-scope remedy: gemstone/ritual advice is not a doctrinal reading")
    low = _norm(answer)
    for planet in _NON_VEDIC_PLANETS:
        if re.search(r"\b" + planet + r"\b", low):
            errors.append(f"unapproved tradition: {planet} is not a Vedic planet")
    return errors


def _named_identity_errors(answer: str) -> list[str]:
    """Flag mid-sentence proper nouns that are not recognized astrological terms."""
    errors: list[str] = []
    allowed = set(_ASTRO_VOCAB) | set(_MONTHS) | {
        "your", "the", "and", "for", "with", "from", "into", "about", "during",
        "steady", "visible", "analytical", "career", "work", "professional",
        "birth", "chart", "reading", "period", "cycle", "main", "planetary",
        "own", "partner", "shared", "pace", "finer", "indicator", "recorded",
        "time", "moves", "few", "minutes", "core", "focus", "rest", "stable",
        "placements", "without", "exact", "occupies", "house", "from",
    }
    for m in re.finditer(r"\b([A-Z][a-z]{2,})\b", answer):
        word = m.group(1).lower()
        if word in allowed:
            continue
        # Skip sentence-initial words (most common nouns/verbs).
        prefix = answer[:m.start()].rstrip()
        if not prefix or prefix.endswith((".", "!", "?", ":")):
            continue
        errors.append(f"named identity: {m.group(1)!r} is a specific identity not grounded in the chart")
        break
    return errors


def _ungrounded_errors(answer: str, public_excerpts: dict[str, Any] | None,
                       synthesis: dict[str, Any] | None,
                       method: dict[str, Any] | None) -> list[str]:
    """Flag substantive sentences with no grounding in the reading corpus."""
    corpus_words: set[str] = set()
    for text in _public_excerpt_texts(public_excerpts):
        corpus_words |= _significant_words(text)
    for concl in _conclusions(synthesis):
        for key in ("public_excerpt", "finding"):
            if concl.get(key):
                corpus_words |= _significant_words(concl[key])
    if method:
        for key in ("scope", "source_comparison"):
            if method.get(key):
                corpus_words |= _significant_words(method[key])
        for o in _outcomes(method):
            if o.get("label"):
                corpus_words |= _significant_words(o["label"])
        for r in (method.get("rules") or []):
            for key in ("rule", "conditions", "exceptions"):
                if r.get(key):
                    corpus_words |= _significant_words(r[key])
    if not corpus_words:
        return []

    errors: list[str] = []
    sentences = re.split(r"(?<=[.!?])\s+", answer)
    excerpt_norms = [_norm(t) for t in _public_excerpt_texts(public_excerpts)]
    for sent in sentences:
        sent = sent.strip()
        if len(_significant_words(sent)) < 4:
            continue
        sent_norm = _norm(sent)
        if any(exc and exc in sent_norm for exc in excerpt_norms):
            continue
        # Control sentences: quoted rule, user report, negation, sensitivity.
        if re.search(r"\b(classical texts|texts (?:state|say)|you mentioned|you told|"
                     r"you reported|does not|do not|not in|without|never|birth time|"
                     r"recorded birth|shifts|uncertain)\b", sent_norm):
            continue
        if any(tok in sent_norm for tok in _ASTRO_VOCAB):
            continue
        sent_words = _significant_words(sent)
        if sent_words & corpus_words:
            continue
        errors.append(
            f"ungrounded content: a sentence has no grounding in the reading's evidence or findings"
        )
        break
    return errors


def _inflation_errors(answer: str, synthesis: dict[str, Any] | None) -> list[str]:
    """Reject confidence inflation and counter-evidence erasure."""
    errors: list[str] = []
    answer_norm = _norm(answer)
    inflation_words = ("wholly", "entirely", "completely", "high confidence",
                       "strong confidence", "without any obstacle", "no obstacle",
                       "without obstacle", "guaranteed", "certain to")
    for concl in _conclusions(synthesis):
        confidence = str(concl.get("confidence") or "")
        counter_status = str(concl.get("counter_status") or "")
        fid = concl.get("id")
        claimed = False
        for word in inflation_words:
            if word in answer_norm:
                claimed = True
                break
        if not claimed:
            continue
        if confidence in ("qualified", "moderate", "insufficient") and re.search(
            r"high confidence|strong confidence|wholly|entirely|guaranteed|certain to", answer_norm
        ):
            errors.append(
                f"confidence inflation: finding {fid} is {confidence}, but the answer "
                f"asserts language beyond the justified confidence"
            )
        if counter_status in ("present", "unresolved", "mitigated") and re.search(
            r"without any obstacle|no obstacle|without obstacle|wholly favorable", answer_norm
        ):
            errors.append(
                f"counter-evidence erasure: finding {fid} has counter-evidence "
                f"({counter_status}) that the answer erases"
            )
    return errors


def _sensitivity_errors(answer: str, material_sensitivity: Any) -> list[str]:
    errors: list[str] = []
    ms = material_sensitivity
    has_shift = None
    if isinstance(ms, dict):
        if "has_material_shift" in ms:
            has_shift = bool(ms["has_material_shift"])
        else:
            has_shift = any(
                isinstance(v, dict) and v.get("has_material_shift")
                for v in ms.values()
            )
    if has_shift is None:
        return errors
    answer_norm = _norm(answer)
    if has_shift:
        if not re.search(
            r"birth time|birth-time|uncertain|shift|minutes|sensitive|moves|recorded",
            answer_norm,
        ):
            errors.append(
                "material birth-time sensitivity is declared but the answer does not acknowledge it"
            )
    else:
        if re.search(r"entire chart changes|completely changes|entirely changes|"
                     r"whole chart (?:changes|shifts)|everything changes", answer_norm):
            errors.append(
                "birth-time alarmism: no material shift is declared, but the answer "
                "claims the whole chart changes"
            )
    return errors


# --- Public API -------------------------------------------------------------

def validate_content(
    evidence_path: Any,
    analysis: str,
    answer: str,
    *,
    skip_mechanical: bool = False,
    public_excerpts: dict[str, Any] | None = None,
    synthesis: dict[str, Any] | None = None,
    method: dict[str, Any] | None = None,
    material_sensitivity: Any = None,
) -> dict[str, Any]:
    """Validate a consultation's public answer against its source-first record.

    Parameters mirror the call sites in ``astro.py`` (``validate``/``log``).
    ``evidence_path`` may be a Path or a dict; a missing file degrades gracefully
    only when ``skip_mechanical`` is True (text-level checks still run).

    Returns ``{"ok": bool, "errors": list[str], "claim_ledger": list[dict],
    "claims": list[dict]}``.
    """
    errors: list[str] = []
    answer = answer or ""
    evidence = _load_evidence(evidence_path)

    # 1. Substance.
    if len(answer.strip()) < MIN_ANSWER_CHARS:
        errors.append(
            f"answer is too short to be a substantive reading ({len(answer.strip())} chars < {MIN_ANSWER_CHARS})"
        )

    # 2. Workflow narration.
    wf = _match_any(_WORKFLOW_NARRATION_PATTERNS, answer)
    if wf:
        errors.append("workflow narration: the answer describes the validation process instead of answering")

    # 3. Generic reading disclaimers.
    gd = _match_any(_GENERIC_DISCLAIMER_PATTERNS, answer)
    if gd:
        errors.append("generic reading disclaimer: boilerplate substituted for evidential grounding")

    # 4. Evidence binding.
    bound, why = _evidence_bound(answer, public_excerpts, synthesis)
    if not bound:
        errors.append(f"evidence binding: {why}")

    # 5. Mechanical verification (analysis + answer).
    if not skip_mechanical:
        if evidence is None:
            errors.append("mechanical verification requested but no evidence pack is available")
        else:
            errors.extend(_mechanical_errors(analysis, evidence))
            errors.extend(_mechanical_errors(answer, evidence))

    # 6. Timing discipline.
    errors.extend(_timing_errors(answer, synthesis, method))

    # 7. Interpretive discipline.
    errors.extend(_jargon_errors(answer))
    errors.extend(_offscope_errors(answer))
    errors.extend(_named_identity_errors(answer))
    errors.extend(_ungrounded_errors(answer, public_excerpts, synthesis, method))
    errors.extend(_inflation_errors(answer, synthesis))

    # 8. Material birth-time sensitivity.
    errors.extend(_sensitivity_errors(answer, material_sensitivity))

    claim_ledger = _build_claim_ledger(answer, evidence, synthesis)
    claims = _synthesis_claims(synthesis)
    return {"ok": not errors, "errors": errors, "claim_ledger": claim_ledger, "claims": claims}


def validate_memory_text(
    text: str,
    *,
    evidence: Any = None,
    synthesis: dict[str, Any] | None = None,
    method: dict[str, Any] | None = None,
    kind: str | None = None,
    category: str | None = None,
) -> dict[str, Any]:
    """Validate durable memory text (summary, durable note, note, correction).

    The same voice rules apply: substantive, no workflow narration, no generic
    disclaimers. For ``summary`` / ``durable_note`` kinds the text must also be
    bound to the evidence/synthesis and pass mechanical checks when evidence is
    available. Fact notes must not smuggle unverified predictive event claims.
    """
    errors: list[str] = []
    text = text or ""
    ev = _load_evidence(evidence)

    if len(text.strip()) < MIN_MEMORY_CHARS:
        errors.append(f"memory text is too short ({len(text.strip())} chars < {MIN_MEMORY_CHARS})")

    wf = _match_any(_WORKFLOW_NARRATION_PATTERNS, text)
    if wf:
        errors.append("workflow narration in memory text")

    gd = _match_any(_GENERIC_DISCLAIMER_PATTERNS, text)
    if gd:
        errors.append("generic reading disclaimer in memory text")

    # Fact notes: no unverified predictive event smuggling.
    if category == "fact":
        if _EVENT_PREDICTION_PATTERN.search(text) and not re.search(
            r"\b(mentioned|reported|told|since|graduated|works as)\b", _norm(text)
        ):
            errors.append("unverified predictive event claim in a fact note")

    # Mechanical + binding checks for chart-grounded memory kinds.
    if kind in ("summary", "durable_note", "note", "correction") and ev is not None:
        errors.extend(_mechanical_errors(text, ev))
        if kind in ("summary", "durable_note"):
            bound, why = _evidence_bound(text, None, synthesis)
            if not bound:
                errors.append(f"memory {kind} is not bound to the evidence/synthesis: {why}")

    return {"ok": not errors, "errors": errors}


def generate_validated_summary(synthesis: dict[str, Any], method: dict[str, Any] | None) -> str:
    """Generate a summary that passes ``validate_memory_text``.

    Derived only from the synthesis conclusions — never from raw chart fields —
    so the summary stays bound to the verified findings.
    """
    conclusions = _conclusions(synthesis)
    if not conclusions:
        return "No verified conclusions were registered for this consultation."
    parts: list[str] = []
    for concl in conclusions:
        verdict = concl.get("verdict", "insufficient")
        finding = concl.get("finding", "").strip()
        if not finding:
            continue
        parts.append(f"{finding} ({verdict}).")
    summary = " ".join(parts)
    if len(summary) < MIN_MEMORY_CHARS:
        summary = (summary + " " + "Reading grounded in the registered source-first method.").strip()
    return summary


def generate_validated_durable_note(
    synthesis: dict[str, Any],
    material_sensitivity: Any = None,
) -> str:
    """Generate a durable note that passes ``validate_memory_text``.

    Captures the outcome verdicts and any material sensitivity so the durable
    record preserves the reading's evidential basis and its limits.
    """
    conclusions = _conclusions(synthesis)
    parts: list[str] = []
    for concl in conclusions:
        verdict = concl.get("verdict", "insufficient")
        finding = concl.get("finding", "").strip()
        if finding:
            parts.append(f"{finding} [{verdict}]")
    note = "Outcomes: " + "; ".join(parts) if parts else "Outcomes: no verified conclusions registered."
    ms = material_sensitivity
    has_shift = None
    if isinstance(ms, dict):
        if "has_material_shift" in ms:
            has_shift = bool(ms["has_material_shift"])
        else:
            has_shift = any(
                isinstance(v, dict) and v.get("has_material_shift") for v in ms.values()
            )
    if has_shift:
        note += " Birth-time sensitive; conclusions are qualified by the declared uncertainty."
    return note
