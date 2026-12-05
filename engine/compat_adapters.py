"""Per-version PyJHora compatibility adapters and patch-provenance tracker.

Supports the release baseline commit (`48e57d29b47a3143519910a24866758116467485`, 5.0)
AND provides explicit per-version adapters for the upstream 5.0.2 candidate
(`a7929fd8a0649c2363de59d2c7b9cc549451d6fb`) covering:
- Patch provenance registry (`installed`, `failed`, `inapplicable`, `degraded_sections`)
- Vimshottari major periods, immediate children, and running periods
- Yogini periods
- Panchanga lunar syzygy (`full_moon`/`new_moon`) and `next_tithi` direction/opt handling
- Tajaka annual dashas (`mudda`, `patyayini`, `varsha_vimsottari`)
- On-demand `dhasa_selector` discovery and timing-system source eligibility registry
"""

from __future__ import annotations

import contextlib
import inspect
import io
from typing import Any

# Which computed timing systems have approved primary-source reading rules in `references/`.
TIMING_SYSTEM_ELIGIBILITY: dict[str, dict[str, Any]] = {
    "vimshottari": {
        "eligible_for_reading": True,
        "tradition": "parashari",
        "approved_books": ["BPHS2", "JP2", "PHALA"],
        "verified_depths": [1, 2, 3, 4],
        "supports_event_period": True,
        "supports_active_period": True,
        "note": "Primary Parashari nakshatra dasha; exact start/end boundaries verified across views.",
    },
    "narayana": {
        "eligible_for_reading": True,
        "tradition": "jaimini",
        "approved_books": ["BPHS2"],
        "verified_depths": [1, 2],
        "supports_event_period": True,
        "supports_active_period": True,
        "requires_explicit_tradition": True,
        "note": "Jaimini Chara/Narayana sign period; eligible only when cited with documented BPHS2 sign-dasha rules.",
    },
    "yogini": {
        "eligible_for_reading": True,
        "tradition": "parashari",
        "approved_books": ["BPHS2"],
        "verified_depths": [1, 2],
        "supports_event_period": True,
        "supports_active_period": True,
        "proportional_variant_path": "dasha.yogini_proportional",
        "note": "BPHS Ch.46 shlokas 221-226: 8 yoginis over a 36-year cycle. Mahadasha "
                "sequence and seed use the library's own computation; antardashas MUST "
                "be read from dasha.yogini_proportional (wrapper-computed BPHS rule "
                "AD = MD_years * yogini_years / 36). The raw dasha.yogini view keeps "
                "the library's equal MD/8 split and is audit-only.",
    },
    "tajaka_annual": {
        "eligible_for_reading": False,
        "tradition": "tajaka",
        "approved_books": [],
        "verified_depths": [],
        "supports_event_period": False,
        "supports_active_period": False,
        "note": "Tajaka Nilakanthi is outside the nine supplied books; annual charts and Mudda/Patyayini remain disabled for classical readings.",
    },
    "kp": {
        "eligible_for_reading": False,
        "tradition": "kp",
        "approved_books": [],
        "verified_depths": [],
        "supports_event_period": False,
        "supports_active_period": False,
        "note": "Krishnamurti Paddhati is outside the approved corpus; requires its own corpus, ayanamsa, and benchmark before enabling.",
    },
}


@contextlib.contextmanager
def _quiet():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield


