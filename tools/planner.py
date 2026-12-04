"""Structured consultation question parser, temporal resolver, and method planner (Step 5).

Replaces single-topic keyword picking and naive year regexes with:
- Clause-level separation of historical background events from active query clauses.
- Multi-facet topic detection with morphological, Sanskrit/IAST, and Devanagari aliases.
- Explicit user-local relative & calendar window resolution (months, quarters, halves, relative N days/weeks/months/years).
- Identification of people referenced, source tradition (plus unsupported-tradition flags), and linked outcomes.
- Paraphrase-invariant candidate method and exception/cancellation queries.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from typing import Any

from tools import references as ref_tools

MONTH_MAP: dict[str, int] = {
    "january": 1, "jan": 1, "जनवरी": 1,
    "february": 2, "feb": 2, "फरवरी": 2, "फ़रवरी": 2,
    "march": 3, "mar": 3, "मार्च": 3,
    "april": 4, "apr": 4, "अप्रैल": 4,
    "may": 5, "मई": 5,
    "june": 6, "jun": 6, "जून": 6,
    "july": 7, "jul": 7, "जुलाई": 7,
    "august": 8, "aug": 8, "अगस्त": 8,
    "september": 9, "sep": 9, "sept": 9, "सितंबर": 9, "सितम्बर": 9,
    "october": 10, "oct": 10, "अक्टूबर": 10,
    "november": 11, "nov": 11, "नवंबर": 11, "नवम्बर": 11,
    "december": 12, "dec": 12, "दिसंबर": 12, "दिसम्बर": 12,
}

NUMBER_WORDS: dict[str, int] = {
    "a": 1, "an": 1, "one": 1, "two": 2, "couple": 2, "couple of": 2,
    "three": 3, "few": 3, "four": 4, "five": 5, "six": 6, "half a dozen": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "eighteen": 18, "twenty four": 24, "twenty-four": 24,
    "thirty": 30, "sixty": 60, "ninety": 90,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "बारह": 12,
}

# Rich topic lexicon with morphological stems, common paraphrases, Sanskrit/IAST, and Devanagari.
TOPIC_PATTERNS: dict[str, list[tuple[str, float]]] = {
    "career": [
        (r"\b(?:career|careers|profession|professions|professional|vocation|vocational|livelihood|occupation)\b", 2.0),
        (r"\b(?:job|jobs|work|working|workplace|employment|employed|employer|boss|manager|office|corporate)\b", 1.6),
        (r"\b(?:promot(?:e|ed|ion|ions|ing)|appraisal|hike|raise|title|designation|rank|authority|status|fame)\b", 2.0),
        (r"\b(?:layoff|laid off|fired|resign(?:ation|ing)?|switch(?:ing)? jobs|career change|role change)\b", 2.0),
        (r"\b(?:karma\s*bhava|karmasthana|dasamsa|dashamsha|amatyakaraka|rajayoga|raja\s*yoga)\b", 2.0),
        (r"(?:करियर|कैरियर|नौकरी|आजीविका|व्यवसाय|पेशा|कर्म|पदोन्नति|प्रमोशन|दशम)", 2.0),
    ],
    "business": [
        (r"\b(?:business|businesses|startup|start-up|entrepreneur(?:ship|ial)?|self[- ]employ(?:ed|ment))\b", 2.2),
        (r"\b(?:founder|co-?founder|company|venture|freelanc(?:e|er|ing)|consult(?:ing|ancy)|merchant|trade|trading|commerce)\b", 1.9),
        (r"\b(?:business partner(?:ship)?|own firm|independent practice|client(?:s|ele)?)\b", 2.0),
        (r"(?:व्यापार|कारोबार|बिजनेस|उद्यम|स्वरोजगार)", 2.2),
    ],
    "marriage": [
        (r"\b(?:marri(?:age|ed)|marry(?:ing)?|wedding|matrimon(?:y|ial)|nuptial|engagement|engaged|fiancee?)\b", 2.0),
        (r"\b(?:spouse|wife|husband|life partner|partner|romantic|romance|love life|relationship|relationships|dating)\b", 1.8),
        (r"\b(?:divorc(?:e|ed|ing)|separat(?:e|ed|ion)|breakup|break up|remarriage|second marriage|marital)\b", 2.0),
        (r"\b(?:kalatra|yuvati|vivaha|upapada|darakaraka|manglik|kuja\s*dosha|navamsa)\b", 2.0),
        (r"(?:विवाह|शादी|पत्नी|पति|जीवनसाथी|कलत्र|सप्तम|तलाक|प्रेम|रिश्ता|मांगलिक)", 2.0),
    ],
    "compatibility": [
        (r"\b(?:compatib(?:le|ility)|synastry|matchmaking|match[- ]making|horoscope match(?:ing)?|kundali milan|ashtakoota|guna milan)\b", 2.8),
        (r"\b(?:between (?:me|my chart) and (?:my )?(?:partner|spouse|wife|husband|boyfriend|girlfriend|fiancee?)|our two charts|both charts)\b", 2.6),
        (r"(?:कुंडली मिलान|गुण मिलान|अनुकूलता)", 2.8),
    ],
    "travel": [
        (r"\b(?:abroad|overseas|foreign|international|emigrat(?:e|ion|ing)|immigrat(?:e|ion|ing)|expatriate|expat)\b", 2.2),
        (r"\b(?:move abroad|moving abroad|settle abroad|settling abroad|relocat(?:e|ed|ing|ion)|move countr(?:y|ies)|move to another country)\b", 2.6),
        (r"\b(?:visa|green card|permanent residenc(?:y|e)|pr\b|citizenship|work permit|h1b|travel(?:ling|ing)?|voyage|journey|pilgrimage)\b", 2.0),
        (r"\b(?:videsha|pravasa|foreign settlement|foreign residence)\b", 2.2),
        (r"(?:विदेश|यात्रा|प्रवास|स्थानांतरण|वीजा|वीज़ा)", 2.2),
    ],
    "money": [
        (r"\b(?:money|wealth|wealthy|rich|financ(?:e|es|ial|ially)|income|earnings?|net worth|prosperity|affluence)\b", 2.0),
        (r"\b(?:sav(?:e|ing|ings)|accumulat(?:e|ion)|debt|debts|loan|loans|liabilit(?:y|ies)|loss|losses|expense|expenses|expenditure)\b", 1.9),
        (r"\b(?:invest(?:ment|ments|ing)?|assets?|profit|profits|gains?|windfall|inheritance|salary|cash\s*flow)\b", 1.8),
        (r"\b(?:dhana|labha|vyaya|daridra|hora\s*chart|indu\s*lagna)\b", 2.0),
        (r"(?:धन|पैसा|आय|लाभ|संपदा|बचत|कर्ज|ऋण|व्यय|निवेश|आर्थिक)", 2.0),
    ],
    "children": [
        (r"\b(?:child|children|kid|kids|baby|pregnan(?:t|cy)|conceiv(?:e|ing)|conception|progeny|offspring)\b", 2.1),
        (r"\b(?:son|daughter|fertilit(?:y|ies)|ivf|adoption|adopt(?:ing)?|parenthood|firstborn|childbirth)\b", 2.0),
        (r"\b(?:putra|santana|saptamsa|putrakaraka)\b", 2.1),
        (r"(?:संतान|पुत्र|पुत्री|बच्चा|बच्चे|गर्भ|सप्तमांश)", 2.1),
    ],
    "health": [
        (r"\b(?:health|healthy|illness|disease|sick(?:ness)?|ailment|medical|hospital|surger(?:y|ies)|recover(?:y|ing))\b", 2.0),
        (r"\b(?:vitality|longevity|ayur|mental health|anxiet(?:y|ies)|stress|sleep|burnout|chronic|accident|injury|body)\b", 1.8),
        (r"\b(?:roga|arishta|balarishta|maraka|trimsamsa)\b", 2.0),
        (r"(?:स्वास्थ्य|सेहत|रोग|बीमारी|आयु|दुर्घटना|चिकित्सा)", 2.0),
    ],
    "education": [
        (r"\b(?:educat(?:ion|ional)|stud(?:y|ies|ying)|school|college|universit(?:y|ies)|degree|masters?|phd|doctorate|mba)\b", 2.0),
        (r"\b(?:exam|exams|examination|test|scholarship|admission|academic|learning|research|student|vidya|siddhamsa)\b", 1.9),
        (r"(?:शिक्षा|पढ़ाई|विद्या|परीक्षा|कॉलेज|विश्वविद्यालय|डिग्री)", 2.0),
    ],
    "property": [
        (r"\b(?:propert(?:y|ies)|real estate|land|landed|plot|buy(?:ing)? a (?:house|home|flat|apartment)|house purchase)\b", 2.2),
        (r"\b(?:home ownership|apartment|flat|condo|mortgage|residence|homeland|vehicle|vehicles|car|conveyance|chaturthamsa)\b", 1.9),
        (r"(?:संपत्ति|मकान|घर|जमीन|ज़मीन|भूमि|वाहन|चतुर्थांश)", 2.1),
    ],
    "parents": [
        (r"\b(?:parent|parents|mother|mom|mum|maternal|father|dad|paternal|ancestral|elders|family of origin)\b", 2.2),
        (r"\b(?:matru|pitru|dwadasamsa|dwadashamsha)\b", 2.2),
        (r"(?:माता|पिता|माँ|बाप|माता-पिता|पैतृक|द्वादशांश)", 2.2),
    ],
    "siblings": [
        (r"\b(?:sibling|siblings|brother|brothers|sister|sisters|younger brother|elder brother|co-?born|coborn)\b", 2.3),
        (r"\b(?:sahaja|bhratru|drekkana|dreshkana)\b", 2.2),
        (r"(?:भाई|बहन|सहोदर|भ्रातृ|द्रेष्काण)", 2.3),
    ],
    "spirituality": [
        (r"\b(?:spiritual(?:ity)?|meditat(?:e|ion)|moksha|liberation|dharma|life purpose|soul|devotion|bhakti|sadhana|ashram)\b", 2.0),
        (r"\b(?:atmakaraka|karakamsa|karakamsha|vimsamsa|past life)\b", 2.0),
        (r"(?:आध्यात्म|अध्यात्म|मोक्ष|धर्म|साधना|ध्यान|भक्ति)", 2.0),
    ],
    "remedies": [
        (r"\b(?:remed(?:y|ies)|upaya|gemstone|gemstones|ratna|mantra|japa|donation|dana|charity|fasting|vrata|shanti|propitiat(?:e|ion))\b", 2.2),
        (r"(?:उपाय|रत्न|मंत्र|दान|व्रत|शांति|पूजा)", 2.2),
    ],
    "nature": [
        (r"\b(?:nature|personality|character|temperament|who am i|behavio(?:u)?r|strengths and weaknesses|overall life|comprehensive|full reading|life pattern)\b", 1.9),
        (r"(?:स्वभाव|व्यक्तित्व|प्रकृति|संपूर्ण कुंडली)", 1.9),
    ],
}

# Canonical outcome labels per topic for structured linked-outcome decomposition.
TOPIC_OUTCOME_LABELS: dict[str, str] = {
    "career": "Vocation, work role, and professional standing",
    "business": "Self-employment, enterprise structure, and commercial viability",
    "marriage": "Marriage, partnership quality, and relational conditions",
    "compatibility": "Two-chart relational compatibility and mutual dynamics",
    "travel": "Foreign move, travel, or change of residence",
    "money": "Earnings, savings accumulation, liabilities, and financial stability",
    "children": "Children, fertility, and parental indicators",
    "health": "Vitality, constitution, and health resilience",
    "education": "Education, study focus, and academic fruition",
    "property": "Home, landed property, vehicles, and domestic base",
    "parents": "Parents (mother and father) and family-of-origin themes",
    "siblings": "Siblings (co-born), courage, and fraternal relations",
    "spirituality": "Inner orientation, dharma, and contemplative practice",
    "remedies": "Traditional Parashari remedial measures (upaya)",
    "nature": "Temperament, core character, and life orientation",
    "timing": "Active planetary period and transit timing",
    "general": "Core natal chart structure and primary life themes",
}

# Exception/cancellation search formulations per domain so lookups never omit controlling exceptions.
EXCEPTION_QUERIES: dict[str, str] = {
    "career": "neecha bhanga combustion retrograde yoga bhanga tenth lord cancellation",
    "business": "neecha bhanga seventh tenth lord affliction yoga bhanga loss exception",
    "marriage": "neecha bhanga combustion seventh house affliction cancellation benefic Jupiter Kuja dosha",
    "compatibility": "seventh house affliction cancellation benefic aspect Venus Moon strength",
    "travel": "fourth twelfth lord strength benefic aspect reversal homeland return",
    "money": "daridra yoga kemadruma bhanga cancellation second eleventh lord affliction",
    "children": "fifth house affliction santana delay cancellation benefic Jupiter exception",
    "health": "balarishta cancellation benefic aspect lagna lord kendra protection",
    "property": "fourth house affliction Mars Saturn benefic aspect cancellation",
    "parents": "fourth ninth house Sun Moon affliction benefic aspect protection",
    "siblings": "third house Mars affliction benefic aspect co-born exception",
    "timing": "gochara vedha obstruction dasha sandhi combustion debilitation exception",
    "default": "neecha bhanga combustion planetary war benefic aspect cancellation exception",
}

PEOPLE_PATTERNS: list[tuple[str, str]] = [
    ("spouse_or_partner", r"\b(?:spouse|wife|husband|partner|fiancee?|boyfriend|girlfriend|marri(?:age|ed)|marry)\b|(?:पत्नी|पति|जीवनसाथी|विवाह|शादी)"),
    ("mother", r"\b(?:mother|mom|mum|maternal)\b|(?:माता|माँ)"),
    ("father", r"\b(?:father|dad|paternal)\b|(?:पिता)"),
    ("parents", r"\b(?:parent|parents)\b|(?:माता-पिता)"),
    ("children", r"\b(?:child|children|son|daughter|baby|kid|kids|progeny)\b|(?:संतान|पुत्र|पुत्री|बच्चे)"),
    ("siblings", r"\b(?:sibling|siblings|brother|sister|co-?born)\b|(?:भाई|बहन|सहोदर)"),
    ("business_partner", r"\b(?:business partner|co-?founder|investor|client)\b"),
    ("employer_or_colleagues", r"\b(?:boss|manager|employer|superior|colleague|coworker)\b"),
]

TRADITION_PATTERNS: list[tuple[str, str, bool, str]] = [
    ("jaimini", r"\b(?:jaimini|karakamsa|karakamsha|atmakaraka|amatyakaraka|darakaraka|upapada|arudha|chara\s*dasha|narayana\s*dasha)\b",
     True, "BPHS Ch. 8/29/32–33 Jaimini-compatible chapters only; keep sign-aspect frame explicit and separate from Graha Drishti."),
    ("tajaka", r"\b(?:tajaka|tajika|varshaphal(?:a)?|muntha|saham|ithasala|annual solar return)\b",
     False, "Tajaka/Varshaphala prose is outside the approved classical corpus; disclose corpus boundary and do not invent Tajaka rules."),
    ("kp", r"\b(?:krishnamurti|kp\s+(?:system|astrology|sub\s*lord)|sub[- ]lord|cuspal interlink)\b",
     False, "KP (Krishnamurti Paddhati) is outside the approved classical corpus; disclose and offer Parashari analysis only."),
    ("western_tropical", r"\b(?:tropical zodiac|western astrology|pluto|neptune|uranus|sun sign horoscope|progressed chart)\b",
     False, "Western/tropical and outer-planet doctrine are outside the approved sidereal Parashari corpus."),
    ("prashna", r"\b(?:prashna|prasna|horary)\b",
     False, "Prashna (horary) requires a dedicated Prashna sastra outside the approved natal corpus."),
    ("muhurta", r"\b(?:muhurta|muhurat|electional|auspicious time to start|best hour to sign)\b",
     False, "Electional Muhurta rules are outside the approved natal horoscopy corpus."),
]

# Past-tense declarative background indicators (sentence/clause level).
_PAST_EVENT_VERBS = re.compile(
    r"\b(?:i|we|my\s+\w+|he|she|they)\s+"
    r"(?:was|were|had|got|graduated|completed|finished|married|divorced|separated|moved|relocated|"
    r"joined|started|left|lost|quit|resigned|bought|sold|purchased|met|had\s+a\s+child|gave\s+birth|"
    r"worked|lived|studied|came|went|passed|failed|switched|changed|launched|founded|retired|suffered|recovered)\b"
    r"|\b(?:since|back\s+in|born\s+in|graduated\s+in|married\s+in|joined\s+in|moved\s+in|started\s+in|after\s+(?:getting\s+)?\w+ing\s+in)\s+(?:19|20)\d{2}\b",
    re.I,
)
_INTERROGATIVE_CUE = re.compile(
    r"\?|\b(?:will|would|shall|should|can|could|may|might|when|what|which|where|who|why|how|is|are|do|does|did|tell\s+me|explain|analyze|analyse|assess|predict|check|look\s+like)\b"
    r"|(?:क्या|कब|कैसा|कैसी|कैसे|कौन|कहाँ|क्यों|बताएं|बताइए)",
    re.I,
)
_MAIN_GOAL_CUE = re.compile(
    r"^\s*(?:will\s+i|can\s+i|should\s+i|am\s+i\s+(?:going|likely)\s+to|when\s+(?:will|can|do)\s+i|how\s+(?:does|will|is)\s+my|what\s+(?:does|will|is|career|job|work))\s+([^?,.;]{3,50})",
    re.I,
)

_TIMING_WORD_PATTERNS = re.compile(
    r"\b(?:when|timing|timeline|time\s*frame|timeframe|window|period|periods|dasha|dasa|mahadasha|antardasha|"
    r"bhukti|pratyantardasha|narayana|gochara|transit|transits|upcoming|soon|near\s+future|"
    r"this\s+(?:year|month|quarter|week)|next\s+(?:year|month|quarter|week)|coming\s+(?:year|month|months|years|quarter)|"
    r"current\s+(?:period|phase|dasha|time|year|month)|right\s+now|currently|presently|at\s+present|"
    r"(?:next|coming|within(?:\s+the\s+next)?|in\s+the\s+next|over\s+the\s+next|for\s+the\s+next)\s+"
    r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|eighteen|twenty[- ]four|thirty|sixty|ninety|few|couple(?:\s+of)?)\s+"
    r"(?:day|days|week|weeks|month|months|year|years)|"
    r"q[1-4]\s*20\d{2}|(?:first|second|1st|2nd)\s+half\s+of\s+20\d{2}|(?:early|mid|late)[- ]20\d{2})\b"
    r"|(?:कब|दशा|महादशा|अंतर्दशा|गोचर|अगले\s+(?:\S+\s+)?(?:महीने|महीनों|साल|वर्ष|हफ्ते|दिन)|इस\s+(?:साल|वर्ष|महीने)|वर्तमान\s+समय)",
    re.I,
)


def _add_months(base: dt.date, months: int) -> dt.date:
    total = (base.year * 12 + (base.month - 1)) + months
    year = min(2399, total // 12)
    month = (total % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return dt.date(year, month, min(base.day, last_day))


def _month_bounds(year: int, month: int) -> tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def _parse_count(token: str) -> int | None:
    clean = token.strip().lower()
    if clean.isdigit():
        return int(clean)
    return NUMBER_WORDS.get(clean)


def split_background_and_query_clauses(question: str, reference_date: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Separate reported historical background clauses from active inquiry clauses."""
    ref_year = dt.date.fromisoformat(reference_date).year
    # Split sentences first on `.`, `!`, `?`, `;` preserving `?`.
    raw_sentences = [s.strip() for s in re.findall(r"[^.!?;]+[.!?;]?", question) if s.strip()]
    query_clauses: list[str] = []
    background: list[dict[str, Any]] = []

    for sent in raw_sentences:
        # Handle leading subordinate historical clause inside a question:
        # e.g., "After getting married in 2019, will I move abroad in 2027?"
        # or "I joined my company in 2020 and want to know if I will get promoted in 2027?"
        lead_match = re.match(
            r"^((?:after|since|before|following|having|when\s+i|although\s+i|though\s+i)[^,]{4,80}\b((?:19|20)\d{2})\b[^,]*),\s*(.+)$",
            sent,
            flags=re.I,
        )
        if lead_match:
            bg_text, yr_str, rest = lead_match.group(1).strip(), lead_match.group(2), lead_match.group(3).strip()
            yr = int(yr_str)
            if yr <= ref_year:
                background.append({
                    "text": bg_text,
                    "year": yr,
                    "date_range": [f"{yr:04d}-01-01", f"{yr:04d}-12-31"],
                })
                sent = rest

        coord_match = re.match(
            r"^([^?]{4,90}\b((?:19|20)\d{2})\b)\s*(?:,\s*(?:and|but|so)\s+|\s+(?:and\s+(?:now\s+)?(?:will|want|would|can|should)|but\s+(?:will|can|should)))\s*(.+)$",
            sent,
            flags=re.I,
        )
        if coord_match and _PAST_EVENT_VERBS.search(coord_match.group(1)):
            bg_text, yr_str, rest = coord_match.group(1).strip(), coord_match.group(2), coord_match.group(3).strip()
            yr = int(yr_str)
            if yr <= ref_year:
                background.append({
                    "text": bg_text,
                    "year": yr,
                    "date_range": [f"{yr:04d}-01-01", f"{yr:04d}-12-31"],
                })
                sent = rest

        years = [int(y) for y in re.findall(r"\b((?:19|20)\d{2})\b", sent)]
        is_question = "?" in sent or bool(re.match(
            r"^\s*(?:will|would|shall|should|can|could|may|might|when|what|which|where|who|why|how|is|are|do|does|did|tell|explain|analyze|analyse|assess|predict|check|क्या|कब|कैसा|कैसी|कैसे|कौन|क्यों|बताएं|बताइए)\b",
            sent, re.I,
        ))
        has_past_event = bool(_PAST_EVENT_VERBS.search(sent))
        all_years_past = bool(years) and all(y < ref_year for y in years)

        if not is_question and has_past_event and (all_years_past or not _INTERROGATIVE_CUE.search(sent)):
            entry: dict[str, Any] = {"text": sent.rstrip(". ")}
            if years:
                entry["year"] = years[0]
                entry["years"] = years
                entry["date_range"] = [f"{min(years):04d}-01-01", f"{max(years):04d}-12-31"]
            background.append(entry)
        else:
            query_clauses.append(sent)

    if not query_clauses:
        query_clauses = [question.strip()]
    return query_clauses, background


