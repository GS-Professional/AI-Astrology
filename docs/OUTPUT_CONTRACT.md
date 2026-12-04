# Output and memory contract

This document tells the agent exactly what the system writes, which file is authoritative for each purpose, and how to access large charts without wasting context.

## Runtime workspace

```text
workspace/
├── MEMORY.md                         # global router; read through python astro.py context
├── active_chart                      # active chart ID
├── turns.jsonl                       # exact intake and other non-reading turns
├── cache/
│   └── references.sqlite3            # generated local book index
└── charts/
    └── CHART_ID/
        ├── profile.json              # resolved birth input, settings, identity fingerprint
        ├── chart.json                # canonical complete natal computation; do not hand-edit
        ├── chart_index.json          # every section’s size, keys, row count, and error count
        ├── summary.json              # compact keyed natal facts and source-path guide
        ├── summary.md                # readable computed planet/house summary
        ├── reading.md                # cumulative plain-English user reading
        ├── MEMORY.md                 # curated always-read native memory
        ├── state.json                # last event/query and completed-query index
        ├── contexts/
        │   └── DATED_CACHE_KEY.json  # fresh dynamic calculations, reused only for identical scope
        ├── queries/
        │   └── Q0001/
        │       ├── study.json, study.md    # question scope, reading order, and named checks
        │       ├── method.json             # classical rules and planned tests, accepted before evidence
        │       ├── opened_sources.json     # passage IDs and content hashes
        │       ├── synthesis.json          # check coverage and connected findings
        │       ├── question.txt
        │       ├── plan.md
        │       ├── evidence.md       # compact query brief; read first
        │       ├── evidence.json     # focused facts; mirrors canonical path structure
        │       ├── context.json      # dated period and transit data; storage-deduplicated
        │       ├── analysis.md       # internal evidence/reasoning report
        │       ├── public_answer.md  # jargon-free answer appended to reading.md
        │       ├── verification.json
        │       ├── event.json        # latest logged event for this query
        │       └── research/
        │           ├── README.md     # research map and reference IDs
        │           ├── index.json
        │           └── 01.md ...     # ranked passages; open full sections before citing
        └── memory/
            └── events.jsonl          # append-only complete consultation history
```

The package contains output examples and templates. The files shown above are created in the workspace at runtime.

## Authority by question

| Need | Authoritative source |
|---|---|
| Resolved birth data and computation settings | `profile.json` and `chart.json.__meta__` |
| Natal positions/houses | `chart.json.core`, or keyed `summary.json` views |
| Current main/sub-period on a new date | The query’s `context.json.dasha.running_vimsottari` |
| Current planetary movements | The query’s `context.json.transits` |
| A defined timing window | That query’s `fine_dasha`, `transit_search`, and sign-period evidence |
| Classical interpretive rule | Full section identified by a stable reference ID in `references/` |
| Previous user question/analysis/answer | `memory/events.jsonl` and the corresponding `queries/QNNNN/` |
| Latest consolidated understanding | Curated `MEMORY.md` plus cumulative `reading.md` |

Never present the initial chart’s `transits`, annual chart, or running period as current on a different date. Explicit `--start`/`--end` values are authoritative; otherwise a year named in the question maps to that calendar year, and “this year”/“next year” resolve from the reference date. `prepare` creates a new context cache key from chart identity, reference date, timing window, and transit-search scope. An identical request against the same chart generation reuses it; a different date or window recomputes only dynamic sections. Date-based snapshots use noon on the reference date in the chart’s fixed birth-offset frame; they are day-level reference points. New timing queries use period and transit evidence rather than generating Tajaka snapshots. The natal cache has a calculation version and integrity check. Query context and evidence are separate integrity-checked snapshots. Use include to add evidence. Event windows use inclusive dates and must be covered for every complete day by the cited period and transit rows. The computation clips at midnight following the final requested date. The same period chain, transit spec, and declared chart conditions must survive both birth-time checks.

## Canonical chart top-level structure

Each full natal `chart.json` contains the following keys. See `examples/` for machine-readable chart and query shapes.

- `__meta__`: schema, engine version/commit, actual birth instant/location/offset, zodiac/node/house settings, and computed sections.
- `__legend__`: indexing and interpretation conventions.
- `__notes__`: source-of-truth and unavailable-value rules.
- The computed sections catalogued below.
- `verdicts`: normalized `present=true`, `false`, or `null` combination ledger.
- `__errors__`: structured unavailable-value records `{section,path,error,code}`.
- `__status__`: per-section status and error count.