class PatchLedger:
    """Track installed, failed, and inapplicable compatibility patches per engine run."""

    def __init__(self, upstream_revision: str = "unknown", engine_mode: str = "wrapper") -> None:
        self.upstream_revision = upstream_revision
        self.engine_mode = engine_mode
        self.installed: list[dict[str, Any]] = []
        self.failed: list[dict[str, Any]] = []
        self.inapplicable: list[dict[str, Any]] = []

    def reset(self, upstream_revision: str = "unknown", engine_mode: str = "wrapper") -> None:
        self.upstream_revision = upstream_revision
        self.engine_mode = engine_mode
        self.installed.clear()
        self.failed.clear()
        self.inapplicable.clear()

    def record_installed(self, obj: Any, attr: str, reason: str = "", *,
                         affected_sections: list[str] | None = None, required: bool = False) -> None:
        module_name = getattr(obj, "__name__", type(obj).__name__)
        entry = {
            "module": module_name,
            "attribute": attr,
            "reason": reason or "wrapper-side compatibility fix",
            "affected_sections": sorted(set(affected_sections or _infer_affected_sections(module_name, attr))),
            "required": bool(required),
            "status": "installed",
        }
        # Avoid duplicate reports when mid-run helpers re-apply identical attributes.
        key = (entry["module"], entry["attribute"])
        if not any((r["module"], r["attribute"]) == key for r in self.installed):
            self.installed.append(entry)

    def record_inapplicable(self, module: str, attribute: str, reason: str,
                            *, affected_sections: list[str] | None = None) -> None:
        self.inapplicable.append({
            "module": module,
            "attribute": attribute,
            "reason": reason,
            "affected_sections": sorted(set(affected_sections or _infer_affected_sections(module, attribute))),
            "status": "inapplicable",
        })

    def record_failed(self, module: str, attribute: str, error: str, *,
                      affected_sections: list[str] | None = None, required: bool = True) -> None:
        self.failed.append({
            "module": module,
            "attribute": attribute,
            "error": str(error)[:240],
            "affected_sections": sorted(set(affected_sections or _infer_affected_sections(module, attribute))),
            "required": bool(required),
            "status": "failed",
        })

    def degraded_sections(self) -> list[str]:
        sections: set[str] = set()
        for row in self.failed:
            if row.get("required", True):
                sections.update(row.get("affected_sections") or ())
        return sorted(sections)

    def snapshot(self) -> dict[str, Any]:
        return {
            "engine_mode": self.engine_mode,
            "upstream_revision": self.upstream_revision,
            "installed_count": len(self.installed),
            "failed_count": len(self.failed),
            "inapplicable_count": len(self.inapplicable),
            "degraded_sections": self.degraded_sections(),
            "installed": list(self.installed),
            "failed": list(self.failed),
            "inapplicable": list(self.inapplicable),
        }


def _infer_affected_sections(module: str, attr: str) -> list[str]:
    low = f"{module}.{attr}".lower()
    if "ascendant" in low and "special" not in low and "previous" not in low:
        return ["core", "house_systems", "vargas", "vargas_all"]
    if any(k in low for k in ("sunrise", "sunset", "moonrise", "moonset")):
        return ["panchanga", "special", "muhurta"]
    if "previous_ascendant_entry" in low:
        return ["panchanga", "charts_extras"]
    if "special_ascendant" in low or "pranapada" in low or "upagraha" in low:
        return ["special"]
    if "amsa_ruler" in low:
        return ["vargas_all", "yogas_all"]
    if "cheshta_bala" in low or "strength" in low:
        return ["strengths", "strength_full"]
    if "raja_yoga" in low:
        return ["raja_yogas", "yogas", "verdicts"]
    if "tajaka" in low:
        return ["tajaka", "tajaka_deep"]
    if "surya_sidhantha" in low:
        return ["alt_engines"]
    if "longevity" in low or "life_span" in low:
        return ["aayu"]
    if "yoga" in low:
        return ["yogas", "yogas_all", "verdicts"]
    if "planetary_positions" in low:
        return ["core", "panchanga", "alt_engines"]
    if "experiments" in low:
        return ["experiments"]
    return ["misc"]