def resolve_temporal_expression(
    question: str,
    *,
    reference_date: str,
    explicit_start: str | None = None,
    explicit_end: str | None = None,
) -> dict[str, Any]:
    """Resolve timing activation and exact user-local window while isolating historical background years."""
    ref = dt.date.fromisoformat(reference_date)
    query_clauses, background = split_background_and_query_clauses(question, reference_date)
    active_text = " ".join(query_clauses)
    lower = active_text.lower()

    if explicit_start or explicit_end:
        start = explicit_start or reference_date
        end = explicit_end or min(dt.date(2399, 12, 31), dt.date.fromisoformat(start) + dt.timedelta(days=730)).isoformat()
        return {
            "timing": True,
            "reference_date": reference_date,
            "start": start,
            "end": end,
            "kind": "explicit_cli",
            "expression": f"{start}..{end}",
            "background_events": background,
        }

    # 1. Explicit ISO dates in active query clause
    iso_dates = re.findall(r"\b(20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))\b", active_text)
    if iso_dates:
        s_date = min(iso_dates)
        e_date = max(iso_dates)
        return {
            "timing": True, "reference_date": reference_date,
            "start": s_date, "end": e_date, "kind": "explicit_date",
            "expression": " .. ".join(iso_dates), "background_events": background,
        }

    # 2. Month-range with year(s): e.g. "between March 2027 and August 2027" or "March to August 2027"
    month_names = "|".join(sorted((re.escape(k) for k in MONTH_MAP), key=len, reverse=True))
    m_range = re.search(
        rf"(?<!\w)({month_names})\s*(20\d{{2}})?\s*(?:to|through|until|till|and|[-–—])\s*({month_names})\s*(20\d{{2}})(?!\w)",
        lower,
    )
    if m_range:
        m1 = MONTH_MAP[m_range.group(1)]
        y2 = int(m_range.group(4))
        y1 = int(m_range.group(2)) if m_range.group(2) else y2
        m2 = MONTH_MAP[m_range.group(3)]
        s_date, _ = _month_bounds(y1, m1)
        _, e_date = _month_bounds(y2, m2)
        if e_date >= s_date:
            return {
                "timing": True, "reference_date": reference_date,
                "start": s_date, "end": e_date, "kind": "month_range",
                "expression": m_range.group(0), "background_events": background,
            }

    # 3. Single named Month + Year: e.g. "February 2027", "Feb 2028", "फरवरी 2027"
    m_single = re.search(rf"(?<!\w)({month_names})\s+(?:of\s+)?((?:19|20)\d{{2}})(?!\w)", lower)
    if m_single:
        month = MONTH_MAP[m_single.group(1)]
        year = int(m_single.group(2))
        s_date, e_date = _month_bounds(year, month)
        return {
            "timing": True, "reference_date": reference_date,
            "start": s_date, "end": e_date, "kind": "calendar_month",
            "expression": m_single.group(0), "background_events": background,
        }

    # 4. Quarter / Half / Early-Mid-Late Year
    q_match = re.search(r"\bq([1-4])\s*(?:of\s+)?(20\d{2})\b", lower)
    if q_match:
        q, yr = int(q_match.group(1)), int(q_match.group(2))
        m1 = (q - 1) * 3 + 1
        s_date, _ = _month_bounds(yr, m1)
        _, e_date = _month_bounds(yr, m1 + 2)
        return {
            "timing": True, "reference_date": reference_date,
            "start": s_date, "end": e_date, "kind": "calendar_quarter",
            "expression": q_match.group(0), "background_events": background,
        }

    h_match = re.search(r"\b(first|1st|second|2nd)\s+half\s+of\s+(20\d{2})\b", lower)
    if h_match:
        first = h_match.group(1) in ("first", "1st")
        yr = int(h_match.group(2))
        s_date, e_date = (f"{yr:04d}-01-01", f"{yr:04d}-06-30") if first else (f"{yr:04d}-07-01", f"{yr:04d}-12-31")
        return {
            "timing": True, "reference_date": reference_date,
            "start": s_date, "end": e_date, "kind": "half_year",
            "expression": h_match.group(0), "background_events": background,
        }

    eml_match = re.search(r"\b(early|mid|late)[- ](20\d{2})\b", lower)
    if eml_match:
        part, yr = eml_match.group(1), int(eml_match.group(2))
        bounds = {
            "early": (f"{yr:04d}-01-01", f"{yr:04d}-04-30"),
            "mid": (f"{yr:04d}-05-01", f"{yr:04d}-08-31"),
            "late": (f"{yr:04d}-09-01", f"{yr:04d}-12-31"),
        }[part]
        return {
            "timing": True, "reference_date": reference_date,
            "start": bounds[0], "end": bounds[1], "kind": "sub_year",
            "expression": eml_match.group(0), "background_events": background,
        }

    # 5. Relative durations from explicit user-local reference_date (English + Hindi)
    num_tokens = "|".join(sorted((re.escape(k) for k in NUMBER_WORDS), key=len, reverse=True))
    rel_en = re.search(
        rf"\b(?:in\s+the\s+next|within(?:\s+the\s+next)?|over\s+the\s+(?:next|coming)|for\s+the\s+next|next|coming)\s+"
        rf"(\d+|{num_tokens})\s+(day|days|week|weeks|month|months|year|years)\b",
        lower,
    )
    if rel_en:
        n = _parse_count(rel_en.group(1)) or 1
        unit = rel_en.group(2)
        if unit.startswith("day"):
            end_dt = ref + dt.timedelta(days=min(n, 3650))
            kind = "relative_days"
        elif unit.startswith("week"):
            end_dt = ref + dt.timedelta(days=min(n * 7, 3650))
            kind = "relative_weeks"
        elif unit.startswith("month"):
            end_dt = _add_months(ref, min(n, 120))
            kind = "relative_months"
        else:
            end_dt = _add_months(ref, min(n * 12, 119))
            kind = "relative_years"
        end_dt = min(dt.date(2399, 12, 31), end_dt)
        return {
            "timing": True, "reference_date": reference_date,
            "start": ref.isoformat(), "end": end_dt.isoformat(),
            "kind": kind, "expression": rel_en.group(0), "background_events": background,
        }

    rel_hi = re.search(rf"अगले\s+(\d+|{num_tokens})\s+(दिन|दिनों|हफ्ते|हफ्तों|सप्ताह|महीने|महीनों|माह|साल|सालों|वर्ष|वर्षों)", active_text)
    if rel_hi:
        n = _parse_count(rel_hi.group(1)) or 1
        unit = rel_hi.group(2)
        if unit in ("दिन", "दिनों"):
            end_dt = ref + dt.timedelta(days=min(n, 3650))
            kind = "relative_days"
        elif unit in ("हफ्ते", "हफ्तों", "सप्ताह"):
            end_dt = ref + dt.timedelta(days=min(n * 7, 3650))
            kind = "relative_weeks"
        elif unit in ("महीने", "महीनों", "माह"):
            end_dt = _add_months(ref, min(n, 120))
            kind = "relative_months"
        else:
            end_dt = _add_months(ref, min(n * 12, 119))
            kind = "relative_years"
        return {
            "timing": True, "reference_date": reference_date,
            "start": ref.isoformat(), "end": min(dt.date(2399, 12, 31), end_dt).isoformat(),
            "kind": kind, "expression": rel_hi.group(0), "background_events": background,
        }

    # 6. Deictic calendar windows ("this month", "next month", "this year", "next year", "coming year", "this quarter", "next quarter")
    if re.search(r"\bthis\s+month\b|इस\s+महीने", lower):
        s_date, e_date = _month_bounds(ref.year, ref.month)
        return {"timing": True, "reference_date": reference_date, "start": s_date, "end": e_date,
                "kind": "calendar_month", "expression": "this month", "background_events": background}
    if re.search(r"\b(?:next|coming)\s+month\b|अगले\s+महीने", lower):
        nm = _add_months(ref.replace(day=1), 1)
        s_date, e_date = _month_bounds(nm.year, nm.month)
        return {"timing": True, "reference_date": reference_date, "start": s_date, "end": e_date,
                "kind": "calendar_month", "expression": "next month", "background_events": background}
    if re.search(r"\bthis\s+quarter\b", lower):
        q0 = ((ref.month - 1) // 3) * 3 + 1
        s_date, _ = _month_bounds(ref.year, q0)
        _, e_date = _month_bounds(ref.year, q0 + 2)
        return {"timing": True, "reference_date": reference_date, "start": s_date, "end": e_date,
                "kind": "calendar_quarter", "expression": "this quarter", "background_events": background}
    if re.search(r"\b(?:next|coming)\s+quarter\b", lower):
        q0 = ((ref.month - 1) // 3) * 3 + 1
        nq = _add_months(dt.date(ref.year, q0, 1), 3)
        s_date, _ = _month_bounds(nq.year, nq.month)
        _, e_date = _month_bounds(nq.year, nq.month + 2)
        return {"timing": True, "reference_date": reference_date, "start": s_date, "end": e_date,
                "kind": "calendar_quarter", "expression": "next quarter", "background_events": background}
    if re.search(r"\b(?:next|coming)\s+year\b|अगले\s+(?:साल|वर्ष)", lower):
        yr = min(2399, ref.year + 1)
        return {"timing": True, "reference_date": reference_date, "start": f"{yr:04d}-01-01", "end": f"{yr:04d}-12-31",
                "kind": "calendar_year", "expression": "next year", "background_events": background}
    if re.search(r"\bthis\s+year\b|इस\s+(?:साल|वर्ष)", lower):
        yr = ref.year
        return {"timing": True, "reference_date": reference_date, "start": f"{yr:04d}-01-01", "end": f"{yr:04d}-12-31",
                "kind": "calendar_year", "expression": "this year", "background_events": background}

    # 7. Calendar years inside ACTIVE query clauses only (excluding isolated past-event references!)
    active_years: list[int] = []
    for match in re.finditer(r"\b((?:19|20)\d{2})\b", active_text):
        yr = int(match.group(1))
        if not 1800 <= yr <= 2399:
            continue
        # Double-check immediate left context for background-only prepositions like "graduated in 2018" or "born in 1990"
        left = active_text[max(0, match.start() - 36): match.start()].lower()
        if yr < ref.year and re.search(r"\b(?:born|graduated|married|joined|moved|started|since|back)\s+(?:in\s+)?$", left):
            background.append({"text": active_text[max(0, match.start() - 36): match.end()].strip(),
                               "year": yr, "date_range": [f"{yr:04d}-01-01", f"{yr:04d}-12-31"]})
            continue
        active_years.append(yr)
    active_years = sorted(set(active_years))
    if active_years:
        # If both a past year and a future/current year survived in one sentence, only retain future/current unless an explicit range joins them.
        if any(y >= ref.year for y in active_years) and any(y < ref.year for y in active_years):
            explicit_span = re.search(r"\b(?:19|20)\d{2}\s*(?:to|through|until|and|[-–—])\s*20\d{2}\b", lower)
            if not explicit_span:
                for old_y in [y for y in active_years if y < ref.year]:
                    background.append({"text": f"historical year {old_y}", "year": old_y,
                                       "date_range": [f"{old_y:04d}-01-01", f"{old_y:04d}-12-31"]})
                active_years = [y for y in active_years if y >= ref.year]
        s_date, e_date = f"{active_years[0]:04d}-01-01", f"{active_years[-1]:04d}-12-31"
        return {
            "timing": True, "reference_date": reference_date,
            "start": s_date, "end": e_date, "kind": "calendar_year",
            "expression": ", ".join(str(y) for y in active_years), "background_events": background,
        }

    # 8. Open-ended timing questions ("When will I get married?", "What is my current dasha?")
    if _TIMING_WORD_PATTERNS.search(active_text):
        default_end = min(dt.date(2399, 12, 31), ref + dt.timedelta(days=730)).isoformat()
        return {
            "timing": True, "reference_date": reference_date,
            "start": reference_date, "end": default_end,
            "kind": "open_timing_horizon", "expression": "open timing request",
            "background_events": background,
        }

    # No timing requested — pure natal inquiry!
    default_end = min(dt.date(2399, 12, 31), ref + dt.timedelta(days=730)).isoformat()
    return {
        "timing": False, "reference_date": reference_date,
        "start": reference_date, "end": default_end,
        "kind": "natal_only", "expression": None,
        "background_events": background,
    }


def score_topics(
    question: str,
    *,
    reference_date: str | None = None,
    catalog: dict[str, Any] | None = None,
) -> list[tuple[str, float]]:
    """Score all matching life domains in the active inquiry, boosting the main-clause target."""
    ref_date = reference_date or dt.date.today().isoformat()
    query_clauses, _ = split_background_and_query_clauses(question, ref_date)
    active = " ".join(query_clauses)
    lower = active.casefold()

    goal_match = _MAIN_GOAL_CUE.search(active)
    goal_span = goal_match.group(1).casefold() if goal_match else ""

    scores: dict[str, float] = {}
    for topic, patterns in TOPIC_PATTERNS.items():
        if catalog is not None and topic not in catalog:
            continue
        total = 0.0
        for pat, weight in patterns:
            if re.search(pat, active, flags=re.I):
                total += weight
                if goal_span and re.search(pat, goal_span, flags=re.I):
                    # Boost the main syntactic predicate (e.g., "Will I move abroad" in
                    # "Will I move abroad for work after marriage in 2027?").
                    total += 1.2
        if total > 0:
            scores[topic] = round(total, 2)

    # Also honor any extra user-configured keywords in instructions/topics.json
    if catalog:
        for topic, entry in catalog.items():
            if topic in ("general", "timing"):
                continue
            extra = sum(
                1.0
                for kw in entry.get("keywords", ())
                if re.search(r"(?<!\w)" + re.escape(kw.casefold()) + r"(?!\w)", lower)
            )
            if extra > 0 and topic not in scores:
                scores[topic] = round(extra, 2)

    # When compatibility is explicitly requested alongside marriage words, keep compatibility primary.
    if "compatibility" in scores and "marriage" in scores:
        scores["compatibility"] = round(scores["compatibility"] + 1.5, 2)

    # Sort descending by score, then earliest occurrence in active text for deterministic tie-breaking.
    def _sort_key(item: tuple[str, float]) -> tuple[float, str]:
        return (-item[1], item[0])

    return sorted(scores.items(), key=_sort_key)


def detect_people(question: str) -> list[str]:
    people = ["native"]
    for label, pat in PEOPLE_PATTERNS:
        if re.search(pat, question, flags=re.I) and label not in people:
            people.append(label)
    return people


def detect_traditions(question: str) -> dict[str, Any]:
    requested: list[str] = []
    unsupported: list[dict[str, str]] = []
    notes: list[str] = []
    for name, pat, supported, note in TRADITION_PATTERNS:
        if re.search(pat, question, flags=re.I):
            if supported:
                requested.append(name)
                notes.append(note)
            else:
                unsupported.append({"tradition": name, "disclosure": note})
    primary = "parashari"
    if "jaimini" in requested and "parashari" not in requested:
        requested.insert(0, "parashari")
    elif not requested:
        requested = ["parashari"]
    return {
        "primary": primary,
        "active_traditions": requested,
        "unsupported_requests": unsupported,
        "frame_notes": notes,
    }


def build_question_plan(
    question: str,
    *,
    reference_date: str,
    catalog: dict[str, Any],
    override_topic: str | None = None,
    explicit_start: str | None = None,
    explicit_end: str | None = None,
) -> dict[str, Any]:
    """Produce a complete, multi-facet consultation question plan."""
    if override_topic and override_topic not in catalog:
        raise ValueError(f"Unknown topic {override_topic!r}; choose from {', '.join(catalog)}")

    temporal = resolve_temporal_expression(
        question,
        reference_date=reference_date,
        explicit_start=explicit_start,
        explicit_end=explicit_end,
    )
    ranked = score_topics(question, reference_date=reference_date, catalog=catalog)
    detected_topics = [t for t, score in ranked if score >= 1.5] or [t for t, _ in ranked[:1]]

    if override_topic:
        primary_topic = override_topic
        topics = [override_topic] + [t for t in detected_topics if t != override_topic]
    elif detected_topics:
        primary_topic = detected_topics[0]
        topics = detected_topics[:4]
    elif temporal["timing"]:
        primary_topic = "timing"
        topics = ["timing"]
    else:
        primary_topic = "general"
        topics = ["general"]

    timing = bool(temporal["timing"] or primary_topic == "timing")
    is_compound = len([t for t in topics if t not in ("timing", "general")]) >= 2

    # Linked sub-outcomes across all active facets
    linked_outcomes: list[dict[str, Any]] = []
    idx = 1
    for t in topics:
        if t == "timing" and len(topics) > 1:
            continue
        entry = catalog.get(t, {})
        linked_outcomes.append({
            "id": f"O{idx}",
            "topic": t,
            "label": TOPIC_OUTCOME_LABELS.get(t, entry.get("label", t)),
            "houses": list(entry.get("houses", [])),
            "kind": "compatibility" if t == "compatibility" else "tendency",
            "timed": False,
            "role": "primary" if idx == 1 else "linked_facet",
        })
        idx += 1
    if timing:
        t_kind = (
            "active_period"
            if temporal["kind"] in ("calendar_month", "calendar_quarter", "half_year", "sub_year",
                                    "relative_months", "relative_weeks", "relative_days")
            else "active_period"
        )
        linked_outcomes.append({
            "id": f"O{idx}",
            "topic": "timing",
            "label": f"Period and transit activation for {temporal['start']}..{temporal['end']}"[:96],
            "houses": [],
            "kind": t_kind,
            "timed": True,
            "linked_to": [o["id"] for o in linked_outcomes],
            "window": {"start": temporal["start"], "end": temporal["end"], "kind": temporal["kind"]},
            "role": "timing_synthesis" if len(linked_outcomes) >= 1 else "primary",
        })

    # Union of relevant houses and chart capability paths across ALL detected topics
    houses: list[int] = []
    paths: list[str] = []
    for t in topics:
        entry = catalog.get(t, {})
        for h in entry.get("houses", ()):
            if h not in houses:
                houses.append(h)
        for p in entry.get("paths", ()):
            if p not in paths:
                paths.append(p)
    if timing:
        for p in catalog.get("timing", {}).get("paths", ()):
            if p not in paths:
                paths.append(p)

    # Reformulate candidate classical searches:
    # (1) exact normalized user inquiry, (2) per-topic method formulations, (3) controlling exception/cancellation queries
    candidate_searches: list[dict[str, str]] = []
    if ref_tools.terms(question, expand=True):
        candidate_searches.append({"kind": "user_question", "topic": primary_topic, "query": question})
    for t in topics[:3]:
        q_list = catalog.get(t, {}).get("reference_queries", [])
        take = 2 if t == primary_topic else 1
        for q in q_list[:take]:
            candidate_searches.append({"kind": "method", "topic": t, "query": q})
        ex_q = EXCEPTION_QUERIES.get(t)
        if ex_q:
            candidate_searches.append({"kind": "exception", "topic": t, "query": ex_q})
    if timing:
        for q in catalog.get("timing", {}).get("reference_queries", [])[:1]:
            candidate_searches.append({"kind": "timing_method", "topic": "timing", "query": q})
        candidate_searches.append({"kind": "timing_exception", "topic": "timing", "query": EXCEPTION_QUERIES["timing"]})
    if not any(s["kind"].endswith("exception") for s in candidate_searches):
        candidate_searches.append({"kind": "exception", "topic": primary_topic, "query": EXCEPTION_QUERIES["default"]})

    # Deduplicate candidate searches preserving order
    seen_q: set[str] = set()
    dedup_searches: list[dict[str, str]] = []
    for item in candidate_searches:
        if item["query"] not in seen_q:
            seen_q.add(item["query"])
            dedup_searches.append(item)

    requested_outputs = ["natal_tendency"]
    if is_compound:
        requested_outputs.append("linked_outcomes")
    if primary_topic == "compatibility":
        requested_outputs.append("two_chart_comparison")
    if timing:
        if temporal["kind"] in ("calendar_month", "calendar_quarter", "half_year", "sub_year", "relative_months", "relative_weeks", "relative_days"):
            requested_outputs.append("active_period")
        requested_outputs.append("timing_window")

    people = detect_people(question)
    traditions = detect_traditions(question)

    return {
        "question": question,
        "primary_topic": primary_topic,
        "topics": topics,
        "topic_scores": dict(ranked),
        "is_compound": is_compound,
        "timing": timing,
        "reference_date": reference_date,
        "start": temporal["start"] if timing else None,
        "end": temporal["end"] if timing else None,
        "window": {
            "start": temporal["start"],
            "end": temporal["end"],
            "kind": temporal["kind"],
            "expression": temporal["expression"],
            "reference_date": reference_date,
        } if timing else None,
        "background_events": temporal["background_events"],
        "people": people,
        "requires_partner_chart": primary_topic == "compatibility",
        "tradition": traditions,
        "requested_outputs": requested_outputs,
        "houses": houses,
        "capability_paths": paths,
        "linked_outcomes": linked_outcomes,
        "candidate_searches": dedup_searches,
    }