A section can be partly available. Inspect the affected paths and any unavailable values before citing the remaining fields. A failed `core` computation stops chart creation. At high latitudes, the whole-sign Ascendant can remain available when alternate house cusps or same-day horizon events are unavailable. The agent must disclose any unavailable value that materially affects the answer.

## Computed section catalog

| Section | Contents and normal reading role |
|---|---|
| `core` | Ascendant, nine grahas, signs, degrees, whole-sign houses, birth stars, basic dignity and state flags |
| `panchanga` | Lunar day, birth star, weekday, sunrise/sunset, yoga/karana and other birth-calendar factors |
| `planet_flags` | Retrogression, closeness to the Sun, planetary states, gandanta and related conditions |
| `house_vars` | House groups, rulers, functional roles, marakas, yogakaraka, argala and related factors |
| `doshas` | Typed affliction checks, including multi-reference Manglik results and exceptions |
| `karakas` | Chara-karaka roles and natural significators |
| `vargas` | Core D2, D3, D7, D9, D10 and D12 charts |
| `vargas_all` | Wider divisional-chart set, including specialized charts; method labels where non-standard |
| `special` | Special ascendants, upagrahas and mixed-chart point calculations |
| `dasha` | Decoded Vimshottari/Yogini timelines and dated running period data. `dasha.yogini_proportional` holds the BPHS-proportional Yogini antardasha calendar (`AD = MD × yogini_years / 36`, own-yogini-first order) — the authoritative Yogini timing view; the raw `dasha.yogini` rows keep the library's equal-eighth split for audit only |
| `fine_dasha` | Finer sub-period calendar for the requested window |
| `applicability` | Conditional planetary/sign-period applicability checks |
| `narayana` | Narayana sign periods, running event layer and D9 companion |
| `rasi_dasha` | Other decoded sign-period families for corroboration |
| `all_dashas` | Complete raw period-system catalog; large and not a default reading source |
| `dasha_decoded` | Decoded companion to the full catalog; access one system at a time |
| `running_dashas` | Current chains across supported period systems at the reference date |
| `sphutas` | Sensitive-point calculations |
| `sahams` | Saham/lot calculations in supported frames |
| `arudhas` | Arudha padas, bhava/graha arudhas, Upapada and specialized arudhas |
| `strengths` | Compact strength summaries, including decoded shadbala where available |
| `strength_full` | Detailed strength components, totals and supporting tables |
| `ashtakavarga` | Compact Bhinna/Sarva Ashtakavarga and labelled sign/house views |
| `ashtakavarga_deep` | Sodhana, prastara and deeper Ashtakavarga tables |
| `yogas` | Curated combination checks with capability information |
| `yogas_all` | Full dynamically discovered combination predicates, present/absent lists and errors |
| `raja_yogas` | Raja-yoga details and pair checks |
| `verdicts` | Unified tri-state combination ledger; missing name means not evaluated |
| `transits` | Dated transit snapshot, houses from Ascendant/Moon, motion and supportive classifications |
| `transit_search` | Request-dependent windows where specified transit conditions hold |
| `varga_transits` | Transit calculations in selected divisional/mixed frames |
| `tajaka` | Annual chart and related year factors at the reference date |
| `tajaka_deep` | Monthly/sixty-hour charts, annual aspects and related deep tables |
| `asta_udaya` | Request-dependent closeness-to-Sun/emergence windows |
| `muhurta` | Election-time factors for the supplied datetime |
| `vratha` | Observance/festival calculations and birth-associated factors |
| `eclipses` | Eclipse-related calculations near the supplied chart time |
| `chakras` | Kota and Sarvatobhadra data views |
| `avakahada` | Birth-name syllable and Avakahada classifications |
| `house_systems` | Alternative cusp calculations, aspects, relationships and labelled specialist frames |
| `charts_extras` | Finer chart factors and additional chart classifications |
| `prashna` | Requires a separately timed horary request in the low-level engine |
| `remedies` | Rule-based traditional measures and gemstone contraindication data; requires careful interpretation |
| `prediction` | Library-bundled prose, not computed facts and not the default interpretive source |
| `alt_engines` | Alternative-engine crosschecks, not the default Drik source |
| `progressions` | Western-origin secondary progressions; excluded from default Vedic readings |
| `hijri` | Calendar conversion data, not an interpretive source |
| `aayu` | Classical strength/longevity tables; never used for death predictions |

