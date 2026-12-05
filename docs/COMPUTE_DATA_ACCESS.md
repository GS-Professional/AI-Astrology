# Compute-only agent data access

## Snapshot browser

Use `astro.py data` to discover stored JSON values independently of the compact astrology factor projections. It uses the same checked snapshot loader as `extract` and `chart-query`.

Examples (replace CHART with a saved chart ID):

```sh
python astro.py data --chart CHART
python astro.py data --chart CHART --pointer /dasha
python astro.py data --chart CHART --pointer /dasha/vimsottari_timeline --limit 20
python astro.py data --chart CHART --pointer /core/planets/0 --mode value
```

The children mode returns descriptors of immediate children, not the entire subtree. Follow each returned pointer; `--mode value` returns the original JSON value. The exact RFC 6901 encoding supports dictionary keys containing dots, square brackets, slash, tilde, empty strings, and Unicode. Zero, false, null, empty containers, and explicit calculation-error objects are distinct. A stored value is not necessarily a verified calculation.

The response carries source snapshot identity, total and returned child counts, completeness and a continuation cursor. Repeat the same request with `--cursor TOKEN` to advance. Changing snapshot, pointer, mode, limit, or byte budget invalidates the cursor. Use `--snapshot SHA256` on subsequent requests when exact snapshot continuity matters. A single oversized value raises an explicit error; drill down into a container or explicitly increase the budget (up to 2,000,000 bytes).

`--query Q0001` selects the prepared evidence snapshot; adding `--dated` selects its bound dated context. Neither silently substitutes the natal chart for a missing consultation.

## Restoring the exact runtime

The initial pinned-compute CI run failed fetching upstream, after installing dependencies. No engine arithmetic executed. If the exact pinned source is retained locally, use:

```sh
python setup.py --repair --compute-only --pyjhora-source /path/to/trusted/checkout
```

A Git bundle containing the exact commit can also be supplied. Setup fetches the pinned commit into a temporary repository, checks HEAD, verifies the pinned ephemeris assets and records installed source and binding hashes. It does not trust a local working tree or accept an arbitrary PyPI version as equivalent. A valid local source must actually contain the pinned Git object. The installation manifest is local integrity attestation, not an independent publisher signature.

## Limits

This is an access contract, not a certification of all stored calculations. A full numerical and technique-level audit remains gated on the verified engine and independent reference results. The snapshot browser does not compute omitted sections, search books, or interpret chart data.

## Compute-only specialist snapshots

`python astro.py inventory --catalog` lists the actual engine dispatcher plus flag-gated outputs, even without PyJHora or reference texts installed. `python astro.py inventory --chart CHART` compares the catalog with a saved chart; the states describe presence and explicit failures, not numerical certification.

```sh
python astro.py compute-data --chart CHART --sections dasha,narayana,strength_full --now 2027-02-14 --fine-dasha 2027-02-01 2027-02-28
python astro.py inventory --chart CHART --computation COMPUTATION_ID
python astro.py data --chart CHART --computation COMPUTATION_ID --pointer /strength_full
```

The new command does not create a reading consultation, invoke the reference index, or merge into the canonical natal chart. The snapshot binds its owner, generation, canonical hash, calculation request and content digest. Data, extract and chart-query can use this same snapshot. The existing engine in-place merge is disabled because it previously applied fresh provenance to retained old sections. The new route intentionally does not expose all specialist flags yet (notably prashna, experiments, and asta_udaya); their low-level routes remain catalogued. A stored output is not proof of mathematical completeness.

## Specialist registry and selective requests

`python astro.py inventory --techniques --family dasha` lists registered Dasha routes. Other families: varga, strength, festival. Add a chart or computation selector to see which exact representations were requested, stored, unavailable or missing. Festival entries intentionally do not assert individual output pointers until audited. The registry does not certify applicability or numerical correctness.

```sh
python astro.py compute-data --chart CHART --now 2027-02-14 --sections vargas_all,all_dashas,dasha_decoded --varga-factors 9 10 60 --dasha-systems vimsottari yogini
python astro.py inventory --chart CHART --computation COMPUTATION_ID --techniques --family dasha
```

The new filters limit actual engine computation, not just output display. Raw and decoded selected Dasha catalogs share the same cache. Additional validated options include Narayana depth, annual year/month, Arudha base, Dasha year duration for dasha/fine_dasha, entry chart count, transit conjunction/event controls, varga transit factor, and Asta-Udaya date bounds. Prashna requires a separately bound question moment; experiments and pairwise matching still require dedicated contracts. The earlier paragraph about unavailable Asta-Udaya is superseded. No numerical validation is implied by a registered route.