def _tuple_from_jd_or_tuple(val: Any, utils_mod: Any) -> tuple:
    """Normalize either a Julian Day float or a `(y, m, d[, fh])` tuple into `(y, m, d, fh)`."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return tuple(utils_mod.jd_to_gregorian(float(val)))
    if isinstance(val, (list, tuple)):
        if len(val) >= 4:
            return (int(val[0]), int(val[1]), int(val[2]), float(val[3]))
        if len(val) == 3:
            return (int(val[0]), int(val[1]), int(val[2]), 0.0)
    if isinstance(val, str):
        # Parse "YYYY-MM-DD HH:MM:SS" or "YYYY-MM-DD"
        parts = val.strip().split()
        y, m, d = (int(x) for x in parts[0].split("-"))
        fh = 0.0
        if len(parts) > 1:
            tparts = [float(x) for x in parts[1].split(":")]
            fh = tparts[0] + (tparts[1] / 60.0 if len(tparts) > 1 else 0.0) + (
                tparts[2] / 3600.0 if len(tparts) > 2 else 0.0
            )
        return (y, m, d, fh)
    raise ValueError(f"Unsupported dasha date bound representation: {val!r}")


def _period_tuple_to_jd(t: Any, utils_mod: Any) -> float | None:
    if isinstance(t, (int, float)) and not isinstance(t, bool):
        return float(t)
    try:
        y, m, d = int(t[0]), int(t[1]), int(t[2])
        fh = float(t[3]) if len(t) > 3 and t[3] is not None else 0.0
        return float(utils_mod.julian_day_number((y, m, d), (0, 0, 0))) + fh / 24.0
    except Exception:
        return None


def _dob_tob_from_horoscope(h: Any, drik_mod: Any, utils_mod: Any, jd: float) -> tuple[Any, tuple[int, int, int]]:
    if h is not None and getattr(h, "Date", None) is not None and getattr(h, "birth_time", None) is not None:
        dob = (int(h.Date.year), int(h.Date.month), int(h.Date.day))
        bt = h.birth_time
        if isinstance(bt, (list, tuple)):
            tob = (int(bt[0]), int(bt[1]) if len(bt) > 1 else 0, int(bt[2]) if len(bt) > 2 else 0)
        else:
            parts = [int(float(x)) for x in str(bt).split(":")]
            tob = (parts[0], parts[1] if len(parts) > 1 else 0, parts[2] if len(parts) > 2 else 0)
        return dob, tob
    greg = utils_mod.jd_to_gregorian(jd)
    fh = float(greg[3]) if len(greg) > 3 else 0.0
    hh = int(fh)
    mm = int((fh - hh) * 60.0)
    ss = int(round(((fh - hh) * 60.0 - mm) * 60.0))
    if ss == 60:
        ss = 0
        mm += 1
    if mm == 60:
        mm = 0
        hh += 1
    return (int(greg[0]), int(greg[1]), int(greg[2])), (hh, mm, ss)


def vimshottari_adapter_mode(vimsottari_mod: Any) -> str:
    """Identify which Vimshottari API family the installed PyJHora exposes."""
    if hasattr(vimsottari_mod, "get_dhasa_bhukthi") and hasattr(vimsottari_mod, "vimsottari_immediate_children"):
        return "pyjhora_5_0_jd_api"
    if hasattr(vimsottari_mod, "get_dhasa_antardhasa") and hasattr(vimsottari_mod, "get_immediate_children"):
        return "pyjhora_5_0_2_dob_exact_bounds_api"
    return "unsupported"


def _filtered_kwargs(fn: Any, kw: dict[str, Any]) -> dict[str, Any]:
    try:
        sig = inspect.signature(fn)
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
            return dict(kw)
        return {k: v for k, v in kw.items() if k in sig.parameters}
    except (TypeError, ValueError):
        return dict(kw)


def vimshottari_major_periods_compat(
    vimsottari_mod: Any, drik_mod: Any, utils_mod: Any,
    jd: float, place: Any, options: dict[str, Any], h: Any = None,
) -> list[tuple[list[Any], tuple, tuple]]:
    """Return normalized `(lords_list, start_tuple, end_tuple)` major periods across 5.0 and 5.0.2."""
    mode = vimshottari_adapter_mode(vimsottari_mod)
    opts = {k: v for k, v in (options or {}).items() if v is not None}

    if mode == "pyjhora_5_0_jd_api":
        call_kw = _filtered_kwargs(vimsottari_mod.get_dhasa_bhukthi, {**opts, "dhasa_level_index": 1})
        with _quiet():
            _, rows = vimsottari_mod.get_dhasa_bhukthi(jd, place, **call_kw)
        out = []
        for idx, row in enumerate(rows):
            lords, start, years = row[0], row[1], row[2]
            lords_list = list(lords) if isinstance(lords, (list, tuple)) else [lords]
            start_t = _tuple_from_jd_or_tuple(start, utils_mod)
            if idx + 1 < len(rows):
                end_t = _tuple_from_jd_or_tuple(rows[idx + 1][1], utils_mod)
            else:
                last_jd = drik_mod._get_dhasa_end_jd(
                    start_jd=_period_tuple_to_jd(start_t, utils_mod),
                    place=place,
                    total_dasa_years=float(years),
                )
                end_t = _tuple_from_jd_or_tuple(last_jd, utils_mod)
            out.append((lords_list, start_t, end_t))
        return out

    if mode == "pyjhora_5_0_2_dob_exact_bounds_api":
        dob, tob = _dob_tob_from_horoscope(h, drik_mod, utils_mod, jd)
        raw_kw = {
            **opts,
            "max_dhasa_levels": 1,
            "dhasa_level_index": 1,
            "return_exact_bounds": True,
        }
        call_kw = _filtered_kwargs(vimsottari_mod.get_dhasa_antardhasa, raw_kw)
        with _quiet():
            res = vimsottari_mod.get_dhasa_antardhasa(dob, tob, place, **call_kw)
        rows = res[1] if (isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], list)) else res
        out = []
        dyd = opts.get("dhasa_duration_type")
        year_days = float(drik_mod.dhasa_year_duration(jd=jd, place=place, dhasa_duration_type=dyd))
        for idx, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 3:
                continue
            lords = list(row[0]) if isinstance(row[0], (list, tuple)) else [row[0]]
            start_t = _tuple_from_jd_or_tuple(row[1], utils_mod)
            # With return_exact_bounds=True: (lords, start_jd, end_jd[, duration])
            if isinstance(row[2], (int, float)) and row[2] > 1_000_000:
                end_t = _tuple_from_jd_or_tuple(row[2], utils_mod)
            elif isinstance(row[2], (list, tuple)) and len(row[2]) >= 3:
                end_t = _tuple_from_jd_or_tuple(row[2], utils_mod)
            elif idx + 1 < len(rows):
                end_t = _tuple_from_jd_or_tuple(rows[idx + 1][1], utils_mod)
            else:
                s_jd = _period_tuple_to_jd(start_t, utils_mod)
                end_t = _tuple_from_jd_or_tuple(s_jd + float(row[2]) * year_days, utils_mod)
            out.append((lords, start_t, end_t))
        return out

    raise RuntimeError("Installed PyJHora Vimshottari module lacks a supported adapter.")


def vimshottari_children_compat(
    vimsottari_mod: Any, utils_mod: Any,
    parent_lords: list[Any], start_tuple: tuple, end_tuple: tuple,
    *, jd: float, place: Any, dhasa_duration_type: Any = None,
) -> list[tuple[list[Any], tuple, tuple]]:
    """Return normalized `(child_lords, start_tuple, end_tuple)` children across 5.0 and 5.0.2."""
    mode = vimshottari_adapter_mode(vimsottari_mod)
    if mode == "pyjhora_5_0_jd_api":
        with _quiet():
            raw = vimsottari_mod.vimsottari_immediate_children(
                list(parent_lords), start_tuple, parent_end=end_tuple,
                jd=jd, place=place, dhasa_duration_type=dhasa_duration_type,
            )
    elif mode == "pyjhora_5_0_2_dob_exact_bounds_api":
        fn = vimsottari_mod.get_immediate_children
        sig = inspect.signature(fn).parameters
        # Candidate requires start date tuple and EXACTLY ONE of parent_end or duration.
        kw: dict[str, Any] = {}
        if "parent_end" in sig:
            kw["parent_end"] = end_tuple
        elif "parent_end_date" in sig:
            kw["parent_end_date"] = end_tuple
        if "jd" in sig:
            kw["jd"] = jd
        if "place" in sig:
            kw["place"] = place
        if "dhasa_duration_type" in sig and dhasa_duration_type is not None:
            kw["dhasa_duration_type"] = dhasa_duration_type
        if "return_exact_bounds" in sig:
            kw["return_exact_bounds"] = True
        with _quiet():
            raw = fn(list(parent_lords), start_tuple, **kw)
    else:
        raise RuntimeError("Installed PyJHora Vimshottari module lacks a child-period adapter.")

    out = []
    for item in raw or []:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        lords = list(item[0]) if isinstance(item[0], (list, tuple)) else [item[0]]
        st = _tuple_from_jd_or_tuple(item[1], utils_mod)
        en = _tuple_from_jd_or_tuple(item[2], utils_mod)
        out.append((lords, st, en))
    return out


def select_active_period(rows, jd, utils_mod):
    """Select one half-open period; missing coverage and overlapping periods are distinct."""
    matches = []
    for row in rows:
        start = _period_tuple_to_jd(row[1], utils_mod)
        end = _period_tuple_to_jd(row[2], utils_mod)
        if start is None or end is None or not start < end:
            raise ValueError("Invalid Vimshottari period bounds.")
        if start <= jd < end:
            matches.append(row)
    if len(matches) > 1:
        raise ValueError("Overlapping Vimshottari periods at requested instant.")
    return matches[0] if matches else None


def vimshottari_running_from_periods(majors, antars, children, utils_mod, reference_jd, depth):
    """Walk the same normalized major/antar rows used in the public calendar.

    Keep only complete ancestors of the reference instant. Do not extrapolate
    outside the finite computed timeline or promote an antar row to level one.
    """
    if not isinstance(depth, int) or isinstance(depth, bool) or not 1 <= depth <= 6:
        raise ValueError("Running Vimshottari depth must be 1..6.")
    active = select_active_period(majors, reference_jd, utils_mod)
    if active is None:
        return [], "Reference instant is outside the computed mahadasha timeline."
    result = [active]
    while len(result) < depth:
        parent = result[-1]
        try:
            available = [r for r in antars if list(r[0][:-1]) == list(parent[0])] if len(result) == 1 else children(parent)
            row = select_active_period(available, reference_jd, utils_mod)
            if row is None:
                return result, f"No level {len(result)+1} period covers the reference instant."
            if list(row[0][:-1]) != list(parent[0]) or len(row[0]) != len(parent[0]) + 1:
                raise ValueError("Child period hierarchy does not match its parent.")
            pstart, pend = (_period_tuple_to_jd(v, utils_mod) for v in parent[1:])
            start, end = (_period_tuple_to_jd(v, utils_mod) for v in row[1:])
            if start < pstart - 1e-8 or end > pend + 1e-8:
                raise ValueError("Child period extends outside its parent.")
        except Exception as exc:
            return result, str(exc)
        result.append(row)
    return result, None


def vimshottari_variant_periods_compat(
    vimsottari_mod: Any, drik_mod: Any, utils_mod: Any,
    jd: float, place: Any, vims_kw: dict[str, Any], year_days: float, h: Any = None,
) -> list[tuple[list[Any], tuple, tuple]]:
    """Compute Tribhagi / Rasi-bhukti variant rows across 5.0 and 5.0.2."""
    if hasattr(vimsottari_mod, "get_dhasa_bhukthi"):
        call_kw = _filtered_kwargs(vimsottari_mod.get_dhasa_bhukthi, vims_kw)
        with _quiet():
            _, rows = vimsottari_mod.get_dhasa_bhukthi(jd, place, **call_kw)
    elif hasattr(vimsottari_mod, "get_dhasa_antardhasa"):
        dob, tob = _dob_tob_from_horoscope(h, drik_mod, utils_mod, jd)
        call_kw = _filtered_kwargs(vimsottari_mod.get_dhasa_antardhasa, {**vims_kw, "return_exact_bounds": True})
        with _quiet():
            res = vimsottari_mod.get_dhasa_antardhasa(dob, tob, place, **call_kw)
        rows = res[1] if (isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], list)) else res
    else:
        raise RuntimeError("Variant Vimshottari interface unavailable in this build.")
    periods = []
    for row in rows:
        lords = list(row[0]) if isinstance(row[0], (list, tuple)) else [row[0]]
        st = _tuple_from_jd_or_tuple(row[1], utils_mod)
        if isinstance(row[2], (int, float)) and row[2] > 1_000_000:
            en = _tuple_from_jd_or_tuple(row[2], utils_mod)
        elif isinstance(row[2], (list, tuple)):
            en = _tuple_from_jd_or_tuple(row[2], utils_mod)
        else:
            st_jd = _period_tuple_to_jd(st, utils_mod)
            en = _tuple_from_jd_or_tuple(st_jd + float(row[2]) * year_days, utils_mod)
        periods.append((lords, st, en))
    return periods


def yogini_periods_compat(yogini_mod: Any, drik_mod: Any, h: Any, tob: tuple,
                          jd: float, place: Any, dhasa_duration_type: Any = None) -> Any:
    """Call Yogini dasha explicitly across 5.0 (`get_dhasa_bhukthi`) and 5.0.2 (`get_dhasa_antardhasa`)."""
    dob_obj = drik_mod.Date(h.Date.year, h.Date.month, h.Date.day)
    dob_tup = (int(h.Date.year), int(h.Date.month), int(h.Date.day))
    for fname in ("get_dhasa_bhukthi", "get_dhasa_antardhasa"):
        fn = getattr(yogini_mod, fname, None)
        if fn is None:
            continue
        params = list(inspect.signature(fn).parameters.values())
        pnames = [p.name for p in params]
        extra = {}
        if "dhasa_duration_type" in pnames and dhasa_duration_type is not None:
            extra["dhasa_duration_type"] = dhasa_duration_type
        with _quiet():
            if pnames[:2] == ["jd", "place"]:
                res = fn(jd, place, **extra)
            else:
                try:
                    res = fn(dob_obj, tob, place, **extra)
                except (TypeError, AttributeError):
                    res = fn(dob_tup, tob, place, **extra)
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], list):
            return res[1]
        return res
    raise RuntimeError("Yogini dasha entry point absent in installed PyJHora.")


def yogini_proportional_periods(
    yogini_mod: Any, drik_mod: Any, utils_mod: Any, jd: float, place: Any,
    *, dhasa_duration_type: Any = None, cycles: int = 3,
) -> dict[str, Any]:
    """BPHS-proportional Yogini antardasha calendar built from the library's own seed.

    The pinned library splits every Yogini mahadasha into 8 EQUAL antardashas
    (`MD_years / 8`), which contradicts the proportional rule the corpus cites for
    sub-periods: `AD = MD_years * yogini_years / 36`. This adapter keeps the library's
    seed (`_dhasa_start`), mahadasha sequence (`_next_adhipati`), year length
    (`drik.dhasa_year_duration`) and boundary walk (`_get_dhasa_end_jd`) — ONLY the
    antardasha duration rule is replaced. Because the yogini years sum to 36, each
    mahadasha's eight antardashas still tile it exactly. The seed mahadasha is already
    in progress at birth, so its antardashas begin before the birth instant; rows are
    emitted whole (matching the library's own level-2 behaviour) and `birth_index`
    marks the row containing the birth JD.

    Returns a decoded dict ready for `dasha.yogini_proportional`; raises RuntimeError
    when the library lacks the helpers the construction depends on.
    """
    seed_fn = getattr(yogini_mod, "_dhasa_start", None)
    next_lord_fn = getattr(yogini_mod, "_next_adhipati", None)
    adhipathi = getattr(yogini_mod, "dhasa_adhipathi_list", None)
    if seed_fn is None or next_lord_fn is None or not isinstance(adhipathi, dict) or not adhipathi:
        raise RuntimeError("Installed PyJHora yogini module lacks the seed helpers this adapter needs.")

    years = {int(k): float(v) for k, v in adhipathi.items()}
    # Fixed 1..8-years order: Mangala, Pingala, Dhanya, Bhramari, Bhadrika, Ulka,
    # Siddha, Sankata (== the adhipathi table's key order in every PyJHora build).
    order = sorted(years, key=years.get)
    cycle_total = sum(years.values())
    if len(order) != 8 or sorted(years.values()) != list(range(1, 9)) or abs(cycle_total - 36.0) > 1e-9:
        raise RuntimeError(f"Unexpected yogini adhipathi table: {adhipathi!r}")

    def _rotate_to(lord: int) -> list[int]:
        """Antardasha sequence inside a mahadasha of `lord`: own yogini first, then
        the fixed order (classical rule; the library's own `_antardhasa` agrees)."""
        i = order.index(lord)
        return order[i:] + order[:i]

    params = inspect.signature(seed_fn).parameters
    kw = {"jd": jd, "place": place}
    if dhasa_duration_type is not None:
        for name in ("dhasa_duration_type", "dasha_duration_type", "dhasa_year_duration_type"):
            if name in params:
                kw[name] = dhasa_duration_type
    # Some builds require an explicit nakshatra seed or starting-planet
    # argument. Prefer the library's own public API default when available;
    # never invent a seed convention for an unrecognized required parameter.
    for name, param in params.items():
        if name in kw or param.default is not inspect.Parameter.empty or param.kind in (
                inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        for public_name in ("get_dhasa_bhukthi", "get_dhasa_antardhasa"):
            public = getattr(yogini_mod, public_name, None)
            if public is None:
                continue
            candidate = inspect.signature(public).parameters.get(name)
            if candidate is not None and candidate.default is not inspect.Parameter.empty:
                kw[name] = candidate.default
                break
        else:
            raise RuntimeError(f"Unsupported required Yogini seed parameter {name!r}; signature {inspect.signature(seed_fn)}")
    filtered = _filtered_kwargs(seed_fn, kw)
    with _quiet():
        seed_lord, seed_jd, _seed_years = seed_fn(**filtered)
    if seed_lord not in years or not isinstance(seed_jd, (int, float)) or seed_jd > jd:
        raise RuntimeError("Yogini seed is invalid or begins after birth.")

    def _end_jd(start_jd: float, total_years: float) -> float:
        return drik_mod._get_dhasa_end_jd(start_jd=start_jd, place=place, total_dasa_years=total_years)

    def _walk(start_jd: float, durations: list[float]) -> list[tuple[float, float]]:
        bounds, cur = [], start_jd
        for dur in durations:
            end = _end_jd(cur, dur)
            if not end > cur:
                raise RuntimeError("Non-increasing Yogini period boundary.")
            bounds.append((cur, end))
            cur = end
        return bounds

    maha_rows: list[dict[str, Any]] = []
    ad_rows: list[dict[str, Any]] = []
    lord, cursor = seed_lord, seed_jd
    for _cycle in range(int(cycles)):
        for _ in range(len(order)):
            md_years = years[lord]
            subs = _rotate_to(lord)
            ad_years = [md_years * years[sub] / cycle_total for sub in subs]
            bounds = _walk(cursor, ad_years)
            maha_rows.append({
                "lord_id": lord,
                "start_jd": cursor,
                "end_jd": bounds[-1][1],
                "duration_years": md_years,
                "antardasha_bounds": bounds,
            })
            for sub, (st, en) in zip(subs, bounds):
                ad_rows.append({
                    "maha_lord_id": lord,
                    "antardasha_lord_id": sub,
                    "start_jd": st,
                    "end_jd": en,
                    "duration_years": md_years * years[sub] / cycle_total,
                })
            cursor = bounds[-1][1]
            lord = next_lord_fn(lord)

    birth_index = None
    for i, row in enumerate(ad_rows):
        if row["start_jd"] <= jd < row["end_jd"]:
            birth_index = i
            break
    if birth_index is None:
        raise RuntimeError("Computed Yogini calendar does not cover the birth instant.")

    return {
        "method": "bphs_proportional_antardasha",
        "rule": "AD_years = MD_years * yogini_years / 36; sequence starts at the mahadasha's own yogini",
        "seed_lord_id": seed_lord,
        "seed_start_jd": seed_jd,
        "cycle_total_years": cycle_total,
        "cycles": int(cycles),
        "antardasha_rows": ad_rows,
        "birth_index": birth_index,
    }


def lunar_syzygy_compat(drik_mod: Any, fname: str, jd: float, place: Any, tithi_idx: int | None = None) -> Any:
    """Call `drik.full_moon` / `drik.new_moon` across 5.0 `(jd, tithi_idx)` and 5.0.2 `(jd, place, ...)`."""
    fn = getattr(drik_mod, fname, None)
    if fn is None:
        raise RuntimeError(f"drik.{fname} unavailable")
    sig = inspect.signature(fn)
    pnames = list(sig.parameters.keys())
    default_tithi = tithi_idx if tithi_idx is not None else (15 if fname == "full_moon" else 30)
    with _quiet():
        if len(pnames) >= 2 and pnames[1] == "place":
            kw = {}
            if "tithi_index" in pnames:
                kw["tithi_index"] = default_tithi
            return fn(jd, place, **kw)
        if len(pnames) >= 2:
            return fn(jd, default_tithi)
        return fn(jd)


def next_tithi_compat(drik_mod: Any, jd: float, place: Any, tithi_index: int) -> Any:
    """Call `drik.next_tithi` handling both `opt=1` (5.0) and `direction=1` (5.0.2)."""
    fn = getattr(drik_mod, "next_tithi", None)
    if fn is None:
        raise RuntimeError("drik.next_tithi unavailable")
    pnames = list(inspect.signature(fn).parameters.keys())
    kw: dict[str, Any] = {}
    if "direction" in pnames:
        kw["direction"] = 1
    elif "opt" in pnames:
        kw["opt"] = 1
    with _quiet():
        return fn(jd, place, tithi_index, **kw)


def tajaka_annual_dashas_compat(
    jd: float, jy: float, place: Any, years_elapsed: int, h: Any, drik_mod: Any, utils_mod: Any,
) -> dict[str, tuple[bool, Any]]:
    """Invoke Mudda, Patyayini, and Varsha Vimshottari across 5.0 and 5.0.2 candidate."""
    results: dict[str, tuple[bool, Any]] = {}
    dob, tob = _dob_tob_from_horoscope(h, drik_mod, utils_mod, jd)

    # 1. Mudda
    try:
        from jhora.horoscope.dhasa.annual import mudda
        with _quiet():
            if hasattr(mudda, "mudda_dhasa_bhukthi"):
                sig = list(inspect.signature(mudda.mudda_dhasa_bhukthi).parameters.keys())
                if sig[:2] == ["jd", "place"]:
                    md = mudda.mudda_dhasa_bhukthi(jd, place, years=years_elapsed)
                else:
                    md = mudda.mudda_dhasa_bhukthi(dob, tob, place, years=years_elapsed)
            elif hasattr(mudda, "get_dhasa_antardhasa"):
                sig = list(inspect.signature(mudda.get_dhasa_antardhasa).parameters.keys())
                kw = {"years": years_elapsed} if "years" in sig else ({"divisional_chart_factor": 1} if "divisional_chart_factor" in sig else {})
                if sig[:2] == ["jd", "place"]:
                    md = mudda.get_dhasa_antardhasa(jd, place, **kw)
                else:
                    md = mudda.get_dhasa_antardhasa(dob, tob, place, **kw)
            else:
                raise AttributeError("mudda entry point unavailable")
        results["mudda"] = (True, md)
    except Exception as exc:
        results["mudda"] = (False, str(exc))

    # 2. Patyayini
    try:
        from jhora.horoscope.dhasa.annual import patyayini
        y_dob, y_tob = _dob_tob_from_horoscope(None, drik_mod, utils_mod, jy)
        with _quiet():
            if hasattr(patyayini, "get_dhasa_bhukthi"):
                pd = patyayini.get_dhasa_bhukthi(jy, place)
            elif hasattr(patyayini, "get_dhasa_antardhasa"):
                sig = list(inspect.signature(patyayini.get_dhasa_antardhasa).parameters.keys())
                if sig[:2] == ["jd", "place"]:
                    pd = patyayini.get_dhasa_antardhasa(jy, place)
                else:
                    pd = patyayini.get_dhasa_antardhasa(y_dob, y_tob, place)
            elif hasattr(patyayini, "patyayini_dhasa"):
                pd = patyayini.patyayini_dhasa(jy, place)
            else:
                raise AttributeError("patyayini entry point unavailable")
        results["patyayini"] = (True, pd)
    except Exception as exc:
        results["patyayini"] = (False, str(exc))

    # 3. Varsha Vimshottari (in `mudda` on 5.0; moved to `annual.varsha_vimsottari` on 5.0.2)
    try:
        from jhora.horoscope.dhasa.annual import mudda
        with _quiet():
            if hasattr(mudda, "varsha_vimsottari_dhasa_bhukthi"):
                vv = mudda.varsha_vimsottari_dhasa_bhukthi(jd, place, years=years_elapsed)
            else:
                from jhora.horoscope.dhasa.annual import varsha_vimsottari as vv_mod
                fn = (getattr(vv_mod, "varsha_vimsottari_dhasa_bhukthi", None)
                      or getattr(vv_mod, "get_dhasa_antardhasa", None)
                      or getattr(vv_mod, "get_dhasa_bhukthi", None))
                if fn is None:
                    raise AttributeError("varsha_vimsottari entry point unavailable")
                sig = list(inspect.signature(fn).parameters.keys())
                kw = {"years": years_elapsed} if "years" in sig else {}
                if sig[:2] == ["jd", "place"]:
                    vv = fn(jd, place, **kw)
                else:
                    vv = fn(dob, tob, place, **kw)
        results["varsha_vimsottari"] = (True, vv)
    except Exception as exc:
        results["varsha_vimsottari"] = (False, str(exc))

    return results


def call_generic_dhasa_compat(mod: Any, fname: str, jd: float, place: Any,
                              h: Any, drik_mod: Any, utils_mod: Any,
                              dhasa_duration_type: Any = None) -> Any:
    """Invoke a catalog dasha module across 5.0 (`get_dhasa_bhukthi`) and 5.0.2 (`get_dhasa_antardhasa`)."""
    candidates = [fname, "get_dhasa_bhukthi", "get_dhasa_antardhasa", "get_bhukthi", "get_dhasa"]
    dob, tob = _dob_tob_from_horoscope(h, drik_mod, utils_mod, jd)
    dob_obj = drik_mod.Date(*dob)
    for name in dict.fromkeys(candidates):
        fn = getattr(mod, name, None)
        if fn is None:
            continue
        pnames = list(inspect.signature(fn).parameters.keys())
        kw: dict[str, Any] = {}
        if "dhasa_duration_type" in pnames and dhasa_duration_type is not None:
            kw["dhasa_duration_type"] = dhasa_duration_type
        with _quiet():
            if pnames[:2] == ["jd", "place"]:
                return fn(jd, place, **kw)
            if len(pnames) >= 3 and pnames[2] == "place":
                try:
                    return fn(dob_obj, tob, place, **kw)
                except (TypeError, AttributeError):
                    return fn(dob, tob, place, **kw)
    raise AttributeError(f"{mod.__name__} lacks supported dasha entry point ({fname})")