Experimental upstream predictors that are absent from the pinned PyJHora source are not fabricated as chart sections.

## Indexing and path rules

- `core.planets` is zero-based in this order: Sun, Moon, Mars, Mercury, Jupiter, Venus, Saturn, Rahu, Ketu.
- `core.houses` is zero-based: `core.houses[0]` is house 1, `[6]` is house 7, and `[9]` is house 10.
- To avoid off-by-one mistakes, use `summary.json.houses.H7` or `evidence.json.__views__.houses.H7` for keyed access.
- Sign indices are 0=Aries through 11=Pisces; display names are already decoded.
- `verdicts.by_name.NAME.present` is `true`, `false`, or `null`. A missing name was not evaluated. Never infer absence from a missing key or an empty present-only list.
- `summary.json` and `evidence.json` are access views. Their values trace back to `chart.json` and dated `context.json`; they are not independent calculations.

## Focused evidence pack

`evidence.json` preserves canonical path structure wherever practical, so the mechanical verifier can resolve citations such as `core.planets[5].house`. It adds:

- `__query__`: exact question, topic, reference date, timing window, birth/settings and source-file information;
- `__views__`: planet-name and house-number keyed lookups;
- `__included_paths__` and `__unavailable_paths__`;
- `birth_sensitivity` with the two nearby birth-time cases, their core and division facts, and dated calendars and scans when requested;
- `__errors__`: relevant canonical and context errors;
- present combination details plus compact absent/unknown verdicts;
- date-window filtering on large period tables when timing was requested.

Use `python astro.py extract --query Q0001 PATH` rather than loading the whole canonical chart. Add an exact canonical path with `include --query Q0001 PATH` when needed, or add a path from that query’s own dated context with `--dated`. This keeps the cited data in the consultation evidence. Use a new query after a chart recomputation if extra natal evidence is needed.

## Classical-reference format

A reference ID looks like `BPHS1:L000920`: book code plus starting source line. Search results include title, heading path, line range and excerpt. The agent must open the full section with `refs get` before relying on it. `research/index.json` records the prepared queries and IDs; `analysis.md` records which IDs were actually used and any additional custom searches.

## Reading and memory semantics

- `study` creates the study and method files. `source` opens and registers full indexed passages. `prepare` requires a completed method, pins its content to the evidence, and creates the synthesis draft. These stages share one query folder. An eligible rule records its source phase and an exact text anchor in each approved passage. The [book guide](../instructions/BOOK_GUIDE.md) defines the source order.
- `validate` and `log` verify the accepted method, coverage of planned checks, exact chart values, and the layers supporting each finding. The logged consultation retains the method and synthesis. See [the source-first method](../instructions/SOURCE_FIRST.md) for the agent's interpretive responsibilities.

- `analysis.md` contains chart paths, classical references, counter-evidence and reasoning summary. It is an evidence report, not private chain-of-thought.
- `public_answer.md` contains one query’s plain-English response. The agent chooses its structure. Each internal finding points to a distinct passage of the public reading through `public_excerpt`.
- `reading.md` appends each public answer under a unique query marker. New entries follow earlier entries chronologically. For a revised interpretation, log the new consultation with `--supersedes Q0001`. The older text is marked superseded and its durable summary is removed from the current memory digest. History still retains the earlier consultation.
- `events.jsonl` stores the complete question, analysis text, answer text, research IDs, birth/settings snapshot, evidence hash, validation result, timestamps, durable note, reading destination choice, and reading hash in one JSON object per line.
- `MEMORY.md` is deliberately shorter: birth-data quality, user preferences/confirmed facts, durable synthesis, corrections, open follow-ups and a recent-query index. Use `history --search "keywords" --full` to retrieve older records beyond the digest. The global intake journal is available through `history --global --full`. The workspace lock serializes CLI writes, and `context` can recover an interrupted publication from the committed journal.
- Logging the identical query payload twice is idempotent: it does not duplicate the event, reading section, or completed-query count.
- `create --force` publishes a new chart generation and preserves `queries/`, `memory/`, `MEMORY.md`, `reading.md`, `state.json`, and the original creation timestamp. Historical query evidence remains unchanged; new preparation uses the recomputed canonical chart.

Passing `validate` checks exact structured evidence, dates, source eligibility, and presence of each finding’s linked passage in the public reading. The agent is responsible for semantic rule application and the accuracy of explanatory prose.
