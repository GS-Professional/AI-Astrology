#!/usr/bin/env python3

"""Deterministic PyJHora computation engine for the personal Jyotish workspace.

The engine converts resolved local birth data and explicit coordinates into
JSON-native chart facts; it does not interpret them. Normal application use goes
through ``astro.py``, which supplies validated timezone offsets and separates
immutable natal data from date-specific query contexts.

Use ``--full`` for the canonical natal chart, or ``--sections`` for focused
recomputation. Lahiri is the default sidereal mode, true nodes are the default,
and ``--mean-nodes`` selects mean nodes. Direct coordinate input is preferred;
online place geocoding remains available for explicit low-level use.

The companion output contract documents section semantics, indexing, safety
exclusions, optional deep tables, and tri-state combination verdicts.
"""

import argparse
import copy
import datetime as dt
import importlib
import importlib.util
import inspect
import json
import math
import os
import sys
from pathlib import Path as _Path

_ENGINE_ROOT = _Path(__file__).resolve().parents[1]
if str(_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_ENGINE_ROOT))

from engine.config import (  # noqa: E402
    CALCULATION_VERSION as _WRAPPER_CALC_VERSION,
    DEFAULT_COMBUSTION_RULE as _DEFAULT_COMBUSTION_RULE,
    DEFAULT_DASHA_YEAR_MODE as _DEFAULT_DASHA_YEAR_MODE,
    DEFAULT_TITHI_END_METHOD as _DEFAULT_TITHI_END_METHOD,
    PYJHORA_COMMIT as _PINNED_PYJHORA_COMMIT,
)
from engine.astronomy_contract import (  # noqa: E402
    trace_calc_ut as _trace_calc_ut,
    whole_sign_ascendant as _whole_sign_ascendant,
    whole_sign_ascendant_speed as _whole_sign_ascendant_speed,
)
from engine.derived_facts import (  # noqa: E402
    authoritative_navamsa as _authoritative_navamsa,
    compute_d60_index_zero_based as _compute_d60_index_zero_based,
    effective_swiss_flags_info as _effective_swiss_flags_info,
    evaluate_combustion as _evaluate_combustion,
    inspect_engine_installation as _inspect_engine_installation,
    resolve_d60_deity as _resolve_d60_deity,
    resolve_effective_dasha_year as _resolve_effective_dasha_year,
)
from engine.compat_adapters import (  # noqa: E402
    PatchLedger as _PatchLedger,
    TIMING_SYSTEM_ELIGIBILITY as _TIMING_SYSTEM_ELIGIBILITY,
    call_generic_dhasa_compat as _call_generic_dhasa_compat,
    lunar_syzygy_compat as _lunar_syzygy_compat,
    next_tithi_compat as _next_tithi_compat,
    tajaka_annual_dashas_compat as _tajaka_annual_dashas_compat,
    vimshottari_adapter_mode as _vimshottari_adapter_mode,
    vimshottari_children_compat as _vimshottari_children_compat,
    vimshottari_major_periods_compat as _vimshottari_major_periods_compat,
    vimshottari_running_from_periods as _vimshottari_running_from_periods,
    vimshottari_variant_periods_compat as _vimshottari_variant_periods_compat,
    yogini_periods_compat as _yogini_periods_compat,
    yogini_proportional_periods as _yogini_proportional_periods,
)
from engine.transit_scanner import (  # noqa: E402
    annotate_window_timezone as _annotate_window_timezone,
    build_time_frame_descriptor as _build_time_frame_descriptor,
    recommended_bisection_steps as _recommended_bisection_steps,
    recommended_step_days as _recommended_step_days,
)


PLANET_NAMES = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn",
                "Rahu", "Ketu"]          
LAGNA = "Lagna"
PLANET_ORDER = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn",
                "Rahu", "Ketu"]
RAASI_NAMES = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
               "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
RAASI_SANKRIT = ["Mesha", "Vrishabha", "Mithuna", "Karka", "Simha", "Kanya",
                 "Tula", "Vrischika", "Dhanu", "Makara", "Kumbha", "Meena"]
NAKSHATRAS = ["Ashwini","Bharani","Krittika","Rohini","Mrigashira","Ardra",
              "Punarvasu","Pushya","Ashlesha","Magha","Purva Phalguni","Uttara Phalguni",
              "Hasta","Chitra","Swati","Vishakha","Anuradha","Jyeshtha",
              "Mula","Purva Ashadha","Uttara Ashadha","Shravana","Dhanishta","Shatabhisha",
              "Purva Bhadrapada","Uttara Bhadrapada","Revati","Abhijit"]


import contextlib


@contextlib.contextmanager
def _quiet():
    """Suppress noisy PyJHora debug prints to stdout for a small block."""
    import io
    buf = io.StringIO()
    real = sys.stdout
    try:
        sys.stdout = buf
        yield
    finally:
        sys.stdout = real
        buf.close()


def _imports():
    """Import the jhora modules (and note the ephemeris requirement)."""
    import jhora
    import jhora.const as const
    from jhora import utils
    from jhora.panchanga import drik
    from jhora.horoscope.info import Horoscope as BaseHoroscope
    from jhora.horoscope.chart import charts
    from jhora.horoscope.chart import house
    from jhora.horoscope.chart import strength
    from jhora.horoscope.chart import ashtakavarga
    from jhora.horoscope.chart import yoga
    from jhora.horoscope.chart import raja_yoga
    from jhora.horoscope.chart import dosha
    from jhora.horoscope.chart import arudhas
    from jhora.horoscope.chart import sphuta
    from jhora.horoscope.transit import tajaka
    try:
        from jhora.horoscope.transit import tajaka_yoga
    except Exception:
        tajaka_yoga = None   


    class Horoscope(BaseHoroscope):
        # The wrapper builds calendar and house tables separately. A failure in
        # a presentation table must not prevent construction of the natal chart.
        def get_calendar_information(self):
            return {}

        def get_bhava_chart_information(self, *args, **kwargs):
            return {}, {}, None

    def _opt(modname):
        try:
            return importlib.import_module(modname)
        except Exception:
            return None
    vratha = _opt("jhora.panchanga.vratha")
    surya_sidhantha = _opt("jhora.panchanga.surya_sidhantha")
    drik1 = _opt("jhora.panchanga.drik1")
    prediction_general = _opt("jhora.horoscope.prediction.general")
    prediction_longevity = _opt("jhora.horoscope.prediction.longevity")
    exp_marriage5 = _opt("jhora.experiments.marriage5")
    exp_marriage2 = _opt("jhora.experiments.marriage2")
    exp_double_transit = _opt("jhora.experiments.double_transit")
    exp_sensitive_point = _opt("jhora.experiments.sensitive_point")
    aayu = _opt("jhora.horoscope.dhasa.graha.aayu")   
    return dict(jhora=jhora, const=const, utils=utils, drik=drik,
                Horoscope=Horoscope, charts=charts, house=house,
                strength=strength, ashtakavarga=ashtakavarga, yoga=yoga,
                raja_yoga=raja_yoga, dosha=dosha, arudhas=arudhas,
                sphuta=sphuta, tajaka=tajaka, tajaka_yoga=tajaka_yoga,
                vratha=vratha, surya_sidhantha=surya_sidhantha, drik1=drik1,
                prediction_general=prediction_general,
                prediction_longevity=prediction_longevity,
                exp_marriage5=exp_marriage5, exp_marriage2=exp_marriage2,
                exp_double_transit=exp_double_transit,
                exp_sensitive_point=exp_sensitive_point, aayu=aayu)


def _json_coerce(obj):
    """coerce valid-but-not-JSON-native objects to native JSON.

 Returns (value, True) when coerced, (None, False) when the object is genuinely
 unrepresentable (the caller then masks + counts it). Handles: date/datetime →
 ISO strings, set/frozenset → lists, numpy arrays → .tolist(), numpy scalars →
 .item(). PyJHora leans on numpy in ashtakavarga/shadbala/panchanga — masking those
 as __non_serializable__ corrupted perfectly good computed numbers."""
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat(), True
    if isinstance(obj, (set, frozenset)):
        return list(obj), True
    try:
        if hasattr(obj, "tolist") and callable(obj.tolist):
            return obj.tolist(), True
        if hasattr(obj, "item") and callable(obj.item):
            return obj.item(), True
    except Exception:
        pass
    return None, False


_ERR_STRING_MARKERS = ("Traceback", "no attribute", "Exception:", "Exception(",
                       "not available in this",


                       "TypeError:", "ValueError:", "IndexError:", "AttributeError:",
                       "KeyError:", "NameError:", "ZeroDivisionError:", "ImportError:",
                       "is not subscriptable", "missing 1 required positional",
                       "unexpected keyword argument")


def _pid_label(pid):
    """Return a display name for a planet ID, including a safe label for unknown IDs."""
    try:
        idx = int(pid)
    except (TypeError, ValueError):
        return str(pid)
    if 0 <= idx < len(PLANET_NAMES):
        return PLANET_NAMES[idx]
    return "Planet_%d" % idx


def _planetary_longitude(planet_positions):
    """Return {planet_name: absolute_longitude_in_sign0} for the new-style list."""
    out = {}
    for item in planet_positions:
        pid, val = item[0], item[1]
        sign, deg = val[0], val[1]
        name = LAGNA if pid == "L" else _pid_label(pid)
        out[name] = sign * 30.0 + deg
    return out


def _sign_of_long(lon):
    return int(lon // 30.0) % 12


def _deg_in_sign(lon):
    return lon - int(lon // 30.0) * 30


def _nakshatra_of_long(lon):
    """Return (nakshatra_name, pada_index_1_4, fraction_in_nakshatra)."""
    lon = float(lon) % 360.0
    span = 360.0 / 27.0
    idx = min(int(lon / span), 26)
    within = lon - idx * span
    pada = min(int(within / (span / 4.0)) + 1, 4)
    return NAKSHATRAS[idx], pada, within


NAKSHATRA_LORDS = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter",
                   "Saturn", "Mercury"]


def _nak_lord_of_long(lon):
    """Vimshottari ruler of the nakshatra containing this longitude."""
    try:
        return NAKSHATRA_LORDS[int((float(lon) % 360.0) / (360.0 / 27.0)) % 9]
    except Exception:
        return None


def _navamsa_sign_of_long(lon):
    """Return the navamsa sign index containing a longitude.
    Each 3-degree-20-minute nakshatra quarter maps to one navamsa, giving
    int(longitude / (360/108)) % 12. Wrapping first normalizes the boundary at
    360 degrees; ordinary chart longitudes are already below that boundary."""
    return int((float(lon) % 360.0) / (360.0 / 108.0)) % 12


def _house_number(asc_sign, sign):
    """Whole-sign house number of a sign relative to ascendant sign (1..12)."""
    return ((sign - asc_sign) % 12) + 1


SIGN_LORDS = ["Mars", "Venus", "Mercury", "Moon", "Sun", "Mercury",
              "Venus", "Mars", "Jupiter", "Saturn", "Saturn", "Jupiter"]

EXALTATION = {"Sun": 0, "Moon": 1, "Mars": 9, "Mercury": 5, "Jupiter": 3,
              "Venus": 11, "Saturn": 6, "Rahu": 1, "Ketu": 7}


STD_COMBUSTION_ORBS = {"Moon": 12.0, "Mars": 17.0, "Mercury": 14.0,
                       "Jupiter": 11.0, "Venus": 10.0, "Saturn": 15.0}
STD_COMBUSTION_ORBS_RETRO = {"Mercury": 12.0, "Venus": 8.0}
CAZIMI_MAX_DEG = 0.2833                


DAGDHA_RASIS = {
    1: [6, 9], 2: [8, 11], 3: [4, 9], 4: [1, 10], 5: [2, 5],
    6: [0, 4], 7: [3, 8], 8: [2, 5], 9: [4, 7], 10: [4, 7],
    11: [8, 11], 12: [6, 9], 13: [1, 4], 14: [2, 5, 8, 11],
}
DAGDHA_RASIS_VARIANTS = {10: [6, 7], 13: [1, 10]}


KAKSHYA_LORDS = ["Saturn", "Jupiter", "Mars", "Sun", "Venus", "Mercury", "Moon", "Lagna"]
KAKSHYA_ROW_IDS = {"Sun": 0, "Moon": 1, "Mars": 2, "Mercury": 3, "Jupiter": 4,
                   "Venus": 5, "Saturn": 6, "Lagna": 7}
KAKSHYA_SPAN_DEG = 3.75


BAV_ROW_NAMES = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Lagna"]


YOGINI_NAMES_BY_LORD_ID = {1: "Mangala", 0: "Pingala", 4: "Dhanya", 2: "Bhramari",
                           3: "Bhadrika", 6: "Ulka", 5: "Siddha", 7: "Sankata"}


def _dignity(planet, sign):
    """Return objective dignity label from sign placement."""
    if planet in EXALTATION:
        if sign == EXALTATION[planet]:
            return "Exalted"
        if sign == (EXALTATION[planet] + 6) % 12:
            return "Debilitated"
    if SIGN_LORDS[sign] == planet:
        return "Own_sign"
    return "In_other_sign"


_PYJHORA_CONFIG_LOCK = __import__("threading").RLock()


_COMPAT_PATCHES = []
_PATCH_LEDGER = _PatchLedger(upstream_revision=_PINNED_PYJHORA_COMMIT)


def _apply_compat_patch(obj, attr, new_value, reason="", affected_sections=None, required=False):
    """Record + apply a monkey-patch; restored by `_restore_compat_patches`."""
    _COMPAT_PATCHES.append((obj, attr, getattr(obj, attr, None), hasattr(obj, attr), reason))
    setattr(obj, attr, new_value)
    _PATCH_LEDGER.record_installed(
        obj, attr, reason=reason, affected_sections=affected_sections, required=required
    )


def _record_patch_inapplicable(module, attr, reason, affected_sections=None):
    _PATCH_LEDGER.record_inapplicable(module, attr, reason, affected_sections=affected_sections)


def _record_patch_failed(module, attr, exc, affected_sections=None, required=True):
    _PATCH_LEDGER.record_failed(
        module, attr, str(exc), affected_sections=affected_sections, required=required
    )


def _restore_compat_patches():
    while _COMPAT_PATCHES:
        obj, attr, orig, existed, _reason = _COMPAT_PATCHES.pop()
        try:
            if existed:
                setattr(obj, attr, orig)
            elif hasattr(obj, attr):
                delattr(obj, attr)
        except Exception:
            pass


def _compat_patch_report():
    """JSON-safe snapshot of installed, failed, and inapplicable compatibility patches.

    Captured into `__meta__.compatibility_patches` after all sections complete and before
    `_restore_compat_patches` runs, so mid-run patches and any failures are preserved.
    """
    return _PATCH_LEDGER.snapshot()


def _pyjhora_version(env=None):
    """PyJHora version string. 5.0 moved it from `jhora.__version__` to
 `jhora._package_info.version`; resolve tolerantly across both."""
    try:
        j = (env or {}).get("jhora")
        v = getattr(j, "__version__", None)
        if v:
            return str(v)
        import jhora._package_info as _pi
        return str(getattr(_pi, "version", "?"))
    except Exception:
        return "?"


def _install_polar_support():
    """Keep the whole-sign Ascendant available when polar Placidus cusps fail."""
    import swisseph as swe
    from jhora import const, utils
    from jhora.panchanga import drik

    upstream_ascendant = drik.ascendant

    def ascendant(jd, place, dhasa_progression_correction=0.0):
        try:
            return upstream_ascendant(jd, place, dhasa_progression_correction)
        except swe.Error:
            if abs(place.latitude) < 66:
                raise
        longitude = utils.norm360(_whole_sign_ascendant(
            swe, jd, place.latitude, place.longitude, place.timezone,
            sidereal=not const._TROPICAL_MODE) + dhasa_progression_correction)
        sign = int(longitude / 30)
        star, quarter, _ = drik.nakshatra_pada(longitude)
        return [sign, longitude % 30, star, quarter]

    def guard_horizon(upstream, name):
        def checked(jd, place):
            result = upstream(jd, place)
            if abs(place.latitude) >= 66 and not 0 <= result[0] < 24:
                raise ValueError(f"{name} unavailable on this polar local date")
            return result
        return checked

    _apply_compat_patch(drik, "ascendant", ascendant, "Whole-sign Ascendant when polar Placidus cusps fail")
    for name in ("sunrise", "sunset", "moonrise", "moonset"):
        _apply_compat_patch(drik, name, guard_horizon(getattr(drik, name), name),
                            "Disclose absent horizon events on polar dates")

    # A polar whole-sign chart uses its actual angular derivative, not an
    # equatorial rotation constant. At a discontinuity the value is unavailable.
    upstream_ascendant_speed = drik.ascendant_speed

    def ascendant_speed(jd, place):
        if abs(place.latitude) >= 66:
            return _whole_sign_ascendant_speed(
                swe, jd, place.latitude, place.longitude, place.timezone,
                sidereal=not const._TROPICAL_MODE)
        return upstream_ascendant_speed(jd, place)
    _apply_compat_patch(drik, "ascendant_speed", ascendant_speed,
                        "Polar whole-sign ascendant derivative from Swiss angles")


def _install_compat_patches():
    """Install every wrapper-side PyJHora compatibility patch (idempotent-ish:
 call once per chart run inside `_isolated_pyjhora_config`)."""
    _install_polar_support()


    try:
        from jhora.horoscope.chart import strength as _st
        if hasattr(_st, "_cheshta_bala_new"):
            _apply_compat_patch(
                _st, "_cheshta_bala",
                lambda j, p: _st._cheshta_bala_new(j, p, use_epoch_table=True),
                reason="upstream _cheshta_bala raises 'dict' has no attribute 'index' "
                       "(present in 4.8.7 AND 5.0-dev); delegate to the maintained "
                       "_cheshta_bala_new used internally by shad_bala",
                affected_sections=["strengths", "strength_full"], required=True)
        else:
            _record_patch_inapplicable("jhora.horoscope.chart.strength", "_cheshta_bala",
                                       "_cheshta_bala_new absent in installed PyJHora")
    except Exception as _pe:
        _record_patch_failed("jhora.horoscope.chart.strength", "_cheshta_bala", _pe)


    try:
        from jhora.panchanga import drik as _dk
        import inspect as _insp
        if hasattr(_dk, "previous_ascendant_entry_date") and hasattr(_dk, "next_ascendant_entry_date"):
            _nparams = _insp.signature(_dk.next_ascendant_entry_date).parameters
            _pparams = _insp.signature(_dk.previous_ascendant_entry_date).parameters
            if "increment_days" not in _nparams and "increment_days" in _pparams:
                def _prev_asc_entry_fixed(jd, place, increment_days=0.01, precision=0.1,
                                          raasi=None, divisional_chart_factor=1):
                    return _dk.next_ascendant_entry_date(
                        jd, place, direction=-1, precision=precision, raasi=raasi,
                        divisional_chart_factor=divisional_chart_factor)
                _apply_compat_patch(
                    _dk, "previous_ascendant_entry_date", _prev_asc_entry_fixed,
                    reason="5.0-dev previous_ascendant_entry_date forwards increment_days= to "
                           "next_ascendant_entry_date which dropped that kwarg (TypeError on "
                           "every call); strip it and forward direction=-1")
            else:
                _record_patch_inapplicable(
                    "jhora.panchanga.drik", "previous_ascendant_entry_date",
                    "upstream signature already drops increment_days and delegates with direction=-1")
    except Exception as _pe:
        _record_patch_failed("jhora.panchanga.drik", "previous_ascendant_entry_date", _pe)


    try:
        from jhora.horoscope.transit import tajaka_yoga as _ty
        from jhora.horoscope.chart import charts as _ch
        if not hasattr(_ty, "charts"):
            _apply_compat_patch(
                _ty, "charts", _ch,
                reason="5.0-dev tajaka_yoga references global 'charts' without importing it "
                       "(NameError in get_duhphali_kutta_yoga_planet_pairs); inject the module",
                affected_sections=["tajaka", "tajaka_deep"], required=True)
        else:
            _record_patch_inapplicable(
                "jhora.horoscope.transit.tajaka_yoga", "charts",
                "upstream tajaka_yoga already imports charts")
    except Exception as _pe:
        _record_patch_failed("jhora.horoscope.transit.tajaka_yoga", "charts", _pe,
                             affected_sections=["tajaka", "tajaka_deep"])


    try:
        from jhora.horoscope.chart import raja_yoga as _ry
        from jhora.horoscope.chart import charts as _ryc, house as _ryh
        from jhora import utils as _ryu, const as _ryconst

        def _check_other_raja_yoga_2_fixed(jd, place, divisional_chart_factor=1):
            planet_positions = _ryc.divisional_chart(
                jd, place, divisional_chart_factor=divisional_chart_factor)[:_ryconst._pp_count_upto_ketu]
            h_to_p = _ryu.get_house_planet_list_from_planet_positions(planet_positions)
            p_to_h = _ryu.get_planet_house_dictionary_from_planet_positions(planet_positions)
            chara_karakas = _ryh.chara_karakas(planet_positions)
            asc_house = p_to_h['L']
            lagna_lord = _ryh.house_owner_from_planet_positions(planet_positions, asc_house)
            fifth_house = (asc_house + _ryconst.HOUSE_5) % 12
            fifth_lord = _ryh.house_owner_from_planet_positions(planet_positions, fifth_house)
            ak = chara_karakas[0]; pk = chara_karakas[5]
            chk1 = (p_to_h[lagna_lord] == fifth_house) and (p_to_h[fifth_lord] == asc_house)
            chk2_1 = (p_to_h[ak] == asc_house) and (p_to_h[pk] == asc_house)
            chk2_2 = (p_to_h[ak] == fifth_house) and (p_to_h[pk] == fifth_house)
            chk2 = chk2_1 or chk2_2
            chk3_1 = _ryconst.house_strengths_of_planets[ak][p_to_h[ak]] > _ryconst._FRIEND and \
                _ryconst.house_strengths_of_planets[pk][p_to_h[pk]] > _ryconst._FRIEND
            chk3_2 = _ryconst.house_strengths_of_planets[lagna_lord][fifth_house] > _ryconst._FRIEND and \
                _ryconst.house_strengths_of_planets[fifth_lord][asc_house] > _ryconst._FRIEND
            chk3 = chk3_1 and chk3_2
            lagna_lord_aspects = _ryh.aspected_planets_of_the_raasi(h_to_p, fifth_house)


            _benefics = _ryc.benefics(jd, place)
            chk4_1 = any(lp in _benefics for lp in lagna_lord_aspects)
            fifth_lord_aspects = _ryh.aspected_planets_of_the_raasi(h_to_p, asc_house)
            chk4_2 = any(fp in _benefics for fp in fifth_lord_aspects)
            ak_lord_aspects = _ryh.aspected_planets_of_the_raasi(h_to_p, p_to_h[ak])
            chk4_3 = any(lp in _benefics for lp in ak_lord_aspects)
            pk_lord_aspects = _ryh.aspected_planets_of_the_raasi(h_to_p, p_to_h[pk])
            chk4_4 = any(fp in _benefics for fp in pk_lord_aspects)
            chk4 = chk4_1 and chk4_2 and chk4_3 and chk4_4
            return chk1 and chk2 and (chk3 or chk4)

        if hasattr(_ry, "check_other_raja_yoga_2"):
            _apply_compat_patch(
                _ry, "check_other_raja_yoga_2", _check_other_raja_yoga_2_fixed,
                reason="upstream chk4_1 uses charts.benefics(jd,place)[0] — a single INT "
                       "in this build — as an `in` container (TypeError on every call); "
                       "wrapper reimplementation drops the [0]; all other criteria identical")
    except Exception:
        pass


    try:
        from jhora.horoscope.chart import yoga as _yg
        import inspect as _yinsp

        def _kwargs_sink_wrapper(orig):
            _params = set(_yinsp.signature(orig).parameters)
            dropped = []   
            def _patched(*a, **kw):
                dropped[:] = [k for k in kw if k not in _params]
                for k in dropped:
                    kw.pop(k, None)
                return orig(*a, **kw)
            _patched.__wrapped__ = orig
            try:
                _patched.__name__ = orig.__name__
            except Exception:
                pass
            return _patched, lambda: dropped

        for _calc_name, _drop_hint in (
                ("_balya_dhana_yoga_calculation", "natural_benefics"),
                ("_matrunasa_yoga_198_calculation", "planet_positions_navamsa")):
            _orig = getattr(_yg, _calc_name, None)
            if _orig is None:
                continue
            _accepts = set(_yinsp.signature(_orig).parameters)
            if _drop_hint not in _accepts:
                _patched, _dropped_fn = _kwargs_sink_wrapper(_orig)
                _apply_compat_patch(
                    _yg, _calc_name, _patched,
                    reason="upstream public wrapper forwards kwarg %r the internal "
                           "calculation no longer accepts (TypeError); wrapper drops "
                           "the unsupported kwarg — internal values unchanged" % _drop_hint)
    except Exception:
        pass


    try:
        from jhora.horoscope.transit import tajaka as _tjm
        _orig_cj = getattr(_tjm, "conjunction_aspects_of_the_raasi", None)
        if _orig_cj is not None:
            def _conj_aspects_fixed(house_planet_dict, raasi):
                try:
                    return _orig_cj(house_planet_dict, raasi)
                except ValueError as _ve:
                    if "is not in list" in str(_ve):
                        return [], []          
                    raise
            _conj_aspects_fixed.__wrapped__ = _orig_cj
            _conj_aspects_fixed.__name__ = _orig_cj.__name__
            _apply_compat_patch(
                _tjm, "conjunction_aspects_of_the_raasi", _conj_aspects_fixed,
                reason="upstream raises ValueError('N is not in list') when the "
                       "queried raasi is unoccupied, killing the whole aspect chain; "
                       "empty sign now yields no conjunction aspect ([], [])")
    except Exception:
        pass


    try:
        from jhora.horoscope.transit import tajaka as _tajaka_selector
        def _lord_of_tajaka_chart_fixed(jd, place, candidates):
            _charts = _tajaka_selector.charts
            _utils = _tajaka_selector.utils
            _const = _tajaka_selector.const
            chart = _charts.divisional_chart(jd, place, divisional_chart_factor=1)
            p_to_h = _utils.get_planet_house_dictionary_from_planet_positions(chart)
            h_to_p = _utils.get_house_to_planet_dict_from_planet_to_house_dict(p_to_h)
            asc_house = p_to_h[_const._ascendant_symbol]
            valid = []
            for candidate in candidates:
                if isinstance(candidate, int) and 0 <= candidate <= 6 and candidate not in valid:
                    valid.append(candidate)
            if not valid:
                raise ValueError("no eligible seven-graha Tajaka lord candidate")
            shortlisted = [
                candidate for candidate in valid
                if _tajaka_selector.planet_has_benefic_aspect_on_house(h_to_p, candidate, asc_house)
            ]
            if len(shortlisted) == 1:
                return shortlisted[0]
            if not shortlisted:
                shortlisted = [
                    candidate for candidate in valid
                    if _tajaka_selector.planet_has_malefic_aspect_on_house(h_to_p, candidate, asc_house)
                ]
            if len(shortlisted) == 1:
                return shortlisted[0]
            pvb = _tajaka_selector.strength.pancha_vargeeya_bala(jd, place)
            strongest = max(valid, key=lambda candidate: pvb[candidate])
            if pvb[strongest] > _const.pancha_vargeeya_bala_strength_threshold:
                return strongest
            return valid[0]
        _lord_of_tajaka_chart_fixed.__wrapped__ = _tajaka_selector._get_the_lord_of_tajaka_chart
        _apply_compat_patch(
            _tajaka_selector, "_get_the_lord_of_tajaka_chart", _lord_of_tajaka_chart_fixed,
            reason="exclude nodes from the seven-graha strength table and return the actual winning planet ID rather than its candidate-list position",
            affected_sections=["tajaka", "tajaka_deep"], required=True)
    except Exception as _pe:
        _record_patch_failed("jhora.horoscope.transit.tajaka", "_get_the_lord_of_tajaka_chart",
                             _pe, affected_sections=["tajaka", "tajaka_deep"])


    try:
        from jhora import utils as _jutils22, const as _jconst22
        if hasattr(_jutils22, "get_amsa_ruler_from_planet_longitude"):
            _odd22 = tuple(_jconst22.odd_signs)
            # Detect whether upstream returns 1..60 (5.0.2 candidate) vs broken parity (5.0).
            _probe_aries_0 = _jutils22.get_amsa_ruler_from_planet_longitude(0.1, 0)
            _probe_taurus_0 = _jutils22.get_amsa_ruler_from_planet_longitude(0.1, 1)
            if (_probe_aries_0, _probe_taurus_0) == (0, 59):
                _record_patch_inapplicable(
                    "jhora.utils", "get_amsa_ruler_from_planet_longitude",
                    "upstream already returns zero-based 0..59 with odd-forward/even-reverse parity",
                    affected_sections=["vargas_all", "yogas_all"])
            elif (_probe_aries_0, _probe_taurus_0) == (1, 60):
                # Upstream 5.0.2 returns 1..60; leave upstream intact for library callers that
                # expect 1..60 and normalize explicitly at resolve_d60_deity boundary.
                _record_patch_inapplicable(
                    "jhora.utils", "get_amsa_ruler_from_planet_longitude",
                    "upstream returns verified 1..60 indices; wrapper normalizes to 0..59 via resolve_d60_deity",
                    affected_sections=["vargas_all"])
            else:
                def _amsa_ruler_fixed22(planet_longitude, planet_house, _odd=_odd22):
                    return _compute_d60_index_zero_based(planet_longitude, planet_house, odd_signs=_odd)
                _amsa_ruler_fixed22.__name__ = "get_amsa_ruler_from_planet_longitude"
                _apply_compat_patch(
                    _jutils22, "get_amsa_ruler_from_planet_longitude", _amsa_ruler_fixed22,
                    reason="use zero-based D60 deity indices with forward counting in odd signs and reverse counting in even signs; value + 1 matches charts._d60_ruler_index",
                    affected_sections=["vargas_all", "yogas_all"], required=True)
    except Exception as _pe:
        _record_patch_failed("jhora.utils", "get_amsa_ruler_from_planet_longitude",
                             _pe, affected_sections=["vargas_all"])


    try:
        from jhora.panchanga import drik as _drik22e
        _orig_pp22 = getattr(_drik22e, "planetary_positions", None)
        if _orig_pp22 is not None and \
                isinstance(getattr(_drik22e, "planet_list", None), dict):
            class _PLAdapter22(dict):
                def index(self, key):
                    return list(self.keys()).index(key)
            def _planetary_positions_fixed22(*a, **k):
                _backup_pl22 = _drik22e.planet_list
                _drik22e.planet_list = _PLAdapter22(_backup_pl22)
                try:
                    return _orig_pp22(*a, **k)
                finally:
                    _drik22e.planet_list = _backup_pl22
            _planetary_positions_fixed22.__name__ = "planetary_positions"
            _planetary_positions_fixed22.__wrapped__ = _orig_pp22
            _apply_compat_patch(
                _drik22e, "planetary_positions", _planetary_positions_fixed22,
                reason="upstream issue #78: planetary_positions calls "
                       "planet_list.index() but 5.0's planet_list is a dict — "
                       "AttributeError on every direct public call; scoped adapter "
                       "restores the old list-position semantics per the pending PR")
    except Exception:
        pass


    try:
        from jhora.panchanga import drik as _drik22
        from jhora import utils as _ju22, const as _jc22
        if hasattr(_drik22, "_upagraha_longitude_full"):
            _Date22 = _drik22.Date
            def _upagraha_long_full_fixed22(dob, tob, place, planet_index,
                                            upagraha_part='middle',
                                            dhasa_progression_correction=0.0):
                jd = _ju22.julian_day_number(dob, tob)        
                midnight = _ju22.gregorian_to_jd(_Date22(dob.year, dob.month, dob.day))
                rise = _drik22.sunrise(midnight, place)[2]    
                setting = _drik22.sunset(midnight, place)[2]
                weekday = _drik22.vaara(jd, place)
                if jd < rise:            
                    start, end = _drik22.sunset(midnight - 1.0, place)[2], rise
                    rulers = _jc22.night_rulers[weekday]
                elif jd >= setting:      
                    start, end = setting, _drik22.sunrise(midnight + 1.0, place)[2]
                    rulers = _jc22.night_rulers[weekday]
                else:                    
                    start, end = rise, setting
                    rulers = _jc22.day_rulers[weekday]
                part = list(rulers).index(planet_index)
                if str(upagraha_part).lower() == 'middle':
                    part += 0.5
                jd_kaala = start + part * (end - start) / 8.0  
                clong = _drik22.ascendant(jd_kaala, place)
                return _ju22.norm360(clong[0] * 30 + clong[1]
                                     + dhasa_progression_correction)
            _upagraha_long_full_fixed22.__name__ = "_upagraha_longitude_full"
            _apply_compat_patch(
                _drik22, "_upagraha_longitude_full", _upagraha_long_full_fixed22,
                reason="upstream issue #83: night upagrahas evaluated from the wrong "
                       "interval (after-sunset parts from next sunrise, pre-dawn parts "
                       "from today's sunrise) + date-discarding clock-hour math; fixed "
                       "with absolute local-JD intervals per the pending upstream PR")
    except Exception:
        pass


    try:
        from jhora.panchanga import drik as _drik22b
        from jhora import utils as _ju22b, const as _jc22b
        if hasattr(_drik22b, "special_ascendant"):
            def _special_asc_fixed22(jd, place, lagna_rate_factor=1.0,
                                     dhasa_progression_correction=0.0,
                                     special_lagna_continuity=None):
                if special_lagna_continuity is None:
                    special_lagna_continuity = _jc22b.special_lagna_continuity
                srise = _drik22b.sunrise(jd, place)
                if jd < srise[2]:                    
                    srise = _drik22b.sunrise(jd - 1.0, place)
                time_diff_mins = (jd - srise[2]) * 1440.0   
                jd_spl_lagna = jd if special_lagna_continuity else srise[2]
                pp = _drik22b.dhasavarga(jd_spl_lagna, place)
                sun_long = pp[_jc22b.SUN_ID][1][0] * 30 + pp[_jc22b.SUN_ID][1][1]
                spl_long = _ju22b.norm360(sun_long + (time_diff_mins * lagna_rate_factor)
                                          + dhasa_progression_correction)
                return _drik22b.dasavarga_from_long(spl_long)
            _special_asc_fixed22.__name__ = "special_ascendant"
            _apply_compat_patch(
                _drik22b, "special_ascendant", _special_asc_fixed22,
                reason="upstream issue #83: special lagnas read the anchor Sun tz hours "
                       "away from sunrise (double timezone) and compute elapsed time in "
                       "clock hours (wrong for pre-dawn births); fixed per the pending "
                       "upstream PR (previous-sunrise fallback + JD elapsed minutes)")
    except Exception:
        pass


    try:
        from jhora.panchanga import drik as _drik22c
        from jhora import utils as _ju22c, const as _jc22c
        if hasattr(_drik22c, "pranapada_lagna"):
            def _pranapada_fixed22(jd, place, dhasa_progression_correction=0.0,
                                   special_lagna_continuity=None):
                rise_jd = _drik22c.sunrise(jd, place)[2]
                if jd < rise_jd:                     
                    rise_jd = _drik22c.sunrise(jd - 1.0, place)[2]
                sun_long = _drik22c.solar_longitude(jd - place.timezone / 24.0)
                sun_sign, _ = _drik22c.dasavarga_from_long(sun_long)
                if sun_sign in _jc22c.fixed_signs:
                    offset = 240.0                   
                elif sun_sign in _jc22c.dual_signs:
                    offset = 120.0                   
                else:
                    offset = 0.0                     
                pranapada_longitude = _ju22c.norm360(
                    sun_long + (jd - rise_jd) * 1440.0 * 5.0 + offset
                    + dhasa_progression_correction)
                return _drik22c.dasavarga_from_long(pranapada_longitude)
            _pranapada_fixed22.__name__ = "pranapada_lagna"
            _apply_compat_patch(
                _drik22c, "pranapada_lagna", _pranapada_fixed22,
                reason="upstream issue #83: pranapada built on the vighiti-lagna rate "
                       "(3x the classical 5 deg/min) and a sunrise-anchored Sun; "
                       "reimplemented per the classical rule quoted in its own "
                       "docstring (1 rasi per 15 vighatis from the birth Sun, offset "
                       "by sign-mobility, single progression)")
    except Exception:
        pass


    try:
        from jhora.panchanga import surya_sidhantha as _ss22
        from jhora import const as _jc22d
        import math as _math22
        if hasattr(_ss22, "_true_longitude_after_sighra_correction"):
            def _sighra_true_fixed22(jd, place, planet, planet_mean_long,
                                     mandaphala_correction):
                if planet in [_jc22d._SUN, _jc22d._MOON,
                              _jc22d._RAHU, _jc22d._KETU]:
                    return 0.0
                def _sind22(x): return _math22.sin(_math22.radians(x))
                def _cosd22(x): return _math22.cos(_math22.radians(x))
                mean_sun = _ss22._mean_solar_longitude(jd)[0]
                def _anom22(p_long):
                    if planet in [_jc22d._MERCURY, _jc22d._VENUS]:
                        return (p_long - mean_sun + 360.0) % 360.0
                    return (mean_sun - p_long + 360.0) % 360.0
                def _fala22(m):
                    Po, Pe = _jc22d.planet_sighra_peripheries[planet]
                    P = Pe - (Pe - Po) * abs(_sind22(m))
                    r = P / 360.0
                    R = _jc22d.mandakendrajya_indian_sine_radius * 60.0
                    dohphala = r * R * _sind22(m)
                    kotiphala = r * R * _cosd22(m)
                    sphutakoti = R + kotiphala
                    karna = _math22.sqrt(sphutakoti * sphutakoti
                                         + dohphala * dohphala)
                    return _math22.asin(dohphala / karna) * 180.0 / _math22.pi
                MP = planet_mean_long
                SE1 = _fala22(_anom22(MP))
                P1 = MP + 0.5 * SE1
                P2 = P1 + 0.5 * mandaphala_correction
                ME2 = _ss22._mandaphala_planet(jd, planet, P2)
                P3 = MP + ME2
                try:
                    _jc22d.planet_mean_longitudes[planet] = P3
                except Exception:
                    pass
                SE2 = _fala22(_anom22(P3))    
                if planet in [_jc22d._MERCURY, _jc22d._VENUS]:

                    sun_mean = _ss22._mean_solar_longitude(jd)[0]
                    sun_true = _ss22._planet_true_longitude(jd, place,
                                                            _jc22d._SUN, sun_mean)
                    return (sun_true + SE2 + 360.0) % 360.0
                return (P3 + SE2 + 360.0) % 360.0
            _sighra_true_fixed22.__name__ = "_true_longitude_after_sighra_correction"
            _apply_compat_patch(
                _ss22, "_true_longitude_after_sighra_correction", _sighra_true_fixed22,
                reason="upstream issue #75: Surya-Siddhanta sighra stage — stale-closure "
                       "anomaly at the 2nd iteration + inferior-planet composition "
                       "(geocentric = TRUE SUN + fala, not mean planet + fala; upstream "
                       "off ~150deg Venus / ~40deg Mercury) per the pending upstream PR")
    except Exception:
        pass


    try:
        from jhora.horoscope.chart import yoga as _yg23
        from jhora.horoscope.chart import charts as _ch23, house as _hs23
        from jhora import utils as _u23, const as _c23

        def _adhi_yoga_fixed23(chart_1d, natural_benefics=None):
            """ BVR-7 Adhi Yoga - natural benefics occupy 6th, 7th and 8th from Moon,
 (PATCH 14: any-benefic presence per the classical rule + pending PR #73;
 benefics list COPIED before the Mercury append so const is never mutated)"""
            p_to_h = _u23.get_planet_to_house_dict_from_chart(chart_1d)
            yoga_houses = [_c23.HOUSE_6, _c23.HOUSE_7, _c23.HOUSE_8]
            houses_from_moon = [(p_to_h[_c23.MOON_ID] + mh) % 12 for mh in yoga_houses]
            if natural_benefics is not None:
                _natural_benefics = list(natural_benefics)
            else:
                _natural_benefics = list(_c23.natural_benefics)   
            if _yg23._is_mercury_benefic(chart_1d):
                _natural_benefics += [_c23.MERCURY_ID]
            return any(p_to_h[pid] in houses_from_moon for pid in _natural_benefics)

        def _adhi_yoga_from_jd_place_fixed23(jd, place, divisional_chart_factor=1):
            """ BVR-7 Adhi Yoga (PATCH 14: any-benefic presence per PR #73)"""
            planet_positions = _ch23.divisional_chart(
                jd, place, divisional_chart_factor=divisional_chart_factor
            )[:_c23._pp_count_upto_ketu][:_c23._pp_count_upto_ketu]
            p_to_h = _u23.get_planet_house_dictionary_from_planet_positions(planet_positions)
            _natural_benefics = _ch23.benefics(
                jd, place, divisional_chart_factor=divisional_chart_factor
            )[:_c23._pp_count_upto_ketu]
            yoga_houses = [_c23.HOUSE_6, _c23.HOUSE_7, _c23.HOUSE_8]
            houses_from_moon = [(p_to_h[_c23.MOON_ID] + mh) % 12 for mh in yoga_houses]
            return any(p_to_h[pid] in houses_from_moon for pid in _natural_benefics)

        def _maalaa_yoga_fixed23(chart_1d, natural_benefics=None):
            """ BVR-101 Srik/maalaa Yoga (PATCH 14: benefics list COPIED before the
 Mercury append so const.natural_benefics is never mutated in place)"""
            p_to_h = _u23.get_planet_to_house_dict_from_chart(chart_1d)
            if natural_benefics is not None:
                _natural_benefics = list(natural_benefics)
            else:
                _natural_benefics = list(_c23.natural_benefics)   
            if _yg23._is_mercury_benefic(chart_1d):
                _natural_benefics += [_c23.MERCURY_ID]
            lagna_house = p_to_h[_c23._ascendant_symbol]
            kendra_houses = _hs23.quadrants_of_the_raasi(lagna_house)
            occupied_benefic_kendras = 0
            for house_index in kendra_houses:
                planets_in_house = _hs23.planets_in_the_house(house_index, p_to_h)
                if any(nb in planets_in_house for nb in _natural_benefics):
                    occupied_benefic_kendras += 1
            return occupied_benefic_kendras == 3

        if hasattr(_yg23, "adhi_yoga"):
            _apply_compat_patch(
                _yg23, "adhi_yoga", _adhi_yoga_fixed23,
                reason="upstream PR #73 (unmerged at the pin): Adhi yoga required ALL "
                       "benefics in 6/7/8 from the Moon — classical rule is ANY (graded "
                       "by count); AND const.natural_benefics was mutated in place by "
                       "the Mercury append (order-dependent verdict corruption)")
        if hasattr(_yg23, "adhi_yoga_from_jd_place"):
            _apply_compat_patch(
                _yg23, "adhi_yoga_from_jd_place", _adhi_yoga_from_jd_place_fixed23,
                reason="upstream PR #73 (unmerged at the pin): same all->any Adhi yoga "
                       "fix on the jd/place entry point")
        if hasattr(_yg23, "maalaa_yoga"):
            _apply_compat_patch(
                _yg23, "maalaa_yoga", _maalaa_yoga_fixed23,
                reason="const.natural_benefics mutated IN PLACE by _natural_benefics += "
                       "[MERCURY_ID] (shared-const corruption; later vajra/kamala/yava/"
                       "sreenatha verdicts depended on call order); copy before append")
    except Exception:
        pass


def _install_pyislam_shim():
    """Install the minimal pyIslam.praytimes shim if the real pyIslam is absent.
 Returns True when `import pyIslam` will succeed afterwards."""
    try:
        importlib.import_module("pyIslam")
        return True                      
    except ImportError:
        pass
    except Exception:
        return False
    import sys as _sys
    import datetime as _dtm
    import math as _math
    import types as _types
    try:
        import swisseph as _swe
    except Exception:
        return False


    _METHODS = {
        1: (18.0, 18.0, "angle"),        
        2: (18.0, 17.0, "angle"),        
        3: (19.5, 17.5, "angle"),        
        4: (18.5, 90, "minutes"),        
        5: (15.0, 15.0, "angle"),        
        6: (12.0, 12.0, "angle"),        
        7: (20.0, 18.0, "angle"),        
        8: (16.0, 16.0, "angle"),        
        9: (18.0, 90, "minutes"),        
    }
    LIST_FAJR_ISHA_METHODS = [1, 2, 3, 4, 5, 6, 7, 8, 9]   

    class PrayerConf(object):
        def __init__(self, longitude, latitude, timezone, angle_ref,
                     asr_madhab, enable_summer_time):
            self.longitude = float(longitude)
            self.latitude = float(latitude)
            self.timezone = float(timezone)
            self.angle_ref = int(angle_ref) or 5
            self.asr_madhab = int(asr_madhab) or 1
            self.enable_summer_time = bool(enable_summer_time)

    def _solar_instants(conf, gdate):
        """(fajr, sunrise, transit, sunset, isha) as LOCAL datetime.datetime — or None
 on polar-night/white-night failure. Standard formulas, Swiss-Ephemeris rise/set."""
        y, m, d = gdate.year, gdate.month, gdate.day
        jd_noon_ut = _swe.julday(y, m, d, 12.0) - conf.timezone / 24.0
        try:

            geopos = (conf.longitude, conf.latitude, 0.0)
            _rise = _swe.rise_trans(jd_noon_ut, _swe.SUN, _swe.CALC_RISE,
                                    geopos, 1013.25, 15.0, _swe.FLG_SWIEPH)[1][0]
            _set = _swe.rise_trans(jd_noon_ut, _swe.SUN, _swe.CALC_SET,
                                   geopos, 1013.25, 15.0, _swe.FLG_SWIEPH)[1][0]
            _tr = _swe.rise_trans(jd_noon_ut, _swe.SUN, _swe.CALC_MTRANSIT,
                                  geopos, 1013.25, 15.0, _swe.FLG_SWIEPH)[1][0]
        except Exception:
            return None

        _xx = _swe.calc_ut(jd_noon_ut, _swe.SUN, _swe.FLG_SWIEPH)
        _dec = _math.radians(_xx[0][1])          

        def _jd_to_local(jd_event):
            """Swiss-Ephemeris event JD (UT) -> LOCAL datetime (timezone applied)."""
            _yy, _mm, _dd, _hh = _swe.revjul(jd_event)
            return _dtm.datetime(_yy, _mm, _dd) + _dtm.timedelta(
                hours=_hh + conf.timezone)

        transit = _jd_to_local(_tr)
        sunrise = _jd_to_local(_rise)
        sunset = _jd_to_local(_set)
        fajr_angle, isha_val, isha_mode = _METHODS.get(conf.angle_ref, _METHODS[5])

        def _hour_angle_time(altitude_deg, before):
            """Time when sun center is at altitude_deg (negative = below horizon)."""
            _latr = _math.radians(conf.latitude)
            _alt = _math.radians(altitude_deg)
            _c = (_math.sin(_alt) - _math.sin(_latr) * _math.sin(_dec)) / \
                 (_math.cos(_latr) * _math.cos(_dec))
            if _c < -1.0 or _c > 1.0:
                return None
            _H = _math.degrees(_math.acos(_c)) / 15.0    
            return transit - _dtm.timedelta(hours=_H) if before else \
                   transit + _dtm.timedelta(hours=_H)

        fajr = _hour_angle_time(-fajr_angle, before=True)
        if isha_mode == "angle":
            isha = _hour_angle_time(-isha_val, before=False)
        else:                                        
            isha = sunset + _dtm.timedelta(minutes=float(isha_val))

        _factor = 2.0 if conf.asr_madhab == 2 else 1.0
        _latr = _math.radians(conf.latitude)
        _alt_asr = _math.degrees(_math.atan(1.0 / (_factor + _math.tan(abs(_latr - _dec)))))
        asr = _hour_angle_time(_alt_asr, before=False)
        return {"fajr": fajr, "sunrise": sunrise, "transit": transit,
                "sunset": sunset, "isha": isha, "asr": asr, "dec": _dec}

    class Prayer(object):
        def __init__(self, conf, date, correction_val=0):
            self._conf = conf
            self._date = date
            self._correction = _dtm.timedelta(seconds=int(correction_val or 0))
            self._day = _solar_instants(conf, date)

            self._next = _solar_instants(conf, date + _dtm.timedelta(days=1))

        @staticmethod
        def _as_time(x, shift=0):
            if x is None:
                raise ValueError("sun does not reach the required altitude on this date "
                                 "(polar condition) — shim cannot compute this instant")
            t = (x + _dtm.timedelta(seconds=int(shift or 0)))
            return t.time()

        def fajr_time(self, shift=0):
            return self._as_time(self._day["fajr"], shift)

        def sherook_time(self, shift=0):          
            return self._as_time(self._day["sunrise"], shift)

        def dohr_time(self, shift=0):             
            return self._as_time(self._day["transit"], shift)

        def asr_time(self, shift=0):
            return self._as_time(self._day["asr"], shift)

        def maghreb_time(self, shift=0):          
            return self._as_time(self._day["sunset"], shift)

        def ishaa_time(self, shift=0):
            return self._as_time(self._day["isha"], shift)

        def midnight(self):                        
            a = self._day["sunset"]; b = self._next["fajr"]
            if a is None or b is None:
                raise ValueError("polar condition — midnight not computable")
            return ((a + (b - a) / 2).time())

        def last_third_of_night(self):
            a = self._day["sunset"]; b = self._next["fajr"]
            if a is None or b is None:
                raise ValueError("polar condition — last third not computable")
            return (a + (b - a) * 2.0 / 3.0).time()

    _pkg = _types.ModuleType("pyIslam")
    _pkg.__path__ = []
    _sub = _types.ModuleType("pyIslam.praytimes")
    _sub.PrayerConf = PrayerConf
    _sub.Prayer = Prayer
    _sub.LIST_FAJR_ISHA_METHODS = LIST_FAJR_ISHA_METHODS
    _sub.__doc__ = ("wrapper shim for pyIslam.praytimes (real pyIslam absent); "
                    "standard astronomical formulas via Swiss Ephemeris; interface-compatible, "
                    "not pyIslam code")
    _pkg.praytimes = _sub
    _sys.modules["pyIslam"] = _pkg
    _sys.modules["pyIslam.praytimes"] = _sub
    return True


_HIJRI_MODULE = None
_HIJRI_TRIED = False
_HIJRI_ERR = None


def _ensure_hijri():
    """Import jhora.panchanga.hijri (installing the pyIslam shim if needed).
 Returns the hijri module or None; the result is cached per process."""
    global _HIJRI_MODULE, _HIJRI_TRIED, _HIJRI_ERR
    if _HIJRI_TRIED:
        return _HIJRI_MODULE
    _HIJRI_TRIED = True
    if importlib.util.find_spec("pyIslam") is None and "pyIslam" not in sys.modules:
        _install_pyislam_shim()
    try:
        _HIJRI_MODULE = importlib.import_module("jhora.panchanga.hijri")
    except BaseException as e:
        _HIJRI_MODULE = None
        _HIJRI_ERR = str(e)
        return None
    return _HIJRI_MODULE


@contextlib.contextmanager
def _isolated_pyjhora_config(drik, const, nodes_kw=None, ayanamsa="LAHIRI",
                             dasha_year_duration=None, install_patches=True):
    """Isolate PyJHora global configuration for one chart run.
    PyJHora stores ayanamsa, node mode, and its planet list in module globals, and
    Swiss Ephemeris also has process-wide sidereal state. Hold the configuration
    lock, snapshot state after acquiring it, apply the requested settings, and
    restore both Python and Swiss Ephemeris state on exit."""
    with _PYJHORA_CONFIG_LOCK:
        _prior = (getattr(const, "_use_true_nodes_for_rahu_ketu", None),
                  getattr(const, "_DEFAULT_AYANAMSA_MODE", None),
                  getattr(drik, "planet_list", None),
                  getattr(const, "dhasa_year_duration_default", None))
        drik.set_planet_list(**(nodes_kw or {"set_rahu_ketu_as_true_nodes": True}))


        if dasha_year_duration is not None:
            try:
                const.dhasa_year_duration_default = const.DHASA_YEAR_DURATION(int(dasha_year_duration))
            except Exception:
                pass  


        mode = str(ayanamsa).upper()
        if mode == "SIDM_USER" or mode not in const.available_ayanamsa_modes:
            raise ValueError(f"Unsupported ayanamsa {mode!r}. Use a named PyJHora mode such as LAHIRI.")
        drik.set_ayanamsa_mode(mode)


        installed_info = _inspect_engine_installation()
        _PATCH_LEDGER.reset(
            upstream_revision=installed_info.get("source_commit_installed"),
            engine_mode="wrapper" if install_patches else "stock",
        )
        if install_patches:
            _install_compat_patches()
        try:
            yield
        finally:
            _restore_compat_patches()
            prior_nodes, prior_ayan, prior_pl, prior_dyd = _prior

            try:
                if prior_nodes is not None:
                    const._use_true_nodes_for_rahu_ketu = prior_nodes
                if prior_pl is not None:
                    drik.planet_list = prior_pl
                if prior_dyd is not None:
                    const.dhasa_year_duration_default = prior_dyd
            except Exception:
                pass

            if prior_ayan is not None:
                try:
                    const._DEFAULT_AYANAMSA_MODE = str(prior_ayan)
                    drik.set_ayanamsa_mode(str(prior_ayan).upper())
                except Exception:
                    pass

def build_core(env, h, jd, place, planet_positions):
    """Base D1 positions, house occupants, lagna, panchanga basics."""
    ppl = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(ppl[LAGNA])
    core = {}


    _const = env["const"]
    _retro_names, _comb_names = None, None
    try:
        with _quiet():
            _rl = env["drik"].planets_in_retrograde(jd, place)
        _retro_names = {str(n) for n in _decode_id_list(_rl)}
    except Exception:
        pass
    try:
        with _quiet():
            _cl = env["charts"].planets_in_combustion(planet_positions)
        _comb_names = {str(n) for n in _decode_id_list(_cl)}
    except Exception:
        pass
    _PB_STD = [float(x) for x in _const.pushkara_bhagas]
    _PB_JP = [float(x) for x in _const.pushkara_bhaga_jathaka_paarijaatha]

    def _pushkara(sign_idx, deg):


        ds = deg - _PB_STD[sign_idx]
        dj = deg - _PB_JP[sign_idx]
        return {
            "degree_standard_table": _PB_STD[sign_idx],
            "distance_from_standard_deg": round(ds, 4),
            "in_pushkara_bhaga_orb_1deg": abs(ds) <= 1.0,
            "degree_jathaka_paarijaatha_table": _PB_JP[sign_idx],
            "distance_from_jathaka_paarijaatha_deg": round(dj, 4),
            "in_pushkara_bhaga_jathaka_paarijaatha_orb_1deg": abs(dj) <= 1.0,
            "in_library_membership_band": bool(_PB_STD[sign_idx] - 1.0 <= deg < _PB_STD[sign_idx]),
        }

    _lnak, _lpad, _ = _nakshatra_of_long(ppl[LAGNA])
    _lnav, _lnav_lib = _authoritative_navamsa(ppl[LAGNA], env["drik"])
    core["lagna"] = {"sign_index": asc_sign, "sign": RAASI_NAMES[asc_sign],
                     "sankrit": RAASI_SANKRIT[asc_sign],
                     "degree": min(round(ppl[LAGNA] % 30.0, 4), 29.9999),
                     "longitude": min(round(ppl[LAGNA], 4), (asc_sign + 1) * 30 - 0.0001),
                     "nakshatra": _lnak, "nakshatra_pada": _lpad,
                     "nakshatra_lord": _nak_lord_of_long(ppl[LAGNA]),
                     "navamsa_sign_index": _lnav["sign_index"],
                     "navamsa_sign": _lnav["sign"],
                     "navamsa_degree": _lnav["degree"],
                     "navamsa": _lnav,
                     "pushkara_bhaga": _pushkara(asc_sign, ppl[LAGNA] % 30.0),
                     "kp": _decode_kp_details(ppl[LAGNA]),
                     "library_navamsa": _lnav_lib}

    _sun_lon = ppl.get("Sun")
    planets = []
    for pid_name in PLANET_ORDER:
        lon = ppl[pid_name]
        s = _sign_of_long(lon); d = _deg_in_sign(lon)
        nak, pada, frac = _nakshatra_of_long(lon)
        _is_retro = pid_name in _retro_names if _retro_names is not None else None
        _lib_comb = pid_name in _comb_names if _comb_names is not None else None
        _comb_eval = _evaluate_combustion(
            pid_name, lon, _sun_lon, _is_retro, library_is_combust=_lib_comb
        )
        _adist = None
        if _sun_lon is not None:
            _dd = abs(lon - _sun_lon) % 360.0
            _adist = round(min(_dd, 360.0 - _dd), 4)
        _pnav, _pnav_lib = _authoritative_navamsa(lon, env["drik"])
        planets.append({
            "name": pid_name,
            "sign_index": s, "sign": RAASI_NAMES[s], "sankrit": RAASI_SANKRIT[s],
            "degree": min(round(d, 4), 29.9999),
            "longitude": min(round(lon, 4), (s + 1) * 30 - 0.0001),
            "house": _house_number(asc_sign, s),
            "dignity": _dignity(pid_name, s),
            "nakshatra": nak, "nakshatra_pada": pada,
            "nakshatra_lord": _nak_lord_of_long(lon),
            "navamsa_sign_index": _pnav["sign_index"],
            "navamsa_sign": _pnav["sign"],
            "navamsa_degree": _pnav["degree"],
            "navamsa": _pnav,
            "absolute_longitude": min(round(lon, 4), (s + 1) * 30 - 0.0001),
            "is_retrograde": _is_retro,
            "is_combust": _comb_eval["is_combust"],
            "combustion_rule": _comb_eval["selected_rule"],
            "combustion_threshold_deg": _comb_eval.get("threshold_deg"),
            "library_is_combust": _lib_comb,
            "combustion_library_mismatch": bool(_comb_eval.get("library_vs_standard_mismatch", False)),
            "angular_distance_from_sun": _adist,
            "pushkara_bhaga": _pushkara(s, d),
            "kp": _decode_kp_details(lon),
            "library_navamsa": _pnav_lib,
        })
    core["planets"] = planets
    core["planet_inline_flags_note"] = (
        "is_retrograde comes from drik.planets_in_retrograde(jd, place). "
        "is_combust is authoritative per classical BPHS Ch. 7 vv. 28-30 (BPHS1:L000553) and "
        "Phaladeepika Ch. 2 v. 36 (PHALA:L000230) orbs, identical to planet_flags.combust and "
        "planet_flags.combustion_detail[planet].is_combust; the alternate upstream "
        "charts.planets_in_combustion flag is retained separately in library_is_combust with "
        "combustion_library_mismatch when they differ. navamsa / navamsa_degree match vargas.D9.")


    house_table = []
    for hno in range(1, 13):
        sign = (asc_sign + hno - 1) % 12
        occ = [p for p in PLANET_ORDER if _house_number(asc_sign, _sign_of_long(ppl[p])) == hno]
        house_table.append({
            "house": hno,
            "sign_index": sign, "sign": RAASI_NAMES[sign],
            "sign_lord": SIGN_LORDS[sign],
            "planets_in_house": occ,
        })
    core["houses"] = house_table
    core["lagna_in_house"] = 1
    return core


WEEKDAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday",
                 "Friday", "Saturday"]
YOGA_NAMES = ["Vishkambha","Priti","Ayushman","Saubhagya","Shobhana","Atiganda",
              "Sukarma","Dhriti","Shula","Ganda","Vriddhi","Dhruva","Vyaghata",
              "Harshana","Vajra","Siddhi","Vyatipata","Variyana","Parigha","Shiva",
              "Siddha","Sadhya","Shubha","Shukla","Brahma","Indra","Vaidhriti"]
KARANA_FIRST = ["Kimstughna"]
KARANA_CYCLE = ["Bava","Balava","Kaulava","Taitila","Gara","Vanija","Vishti"]
TITHI_NAMES = ["Pratipada","Dwitiya","Tritiya","Chaturthi","Panchami","Shashthi",
               "Saptami","Ashtami","Navami","Dashami","Ekadashi","Dwadashi",
               "Trayodashi","Chaturdashi"]  


def _tithi_name(idx):
    """tithi (1-based 1..30) -> (name, paksha). 1..15 Shukla, 16..30 Krishna.
 #15 = Purnima, #30 = Amavasya."""
    t = int(idx) % 30
    if t == 0:
        t = 30
    if 1 <= t <= 15:
        paksha = "Shukla"; phase = t
    else:
        paksha = "Krishna"; phase = t - 15
    if phase == 15:
        return "Purnima" if paksha == "Shukla" else "Amavasya", paksha
    return TITHI_NAMES[phase - 1], paksha


def _karana_name(idx):
    i = int(round(idx))
    if i <= 1:
        return KARANA_FIRST[0]
    return KARANA_CYCLE[(i - 2) % 7]


def _hours_to_hhmm(h):
    """A fractional local-hour count -> 'HH:MM' with day offset.

 PyJHora tithi/yoga/karana START hours are frequently NEGATIVE
 (the limb began the previous civil day). The old `int(h // 24)` path
 dropped the negative day marker, so a 25-hour Krishna Panchami showed
 start=10:14 and end=11:40 with no (-1d) — readers treated tithi times
 as empty/nonsensical. floor(h/24) now emits '(-1d)' / '(+Nd)'.
 """
    try:
        h = float(h)
        day_shift = int(math.floor(h / 24.0))
        rem = h - day_shift * 24.0
        if rem < 0:
            rem += 24.0
            day_shift -= 1
        hh = int(rem)
        mm = int((rem - hh) * 60.0)   
        clock = f"{hh:02d}:{mm:02d}"
        if day_shift > 0:
            return f"{clock} (+{day_shift}d)"
        if day_shift < 0:
            return f"{clock} ({day_shift}d)"
        return clock
    except Exception:
        return h


def _span_times(start_h, end_h):
    """Decode a (start_hours, end_hours) pair that may be negative / >24."""
    out = {}
    try:
        sh, eh = float(start_h), float(end_h)
        out["start_hours_raw"] = round(sh, 6)
        out["end_hours_raw"] = round(eh, 6)
        out["start_time"] = _hours_to_hhmm(sh)
        out["end_time"] = _hours_to_hhmm(eh)
        out["duration_hours"] = round(eh - sh, 6)
        out["started_previous_civil_day"] = bool(sh < 0)
        out["ends_next_civil_day"] = bool(eh >= 24.0)
    except Exception as e:
        out["__error__"] = str(e)
    return out


SAMVATSARA_NAMES = [
    "Prabhava", "Vibhava", "Shukla", "Pramoda", "Prajapati", "Angira",
    "Shrimukha", "Bhava", "Yuva", "Dhatri", "Ishvara", "Bahudhanya",
    "Pramathi", "Vikrama", "Vrisha", "Chitrabhanu", "Svabhanu", "Tarana",
    "Parthiva", "Vyaya", "Sarvajit", "Sarvadhari", "Virodhi", "Vikriti",
    "Khara", "Nandana", "Vijaya", "Jaya", "Manmatha", "Durmukha",
    "Hevilambi", "Vilambi", "Vikari", "Sharvari", "Plava", "Shubhakrit",
    "Shobhakrit", "Krodhi", "Vishvavasu", "Parabhava", "Plavanga", "Kilaka",
    "Saumya", "Sadharana", "Virodhikrit", "Paridhavi", "Pramadi", "Ananda",
    "Rakshasa", "Nala", "Pingala", "Kalayukta", "Siddharthi", "Raudra",
    "Durmati", "Dundubhi", "Rudhirodgari", "Raktakshi", "Krodhana", "Akshaya",
]
LUNAR_MONTH_NAMES = [
    "Chaitra", "Vaisakha", "Jyeshtha", "Ashadha", "Shravana", "Bhadrapada",
    "Ashvina", "Kartika", "Margashirsha", "Pausha", "Magha", "Phalguna",
]
TITHI_HOUSE_LABELS = [
    "Janma (1 self)", "Dhana (2 wealth)", "Bhratri (3 siblings)", "Matri (4 mother)",
    "Putra (5 children)", "Satru (6 enemies)", "Kalatra (7 spouse)", "Mrityu (8 longevity)",
    "Bhagya (9 fortune)", "Karma (10 career)", "Labha (11 gains)", "Vyaya (12 loss)",
]


def build_panchanga(env, h, jd, place):
    drik = env["drik"]
    out = {}
    def safe(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}


    _t = safe(drik.tithi, jd, place)
    if isinstance(_t, (list, tuple)) and len(_t):
        _tn, _tp = _tithi_name(_t[0])
        out["tithi"] = {"index": _t[0], "name": _tn, "paksha": _tp}
        if len(_t) > 2:
            out["tithi"].update(_span_times(_t[1], _t[2]))

        if len(_t) > 3 and _t[3] not in (None,):
            try:
                _ni = int(_t[3])
                _nn, _np = _tithi_name(_ni)
                out["tithi"]["next_index"] = _ni
                out["tithi"]["next_name"] = _nn
                out["tithi"]["next_paksha"] = _np
                if len(_t) > 5:
                    out["tithi"]["next_start_time"] = _hours_to_hhmm(_t[4])
                    out["tithi"]["next_end_time"] = _hours_to_hhmm(_t[5])
            except Exception:
                pass
        try:
            _td = env["utils"].TITHI_DEITIES
            out["tithi"]["nitya_devi"] = _td[(int(_t[0]) - 1) % len(_td)]
            out["tithi"]["nitya_devi_note"] = (
                "const/utils TITHI_DEITIES = the 16 Nitya Devis cycling over 30 tithis "
                "(NOT a planetary tithi-lord table — that mapping is lineage-specific "
                "and stays in omitted_checks).")
        except Exception:
            pass


        try:
            _rise84 = drik.sunrise(jd, place)[2]
            _rise_ut84 = _rise84 - place.timezone / 24.0
            _moon84 = drik.sidereal_longitude(_rise_ut84, env["const"]._MOON)
            _sun84 = drik.sidereal_longitude(_rise_ut84, env["const"]._SUN)
            _el84 = (_moon84 - _sun84) % 360.0
            _ti84 = int(_el84 // 12) + 1
            out["tithi"]["at_true_sunrise"] = {
                "index": _ti84,
                "name": _tithi_name(_ti84)[0],
                "paksha": _tithi_name(_ti84)[1],
                "elongation_deg": round(_el84, 4),
                "matches_library_tithi": bool(int(_t[0]) == _ti84),
                "__note__": ("/ upstream issue #84: the library tithi index above "
                             "is evaluated at sunrise + tz hours (local-JD bug in "
                             "drik._get_tithi, maintainer-confirmed; fixed only in the "
                             "unpublished V5.0). This field is evaluated at the TRUE UT "
                             "of sunrise — the classical panchangam day-tithi. When "
                             "they differ, a tithi ended between sunrise and "
                             "sunrise+tz; prefer this field for day-of-birth "
                             "panchangam identification.")}
        except Exception as _e84:
            out["tithi"]["at_true_sunrise"] = {"__error__": str(_e84)}
    else:
        out["tithi"] = _t


    try:
        # _t may be the library's __error__ dict when the birth date is polar
        # (sunrise/sunset unavailable); skip dagdha cleanly in that case.
        if isinstance(_t, (list, tuple)) and _t and not isinstance(_t[0], dict):
            _ti11 = int(_t[0])
        elif isinstance(_t, (int, float)):
            _ti11 = int(_t)
        else:
            raise ValueError("tithi unavailable — dagdha rasis depend on the running tithi")
        _tk11 = 0 if _ti11 in (15, 30) else ((_ti11 - 1) % 15) + 1
        _dsg11 = DAGDHA_RASIS.get(_tk11, [])
        _dr = {"tithi_index": _ti11,
               "tithi_name": _tithi_name(_ti11)[0],
               "paksha": _tithi_name(_ti11)[1],
               "table_row_used": (_tk11 if _tk11 else None),
               "mapping": ("shukla tithi n -> table row n; krishna tithi n -> row "
                           "n-15; Purnima (15) and Amavasya (30) -> no dagdha rasis"),
               "dagdha_signs": [RAASI_NAMES[i] for i in _dsg11],
               "dagdha_sign_indices": list(_dsg11)}
        if _tk11 in DAGDHA_RASIS_VARIANTS:
            _dr["disputed_variant_signs"] = [RAASI_NAMES[i] for i in
                                             DAGDHA_RASIS_VARIANTS[_tk11]]
        try:
            _rc11 = env["charts"].rasi_chart(jd, place)
            _lp11 = _planetary_longitude(_rc11)
            _asc11 = _sign_of_long(_lp11[LAGNA])
            _dr["planets_in_dagdha_signs"] = [
                {"planet": _pn11,
                 "sign": RAASI_NAMES[_sign_of_long(_lp11[_pn11])],
                 "house": _house_number(_asc11, _sign_of_long(_lp11[_pn11]))}
                for _pn11 in PLANET_ORDER
                if _sign_of_long(_lp11[_pn11]) in _dsg11]
            _dr["houses_in_dagdha"] = [_house_number(_asc11, i) for i in _dsg11]
        except Exception:
            _dr["planets_in_dagdha_signs"] = "__error__ (positions unavailable)"
        _dr["__note__"] = (
            "dagdha rasis — the signs 'burnt' by the running "
            "tithi; initiating the sign's matters (travel, marriage, new ventures) is "
            "traditionally avoided while it is dagdha, and natal planets sitting in a "
            "dagdha sign at birth are listed for reading context. Primary table per "
            "the selected source (anandamoyee.home.blog, matching the Muhurta "
            "Chintamani-lineage tables); freevedicastro.com differs ONLY on Dashami "
            "(Libra+Scorpio instead of Leo+Scorpio) and Trayodashi (Taurus+Aquarius "
            "instead of Taurus+Leo) — both variants disclosed above. The dagdha YOGA "
            "muhurta combinations (tithi x vara / nakshatra x vara) remain uncomputed "
            "— see panchanga.omitted_checks.")
        out["dagdha_rasis"] = _dr
    except Exception as e:
        out["dagdha_rasis"] = {"__error__": str(e)}
    _y = safe(drik.yogam, jd, place)
    if _y and isinstance(_y, (list, tuple)):
        out["yoga"] = {"index": _y[0], "name": YOGA_NAMES[(int(_y[0]) - 1) % 27],
                       "fraction_left": _y[3] if len(_y) > 3 else None}
        if len(_y) > 2:
            out["yoga"].update(_span_times(_y[1], _y[2]))


        try:
            _lp, _ap = env["const"].yogam_lords_and_avayogis[(int(_y[0]) - 1) % 27]
            out["yoga"]["lord"] = _planet_name(_lp)
            out["yoga"]["avayogi"] = _planet_name(_ap)
            out["yoga"]["lords_source"] = "const.yogam_lords_and_avayogis (PyJHora)"
        except Exception as e:
            out["yoga"]["lord"] = {"__error__": str(e)}

        try:
            _rise84y = drik.sunrise(jd, place)[2]
            _rise_ut84y = _rise84y - place.timezone / 24.0
            _moon84y = drik.sidereal_longitude(_rise_ut84y, env["const"]._MOON)
            _sun84y = drik.sidereal_longitude(_rise_ut84y, env["const"]._SUN)
            _sum84 = (_moon84y + _sun84y) % 360.0
            _yo84 = int(_sum84 // (360.0 / 27.0)) + 1     
            out["yoga"]["at_true_sunrise"] = {
                "index": _yo84,
                "name": YOGA_NAMES[(_yo84 - 1) % 27],
                "sum_longitude_deg": round(_sum84, 4),
                "matches_library_yoga": bool(int(_y[0]) == _yo84),
                "__note__": ("/ upstream issue #84: same local-JD bug as the "
                             "tithi — drik.yogam's sunrise anchor is evaluated tz hours "
                             "late. This field is the nitya-yoga prevailing at the TRUE "
                             "UT of sunrise (classical day-yoga).")}
        except Exception as _e84y:
            out["yoga"]["at_true_sunrise"] = {"__error__": str(_e84y)}
    else:
        out["yoga"] = _y
    _k = safe(drik.karana, jd, place)
    if _k and not isinstance(_k, dict):
        out["karana"] = {"index": _k[0], "name": _karana_name(_k[0])}
        if len(_k) > 2:
            out["karana"].update(_span_times(_k[1], _k[2]))
        try:
            _kl = env["utils"].karana_lord(int(_k[0]))
            out["karana"]["lord"] = _decode_planet_id(_kl)
            out["karana"]["lord_source"] = "utils.karana_lord (PyJHora)"
        except Exception as e:
            out["karana"]["lord"] = {"__error__": str(e)}
    else:
        out["karana"] = _k
    _w = safe(drik.vaara, jd, place)
    if _w is not None and not isinstance(_w, dict):
        out["weekday"] = {"index": _w, "name": WEEKDAY_NAMES[int(_w) % 7]}
    else:
        out["weekday"] = _w
    _n = safe(drik.nakshatra, jd, place)
    if _n and isinstance(_n, (list, tuple)):


        _frac = None
        try:
            _rc = env["charts"].rasi_chart(jd, place)
            _mlon = _planetary_longitude(_rc).get("Moon", 0)
            span = 360.0 / 27.0
            idx = int(_mlon / span) % 27
            _frac = round(max(0.0, min(1.0, 1.0 - (_mlon - idx * span) / span)), 4)
        except Exception:
            _frac = None
        out["moon_nakshatra"] = {"index": _n[0], "name": NAKSHATRAS[(int(_n[0]) - 1) % 27],
                                 "pada": _n[1] if len(_n) > 1 else None,
                                 "start_time": _hours_to_hhmm(_n[2]) if len(_n) > 2 else None,
                                 "end_time": _hours_to_hhmm(_n[3]) if len(_n) > 3 else None,
                                 "fraction_left": _frac,
                                 "next_index": _n[4] if len(_n) > 4 else None,
                                 "next_name": NAKSHATRAS[(int(_n[4]) - 1) % 27] if len(_n) > 4 else None,
                                 "next_pada": _n[5] if len(_n) > 5 else None}

        try:
            _nl = env["utils"].nakshathra_lord(int(_n[0]))
            out["moon_nakshatra"]["library_lord"] = _decode_planet_id(_nl)
            out["moon_nakshatra"]["library_lord_source"] = "utils.nakshathra_lord (PyJHora)"
        except Exception as e:
            out["moon_nakshatra"]["library_lord"] = {"__error__": str(e)}
    else:
        out["moon_nakshatra"] = _n
    try:
        out["sunrise"] = drik.sunrise(jd, place)
    except Exception as e: out["sunrise"] = str(e)
    try:
        out["sunset"] = drik.sunset(jd, place)
    except Exception as e: out["sunset"] = str(e)
    try:
        out["day_length_hours"] = drik.day_length(jd, place)
    except Exception as e: out["day_length_hours"] = str(e)
    try:
        out["moon_speed_daily"] = drik.daily_moon_speed(jd, place)
    except Exception as e: out["moon_speed_daily"] = str(e)
    try:
        out["raahu_kaalam"] = drik.raahu_kaalam(jd, place)
    except Exception as e: out["raahu_kaalam"] = str(e)
    try:
        out["is_night_birth"] = drik.is_night_birth(jd, place)
    except Exception as e: out["is_night_birth"] = str(e)


    _widx = None
    try:
        _wd = out.get("weekday")
        if isinstance(_wd, dict) and isinstance(_wd.get("index"), (int, float)):
            # normal path: weekday decoded to {"index", "name"}
            _widx = int(_wd["index"]) % 7
        elif isinstance(_wd, (int, float)):
            _widx = int(_wd) % 7
        elif isinstance(_w, (int, float)):
            # weekday could not be decoded to a dict but the raw value is numeric
            _widx = int(_w) % 7
        elif isinstance(_w, (list, tuple)) and _w and isinstance(_w[0], (int, float)):
            _widx = int(_w[0]) % 7
        VARA_LORDS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
        if _widx is not None:
            out["vara_lord"] = {"weekday_index": _widx,
                                "weekday_name": WEEKDAY_NAMES[_widx],
                                "lord": VARA_LORDS[_widx]}
        else:
            out["vara_lord"] = {"__error__": "weekday not resolvable (polar date: "
                                             "sunrise-based vara unavailable)"}
    except Exception as e:
        out["vara_lord"] = {"__error__": str(e)}
    try:


        CHALDAEAN = ["Sun", "Venus", "Mercury", "Moon", "Saturn", "Jupiter", "Mars"]
        VARA_LORDS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
        def _jd_of(x):

            if isinstance(x, (int, float)) and not isinstance(x, bool) \
                    and 2000000 < float(x) < 3000000:
                return float(x)
            if isinstance(x, (list, tuple)):
                for it in x:
                    v = _jd_of(it)
                    if v is not None:
                        return v
            return None
        sr_jd = _jd_of(drik.sunrise(jd, place))
        w_idx, hrs = _widx, None
        if sr_jd is not None and w_idx is not None:
            hrs = (jd - sr_jd) * 24.0
            if hrs < 0:                     
                w_idx = (w_idx - 1) % 7
                sr_jd = _jd_of(drik.sunrise(jd - 1, place))
                hrs = (jd - sr_jd) * 24.0 if sr_jd is not None else None
        if hrs is not None:
            k = int(hrs) % 24
            start = CHALDAEAN.index(VARA_LORDS[w_idx])
            out["janma_hora_lord"] = {
                "lord": CHALDAEAN[(start + k) % 7],
                "hora_index_of_day": k,
                "hours_since_sunrise": round(hrs, 4),
                "vedic_weekday_used": WEEKDAY_NAMES[w_idx],
                "convention": ("24 equal horas from sunrise; first hora ruled by the "
                               "weekday lord, then Chaldean descending order. Pre-sunrise "
                               "births use the previous vedic day."),
            }
        else:
            out["janma_hora_lord"] = {"__error__": "sunrise JD or weekday not resolvable"}
    except Exception as e:
        out["janma_hora_lord"] = {"__error__": str(e)}
    try:


        _sl = safe(drik.solar_longitude, jd)
        if isinstance(_sl, (int, float)) and not isinstance(_sl, bool):
            _ss = int(float(_sl) // 30) % 12
            out["ayana"] = {
                "name": "Uttarayana" if _ss in (9, 10, 11, 0, 1, 2) else "Dakshinayana",
                "sun_sign": RAASI_NAMES[_ss],
                "convention": ("sidereal/sankranti-based: Uttarayana = Sun in Capricorn.."
                               "Gemini; the tropical solstice definition differs by the "
                               "ayanamsa (~24°)")}
        else:
            out["ayana"] = {"__error__": "solar_longitude unavailable"}
    except Exception as e:
        out["ayana"] = {"__error__": str(e)}


    out["omitted_checks"] = {
        "dagdha_yoga_tithi_x_vara": (
            "the dagdha RASI table (tithi -> burnt signs) is "
            "now computed — see panchanga.dagdha_rasis (both disputed source variants "
            "disclosed there). Still NOT computed: the dagdha YOGA muhurta "
            "combinations (tithi x vara and nakshatra x vara 'burnt' pairings) — no "
            "PyJHora function exists and the combination tables differ across "
            "authorities; omission disclosed per the no-invented-data policy"),
        "tithi_shunya_rasis": ("not computed: same reason — Shunya-rasi tables differ across "
                               "authorities; omission disclosed per no-invented-data policy"),


        "panchanga_tattva_lords": ("not computed: the tithi/yoga/karana → element (tattva) "
                                   "lord mapping is a modern lineage-specific table, absent "
                                   "from PyJHora's constants and not verifiable against an "
                                   "authoritative classical source. Library-backed lords are "
                                   "exposed instead: panchanga.yoga.lord + .avayogi, "
                                   "panchanga.vara_lord, panchanga.karana.lord "
                                   "(utils.karana_lord), panchanga.moon_nakshatra.library_lord "
                                   "(utils.nakshathra_lord), core.planets[].nakshatra_lord")}
    out["chandrabalam_thaaraabalam_note"] = (
        "in PyJHora 5.0 drik.chandrabalam(jd, place) and "
        "drik.thaaraabalam(jd, place, return_only_good_stars=True) take NO moon_raasi / "
        "nakshatra keyword — the proposed natal-specific call signature does not exist in "
        "this build, so it was not adopted. Both are MUHURTA helpers evaluated at the "
        "query jd (chandrabalam lists favourable ascendant windows for the CURRENT Moon's "
        "sign; thaaraabalam lists good nakshatras for that day). Natal-relative "
        "equivalents already in this document: panchanga.nava_thaara_from_moon (the "
        "9-tara cycle from the NATAL Moon nakshatra), panchanga.nava_thaara_from_lagna, "
        "and transits.moon.transit_house_from_moon (the count from the natal Moon that "
        "drives chandrabalam/tara-bala judgement in gochara).")
    try:
        out["ayanamsa"] = drik.get_ayanamsa_value(jd)
    except Exception as e: out["ayanamsa"] = str(e)
    for name in ["chandrabalam", "thaaraabalam", "durmuhurtam", "varjyam", "amrita_gadiya"]:
        fn = getattr(drik, name, None)
        if fn:
            try:
                with _quiet():
                    out[name] = fn(jd, place)
            except Exception as e:
                out[name] = str(e)

    def ext(field, fn, *a, **k):
        if not fn:
            return
        try:
            with _quiet():
                out[field] = fn(*a, **k)
        except Exception as e:
            out[field] = str(e)

    ddate = getattr(drik, "Date", None)
    dstr = ddate(h.Date.year, h.Date.month, h.Date.day) if ddate else None
    ext("moonrise", getattr(drik, "moonrise", None), jd, place)
    ext("moonset", getattr(drik, "moonset", None), jd, place)

    _np = getattr(drik, "nakshatra_pada", None)
    if _np:
        try:
            with _quiet():
                _rc = env["charts"].rasi_chart(jd, place)
            mlong = _planetary_longitude(_rc).get("Moon", 0)
        except Exception:
            mlong = 0
        ext("nakshatra_pada", _np, mlong)
    ext("moon_fraction_yet_to_traverse", getattr(drik, "fraction_moon_yet_to_traverse", None), jd, place)
    ext("nakshatra_new", getattr(drik, "nakshatra_new", None), jd, place)

    ext("tithi_inverse_lagrange", getattr(drik, "tithi_using_inverse_lagrange", None), jd, place)
    ext("tithi_planet_speed", getattr(drik, "tithi_using_planet_speed", None), jd, place)
    ext("special_tithis", getattr(drik, "special_tithis", None), jd, place)
    ext("karaka_tithi", getattr(drik, "karaka_tithi", None), jd, place)
    ext("lunar_phase", getattr(drik, "lunar_phase", None), jd)


    _tithi_idx = None
    try:
        _tithi_idx = int(out["tithi"]["index"]) if isinstance(out.get("tithi"), dict) else None
    except Exception:
        _tithi_idx = None

    def _moon_wrap(fname):
        if not getattr(drik, fname, None):
            return None
        return lambda j: _lunar_syzygy_compat(drik, fname, j, place, tithi_idx=_tithi_idx)
    ext("full_moon", _moon_wrap("full_moon"), jd)
    ext("new_moon", _moon_wrap("new_moon"), jd)
    out["tithi_end_method"] = _DEFAULT_TITHI_END_METHOD

    ext("lunar_month", getattr(drik, "lunar_month", None), jd, place)
    ext("lunar_year", getattr(drik, "lunar_year", None), jd, place)
    ext("samvatsara", getattr(drik, "samvatsara", None), dstr, place)
    ext("vedic_date", getattr(drik, "vedic_date", None), jd, place)
    ext("lunar_month_date", getattr(drik, "lunar_month_date", None), jd, place)


    ext("lunar_month_date_purnimanta",
        (lambda j, p: drik.lunar_month_date(j, p, use_purnimanta_system=True))
        if getattr(drik, "lunar_month_date", None) else None, jd, place)
    ext("solar_month_date", getattr(drik, "solar_month_date", None), jd, place)
    ext("tamil_solar_month_date", getattr(drik, "tamil_solar_month_and_date_new", None),
        dstr, place) if dstr else None
    ext("chandrashtama", getattr(drik, "chandrashtama", None), jd, place)
    ext("daily_sun_speed", getattr(drik, "daily_sun_speed", None), jd, place)
    ext("lunar_longitude", getattr(drik, "lunar_longitude", None), jd)
    ext("solar_longitude", getattr(drik, "solar_longitude", None), jd)


    RITU_NAMES = ["Vasanta (spring)", "Greeshma (summer)", "Varsha (monsoon)",
                  "Sharath (autumn)", "Hemantha (pre-winter)", "Shishira (winter)"]
    VIVAHA_PALAN = {1: "Collateral damage to family", 2: "Wealthy and Blessed",
                    3: "Collateral damage to girl's family", 4: "Poverty and cursed",
                    5: "Gainful and beneficial", 6: "Loss of reputation and honour",
                    7: "Devastating results for the girl", 8: "Completely successful",
                    9: "Wonderable pair and blessed"}
    TAMIL_YOGAM_NAMES = ["siddha", "prabalarishta", "marana", "amritha", "amritha_siddha",
                         "mrithyu", "daghda", "yamaghata", "utpata"]
    THAARA_NAMES = ["Janma", "Sampat", "Vipat", "Kshema", "Pratyari", "Sadhaka",
                    "Vadha", "Mitra", "Atimitra"]
    def ext2(field, fn, *a, **k):
        if not fn:
            return None
        try:
            with _quiet():
                v = fn(*a, **k)
            out[field] = v
            return v
        except Exception as e:
            out[field] = str(e)
            return None

    _maasa = None
    try:
        with _quiet():
            _lm = drik.lunar_month(jd, place)
        _maasa = int(_lm[0]) if isinstance(_lm, (list, tuple)) and _lm else None
    except Exception:
        _maasa = None
    try:
        _rt = drik.ritu(_maasa) if _maasa is not None else None
        out["ritu"] = {"index": _rt, "name": RITU_NAMES[int(_rt) % 6]} if _rt is not None else None
    except Exception as e:
        out["ritu"] = str(e)
    try:
        _ey = drik.elapsed_year(jd, _maasa) if _maasa is not None else None
        out["elapsed_year"] = ({"kali_year": _ey[0], "vikrama_year": _ey[1], "saka_year": _ey[2]}
                               if isinstance(_ey, (list, tuple)) and len(_ey) >= 3 else _ey)
    except Exception as e:
        out["elapsed_year"] = str(e)
    ext2("lunar_year_index", getattr(drik, "lunar_year_index", None), jd, _maasa)
    try:
        _tg = drik.triguna(jd, place)
        out["triguna_ghatis"] = ({"sattva": _tg[0], "rajas": _tg[1], "tamas": _tg[2]}
                                 if isinstance(_tg, (list, tuple)) and len(_tg) >= 3 else _tg)
    except Exception as e:
        out["triguna_ghatis"] = str(e)
    try:
        _vt = drik.vedic_time(jd, place)
        out["vedic_time"] = ({"ghati": _vt[0], "pala": _vt[1], "vighati": _vt[2]}
                             if isinstance(_vt, (list, tuple)) and len(_vt) >= 3 else _vt)
    except Exception as e:
        out["vedic_time"] = str(e)
    try:
        _cw = drik.civil_weekday(jd)
        out["civil_weekday"] = {"index": _cw, "name": WEEKDAY_NAMES[int(_cw) % 7]}
    except Exception as e:
        out["civil_weekday"] = str(e)
    ext2("ahargana_days", getattr(drik, "ahargana", None), jd)
    ext2("kali_ahargana_days", getattr(drik, "kali_ahargana_days", None), jd)
    try:
        _vp = drik.vivaha_chakra_palan(jd, place)
        out["vivaha_chakra_palan"] = {"index": _vp, "meaning": VIVAHA_PALAN.get(int(_vp), str(_vp))}
    except Exception as e:
        out["vivaha_chakra_palan"] = str(e)
    ext2("sahasra_chandrodayam_date", getattr(drik, "sahasra_chandrodayam", None), jd, place)
    try:
        _ty = drik.tamil_yogam(jd, place)
        if isinstance(_ty, (list, tuple)) and _ty:
            out["tamil_yogam"] = {"index": _ty[0],
                                  "name": TAMIL_YOGAM_NAMES[int(_ty[0]) % 9],
                                  "start_time": _hours_to_hhmm(_ty[1]) if len(_ty) > 1 else None,
                                  "end_time": _hours_to_hhmm(_ty[2]) if len(_ty) > 2 else None,
                                  "next_index": _ty[3] if len(_ty) > 3 else None}
        else:
            out["tamil_yogam"] = _ty
    except Exception as e:
        out["tamil_yogam"] = str(e)
    try:
        _ky = drik.karaka_yogam(jd, place)
        if isinstance(_ky, (list, tuple)) and _ky:
            out["karaka_yogam"] = {"index": _ky[0],
                                   "name": YOGA_NAMES[(int(_ky[0]) - 1) % 27],
                                   "start_time": _hours_to_hhmm(_ky[1]) if len(_ky) > 1 else None,
                                   "end_time": _hours_to_hhmm(_ky[2]) if len(_ky) > 2 else None,
                                   "fraction_left": _ky[3] if len(_ky) > 3 else None}
        else:
            out["karaka_yogam"] = _ky
    except Exception as e:
        out["karaka_yogam"] = str(e)


    try:
        with _quiet():
            _gd = drik.graha_drekkana(jd, place)
            _dv10 = drik.dhasavarga(jd, place)
        _keys = [(("Lagna" if k == "L" else _decode_planet_id(k))) for k, _ in _dv10]
        out["graha_drekkana"] = {k: {"drekkana_lord": _decode_planet_id(v)}
                                 for k, v in zip(_keys, _gd)}
    except Exception as e:
        out["graha_drekkana"] = str(e)

    try:
        with _quiet():
            _dec = drik.declination_of_planets(jd, place)
        out["declination_of_planets"] = {n: round(float(v), 4)
                                         for n, v in zip(["Sun", "Moon", "Mars", "Mercury",
                                                          "Jupiter", "Venus", "Saturn"], _dec)}
    except Exception as e:
        out["declination_of_planets"] = str(e)
    ext2("midday", getattr(drik, "midday", None), jd, place)
    ext2("midnight", getattr(drik, "midnight", None), jd, place)
    ext2("night_length_hours", getattr(drik, "night_length", None), jd, place)
    try:
        _md = drik.maandi_longitude(drik.Date(h.Date.year, h.Date.month, h.Date.day),
                                    _tob(h), place)
        out["maandi"] = ({"sign_index": int(_md[0]), "sign": RAASI_NAMES[int(_md[0]) % 12],
                          "degree_in_sign": round(float(_md[1]), 4)}
                         if isinstance(_md, (list, tuple)) and len(_md) >= 2 else _md)
    except Exception as e:
        out["maandi"] = str(e)

    def _dec_sankranti(res):
        try:
            (y, mo, d, hrs), raasi, direction = res
            return {"date": _date_str(int(y), int(mo), int(d), float(hrs)),
                    "sun_enters_sign_index": int(raasi) % 12,
                    "sun_enters_sign": RAASI_NAMES[int(raasi) % 12]}
        except Exception:
            return res
    try:
        with _quiet():
            out["next_sankranti"] = _dec_sankranti(drik.next_sankranti_date_from_jd(jd, place))
    except Exception as e:
        out["next_sankranti"] = str(e)
    try:
        with _quiet():
            out["previous_sankranti"] = _dec_sankranti(drik.previous_sankranti_date_from_jd(jd, place))
    except Exception as e:
        out["previous_sankranti"] = str(e)


    try:
        with _quiet():
            _nlm = drik.next_lunar_month(jd, place)
            _plm = drik.previous_lunar_month(jd, place)
        out["next_lunar_month_start"] = (_date_str(int(_nlm[0]), int(_nlm[1]), int(_nlm[2]), float(_nlm[3]))
                                         if isinstance(_nlm, (list, tuple)) and len(_nlm) >= 4 else _nlm)
        out["previous_lunar_month_start"] = (_date_str(int(_plm[0]), int(_plm[1]), int(_plm[2]), float(_plm[3]))
                                             if isinstance(_plm, (list, tuple)) and len(_plm) >= 4 else _plm)
    except Exception as e:
        out["next_lunar_month_start"] = str(e)

    try:
        dur = {}
        for lab, fn, kw in (("true_tropical_year", drik.true_tropical_year, {}),
                            ("true_sidereal_year", drik.true_sidereal_year, {}),
                            ("tithi_year", drik.tithi_year, {}),
                            ("savana_year", drik.savana_year, {}),
                            ("true_tithi_year", getattr(drik, "true_tithi_year", None), {}),
                            ("true_lunar_year", drik.true_lunar_year, {}),
                            ("dhasa_year_duration", getattr(drik, "dhasa_year_duration", None), {})):
            if not fn:
                continue
            try:
                with _quiet():
                    dur[lab] = fn(jd, place, **kw) if lab != "dhasa_year_duration" else fn()
            except Exception as e2:
                dur[lab] = str(e2)
        out["year_durations_days"] = dur
    except Exception as e:
        out["year_durations_days"] = str(e)


    def _dec_nava(res):
        dec = []
        try:
            for i, (lord, stars) in enumerate(res):
                dec.append({"thaara": THAARA_NAMES[i % 9],
                            "nakshatra_lord": _decode_planet_id(lord),
                            "nakshatras": [NAKSHATRAS[(int(s) - 1) % 27] for s in stars]})
        except Exception:
            return res
        return dec
    try:
        with _quiet():
            out["nava_thaara_from_lagna"] = _dec_nava(drik.nava_thaara(jd, place))
        with _quiet():
            out["nava_thaara_from_moon"] = _dec_nava(drik.nava_thaara(jd, place, 1))
    except Exception as e:
        out["nava_thaara_from_lagna"] = str(e)
    def _dec_special_thaara(res):


        try:
            _stars = env["utils"].get_nakshathra_list_with_abhijith()
            _std = {}
            if isinstance(_stars, (list, tuple)) and len(_stars) == 28:


                for i in range(28):
                    if i < 20:
                        _std[i] = NAKSHATRAS[i]
                    elif i == 20:
                        _std[i] = "Abhijit"
                    else:
                        _std[i] = NAKSHATRAS[i - 1]
            else:
                _std = None
            return [{"lord": _decode_planet_id(l),
                     "nakshatra": (_std.get(int(s), str(s)) if _std else int(s)),
                     "star_index_with_abhijit": int(s)}
                    for l, s in res]
        except Exception:
            return res
    try:
        with _quiet():
            out["special_thaara_from_moon"] = _dec_special_thaara(drik.special_thaara(jd, place, 1))
    except Exception as e:
        out["special_thaara_from_moon"] = str(e)


    try:
        with _quiet():
            out["special_thaara_from_lagna"] = _dec_special_thaara(drik.special_thaara(jd, place))
    except Exception as e:
        out["special_thaara_from_lagna"] = str(e)
    ext2("ascendant_speed_deg_per_day", getattr(drik, "ascendant_speed", None), jd, place)
    try:
        with _quiet():
            _ap = drik.ardra_pravesha_date(jd, place)
        out["ardra_pravesha_date"] = (_jd_to_ymd(_ap[0]) if isinstance(_ap, (list, tuple)) and _ap
                                      else _ap)
    except Exception as e:
        out["ardra_pravesha_date"] = str(e)


    def _dec_tithi_row(row):
        if not isinstance(row, (list, tuple)) or not row:
            return row
        try:
            nm, pk = _tithi_name(row[0])
            d = {"index": row[0], "name": nm, "paksha": pk}
            if len(row) > 2:
                d.update(_span_times(row[1], row[2]))
            if len(row) > 3:
                try:
                    ni = int(row[3]); nn, npk = _tithi_name(ni)
                    d["next_index"] = ni; d["next_name"] = nn; d["next_paksha"] = npk
                except Exception:
                    pass
            return d
        except Exception:
            return {"raw": list(row)}

    try:
        _st = out.get("special_tithis")
        if isinstance(_st, (list, tuple)) and _st and isinstance(_st[0], (list, tuple)):
            cycles = []
            for ci, cyc in enumerate(_st):
                rows = []
                for ti, row in enumerate(cyc or []):
                    lab = TITHI_HOUSE_LABELS[ti] if ti < 12 else ("tithi_index_%d" % (ti + 1))
                    rec = _dec_tithi_row(row)
                    if isinstance(rec, dict):
                        rec["house_theme"] = lab
                    rows.append(rec)
                cycles.append({"cycle": ci + 1, "tithis": rows})
            out["special_tithis_raw"] = _st
            out["special_tithis"] = {
                "cycles": cycles,
                "__note__": ("drik.special_tithis = 3 cycles x 12 tithi-indices "
                             "(Janma..Vyaya), with the original array retained as "
                             "special_tithis_raw alongside this decoded view.")}
    except Exception as e:
        out["special_tithis_decode_error"] = str(e)
    try:
        _kt = out.get("karaka_tithi")
        if isinstance(_kt, (list, tuple)) and _kt:
            out["karaka_tithi_raw"] = _kt
            rec = _dec_tithi_row(_kt)
            if isinstance(rec, dict):
                rec["__note__"] = ("tithi formed between Atmakaraka and Amatyakaraka "
                                   "(drik.karaka_tithi). Decoded from the raw [index, start, end, ...].")
            out["karaka_tithi"] = rec
    except Exception as e:
        out["karaka_tithi"] = {"__error__": str(e), "raw": out.get("karaka_tithi")}
    try:
        _cb = out.get("chandrabalam")
        if isinstance(_cb, (list, tuple)) and _cb and all(isinstance(x, (int, float)) for x in _cb):
            out["chandrabalam_raw"] = list(_cb)
            names = []
            for x in _cb:
                i = int(x)

                if 1 <= i <= 12:
                    names.append(RAASI_NAMES[i - 1])
                elif 0 <= i <= 11:
                    names.append(RAASI_NAMES[i])
            out["chandrabalam"] = {
                "favourable_rising_signs": names,
                "raw_indices": list(_cb),
                "__note__": ("MUHURTA helper: rising signs whose count from TODAY's Moon is in "
                             "{1,3,6,7,10}. Not the native's natal Chandra-bala.")}
    except Exception as e:
        out["chandrabalam_decode_error"] = str(e)
    try:
        _tb = out.get("thaaraabalam")
        if isinstance(_tb, (list, tuple)) and _tb and all(isinstance(x, (int, float)) for x in _tb):
            out["thaaraabalam_raw"] = list(_tb)
            names = []
            for x in _tb:
                i = int(x)
                if 1 <= i <= 27:
                    names.append(NAKSHATRAS[i - 1])
            out["thaaraabalam"] = {
                "favourable_birth_stars_today": names,
                "raw_indices": list(_tb),
                "__note__": ("MUHURTA helper: natal-stars (1..27) that have a good tara vs TODAY's "
                             "Moon star (Paramitra/Sampatha/Kshema/Sadhana/Mitra). Not natal tara-bala.")}
    except Exception as e:
        out["thaaraabalam_decode_error"] = str(e)
    try:
        _lm = out.get("lunar_month")
        if isinstance(_lm, (list, tuple)) and _lm:
            mi = int(_lm[0])

            if mi == 0:
                mi = 12
            out["lunar_month_raw"] = list(_lm)
            out["lunar_month"] = {
                "index": mi,
                "name": LUNAR_MONTH_NAMES[(mi - 1) % 12],
                "is_adhika_leap_month": bool(_lm[1]) if len(_lm) > 1 else None,
                "is_nija_month": bool(_lm[2]) if len(_lm) > 2 else None,
                "reckoning": "Amanta (new-moon to new-moon); 1=Chaitra"}
    except Exception as e:
        out["lunar_month_decode_error"] = str(e)
    try:
        _sv = out.get("samvatsara")
        if isinstance(_sv, (int, float)) and not isinstance(_sv, bool):
            i = int(_sv) % 60
            out["samvatsara"] = {"index": i, "name": SAMVATSARA_NAMES[i],
                                 "cycle": "60-year Shaka samvatsara (0=Prabhava)"}
    except Exception as e:
        out["samvatsara_decode_error"] = str(e)
    try:
        _vd = out.get("vedic_date")
        if isinstance(_vd, (list, tuple)) and len(_vd) >= 3:
            mi = int(_vd[0]) or 12
            ti = int(_vd[1])
            tn, tp = _tithi_name(ti)
            out["vedic_date_raw"] = list(_vd)
            out["vedic_date"] = {
                "lunar_month_index": mi,
                "lunar_month_name": LUNAR_MONTH_NAMES[(mi - 1) % 12],
                "tithi_index": ti, "tithi_name": tn, "tithi_paksha": tp,
                "samvatsara_index": int(_vd[2]) if len(_vd) > 2 else None,
                "samvatsara_name": (SAMVATSARA_NAMES[int(_vd[2]) % 60]
                                    if len(_vd) > 2 and isinstance(_vd[2], (int, float)) else None),
                "flags": list(_vd[3:]) if len(_vd) > 3 else []}
    except Exception as e:
        out["vedic_date_decode_error"] = str(e)
    try:
        _lmd = out.get("lunar_month_date")
        if isinstance(_lmd, (list, tuple)) and len(_lmd) >= 2:
            mi = int(_lmd[0]) or 12
            ti = int(_lmd[1])
            tn, tp = _tithi_name(ti)
            out["lunar_month_date_raw"] = list(_lmd)
            out["lunar_month_date"] = {
                "lunar_month_index": mi,
                "lunar_month_name": LUNAR_MONTH_NAMES[(mi - 1) % 12],
                "tithi_index": ti, "tithi_name": tn, "tithi_paksha": tp,
                "extra": list(_lmd[2:])}
    except Exception as e:
        out["lunar_month_date_decode_error"] = str(e)
    for _tf in ("tithi_inverse_lagrange", "tithi_planet_speed"):
        try:
            _tv = out.get(_tf)
            if isinstance(_tv, (list, tuple)) and _tv and not isinstance(_tv[0], dict):
                out[_tf + "_raw"] = list(_tv)
                out[_tf] = _dec_tithi_row(_tv)
        except Exception:
            pass


    try:
        _vw = drik.vedic_weekday(jd, place)
        out["vedic_weekday"] = {"index": int(_vw), "name": WEEKDAY_NAMES[int(_vw) % 7],
                                "convention": "sunrise-to-sunrise (same basis as vaara / weekday)"}
    except Exception as e:
        out["vedic_weekday"] = {"__error__": str(e)}
    try:
        _vt60 = drik.vedic_time_equal_day_night_ghati(jd, place)
        out["vedic_time_equal_day_night"] = {
            "ghati_60": ({"ghati": _vt60[0], "pala": _vt60[1], "vighati": _vt60[2]}
                         if isinstance(_vt60, (list, tuple)) and len(_vt60) >= 3 else _vt60),
            "note": ("Equal day+night ghatis (60 per sunrise-to-sunrise). Distinct from "
                     "vedic_time which uses true day/night length.")}
        try:
            _vt30 = drik.vedic_time_equal_day_night_ghati(jd, place, vedic_hours_per_day=30)
            out["vedic_time_equal_day_night"]["muhurta_30"] = (
                {"muhurta": _vt30[0], "pala": _vt30[1], "vighati": _vt30[2]}
                if isinstance(_vt30, (list, tuple)) and len(_vt30) >= 3 else _vt30)
        except TypeError:
            pass
    except Exception as e:
        out["vedic_time_equal_day_night"] = {"__error__": str(e)}
    try:
        if dstr is not None:
            out["days_in_tamil_month"] = int(drik.days_in_tamil_month(dstr, place))
    except Exception as e:
        out["days_in_tamil_month"] = {"__error__": str(e)}
    try:
        _spd = {}
        for _i, _nm in enumerate(PLANET_NAMES):
            with _quiet():
                _v = float(drik.daily_planet_speed(jd, place, _i))
            _spd[_nm] = {"deg_per_day": round(_v, 6),
                         "motion": ("retrograde" if _v < 0
                                    else ("stationary" if abs(_v) < 1e-4 else "direct"))}
        out["daily_planet_speed"] = {
            "by_planet": _spd,
            "__note__": ("drik.daily_planet_speed for all 9 grahas (deg/day, signed). "
                         "moon_speed_daily / daily_sun_speed remain the dedicated helpers; "
                         "this table is the general API. Negative = retrograde.")}
    except Exception as e:
        out["daily_planet_speed"] = {"__error__": str(e)}
    try:
        with _quiet():
            out["next_lunar_year"] = _decode_when(drik.next_lunar_year(jd, place))
            out["previous_lunar_year"] = _decode_when(drik.previous_lunar_year(jd, place))
        out["next_lunar_year_note"] = (
            "Next/previous lunar-year start (Amanta by default). Distinct from "
            "next_lunar_month_start.")
    except Exception as e:
        out["next_lunar_year"] = {"__error__": str(e)}
    try:
        with _quiet():
            out["next_solar_year"] = _decode_when(drik.next_solar_year(jd, place))
            out["previous_solar_year"] = _decode_when(drik.previous_solar_year(jd, place))
        out["next_solar_year_note"] = (
            "Library: next solar YEAR = next Mesha sankranti (Sun enters Aries), "
            "NOT the natal solar return. Tajaka annual_chart is the birthday return.")
    except Exception as e:
        out["next_solar_year"] = {"__error__": str(e)}
    try:
        with _quiet():
            out["next_solar_month"] = _decode_when(drik.next_solar_month(jd, place))
            out["previous_solar_month"] = _decode_when(drik.previous_solar_month(jd, place))
        out["next_solar_month_note"] = (
            "Next/previous solar-month boundary (Sun's sign entry). Related to "
            "next_sankranti but this is the library's dedicated solar-month API.")
    except Exception as e:
        out["next_solar_month"] = {"__error__": str(e)}
    try:
        # Guard: tithi may itself be an __error__ dict (polar birth dates) — the
        # "index" lookup must not raise, the field is simply unavailable then.
        _ti16 = None
        if isinstance(out.get("tithi"), dict) and isinstance(out["tithi"].get("index"), (int, float)):
            _ti16 = int(out["tithi"]["index"])
        if _ti16:
            _nt = _next_tithi_compat(drik, jd, place, _ti16)
            _dec_nt = _decode_when(_nt)
            if isinstance(_dec_nt, dict):
                _dec_nt["requested_tithi_index"] = _ti16
                _dec_nt["experimental"] = True
                _dec_nt["__note__"] = (
                    "drik.next_tithi is labelled TODO: UNDER EXPERIMENTATION upstream. "
                    "Returns the JD of the next occurrence of this tithi index. "
                    "Corroborate against tithi.next_start_time; do not treat as gospel.")
            out["next_same_tithi"] = _dec_nt
    except Exception as e:
        out["next_same_tithi"] = {"__error__": str(e), "experimental": True}


    try:
        with _quiet():
            _pp16 = env["charts"].rasi_chart(jd, place)
        def _dec_nava_0(res):
            dec = []
            try:
                for i, (lord, stars) in enumerate(res):
                    dec.append({"thaara": THAARA_NAMES[i % 9],
                                "nakshatra_lord": _decode_planet_id(lord),
                                "nakshatras": [NAKSHATRAS[int(s) % 27] for s in stars]})
            except Exception:
                return res
            return dec
        _nta = env["charts"].nava_thaara_for_all_planets(_pp16)
        _nta_d = {}
        for _k, _g in (_nta or {}).items():
            _nm = "Lagna" if _k in ("L", "Lagna") else _decode_planet_id(_k)
            _nta_d[_nm] = _dec_nava_0(_g)
        out["nava_thaara_for_all_planets"] = _nta_d
    except Exception as e:
        out["nava_thaara_for_all_planets"] = {"__error__": str(e)}
    try:
        with _quiet():
            _pp16b = env["charts"].rasi_chart(jd, place)
        _sta = env["charts"].special_thaara_for_all_planets(_pp16b)
        _sta_d = {}
        for _k, _pairs in (_sta or {}).items():
            _nm = "Lagna" if _k in ("L", "Lagna") else _decode_planet_id(_k)
            rows = []
            for _pair in _pairs or []:
                try:
                    _lord, _star = _pair[0], int(_pair[1])
                    rows.append({"lord": _decode_planet_id(_lord),
                                 "nakshatra": NAKSHATRAS[_star % 27],
                                 "star_index_0based": _star})
                except Exception:
                    rows.append(_pair)
            _sta_d[_nm] = rows
        out["special_thaara_for_all_planets"] = _sta_d
    except Exception as e:
        out["special_thaara_for_all_planets"] = {"__error__": str(e)}


    try:
        with _quiet():
            _pp16c = env["charts"].rasi_chart(jd, place)
        _npr = {}
        for _item in _pp16c or []:
            _pid = _item[0]
            if _pid == "L":
                continue
            try:
                _pid_i = int(_pid)
                _lon = float(_item[1][0]) * 30.0 + float(_item[1][1])
                _cur0 = int(_lon / (360.0 / 27.0)) % 27
                _next1 = (_cur0 + 1) % 27 + 1   
                with _quiet():
                    _r = drik.next_planet_nakshathra_pravesha_date(
                        _pid_i, _next1, jd, place)
                _dec = _decode_when(_r)
                if isinstance(_dec, dict):
                    _dec["planet"] = PLANET_NAMES[_pid_i] if 0 <= _pid_i <= 8 else _pid_i
                    _dec["current_nakshatra"] = NAKSHATRAS[_cur0]
                    _dec["target_nakshatra"] = NAKSHATRAS[(_next1 - 1) % 27]
                    _dec["target_index_1based"] = _next1
                    _jdn = _dec.get("jd")
                    if isinstance(_jdn, (int, float)) and _jdn < jd:
                        _dec["unreliable_past_date"] = True
                        _dec["__caution__"] = (
                            "Search returned a JD before birth — typical for retrograde "
                            "grahas. Do not quote as a future ingress.")
                _npr[PLANET_NAMES[_pid_i] if 0 <= _pid_i <= 8 else str(_pid)] = _dec
            except Exception as e:
                _npr[str(_pid)] = {"__error__": str(e)}
        out["next_planet_nakshatra_pravesha"] = {
            "by_planet": _npr,
            "__note__": ("drik.next_planet_nakshathra_pravesha_date: next time each graha "
                         "enters the nakshatra AFTER its natal one. Retrograde bodies often "
                         "yield a past JD (flagged unreliable_past_date).")}
    except Exception as e:
        out["next_planet_nakshatra_pravesha"] = {"__error__": str(e)}

    try:
        with _quiet():
            _tfj = drik.tamil_solar_month_and_date_from_jd(jd, place)
        if isinstance(_tfj, (list, tuple)) and len(_tfj) >= 2:
            out["tamil_solar_month_date_from_jd"] = {
                "month_index": int(_tfj[0]), "day": int(_tfj[1]),
                "source": "drik.tamil_solar_month_and_date_from_jd"}
        else:
            out["tamil_solar_month_date_from_jd"] = _tfj
    except Exception as e:
        out["tamil_solar_month_date_from_jd"] = {"__error__": str(e)}
    try:
        ppl = _planetary_longitude(env["charts"].rasi_chart(jd, place))
        with _quiet():
            _sr = drik.sree_lagna_from_moon_asc_longitudes(ppl["Moon"], ppl[LAGNA])
        _srd = _decode_special(_sr) if _sr is not None else None
        if isinstance(_srd, dict):
            _srd["source"] = ("drik.sree_lagna_from_moon_asc_longitudes — "
                              "corroborates special.sree_lagna")
        out["sree_lagna_from_moon_asc_longitudes"] = _srd
    except Exception as e:
        out["sree_lagna_from_moon_asc_longitudes"] = {"__error__": str(e)}
    try:
        with _quiet():
            _nte = env["charts"].nava_thaara_for_chart_element(jd, place, 9)
        dec = []
        for i, (lord, stars) in enumerate(_nte or []):
            dec.append({"thaara": THAARA_NAMES[i % 9],
                        "nakshatra_lord": _decode_planet_id(lord),
                        "nakshatras": [NAKSHATRAS[int(s) % 27] for s in stars]})
        out["nava_thaara_for_D9_chart"] = {
            "groups": dec,
            "__note__": "charts.nava_thaara_for_chart_element(factor=9) — 9-star cycle in the D9 frame."}
    except Exception as e:
        out["nava_thaara_for_D9_chart"] = {"__error__": str(e)}
    try:
        with _quiet():
            _ste = env["charts"].special_thaara_for_chart_element(jd, place, 9)
        rows = []
        for _pair in _ste or []:
            try:
                _lord, _star = _pair[0], int(_pair[1])
                rows.append({"lord": _decode_planet_id(_lord),
                             "nakshatra": NAKSHATRAS[_star % 27],
                             "star_index_0based": _star})
            except Exception:
                rows.append(_pair)
        out["special_thaara_for_D9_chart"] = {
            "stars": rows,
            "__note__": "charts.special_thaara_for_chart_element(factor=9)."}
    except Exception as e:
        out["special_thaara_for_D9_chart"] = {"__error__": str(e)}
    return out


def _motion_word(v):
    """drik.get_planet_speed_sign / const.ret_stat_symbols glyph -> plain word.

 VERIFIED in this build: ret_stat_symbols = {-1: '℞' (retrograde), 0: 'Ꞩ' (stationary),
 1: '' (direct)}; older docs/paths use 'R'/'S'/''. Map ALL of them so consumers never
 see raw glyphs."""
    s = str(v)
    if s in ("", "None"):
        return "direct"
    if s in ("℞", "R"):
        return "retrograde"
    if s in ("Ꞩ", "S"):
        return "stationary"
    return s


def _decode_planet_id(v):
    """A PyJHora planet index (Sun=0..Ketu=8) -> name; returns the original if not a valid id.

 Range-checked (no modulo): an out-of-range value is returned as-is rather than silently
 masked to a valid planet .
 """
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and int(v) == v and 0 <= int(v) <= 8:
        return PLANET_NAMES[int(v)]
    return v


def _decode_id_list(value):
    """Recursively replace planet indices (0..8) with names in a list/tuple.

 Range-checked: values outside 0..8 are left untouched (multi-digit ids such as sign
 indices or karana numbers are NOT misread as planet ids).
 """
    if isinstance(value, list):
        return [_decode_id_list(x) for x in value]
    if isinstance(value, tuple):
        return tuple(_decode_id_list(x) for x in value)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and int(value) == value and 0 <= int(value) <= 8:
        return PLANET_NAMES[int(value)]
    return value


def build_planet_flags(env, h, jd, place, planet_positions):
    """Retrograde, combustion, marana karaka, mrityu bhaga, pushkara (names decoded).

 Retrograde MUST come from `drik.planets_in_retrograde(jd, place)` — PyJHora moved this
 computation to the drik layer, and the chart-layer `charts.planets_in_retrograde` is
 STALE: on a chart with retrogrades it returns [] while drik returns the correct planets
 (verified: 2025-03-01 -> drik [7,8] Saturn+Rahu vs charts []). We use drik first, falling
 back to the chart API only for older PyJHora builds that lack the drik function.
 """
    drik = env["drik"]
    charts = env["charts"]
    out = {}
    try:
        with _quiet():
            _r = drik.planets_in_retrograde(jd, place)
        out["retrograde"] = _decode_id_list(_r)
    except Exception:
        try: out["retrograde"] = _decode_id_list(charts.planets_in_retrograde(planet_positions))
        except Exception as e2: out["retrograde"] = str(e2)
    try: _raw_lib_combust = _decode_id_list(charts.planets_in_combustion(planet_positions))
    except Exception as e: _raw_lib_combust = {"__error__": str(e)}
    out["library_combust"] = _raw_lib_combust
    out["combustion_rule"] = _DEFAULT_COMBUSTION_RULE
    out["combustion_rule_refs"] = ["BPHS1:L000553", "PHALA:L000230"]

    try:
        _ppl11 = _planetary_longitude(planet_positions)
        _sun11 = _ppl11.get("Sun")
        _ret11 = {str(x) for x in out["retrograde"]} \
            if isinstance(out.get("retrograde"), (list, tuple)) else set()
        _lib11 = {str(x) for x in _raw_lib_combust} \
            if isinstance(_raw_lib_combust, (list, tuple)) else None
        _cd11 = {}
        _auth_combust = []
        _mismatches = []
        for _pn11 in PLANET_ORDER:
            _l11 = _ppl11.get(_pn11)
            _lib_flag = (_pn11 in _lib11) if _lib11 is not None else None
            _ev11 = _evaluate_combustion(
                _pn11, _l11, _sun11, _pn11 in _ret11, library_is_combust=_lib_flag
            )
            _cd11[_pn11] = _ev11
            if _ev11.get("is_combust") is True:
                _auth_combust.append(_pn11)
            if _ev11.get("library_vs_standard_mismatch"):
                _mismatches.append(_pn11)
        out["combust"] = _auth_combust
        out["combustion_mismatches"] = _mismatches
        _cd11["__note__"] = (
            "Authoritative classical combustion orbs verified against BPHS Ch. 7 vv. 28-30 "
            "(BPHS1:L000553) and Phaladeepika Ch. 2 v. 36 (PHALA:L000230): Moon 12°, Mars 17°, "
            "Mercury 14° (retrograde 12°), Jupiter 11°, Venus 10° (retrograde 8°), Saturn 15° "
            "from the Sun (minimal ecliptic arc). core.planets[].is_combust, planet_flags.combust, "
            "and combustion_detail[planet].is_combust all return this authoritative result. "
            "The alternate upstream charts.planets_in_combustion result is preserved separately in "
            "library_combust and library_is_combust (audit-only; flagged in combustion_mismatches).")
        out["combustion_detail"] = _cd11
    except Exception as e:
        out["combust"] = {"__error__": str(e)}
        out["combustion_detail"] = {"__error__": str(e)}
    out["retrograde_source_api"] = "drik.planets_in_retrograde(jd, place)"
    try:
        with _quiet():

            mks = charts.get_planets_in_marana_karaka_sthana(planet_positions)
        out["marana_karaka_sthana"] = [
            {"planet": _decode_planet_id(p), "house": hh} for p, hh in mks
        ] if isinstance(mks, (list, tuple)) else mks
    except Exception as e: out["marana_karaka_sthana"] = str(e)
    try:
        with _quiet():
            mb = charts.planets_in_mrityu_bhaga(h.Date, h.birth_time, h.Place, planet_positions)


        out["mrityu_bhaga"] = [_decode_mrityu_bhaga_row(r) for r in mb] \
            if isinstance(mb, (list, tuple)) else _decode_id_list(mb)
    except Exception as e: out["mrityu_bhaga"] = str(e)
    try:

        pk = charts.planets_in_pushkara_navamsa_bhaga(planet_positions)
        if isinstance(pk, (list, tuple)):
            out["pushkara_navamsa"] = [_decode_id_list(group) for group in pk]
        else:
            out["pushkara_navamsa"] = pk
    except Exception as e: out["pushkara_navamsa"] = str(e)


    _YUDH = {0: "Bhed-yuti (identical longitude+latitude; one planet covers the other)",
             1: "Ullekh-yuti (equal longitudes; latitudes 15-20' apart, same direction)",
             2: "Apsavya-yuti (equal longitudes; latitudes within 1 degree)",
             3: "Anshumard-yuti (equal longitudes; latitude difference < 2 degrees)"}
    try:
        with _quiet():
            gy = drik.planets_in_graha_yudh(jd, place)
        out["graha_yudh"] = [
            {"planets": [_decode_planet_id(p1), _decode_planet_id(p2)],
             "category_index": int(c), "category": _YUDH.get(int(c), str(c))}
            for p1, p2, c in gy
        ] if isinstance(gy, (list, tuple)) else gy
        out["graha_yudh_note"] = ("Empty list = no planetary war at birth. A graha-yudh "
                                  "pair mutually afflicts both planets' significations.")
    except Exception as e:
        out["graha_yudh"] = str(e)


    try:
        speed_sign = {}
        for p in PLANET_ORDER:
            pid = _planet_id(p)
            try:
                with _quiet():
                    v = drik.get_planet_speed_sign(jd, place, pid)
                speed_sign[p] = _motion_word(v)
            except Exception:
                speed_sign[p] = "__error__"
        out["speed_sign_at_birth"] = speed_sign
    except Exception as e:
        out["speed_sign_at_birth"] = str(e)


    try:
        ppl = _planetary_longitude(planet_positions)
        BAALADI_ODD = ["Bala", "Kumara", "Yuva", "Vriddha", "Mrita"]
        BAALADI_EVEN = ["Mrita", "Vriddha", "Yuva", "Kumara", "Bala"]
        BAALADI_RESULTS = {"Bala": 25.0, "Kumara": 50.0, "Yuva": 100.0,
                           "Vriddha": 12.5, "Mrita": 0.0}
        house = env["house"]; utils = env["utils"]
        crm = None
        try:
            h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
            crm = house._get_compound_relationships_of_planets(h2p)
            if not (isinstance(crm, (list, tuple)) and crm and
                    isinstance(crm[0], (list, tuple))):
                crm = None
        except Exception:
            crm = None
        av = {}
        for pname in PLANET_ORDER:
            lon = ppl[pname]
            sg = _sign_of_long(lon); dg = _deg_in_sign(lon)
            odd_sign = (sg % 2 == 0)          
            seg = min(4, max(0, int(dg // 6.0)))
            state = (BAALADI_ODD if odd_sign else BAALADI_EVEN)[seg]
            dig = _dignity(pname, sg)
            if dig in ("Exalted", "Own_sign"):
                jag, jag_why = "Jagrita", dig
            elif dig == "Debilitated":
                jag, jag_why = "Sushupti", dig
            else:
                jag, jag_why = "Swapna", "In_other_sign (default)"
                if crm is not None:
                    try:
                        pid = _planet_id(pname)
                        lid = _planet_id(SIGN_LORDS[sg])
                        code = int(crm[pid][lid])
                        if code <= 1:      
                            jag, jag_why = "Sushupti", "enemy of sign lord (compound %d)" % code
                        else:
                            jag_why = "friend/neutral of sign lord (compound %d)" % code
                    except Exception:
                        pass
            av[pname] = {
                "baaladi_avastha": state,
                "baaladi_result_percent_conventional": BAALADI_RESULTS[state],
                "sign_parity": "odd" if odd_sign else "even",
                "jagradadi_avastha": jag,
                "jagradadi_basis": jag_why,
            }
        av["__note__"] = (
            "Baaladi: 6-degree bands; odd signs Bala(0-6)→Mrita(24-30), even signs "
            "reversed; result percents are the conventional BPHS-lineage strengths "
            "(Bala 25%, Kumara 50%, Yuva 100%, Vriddha 12.5%, Mrita 0% — some texts "
            "give Vriddha 25%). Jagradadi: Jagrita=own/exalted, Sushupti=debilitated or "
            "enemy-of-sign-lord (compound relationship), else Swapna. Rahu/Ketu use the "
            "odd-sign rule.")
        out["avasthas"] = av
    except Exception as e:
        out["avasthas"] = {"__error__": str(e)}


    try:
        _pplg = _planetary_longitude(planet_positions)
        _WATER11 = (3, 7, 11)                       
        _FIRE11 = (0, 4, 8)                         
        _GEND = 26.0 + 40.0 / 60.0                  
        _FEND = 3.0 + 20.0 / 60.0                   

        def _gandanta_of(lon):
            sg = _sign_of_long(lon); dg = _deg_in_sign(lon)
            if sg in _WATER11 and dg >= _GEND:
                return {"in_gandanta": True,
                        "zone": "water-sign end (26d40m-30d00m of %s)" % RAASI_NAMES[sg],
                        "junction": "%s->%s" % (RAASI_NAMES[sg], RAASI_NAMES[(sg + 1) % 12]),
                        "degrees_to_exact_junction": round(30.0 - dg, 4)}
            if sg in _FIRE11 and dg < _FEND:
                return {"in_gandanta": True,
                        "zone": "fire-sign start (0d00m-3d20m of %s)" % RAASI_NAMES[sg],
                        "junction": "%s->%s" % (RAASI_NAMES[(sg - 1) % 12], RAASI_NAMES[sg]),
                        "degrees_to_exact_junction": round(dg, 4)}
            return {"in_gandanta": False}

        _g11 = {"Lagna": _gandanta_of(_pplg[LAGNA])}
        for _pn11 in PLANET_ORDER:
            _g11[_pn11] = _gandanta_of(_pplg[_pn11])
        _g11["__note__"] = (
            "gandanta = the 'knot' at water->fire sign "
            "junctions — last 3d20m of Cancer/Scorpio/Pisces + first 3d20m of "
            "Aries/Leo/Sagittarius (exactly one pada; nakshatra gandanta — Revati, "
            "Ashlesha, Jyeshtha pada 4 — coincides with the water-side zone). Bodies "
            "here are read as intense, unstable, karmically pressurized until the "
            "exact junction is crossed (degrees_to_exact_junction measures the "
            "distance to that point). Deterministic degree arithmetic — no library "
            "API. Nakshatra/tithi gandanta (solar-lunar junction TIMINGS) are not "
            "computed; this is degree gandanta only.")
        out["gandanta"] = _g11
    except Exception as e:
        out["gandanta"] = {"__error__": str(e)}
    return out


def build_house_variables(env, h, jd, place, planet_positions):
    house = env["house"]
    utils = env["utils"]
    ppl = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(ppl[LAGNA])
    out = {}
    def s(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}
    def dlist(v):

        if isinstance(v, (list, tuple)) and all(isinstance(x, int) for x in v):
            return [_planet_name(x) for x in v]
        return v

    q = dlist(s(house.lords_of_quadrants_from_planet_positions, planet_positions, asc_sign))
    q = q if isinstance(q, list) else []
    t = dlist(s(house.lords_of_trines_from_planet_positions, planet_positions, asc_sign))
    t = t if isinstance(t, list) else []
    out["quadrant_lords"] = q
    out["trine_lords"] = t


    try:
        _c = env["const"]
        _str_fn = house.stronger_planet_from_planet_positions
        def _co(pid1, pid2, names):
            with _quiet():
                w = _str_fn(planet_positions, planet1=pid1, planet2=pid2)
            wn = _planet_name(w) if isinstance(w, int) else str(w)
            return {"co_lords": list(names), "stronger_co_lord": wn,
                    "rules_sign_for_jaimini_purposes": wn}
        out["dual_sign_rulers"] = {
            "scorpio": _co(_c.MARS_ID, _c.KETU_ID, ["Mars", "Ketu"]),
            "aquarius": _co(_c.SATURN_ID, _c.RAHU_ID, ["Saturn", "Rahu"]),
            "__note__": ("Jaimini dual-signature resolution via "
                         "house.stronger_planet_from_planet_positions (library rule "
                         "chain; check_during_dhasa=False). Parashari sign lordship is "
                         "unaffected: Scorpio=Mars, Aquarius=Saturn everywhere else in "
                         "this document (core.houses[].sign_lord etc.)."),
        }
    except Exception as e:
        out["dual_sign_rulers"] = {"__error__": str(e)}
    try:
        with _quiet():
            out["marakas"] = dlist(house.marakas_from_planet_positions(planet_positions))
    except Exception as e:
        out["marakas"] = str(e)

    out["yogakaraka"] = [p for p in PLANET_ORDER if p in q and p in t]
    out["baadhakas_of_lagna_sign"] = s(house.baadhakas_of_raasi, asc_sign)

    try:
        h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
        out["argala"] = s(house.get_argala, h2p)
    except Exception as e:
        out["argala"] = str(e)

    try:
        with _quiet():
            _w = house.stronger_planet_from_list_of_planets(planet_positions, list(range(7)))
        out["strongest_among_sun_to_saturn"] = {
            "planet": _decode_planet_id(_w),
            "source": "house.stronger_planet_from_list_of_planets([Sun..Saturn])"}
    except Exception as e:
        out["strongest_among_sun_to_saturn"] = {"__error__": str(e)}
    try:
        _kendra = [(asc_sign + k) % 12 for k in (0, 3, 6, 9)]
        with _quiet():
            _wr = house.stronger_raasi_from_list_of_raasis(planet_positions, _kendra)
        out["strongest_kendra_sign"] = {
            "sign_index": int(_wr) % 12,
            "sign": RAASI_NAMES[int(_wr) % 12],
            "kendra_signs": [RAASI_NAMES[i] for i in _kendra],
            "source": "house.stronger_raasi_from_list_of_raasis(lagna kendras)"}
    except Exception as e:
        out["strongest_kendra_sign"] = {"__error__": str(e)}


    try:
        _strength21 = env.get("strength")
        _hg = {
            "quadrants_kendras": house.quadrants()[asc_sign],
            "trikonas_trines": house.trikonas()[asc_sign],
            "upachayas": house.upachayas()[asc_sign],
            "dushthanas": house.dushthanas()[asc_sign],
            "chathusras_4_8": house.chathusras()[asc_sign],
            "panaparas_succedent_houses": s(_strength21.panapharas, asc_sign + 1) if _strength21 else None,
            "apoklimas_cadent_houses": s(_strength21.apoklimas, asc_sign + 1) if _strength21 else None,
            "lagna_sign": RAASI_NAMES[asc_sign],
            "numbering": "1-based from Lagna; source house.quadrants()/trikonas()/"
                         "upachayas()/dushthanas()/chathusras() + strength.panapharas()"
                         "/apoklimas()",
        }
        _h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
        _hg["marakas_death_inflicting"] = s(house.marakas, _h2p)
        _hg["lords_of_quadrants"] = s(house.lords_of_quadrants, _h2p, asc_sign + 1)
        _hg["lords_of_trines"] = s(house.lords_of_trines, _h2p, asc_sign + 1)


        _member = {}
        _ppl21 = _planetary_longitude(planet_positions)
        _group_sets = {
            "in_quadrants": set(_hg["quadrants_kendras"]),
            "in_trines": set(_hg["trikonas_trines"]),
            "in_upachayas": set(_hg["upachayas"]),
            "in_dushthanas": set(_hg["dushthanas"]),
            "in_chathusras_4_8": set(_hg["chathusras_4_8"]),
        }
        _pp_row = _hg.get("panaparas_succedent_houses")
        if isinstance(_pp_row, (list, tuple)) and _pp_row:
            _group_sets["in_panapharas"] = set(_pp_row)
        _ak_row = _hg.get("apoklimas_cadent_houses")
        if isinstance(_ak_row, (list, tuple)) and _ak_row:
            _group_sets["in_apoklimas"] = set(_ak_row)
        for _pn in PLANET_ORDER:
            try:
                if _pn not in _ppl21:
                    continue
                _sg_abs = _sign_of_long(_ppl21[_pn]) + 1   
                _row = {"planet": _pn, "house_from_lagna_1based": ((_sg_abs - 1 - asc_sign) % 12) + 1}
                for _gname, _gset in _group_sets.items():
                    _row[_gname] = _sg_abs in _gset
                _member[_pn] = _row
            except Exception as _e:
                _member[_pn] = {"__error__": str(_e)}
        _hg["planet_membership"] = _member
        _hg["__note__"] = (
            "marakas = the death-inflicting lords/houses per classical "
            "longevity doctrine (house.marakas); lords_of_quadrants/trines = the "
            "yogakaraka candidates (a planet lording both a kendra and a trikona "
            "from this lagna). planet_membership answers 'which classical set is "
            "each graha in' in one lookup — the reading layer's first stop for "
            "house-strength judgement.")
        out["house_groups"] = _hg
    except Exception as e:
        out["house_groups"] = {"__error__": str(e)}
    return out


def _strip_html(txt):
    import re
    if not isinstance(txt, str):
        return txt
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"&nbsp;", " ", txt)
    txt = re.sub(r"&amp;", "&", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _dosha_is_present(text):
    """PyJHora writes \"There is no X\" when absent. Beyond that, treat as present."""
    t = str(text).lower()
    if "there is no" in t or "there isn't" in t or "is no dosha" in t \
            or "there is no dosha" in t or "not present" in t or "none" in t:
        return False

    return True


def _dosha_summary(text, maxlen=180):
    """Trim verbose dosha explanation to a concise summary."""
    t = _strip_html(text)
    if len(t) <= maxlen:
        return t
    return t[:maxlen].rsplit(" ", 1)[0] + "…"


def build_doshas(env, h, jd, place, planet_positions):
    dosha = env["dosha"]
    out = {}
    def s(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}
    try:
        dd = dosha.get_dosha_details(jd, place)
    except Exception as e:
        out["dosha_details"] = str(e)
        dd = None
    if isinstance(dd, dict):
        clean = {}
        for k, v in dd.items():
            txt = _strip_html(v)
            present = _dosha_is_present(txt)
            clean[k] = {"present": present,
                        "summary": _dosha_summary(txt) if present else None}

        out["doshas_present"] = [k for k, info in clean.items() if info["present"]]
        out["doshas_checked"] = {k: (info["present"], info["summary"]) for k, info in clean.items()}

        out["details"] = {k: info["summary"] for k, info in clean.items() if info["present"]}
    else:
        out["dosha_details"] = dd
    out["guru_chandala"] = s(dosha.guru_chandala_dosha, planet_positions)
    out["ghata"] = s(dosha.ghata, planet_positions)


    try:
        hpl = env["utils"].get_house_planet_list_from_planet_positions(planet_positions)
    except Exception:
        hpl = None
    try:
        _m_exc = dosha.manglik(planet_positions, apply_exceptions=True)
        _m_raw = dosha.manglik(planet_positions, apply_exceptions=False)
        out["manglik"] = {
            "present": bool(_m_exc[0]) if isinstance(_m_exc, (list, tuple)) else _m_exc,
            "present_before_exceptions": bool(_m_raw[0]) if isinstance(_m_raw, (list, tuple)) else _m_raw,
            "exceptions_applied": (bool(_m_exc[1]) if isinstance(_m_exc, (list, tuple))
                                   and len(_m_exc) > 1 else None),
            "exception_indices": (list(_m_exc[2]) if isinstance(_m_exc, (list, tuple))
                                  and len(_m_exc) > 2 else None),
            "note": ("reference = lagna, 2nd house included (South-Indian convention); "
                     "library-exact semantics (correction): 'present' is the "
                     "house-rule verdict from the apply_exceptions=True call — the "
                     "library REPORTS BV Raman cancellations ALONGSIDE the verdict "
                     "('exceptions_applied'/'exception_indices') WITHOUT flipping the "
                     "boolean; 'present_before_exceptions' is the raw-call verdict "
                     "(identical by library design). see "
                     "manglik_multi_reference for the Moon/Venus frames.")}
    except Exception as e:
        out["manglik"] = {"__error__": str(e)}


    try:
        _u13m = env["utils"]
        _p2h13 = _u13m.get_planet_to_house_dict_from_chart(
            _u13m.get_house_planet_list_from_planet_positions(planet_positions))
        _mars_h13 = _p2h13.get(2)
        _rel13 = env["house"].get_relative_house_of_planet
        _mref13 = {}
        for _key13, _ref13, _refname13 in (("from_lagna", "L", "Lagna"),
                                           ("from_moon", 1, "Moon"),
                                           ("from_venus", 5, "Venus")):
            with _quiet():
                _exc13 = dosha.manglik(planet_positions,
                                       manglik_reference_planet=_ref13,
                                       apply_exceptions=True)
                _raw13 = dosha.manglik(planet_positions,
                                       manglik_reference_planet=_ref13,
                                       apply_exceptions=False)
                _lag13 = dosha.manglik(planet_positions,
                                       manglik_reference_planet=_ref13,
                                       include_lagna_house=True,
                                       apply_exceptions=False)
            _refh13 = _p2h13.get(_ref13)
            _mref13[_key13] = {
                "reference": _refname13,
                "mars_house_from_reference": (_rel13(_refh13, _mars_h13)
                                              if _mars_h13 is not None and
                                              _refh13 is not None else None),
                "present": (bool(_exc13[0]) if isinstance(_exc13, (list, tuple))
                            else _exc13),
                "present_before_exceptions": (bool(_raw13[0])
                                              if isinstance(_raw13, (list, tuple))
                                              else _raw13),
                "exceptions_applied": (bool(_exc13[1])
                                       if isinstance(_exc13, (list, tuple)) and
                                       len(_exc13) > 1 else None),
                "exception_indices": (list(_exc13[2])
                                      if isinstance(_exc13, (list, tuple)) and
                                      len(_exc13) > 2 else None),
                "present_with_lagna_house_raw": (
                    bool(_lag13[0]) if isinstance(_lag13, (list, tuple))
                    else _lag13),
            }
        _mref13["__note__"] = (
            "Kuja/Manglik dosha evaluated from ALL THREE "
            "classical reference frames using the LIBRARY's own "
            "manglik_reference_planet parameter ('L' lagna / 1 Moon / 5 Venus) — "
            "no reimplementation. Library-exact semantics: 'present' is the "
            "house-rule verdict (the library's apply_exceptions REPORTS BV Raman "
            "cancellations alongside the verdict via 'exceptions_applied'/"
            "'exception_indices' WITHOUT flipping the boolean); "
            "'present_before_exceptions' is the raw-call verdict. House set: library "
            "default [2, 4, 7, 8, 12] (South-Indian 2nd-house inclusion; the 1st "
            "house excluded per the library's Sanjay Rath citation — 'lagna house "
            "not in ancient text'); an additional (1,2,4,7,8,12) union is exposed "
            "as present_with_lagna_house_raw. READERS: after lagna, the "
            "Moon-reference is the most widely used classical check; a dosha "
            "present from one frame but absent in another is a PARTIAL dosha — "
            "report the verdict per frame TOGETHER with its active BV Raman "
            "exception indices (where exceptions are active, many texts treat the "
            "dosha as cancelled or weakened — an interpretation call, disclosed "
            "not automated), and cross-check the partner via "
            "match.manglik_compatibility (lagna frame, identical library calls).")
        out["manglik_multi_reference"] = _mref13
    except Exception as e:
        out["manglik_multi_reference"] = {"__error__": str(e)}
    try:
        out["kala_sarpa"] = (bool(dosha.kala_sarpa(hpl)) if hpl is not None
                             else {"__error__": "house list unavailable"})
    except Exception as e:
        out["kala_sarpa"] = {"__error__": str(e)}
    try:
        _pd = dosha.pitru_dosha(planet_positions)
        out["pitru_dosha"] = {
            "present": bool(_pd[0]) if isinstance(_pd, (list, tuple)) else _pd,
            "planets": ([_decode_planet_id(x) for x in _pd[1]]
                        if isinstance(_pd, (list, tuple)) and len(_pd) > 1
                        and isinstance(_pd[1], (list, tuple)) else None)}
    except Exception as e:
        out["pitru_dosha"] = {"__error__": str(e)}
    for _nm, _fn in (("shrapit", dosha.shrapit), ("kalathra", dosha.kalathra)):
        try:
            out[_nm] = bool(_fn(planet_positions))
        except Exception as e:
            out[_nm] = {"__error__": str(e)}
    try:
        _ms = env["drik"].nakshatra(jd, place)[0]
        out["ganda_moola"] = {"present": bool(dosha.ganda_moola(_ms)),
                              "moon_nakshatra_index": int(_ms)}
    except Exception as e:
        out["ganda_moola"] = {"__error__": str(e)}
    return out


def build_vargas(env, h, jd, place, planet_positions, factors, label_varga_factors=False):
    charts = env["charts"]
    out = {}
    for factor in factors:
        key = f"D{factor}"
        try:
            chart = charts.divisional_chart(jd, place, divisional_chart_factor=factor)
            ppl = _planetary_longitude(chart)
            asc_sign = _sign_of_long(ppl[LAGNA])
            table = {}
            for pid_name in PLANET_ORDER:
                lon = ppl[pid_name]
                table[pid_name] = {"sign": RAASI_NAMES[_sign_of_long(lon)],
                                   "degree": round(_deg_in_sign(lon), 3),
                                   "house": _house_number(asc_sign, _sign_of_long(lon))}
            row = {"lagna_sign": RAASI_NAMES[asc_sign], "planets": table}


            row["lagna"] = {"sign": RAASI_NAMES[asc_sign],
                            "sign_index": asc_sign,
                            "degree": round(_deg_in_sign(ppl[LAGNA]), 3),
                            "longitude": round(ppl[LAGNA], 3)}
            row["nodes"] = {"Rahu": table["Rahu"], "Ketu": table["Ketu"]}
            row["bodies"] = ("Lagna + 9 grahas (Sun..Saturn, Rahu, Ketu). PyJHora's "
                             "divisional_chart exposes THIS exact set; at varga level it does "
                             "not compute house cusps or any further non-planet point.")


            if int(factor) == 60:
                try:
                    _u60 = env["utils"]; _c60 = env["const"]
                    _deities = {}
                    for _entry in planet_positions:
                        _lab = _entry[0]; _pos = _entry[1]
                        _nm = "Lagna" if _lab == "L" else _planet_name(_lab)
                        if _nm != "Lagna" and _nm not in PLANET_ORDER:
                            continue
                        _sg = int(_pos[0]) % 12; _dg = float(_pos[1])
                        _deities[_nm] = _resolve_d60_deity(_dg, _sg, _c60)
                    row["shashtiamsa_deities"] = _deities
                    row["shashtiamsa_deities_note"] = (
                        "Computed by the wrapper from D1 sign + degree-in-sign via "
                        "utils.get_amsa_ruler_from_planet_longitude (library resolver; "
                        "names const.amsa_rulers[60]; nature lists "
                        "const.shashti_amsa_rulers_kroora (23 cruel) / _soumya (37 gentle)). "
                        "PARITY DISCLOSURE: the library reverses the deity count for 0-based "
                        "EVEN sign indices (Aries, Gemini, Leo, Libra, Sagittarius, "
                        "Aquarius) and counts forward for the rest — some classical texts "
                        "state the opposite parity (odd signs forward). We mirror the "
                        "library so these deities agree with PyJHora's own shashtiamsa-based "
                        "yoga predicates; cross-check against your lineage if the parity "
                        "convention matters for interpretation.")
                except Exception as e:
                    row["shashtiamsa_deities"] = {"__error__": str(e)}
            if label_varga_factors:


                row["factor_source"] = ("standard" if int(factor) in _STANDARD_VARGAS
                                        else "extended_custom_fallback")


            if int(factor) not in _STANDARD_VARGAS:
                row["method_status"] = {
                    "implementation": "PyJHora custom_divisional_chart (generic equal-division algorithm)",
                    "classical_scheme_implemented": False,
                    "supported_as_standard_in_pyjhora": False,
                    "maturity": "experimental — do NOT quote as a classical varga; corroborate with standard divisionals",
                }
                try:


                    _d1 = _planetary_longitude(planet_positions)
                    differs = abs(ppl[LAGNA] - _d1[LAGNA]) > 1e-6
                    row["custom_divisional_check"] = {
                        "d1_lagna_longitude": round(_d1[LAGNA], 3),
                        "this_lagna_longitude": round(ppl[LAGNA], 3),
                        "differs_from_d1_lagna": bool(differs),
                        "path": "charts.divisional_chart -> custom_divisional_chart "
                                "(factor in 1..MAX_DHASAVARGA_FACTOR, not in standard "
                                "divisional_chart_functions)",
                        "meaning": ("proves only that the custom path resolved and produced a "
                                    "chart distinct from D1 — NOT that it matches any classical "
                                    "D%s scheme" % factor),
                    }
                except Exception as e:
                    row["custom_divisional_check"] = {"__error__": str(e)}
            out[key] = row
        except Exception as e:
            out[key] = {"__error__": str(e)}
    return out


CHARA_KARAKA_ROLES_8 = ["Atmakaraka", "Amatyakaraka", "Bhratrikaraka", "Matrikaraka",
                        "Pitrikaraka", "Putrakaraka", "Gnatikaraka", "Darakaraka"]
CHARA_KARAKA_ROLES_7 = ["Atmakaraka", "Amatyakaraka", "Bhratrikaraka", "Matrikaraka",
                        "Putrakaraka", "Gnatikaraka", "Darakaraka"]
CHARA_KARAKA_ROLES = CHARA_KARAKA_ROLES_8  


def _planet_name(index):
    try:
        return PLANET_NAMES[int(index)]
    except Exception:
        return str(index)


def _planet_id(name):
    """Planet name -> PyJHora planet id (0=Sun..8=Ketu); None if not a known graha."""
    try:
        return PLANET_NAMES.index(name)
    except Exception:
        return None


def _decode_mrityu_bhaga_row(row):
    """Decode a mrityu-bhaga row `(planet_or_L, rasi_index, diff_lon)`.

 element 0 is a planet id (0..8) or 'L' (lagna); element 1 is a SIGN index (0..11),
 element 2 is the longitude difference. Only the planet and sign are decoded to names.
 """
    try:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            return row
        pid, rasi = row[0], row[1]
        planet = "Lagna" if pid == "L" else _decode_planet_id(pid)
        sign = RAASI_NAMES[rasi % 12] if isinstance(rasi, (int, float)) and not isinstance(rasi, bool) else rasi
        out = {"planet": planet, "sign": sign}
        if len(row) > 2:
            out["diff_from_mrityu_longitude"] = round(float(row[2]), 4)
        return out
    except Exception:
        return row


def _decode_planet_id_list(ids):
    """Decode a list/tuple of planet ids (0=Sun..8=Ketu) into name strings (range-checked)."""
    if not isinstance(ids, (list, tuple)):
        return ids
    out = []
    for x in ids:
        try:
            n = int(x)
            out.append(PLANET_NAMES[n] if 0 <= n <= 8 else x)
        except Exception:
            out.append(x)
    return out


def _jd_to_ymd(jd):
    """Julian day -> (y, m, d) tuple using PyJHora's own gregorian converter."""
    try:
        from jhora import utils as _u
        y, m, d, _h = _u.jd_to_gregorian(jd)
        return (int(y), int(m), int(d))
    except Exception:

        import datetime as _dt
        base = _dt.datetime(1970, 1, 1) + _dt.timedelta(days=float(jd) - 2440587.5)
        return (base.year, base.month, base.day)


def _decode_when(res):
    """decode drik next/previous calendar returns.

 Shapes seen in this build:
 * (drik.Date(y,m,d), fractional_hours) — lunar year/month
 * (julian_day, aux) — solar year/month
 * bare julian_day — next_tithi (experimental)
 """
    if isinstance(res, dict) and "__error__" in res:
        return res
    if isinstance(res, (list, tuple)) and res:
        a = res[0]
        extra = res[1] if len(res) > 1 else None
        if hasattr(a, "year") and hasattr(a, "month") and hasattr(a, "day"):
            hrs = (float(extra) if isinstance(extra, (int, float))
                   and not isinstance(extra, bool) else 0.0)
            return {"date": _date_str(int(a.year), int(a.month), int(a.day), hrs),
                    "hours_raw": round(hrs, 6)}
        if isinstance(a, (int, float)) and not isinstance(a, bool) and float(a) > 2000000:
            try:
                from jhora import utils as _u
                y, m, d, fh = _u.jd_to_gregorian(float(a))
            except Exception:
                y, m, d = _jd_to_ymd(float(a)); fh = 0.0
            out = {"date": _date_str(int(y), int(m), int(d), float(fh)),
                   "jd": float(a)}
            if isinstance(extra, (int, float)) and not isinstance(extra, bool):
                out["aux"] = extra
            return out
    if isinstance(res, (int, float)) and not isinstance(res, bool) and float(res) > 2000000:
        try:
            from jhora import utils as _u
            y, m, d, fh = _u.jd_to_gregorian(float(res))
        except Exception:
            y, m, d = _jd_to_ymd(float(res)); fh = 0.0
        return {"date": _date_str(int(y), int(m), int(d), float(fh)),
                "jd": float(res)}
    return res


def _decode_sign_deg_rows(rows, name_map=None):
    """[[abbr, [sign_index, deg_in_sign]], ...] -> {name: {sign, degree, longitude}}."""
    out = {}
    for item in rows or []:
        try:
            key, pair = item[0], item[1]
            sgn, deg = int(pair[0]) % 12, float(pair[1])
            nm = (name_map or {}).get(str(key), str(key))
            out[nm] = {"abbr": str(key),
                       "sign_index": sgn, "sign": RAASI_NAMES[sgn],
                       "degree_in_sign": round(deg, 4),
                       "longitude": round(sgn * 30.0 + deg, 4)}
        except Exception:
            out[str(item)] = item
    return out


def _decode_kp_details(lon):
    """utils.get_KP_details_from_planet_longitude -> KP-249 sub-lord row."""
    try:
        from jhora import utils as _u
        raw = _u.get_KP_details_from_planet_longitude(float(lon))
        if not raw:
            return None
        kp_no, row = next(iter(raw.items()))
        rasi, nak, sd, ed, rl, sl, ssl = row
        return {
            "kp_sub_number": int(kp_no),
            "sign": RAASI_NAMES[int(rasi) % 12],
            "nakshatra": NAKSHATRAS[int(nak) % 27],
            "sub_start_degree_in_sign": round(float(sd), 4),
            "sub_end_degree_in_sign": round(float(ed), 4),
            "sign_lord": _decode_planet_id(rl),
            "star_lord": _decode_planet_id(sl),
            "sub_lord": _decode_planet_id(ssl),
            "source": "utils.get_KP_details_from_planet_longitude (KP-249 table)",
        }
    except Exception as e:
        return {"__error__": str(e)}


def _library_navamsa(lon):
    """Authoritative traditional-D9 navamsa corroborated against drik.navamsa_from_long."""
    try:
        _, lib_info = _authoritative_navamsa(float(lon))
        return lib_info
    except Exception as e:
        return {"__error__": str(e)}


def build_karakas(env, h, jd, place, planet_positions):
    house = env["house"]
    out = {}
    try:
        with _quiet():
            res = house.chara_karakas(planet_positions)


        if isinstance(res, (list, tuple)) and len(res) >= 7:
            names = [_planet_name(i) for i in res]
            scheme8 = len(names) >= 8
            roles = CHARA_KARAKA_ROLES_8 if scheme8 else CHARA_KARAKA_ROLES_7
            n = len(roles)
            out["chara_karaka_scheme"] = ("8-karaka (Rahu included, Ketu excluded)" if scheme8
                                          else "7-karaka (Rahu and Ketu excluded)")
            out["chara_karakas_order"] = names[:n]
            out["chara_karaka_roles"] = dict(zip(names[:n], roles))
            out["atmakaraka"] = names[0]
            out["amatyakaraka"] = names[1] if n > 1 else None
            out["bhratrikaraka"] = names[2] if n > 2 else None
            out["matrikaraka"] = names[3] if n > 3 else None
            if scheme8:
                out["pitrikaraka"] = names[4]
            out["putrakaraka"] = names[5] if scheme8 else (names[4] if n > 4 else None)
            out["gnatikaraka"] = names[6] if scheme8 else (names[5] if n > 5 else None)
            out["darakaraka"] = names[n - 1]   
            out["nak_karaka_definition"] = ("0=Surya,1=Chandra,2=Mangala,3=Budha,4=Guru,"
                                            "5=Sukra,6=Sani,7=Rahu (8-karaka scheme; Ketu is "
                                            "excluded as it always owns the 7th/8th kendra "
                                            "and is not a Jaimini karaka). Roles assigned in "
                                            "DECREASING degree order — Rahu is ranked by "
                                            "(30° - its degree-in-sign), the library/JHora "
                                            "mirror convention for the shadow planet — so the "
                                            "Darakaraka (spouse) is the LAST body in the list.")
        else:
            out["chara_karakas_raw"] = res
    except Exception as e:
        out["chara_karakas"] = str(e)
    return out


def _decode_special(res):
    """drik special-lagnas return (sign_index, degree_in_sign). Decode to sign+degree+longitude."""
    if isinstance(res, (list, tuple)) and len(res) >= 2 and \
            isinstance(res[0], (int, float)) and not isinstance(res[0], bool) and \
            isinstance(res[1], (int, float)) and not isinstance(res[1], bool):
        si = int(res[0]) % 12
        deg = float(res[1])
        return {"sign_index": si, "sign": RAASI_NAMES[si],
                "degree": round(deg, 3), "longitude": round(si * 30.0 + deg, 3)}

    if isinstance(res, (int, float)) and not isinstance(res, bool) and 0 <= float(res) <= 366:
        lon = float(res)
        return {"sign_index": _sign_of_long(lon), "sign": RAASI_NAMES[_sign_of_long(lon)],
                "degree": round(_deg_in_sign(lon), 3), "longitude": round(lon, 3)}
    return res


def build_special(env, h, jd, place):
    """Special lagnas (by name, decoded to sign+degree) + upagrahas for the D1 chart.
 Uses drik's special-ascendant functions so values are real longitudes, not ids."""
    drik = env["drik"]
    out = {}
    special_fns = {}
    for _nm in ["hora_lagna", "ghati_lagna", "vighati_lagna", "pranapada_lagna",
                "indu_lagna", "sree_lagna", "varnada_lagna", "bhava_lagna",
                "bhrigu_bindhu_lagna", "kunda_lagna"]:
        _fn = getattr(drik, _nm, None)
        if callable(_fn):
            special_fns[_nm] = _fn
    for name, fn in special_fns.items():
        try:
            with _quiet():
                res = fn(jd, place)
            out[name] = _decode_special(res)
        except Exception as e:
            out[name] = {"__error__": str(e)}


    try:

        from jhora.horoscope.chart import charts as _charts
        sun_lon = _planetary_longitude(_charts.rasi_chart(jd, place))["Sun"]
    except Exception:
        sun_lon = None
    up = {}


    graha_up = [("Kaala", "kaala_longitude"), ("Mrityu", "mrityu_longitude"),
                ("Artha_Praharaka", "artha_praharaka_longitude"),
                ("Yama_Ghantaka", "yama_ghantaka_longitude"),
                ("Gulika", "gulika_longitude"), ("Maandi", "maandi_longitude")]
    dob = drik.Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    for name, fname in graha_up:
        try:
            fn = getattr(drik, fname)
            with _quiet():
                r = fn(dob, tob, place)
            up[name] = _decode_special(r)
        except Exception as e:
            up[name] = {"__error__": str(e)}
    if sun_lon is not None:
        for name in ["dhuma", "vyatipaata", "parivesha", "indrachaapa", "upaketu"]:
            try:
                with _quiet():
                    r = drik.solar_upagraha_longitudes(sun_lon, name)
                up[name] = _decode_special(r)
            except Exception as e:
                up[name] = {"__error__": str(e)}
    out["upagrahas"] = up


    charts = env["charts"]


    _ABBR = {"Kl": "Kaala", "Mr": "Mrityu", "Ap": "Artha_Praharaka", "Yg": "Yama_Ghantaka",
             "Gk": "Gulika", "Md": "Maandi", "Dm": "Dhuma", "Vp": "Vyatipaata",
             "Pv": "Parivesha", "Ic": "Indrachaapa", "Uk": "Upaketu"}
    try:
        with _quiet():
            _spl = charts.special_planet_longitudes(dob, tob, place)
        dec = {}
        for item in _spl or []:
            try:
                key, (sgn, deg) = item[0], item[1]
                nm = _ABBR.get(str(key), str(key))
                dec[nm] = {"sign_index": int(sgn) % 12, "sign": RAASI_NAMES[int(sgn) % 12],
                           "degree_in_sign": round(float(deg), 4),
                           "longitude": round(float(sgn) * 30 + float(deg), 4)}
            except Exception:
                dec[str(item)] = item
        out["special_planet_longitudes"] = dec


        try:
            _mism, _maxd, _ncmp = [], 0.0, 0
            for _nm, _v2 in dec.items():
                _v1 = up.get(_nm)
                if _v1 is None:
                    for _k, _vv in up.items():
                        if str(_k).lower() == str(_nm).lower():
                            _v1 = _vv
                            break
                if isinstance(_v1, dict) and isinstance(_v2, dict) and \
                        "longitude" in _v1 and "longitude" in _v2:
                    _ncmp += 1
                    _dl = abs(float(_v1["longitude"]) - float(_v2["longitude"]))
                    _maxd = max(_maxd, _dl)
                    if _dl > 0.01:
                        _mism.append({"point": _nm, "drik_layer": _v1["longitude"],
                                      "charts_layer": _v2["longitude"],
                                      "abs_diff_deg": round(_dl, 4)})
            out["special_points_agreement"] = {
                "agree": not _mism, "points_compared": _ncmp,
                "max_abs_diff_deg": round(_maxd, 4), "mismatches": _mism,
                "note": ("drik-layer upagrahas vs charts.special_planet_longitudes "
                         "(independent paths, tolerance 0.01 deg).")}
        except Exception as e:
            out["special_points_agreement"] = {"__error__": str(e)}

        try:
            with _quiet():
                _spl9 = charts.special_planet_longitudes(dob, tob, place,
                                                         divisional_chart_factor=9)
            dec9 = {}
            for item in _spl9 or []:
                try:
                    key, (sgn, deg) = item[0], item[1]
                    nm = _ABBR.get(str(key), str(key))
                    dec9[nm] = {"sign_index": int(sgn) % 12, "sign": RAASI_NAMES[int(sgn) % 12],
                                "degree_in_sign": round(float(deg), 4),
                                "longitude": round(float(sgn) * 30 + float(deg), 4)}
                except Exception:
                    dec9[str(item)] = item
            out["special_planet_longitudes_D9"] = dec9
        except Exception as e:
            out["special_planet_longitudes_D9"] = {"__error__": str(e)}

        try:
            _lmap = dict(getattr(env.get("utils"), "_special_lagnas", {}) or {})
            _ldiv = {}
            for _f in (9, 10):
                try:
                    with _quiet():
                        _rows = charts.special_lagna_longitudes(
                            dob, tob, place, divisional_chart_factor=_f)
                    _ldiv["D%d" % _f] = _decode_sign_deg_rows(_rows, _lmap)
                except Exception as e:
                    _ldiv["D%d" % _f] = {"__error__": str(e)}
            out["special_lagna_longitudes_by_varga"] = {
                "by_factor": _ldiv,
                "__note__": ("charts.special_lagna_longitudes D9/D10. "
                             "Abbreviations (BL=bhava_lagna, HL=hora_lagna, …) from "
                             "utils._special_lagnas. D1 special lagnas remain the named "
                             "keys of this section.")}
        except Exception as e:
            out["special_lagna_longitudes_by_varga"] = {"__error__": str(e)}
    except Exception as e:
        out["special_planet_longitudes"] = {"__error__": str(e)}

    try:
        with _quiet():
            _sa = drik.special_ascendant(jd, place)
        out["special_ascendant"] = _decode_special(_sa)
    except Exception as e:
        out["special_ascendant"] = {"__error__": str(e)}

    try:
        with _quiet():
            _vl = charts.varnada_lagna_mixed_chart(dob, tob, place)
        if isinstance(_vl, (list, tuple)) and len(_vl) >= 2:
            out["varnada_lagna_mixed_chart"] = {
                "sign_index": int(_vl[0]) % 12, "sign": RAASI_NAMES[int(_vl[0]) % 12],
                "longitude": round(float(_vl[1]), 4),
                "degree_in_sign": round(float(_vl[1]) % 30, 4)}
        else:
            out["varnada_lagna_mixed_chart"] = _vl
    except Exception as e:
        out["varnada_lagna_mixed_chart"] = {"__error__": str(e)}

    try:
        with _quiet():
            _mc = charts.mixed_chart(jd, place, 1, 1, 9, 1)
        dec = {}
        for item in _mc or []:
            try:
                key, (sgn, deg) = item[0], item[1]
                nm = "Lagna" if key == "L" else _decode_planet_id(key)
                dec[nm] = {"sign": RAASI_NAMES[int(sgn) % 12], "degree_in_sign": round(float(deg), 4)}
            except Exception:
                continue
        out["mixed_chart_D1xD9"] = {
            "positions": dec,
            "note": "charts.mixed_chart(varga 1 x varga 9): D9 signs with D1 degrees."}
    except Exception as e:
        out["mixed_chart_D1xD9"] = {"__error__": str(e)}


    try:
        with _quiet():
            _nd = charts.get_nakshathra_dhasa_progression_longitudes(jd, place, 0.0)
        dec = {}
        for item in _nd or []:
            try:
                key, (sgn, deg) = item[0], item[1]
                nm = "Lagna" if key == "L" else _decode_planet_id(key)
                dec[nm] = {"sign": RAASI_NAMES[int(sgn) % 12], "degree_in_sign": round(float(deg), 4)}
            except Exception:
                continue
        out["nakshathra_dhasa_progression_longitudes"] = dec
    except Exception as e:
        out["nakshathra_dhasa_progression_longitudes"] = {"__error__": str(e)}

    try:
        with _quiet():
            out["chart_element_longitude"] = round(float(charts.get_chart_element_longitude(jd, place)), 4)
    except Exception as e:
        out["chart_element_longitude"] = {"__error__": str(e)}


    try:
        _pp1 = charts.rasi_chart(jd, place)
        dp = {}
        for f in (2, 3, 4, 7, 9, 10, 12):
            try:
                with _quiet():
                    rows = charts.divisional_positions_from_rasi_positions(
                        _pp1, divisional_chart_factor=f, chart_method=1)
                dec = {}
                for item in rows or []:
                    key, (sgn, deg) = item[0], item[1]
                    nm = "Lagna" if key == "L" else _decode_planet_id(key)
                    dec[nm] = {"sign": RAASI_NAMES[int(sgn) % 12], "degree_in_sign": round(float(deg), 4)}
                dp["D%d" % f] = dec
            except Exception as e:
                dp["D%d" % f] = {"__error__": str(e)}
        out["divisional_positions_from_rasi"] = dp
        out["divisional_positions_from_rasi_note"] = (
            "Standard chart_method=1 derivation from D1 longitudes. Compare against the "
            "ephemeris-computed vargas.* charts; small degree differences are method artifacts, "
            "not data errors.")
    except Exception as e:
        out["divisional_positions_from_rasi"] = {"__error__": str(e)}

    try:
        _vmap = dict(getattr(env.get("utils"), "_varnada_lagnas", {}) or {})
        _vdiv = {}
        for _f in (1, 9, 10):
            try:
                with _quiet():
                    _rows = charts.varnada_lagna_longitudes(dob, tob, place,
                                                            divisional_chart_factor=_f)
                _vdiv["D%d" % _f] = _decode_sign_deg_rows(_rows, _vmap)
            except Exception as e:
                _vdiv["D%d" % _f] = {"__error__": str(e)}
        out["varnada_lagnas"] = {
            "by_factor": _vdiv,
            "__note__": ("charts.varnada_lagna_longitudes V1..V12 (house-wise "
                         "Varnada lagnas). Distinct from drik.varnada_lagna (a single "
                         "point) and varnada_lagna_mixed_chart.")}
    except Exception as e:
        out["varnada_lagnas"] = {"__error__": str(e)}
    def _dec_mixed(rows):
        dec = {}
        for item in rows or []:
            try:
                key, pair = item[0], item[1]
                sgn, deg = int(pair[0]) % 12, float(pair[1])
                nm = "Lagna" if key == "L" else _decode_planet_id(key)
                dec[nm] = {"sign": RAASI_NAMES[sgn], "sign_index": sgn,
                           "degree_in_sign": round(deg, 4),
                           "longitude": round(sgn * 30.0 + deg, 4)}
            except Exception:
                continue
        return dec
    try:
        mixed = {}
        for lab, a, b in (("D9xD12", 9, 12), ("D1xD10", 1, 10)):
            try:
                with _quiet():
                    _mc = charts.mixed_chart(jd, place, a, 1, b, 1)
                mixed[lab] = _dec_mixed(_mc)
            except Exception as e:
                mixed[lab] = {"__error__": str(e)}
        out["mixed_charts"] = {
            "by_pair": mixed,
            "__note__": ("charts.mixed_chart extra pairs. D1xD9 remains under "
                         "mixed_chart_D1xD9. D9xD12 is the common Jaimini mixed frame.")}
    except Exception as e:
        out["mixed_charts"] = {"__error__": str(e)}
    try:
        with _quiet():
            _vm = charts.varnada_lagna_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
        _vmap = dict(getattr(env.get("utils"), "_varnada_lagnas", {}) or {})
        out["varnada_lagnas_mixed_D1xD9"] = _decode_sign_deg_rows(_vm, _vmap)
    except Exception as e:
        out["varnada_lagnas_mixed_D1xD9"] = {"__error__": str(e)}
    try:
        with _quiet():
            _am = charts.arudha_lagna_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
        out["arudha_longitudes_mixed_D1xD9"] = {
            "points": _decode_sign_deg_rows(_am),
            "__note__": "charts.arudha_lagna_longitudes_mixed_chart(D1 x D9)."}
    except Exception as e:
        out["arudha_longitudes_mixed_D1xD9"] = {"__error__": str(e)}
    try:
        _lmap = dict(getattr(env.get("utils"), "_special_lagnas", {}) or {})
        with _quiet():
            _slm = charts.special_lagna_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
        out["special_lagna_longitudes_mixed_D1xD9"] = _decode_sign_deg_rows(_slm, _lmap)
    except Exception as e:
        out["special_lagna_longitudes_mixed_D1xD9"] = {"__error__": str(e)}
    try:
        _ABBR = {"Kl": "Kaala", "Mr": "Mrityu", "Ap": "Artha_Praharaka", "Yg": "Yama_Ghantaka",
                 "Gk": "Gulika", "Md": "Maandi", "Dm": "Dhuma", "Vp": "Vyatipaata",
                 "Pv": "Parivesha", "Ic": "Indrachaapa", "Uk": "Upaketu"}
        with _quiet():
            _spm = charts.special_planet_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
        out["special_planet_longitudes_mixed_D1xD9"] = _decode_sign_deg_rows(_spm, _ABBR)
    except Exception as e:
        out["special_planet_longitudes_mixed_D1xD9"] = {"__error__": str(e)}
    return out


VIMSOTTARI_ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu",
                    "Jupiter", "Saturn", "Mercury"]


def _vimsottari_name(seq_index):
    """Raw vimsottari lord = planet id (0=Sun..8=Ketu) -> planet name.

 Range-checked: PyJHora stores vimsottari lords as planet ids (const.vimsottari_adhipati_list
 = [8,5,0,1,2,7,4,6,3]); we map only 0..8 and leave anything else untouched .
 """
    try:
        n = int(seq_index)
    except Exception:
        return str(seq_index)
    if 0 <= n <= 8:
        return PLANET_NAMES[n]
    return str(seq_index)


def _date_str(y, m, d, frac_hour):
    try:
        midnight = dt.datetime(int(y), int(m), int(d))
        # Round only floating-point noise, then floor to the documented minute.
        minutes = math.floor(float(frac_hour) * 60 + 1e-7)
        return (midnight + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str([y, m, d, frac_hour])


def build_applicability(env, h, jd, place):
    """Parashari conditional-dasha applicability rule.

 Vimshottari (Udu) is the universal default, but the sages also prescribed
 CONDITIONAL dashas that mathematically APPLY only when a specific combination
 holds (e.g. Ashtottari when Rahu is in a kendra/trikona from lagna under a
 day-Krishna-paksha / night-Shukla-paksha birth; Shatabdika for a vargottama
 lagna or a specific yuga; Shashti-sama for an exceptionally strong Sun, etc.).
 Per the Parashari rule an astrologer checks these FIRST and uses an applicable
 conditional dasha in place of (or alongside) Vimshottari.

 Runs PyJHora's own applicability_check and returns the DECODED list of
 conditional dashas mathematically active for this birth chart, plus a note on
 how to weight them. The `dasha` (Vimsottari) section stays authoritative for
 tone; the applicable conditional dashas (and the rasi dashas) corroborate the
 event layer.
 """
    from jhora.horoscope.dhasa.graha import applicability
    out = {}
    dob = env["drik"].Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    try:
        with _quiet():
            res = applicability.applicability_check(dob, tob, place)


        raw = list(res) if res else []
        out["applicable_conditional_dashas_raw"] = raw
        out["applicable_conditional_dashas"] = [str(x).replace("_", " ").title() for x in raw]
        out["parameter"] = {
            "condition": ("PyJHora `applicability_check` (Ashtottari, Chaturashiti-sama, "
                          "Dwadasottari, Dwissaptati-sama, Panchottari, Satabdika, "
                          "Shashti-sama) evaluated on the rasi / D9 / D12 charts"),
            "note": ("An EMPTY list does NOT mean no dasha applies -- Vimshottari always "
                     "applies. It simply means no CONDITIONAL dasha's strict rule is met, "
                     "so default to Vimshottari."),
        }
    except Exception as e:
        out["__error__"] = str(e)


    def _s21(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as _e:
            return {"__error__": str(_e)}
    try:
        _charts21 = env["charts"]
        _pp21 = _charts21.rasi_chart(jd, place)
        try:
            from jhora.horoscope.dhasa.raasi import paryaaya as _par
            out["paryaaya_applicability"] = _s21(_par.applicability, _pp21)
        except Exception as e:
            out["paryaaya_applicability"] = {"__error__": str(e)}
        try:
            from jhora.horoscope.dhasa.raasi import raashiyanka as _rya
            out["raashiyanka_applicability"] = _s21(_rya.applicability, _pp21)
        except Exception as e:
            out["raashiyanka_applicability"] = {"__error__": str(e)}
        try:
            from jhora.horoscope.dhasa.raasi import chathurvidha_utthara as _cvu
            out["chathurvidha_utthara_valid_methods"] = _s21(
                _cvu.valid_methods_available_for_planet_positions, _pp21)
        except Exception as e:
            out["chathurvidha_utthara_valid_methods"] = {"__error__": str(e)}
        out["rasi_applicability_note"] = (
            "paryaaya/raashiyanka applicability = the classical conditions under "
            "which those rasi dashas apply to this chart; empty/false = use the default "
            "rasi-dasha set instead. chathurvidha_utthara_valid_methods lists which of its "
            "four methods are computable on these positions.")
    except Exception as e:
        out["rasi_applicability_block"] = {"__error__": str(e)}
    return out


_DASHA_FN_ALIASES = {
    "get_vimsottari_dhasa_bhukthi": ("get_vimsottari_dhasa_bhukthi", "get_dhasa_bhukthi"),
    "get_dhasa_bhukthi": ("get_dhasa_bhukthi", "get_vimsottari_dhasa_bhukthi"),

    "get_ashtottari_dhasa_bhukthi": ("get_ashtottari_dhasa_bhukthi", "get_dhasa_bhukthi"),
}


def _resolve_dasha_fn(mod, fn_name):
    """getattr with version-alias fallback (5.0 renamed vimsottari's bhukthi fn).

 after the exact name and its explicit aliases fail, try the
 per-module UNIFIED entry-point names 5.x is converging on ('get_dhasa_bhukthi',
 'get_dhasa_antardhasa', 'get_bhukthi', 'get_dhasa'). This only ever resolves a
 function on the SAME system's module, so it stays semantically correct; how the call
 is then argument-adapted remains visible via the existing `_resolution` token map
 (all_dashas.__resolution__ / dasha_decoded), so nothing resolves silently."""
    for cand in _DASHA_FN_ALIASES.get(fn_name, (fn_name,)):
        f = getattr(mod, cand, None)
        if f is not None:
            return f
    for generic in ("get_dhasa_bhukthi", "get_dhasa_antardhasa", "get_bhukthi", "get_dhasa"):
        f = getattr(mod, generic, None)
        if f is not None:
            return f
    return None


def vimsottari_major_periods(vimsottari, drik, utils, jd, place, options, h=None):
    """Use per-version Vimshottari adapter with normalized (lords, start, end) tuples."""
    yield from _vimshottari_major_periods_compat(vimsottari, drik, utils, jd, place, options, h=h)


def build_dhasa(env, h, jd, place, planet_positions, jd_now=None,
                vims_opts=None, dasha_duration_type=None, running_depth=None,
                sandhi_percent=10.0, entry_charts=4):
    """Vimsottari + Yogini + running dasha (decoded to lords + dates).

 FIX (, PyJHora 5.0): the vimsottari call no longer relies on
 library-global defaults — `dhasa_duration_type` and the CLI-exposed vimsottari
 variations are passed EXPLICITLY, and the effective dasha-year length in days is
 recorded from `drik.dhasa_year_duration()` so any consumer can see which year
 definition produced the timeline (upstream issue #62 — string config values were
 ignored in 4.8.7 — is fixed in 5.0, but explicit enums remain the robust path).
 `running_depth` is now honored here too (was only honored in running_dashas).
 `sandhi_percent`/`entry_charts` drive the dasha.sandhi_chidra_entry
 block (dasha sandhi zones, chidra antardasha flags, pravesha entry charts)."""
    from jhora.horoscope.dhasa.graha import vimsottari
    from jhora.horoscope.dhasa.graha import yogini
    out = {}
    def s(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}

    vims_opts = dict(vims_opts or {})
    vims_kw = {k: v for k, v in vims_opts.items() if v is not None}
    if dasha_duration_type is not None:
        vims_kw["dhasa_duration_type"] = dasha_duration_type
    drik, utils = env["drik"], env["utils"]
    summary = []
    major_periods, periods = [], []
    variant = vims_kw.get("use_tribhagi_variation") or vims_kw.get("use_rasi_bhukthi_variation")
    try:
        year_days = drik.dhasa_year_duration(jd=jd, place=place, dhasa_duration_type=dasha_duration_type)
        out["vimsottari_adapter"] = _vimshottari_adapter_mode(vimsottari)
        out["timing_system_eligibility"] = _TIMING_SYSTEM_ELIGIBILITY
        if variant:
            periods = _vimshottari_variant_periods_compat(
                vimsottari, drik, utils, jd, place, vims_kw, year_days, h=h)
        else:
            major_periods = list(vimsottari_major_periods(vimsottari, drik, utils, jd, place, vims_kw, h=h))
            periods = [
                child
                for lords, start, end in major_periods
                for child in _vimshottari_children_compat(
                    vimsottari, utils, lords, start, end, jd=jd, place=place,
                    dhasa_duration_type=dasha_duration_type)
            ]
        for lords, start, end in periods:
            days = _period_tuple_to_jd(end, utils) - _period_tuple_to_jd(start, utils)
            if days <= 0:
                continue
            maha, antar = lords
            summary.append({"mahadasha": _vimsottari_name(maha),
                            "antardasha": str(antar) if vims_kw.get("use_rasi_bhukthi_variation")
                            else _vimsottari_name(antar),
                            "start": _tuple_iso(start), "end": _tuple_iso(end),
                            "duration_years": round(days / year_days, 8)})
        out["vimsottari_timeline"] = summary
        out["vimsottari_start"] = summary[0] if summary else None
    except Exception as exc:
        out["vimsottari_timeline"] = {"__error__": str(exc)}

    try:
        _, _dyd_rec = _resolve_effective_dasha_year(env["const"], drik, jd, place, requested=dasha_duration_type)
        out["dasha_year_duration_effective"] = {
            "days": _dyd_rec["days"],
            "dhasa_duration_type": {"name": _dyd_rec["enum_name"], "value": _dyd_rec["enum_value"]},
            "enum_name": _dyd_rec["enum_name"],
            "enum_value": _dyd_rec["enum_value"],
            "passed_explicitly": dasha_duration_type is not None,
            "library_ambient_default": _dyd_rec["library_ambient_default"],
            "vimsottari_options": {k: v for k, v in vims_kw.items()
                                   if k != "dhasa_duration_type"} or "all library defaults",
            "time_frame": _build_time_frame_descriptor(place.timezone, env.get("_iana_timezone")),
            "note": ("Effective dasha-year enum and day length passed explicitly to Vimshottari "
                     "so upstream default shifts (TRUE_SIDEREAL_YEAR vs TRUE_TROPICAL_YEAR) never "
                     "silently move period boundaries."),
        }
    except Exception as e:
        out["dasha_year_duration_effective"] = {"__error__": str(e)}


    try:
        _yd = None
        if isinstance(out.get("dasha_year_duration_effective"), dict):
            _yd = out["dasha_year_duration_effective"].get("days")
        _sbd = _annotate_vimsottari_sandhi(
            env, h, jd, place, planet_positions, summary,
            sandhi_percent=sandhi_percent, jd_now=jd_now,
            entry_charts=entry_charts, year_days=(float(_yd) if _yd else None))
        if _sbd is not None:
            out["sandhi_chidra_entry"] = _sbd
    except Exception as e:
        out["sandhi_chidra_entry"] = {"__error__": str(e)}
    try:
        out["yogini"] = _yogini_periods_compat(
            yogini, drik, h, _tob(h), jd, place, dhasa_duration_type=dasha_duration_type)
    except Exception as e:
        out["yogini"] = {"__error__": str(e)}


    try:
        _rawy = out.get("yogini")
        if isinstance(_rawy, (list, tuple)) and _rawy:
            try:
                _ydur = {int(k): int(v) for k, v in
                         yogini.dhasa_adhipathi_list.items()}
            except Exception:
                _ydur = {1: 1, 0: 2, 4: 3, 2: 4, 3: 5, 6: 6, 5: 7, 7: 8}
            _ytab = [{"number": _ydur[lid],
                      "name": YOGINI_NAMES_BY_LORD_ID[lid],
                      "lord": _planet_name(lid), "lord_id": lid,
                      "duration_years": _ydur[lid]}
                     for lid in sorted(_ydur, key=lambda x: _ydur[x])]

            def _ystart_str(st):
                try:
                    hh = int(st[3]); mm = int(round((float(st[3]) - hh) * 60))
                    if mm == 60:
                        hh, mm = hh + 1, 0
                    return "%04d-%02d-%02d %02d:%02d" % (
                        int(st[0]), int(st[1]), int(st[2]), hh, mm)
                except Exception:
                    return str(st)

            _ytl = []
            for _row in _rawy:
                try:
                    _lords, _start, _dur = _row[0], _row[1], _row[2]
                    _lt = (list(_lords) if isinstance(_lords, (list, tuple))
                           else [_lords])
                    _ytl.append({
                        "levels": [{"yogini": YOGINI_NAMES_BY_LORD_ID.get(int(x)),
                                    "lord": _planet_name(int(x))} for x in _lt],
                        "start": _ystart_str(_start),
                        "duration_years": _dur,
                    })
                except Exception:
                    continue
            _cur = None
            if jd_now is not None:
                try:
                    _uu = env["utils"]
                    for _i, _row in enumerate(_rawy):
                        _st = _row[1]
                        _sjd = _uu.julian_day_number(
                            (int(_st[0]), int(_st[1]), int(_st[2])),
                            (int(_st[3]), int((float(_st[3]) % 1) * 60), 0))
                        if _sjd <= jd_now:
                            _cur = _i
                        else:
                            break
                except Exception:
                    _cur = None
            out["yogini_decoded"] = {
                "yoginis": _ytab,
                "cycle_total_years": sum(_ydur.values()),
                "timeline": _ytl,
                "current_index": _cur,
                "current": (_ytl[_cur]
                            if _cur is not None and _cur < len(_ytl) else None),
                "__note__": (
                    "decoded view of the raw dasha.yogini rows "
                    "([lords, start, duration]). The 8 yoginis — Mangala (Moon, 1y), "
                    "Pingala (Sun, 2y), Dhanya (Jupiter, 3y), Bhramari (Mars, 4y), "
                    "Bhadrika (Mercury, 5y), Ulka (Saturn, 6y), Siddha (Venus, 7y), "
                    "Sankata (Rahu, 8y); 36-year cycle — come from the library's own "
                    "yogini.dhasa_adhipathi_list (lords + durations); the classical "
                    "NAMES are wrapper-provided (web-verified, unanimous across "
                    "sources). Lords tuples decode mahadasha first, then antardasha. "
                    "DURATIONS ARE THE LIBRARY'S: this build splits every mahadasha "
                    "into 8 EQUAL antardashas (MD_years/8); some classical texts "
                    "prescribe PROPORTIONAL antardashas (MD × yogini_years/36) — "
                    "disclosed, not recomputed. Yogini is the fast 36-year cycle used "
                    "for quick event timing (Nadi/traditional lineages); vimsottari "
                    "remains the engine's tone authority."),
            }
    except Exception as e:
        out["yogini_decoded"] = {"__error__": str(e)}

    try:
        _prop = _yogini_proportional_periods(
            yogini, drik, env["utils"], jd, place, dhasa_duration_type=dasha_duration_type)
        if isinstance(_prop, dict) and _prop.get("antardasha_rows"):
            _rows = _prop["antardasha_rows"]
            _bi = _prop.get("birth_index")
            out["yogini_proportional"] = {
                "method": _prop["method"],
                "rule": _prop["rule"],
                "cycle_total_years": _prop["cycle_total_years"],
                "cycles": _prop["cycles"],
                "timeline": [
                    {
                        "yogini": YOGINI_NAMES_BY_LORD_ID.get(row["maha_lord_id"]),
                        "lord": _planet_name(row["maha_lord_id"]),
                        "antardasha": YOGINI_NAMES_BY_LORD_ID.get(row["antardasha_lord_id"]),
                        "antardasha_lord": _planet_name(row["antardasha_lord_id"]),
                        "start": _date_str(*utils.jd_to_gregorian(row["start_jd"])),
                        "end": _date_str(*utils.jd_to_gregorian(row["end_jd"])),
                        "duration_years": round(row["duration_years"], 6),
                        "contains_birth": (i == _bi),
                    }
                    for i, row in enumerate(_rows)
                ],
                "__note__": (
                    "BPHS-proportional Yogini antardasha calendar. The library's raw "
                    "dasha.yogini splits every mahadasha into 8 EQUAL parts (MD/8); this "
                    "view recomputes antardashas with the classical proportional rule "
                    "AD = MD_years * yogini_years / 36 (BPHS Ch. 46 shlokas 221-226 corpus "
                    "notes; corroborated by multiple classical-commentary sources), keeping "
                    "the library's own seed lord, sequence, year length and boundary "
                    "walker. The seed mahadasha is already running at birth, so early rows "
                    "start before the birth instant; the row with contains_birth=true "
                    "brackets the birth JD. Sequence within each mahadasha starts with its "
                    "own yogini then follows the fixed 1..8 order (Mangala, Pingala, "
                    "Dhanya, Bhramari, Bhadrika, Ulka, Siddha, Sankata)."),
            }
            # current row at the reference date (jd_now), not the birth row
            if jd_now:
                _cur_p = None
                for _i, _row in enumerate(_rows):
                    if _row["start_jd"] <= jd_now < _row["end_jd"]:
                        _cur_p = _i
                        break
                out["yogini_proportional"]["current_status"] = "available" if _cur_p is not None else "outside_computed_calendar"
                if _cur_p is not None:
                    out["yogini_proportional"]["current_index"] = _cur_p
                    out["yogini_proportional"]["current"] = out["yogini_proportional"]["timeline"][_cur_p]
    except Exception as e:
        out["yogini_proportional"] = {"__error__": str(e)}

    if jd_now is not None:
        depth = int(running_depth if running_depth is not None else 3)
        out["running_depth"] = depth
        out["running_reference_jd"] = jd_now
        out["running_reference"] = _tuple_iso(utils.jd_to_gregorian(jd_now))
        try:
            if variant:
                raise ValueError("Running hierarchy is unavailable for this Vimshottari variant.")
            if not major_periods or not isinstance(out.get("vimsottari_timeline"), list):
                raise ValueError("Canonical Vimshottari timeline is unavailable.")
            def children(parent):
                lords, start, end = parent
                return _vimshottari_children_compat(vimsottari, utils, lords, start, end,
                                                      jd=jd, place=place,
                                                      dhasa_duration_type=dasha_duration_type)
            active, reason = _vimshottari_running_from_periods(
                major_periods, periods, children, utils, jd_now, depth)
            out["running_vimsottari"] = [
                {"level": len(chain), "lords": [_vimsottari_name(p) for p in chain],
                 "start": _tuple_iso(start), "end": _tuple_iso(end),
                 "start_jd": _period_tuple_to_jd(start, utils), "end_jd": _period_tuple_to_jd(end, utils)}
                for chain, start, end in active
            ]
            out["running_available_depth"] = len(active)
            out["running_status"] = {"status": "complete" if reason is None else "partial" if active else "unavailable",
                                     "reason": reason}
        except Exception as exc:
            out["running_vimsottari"] = []
            out["running_available_depth"] = 0
            out["running_status"] = {"status": "unavailable", "reason": str(exc)}

    return out


def _period_tuple_to_jd(t, utils_mod):
    """(y, m, d[, fractional_hours]) -> Julian Day, HONORING the fractional-hour part.

 FIX (— confirmed real): PyJHora period tuples carry a 4th element
 `fh` = fractional hours past local midnight (e.g. 18.5 = 18:30 local). The previous
 `_jp` converted with time (0,0,0), silently DISCARDING fh — every fine-dasha window
 boundary (maha-seed clipping, children, calendar rows) was therefore up to ~1 day off,
 and periods starting late in the day could be clipped in/out incorrectly. Values >24h
 (multi-day carry, seen in some vratha/dasha returns) are handled by plain fractional
 addition. 3-tuples (no fh) still mean local midnight, exactly as before."""
    try:
        y, m, d = int(t[0]), int(t[1]), int(t[2])
        fh = 0.0
        if len(t) > 3 and t[3] is not None:
            fh = float(t[3])
        base = utils_mod.julian_day_number((y, m, d), (0, 0, 0))
        return base + fh / 24.0
    except Exception:
        return None


def build_fine_dhasa(env, h, jd, place, jd_now=None, window_start=None, window_end=None,
                     max_depth=4, step_days=1.0, sandhi_percent=10.0, vims_opts=None):
    """Enumerate a fine Vimsottari sub-period calendar (pratyantardasha L3, sukshma L4, prana L5…)
 for a date window, using PyJHora's exact recursion (vimsottari_immediate_children).

 We seed from the mahadasha/dasha level-1 window boundaries, then recursively expand each
 parent period into its immediate children up to `max_depth`, keeping only those that
 intersect the requested [window_start, window_end]. The output is a flat, time-ordered
 calendar of every sub-period at the requested depth (and coarser rows interpolated so the
 AI always knows the full lord path from mahadasha down to the finest level available).
 calendar rows at levels 1-3 now carry `chidra` (last AD of a MD /
 last PD of an AD, the rupture sub-periods) and `sandhi_zone` (the tail
 sandhi_percent of the period — the handover overlap), matching the
 dasha.sandhi_chidra_entry conventions.
 """
    from jhora.horoscope.dhasa.graha import vimsottari
    u_ = env["utils"]

    if window_start is None or window_end is None:
        return None

    def _iso2jd(iso):
        try:
            y, mo, d = [int(x) for x in iso[:10].split("-")]
            hh = int(iso[11:13]) if len(iso) > 11 else 0
            mm = int(iso[14:16]) if len(iso) > 14 else 0
            return u_.julian_day_number((y, mo, d), (hh, mm, 0))
        except Exception:
            return None

    def _jd2tuple(jdval):
        y, m, d, fh = u_.jd_to_gregorian(jdval)
        return (int(y), int(m), int(d), float(fh))


    window_start = str(window_start).strip()
    window_end = str(window_end).strip()
    if len(window_start) == 10:
        window_start += " 00:00"
    if len(window_end) == 10:
        try:
            window_end = (dt.date.fromisoformat(window_end) + dt.timedelta(days=1)).isoformat() + " 00:00"
        except ValueError:
            return {"__error__": "Invalid fine-calendar end date."}
    s_jd = _iso2jd(window_start)
    e_jd = _iso2jd(window_end)
    if s_jd is None or e_jd is None or s_jd >= e_jd:
        return {"__error__": "Fine-calendar range is invalid or empty."}

    max_depth = max(2, min(6, int(max_depth)))


    options = {key: value for key, value in (vims_opts or {}).items() if value is not None}
    if options.get("use_tribhagi_variation") or options.get("use_rasi_bhukthi_variation"):
        return {"__error__": "Fine hierarchy is unavailable for this Vimshottari variant."}
    try:
        maha_periods = list(vimsottari_major_periods(vimsottari, env["drik"], u_, jd, place, options, h=h))
    except Exception as exc:
        return {"__error__": f"Vimshottari major periods: {exc}"}

    def _jp(value):
        return _period_tuple_to_jd(value, u_)

    seeds = []
    for (maha_path, maha_start, maha_end) in maha_periods:
        _ms = _jp(maha_start)
        _me = _jp(maha_end) if maha_end else e_jd + (365.25 * 200)
        if _ms is None:
            continue
        if _me <= s_jd or _ms >= e_jd:
            continue
        seeds.append(((maha_path, maha_start, maha_end), _ms, _me))
    if not seeds:
        return {"__error__": "no mahadasha intersects window"}

    acc = []
    def expand(path_lords, start_t, end_t, depth_remaining, chidra=False):
        acc.append({"lords": [_vimsottari_name(c) for c in path_lords],
                    "level": len(path_lords), "chidra": chidra,
                    "start_tuple": list(start_t) if start_t else None,
                    "end_tuple": list(end_t) if end_t else None})
        if depth_remaining <= 1:
            return
        try:
            children = _vimshottari_children_compat(
                vimsottari, u_, list(path_lords), start_t, end_t, jd=jd, place=place,
                dhasa_duration_type=options.get("dhasa_duration_type"))
        except Exception as exc:
            raise ValueError(f"Could not expand Vimshottari level {len(path_lords)}: {exc}") from exc
        if not children:
            return
        for index, child in enumerate(children):
            if not (isinstance(child, (list, tuple)) and len(child) >= 3):
                continue
            cpath = list(child[0]); cst = child[1]; cen = child[2]
            cst_jd = _jp(cst); cen_jd = _jp(cen)
            if cst_jd is None or cen_jd is None:
                continue
            if cen_jd <= s_jd or cst_jd >= e_jd:
                continue
            expand(cpath, cst, cen, depth_remaining - 1, index == len(children) - 1)

    for (maha_path, maha_start, maha_end), _ms, _me in seeds:
        expand(maha_path, maha_start, maha_end, max_depth)


    calendar = []
    for r in acc:
        st, en = r["start_tuple"], r["end_tuple"]
        _s = _tuple_iso(st); _e = _tuple_iso(en)
        st_jd = _jp(st); en_jd = _jp(en)
        if st_jd is None or en_jd is None:
            continue
        if en_jd <= s_jd or st_jd >= e_jd:
            continue
        if st_jd < s_jd:
            _s = window_start
        if en_jd > e_jd:
            _e = window_end
        calendar.append({"level": r["level"], "lords": r["lords"], "chidra": r["chidra"],
                         "start": _s, "end": _e, "period_start": _tuple_iso(st), "period_end": _tuple_iso(en)})
    calendar.sort(key=lambda r: (r["start"], -r["level"]))
    dedup, seen = [], set()
    for r in calendar:
        k = (tuple(r["lords"]), r["start"])
        if k in seen:
            continue
        seen.add(k)
        dedup.append(r)


    try:
        _pct = max(1.0, min(50.0, float(sandhi_percent or 10.0))) / 100.0
        for row in dedup:
            if row["level"] in (1, 2, 3):
                full_start = _iso2jd(row["period_start"])
                full_end = _iso2jd(row["period_end"])
                if full_start is not None and full_end is not None and full_end > full_start:
                    tail = full_end - (full_end - full_start) * _pct
                    row["sandhi_zone"] = _tuple_iso(_jd2tuple(tail)) + " .. " + row["period_end"]
        _sandhi_legend = {
            "chidra": ("true on the LAST antardasha of each mahadasha (and the last "
                       "pratyantar of each antardasha) — the classical rupture/"
                       "closure sub-periods before a handover"),
            "sandhi_zone": ("the final %.0f%% of the row's own span — the handover "
                            "overlap where both periods' results mix (--sandhi-percent)"
                            % (_pct * 100.0)),
        }
    except Exception:
        _sandhi_legend = {"__error__": "annotation failed (calendar rows unannotated)"}
    return {"depth": max_depth, "from": window_start, "to": window_end,
            "calendar": dedup,
            "sandhi_chidra_legend": _sandhi_legend}


def list_ify(x):
    return list(x) if isinstance(x, (list, tuple)) else [x]


def _tuple_iso(t):
    if not t:
        return None
    try:
        return _date_str(int(t[0]), int(t[1]), int(t[2]), float(t[3]))
    except Exception:
        return None


def _decode_entry_pair(v):
    """decode the raw return of
 `*_planet_entry_date_divisional_chart` — a [jd, divisional_longitude] pair — into a
 self-describing dict with an ISO-style date, consistent with the formatted dates in
 `next_conjunctions_divisional`. Shape-tolerant: other builds returning a bare JD or an
 unparseable value pass through (or decode minimally) instead of crashing the block."""
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        try:
            jdv = float(v[0])
            lon = float(v[1])
            if 2000000 < jdv < 3000000:
                from jhora import utils as _u
                y, m, d, fh = _u.jd_to_gregorian(jdv)
                return {"jd": jdv,
                        "date": _date_str(int(y), int(m), int(d), float(fh)),
                        "longitude_in_divisional_frame": round(lon, 4),
                        "sign_in_divisional_frame": RAASI_NAMES[int(lon // 30) % 12],
                        "frame_note": ("longitude/sign are in the DIVISIONAL frame "
                                       "(0-360 of the varga chart), not the D1 zodiac")}
        except Exception:
            pass
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 2000000 < float(v) < 3000000:
        try:
            from jhora import utils as _u
            y, m, d, fh = _u.jd_to_gregorian(v)
            return {"jd": float(v), "date": _date_str(int(y), int(m), int(d), float(fh))}
        except Exception:
            pass
    return v


HOUSE_THEMES = {
    1: "self, body, identity, new beginnings",
    2: "wealth, speech, family, values, food, early life",
    3: "courage, siblings, effort, communication, short travel, skill",
    4: "home, land, mother, inner peace, education base, property",
    5: "creativity, children, romance, intellect, speculation",
    6: "service, conflict, health, debts, daily work, competition",
    7: "marriage, partnership, business, public dealings",
    8: "transformation, longevity, shared assets, in-laws, occult, sudden events",
    9: "dharma, fortune, guru, higher learning, faith, luck, father",
    10: "career, karma, status, government, public reputation",
    11: "gains, income, networks, fulfilment of goals",
    12: "foreign, loss, expenses, liberation, sleep, behind-scenes",
}
RASHI_DRISHTI_RULES = [
    "All signs aspect the 7th sign; additionally Mars aspects 4th & 8th, and Saturn "
    "aspects 3rd & 10th. Rashi drishti between the period-sign and the lagna/planet-signs "
    "modifies the event: a strong (full) drishti amplifies, a weak one delivers less.",
]


def _house_number_scaled(asc_sign, sign):
    return ((sign - asc_sign) % 12) + 1


def _narayana_sign_tone(asc_sign, sign, natal_longitude):
    """Event-tone for a Narayana (rasi) period: the house the sign occupies from the
 lagna + its sign-lord + the lord's own house + the lord's functional status."""
    ho = ((sign - asc_sign) % 12) + 1
    here = HOUSE_THEMES.get(ho, "")
    lord = SIGN_LORDS[sign] if 0 <= sign < 12 else "?"
    lord_house = None
    if lord in natal_longitude:
        lord_house = ((_sign_of_long(natal_longitude[lord]) - asc_sign) % 12) + 1
    trine = {(asc_sign + 0) % 12, (asc_sign + 4) % 12, (asc_sign + 8) % 12}
    kendra = {(asc_sign + 0) % 12, (asc_sign + 3) % 12, (asc_sign + 6) % 12, (asc_sign + 9) % 12}
    dust = {(asc_sign + 5) % 12, (asc_sign + 7) % 12, (asc_sign + 11) % 12}
    if sign in trine and sign in kendra:
        fn = "yogakaraka (best planet for this lagna)"
    elif sign in trine:
        fn = "functional benefic (trine/5th/9th)"
    elif sign in dust:
        fn = "functional malefic (dusthana 6/8/12)"
    elif sign in kendra:
        fn = "kendra (result-giving)"
    else:
        fn = "neutral"
    return {
        "house_from_lagna": ho,
        "theme": here,
        "sign_lord": lord,
        "lord_house_from_lagna": lord_house,
        "functional_status": fn,
    }


def build_narayana(env, h, jd, place, planet_positions, jd_now=None, max_level=3):
    """Compute and READ the Narayana (Jaimini rasi) dasha.

 - antardasha_timeline: decoded full table {maha_sign, maha_lord, antar_sign,
 antar_lord, start, duration_years}.
 - running: the decoded sign chain to `max_level`, each level with start/end +
 `event_tone` (house-from-lagna + theme + lord + functional status).
 - method / rashi_drishti_rules: so the AI weights it correctly.
 """
    from jhora.horoscope.dhasa.raasi import narayana
    out = {}
    dob = env["drik"].Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    natal = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(natal[LAGNA])
    max_level = max(1, min(6, int(max_level)))

    def _decode_sign(s):
        s = int(s) % 12
        return {"sign_index": s, "sign": RAASI_NAMES[s], "sankrit": RAASI_SANKRIT[s],
                "lord": SIGN_LORDS[s]}


    try:
        with _quiet():
            table = narayana.narayana_dhasa_for_rasi_chart(dob, tob, place)
        tl = []
        if isinstance(table, (list, tuple)):
            for row in table:
                if isinstance(row, (list, tuple)) and len(row) >= 2:
                    try:
                        maha = _decode_sign(row[0][0]); antar = _decode_sign(row[0][1])
                        tl.append({
                            "maha_sign": maha["sign"], "maha_lord": maha["lord"],
                            "antar_sign": antar["sign"], "antar_lord": antar["lord"],
                            "start": _date_str(int(row[1][0]), int(row[1][1]), int(row[1][2]), float(row[1][3])),
                            "duration_years": round(float(row[2]), 3),
                        })
                    except Exception:
                        pass
        out["antardasha_timeline"] = tl
    except Exception as e:
        out["antardasha_timeline"] = str(e)


    if jd_now:
        try:
            with _quiet():
                rr = narayana.get_running_dhasa_for_given_date(jd_now, jd, place, dhasa_level_index=max_level)
            levels = []
            for row in rr:
                if isinstance(row, (list, tuple)) and row:
                    chain = row[0]
                    decoded = [_decode_sign(s) for s in chain]
                    op = int(chain[-1]) % 12
                    levels.append({
                        "level": len(chain),
                        "signs": [d["sign"] + "(" + d["lord"] + ")" for d in decoded],
                        "sign_indices": [d["sign_index"] for d in decoded],
                        "start": _date_str(int(row[1][0]), int(row[1][1]), int(row[1][2]), float(row[1][3])) if len(row) > 1 else None,
                        "end": _date_str(int(row[2][0]), int(row[2][1]), int(row[2][2]), float(row[2][3])) if len(row) > 2 else None,
                        "event_tone": _narayana_sign_tone(asc_sign, op, natal),
                    })
            out["running"] = levels
            out["running_depth"] = max([0] + [l.get("level", 0) for l in levels])
        except Exception as e:
            out["running"] = str(e)


    try:
        with _quiet():
            d9 = narayana.narayana_dhasa_for_divisional_chart(
                dob, tob, place, years=1, months=1, sixty_hours=1,
                divisional_chart_factor=9, chart_method=1)
        tl9 = []
        if isinstance(d9, (list, tuple)):
            for row in d9:
                if isinstance(row, (list, tuple)) and len(row) >= 2:
                    try:
                        maha = _decode_sign(row[0][0]); antar = _decode_sign(row[0][1])
                        tl9.append({
                            "maha_sign": maha["sign"], "maha_lord": maha["lord"],
                            "antar_sign": antar["sign"], "antar_lord": antar["lord"],
                            "start": _date_str(int(row[1][0]), int(row[1][1]), int(row[1][2]), float(row[1][3])),
                            "duration_years": round(float(row[2]), 3),
                        })
                    except Exception:
                        pass
        out["divisional_narayana_D9"] = {
            "antardasha_timeline": tl9,
            "note": ("Narayana dasha computed on the D9 (navamsa) chart — the Jaimini "
                     "marriage/dharma layer. Corroborates the D1 Narayana event reading; "
                     "does not replace it."),
        }
    except Exception as e:
        out["divisional_narayana_D9"] = {"__error__": str(e)}

    out["method"] = ("Narayana is a Jaimini RASI dasha: each period is a SIGN, so its "
                     "meaning is the HOUSE that sign occupies from the lagna + the sign's "
                     "lord + rashi drishti. Use it primarily for EVENTS (marriage, job, "
                     "move, gain/loss) and read Vimsottari for emotional TONE; the two "
                     "complement each other.")
    out["rashi_drishti_rules"] = RASHI_DRISHTI_RULES
    return out


def build_rasi_dasha_interpretation(env, h, jd, place, planet_positions):
    """Decode the other Jaimini / rasi dashas (chara, sudasa, shoola, drig,
 kendradhi_rasi) into sign-lords + event-tone so they corroborate the Narayana read."""
    out = {}
    natal = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(natal[LAGNA])
    raw = _cached_all_dashas(env, h, jd, place, planet_positions)
    for sys_name in ("chara", "sudasa", "shoola", "drig", "kendradhi_rasi",
                     "karaka_kendraadhi", "lagna_kendraadhi"):
        data = raw.get(sys_name)
        if not isinstance(data, (list, tuple)):
            out[sys_name] = {"__error__": "no usable timeline"}
            continue
        decoded = []
        for row in data:
            try:
                ids = row[0]
                st = None
                if len(row) > 1 and isinstance(row[1], (list, tuple)) and len(row[1]) >= 4:
                    st = _date_str(int(row[1][0]), int(row[1][1]), int(row[1][2]), float(row[1][3]))
                op = int(ids[-1]) % 12
                decoded.append({
                    "chain": [RAASI_NAMES[int(x) % 12] + "(" + SIGN_LORDS[int(x) % 12] + ")" for x in ids],
                    "start": st,
                    "event_tone": _narayana_sign_tone(asc_sign, op, natal),
                })
            except Exception:
                pass
        out[sys_name] = decoded
    out["note"] = ("These rasi dashas (chara/sudasa/shoola/drig/kendradhi) each use a "
                   "different progression, so their period boundaries differ from Narayana. "
                   "Interpret the operative sign as the house it occupies + its lord + rashi "
                   "drishti. Use them to CORROBORATE the Narayana event reading, not as a "
                   "separate authority when they disagree.")
    return out


def build_ashtakavarga(env, h, jd, place, planet_positions):
    utils = env["utils"]
    ashtakavarga = env["ashtakavarga"]
    out = {}
    def s(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}


    h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
    try:
        out["houses"] = h2p
        res = ashtakavarga.get_ashtaka_varga(h2p)

        out["binna_ashtakavarga"] = res[0]
        out["samudhaya_ashtakavarga"] = res[1]
        out["prastara_ashtakavarga"] = res[2]


        try:
            _sav = [int(x) for x in res[1]]
            _lagna_sign = _sign_of_long(_planetary_longitude(planet_positions)[LAGNA])
            out["samudhaya_by_sign"] = {RAASI_NAMES[i]: _sav[i] for i in range(12)}
            out["samudhaya_by_house"] = {("H%d" % hh): _sav[(_lagna_sign + hh - 1) % 12]
                                         for hh in range(1, 13)}


            out["binna_by_sign"] = {
                (BAV_ROW_NAMES[pi] if pi < len(BAV_ROW_NAMES) else f"Row_{pi}"):
                    {RAASI_NAMES[i]: int(v) for i, v in enumerate(row)}
                for pi, row in enumerate(res[0])}
            out["bindu_labels_note"] = (
                "binna rows follow PyJHora's BAV "
                "order (get_ashtaka_varga docstring '0=Sun..7=Lagnam'): index 0 = "
                "Sun, then Moon, Mars, Mercury, Jupiter, Venus, Saturn, and index 7 "
                "= LAGNA — the ascendant's own BAV row. The previous label used "
                "PLANET_NAMES[7] = 'Rahu', mislabeling the Lagna row (Rahu/Ketu have "
                "NO BAV rows). samudhaya index 0 = Aries. *_by_house uses whole-sign "
                "houses counted from the lagna sign.")
        except Exception:
            pass  
    except Exception as e:
        out["__error__"] = str(e)
    return out


CURATED_YOGAS = ["adhi_yoga", "amala_yoga", "anaphaa_yoga", "gaja_kesari_yoga",
                 "guru_mangala_yoga", "chandra_mangala_yoga", "parvata_yoga",
                 "kahala_yoga", "sarala_yoga", "sarpa_yoga", "matsya_yoga",
                 "kalanidhi_yoga", "hara_yoga", "vipareeta_raja_yoga",
                 "asubha_yoga", "lakshmi_yoga",


                 "ruchaka_yoga", "bhadra_yoga", "hamsa_yoga", "maalavya_yoga",
                 "sasa_yoga",                      
                 "kemadruma_yoga",                 
                 "sunaphaa_yoga", "duradhara_yoga",  
                 "vesi_yoga", "vosi_yoga", "ubhayachara_yoga",  
                 "saraswathi_yoga"]


def _yoga_present(result):
    """Normalize a yoga check to present/absent + details.

 lists/tuples longer than 1 used to be returned RAW (not a bool).
 JSON then stored e.g. [True, 'Jupiter in 10th'] — some AIs read that as
 present, others as 'not a flag, skip'. The curated `yogas.*` keys keep their
 historical shape (bool / dict / list) for parity; `verdicts.by_name` is the
 single boolean ledger every reader MUST cite.
 """
    if isinstance(result, bool):
        return result
    if isinstance(result, (list, tuple)):
        return bool(result) if len(result) == 1 else result
    if isinstance(result, dict):
        return result
    return result


def _verdict_from_value(val):
    """Coerce any yoga/dosha payload into {present: true|false|null, status, ...}."""
    if val is None:
        return {"present": None, "status": "unknown", "reason": "null"}
    if isinstance(val, dict):
        if "__error__" in val or "__note__" in val and "requires" in str(val.get("__note__", "")).lower() and "present" not in val:
            if "__error__" in val:
                return {"present": None, "status": "error", "error": str(val["__error__"])[:200]}
        if "present" in val:
            p = val["present"]
            if p is None:
                return {"present": None, "status": "unknown"}
            p, valid = (p, True) if isinstance(p, bool) else _json_coerce(p)
            if not valid or not isinstance(p, bool):
                return {"present": None, "status": "unknown", "reason": "non-boolean verdict"}
            extra = {k: v for k, v in val.items() if k not in ("present",)}
            out = {"present": p, "status": "present" if p else "absent"}
            if extra:
                out["evidence"] = extra
            return out
        if "__error__" in val:
            return {"present": None, "status": "error", "error": str(val["__error__"])[:200]}


        return {"present": None, "status": "unknown", "evidence": val}
    if isinstance(val, bool):
        return {"present": val, "status": "present" if val else "absent"}
    if isinstance(val, (list, tuple)):
        if not val:
            return {"present": False, "status": "absent"}

        if len(val) >= 1 and isinstance(val[0], bool):
            p = bool(val[0])
            out = {"present": p, "status": "present" if p else "absent"}
            if len(val) > 1 and val[1] is not None:
                out["evidence"] = val[1]
            return out
        return {"present": None, "status": "unknown", "evidence": list(val)}
    if isinstance(val, str):
        low = val.lower()
        if any(m in val for m in ("__error__", "Traceback", "TypeError:", "ValueError:",
                                  "AttributeError:", "not available")):
            return {"present": None, "status": "error", "error": val[:200]}
        if "there is no" in low or "not present" in low:
            return {"present": False, "status": "absent", "evidence": val[:200]}
        return {"present": None, "status": "unknown", "raw": val[:200]}
    normalized, valid = _json_coerce(val)
    if valid and isinstance(normalized, bool):
        return {"present": normalized, "status": "present" if normalized else "absent"}
    return {"present": None, "status": "unknown", "raw": str(val)[:120]}


def _yoga_arg_pool(env, jd, place, planet_positions):
    """Build the named-argument pool used to bind yoga predicates safely.
    Predicates in the pinned source accept different combinations of planetary
    positions, birth-calendar flags, gender, Julian day, and place. Binding by name
    avoids positional type confusion; unsupported calls surface as unavailable
    values rather than being assigned a verdict."""
    pool = {"planet_positions": planet_positions, "chart_1d": planet_positions,
            "planet_positions_rasi": planet_positions, "pp_rasi": planet_positions,
            "jd": jd, "jd_at_dob": jd, "place": place, "place_as_tuple": place}


    _gender = env.get("_gender")
    pool["gender"] = None if _gender is None else int(_gender)
    try:
        with _quiet():
            _d9 = env["charts"].divisional_chart(jd, place, divisional_chart_factor=9)
        if _d9:
            for _k in ("planet_positions_navamsa", "pp_navamsa", "navamsa_chart", "navamsa"):
                pool[_k] = _d9
    except Exception:
        pass
    try:
        _t = env["drik"].tithi(jd, place)
        _ti = int(_t[0]) if isinstance(_t, (list, tuple)) else int(_t)
        pool["is_shukla_paksha"] = bool(1 <= (_ti % 30 or 30) <= 15)
    except Exception:
        pass
    try:
        _drik = env["drik"]
        def _jd_of(x):


            if isinstance(x, (int, float)) and not isinstance(x, bool) \
                    and 2000000 < float(x) < 3000000:
                return float(x)
            if isinstance(x, (list, tuple)):
                for it in x:
                    v = _jd_of(it)
                    if v is not None:
                        return v
            return None
        with _quiet():
            _srj = _jd_of(getattr(_drik, "sunrise", None) and _drik.sunrise(jd, place))
            _ssj = _jd_of(getattr(_drik, "sunset", None) and _drik.sunset(jd, place))


        _is_night = None
        try:
            _fn_night = getattr(env["drik"], "is_night_birth", None)
            if _fn_night is not None:
                with _quiet():
                    _is_night = bool(_fn_night(jd, place))
        except Exception:
            _is_night = None
        if _is_night is None and _srj and _ssj:
            _is_night = not bool(_srj <= jd <= _ssj)
        if _is_night is not None:
            pool["is_daytime_birth"] = not _is_night


            pool["is_night_birth"] = _is_night
            pool["is_nighttime_birth"] = _is_night
    except Exception:
        pass
    return pool


def _yoga_bind_kwargs(fn, pool):
    """Bind fn's NAMED parameters from pool → (kwargs, missing_names).

 missing_names lists REQUIRED positional parameters the pool cannot supply —
 the caller decides to skip or record an honest __error__ (never guess)."""
    import inspect as _insp
    kwargs, missing = {}, []
    for pn, p in _insp.signature(fn).parameters.items():
        if pn == "gender" and pool.get("gender") is None:
            missing.append("gender (unspecified)")
            continue
        if pn in pool:
            kwargs[pn] = pool[pn]
        elif p.default is _insp.Parameter.empty and p.kind in (
                _insp.Parameter.POSITIONAL_ONLY,
                _insp.Parameter.POSITIONAL_OR_KEYWORD):
            missing.append(pn)
    return kwargs, missing


def build_yogas(env, h, jd, place, planet_positions):
    yoga = env["yoga"]
    out = {}
    _cap = {"curated_listed": len(CURATED_YOGAS), "discovered": 0, "executed": 0,
            "errored": 0, "present": 0, "absent_in_this_build": []}
    _pool_cache = None
    for name in CURATED_YOGAS:
        fn = getattr(yoga, name + "_from_planet_positions", None)
        if fn is None:
            fn = getattr(yoga, name, None)
        if fn:
            _cap["discovered"] += 1
            try:
                with _quiet():
                    _res = fn(planet_positions)      
                _r = _yoga_present(_res)
            except TypeError:


                try:
                    if _pool_cache is None:
                        _pool_cache = _yoga_arg_pool(env, jd, place, planet_positions)
                    _kw, _missing = _yoga_bind_kwargs(fn, _pool_cache)
                    if _missing:
                        _r = {"__error__": "requires unavailable inputs: "
                              + ",".join(_missing[:4])}
                    else:
                        with _quiet():
                            _r = _yoga_present(fn(**_kw))
                except Exception as e2:
                    _r = {"__error__": str(e2)}
            except Exception as e:
                _r = {"__error__": str(e)}
            out[name] = _r
            if isinstance(_r, dict) and "__error__" in _r:
                _cap["errored"] += 1
            else:
                _cap["executed"] += 1
                if _r:
                    _cap["present"] += 1
        else:
            _cap["absent_in_this_build"].append(name)


    try:
        longs = _planetary_longitude(planet_positions)
        comp = {}
        sun_sign = _sign_of_long(longs["Sun"])
        merc_sign = _sign_of_long(longs["Mercury"])
        comp["budhaditya_yoga"] = {
            "present": sun_sign == merc_sign,
            "definition": ("Sun and Mercury in the same sign (classical Budhaditya). "
                           "Combustion of Mercury is reported separately in planet_flags."),
            "sun_sign": RAASI_NAMES[sun_sign], "mercury_sign": RAASI_NAMES[merc_sign]}
        lagna_sign = _sign_of_long(longs[LAGNA])
        moon_sign = _sign_of_long(longs["Moon"])
        NAT_BENEFICS = ("Jupiter", "Venus", "Mercury")   
        NAT_MALEFICS = ("Sun", "Mars", "Saturn", "Rahu", "Ketu")  
        def _occ(ref_sign, offset):
            sg = (ref_sign + offset) % 12
            return [p for p in PLANET_ORDER if p in longs and _sign_of_long(longs[p]) == sg]
        for ref_name, ref_sign in (("from_lagna", lagna_sign), ("from_moon", moon_sign)):
            h2, h12 = _occ(ref_sign, 1), _occ(ref_sign, -1)
            comp["subha_kartari_" + ref_name] = {
                "present": bool(h2) and bool(h12) and
                           all(p in NAT_BENEFICS for p in h2 + h12),
                "definition": ("natural benefics (Jupiter/Venus/Mercury) in BOTH the 2nd and "
                               "12th %s, with no natural malefic in either — the reference is "
                               "hemmed by benefics" % ref_name.replace("_", " ")),
                "house2_occupants": h2, "house12_occupants": h12}
            comp["paapa_kartari_" + ref_name] = {
                "present": bool(h2) and bool(h12) and
                           all(p in NAT_MALEFICS for p in h2 + h12),
                "definition": ("natural malefics (Sun/Mars/Saturn/Rahu/Ketu) in BOTH the 2nd "
                               "and 12th %s — the reference is hemmed by malefics"
                               % ref_name.replace("_", " ")),
                "house2_occupants": h2, "house12_occupants": h12}
        comp["__note__"] = ("wrapper-computed (no PyJHora predicate exists for these); "
                            "natural-benefic list treats Mercury as benefic unconditionally "
                            "and the nodes as malefics — strict texts make Mercury "
                            "conditional on associates; read house*_occupants to judge.")
        out["computed_yogas"] = comp
        _cap["computed_by_wrapper"] = len([k for k in comp if not k.startswith("__")])
    except Exception as e:
        out["computed_yogas"] = {"__error__": str(e)}

    out["__capability__"] = _cap
    return out


def build_yogas_all(env, h, jd, place, planet_positions):
    """Dynamically discover and run every PyJHora `*_from_planet_positions` yoga predicate.

 PyJHora exposes ~240 yoga-predicate functions. This runs each and reports ONLY those
 that are present (truthy), plus a count of how many were checked, so the output stays
 compact and readable while giving near-complete yoga coverage. Opt-in (`yogas_all`).
 """
    yoga = env["yoga"]
    out = {}
    present = {}
    absent = []
    checked = 0
    errors = 0
    error_examples = []
    skipped = 0
    skipped_examples = []


    _pool = _yoga_arg_pool(env, jd, place, planet_positions)


    if not hasattr(yoga, "planet_positions"):
        _apply_compat_patch(
            yoga, "planet_positions", planet_positions,
            reason="5.0-dev internal yoga _calculation bodies reference a bare global "
                   "'planet_positions' that was never defined (NameError, e.g. "
                   "_matrudeerghayur_yoga_197); bound to this chart's D1 positions "
                   "for the run, restored on exit")
    for fn_name in dir(yoga):
        if not fn_name.endswith("_from_planet_positions"):
            continue
        fn = getattr(yoga, fn_name, None)
        if not callable(fn):
            continue
        checked += 1
        base = fn_name.replace("_from_planet_positions", "")
        res = None
        try:
            with _quiet():
                res = fn(planet_positions)          
        except TypeError:


            try:
                kwargs, missing = _yoga_bind_kwargs(fn, _pool)
                if missing:
                    skipped += 1
                    if len(skipped_examples) < 25:
                        skipped_examples.append([base, "requires unavailable inputs: "
                                                 + ",".join(missing[:4])])
                    continue
                with _quiet():
                    res = fn(**kwargs)
            except Exception as e2:
                errors += 1
                if len(error_examples) < 30:
                    error_examples.append([base, str(e2)[:100]])
                continue
        except Exception as e:
            errors += 1
            if len(error_examples) < 30:
                error_examples.append([base, str(e)[:100]])
            continue
        try:
            if isinstance(res, bool):
                if res:
                    present[base] = True
                else:
                    absent.append(base)
            elif res:
                present[base] = _yoga_present(res)
            else:
                absent.append(base)
        except Exception:
            pass
    out["yogas_present"] = present
    out["yogas_absent"] = absent
    out["counts"] = {"checked": checked, "present": len(present), "absent": len(absent),
                     "errors": errors,
                     "skipped_requires_unavailable_inputs": skipped}
    out["error_examples"] = error_examples
    out["skipped_examples"] = skipped_examples
    out["_note"] = (
        "the yoga module received a temporary module-global "
        "`planet_positions` (this chart's D1 positions) via the compat-patch "
        "framework — it resolves upstream NameErrors where 5.0-dev internal "
        "_calculation bodies reference a bare `planet_positions` global that was "
        "never defined (e.g. _matrudeerghayur_yoga_197_calculation). Restored at "
        "the end of the chart run; reported in __meta__.compatibility_patches.")
    out["__capability__"] = {
        "note": ("capability report: every *_from_planet_positions predicate in the "
                 "installed PyJHora was DISCOVERED (checked) and either EXECUTED via its exact "
                 "signature (5.0 predicates bind named inputs from a verified pool: D1/D9 "
                 "positions, tithi-paksha, day/night) or SKIPPED with the missing input names "
                 "listed. Nothing is guessed; skipped/errors are enumerated, never hidden."),
        "discovered_and_called": checked,
        "executed": checked - skipped - errors,
        "skipped_requires_unavailable_inputs": skipped,
        "errored": errors,
        "present_in_this_chart": len(present),
        "absent_in_this_chart": len(absent),
        "_note": ("yogas_absent lists every executed predicate that returned false/empty — missing from yogas_present is NOT the same as unevaluated."),
    }
    return out


def build_raja_yogas(env, h, jd, place, planet_positions):
    raja_yoga = env["raja_yoga"]
    out = {}
    def s(fn, *a, **k):
        try: return fn(*a, **k)
        except Exception as e: return {"__error__": str(e)}
    ry = raja_yoga
    try:
        with _quiet():
            out["raja_yoga_details"] = ry.get_raja_yoga_details(jd, place)
    except Exception as e:
        out["raja_yoga_details"] = str(e)
    try:
        out["raja_yoga_pairs"] = s(ry.get_raja_yoga_pairs_from_planet_positions, planet_positions)
    except Exception as e:
        out["raja_yoga_pairs"] = str(e)


    try:
        utils = env["utils"]
        with _quiet():
            h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
            pairs = ry.get_raja_yoga_pairs(h2p)
        decoded_pairs = []
        for pr in pairs or []:
            try:
                p1, p2 = int(pr[0]), int(pr[1])
                row = {"planets": [_decode_planet_id(p1), _decode_planet_id(p2)]}
                for lab, fn in (("neecha_bhanga_raja_yoga",
                                 getattr(ry, "neecha_bhanga_raja_yoga_from_planet_positions", None)),
                                ("vipareetha_raja_yoga",
                                 getattr(ry, "vipareetha_raja_yoga_from_planet_positions", None)),
                                ("dharma_karmadhipati_raja_yoga",
                                 getattr(ry, "dharma_karmadhipati_raja_yoga_from_planet_positions", None))):
                    if fn is None:
                        continue
                    try:
                        with _quiet():
                            r = fn(planet_positions, p1, p2)
                        if isinstance(r, tuple) and len(r) == 2:
                            row[lab] = {"present": bool(r[0]), "detail": r[1]}
                        else:
                            row[lab] = {"present": bool(r), "detail": None}
                    except Exception as e2:
                        row[lab] = {"__error__": str(e2)}
                decoded_pairs.append(row)
            except Exception:
                decoded_pairs.append(pr)
        out["raja_yoga_pair_checks"] = decoded_pairs
    except Exception as e:
        out["raja_yoga_pair_checks"] = str(e)


    for i in (1, 2, 3):
        fn = getattr(ry, f"check_other_raja_yoga_{i}", None)
        if fn is None:
            continue
        try:
            with _quiet():
                out[f"other_raja_yoga_{i}"] = fn(jd, place)
        except Exception as e:
            out[f"other_raja_yoga_{i}"] = {"__error__": f"{e} (PyJHora-internal in this build)"}


    try:
        with _quiet():
            _all = ry.get_raja_yoga_details_for_all_charts(jd, place)

        _counts = None
        if isinstance(_all, (tuple, list)) and _all and isinstance(_all[0], dict):
            _counts = [x for x in _all[1:] if isinstance(x, int)]
            _all = _all[0]
        summary = {}
        if isinstance(_all, dict):
            for yoga_name, rows in _all.items():
                try:
                    hits = []
                    for r in rows or []:
                        txt = str(r)
                        if "Raja Yoga Pairs" in txt or "Pairs:" in txt:
                            hits.append(_strip_html(txt).strip())
                    if hits:
                        summary[str(yoga_name)] = hits
                except Exception:
                    continue
        if _counts and len(_counts) >= 2:
            out["raja_yogas_all_charts_scan_info"] = {
                "yoga_categories_with_results": _counts[0],
                "total_chart_scans": _counts[1],
            }
        out["raja_yogas_all_charts_pairs"] = summary
        out["raja_yogas_all_charts_note"] = (
            "Pair-summary lines from get_raja_yoga_details_for_all_charts (D1..D12 scan). "
            "Empty dict = no raja-yoga pairs found in any divisional chart.")
    except Exception as e:
        out["raja_yogas_all_charts_pairs"] = str(e)


    try:
        _utils21 = env["utils"]
        _p_to_h21 = _utils21.get_planet_house_dictionary_from_planet_positions(planet_positions)
        _names21 = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn",
                    "Rahu", "Ketu"]
        _fns21 = {
            "dharma_karmadhipati_raja_yoga": ry.dharma_karmadhipati_raja_yoga,
            "neecha_bhanga_raja_yoga": ry.neecha_bhanga_raja_yoga,
            "vipareetha_raja_yoga": ry.vipareetha_raja_yoga,
        }
        _rj = {}
        for _fname21, _fn21 in _fns21.items():
            if _fn21 is None:
                continue
            _hits21, _errs21 = [], 0
            for _a21 in range(9):
                for _b21 in range(_a21 + 1, 9):
                    try:
                        with _quiet():
                            _r21 = _fn21(_p_to_h21, _a21, _b21)
                        if _r21:
                            _hits21.append({"pair": "%s-%s" % (_names21[_a21], _names21[_b21]),
                                            "planets": [_names21[_a21], _names21[_b21]],
                                            "note": "predicate true for this ordered pair"})
                    except Exception:
                        _errs21 += 1
            _rj[_fname21] = {
                "present_pairs": _hits21,
                "pairs_checked": 36, "errors": _errs21,
                "__note__": ("all 36 graha pairs tested with raja_yoga.%s(p_to_h, "
                             "p1, p2); present_pairs lists every hit. The canonical reading "
                             "pair for dharma_karmadhipati is (9th lord, 10th lord) — check "
                             "house_vars.house_groups.lords_of_* to identify them, then look "
                             "their pair up here." % _fname21)}
        out["named_raja_yoga_predicates"] = _rj
    except Exception as e:
        out["named_raja_yoga_predicates"] = {"__error__": str(e)}
    return out


def build_transits(env, h, jd, place, natal_planet_positions, transit_jd,
                   compute_conjunctions=True, compute_events=True):
    """Transit positions of the 9 grahas at transit_jd vs natal (signs, houses, sarvashtakavarga).

 `compute_conjunctions` toggles the (expensive) all-pair next-conjunction search.
 `compute_events` toggles the per-planet retrograde/stationary/entry event-date search.
 """
    _compute_conjunctions = compute_conjunctions
    _compute_events = compute_events
    utils = env["utils"]
    charts = env["charts"]
    try:
        transits = charts.rasi_chart(transit_jd, place)
    except Exception as e:
        return {"__error__": str(e)}
    trans_long = _planetary_longitude(transits)
    natal_long = _planetary_longitude(natal_planet_positions)
    asc_sign = _sign_of_long(natal_long[LAGNA])


    sava = None
    prastara = None
    try:
        h2p = utils.get_house_planet_list_from_planet_positions(natal_planet_positions)
        res = env["ashtakavarga"].get_ashtaka_varga(h2p)
        sava = res[1]   
        try:


            prastara = res[2]
        except Exception:
            prastara = None
    except Exception:
        sava = None


    try:
        from jhora import utils as _u
        _y, _m, _d, _hh = _u.jd_to_gregorian(transit_jd)
        out = {"date": f"{int(_y):04d}-{int(_m):02d}-{int(_d):02d}"}
    except Exception:
        out = {"date": None}


    try:
        moon_sign = _sign_of_long(natal_long["Moon"])
        sat_sign = _sign_of_long(trans_long["Saturn"])
        jup_sign = _sign_of_long(trans_long["Jupiter"])
        sat_h = _house_number(moon_sign, sat_sign)   
        jup_h = _house_number(moon_sign, jup_sign)
        SADE = {12: "phase_1_rising (Saturn in the 12th from the natal Moon)",
                1: "phase_2_peak (Saturn in the 1st from the natal Moon — over the Moon)",
                2: "phase_3_setting (Saturn in the 2nd from the natal Moon)"}
        out["saturn_gochara_from_natal_moon"] = {
            "natal_moon_sign": RAASI_NAMES[moon_sign],
            "transit_saturn_sign": RAASI_NAMES[sat_sign],
            "house_from_natal_moon": sat_h,
            "sade_sati": sat_h in (12, 1, 2),
            "sade_sati_phase": SADE.get(sat_h),
            "ashtama_shani": sat_h == 8,
            "kantaka_shani": sat_h in (4, 7, 10),


            "ardhashtama_shani_4th_from_moon": sat_h == 4,
            "panchama_shani_5th_from_moon": sat_h == 5,
            "conventions": ("Sade Sati = Saturn transiting the 12th/1st/2nd from the NATAL "
                            "MOON (rising/peak/setting phases). Ashtama Shani = 8th. Kantaka "
                            "(thorn) = 4th/7th/10th per common usage. Ardhashtama ('half of "
                            "the 8th') = 4th from the natal Moon — it coincides with Kantaka "
                            "and is classically rated about half as severe as Ashtama. "
                            "Saturn in the 5th (Panchama) is flagged separately and is not "
                            "ardhashtama. house_from_natal_moon is the authoritative number."),
        }
        out["jupiter_gochara_from_natal_moon"] = {
            "natal_moon_sign": RAASI_NAMES[moon_sign],
            "transit_jupiter_sign": RAASI_NAMES[jup_sign],
            "house_from_natal_moon": jup_h,
            "auspicious_house": jup_h in (2, 5, 7, 9, 11),
            "conventions": ("Jupiter transiting the 2nd/5th/7th/9th/11th from the natal Moon "
                            "is conventionally auspicious (some texts add the 4th); the "
                            "8th/12th are conventionally difficult."),
        }
    except Exception as e:
        out["saturn_gochara_from_natal_moon"] = {"__error__": str(e)}
    rows = []
    for p in PLANET_ORDER:
        tl = trans_long.get(p); nl = natal_long.get(p)
        if tl is None or nl is None:
            continue
        ts = _sign_of_long(tl); ns = _sign_of_long(nl)
        row = {
            "planet": p,
            "transit_sign": RAASI_NAMES[ts],
            "transit_sign_index": ts,
            "transit_house_from_lagna": _house_number(asc_sign, ts),
            "transit_house_from_moon": (_house_number(_sign_of_long(natal_long["Moon"]), ts)),
            "natal_sign": RAASI_NAMES[ns],
            "natal_house": _house_number(asc_sign, ns),
        }
        if sava:
            row["sarvashtakavarga_bindus_at_transit_sign"] = int(sava[ts])


        if prastara and p in KAKSHYA_ROW_IDS:
            try:
                _kd = _deg_in_sign(tl)
                _ki = min(7, int(_kd / KAKSHYA_SPAN_DEG))
                _kl = KAKSHYA_LORDS[_ki]
                _bindu = int(prastara[KAKSHYA_ROW_IDS[p]][KAKSHYA_ROW_IDS[_kl]][ts])
                row["kakshya"] = {
                    "kakshya_number": _ki + 1,
                    "span_in_sign_deg": [round(_ki * KAKSHYA_SPAN_DEG, 4),
                                         round((_ki + 1) * KAKSHYA_SPAN_DEG, 4)],
                    "kakshya_lord": _kl,
                    "natal_bindu_from_kakshya_lord_at_transit_sign": _bindu,
                    "favorable": bool(_bindu == 1),
                }
            except Exception as _ke:
                row["kakshya"] = {"__error__": str(_ke)}

        try:
            with _quiet():
                _ss = env["drik"].get_planet_speed_sign(transit_jd, place, _planet_id(p))
            row["motion_at_transit_date"] = _motion_word(_ss)
        except Exception:
            row["motion_at_transit_date"] = "__error__"
        rows.append(row)
    out["transits"] = rows
    out["kakshya_transits_note"] = (
        "each transits[] row for Sun..Saturn carries a "
        "kakshya block — the 3d45m sub-sign division of the transit sign, whose "
        "lords from 0 deg are Saturn, Jupiter, Mars, Sun, Venus, Mercury, Moon, "
        "Lagna. Classical rule: the kakshya is FAVORABLE for the transiting planet "
        "iff the kakshya lord contributed a bindu to that sign in the transiting "
        "planet's OWN natal prastara/BAV row "
        "(natal_bindu_from_kakshya_lord_at_transit_sign = 1). Rahu/Ketu rows have no "
        "kakshya block — the nodes have no BAV row. Wrapper-computed (no PyJHora "
        "kakshya API exists); doctrine web-verified across five independent sources.")


    try:
        with _quiet():
            _ls = charts.lattha_stars_planets(natal_planet_positions)
        _stars28 = None
        try:
            _stars28 = env["utils"].get_nakshathra_list_with_abhijith()
        except Exception:
            _stars28 = None
        def _nak_name(n):


            n = int(n)
            if _stars28 and 1 <= n <= len(_stars28):
                i = n - 1
                if i < 20:
                    return NAKSHATRAS[i]
                if i == 20:
                    return "Abhijit"
                return NAKSHATRAS[i - 1]
            return NAKSHATRAS[(n - 1) % 27]
        dec = {}
        for i, pair in enumerate(_ls or []):
            if i >= len(PLANET_ORDER):
                break
            try:
                dec[PLANET_ORDER[i]] = {"latta_star_1": _nak_name(pair[0]),
                                        "latta_star_2": _nak_name(pair[1]),
                                        "raw_indices": [int(pair[0]), int(pair[1])]}
            except Exception:
                continue
        out["latta_stars"] = dec
        out["latta_stars_note"] = ("Per natal planet: the two nakshatras whose lunar transit "
                                   "afflicts that planet (classical latta-star rule).")
    except Exception as e:
        out["latta_stars"] = str(e)


    try:
        with _quiet():
            _tr = env["drik"].planets_in_retrograde(transit_jd, place)
        out["transit_retrograde"] = _decode_planet_id_list(_tr)
    except Exception:
        try:
            out["transit_retrograde"] = _decode_planet_id_list(charts.planets_in_retrograde(transits))
        except Exception as e:
            out["transit_retrograde"] = str(e)
    try:
        _tppl = _planetary_longitude(transits)
        _tsun = _tppl.get("Sun")
        _tret = {str(x) for x in out.get("transit_retrograde", ())} \
            if isinstance(out.get("transit_retrograde"), (list, tuple)) else set()
        _tlib = {str(x) for x in _decode_planet_id_list(charts.planets_in_combustion(transits))}
        out["transit_combust"] = [
            _pn for _pn in PLANET_ORDER
            if _evaluate_combustion(_pn, _tppl.get(_pn), _tsun, _pn in _tret,
                                    library_is_combust=(_pn in _tlib)).get("is_combust") is True
        ]
        out["transit_library_combust"] = sorted(_tlib)
    except Exception as e:
        out["transit_combust"] = {"__error__": str(e)}

    drik = env["drik"]
    def ev(field, fn, *a, **k):
        if not fn:
            return
        try:
            with _quiet():
                out[field] = fn(*a, **k)
        except Exception as e:
            out[field] = str(e)
    ev("planets_in_retrograde", getattr(drik, "planets_in_retrograde", None), transit_jd, place)
    ev("planets_in_stationary", getattr(drik, "planets_in_stationary", None), transit_jd, place)
    ev("planets_speed_info", getattr(drik, "planets_speed_info", None), transit_jd, place)
    if _compute_events:
        ev("planet_retrograde_dates", None)  
        retro = {}
        ddate = getattr(drik, "Date", None)
        tdate = ddate(*_jd_to_ymd(transit_jd)) if ddate else None
        for p in PLANET_ORDER:
            pid = _planet_id(p)
            if pid is None:
                continue
            for field, fn, args in (
                    ("next_retrograde_change", getattr(drik, "next_planet_retrograde_change_date", None),
                     (pid, tdate, place)),
                    ("stationary_duration", getattr(drik, "next_planet_stationary_duration", None),
                     (pid, transit_jd, place))):
                try:
                    with _quiet():
                        retro.setdefault(p, {})[field] = fn(*args)
                except Exception as e:
                    retro.setdefault(p, {})[field] = str(e)
            for field, fn in (("next_entry", getattr(drik, "next_planet_entry_date", None)),
                              ("prev_entry", getattr(drik, "previous_planet_entry_date", None))):
                try:
                    with _quiet():
                        retro.setdefault(p, {})[field] = fn(pid, transit_jd, place)[0] if fn else None
                except Exception as e:
                    retro.setdefault(p, {})[field] = str(e)
        out["transit_events"] = retro

        ev("next_ascendant_entry", getattr(drik, "next_ascendant_entry_date", None), transit_jd, place)
        ev("prev_ascendant_entry", getattr(drik, "previous_ascendant_entry_date", None), transit_jd, place)
    conj = {}
    if _compute_conjunctions:
        for i in range(len(PLANET_ORDER)):
            for j in range(i + 1, len(PLANET_ORDER)):
                a, b = _planet_id(PLANET_ORDER[i]), _planet_id(PLANET_ORDER[j])
                if a is None or b is None:
                    continue
                if {PLANET_ORDER[i], PLANET_ORDER[j]} == {"Rahu", "Ketu"}:
                    conj["Rahu_Ketu"] = {"skipped": True,
                                         "reason": "Rahu and Ketu do not conjoin"}
                    continue
                try:
                    with _quiet():
                        _nc = drik.next_conjunction_of_planet_pair(transit_jd, place, a, b)
                    if _nc is None:
                        conj[f"{PLANET_ORDER[i]}_{PLANET_ORDER[j]}"] = {"skipped": True,
                                                                       "reason": "library returned None"}
                    else:
                        conj[f"{PLANET_ORDER[i]}_{PLANET_ORDER[j]}"] = _decode_when(_nc)
                except Exception as e:
                    conj[f"{PLANET_ORDER[i]}_{PLANET_ORDER[j]}"] = {"__error__": str(e)}
        out["next_conjunctions"] = conj


        prevc = {}
        for i in range(len(PLANET_ORDER)):
            for j in range(i + 1, len(PLANET_ORDER)):
                a, b = _planet_id(PLANET_ORDER[i]), _planet_id(PLANET_ORDER[j])
                if a is None or b is None:
                    continue
                if {PLANET_ORDER[i], PLANET_ORDER[j]} == {"Rahu", "Ketu"}:
                    prevc["Rahu_Ketu"] = {"skipped": True,
                                          "reason": "Rahu and Ketu do not conjoin"}
                    continue
                try:
                    with _quiet():
                        _r = drik.previous_conjunction_of_planet_pair(
                            transit_jd, place, a, b)
                    prevc[f"{PLANET_ORDER[i]}_{PLANET_ORDER[j]}"] = _decode_when(_r)
                except Exception as e:
                    prevc[f"{PLANET_ORDER[i]}_{PLANET_ORDER[j]}"] = {"__error__": str(e)}
        out["previous_conjunctions"] = prevc

        try:
            _d9e = {}
            for p in PLANET_ORDER:
                pid = _planet_id(p)
                if pid is None:
                    continue
                try:
                    with _quiet():
                        _r = env["charts"].next_planet_entry_date_divisional_chart(
                            transit_jd, place, pid, divisional_chart_factor=9)
                    _d9e[p] = _decode_when(_r)
                except Exception as e:
                    _d9e[p] = {"__error__": str(e)}
            out["next_D9_sign_entry"] = {
                "by_planet": _d9e,
                "__note__": ("charts.next_planet_entry_date_divisional_chart "
                             "factor=9 — next time each graha changes SIGN in Navamsa.")}
        except Exception as e:
            out["next_D9_sign_entry"] = {"__error__": str(e)}
        try:
            _d9p = {}
            for p in PLANET_ORDER:
                pid = _planet_id(p)
                if pid is None:
                    continue
                try:
                    with _quiet():
                        _r = env["charts"].previous_planet_entry_date_divisional_chart(
                            transit_jd, place, pid, divisional_chart_factor=9)
                    _d9p[p] = _decode_when(_r)
                except Exception as e:
                    _d9p[p] = {"__error__": str(e)}
            out["previous_D9_sign_entry"] = {
                "by_planet": _d9p,
                "__note__": "charts.previous_planet_entry_date_divisional_chart factor=9."}
        except Exception as e:
            out["previous_D9_sign_entry"] = {"__error__": str(e)}
    return out


def _dob(h):
    return (h.Date.year, h.Date.month, h.Date.day)


def _tob(h):
    t = getattr(h, "birth_time", None)


    if isinstance(t, str):
        try:
            parts = [int(float(x)) for x in t.strip().replace(":", " ").split()][:3]
            while len(parts) < 3:
                parts.append(0)
            return tuple(parts)
        except Exception:
            return None
    if isinstance(t, (tuple, list)) and len(t) >= 3:
        return (int(t[0]), int(t[1]), int(t[2]))
    if isinstance(t, (tuple, list)) and len(t) >= 2:
        return (int(t[0]), int(t[1]), 0)
    return None


def _decode_sphuta(res):
    """the sphuta functions return a raw
 [sign_index, degree_in_sign] pair — decode it to the engine's standard structured
 form so downstream readers never have to know the tuple convention.

 the claim that this build's sphutas return other shapes was
 VERIFIED FALSE — all 12 public functions in horoscope/chart/sphuta.py return
 `drik.dasavarga_from_long(...)` = (sign_index, float degree-in-sign), which the pair
 branch below already handles (artifacts decode correctly). Two shapes are
 nonetheless ACCEPTED defensively so a future upstream reshape degrades gracefully:
 * bare scalar 0..360 → treated as ABSOLUTE sidereal longitude
 * [sign, (deg, min, sec)] → DMS second element converted to decimal degrees
 Neither shape occurs in PyJHora 5.0; this is hardening, not a bug fix."""

    if isinstance(res, (int, float)) and not isinstance(res, bool) and 0.0 <= float(res) < 360.0:
        try:
            x = float(res)
            si = int(x // 30) % 12
            return {"sign_index": si, "sign": RAASI_NAMES[si],
                    "sankrit": RAASI_SANKRIT[si],
                    "degree_in_sign": round(x - si * 30.0, 4),
                    "longitude": round(x, 4),
                    "decoded_from": "scalar_longitude"}
        except Exception:
            return res
    if isinstance(res, (list, tuple)) and len(res) == 2:
        try:
            si = int(res[0]) % 12
            second = res[1]

            if isinstance(second, (list, tuple)) and len(second) >= 2:
                parts = [float(p) for p in second[:3]]
                while len(parts) < 3:
                    parts.append(0.0)
                deg = parts[0] + parts[1] / 60.0 + parts[2] / 3600.0
            else:
                deg = float(second)
            return {"sign_index": si, "sign": RAASI_NAMES[si],
                    "sankrit": RAASI_SANKRIT[si],
                    "degree_in_sign": round(deg, 4),
                    "longitude": round(si * 30.0 + deg, 4)}
        except Exception:
            return res
    return res


def _decode_saham(value):
    """parse a saham position string like
 '♎︎Libra 5° 20' 13"' into {sign, sign_index, degree_in_sign, longitude, raw}.
 Unparseable strings keep the raw text with a note — never invented numbers."""
    import re as _re
    raw = _strip_html(str(value))
    si = None
    for i, nm in enumerate(RAASI_NAMES):
        if nm in raw:
            si = i
            break
    deg = None
    m = _re.search(r"(\d+(?:\.\d+)?)\s*°\s*(\d+(?:\.\d+)?)\s*['\u2019\u2032]\s*(\d+(?:\.\d+)?)", raw)
    if m:
        deg = float(m.group(1)) + float(m.group(2)) / 60.0 + float(m.group(3)) / 3600.0
    else:
        m2 = _re.search(r"(\d+(?:\.\d+)?)\s*°\s*(\d+(?:\.\d+)?)", raw)
        if m2:
            deg = float(m2.group(1)) + float(m2.group(2)) / 60.0
    if si is None or deg is None:
        return {"raw": raw, "__note__": "unparsed position string — quote the raw text"}
    return {"sign": RAASI_NAMES[si], "sign_index": si, "sankrit": RAASI_SANKRIT[si],
            "degree_in_sign": round(deg, 4), "longitude": round(si * 30.0 + deg, 4),
            "raw": raw}


def build_sphutas(env, h, jd, place):
    """The 14 classical sphutas (tri, chatur, pancha, prana, deha, mrityu, sookshma-tri,
 beeja, kshetra, tithi, yoga, rahu-tithi, yogi, avayogi) for the D1 chart."""
    sphuta = env["sphuta"]
    drik = env["drik"]
    out = {}
    dob = drik.Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    for name in ["tri_sphuta", "chatur_sphuta", "pancha_sphuta", "prana_sphuta",
                 "deha_sphuta", "mrityu_sphuta", "sookshma_tri_sphuta", "beeja_sphuta",
                 "kshetra_sphuta", "tithi_sphuta", "yoga_sphuta", "rahu_tithi_sphuta",
                 "yogi_sphuta", "avayogi_sphuta"]:
        fn = getattr(sphuta, name, None)
        if not fn:
            continue
        try:
            with _quiet():
                res = fn(dob, tob, place)
            out[name] = ({k: _strip_html(v) for k, v in res.items()}
                         if isinstance(res, dict) else _decode_sphuta(res))
        except Exception as e:
            out[name] = {"__error__": str(e)}


    try:
        _yp11 = out.get("yogi_sphuta") or {}
        _ap11 = out.get("avayogi_sphuta") or {}
        _ylon = _yp11.get("longitude") if isinstance(_yp11, dict) else None
        _alon = _ap11.get("longitude") if isinstance(_ap11, dict) else None
        if _ylon is None:
            out["yogi_avayogi_planets"] = {
                "__error__": "yogi_sphuta longitude unavailable"}
        else:
            _span11 = 360.0 / 27.0
            _ynak_idx = int(_ylon / _span11) % 27
            _ynak, _ypada, _ = _nakshatra_of_long(_ylon)
            _avy_idx = (_ynak_idx + 5) % 27
            _avy_lord = NAKSHATRA_LORDS[_avy_idx % 9]
            _xchk = (NAKSHATRA_LORDS[int(_alon / _span11) % 27 % 9]
                     if _alon is not None else None)
            out["yogi_avayogi_planets"] = {
                "yogi_planet": NAKSHATRA_LORDS[_ynak_idx % 9],
                "yogi_point_longitude": round(_ylon, 4),
                "yogi_point_nakshatra": _ynak,
                "yogi_point_nakshatra_number": _ynak_idx + 1,
                "duplicate_yogi_planet": SIGN_LORDS[_sign_of_long(_ylon)],
                "duplicate_yogi_basis": (
                    "sign lord of %s — the sign containing the YOGI POINT (not the "
                    "yogi planet's placement)" % RAASI_NAMES[_sign_of_long(_ylon)]),
                "avayogi_planet": _avy_lord,
                "avayogi_nakshatra": NAKSHATRAS[_avy_idx],
                "avayogi_rule": ("lord of the 6th nakshatra from the yogi nakshatra, "
                                 "counting inclusively (index+5)"),
                "avayogi_crosscheck_from_library_point": _xchk,
                "avayogi_crosscheck_matches": (None if _xchk is None
                                               else bool(_xchk == _avy_lord)),
                "__note__": (
                    "planets-of-fortune doctrine. The yogi "
                    "planet anchors the yogi point (sphutas.yogi_sphuta); dasha "
                    "periods and transits of the YOGI and DUPLICATE-YOGI (sahayogi) "
                    "planets support results, those of the AVAYOGI obstruct. "
                    "Duplicate-yogi = sign lord of the YOGI POINT's sign per source "
                    "consensus (NOT the sign where the yogi planet sits). The "
                    "library's avayogi_sphuta = yogi point + 186d40m (+14 "
                    "nakshatras = +5 Vimshottari lords) independently confirms the "
                    "avayogi rule — see the crosscheck fields."),
            }
    except Exception as e:
        out["yogi_avayogi_planets"] = {"__error__": str(e)}

    try:
        charts = env.get("charts")
        _smap = dict(getattr(env.get("utils"), "_sphutas", {}) or {})
        _divs = {}
        for _f in (1, 9, 10):
            try:
                with _quiet():
                    _rows = charts.sphuta_longitudes(dob, tob, place,
                                                     divisional_chart_factor=_f)
                _divs["D%d" % _f] = _decode_sign_deg_rows(_rows, _smap)
            except Exception as e:
                _divs["D%d" % _f] = {"__error__": str(e)}
        out["library_longitudes_by_varga"] = {
            "by_factor": _divs,
            "__note__": ("charts.sphuta_longitudes for D1/D9/D10. Keys S1..S14 "
                         "map to tri..avayogi (utils._sphutas). D1 should agree with the "
                         "named sphuta functions above; D9/D10 are the same points "
                         "projected into the varga. Horoscope.get_ava_saha_yoga_* is the "
                         "HTML label of S13/S14 — already decoded as yogi_avayogi_planets.")}
    except Exception as e:
        out["library_longitudes_by_varga"] = {"__error__": str(e)}
    try:
        with _quiet():
            _mx = charts.sphuta_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
        _smap = dict(getattr(env.get("utils"), "_sphutas", {}) or {})
        out["library_longitudes_mixed_D1xD9"] = {
            "points": _decode_sign_deg_rows(_mx, _smap),
            "__note__": "charts.sphuta_longitudes_mixed_chart(D1 x D9)."}
    except Exception as e:
        out["library_longitudes_mixed_D1xD9"] = {"__error__": str(e)}
    return out


def build_sahams(env, h, jd, place, planet_positions):
    """The 36 Sahams (fortune/lot-subtle-points) for the D1 chart.

 h.get_sahams returns a 2-tuple (key_list_dict, {saham_name: 'degree-position'}). We
 extract and clean the second element into a simple {name: position} dict for the AI.
 """
    try:
        with _quiet():
            try:
                res = h.get_sahams(jd, place)          
            except TypeError:
                res = h.get_sahams(planet_positions)   
        if isinstance(res, (list, tuple)) and len(res) == 2 and isinstance(res[1], dict):
            clean = {}
            for k, v in res[1].items():


                clean[k] = _decode_saham(v)


            try:
                charts = env.get("charts")
                drik = env["drik"]
                dob = drik.Date(h.Date.year, h.Date.month, h.Date.day)
                tob = _tob(h)
                _smap = dict(getattr(env.get("utils"), "_sahams", {}) or {})
                _divs = {}
                for _f in (9, 10):
                    try:
                        with _quiet():
                            _rows = charts.saham_longitudes(dob, tob, place,
                                                            divisional_chart_factor=_f)
                        _divs["D%d" % _f] = _decode_sign_deg_rows(_rows, _smap)
                    except Exception as e:
                        _divs["D%d" % _f] = {"__error__": str(e)}
                clean["__divisional__"] = {
                    "by_factor": _divs,
                    "__note__": ("charts.saham_longitudes D9/D10. Abbreviations "
                                 "(Pn=punya, …) expanded via utils._sahams. D1 lots remain "
                                 "the named keys of this dict.")}
                try:
                    with _quiet():
                        _mx = charts.saham_longitudes_mixed_chart(dob, tob, place, 1, 1, 9, 1)
                    clean["__mixed_D1xD9__"] = _decode_sign_deg_rows(_mx, _smap)
                except Exception as e:
                    clean["__mixed_D1xD9__"] = {"__error__": str(e)}
            except Exception as e:
                clean["__divisional__"] = {"__error__": str(e)}
            return clean
        return {"__error__": f"unexpected sahams shape {type(res).__name__}"}
    except Exception as e:
        return {"__error__": str(e)}


def _decode_arudha_values(vals):
    """/ PyJHora 5.0: `graha_arudhas_from_planet_positions` now returns
 [(sign_index, degree_in_sign), ...] tuples instead of plain values (chandra/surya/
 bhava arudhas still return plain sign indices / longitudes). Decode per-element so
 BOTH shapes render as explicit, unambiguous data."""
    if not isinstance(vals, (list, tuple)):
        return vals
    out = []
    for v in vals:
        if isinstance(v, (list, tuple)) and len(v) == 2:
            try:
                si = int(v[0]) % 12
                deg = round(float(v[1]), 4)
                out.append({"sign_index": si, "sign": RAASI_NAMES[si],
                            "degree_in_sign": deg,
                            "longitude": round(si * 30 + deg, 4)})
                continue
            except Exception:
                pass
        out.append(v)
    return out


def _decode_arudha_list(longitudes):
    """Turn the 12 arudha longitudes (A1..A12 in the bhava arudha order AL,A2..A11,UL/A12)
 into sign+degree labels, so the AI sees signs rather than raw degrees."""
    if not isinstance(longitudes, (list, tuple)):
        return longitudes
    out = {}

    for i, lon in enumerate(longitudes):
        try:
            lon = float(lon)
        except Exception:
            continue
        label = "AL" if i == 0 else ("UL" if i == 11 else f"A{i + 1}")
        out[label] = {"sign": RAASI_NAMES[_sign_of_long(lon)],
                      "sign_index": _sign_of_long(lon),
                      "degree": round(_deg_in_sign(lon), 3),
                      "longitude": round(lon, 3)}
    return out


def build_arudhas_and_specials(env, h, jd, place, planet_positions, arudha_base=0):
    """Arudhas (current `bhava_arudha_longitudes` API), Karakamsa, KP lords,
 22nd drekkana, 64th navamsa, Karakamsa (AMK).

 NOTE : `arudhas.bhava_arudha_longitudes_from_planet_positions` is BROKEN in
 this PyJHora build (@calls a removed internal `_bhaava_madhya_new_from_planet_positions`
 -> AttributeError). The authoritative current API is `arudhas.bhava_arudha_longitudes(
 jd, place, arudha_base, divisional_chart_factor, ...)`, which we use directly for the D1
 chart AND to add varga-specific arudhas (D2..D60) plus base-selection support. `arudha_base`
 0/1/2 selects the arudha counting convention (PyJHora's own parameter).
 """
    charts = env["charts"]
    arudhas = env["arudhas"]
    house = env["house"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    def _arudha_for_factor(factor):
        try:
            with _quiet():
                raw = arudhas.bhava_arudha_longitudes(jd, place, arudha_base=arudha_base,
                                                      divisional_chart_factor=factor)
            return _decode_arudha_list(raw)
        except Exception as e:
            return {"__error__": str(e)}

    out["arudha_lagna_longitudes"] = _arudha_for_factor(1)
    out["arudha_base"] = arudha_base


    out["arudhas_by_varga"] = {f"D{f}": _arudha_for_factor(f)
                               for f in (3, 6, 7, 9, 10, 12)}
    out["arudhas_by_varga_note"] = (
        "D10 (Dasamsa) added to the varga arudhas — in "
        "Jaimini career readings the D10 arudhas are read as A10 = Rajyapada "
        "(career status/authority/rank) and A11 = Labhapada (income/gains); the "
        "other factors keep their classical uses (D9 arudhas for marriage/dharma "
        "status, D3 for siblings/virya, D12 for parents, D7 for children, D6 for "
        "health-conflicts). Every factor is decoded per house (A1..A12) exactly "
        "like the D1 arudha_lagna_longitudes.")


    for lab, fn in (("graha_arudhas", getattr(arudhas, "graha_arudhas_from_planet_positions", None)),
                    ("chandra_arudhas", getattr(arudhas, "chandra_arudhas_from_planet_positions", None)),
                    ("surya_arudhas", getattr(arudhas, "surya_arudhas_from_planet_positions", None))):
        if not fn:
            continue
        try:
            with _quiet():
                out[lab] = _decode_arudha_values(fn(planet_positions))
        except Exception as e:
            out[lab] = str(e)
    try:
        out["KP_lords"] = s(charts.get_KP_lords_from_planet_positions, planet_positions)
    except Exception as e:
        out["KP_lords"] = str(e)
    try:

        d3 = charts.divisional_chart(jd, place, divisional_chart_factor=3)
        out["22nd_drekkana"] = s(charts.get_22nd_drekkana, d3)
    except Exception as e:
        out["22nd_drekkana"] = str(e)
    try:
        d9 = charts.divisional_chart(jd, place, divisional_chart_factor=9)
        out["64th_navamsa"] = s(charts.get_64th_navamsa, d9)
    except Exception as e:
        out["64th_navamsa"] = str(e)
    try:

        ak = None
        with _quiet():
            ck = house.chara_karakas(planet_positions)
        if isinstance(ck, (list, tuple)) and ck:
            ak = ck[0]
        if ak is not None:
            d9 = charts.divisional_chart(jd, place, divisional_chart_factor=9)
            ppl = _planetary_longitude(d9)
            ak_name = _planet_name(ak)
            if ak_name in ppl:
                out["karakamsa"] = {"sign": RAASI_NAMES[_sign_of_long(ppl[ak_name])],
                                    "planet": ak_name}
    except Exception as e:
        out["karakamsa"] = str(e)


    try:
        with _quiet():
            _ba = arudhas.bhava_arudhas_from_planet_positions(planet_positions)
        rows = []
        for i, sgn in enumerate(_ba or []):
            rows.append({"pada": "A%d" % (i + 1),
                         "sign_index": int(sgn) % 12,
                         "sign": RAASI_NAMES[int(sgn) % 12],
                         "label": ("Arudha Lagna" if i == 0 else
                                   ("Upapada" if i == 11 else None))})
        out["bhava_arudhas_signs"] = {
            "by_house": rows,
            "__note__": ("arudhas.bhava_arudhas_from_planet_positions — "
                         "A1=Arudha Lagna, A12=Upapada, values are SIGN indices "
                         "(not longitudes). Compare A1 with arudha_lagna_longitudes.")}
    except Exception as e:
        out["bhava_arudhas_signs"] = {"__error__": str(e)}


    try:
        _utils21a = env["utils"]
        _h2p_a = _utils21a.get_house_planet_list_from_planet_positions(planet_positions)
        with _quiet():
            _ga = arudhas.graha_arudhas(_h2p_a)
        _ga_rows = []
        for _i, _sgn in enumerate(_ga or []):
            _pid = _i if _i < 9 else None
            _ga_rows.append({
                "planet": _planet_name(_pid) if _pid is not None else "A%d" % (_i + 1),
                "arudha_sign_index": int(_sgn) % 12,
                "arudha_sign": RAASI_NAMES[int(_sgn) % 12],
                "meaning": "the arudha pada of this graha — how its results MANIFEST "
                           "publicly (image), read from the sign this pad falls in"})
        out["graha_arudhas_chart_method"] = {
            "by_planet": _ga_rows,
            "__note__": ("arudhas.graha_arudhas(house_to_planet) — per-graha "
                         "arudha pads (GA Sun..GA Ketu). Use with house_groups to judge "
                         "which planet's public image lands in which house.")}
    except Exception as e:
        out["graha_arudhas_chart_method"] = {"__error__": str(e)}
    try:
        _utils21b = env["utils"]
        _h2p_b = _utils21b.get_house_planet_list_from_planet_positions(planet_positions)
        with _quiet():
            _bab = arudhas.bhava_arudhas_from_chart(_h2p_b, arudha_base=arudha_base)
        _bab_rows = [{"pada": "A%d" % (i + 1), "sign_index": int(v) % 12,
                      "sign": RAASI_NAMES[int(v) % 12]}
                     for i, v in enumerate(_bab or [])]
        out["bhava_arudhas_chart_method"] = {
            "by_house": _bab_rows,
            "arudha_base": arudha_base,
            "__note__": ("arudhas.bhava_arudhas_from_chart(chart, arudha_base) — "
                         "cross-check of bhava_arudhas_signs under the selected "
                         "--arudha-base convention; differences are convention effects, "
                         "not data errors.")}
    except Exception as e:
        out["bhava_arudhas_chart_method"] = {"__error__": str(e)}
    return out


def _decode_shadbala_summary(sb_raw, const_mod):
    """Decode the library's nine-row shad_bala result.
    Rows contain six components, total points, total rupas, and the library's
    strength ratio, each in Sun-through-Saturn order. The ratio uses the installed
    BPHS minimum table. The popular alternative Sun minimum is disclosed in the
    output note; one rupa equals sixty virupas."""
    try:
        if not (isinstance(sb_raw, (list, tuple)) and len(sb_raw) == 9):
            return {"__error__":
                    "unexpected shad_bala shape (expected the library's 9 rows)"}
        n7 = PLANET_NAMES[:7]
        def by7(row):
            return {n7[i]: round(float(v), 4) for i, v in enumerate(row)}
        fac = [float(x) for x in const_mod.shad_bala_factors]
        return {
            "components_by_planet": {
                "sthana_bala": by7(sb_raw[0]),
                "kaala_bala": by7(sb_raw[1]),
                "dig_bala": by7(sb_raw[2]),
                "cheshta_bala": by7(sb_raw[3]),
                "naisargika_bala": by7(sb_raw[4]),
                "drik_bala": by7(sb_raw[5]),
            },
            "total_points_by_planet": by7(sb_raw[6]),
            "total_rupas_by_planet": by7(sb_raw[7]),
            "required_minimum_rupas_by_planet": {n7[i]: fac[i] for i in range(7)},
            "strength_ratio_by_planet": by7(sb_raw[8]),
            "meets_required_minimum": {n7[i]: bool(float(sb_raw[8][i]) >= 1.0)
                                       for i in range(7)},
            "__note__": (
                "Decoded from the library's own "
                "9-row shad_bala() return [sthana, kaala, dig, cheshta, naisargika, "
                "drik, total_points, total_rupas, strength_ratio]; every row is "
                "Sun..Saturn order. strength_ratio = total rupas / required minimum "
                "(const.shad_bala_factors — the library's BPHS minimums: Sun 5, "
                "Moon 6, Mars 5, Mercury 7, Jupiter 6.5, Venus 5.5, Saturn 5 rupas; "
                "1 rupa = 60 virupas/shashtiamsas). DISPUTE DISCLOSED: popularly "
                "cited BPHS tables give the Sun minimum as 6.5 "
                "rupas (390 virupas) instead of 5 (300); the library's table is "
                "reported as primary and the variant noted — under the variant the "
                "Sun's ratio scales by 5/6.5. drik_bala is legitimately NEGATIVE "
                "under malefic aspect pressure. meets_required_minimum uses the "
                "library ratio (>= 1.0). The compact and detailed strength "
                "sections share this decoder and therefore expose identical values."),
        }
    except Exception as e:
        return {"__error__": str(e)}


def _place_tz_offset(utils_mod, lat, lon, jd_local):
    """Resolve a place offset at a local Julian day across supported signatures.
    Inspect whether the installed function names its third parameter jd_local or
    jd, then try positional and legacy two-parameter forms. Never silently replace
    a partner location's offset with the native's offset."""
    fn = utils_mod.get_place_timezone_offset
    try:
        params = list(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        params = []
    if len(params) >= 3:
        if params[2] == "jd_local":
            return fn(lat, lon, jd_local=jd_local)
        if params[2] == "jd":
            return fn(lat, lon, jd=jd_local)
        return fn(lat, lon, jd_local)          
    return fn(lat, lon)                        


def build_strengths(env, h, jd, place, planet_positions):
    strength = env["strength"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    out["shad_bala"] = s(strength.shad_bala, jd, place)


    out["shad_bala_summary"] = _decode_shadbala_summary(out["shad_bala"],
                                                        env["const"])
    out["pancha_vargeeya_bala"] = s(strength.pancha_vargeeya_bala, jd, place)
    out["dwadhasa_vargeeya_bala"] = s(strength.dwadhasa_vargeeya_bala, jd, place)
    out["bhava_bala"] = s(strength.bhava_bala, jd, place)
    out["bhava_drishti_bala"] = s(strength.bhava_drishti_bala, jd, place)
    out["harsha_bala"] = s(strength.harsha_bala, _dob(h), _tob(h), place)
    out["planet_aspect_relationship_table"] = s(strength.planet_aspect_relationship_table, planet_positions)


    for n in ["vimsopaka_dasavarga_of_planets", "vimsopaka_sapthavarga_of_planets"]:
        fn = getattr(env["charts"], n, None)
        if fn:
            out[n.replace("_of_planets", "")] = _try_arg_sets(
                fn, [(jd, place), (planet_positions,), (jd, place, planet_positions)])


    try:
        with _quiet():
            _pvr = strength.planet_aspect_relationship_table_pvr(planet_positions)
        if isinstance(_pvr, (list, tuple)):
            out["planet_aspect_relationship_table_pvr"] = {
                PLANET_ORDER[i]: {PLANET_ORDER[j]: (int(v) if float(v).is_integer() else float(v))
                                  for j, v in enumerate(row)}
                for i, row in enumerate(_pvr) if i < len(PLANET_ORDER)}
        else:
            out["planet_aspect_relationship_table_pvr"] = _pvr
    except Exception as e:
        out["planet_aspect_relationship_table_pvr"] = str(e)

    try:
        with _quiet():
            _vd = env["charts"].vimsopaka_dhasavarga_of_planets(jd, place)
        if isinstance(_vd, dict):
            out["vimsopaka_dhasavarga"] = {
                _decode_planet_id(k): {"good_varga_count": v[0], "vargas": v[1], "score": v[2]}
                if isinstance(v, (list, tuple)) and len(v) >= 3 else v
                for k, v in _vd.items()}
        else:
            out["vimsopaka_dhasavarga"] = _vd
    except Exception as e:
        out["vimsopaka_dhasavarga"] = str(e)

    try:
        with _quiet():
            _vv = env["charts"].vimsamsavarga_of_planets(jd, place)
        if isinstance(_vv, (list, tuple)):
            out["vimsamsavarga"] = {PLANET_ORDER[i]: int(v) for i, v in enumerate(_vv)
                                    if i < len(PLANET_ORDER)}
        else:
            out["vimsamsavarga"] = _vv
    except Exception as e:
        out["vimsamsavarga"] = str(e)
    return out


def build_tajaka(env, h, jd, place, jd_now=None, annual_year=None):
    """Annual (Tajaka) chart + Lord of the Year + Muntha for the *current* annual year.

 `annual_year` (>=1) explicitly selects the Tajaka year; `jd_now` is used to derive the
 elapsed solar years only when `annual_year` is not given, so the chart/LOTY/Muntha are
 for the native's CURRENT year rather than always the first. Without either it defaults
 to years=1 (first annual year).
 """
    tajaka = env["tajaka"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}


    years_elapsed = 1
    if annual_year is not None:
        try:
            years_elapsed = max(1, int(annual_year))
        except Exception:
            years_elapsed = 1
    elif jd_now is not None:
        years_elapsed = _tajaka_years_elapsed(jd_now, h)
    out["years_elapsed"] = years_elapsed
    out["years_used"] = years_elapsed
    ac_raw = None   
    try:
        ac = s(tajaka.annual_chart, jd, place, years=years_elapsed)
        ac_raw = ac

        if isinstance(ac, (list, tuple)) and len(ac) >= 2 and isinstance(ac[0], (list, tuple)):
            rows = []
            for item in ac[0]:
                try:
                    pid, val = item[0], item[1]
                    sign, deg = int(val[0]), float(val[1])
                    rows.append({"planet": (LAGNA if pid == "L" else _planet_name(pid)),
                                 "sign_index": sign % 12, "sign": RAASI_NAMES[sign % 12],
                                 "degree": round(deg, 3)})
                except Exception:
                    pass
            def _ac_date(x):

                try:
                    if isinstance(x, (list, tuple)) and isinstance(x[0], (list, tuple)):
                        x = x[0]
                    return f"{int(x[0]):04d}-{int(x[1]):02d}-{int(x[2]):02d}"
                except Exception:
                    return None
            start_d = _ac_date(ac[1]) if len(ac) > 1 else None
            out["annual_chart"] = {"planets": rows, "starts": start_d}
        else:
            out["annual_chart"] = ac
    except Exception as e:
        out["annual_chart"] = str(e)
        ac = None
    try:

        _loty = s(tajaka.lord_of_the_year, jd, place, years_elapsed)
        out["lord_of_the_year"] = {"planet": _decode_planet_id(_loty),
                                   "index": _loty,
                                   "note": ("Classical Tajaka year-lord (Sun..Saturn); Rahu/Ketu "
                                            "never rule the year in Tajaka.")}
    except Exception as e:
        out["lord_of_the_year"] = str(e)
    try:


        _natal_pp = env["charts"].rasi_chart(jd, place)
        natal_asc_sign = _sign_of_long(_planetary_longitude(_natal_pp)[LAGNA])
        annual_asc_sign = None
        if isinstance(ac_raw, (list, tuple)) and ac_raw and isinstance(ac_raw[0], (list, tuple)):
            annual_asc_sign = _sign_of_long(_planetary_longitude(ac_raw[0])[LAGNA])
        _ye = int(years_elapsed)
        _cy = max(0, _ye - 1)   
        muntha_sign = (int(natal_asc_sign) + _cy) % 12
        out["muntha"] = {
            "muntha_sign": RAASI_NAMES[muntha_sign],
            "muntha_sign_index": muntha_sign,
            "muntha_house_from_natal_lagna": _cy % 12 + 1,
            "muntha_house_from_annual_lagna": (
                (muntha_sign - int(annual_asc_sign)) % 12 + 1
                if annual_asc_sign is not None else None),
            "natal_lagna_sign": RAASI_NAMES[int(natal_asc_sign) % 12],
            "annual_lagna_sign": (RAASI_NAMES[int(annual_asc_sign) % 12]
                                  if annual_asc_sign is not None else None),
            "years_elapsed": _ye,
            "completed_years": _cy,
            "rule": ("Muntha starts in the NATAL lagna at birth (Tajaka varsha 1) and "
                     "advances one sign per COMPLETED solar year — varsha N carries N-1 "
                     "completed years (classical Tajaka doctrine; houses are 1-based). "
                     "PyJHora's tajaka.muntha_house(asc, years) is just (asc+years)%12 and "
                     "expects COMPLETED years against the natal lagna; the wrapper computes "
                     "and labels every frame explicitly instead of delegating."),
        }
        out["muntha_house"] = out["muntha"]["muntha_house_from_natal_lagna"]  
        if isinstance(ac_raw, (list, tuple)) and ac_raw and isinstance(ac_raw[0], (list, tuple)):
            ac = ac_raw
    except Exception as e:
        out["muntha_house"] = str(e)
        out["muntha"] = {"__error__": str(e)}


    try:
        from jhora.horoscope.dhasa.annual import mudda, patyayini
        annual = {}


        def _decode_annual(rows, lord_type):
            if not isinstance(rows, (list, tuple)):
                return rows
            out_rows = []
            for row in rows:
                if not (isinstance(row, (list, tuple)) and len(row) >= 2 and isinstance(row[0], (list, tuple))):
                    out_rows.append(row)
                    continue
                lords = []
                for ld in row[0]:
                    if ld == "L":
                        lords.append("Lagna")
                    elif lord_type == "sign":
                        idx = int(ld) % 12
                        lords.append(RAASI_NAMES[idx])
                    else:
                        lords.append(_decode_planet_id(ld))
                st = row[1]
                start = _date_str(*st) if isinstance(st, (list, tuple)) else str(st)
                dur = row[2] if len(row) > 2 else None
                out_rows.append({"lords": lords, "start": start,
                                 "duration_years": round(float(dur), 3) if dur is not None else None})
            return out_rows

        try:
            yy = _jd_to_ymd(jd)[0] + years_elapsed - 1
            y_date = env["drik"].Date(yy, h.Date.month, h.Date.day)
        except Exception:
            y_date = None
        _jy = env["utils"].julian_day_number(y_date, _tob(h)) if y_date else \
              env["utils"].julian_day_number((h.Date.year + years_elapsed, h.Date.month, h.Date.day), _tob(h))
        _ann_compat = _tajaka_annual_dashas_compat(
            jd, _jy, place, years_elapsed, h, env["drik"], env["utils"])
        for _ak in ("mudda", "patyayini", "varsha_vimsottari"):
            _ok_a, _val_a = _ann_compat[_ak]
            annual[_ak] = _decode_annual(_val_a, "planet") if _ok_a else {"__error__": _val_a}
        try:
            from jhora.horoscope.dhasa.raasi import narayana as _nar
            y = y_date if y_date else env["drik"].Date(h.Date.year + 1, h.Date.month, h.Date.day)
            vn = _nar.varsha_narayana_dhasa_bhukthi(y, _tob(h), place)
            annual["varsha_narayana"] = _decode_annual(vn, "sign")
        except Exception as e:
            annual["varsha_narayana"] = str(e)
        out["annual_dashas"] = annual
    except Exception as e:
        out["annual_dashas"] = str(e)
    return out


JD_DASHAS = [
    ("vimsottari", "vimsottari", "get_vimsottari_dhasa_bhukthi"),
    ("ashtottari", "ashtottari", "get_ashtottari_dhasa_bhukthi"),
    ("yoga_vimsottari", "yoga_vimsottari", "get_dhasa_bhukthi"),
    ("aayu_amsayu", "aayu", "amsayu_dhasa_bhukthi"),
    ("aayu_nisargayu", "aayu", "nisargayu_dhasa_bhukthi"),
    ("aayu_pindayu", "aayu", "pindayu_dhasa_bhukthi"),
]

DOB_DASHAS = [
    ("yogini", "graha.yogini", "get_dhasa_bhukthi"),
    ("tithi_yogini", "graha.tithi_yogini", "get_dhasa_bhukthi"),
    ("naisargika", "graha.naisargika", "get_dhasa_bhukthi"),
    ("karaka", "graha.karaka", "get_dhasa_antardhasa"),
    ("tara", "graha.tara", "get_dhasa_bhukthi"),
    ("kaala", "graha.kaala", "get_dhasa_antardhasa"),
    ("narayana", "raasi.narayana", "narayana_dhasa_for_rasi_chart"),
    ("shoola", "raasi.shoola", "get_dhasa_bhukthi"),
    ("sudasa", "raasi.sudasa", "get_dhasa_bhukthi"),
    ("chara", "raasi.chara", "get_dhasa_antardhasa"),
    ("kalachakra", "raasi.kalachakra", "get_dhasa_bhukthi"),
    ("drig", "raasi.drig", "drig_dhasa"),
    ("kendradhi_rasi", "raasi.kendradhi_rasi", "kendradhi_rasi_dhasa"),


    ("shodasottari", "graha.shodasottari", "get_dhasa_bhukthi"),
    ("dwadasottari", "graha.dwadasottari", "get_dhasa_bhukthi"),
    ("panchottari", "graha.panchottari", "get_dhasa_bhukthi"),
    ("satabdika", "graha.sataatbika", "get_dhasa_bhukthi"),
    ("shattrimsa_sama", "graha.shattrimsa_sama", "get_dhasa_bhukthi"),
    ("chaturashiti_sama", "graha.chathuraaseethi_sama", "get_dhasa_bhukthi"),
    ("shashti_sama", "graha.shastihayani", "get_dhasa_bhukthi"),
    ("dwissaptati_sama", "graha.dwisatpathi", "get_dhasa_bhukthi"),

    ("ashtaka_varga", "graha.ashtaka_varga", "get_ashtaka_varga_dhasa_bhukthi"),
    ("rashmi", "graha.rashmi", "get_rashmi_dhasa_bhukthi"),

    ("sthira", "raasi.sthira", "get_dhasa_antardhasa"),
    ("brahma", "raasi.brahma", "get_dhasa_antardhasa"),
    ("mandooka", "raasi.mandooka", "get_dhasa_antardhasa"),
    ("varnada", "raasi.varnada", "get_dhasa_antardhasa"),
    ("navamsa", "raasi.navamsa", "get_dhasa_antardhasa"),
    ("trikona", "raasi.trikona", "get_dhasa_antardhasa"),
    ("lagnamsaka", "raasi.lagnamsaka", "get_dhasa_antardhasa"),
]


def _import_dhasa(rel):
    return importlib.import_module("jhora.horoscope.dhasa." + rel)


DASHA_CATALOG = [

    ("vimsottari", "graha.vimsottari", "get_vimsottari_dhasa_bhukthi", "planet"),
    ("ashtottari", "graha.ashtottari", "get_ashtottari_dhasa_bhukthi", "planet"),
    ("yoga_vimsottari", "graha.yoga_vimsottari", "get_dhasa_bhukthi", "planet"),
    ("aayu_amsayu", "graha.aayu", "amsayu_dhasa_bhukthi", "planet"),
    ("aayu_nisargayu", "graha.aayu", "nisargayu_dhasa_bhukthi", "planet"),
    ("aayu_pindayu", "graha.aayu", "pindayu_dhasa_bhukthi", "planet"),
    ("yogini", "graha.yogini", "get_dhasa_bhukthi", "planet"),
    ("tithi_yogini", "graha.tithi_yogini", "get_dhasa_bhukthi", "planet"),
    ("naisargika", "graha.naisargika", "get_dhasa_bhukthi", "planet"),
    ("karaka", "graha.karaka", "get_dhasa_antardhasa", "planet"),
    ("tara", "graha.tara", "get_dhasa_bhukthi", "planet"),
    ("kaala", "graha.kaala", "get_dhasa_antardhasa", "planet"),
    ("buddhi_gathi", "graha.buddhi_gathi", "get_dhasa_bhukthi", "planet"),
    ("moola", "graha.moola", "get_dhasa_antardhasa", "planet"),
    ("ashtaka_varga", "graha.ashtaka_varga", "get_ashtaka_varga_dhasa_bhukthi", "planet"),
    ("rashmi", "graha.rashmi", "get_rashmi_dhasa_bhukthi", "planet"),

    ("shodasottari", "graha.shodasottari", "get_dhasa_bhukthi", "planet"),
    ("dwadasottari", "graha.dwadasottari", "get_dhasa_bhukthi", "planet"),
    ("panchottari", "graha.panchottari", "get_dhasa_bhukthi", "planet"),
    ("satabdika", "graha.sataatbika", "get_dhasa_bhukthi", "planet"),
    ("shattrimsa_sama", "graha.shattrimsa_sama", "get_dhasa_bhukthi", "planet"),
    ("chaturashiti_sama", "graha.chathuraaseethi_sama", "get_dhasa_bhukthi", "planet"),
    ("shashti_sama", "graha.shastihayani", "get_dhasa_bhukthi", "planet"),
    ("dwissaptati_sama", "graha.dwisatpathi", "get_dhasa_bhukthi", "planet"),
    ("tithi_ashtottari", "graha.tithi_ashtottari", "get_dhasa_bhukthi", "planet"),
    ("saptharishi_nakshathra", "graha.saptharishi_nakshathra", "get_dhasa_bhukthi", "nakshatra"),
    ("karana_chathuraaseethi_sama", "graha.karana_chathuraaseethi_sama", "get_dhasa_bhukthi", "karana"),

    ("narayana", "raasi.narayana", "narayana_dhasa_for_rasi_chart", "sign"),
    ("chara", "raasi.chara", "get_dhasa_antardhasa", "sign"),
    ("sudasa", "raasi.sudasa", "get_dhasa_bhukthi", "sign"),
    ("shoola", "raasi.shoola", "get_dhasa_bhukthi", "sign"),
    ("kalachakra", "raasi.kalachakra", "get_dhasa_bhukthi", "sign"),
    ("drig", "raasi.drig", "drig_dhasa", "sign"),
    ("kendradhi_rasi", "raasi.kendradhi_rasi", "kendradhi_rasi_dhasa", "sign"),


    ("karaka_kendraadhi", "raasi.karaka_kendraadhi", "get_karaka_kendradhi_rasi_bhukthi", "sign"),
    ("lagna_kendraadhi", "raasi.lagna_kendraadhi", "get_lagna_kendradhi_rasi_bhukthi", "sign"),
    ("sthira", "raasi.sthira", "get_dhasa_antardhasa", "sign"),
    ("brahma", "raasi.brahma", "get_dhasa_antardhasa", "sign"),
    ("mandooka", "raasi.mandooka", "get_dhasa_antardhasa", "sign"),
    ("varnada", "raasi.varnada", "get_dhasa_antardhasa", "sign"),
    ("navamsa", "raasi.navamsa", "get_dhasa_antardhasa", "sign"),
    ("trikona", "raasi.trikona", "get_dhasa_antardhasa", "sign"),
    ("lagnamsaka", "raasi.lagnamsaka", "get_dhasa_antardhasa", "sign"),
    ("chakra", "raasi.chakra", "get_dhasa_antardhasa", "sign"),
    ("chathurvidha_utthara", "raasi.chathurvidha_utthara", "get_dhasa_antardhasa", "sign"),
    ("padhanadhamsa", "raasi.padhanadhamsa", "get_dhasa_antardhasa", "sign"),
    ("paryaaya", "raasi.paryaaya", "get_dhasa_antardhasa", "sign"),
    ("sandhya", "raasi.sandhya", "get_dhasa_antardhasa", "sign"),
    ("tara_lagna", "raasi.tara_lagna", "get_dhasa_antardhasa", "sign"),
    ("yogardha", "raasi.yogardha", "get_dhasa_antardhasa", "sign"),
    ("raashiyanka", "raasi.raashiyanka", "get_dhasa_bhukthi", "sign"),
    ("niryaana", "raasi.niryaana", "get_dhasa_bhukthi", "sign"),
    ("nirayana_shoola", "raasi.nirayana", "nirayana_shoola_dhasa_bhukthi", "sign"),
    ("raasi_moola", "raasi.moola", "moola_dhasa", "sign"),

    ("panchasvara", "panchasvara", "get_dhasa_bhukthi", "element"),
    ("sudharsana_chakra", "sudharsana_chakra", "get_dhasa_bhukthi", "special"),
]


def _dasha_arg_sets(fn, jd, place, dob, tob, planet_positions):
    """Return ordered candidate arguments for a dasha function.
    Inspect the complete signature and try the established calling conventions in
    order instead of inferring the call from only its first parameter."""
    try:
        import inspect
        params = list(inspect.signature(fn).parameters.keys())
    except Exception:
        params = []
    sets = []

    if any(p in ("jd", "jd_at_dob", "jd_years", "jdut1") for p in params):
        sets.append((jd, place))

    if any(p in ("planet_positions", "drekkana", "navamsa", "h2p") for p in params):
        sets.append((planet_positions, dob, tob))

    sets.append((dob, tob, place))

    sets.append((jd, place, dob, tob, planet_positions))


    seen, out = set(), []
    for s in sets:
        k = tuple(id(x) for x in s)
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


_DASHA_PARAM_MAP = {
    "jd": "jd", "jd_at_dob": "jd", "jdut1": "jd", "jdn": "jd", "jd_years": "jd",
    "place": "place", "place_as_tuple": "place",
    "planet_positions": "planet_positions", "drekkana": "planet_positions",
    "navamsa": "planet_positions", "h2p": "planet_positions", "rasi_position": "planet_positions",
    "dob": "dob", "birth_date": "dob", "date": "dob",
    "tob": "tob", "birth_time": "tob", "time_of_birth": "tob",
}


def _construct_dasha_args(fn, jd, place, dob, tob, planet_positions):
    """Build ONE arg-set for `fn` by matching its parameter names to known inputs.

 Returns a fully-keyword call (or a *args fallback if the signature is opaque). This is
 the "exact adapter" used when the catalog knows the function resolves; `_dasha_arg_sets`
 remains only as a last-resort fallback for system functions we cannot name-match.
 """
    try:
        import inspect
        want = list(inspect.signature(fn).parameters.keys())
        multi = inspect.signature(fn).parameters.get("**kwargs") is not None or \
                any(p.kind == inspect.Parameter.VAR_KEYWORD for p in inspect.signature(fn).parameters.values())
    except Exception:
        want, multi = [], False
    pool = {"jd": jd, "place": place, "planet_positions": planet_positions,
            "dob": dob, "tob": tob}
    kwargs = {}
    used = set()
    for pname in want:
        base = _DASHA_PARAM_MAP.get(pname)
        if base in pool:
            kwargs[pname] = pool[base]
            used.add(base)
    if kwargs:
        return kwargs if multi or True else list(kwargs.values())
    return None   


def _call_dasha(fn, jd, place, dob, tob, planet_positions, _resolution=None):
    """Call a dasha function through its exact name-derived adapter.
    Use ordered positional trials only for an opaque signature, and record the
    selected convention in _resolution so an accepted wrong-typed call cannot pass
    silently."""
    built = None
    try:
        built = _construct_dasha_args(fn, jd, place, dob, tob, planet_positions)
    except Exception:
        built = None
    if built is not None:
        try:
            with _quiet():
                r = fn(**built)
            if _resolution is not None:
                _resolution.append("exact_name_adapters")
            return r
        except Exception:
            pass   
    r = _try_arg_sets(fn, _dasha_arg_sets(fn, jd, place, dob, tob, planet_positions))
    if _resolution is not None:


        if isinstance(r, dict) and "__error__" in r:
            _resolution.append("error")
        else:
            _resolution.append("positional_fallback")
    return r


_DASHA_CACHE = {}


def _reset_dasha_cache():
    _DASHA_CACHE.clear()


def _cached_all_dashas(env, h, jd, place, planet_positions, systems=None):
    key = ("all_dashas", jd, place.place if hasattr(place, "place") else str(place),
           tuple(sorted(map(str, systems) if systems else ["ALL"])))
    if key not in _DASHA_CACHE:
        _DASHA_CACHE[key] = build_all_dashas(env, h, jd, place, planet_positions, systems)
    return _DASHA_CACHE[key]


def build_all_dashas(env, h, jd, place, planet_positions=None, systems=None):
    """Compute the FULL PyJHora dasha catalog (raw timelines) for corroboration.

 Each system is a raw PyJHora array whose integer/sign/other ids are NOT planet
 names. To read names safely, use the companion `dasha_decoded` section, which
 tags each system's `lord_type` and decodes only where the encoding is known-safe.
 """
    out = {}
    if planet_positions is None:
        planet_positions = env["charts"].rasi_chart(jd, place)
    dob = env["drik"].Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    wanted = set(systems) if systems else None


    validated = set(_get_dasha_catalog_validation().get("catalog_validated", []))
    resolution = {}
    for name, module, fn_name, _lt in DASHA_CATALOG:
        if wanted and name not in wanted:
            continue
        if name not in validated:
            out[name] = {"status": "not_available_in_this_pyjhora_build",
                         "module": module, "function": fn_name}
            resolution[name] = "not_resolved_in_build"
            continue
        try:
            mod = _import_dhasa(module)
            fn = _resolve_dasha_fn(mod, fn_name)   
            if fn is None:
                fn = getattr(mod, fn_name)


            _res = []
            out[name] = _call_dasha(fn, jd, place, dob, tob, planet_positions, _res)
            resolution[name] = _res[0] if _res else "unknown"
        except Exception as e:
            out[name] = {"__error__": str(e)}
            resolution[name] = "error"


    out["__resolution__"] = resolution


    _status_vocab = {"exact_name_adapters": "verified_adapter",
                     "positional_fallback": "unverified_fallback",
                     "not_resolved_in_build": "not_available_in_this_pyjhora_build",
                     "error": "error", "unknown": "unknown"}
    out["__status__"] = {n: _status_vocab.get(r, r) for n, r in resolution.items()}
    return out


NAKSHATRA_NAMES = ["Ashwini", "Bharani", "Krittika", "Rohini", "Mrigashira", "Ardra",
    "Punarvasu", "Pushya", "Ashlesha", "Magha", "Purva_Phalguni", "Uttara_Phalguni",
    "Hasta", "Chitra", "Swati", "Vishakha", "Anuradha", "Jyeshtha", "Mula",
    "Purva_Ashadha", "Uttara_Ashadha", "Shravana", "Dhanishta", "Shatabhisha",
    "Purva_Bhadrapada", "Uttara_Bhadrapada", "Revati"]


_DASHA_LORD_KIND = {


    "saptharishi_nakshathra": ("nakshatra", 27),


    "kalachakra": ("sign", 12),

    "karaka": ("karaka_pair", None),

    "panchasvara": ("element", None),
    "sudharsana_chakra": ("special", None),
    "karana_chathuraaseethi_sama": ("karana", None),
}


def _dasha_lord_kind(name, catalog_lord_type):
    """Return the (domain, width) for a dasha system, honoring the per-system override."""
    kind = _DASHA_LORD_KIND.get(name)
    if kind:
        return kind
    widths = {"planet": 9, "sign": 12, "navamsa": 12, "nakshatra": 27}
    return (catalog_lord_type, widths.get(catalog_lord_type))


def _decode_dhasa_lord(name, lord_type, kind_width=None):
    """Return a NAME for a raw dasha lord id; return the raw id if not safely mappable.

 Range-checked : we only map ids within the valid range and leave any
 out-of-range value untouched, so an invalid id is never silently masked to a planet.
 `kind_width` optionally narrows/extends the allowed range per system.
 """
    # Do not coerce booleans or fractional IDs into valid planetary IDs.
    if isinstance(name, bool):
        return name
    try:
        idx = int(name)
        if isinstance(name, float) and name != idx:
            return name
        if not isinstance(name, (int, float, str)) and name != idx:
            return name
    except (ValueError, TypeError, OverflowError):
        return name
    if kind_width is not None and not (0 <= idx < kind_width):
        return name
    if lord_type == "planet":
        return PLANET_NAMES[idx] if 0 <= idx <= 8 else name
    if lord_type in ("sign", "navamsa", "navamsa_sign"):
        return RAASI_NAMES[idx] if 0 <= idx <= 11 else name
    if lord_type == "nakshatra":
        return NAKSHATRA_NAMES[idx] if 0 <= idx <= 26 else name

    return name


def _flatten_chain(chain):
    out = []
    if isinstance(chain, (list, tuple)):
        for x in chain:
            if isinstance(x, (list, tuple)):
                out.extend(_flatten_chain(x))
            else:
                out.append(x)
    else:
        out.append(chain)
    return out


def _decode_chain_nested(chain, lord_type):
    """Decode a dasha lord chain keeping its NESTED hierarchy (not flattened).

 `chain` is the PyJHora nested lord structure, e.g. [maha, [antar, [pratyantar]]].
 The result mirrors the nesting so the AI can see mahadasha → antardasha → pratyantardasha
 explicitly instead of a flat list of names.
 """
    def dec(depth):
        if depth == "L":
            return "Lagna"

        if isinstance(depth, (tuple, list)) and len(depth) == 2 and \
                isinstance(depth[1], (int, float)) and not isinstance(depth[1], bool) and \
                isinstance(depth[0], str) and depth[0] not in ("L",):
            return f"{depth[0]}({_decode_dhasa_lord(depth[1], lord_type)})"
        if isinstance(depth, (list, tuple)):
            return [dec(x) for x in depth]
        return _decode_dhasa_lord(depth, lord_type)
    return dec(chain)


def _dhasa_start(row):
    try:
        st = row[1] if len(row) > 1 else None
        if isinstance(st, (list, tuple)) and len(st) >= 3:
            frac_h = float(st[3]) if len(st) > 3 else 0.0
            return f"{int(st[0]):04d}-{int(st[1]):02d}-{int(st[2]):02d} {int(frac_h):02d}:{int((frac_h - int(frac_h)) * 60):02d}"
        return str(st)
    except Exception:
        return str(row[1]) if len(row) > 1 else ""


def build_dasha_decoded(env, h, jd, place, planet_positions=None, raw=None):
    """Decode a raw catalog without losing unavailable systems or source rows.

    IDs outside the known domain are retained, not coerced to another lord.
    A malformed row cannot change the interpretation of subsequent valid rows.
    """
    out = {}
    if raw is None:
        raw = _cached_all_dashas(env, h, jd, place, planet_positions)
    lt_map = {name: lt for name, _m, _f, lt in DASHA_CATALOG}
    for name, rows in sorted(raw.items()):
        if name.startswith("__"):
            continue
        kind, width = _dasha_lord_kind(name, lt_map.get(name, "unknown"))
        adapter = (raw.get("__status__") or {}).get(name, "unknown")
        base = {"lord_type": kind, "adapter_status": adapter}
        if isinstance(rows, dict) and "__error__" in rows:
            out[name] = {**base, "status": "error", "__error__": rows["__error__"]}
            continue
        if not isinstance(rows, (list, tuple)):
            out[name] = {**base, "status": rows.get("status", "unsupported_raw_shape") if isinstance(rows, dict) else "unsupported_raw_shape",
                         "raw_shape": type(rows).__name__}
            continue
        decoded_rows, rejected = [], []
        for raw_index, row in enumerate(rows):
            if not isinstance(row, (list, tuple)) or len(row) < 2:
                rejected.append({"raw_index": raw_index, "reason": "unsupported row shape", "raw": row})
                continue
            ids = _flatten_chain(row[0])
            decoded = [_decode_dhasa_lord(i, kind, width) for i in ids]
            known = {"planet": PLANET_NAMES, "sign": RAASI_NAMES, "navamsa": RAASI_NAMES, "nakshatra": NAKSHATRA_NAMES}.get(kind)
            safe = bool(ids) and known is not None and all(isinstance(v, str) and v in known for v in decoded)
            row_kind = kind if safe or known is None else "unknown"
            dur = None
            if len(row) > 2:
                try:
                    dur = float(row[2])
                    if not math.isfinite(dur):
                        dur = None
                except (ValueError, TypeError, OverflowError):
                    pass
            decoded_rows.append({"lords": decoded if safe else ids,
                                 "chain": _decode_chain_nested(row[0], kind) if safe else row[0],
                                 "raw_chain": row[0], "raw_index": raw_index,
                                 "depth": len(ids), "start": _dhasa_start(row),
                                 "duration_years": dur, "kind": row_kind,
                                 "decoded": "yes" if safe else "raw"})
        all_decoded = bool(decoded_rows) and all(r["decoded"] == "yes" for r in decoded_rows)
        out[name] = {**base, "decoded": "yes" if all_decoded else "raw_or_mixed",
                     "status": "partial" if rejected else "empty" if not decoded_rows else "stored",
                     "raw_row_count": len(rows), "rejected_rows": rejected, "rows": decoded_rows}
    return out


def build_running_dashas(env, h, jd, place, jd_now=None, level_index=2, systems=None):
    """Return only containing half-open periods, with explicit rejection records.

    A successful upstream call is not proof of correct hierarchy or numerical
    parity. Do not retry a TypeError from inside a function with guessed inputs.
    """
    if jd_now is None:
        return {"note": "pass --now (YYYY-MM-DD) to compute running dashas"}
    out, skipped = {}, []
    attempted = done = 0
    for name, module, _f, lt in DASHA_CATALOG:
        if systems is not None and name not in systems:
            continue
        attempted += 1
        kind, width = _dasha_lord_kind(name, lt)
        base = {"lord_type": kind, "requested_depth": level_index,
                "numerical_validation": "not_certified"}
        try:
            fn = getattr(_import_dhasa(module), "get_running_dhasa_for_given_date", None)
            if fn is None:
                raise ValueError("no running-period API")
            signature = inspect.signature(fn)
            kwargs = {"dhasa_level_index": level_index}
            signature.bind(jd_now, jd, place, **kwargs)
            with _quiet():
                rows = fn(jd_now, jd, place, **kwargs)
            if not isinstance(rows, (list, tuple)):
                raise ValueError("unsupported running-period shape")
            accepted, rejected = [], []
            for index, row in enumerate(rows):
                if not isinstance(row, (list, tuple)) or len(row) < 3:
                    rejected.append({"raw_index": index, "reason": "missing bounds", "raw": row})
                    continue
                start_jd = _period_tuple_to_jd(row[1], env["utils"])
                end_jd = _period_tuple_to_jd(row[2], env["utils"])
                if start_jd is None or end_jd is None or not start_jd <= jd_now < end_jd:
                    rejected.append({"raw_index": index, "reason": "interval does not contain reference", "raw": row})
                    continue
                ids = _flatten_chain(row[0])
                names = [_decode_dhasa_lord(x, kind, width) for x in ids]
                known = {"planet": PLANET_NAMES, "sign": RAASI_NAMES, "navamsa": RAASI_NAMES, "nakshatra": NAKSHATRA_NAMES}.get(kind)
                safe = bool(ids) and known is not None and all(isinstance(v, str) and v in known for v in names)
                accepted.append({"chain": _decode_chain_nested(row[0], kind) if safe else row[0],
                                 "raw_chain": row[0], "raw_index": index,
                                 "deepest": names[-1] if safe else None,
                                 "decoded": "yes" if safe else "raw",
                                 "start": _tuple_iso(row[1]), "end": _tuple_iso(row[2]),
                                 "start_jd": start_jd, "end_jd": end_jd})
            out[name] = {**base, "rows": accepted, "rejected_rows": rejected,
                         "status": "partial" if accepted and rejected else "stored" if accepted else "unavailable"}
            if accepted:
                done += 1
            else:
                skipped.append([name, "no containing interval"])
        except Exception as exc:
            skipped.append([name, str(exc)[:120]])
            out[name] = {**base, "status": "unavailable", "__error__": str(exc)}
    out.update(systems_computed=done, systems_attempted=attempted,
               systems_skipped=len(skipped), skip_reasons=skipped,
               reference_jd=jd_now, requested_depth=level_index)
    return out


def build_muhurta(env, h, jd, place):
    """Muhurta / daily-election data drawn from drik (open to the prompt)."""
    drik = env["drik"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}


    pairs = ["abhijit_muhurta", "amrit_kaalam", "raahu_kaalam", "yamaganda_kaalam",
             "gulikai_kaalam", "durmuhurtam", "varjyam", "gauri_choghadiya",
             "shubha_hora", "panchaka_rahitha", "vidaal_yoga", "aadal_yoga",
             "anandhaadhi_yoga",
             "brahma_muhurtha", "godhuli_muhurtha", "sandhya_periods", "vijaya_muhurtha",
             "nishita_kaala", "nishita_muhurtha", "tamil_jaamam",
             "next_panchaka_days", "pushkara_yoga"]
    for name in pairs:
        fn = getattr(drik, name, None)
        if not fn:
            continue
        try:
            with _quiet():
                res = fn(jd, place)
            out[name] = res
        except Exception as e:
            out[name] = str(e)

    try:
        _py = out.get("pushkara_yoga")
        if isinstance(_py, (list, tuple)) and not _py:
            out["pushkara_yoga"] = {"type": "none", "time": None, "direction": None}
        elif isinstance(_py, (list, tuple)) and len(_py) >= 2:
            _kind = {0: "none", 1: "dwi_pushkara", 2: "tri_pushkara"}.get(int(_py[0]), str(_py[0]))
            out["pushkara_yoga"] = {"type": _kind, "time": _py[1] if len(_py) > 1 else None,
                                    "direction": _py[2] if len(_py) > 2 else None}
    except Exception:
        pass

    try:
        with _quiet():
            _mh = drik.muhurthas(jd, place)
        out["muhurthas_of_day"] = [
            {"name": nm, "auspicious_flag": fl,
             "start_time": (_hours_to_hhmm(tm[0]) if isinstance(tm, (list, tuple)) and tm else None),
             "end_time": (_hours_to_hhmm(tm[1]) if isinstance(tm, (list, tuple)) and len(tm) > 1 else None),
             "start_hours": (tm[0] if isinstance(tm, (list, tuple)) and tm else None),
             "end_hours": (tm[1] if isinstance(tm, (list, tuple)) and len(tm) > 1 else None)}
            for nm, fl, tm in _mh
        ]
        out["muhurthas_note"] = ("30 muhurtas: first 15 span sunrise->sunset (day), the next "
                                 "15 span sunset->sunrise (night). Times are LOCAL hours "
                                 "(night rows may exceed 24 = past midnight).")
    except Exception as e:
        out["muhurthas_of_day"] = str(e)

    try:
        with _quiet():
            _ul = drik.udhaya_lagna_muhurtha(jd, place)
        out["udhaya_lagna_windows"] = [
            {"rising_sign_index": int(r) % 12, "rising_sign": RAASI_NAMES[int(r) % 12],
             "start_time": _hours_to_hhmm(t0), "end_time": _hours_to_hhmm(t1),
             "start_hours": t0, "end_hours": t1}
            for r, t0, t1 in _ul
        ]
    except Exception as e:
        out["udhaya_lagna_windows"] = str(e)


    out["trikalam"] = {}
    for opt in ("raahu kaalam", "yamagandam", "gulikai"):
        try:
            with _quiet():
                out["trikalam"][opt] = drik.trikalam(jd, place, option=opt)
        except Exception as e:
            out["trikalam"][opt] = str(e)


    try:
        drik1 = env.get("drik1")
        if drik1 is not None:
            d1 = {}
            try:
                with _quiet():
                    d1["gauri_chogadiya"] = drik1.gauri_chogadiya(jd, place)
            except Exception as e:
                d1["gauri_chogadiya"] = str(e)
            try:
                with _quiet():
                    _sr = drik.sunrise(jd, place)
                    _sunrise_hms = _sr[-2] if isinstance(_sr, (list, tuple)) and len(_sr) >= 2 else None
                    if _sunrise_hms:
                        _hh, _mm, _ss = (int(x) for x in str(_sunrise_hms).split(":")[:3])
                        d1["udhayadhi_nazhikai"] = drik1.udhayadhi_nazhikai(_tob(h), (_hh, _mm, _ss))
            except Exception as e:
                d1["udhayadhi_nazhikai"] = str(e)
            try:
                with _quiet():
                    d1["day_duration"] = drik1.day_duration(jd, place)
            except Exception as e:
                d1["day_duration"] = str(e)
            d1["note"] = ("drik1 = PyJHora's alternate (Kerala-tradition) panchanga engine. "
                          "udhayadhi_nazhikai = [time from sunrise to birth as 'H:M:S', "
                          "nazhikai value]; 1 nazhikai = 24 minutes.")
            out["drik1_extras"] = d1
    except Exception as e:
        out["drik1_extras"] = str(e)
    return out


def _festivals_for_day(vratha_mod, tithi=None, nakshatra=None):
    """Query `get_festival` for the birth panchanga criteria and union matching festivals.

 PyJHora's `get_festival` matches festival rows against a single criterion (AND), so a row
 can be keyed by tithi OR nakshatra; we query each separately and merge unique names.
 """
    merged = []
    seen = set()
    for kwargs in ({"tithi": tithi}, {"nakshatra": nakshatra}):
        try:
            with _quiet():
                rows = vratha_mod.get_festival(**kwargs)
            if not rows:
                continue
            for row in rows:
                nm = row.get("Festival_en") or row.get("Festival_name") or str(row)
                if nm not in seen:
                    seen.add(nm)
                    merged.append({"festival": nm, "criteria": {k: v for k, v in kwargs.items() if v is not None}})
        except Exception:
            continue
    return {"matching_festivals": merged,
            "note": "Empty list = no named festival falls on this exact tithi/nakshatra."}


_VRATHA_FINDERS = [
    "sankranti_dates", "pournami_dates", "amavasya_dates", "ekadhashi_dates",
    "pradosham_dates", "shivarathri_dates", "durgashtami_dates", "vinayaka_chathurthi_dates",
    "sankatahara_chathurthi_dates", "sashti_dates", "kaalashtami_dates",
    "mahalaya_paksha_dates", "yugadhi_dates", "sathyanarayana_puja_dates", "ashtaka_dates",
    "manvaadhi_dates", "srartha_dates", "srartha_yoga_dates", "chandra_dharshan_dates",
    "moondraam_pirai_dates",
]


def _vratha_dates(vratha_mod, drik, h, place, max_each=8):
    """Run the pyIslam-free vratha/festival date-finders over the birth solar year.

 Each finder returns [(date_tuple, ...values, label), ...]; we compact to the ISO date +
 label (first `max_each`) so the section stays readable while still giving real windows.
 """
    year = h.Date.year
    start = drik.Date(year, 1, 1); end = drik.Date(year, 12, 31)
    out = {}
    for name in _VRATHA_FINDERS:
        fn = getattr(vratha_mod, name, None)
        if not fn:
            continue
        try:
            with _quiet():
                rows = fn(place, start, end)
            entries = []
            for row in rows or []:
                if not isinstance(row, (list, tuple)) or not row:
                    continue
                dat = row[0]
                if isinstance(dat, (list, tuple)) and len(dat) >= 3:
                    iso = f"{int(dat[0]):04d}-{int(dat[1]):02d}-{int(dat[2]):02d}"
                else:
                    iso = str(dat)
                label = row[-1] if isinstance(row, (list, tuple)) and len(row) > 1 else ""
                entries.append({"date": iso, "label": _strip_html(label)})
            out[name] = {"count": len(entries), "dates": entries[:max_each]}
        except Exception as e:
            out[name] = str(e)


    try:
        birth_jd = None
        try:
            from jhora import utils as _u
            birth_jd = _u.julian_day_number((h.Date.year, h.Date.month, h.Date.day), _tob(h))
        except Exception:
            birth_jd = None
        if birth_jd is not None:
            with _quiet():
                _ti = int(drik.tithi(birth_jd, place)[0])
                _ni = int(drik.nakshatra(birth_jd, place)[0])
                _yi = int(drik.yogam(birth_jd, place)[0])
            for lab, fn, idx in (("janma_tithi_dates", getattr(vratha_mod, "tithi_dates", None), [_ti]),
                                 ("janma_nakshatra_dates", getattr(vratha_mod, "nakshathra_dates", None), [_ni]),
                                 ("janma_yoga_dates", getattr(vratha_mod, "yoga_dates", None), [_yi])):
                if not fn:
                    continue
                try:
                    with _quiet():
                        rows = fn(place, start, end, idx)
                    entries = []
                    for row in rows or []:
                        dat = row[0]
                        if isinstance(dat, (list, tuple)) and len(dat) >= 3:
                            iso = f"{int(dat[0]):04d}-{int(dat[1]):02d}-{int(dat[2]):02d}"
                        elif hasattr(dat, "year"):
                            iso = f"{int(dat.year):04d}-{int(dat.month):02d}-{int(dat.day):02d}"
                        else:
                            iso = str(dat)
                        label = row[-1] if len(row) > 1 else ""
                        entries.append({"date": iso, "label": _strip_html(label)})
                    out[lab] = {"index": idx[0], "count": len(entries),
                                "dates": entries[:max_each]}
                except Exception as e:
                    out[lab] = str(e)


        try:
            tp = getattr(vratha_mod, "tithi_pravesha", None)
            if tp:
                with _quiet():
                    rows = tp(drik.Date(h.Date.year, h.Date.month, h.Date.day), _tob(h), place)
                entries = []
                for row in rows or []:
                    dat, tim, lab = (list(row) + [None, None, None])[:3]
                    if isinstance(dat, (list, tuple)) and len(dat) >= 3:
                        iso = f"{int(dat[0]):04d}-{int(dat[1]):02d}-{int(dat[2]):02d}"
                    elif hasattr(dat, "year"):
                        iso = f"{int(dat.year):04d}-{int(dat.month):02d}-{int(dat.day):02d}"
                    else:
                        iso = str(dat)
                    ent = {"date": iso}
                    if isinstance(tim, (int, float)) and not isinstance(tim, bool):
                        ent["time"] = _hours_to_hhmm(tim)
                        ent["time_raw_hours"] = round(float(tim), 4)
                    elif tim is not None:
                        ent["time"] = str(tim)
                    if isinstance(lab, str):
                        ent["tithi_month_name"] = _strip_html(lab)
                    elif lab is not None:
                        ent["label_raw"] = (round(float(lab), 4)
                                            if isinstance(lab, (int, float)) and not isinstance(lab, bool)
                                            else str(lab))
                    entries.append(ent)
                out["tithi_pravesha_current_year"] = {
                    "count": len(entries),
                    "dates": entries,
                    "note": ("Birth-tithi anniversary dates in the current year (same tithi AND lunar "
                             "month as birth). If label_raw is numeric, this build returned no name "
                             "string — quote the date/time only."),
                }
        except Exception as e:
            out["tithi_pravesha_current_year"] = {"dates": [], "__error__": str(e)}
    except Exception:
        pass
    return out


def build_vratha(env, h, jd, place):
    """Vratha / festival anchors and panchaka (uses drik.panchaka where available)."""
    drik = env["drik"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    try:
        out["panchaka_days"] = s(drik.panchaka_rahitha, jd, place)
    except Exception as e:
        out["panchaka_days"] = str(e)
    try:
        out["shiva_vaasa"] = s(drik.shiva_vaasa, jd, place)
    except Exception as e:
        out["shiva_vaasa"] = str(e)
    try:
        out["agni_vaasa"] = s(drik.agni_vaasa, jd, place)
    except Exception as e:
        out["agni_vaasa"] = str(e)
    try:
        out["yogini_vaasa"] = s(drik.yogini_vaasa, jd, place)
    except Exception as e:
        out["yogini_vaasa"] = str(e)
    try:
        out["disha_shool"] = s(drik.disha_shool, jd, place)
    except Exception as e:
        out["disha_shool"] = str(e)

    try:
        from jhora.panchanga import vratha as _vr


        _hijri_ok = _ensure_hijri() is not None
        try:
            if _hijri_ok:
                out["festivals_of_day"] = s(_vr.get_festivals_of_the_day, jd, place)
            else:
                out["festivals_of_day"] = \
                    "not_computed: jhora.panchanga.hijri unimportable (pyIslam shim or " \
                    "'hijridate' package unavailable)"
        except Exception as _e_fd:
            out["festivals_of_day"] = {"__error__": str(_e_fd)}

        try:
            if _hijri_ok:
                _d0 = drik.Date(h.Date.year, h.Date.month, h.Date.day)
                _d1 = drik.Date(h.Date.year + 1, h.Date.month, h.Date.day)
                with _quiet():
                    out["festivals_year_after_birth"] = _vr.get_festivals_between_the_dates(_d0, _d1, place)
            else:
                out["festivals_year_after_birth"] = \
                    "not_computed: jhora.panchanga.hijri unimportable (pyIslam shim or " \
                    "'hijridate' package unavailable)"
        except Exception as _e_fy:
            out["festivals_year_after_birth"] = {"__error__": str(_e_fy)}


        try:
            _d0c = drik.Date(h.Date.year, h.Date.month, h.Date.day)
            _d1c = drik.Date(h.Date.year, h.Date.month, h.Date.day)

            import datetime as _dtc
            _end = (dt.datetime(h.Date.year, h.Date.month, h.Date.day).date()
                    + _dtc.timedelta(days=90))
            _d1c = drik.Date(_end.year, _end.month, _end.day)
            with _quiet():
                _cj = _vr.conjunctions(place, _d0c, _d1c, 10.0)
            out["conjunctions_birth_plus_90d"] = {
                "rows": _cj,
                "__note__": ("vratha.conjunctions(place, from, to, "
                             "minimum_separation_longitude=10) — days when any two "
                             "grahas are within 10 degrees; a vratha (observance) "
                             "signal in the classical texts.")}
        except Exception as _e_cj:
            out["conjunctions_birth_plus_90d"] = {"__error__": str(_e_cj)}

        _ti = None; _ni = None
        with _quiet():
            _tr = drik.tithi(jd, place); _nr = drik.nakshatra(jd, place)
        if isinstance(_tr, (list, tuple)) and _tr:
            _ti = int(_tr[0])
        if isinstance(_nr, (list, tuple)) and _nr:
            _ni = int(_nr[0])
        out["festival_query"] = _festivals_for_day(_vr, tithi=_ti, nakshatra=_ni)

        out["vratha_dates"] = _vratha_dates(_vr, drik, h, place)
    except Exception as e:
        out["festival_query"] = str(e)
    try:
        import jhora.panchanga.pancha_paksha as _pp
        dob_t = (h.Date.year, h.Date.month, h.Date.day)
        nak = None
        with _quiet():
            nak = drik.nakshatra(jd, place)
        pksh = 1
        with _quiet():
            pksh = _pp._get_paksha(jd, place)


        try:
            pksh = int(pksh)
        except Exception:
            if isinstance(pksh, (list, tuple)) and pksh:
                try:
                    pksh = int(pksh[0])
                except Exception:
                    pksh = 1
            else:
                pksh = 1
        bird = None
        if nak and isinstance(nak, (list, tuple)):
            try:
                bird = _pp._get_birth_bird_from_nakshathra(int(nak[0]), int(pksh))
            except Exception:
                bird = None
        bird = bird[0] if isinstance(bird, tuple) else bird
        out["pancha_paksha"] = s(_pp.construct_pancha_pakshi_information,
                                 dob_t, _tob(h), place, nakshathra_bird_index=bird)
    except Exception as e:
        out["pancha_paksha"] = str(e)


    try:
        from jhora.panchanga import vratha as _vr16
        _start16 = drik.Date(h.Date.year, h.Date.month, h.Date.day)
        _types16 = [
            "pradosham", "sankranti", "amavasya", "pournami", "ekadhashi", "sashti",
            "sankatahara_chathurthi", "vinayaka_chathurthi", "shivarathri",
            "chandra_dharshan", "moondraam_pirai", "srartha", "ashtaka", "manvaadhi",
            "yugadhi", "mahalaya_paksha", "sathyanarayana_puja", "durgashtami",
            "kaalashtami",
        ]
        _nxt = {}
        for _vt in _types16:
            try:
                with _quiet():
                    _rows = _vr16.special_vratha_dates(place, _start16, None,
                                                       vratha_type=_vt)
                _ents = []
                for _row in (_rows or [])[:1]:
                    if not isinstance(_row, (list, tuple)) or not _row:
                        continue
                    _dat = _row[0]
                    if isinstance(_dat, (list, tuple)) and len(_dat) >= 3:
                        _iso = "%04d-%02d-%02d" % (int(_dat[0]), int(_dat[1]), int(_dat[2]))
                    elif hasattr(_dat, "year"):
                        _iso = "%04d-%02d-%02d" % (int(_dat.year), int(_dat.month), int(_dat.day))
                    else:
                        _iso = str(_dat)
                    _ent = {"date": _iso}
                    if (len(_row) > 2 and isinstance(_row[1], (int, float))
                            and isinstance(_row[2], (int, float))
                            and not isinstance(_row[1], bool)):
                        _ent.update(_span_times(_row[1], _row[2]))
                    elif (len(_row) > 1 and isinstance(_row[1], (int, float))
                          and not isinstance(_row[1], bool)):
                        _ent["time"] = _hours_to_hhmm(_row[1])
                    _lab = _row[-1] if len(_row) > 1 and isinstance(_row[-1], str) else None
                    if _lab:
                        _ent["label"] = _strip_html(_lab)
                    _ents.append(_ent)
                _nxt[_vt] = _ents[0] if _ents else None
            except Exception as e:
                _nxt[_vt] = {"__error__": str(e)}
        out["next_special_vratha"] = {
            "from_birth_date": "%04d-%02d-%02d" % (h.Date.year, h.Date.month, h.Date.day),
            "by_type": _nxt,
            "__note__": ("vratha.special_vratha_dates(..., end_date=None) = the "
                         "NEXT occurrence of each vratha type after birth. Year-range "
                         "lists remain under vratha_dates (dedicated finders).")}
    except Exception as e:
        out["next_special_vratha"] = {"__error__": str(e)}
    return out


def build_eclipse(env, h, jd, place):


    drik = env["drik"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    try:
        from jhora.panchanga import eclipse as ec
    except Exception as e:
        return {"__error__": str(e)}
    out["solar_eclipse"] = s(drik.is_solar_eclipse, jd, place)
    try:
        out["is_lunar_eclipse"] = s(drik.is_lunar_eclipse, jd, place)
    except Exception:
        out["is_lunar_eclipse"] = {"__error__": "drik.is_lunar_eclipse not available in this build"}
    out["next_solar_eclipse"] = s(ec.next_solar_eclipse, jd, place, show_maximum_eclipse_global_location=True)
    out["next_lunar_eclipse"] = s(ec.next_lunar_eclipse, jd, place, show_maximum_eclipse_global_location=True)
    out["prev_solar_eclipse"] = s(ec.next_solar_eclipse, jd, place, search_backward=True, show_maximum_eclipse_global_location=True)
    return out


def build_match(env, h, jd, place, planet_positions, other):
    """Marriage compatibility vs a partner's coordinates/dob (Ashtakoota porutham)."""
    try:
        from jhora.horoscope.match import compatibility as comp
    except Exception as e:
        return {"__error__": str(e)}
    out = {}
    try:
        date = dt.datetime.strptime(other["date"], "%Y-%m-%d").date()


        has_loc = bool(other.get("place") or
                       (other.get("lat") is not None and other.get("lon") is not None))
        if not has_loc:
            return {"__error__": "match requires --match-lat/--match-lon (or --match-place) for the partner"}
        if other.get("place"):


            try:
                oh = env["Horoscope"](
                    place_with_country_code=other["place"],
                    date_in=env["drik"].Date(date.year, date.month, date.day),
                    birth_time=other["time"])
            except SystemExit:
                return {"__error__": ("partner Horoscope could not geocode --match-place "
                                      "'%s' (PyJHora calls exit()); pass partner "
                                      "--match-lat/--match-lon (and --match-tz) instead"
                                      % other.get("place"))}
            if other.get("tz") is not None:
                out["timezone_note"] = (
                    "--match-place was given: PyJHora geocodes the partner's timezone "
                    "from the place name, so an explicit --match-tz (%s) is NOT applied "
                    "in this mode (library behavior). Use --match-lat/--match-lon with "
                    "--match-tz for manual control." % other["tz"])
        else:


            _ptz = other.get("tz")           
            _ptz_src = "explicit --match-tz"
            if _ptz is None:
                try:
                    _pt = str(other.get("time") or "12:00:00")
                    _pjd_local = env["utils"].julian_day_number(
                        (date.year, date.month, date.day),
                        (int(_pt[:2]), int(_pt[3:5]), 0))


                    _rz = _place_tz_offset(
                        env["utils"], other.get("lat"), other.get("lon"),
                        _pjd_local)
                    if _rz is not None:
                        _ptz = float(_rz)
                        _ptz_src = ("resolved from the partner's coordinates via the "
                                    "library's utils.get_place_timezone_offset "
                                    "(DST-aware at the partner's birth date)")
                except Exception:
                    _ptz = None
            if _ptz is None:
                _ptz = getattr(place, "timezone", None)
                if _ptz is None:
                    _ptz = getattr(h, "timezone_offset", None)
                _ptz_src = ("the native's timezone (last-resort fallback — the partner's "
                            "coordinates could not be resolved to a timezone)")
            other["tz"] = _ptz
            try:
                oh = env["Horoscope"](
                    latitude=other.get("lat"), longitude=other.get("lon"),
                    timezone_offset=_ptz,
                    date_in=env["drik"].Date(date.year, date.month, date.day),
                    birth_time=other["time"])
            except SystemExit:
                return {"__error__": ("partner Horoscope rejected the given location/timezone "
                                      "(PyJHora calls exit() — e.g. timezone_offset=None); "
                                      "pass an explicit --match-tz or --match-place")}
            if _ptz_src != "explicit --match-tz":
                out["timezone_note"] = (
                    "--match-tz was omitted; the partner timezone used was %s h — %s. "
                    "If this is wrong, re-run with an explicit --match-tz — Moon "
                    "nakshatra and all poruthams shift with it."
                    % (round(float(_ptz), 4) if _ptz is not None else None, _ptz_src))
        opp = env["charts"].rasi_chart(oh.julian_day, oh.Place)
        op = _planetary_longitude(opp)
        mp = _planetary_longitude(planet_positions)


        try:
            _dosha = env["dosha"]
            def _mang(parts):
                with _quiet():
                    r_exc = _dosha.manglik(parts, apply_exceptions=True)
                    r_raw = _dosha.manglik(parts, apply_exceptions=False)
                return {
                    "present": (bool(r_exc[0]) if isinstance(r_exc, (list, tuple)) else r_exc),
                    "present_before_exceptions": (bool(r_raw[0])
                                                  if isinstance(r_raw, (list, tuple)) else r_raw),
                    "exceptions_applied": (bool(r_exc[1]) if isinstance(r_exc, (list, tuple))
                                           and len(r_exc) > 1 else None),
                    "exception_indices": (list(r_exc[2]) if isinstance(r_exc, (list, tuple))
                                          and len(r_exc) > 2 else None),
                }
            _mn = _mang(planet_positions)
            _mpn = _mang(opp)
            _nf, _pf = _mn["present"], _mpn["present"]
            if _nf and _pf:
                _verdict = ("both partners are Manglik — traditionally treated as "
                            "mutually neutralizing (no dosha between them)")
            elif _nf is False and _pf is False:
                _verdict = "balanced — neither partner is Manglik"
            else:
                _side = "native" if _nf else "partner"
                _verdict = ("one-sided Manglik (the %s) — traditional texts advise "
                            "caution/remedies; compare present_before_exceptions and "
                            "exception_indices on both sides for mitigations" % _side)
            out["manglik_compatibility"] = {
                "native": _mn, "partner": _mpn, "verdict": _verdict,
                "convention": ("dosha.manglik(positions, apply_exceptions=True/False) — "
                               "identical to the native's doshas.manglik section; the "
                               "partner is evaluated on the partner's own rasi positions. "
                               "The mutual-neutralization verdict is the common "
                               "traditional reading, not a PyJHora output."),
            }
        except Exception as e:
            out["manglik_compatibility"] = {"__error__": str(e)}


        native_gender = str(other.get("gender") or "male").lower()
        partner_gender = str(other.get("match_gender") or "female").lower()
        if native_gender == partner_gender:
            male_is_native = True
            _g_note = ("both sides given as '%s' — Ashtakoota is directional; the NATIVE "
                       "was used as the male/boy side by convention. Pass opposite "
                       "--gender/--match-gender values for the classical direction."
                       % native_gender)
        else:
            male_is_native = (native_gender == "male")
            _g_note = None
        boy_pp, girl_pp = (mp, op) if male_is_native else (op, mp)
        out["genders"] = {"native": native_gender, "partner": partner_gender,
                          "boy_side": "native" if male_is_native else "partner",
                          "girl_side": "partner" if male_is_native else "native"}
        if _g_note:
            out["genders"]["note"] = _g_note

        boy_nak = _nakshatra_index(boy_pp["Moon"]) + 1
        girl_nak = _nakshatra_index(girl_pp["Moon"]) + 1
        boy_pad = _nakshatra_of_long(boy_pp["Moon"])[1]
        girl_pad = _nakshatra_of_long(girl_pp["Moon"])[1]
        boy_nak_name = _nakshatra_of_long(boy_pp["Moon"])[0]
        girl_nak_name = _nakshatra_of_long(girl_pp["Moon"])[0]
        out["boy_moon"] = {"nakshatra": boy_nak_name, "nakshatra_number": boy_nak,
                           "pada": boy_pad,
                           "whose": ("native (%s)" % native_gender) if male_is_native
                                    else ("partner (%s)" % partner_gender)}
        out["girl_moon"] = {"nakshatra": girl_nak_name, "nakshatra_number": girl_nak,
                            "pada": girl_pad,
                            "whose": ("partner (%s)" % partner_gender) if male_is_native
                                     else ("native (%s)" % native_gender)}
        try:


            _mm = env.get("_match_method") or "North"
            a = comp.Ashtakoota(boy_nakshatra_number=boy_nak, boy_paadham_number=boy_pad,
                                girl_nakshatra_number=girl_nak, girl_paadham_number=girl_pad,
                                method=_mm)


            _scale_txt = ("numeric 0..36 Ashtakoota points"
                          if str(_mm).lower() == "north" else
                          ("boolean Dasa-Koota (South/Tamil 10 poruthams); total = passes 0..10"
                           if str(_mm).lower() == "south" else
                           "method-dependent (5.0: non-North methods may return boolean pass/fail lists)"))
            out["match_method"] = {"method": _mm, "scale": _scale_txt}
            if str(_mm).lower() == "south":


                def _ps(fn):
                    try:
                        return bool(fn())
                    except Exception:
                        return "__error__"
                out["dasa_koota_breakdown"] = {
                    "dina": _ps(a.dina_porutham_south),
                    "gana": _ps(a.gana_porutham_south),
                    "mahendra": _ps(a.mahendra_porutham_south),
                    "sthree_dheerga": _ps(a.sthree_dheerga_porutham_south),
                    "yoni": _ps(a.yoni_porutham_south),
                    "raasi": _ps(a.raasi_porutham_south),
                    "raasi_adhipathi": _ps(a.raasi_adhipathi_porutham_south),
                    "vasiya": _ps(a.vasiya_porutham_south),
                    "rajju": _ps(a.rajju_porutham_south),
                    "vedha": _ps(a.vedha_porutham_south),
                }
                _dk_passes = sum(1 for _v in out["dasa_koota_breakdown"].values()
                                 if _v is True)
                out["dasa_koota_total"] = _dk_passes
                out["dasa_koota_max"] = int(getattr(
                    comp, "max_compatibility_score_south", 10))
                out["dasa_koota_note"] = (
                    "South-Indian / Tamil DASA-KOOTA "
                    "matching — ten BOOLEAN poruthams; dasa_koota_total = number "
                    "passed out of dasa_koota_max (10). The 36-point North Ashtakoota "
                    "scale does NOT apply; varna and naadi are excluded from this "
                    "system by design. dina_porutham_south counts from the BOY's "
                    "nakshatra (Tamil panchangam convention — direction-sensitive; "
                    "the engine keeps its boy/girl slot assignment). Common Tamil "
                    "practice weights rajju and dina most heavily; 7+/10 is "
                    "conventionally workable, 8+/10 good. Upstream quirk disclosed: "
                    "the library's compatibility_score_south is commented out inside "
                    "a docstring in 5.0, so the total is summed here from the ten "
                    "library predicates (the library's own formula).")
            else:

                def _p(fn):
                    try:
                        r = fn()
                        return {"score": _clean(r[0]), "max": r[1]} if isinstance(r, (tuple, list)) and len(r) >= 2 else _clean(r)
                    except Exception:
                        return {"__error__": "n/a"}
                out["poruthams"] = {
                    "varna": _p(a.varna_porutham),
                    "vasiya": _p(a.vasiya_porutham),
                    "dina_tara": _p(a.dina_porutham),
                    "gana": _p(a.gana_porutham),
                    "yoni": _p(a.yoni_porutham),
                    "maitri": _p(a.maitri_porutham),
                    "raasi": _p(a.raasi_porutham),
                    "naadi": _p(a.naadi_porutham),
                }
                score = a.compatibility_score()

                if isinstance(score, (list, tuple)) and len(score) >= 9:
                    out["ashtakoota_total"] = float(score[8])
                    out["ashtakoota_max"] = 36
                    out["ashtakoota_breakdown"] = {
                        "varna": score[0], "vasiya": score[1], "gana": score[2],
                        "dina_tara": score[3], "yoni": score[4], "maitri": score[5],
                        "raasi": score[6], "naadi": score[7],
                    }
                    extra = len(score) >= 13
                    if extra:
                        out["special_poruthams"] = {
                            "mahendra": _clean(score[9]), "vedha": _clean(score[10]),
                            "rajju": _clean(score[11]), "sthree_dheerga": _clean(score[12]),
                        }
                else:
                    out["ashtakoota_score"] = score


            def _mbool(fn):
                try:
                    return bool(fn())
                except Exception:
                    return "__error__"
            try:
                out["extra_poruthams_r21"] = {
                    "bahut_porutham": _mbool(a.bahut_porutham),
                    "tara_porutham": _mbool(a.tara_porutham),
                    "__note__": ("Ashtakoota.bahut_porutham (progeny-abundance "
                                 "signal) and tara_porutham (the standalone Tara koota) — "
                                 "additional jhora predicates.")}
            except Exception as _e21:
                out["extra_poruthams_r21"] = {"__error__": str(_e21)}
            if env.get("_match_search"):
                try:
                    _ms = comp.Match(
                        boy_nakshatra_number=boy_nak if male_is_native else girl_nak,
                        boy_paadham_number=boy_pad if male_is_native else girl_pad,
                        girl_nakshatra_number=girl_nak if male_is_native else boy_nak,
                        girl_paadham_number=girl_pad if male_is_native else boy_pad,
                        minimum_score=18.0,
                        check_for_mahendra_porutham=True,
                        check_for_vedha_porutham=True,
                        check_for_rajju_porutham=True,
                        check_for_shreedheerga_porutham=True,
                        method=_mm)
                    _found = _ms.get_matching_partners()
                    out["matching_partners_search"] = {
                        "result": _found,
                        "__note__": ("Match.get_matching_partners with "
                                     "minimum_score=18/36 + mahendra/vedha/rajju/"
                                     "sthree-dheerga checks; the native's nakshatra "
                                     "was placed in the boy slot when the native is "
                                     "male (library slot convention), else girl slot.")}
                except Exception as _e_ms:
                    out["matching_partners_search"] = {"__error__": str(_e_ms)}
        except Exception as e:
            out["ashtakoota_raw"] = str(e)
    except Exception as e:
        out["match"] = str(e)
    return out


def _clean(v):
    """Best-effort turn a porutham return value into a printable value."""
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        return _strip_html(v)
    return str(v)


def _nakshatra_index(longitude):
    span = 360.0 / 27.0
    return int(longitude / span) % 27


def _varga_factors():
    """The divisional factors `vargas_all` covers.

 We START from PyJHora's own standard list `const.division_chart_factors` (which in this
 build is [1,2,3,4,5,6,7,8,9,10,11,12,16,20,24,27,30,40,45,60,81,108,144]) and append the
 extended factors we verified resolve at runtime via `charts.divisional_chart`'s custom
 fallback (D72 Shashtiamsa and D150 Nadiamsa — neither is in the standard list here).
 Each factor is labeled `standard` vs `extended` so the *comment* no longer over-claims
 that every listed factor is standard .
 """
    std = []
    try:
        import jhora.const as _c
        std = [int(x) for x in getattr(_c, "division_chart_factors", []) if isinstance(x, (int, float, str))]
    except Exception:
        std = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16, 20, 24, 27, 30, 40, 45, 60, 81, 108, 144]


    extended = [72, 150]        

    allf = list(dict.fromkeys([int(x) for x in std] + extended))
    std_set = set(int(x) for x in std)
    return allf, std_set


_VARGAS_ALL, _STANDARD_VARGAS = _varga_factors()


def _dasha_catalog_verify():
    """Introspect the installed PyJHora and report which catalog module/function pairs
 actually resolve. This makes the catalog's correctness verifiable instead of assumed
 (it answers the recurring 'speculative dasha entries' question empirically)."""
    import importlib as _il
    verified = {}
    for name, module, fn_name, lt in DASHA_CATALOG:
        try:
            mod = _il.import_module("jhora.horoscope.dhasa." + module)
            has_fn = _resolve_dasha_fn(mod, fn_name) is not None
            has_run = hasattr(mod, "get_running_dhasa_for_given_date")
            verified[name] = {"module": module, "fn": fn_name,
                              "fn_ok": bool(has_fn), "running_ok": bool(has_run),
                              "lord_type": lt}
        except Exception as e:
            verified[name] = {"module": module, "fn": fn_name,
                              "fn_ok": False, "running_ok": False, "error": str(e)[:80]}
    ok = [n for n, v in verified.items() if v.get("fn_ok")]
    return {"total": len(verified), "fn_ok": len(ok),
            "catalog_validated": ok, "catalog_missing": [n for n, v in verified.items() if not v.get("fn_ok")]}


_DASHA_CATALOG_VALIDATION = None


def _get_dasha_catalog_validation():
    global _DASHA_CATALOG_VALIDATION
    if _DASHA_CATALOG_VALIDATION is None:
        _DASHA_CATALOG_VALIDATION = _dasha_catalog_verify()
    return _DASHA_CATALOG_VALIDATION


def _features():
    """Machine-readable feature-availability summary ."""
    import importlib as _il

    run = 0
    for name, module, _f, _lt in DASHA_CATALOG:
        try:
            if getattr(_il.import_module("jhora.horoscope.dhasa." + module),
                       "get_running_dhasa_for_given_date", None):
                run += 1
        except Exception:
            continue
    return {
        "sections": len([k for k in SECTIONS if k != "transits"]),
        "default_sections": [k for k, (_, on) in SECTIONS.items() if on],
        "full_sections": [k for k in SECTIONS],
        "dasha_systems": len(DASHA_CATALOG),
        "dasha_catalog_validated": _get_dasha_catalog_validation(),
        "dasha_systems_with_running": run,
        "divisional_charts": len(_VARGAS_ALL),
        "yogas_scanned_dynamically": "yogas_all" in SECTIONS,
        "festival_date_finders": len(_VRATHA_FINDERS),
        "requires_flag": {
            "transits": "--transit YYYY-MM-DD",
            "fine_dasha": "--fine-dasha 'START,END'",
            "match": "--match-date ... (partner DOB)",
            "running_dashas": "--now YYYY-MM-DD",
            "full_deep_tables": "--full (or --sections ...)",
            "experiments": "--experiments (EXPERIMENTAL research predictors; --experiments-deep "
                           "adds the heavy degree-locked scan; --marriage-window 'Y1,Y2' scopes years)",
            "alt_engines": "--alt-engines (Surya-Siddhanta crosschecks; also included by --full)",
            "prediction": "--prediction (bundled library prose + life-span bracket; also "
                          "included by --full; NOT part of the default fact-sheet run)",
            "prashna": "--prashna (wrapper horary; --prashna-number N --prashna-system kp249|nadi108|nadi150 --query-house 1..12)",
        },
        "optional_dependency": {
            "pyIslam": "only for hijri/month-based festival listing (festivals_of_day)",
            "geocoder/geopy": "only when passing --place / --match-place (place name)",
        },
        "_surface": {
            "vedic_weekday": "panchanga.vedic_weekday (sunrise-to-sunrise = vaara)",
            "karana_lord": "panchanga.karana.lord via utils.karana_lord",
            "nakshathra_lord": "panchanga.moon_nakshatra.library_lord via utils.nakshathra_lord",
            "sphuta_longitudes_varga": "sphutas.library_longitudes_by_varga D1/D9/D10",
            "saham_longitudes_varga": "sahams.__divisional__ D9/D10 (D1 named keys unchanged)",
            "special_lagna_varga": "special.special_lagna_longitudes_by_varga D9/D10",
            "next_special_vratha": "vratha.next_special_vratha (underscore keys)",
            "skipped": "Horoscope.get_ava_saha_yoga_* (HTML of S13/S14); yoga 700 aliases; named varga charts; *_old/*_raw; hijri/pyIslam; empty raja_yoga_bv_raman",
        },
    }


def _house_forms(planet_positions):
    """Build the several PyJHora planet-position conventions the house/relationship
 functions expect, from the file's canonical `[[pid,[sign,deg]],['L',...]]` list.

 Returns a dict with:
 listform -> `[[pid,(house0,lon_in_sign),...], ['L',(sign0,0)]]` (house_from_asc 0-based)
 sign_list -> 12-entry list indexed by SIGN (Aries=0) of '/' joined planet ids
 house_list -> 12-entry list indexed by HOUSE-from-asc of '/' joined planet ids (+ 'L' at asc)
 asc_sign, ppl (name->abs longitude)
 """
    ppl = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(ppl[LAGNA])
    listform = [["L", (asc_sign, 0.0)]]
    sign_list = ["" for _ in range(12)]
    house_list = ["" for _ in range(12)]
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        sign = _sign_of_long(ppl[p])
        house = (sign - asc_sign) % 12
        lon = _deg_in_sign(ppl[p])
        listform.append([pid, (house, lon)])
        s = str(pid)
        sign_list[sign] = (sign_list[sign] + "/" + s).strip("/")
        house_list[house] = (house_list[house] + "/" + s).strip("/")


    sign_list[asc_sign] = (sign_list[asc_sign] + "/" + "L").strip("/")
    house_list[0] = (house_list[0] + "/" + "L").strip("/") if house_list[0] else "L"
    return {"listform": listform, "sign_list": sign_list, "house_list": house_list,
            "asc_sign": asc_sign, "ppl": ppl}


def _house_list_of_planets(house_list):
    """Decode a '/' joined house_list of planet ids into a list of names (keeping 'Lagna')."""
    out = []
    for cell in house_list:
        names = []
        for token in str(cell).split("/"):
            token = token.strip()
            if not token:
                continue
            names.append("Lagna" if token == "L" else _decode_planet_id(int(token)))
        out.append(names)
    return out


def build_house_systems(env, h, jd, place, planet_positions):
    """House systems beyond whole-sign: bhava chart/houses, KP, stronger planet/rasi,
 order of planets & rasis by strength, relationship (natural/temp/compound), drishti
 (graha & rasi), rudra/brahma/maheshwara/trishoola/longevity, kendras/panaparas/apoklimas."""
    charts = env["charts"]
    house = env["house"]
    drik = env["drik"]
    out = {}
    F = _house_forms(planet_positions)
    sign_list = F["sign_list"]; house_list = F["house_list"]; asc_sign = F["asc_sign"]
    listform = F["listform"]

    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}


    out["bhava_chart"] = s(charts.bhava_chart, jd, place)


    bhouses = s(charts.bhava_houses, jd, place)
    if isinstance(bhouses, dict):
        _bh = {}
        for k, v in bhouses.items():
            nm = "Lagna" if k == "L" else _decode_planet_id(int(k) if str(k).isdigit() else k)
            try:
                _bh[nm] = int(v)
            except Exception:
                _bh[nm] = v
        out["bhava_houses"] = _bh
        out["bhava_houses_note"] = ("body -> house number 1..12 exactly as charts.bhava_houses "
                                    "returns it (bhava-madhya convention; near boundaries this can "
                                    "differ from bhava_cusps_decoded occupancy — both are library "
                                    "outputs, faithfully passed through).")
    else:
        out["bhava_houses"] = bhouses

    _bo = env.get("_bhava_opts") or {}
    cusps = s(charts.bhava_chart_houses, jd, place,
              **({"bhava_starts_with_ascendant": True} if _bo.get("starts_with_asc") else {}))
    out["bhava_chart_houses"] = cusps


    try:
        const_ = env["const"]
        _method = _bo.get("method")
        if _method is None:
            _method = getattr(const_, "bhaava_madhya_method", 1)
        else:
            try:
                _method = int(_method)
            except Exception:
                _method = str(_method)
        _ref = {"sun": 0, "moon": 1}.get(str(_bo.get("reference") or "").lower())
        _middle = not bool(_bo.get("asc_start"))
        _is_western = isinstance(_method, str)
        _prev_west = getattr(const_, "include_western_house_systems", False)
        if _is_western:
            const_.include_western_house_systems = True
        try:
            with _quiet():
                _rows = charts._bhaava_madhya_new(
                    jd=jd, place=place, bhava_madhya_method=_method,
                    reference_planet_for_ascendant=_ref,
                    ascendant_is_middle_of_house=_middle)
        finally:
            if _is_western:
                const_.include_western_house_systems = _prev_west
        _houses = []


        for _pos, item in enumerate(_rows or []):
            try:
                b0, b1, b2 = (float(x) for x in item[1])
                _houses.append({
                    "house": _pos + 1,
                    "house_rasi": RAASI_NAMES[int(item[0]) % 12],
                    "begin": {"longitude": round(b0, 4), "sign": RAASI_NAMES[int(b0 // 30) % 12]},
                    "cusp": {"longitude": round(b1, 4), "sign": RAASI_NAMES[int(b1 // 30) % 12]},
                    "end": {"longitude": round(b2, 4), "sign": RAASI_NAMES[int(b2 // 30) % 12]},
                    "occupants": [("Lagna" if x == "L" else _decode_planet_id(x)) for x in item[2]]})
            except Exception:
                _houses.append(item)
        _label = None
        try:
            ahs = getattr(const_, "available_house_systems", None)
            ahs = ahs() if callable(ahs) else ahs      
            _label = dict(ahs).get(_method, dict(ahs).get(str(_method)))
        except Exception:
            pass
        out["bhava_method_selected"] = {
            "method": _method, "method_name": _label,
            "reference_planet_for_ascendant": (_bo.get("reference") or "lagna (default)"),
            "ascendant_is_middle_of_house": _middle,
            "houses": _houses,
            "note": ("Cusps from charts._bhaava_madhya_new for the SELECTED house system "
                     "(--bhava-method / --bhava-from / --bhava-asc-start). The rest of this "
                     "document remains WHOLE-SIGN; use this block only when the chosen "
                     "degree-based system is explicitly wanted."),
        }
        try:
            ahs2 = getattr(const_, "available_house_systems", None)
            ahs2 = ahs2() if callable(ahs2) else ahs2
            out["available_house_systems"] = ({str(k): v for k, v in dict(ahs2).items()}
                                              if isinstance(ahs2, dict) else ahs2)
        except Exception as e:
            out["available_house_systems"] = str(e)
    except Exception as e:
        out["bhava_method_selected"] = {"__error__": str(e)}


    kpin = [[pid, (hbi + 1, lon)] for pid, (hbi, lon) in listform if pid != "L"]
    try:
        kp = charts.get_KP_lords_from_planet_positions(kpin)
        out["KP_lords"] = kp
    except Exception as e:
        out["KP_lords"] = str(e)


    out["stronger_planet"] = s(house.stronger_planet_from_planet_positions, planet_positions)
    out["order_of_planets_by_strength"] = s(house.order_of_planets_by_strength, planet_positions)
    out["order_of_raasis_by_strength"] = s(house.order_of_raasis_by_strength, planet_positions)


    try:
        votes = {i: 0 for i in range(12)}
        pairs = {}
        for i in range(12):
            for j in range(i + 1, 12):
                try:
                    with _quiet():
                        win = house.stronger_rasi_from_planet_positions(planet_positions, i, j)
                    if win is not None:
                        pairs[f"{RAASI_NAMES[i]}_vs_{RAASI_NAMES[j]}"] = RAASI_NAMES[int(win) % 12]
                        if isinstance(win, (int, float)):
                            votes[int(win) % 12] += 1
                except Exception:
                    continue
        out["stronger_rasi_pairs"] = pairs
        out["stronger_rasi_rank"] = [RAASI_NAMES[s] for s, _ in sorted(votes.items(), key=lambda kv: -kv[1])]
    except Exception as e:
        out["stronger_rasi_pairs"] = str(e)


    for lab, fn in (("natural_friends", house.natural_friends_of_planets),
                    ("natural_enemies", house.natural_enemies_of_planets),
                    ("natural_neutral", house.natural_neutral_of_planets)):
        try:
            r = fn(sign_list)
            if isinstance(r, dict):
                out[lab] = {_decode_planet_id(k): _decode_planet_id_list(v) for k, v in r.items()}
            else:
                out[lab] = r
        except Exception as e:
            out[lab] = str(e)
    try:
        out["temporary_friends"] = {_decode_planet_id(k): _decode_planet_id_list(v)
                                    for k, v in house._get_temporary_friends_of_planets(sign_list).items()}
    except Exception as e:
        out["temporary_friends"] = str(e)
    try:
        out["temporary_enemies"] = {_decode_planet_id(k): _decode_planet_id_list(v)
                                    for k, v in house._get_temporary_enemies_of_planets(sign_list).items()}
    except Exception as e:
        out["temporary_enemies"] = str(e)
    try:


        _CR_NAMES = {4: "Adhimitra(great friend)", 3: "Mitra(friend)",
                     2: "Neutral", 1: "Shatru(enemy)", 0: "Adhishatru(great enemy)"}
        _crm = house._get_compound_relationships_of_planets(sign_list)
        if isinstance(_crm, (list, tuple)) and _crm and isinstance(_crm[0], (list, tuple)):
            _comp = {}
            for p in range(len(_crm)):
                pn = _decode_planet_id(p)
                row = {}
                for p1 in range(len(_crm[p])):
                    row[_decode_planet_id(p1)] = _CR_NAMES.get(int(_crm[p][p1]), int(_crm[p][p1]))
                _comp[pn] = row
            out["compound_relations"] = _comp
        else:
            out["compound_relations"] = _crm
    except Exception as e:
        out["compound_relations"] = str(e)
    try:
        out["karakas"] = {"naisargika": [ _decode_planet_id(x) for x in house.naisargika_karakas()],
                          "chara": [_decode_planet_id(x) for x in house.chara_karakas(planet_positions)],
                          "sthira": [_decode_planet_id(x) for x in house.sthira_karakas(planet_positions)]}
    except Exception as e:
        out["karakas"] = str(e)


    out["graha_drishti"] = {}
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        r = s(house.graha_drishti_of_the_planet, sign_list, pid)
        out["graha_drishti"][p] = _decode_planet_id_list(r) if isinstance(r, (list, tuple)) else r
    rdris = s(house.raasi_drishti_from_chart, sign_list)


    def _dc_map(d):
        return {RAASI_NAMES[int(k)]: v for k, v in d.items()} if isinstance(d, dict) else d
    def _dc_sign(d):
        if isinstance(d, dict):
            return {RAASI_NAMES[int(k)]: [RAASI_NAMES[int(x) % 12] for x in v] for k, v in d.items()}
        return d
    def _dc_house(d):
        if isinstance(d, dict):

            return {RAASI_NAMES[int(k)]: [("H%d" % (int(x) % 12 + 1)) for x in v] for k, v in d.items()}
        return d
    def _dc_planet(d):
        if isinstance(d, dict):
            return {RAASI_NAMES[int(k)]: [_decode_planet_id(int(x)) for x in v] for k, v in d.items()}
        return d
    if isinstance(rdris, (tuple, list)) and len(rdris) == 3:
        out["raasi_drishti_on_rasi"] = _dc_sign(rdris[0])
        out["raasi_drishti_on_houses"] = _dc_house(rdris[1])
        out["raasi_drishti_on_planets"] = _dc_planet(rdris[2])
    elif isinstance(rdris, (tuple, list)) and len(rdris) == 2:
        out["raasi_drishti_on_rasi"] = _dc_sign(rdris[0])
        out["raasi_drishti_on_houses"] = _dc_house(rdris[1])
    else:
        out["raasi_drishti_from_chart"] = rdris
    out["aspected_houses_by_planet"] = {}
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        r = s(house.aspected_houses_of_the_planet, sign_list, pid)
        out["aspected_houses_by_planet"][p] = r if not isinstance(r, (list, tuple)) \
            else [f"H{int(x)%12+1}" for x in r]


    out["kendras"] = [((asc_sign + k) % 12) for k in (0, 3, 6, 9)]
    out["panaparas"] = [((asc_sign + k) % 12) for k in (1, 4, 7, 10)]
    out["apoklimas"] = [((asc_sign + k) % 12) for k in (2, 5, 8, 11)]
    out["kendra_signs"] = {i: RAASI_NAMES[s] for i, s in enumerate(out["kendras"])}

    try:
        d9 = charts.divisional_chart(jd, place, divisional_chart_factor=9)
        ppl9 = _planetary_longitude(d9)
        vt = [p for p in PLANET_ORDER if _sign_of_long(F["ppl"][p]) == _sign_of_long(ppl9[p])]
        out["vargottama"] = vt
    except Exception as e:
        out["vargottama"] = str(e)


    out["rudra"] = s(house.rudra, planet_positions)
    out["brahma"] = s(house.brahma, planet_positions)
    out["maheshwara"] = s(house.maheshwara, _dob(h), _tob(h), place)
    out["trishoola_rasis"] = s(house.trishoola_rasis, planet_positions)
    out["longevity"] = s(house.longevity, _dob(h), _tob(h), place)


    try:
        ppl17 = F["ppl"]
        pairs = {}
        for lab, a, b in (("lagna_moon", LAGNA, "Moon"),
                          ("lagna_sun", LAGNA, "Sun"),
                          ("moon_sun", "Moon", "Sun")):
            try:
                r1 = _sign_of_long(ppl17[a]); r2 = _sign_of_long(ppl17[b])

                with _quiet():
                    cls = house.longevity_of_pair(r1 % 3, r2 % 3)
                pairs[lab] = {"rasi_1": RAASI_NAMES[r1], "rasi_2": RAASI_NAMES[r2],
                              "class_index": cls,
                              "sign_types": (r1 % 3, r2 % 3)}
            except Exception as e:
                pairs[lab] = {"__error__": str(e)}
        out["longevity_of_sign_pairs"] = {
            "pairs": pairs,
            "__note__": ("house.longevity_of_pair = lookup in const.longevity "
                         "by (rasi1, rasi2). Keys 0/1/2 are the library's own class "
                         "indices (sign-type pairing), NOT death predictions. Distinct "
                         "from house.longevity() above and the aayu section.")}
    except Exception as e:
        out["longevity_of_sign_pairs"] = {"__error__": str(e)}
    out["functional_benefic_lord_houses"] = s(house.functional_benefic_lord_houses, asc_sign)
    out["functional_malefic_lord_houses"] = s(house.functional_malefic_lord_houses, asc_sign)


    out["planets_in_house_from_lagna"] = _house_list_of_planets(house_list)


    p_to_h = env["utils"].get_planet_house_dictionary_from_planet_positions(planet_positions)
    _apk = getattr(house, "get_planets_in_apoklimas", None) or getattr(house, "get_planets_in_apklimas", None)
    _plc = getattr(house, "get_planets_in_quadrants", None) or getattr(house, "are_planets_in_quadrants", None)
    for lab, fn in (("in_quadrants", _plc),
                    ("in_trines", getattr(house, "get_planets_in_trines", None)),
                    ("in_panapharas", getattr(house, "get_planets_in_panapharas", None)),
                    ("in_apoklimas", _apk),
                    ("in_dushthanas", getattr(house, "get_planets_in_dushthanas", None)),
                    ("in_upachayas", getattr(house, "get_planets_in_upachayas", None)),
                    ("in_chathusras", getattr(house, "get_planets_in_chathusras", None))):
        if fn is None:
            continue
        try:
            r = fn(p_to_h)
            if isinstance(r, (list, tuple)):
                out[lab] = [("Lagna" if x == "L" else _decode_planet_id(x)) for x in r]
            else:
                out[lab] = r
        except Exception as e:
            out[lab] = str(e)


    out["category_membership_note"] = (
        "Category sets computed by PyJHora's house predicates over rasi-relative houses "
        "(1=quadrant/trine member): planets in the Lagna sign ARE included in in_quadrants "
        "and in_trines; 'Lagna' appears in the lists when the library returns the 'L' marker.")


    bc = s(charts.bhava_chart, jd, place)
    if isinstance(bc, (list, tuple)):
        out["bhava_cusps_decoded"] = []
        for _i, item in enumerate(bc):
            try:
                rasi, (s1, s2, s3), pids = item[0], item[1], item[2]
                out["bhava_cusps_decoded"].append({
                    "house": _i + 1,
                    "raasi": RAASI_NAMES[int(rasi) % 12],
                    "raasi_index": int(rasi) % 12,
                    "cusp_degrees": [round(float(x), 2) for x in (s1, s2, s3)],
                    "planets": [("Lagna" if x == "L" else _decode_planet_id(x)) for x in pids],
                })
            except Exception:
                out["bhava_cusps_decoded"].append(item)


    def _dec_ids_mixed(v, kind):
        """Decode a list/'/'-string of ids of one domain (sign/planet/house)."""
        if v is None:
            return None
        items = v.split("/") if isinstance(v, str) and v else (list(v) if isinstance(v, (list, tuple)) else [v])
        outl = []
        for x in items:
            if isinstance(x, str) and not x.strip():
                continue
            try:
                xi = int(x)
            except Exception:
                outl.append(x)
                continue
            if kind == "sign":
                outl.append(RAASI_NAMES[xi % 12])
            elif kind == "planet":
                outl.append(_decode_planet_id(xi))
            elif kind == "house":
                outl.append("H%d" % (xi % 12 + 1))
            else:
                outl.append(xi)
        return outl


    out["planet_aspect_details"] = {}
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        row = {}
        row["associations"] = _dec_ids_mixed(
            s(house.associations_of_the_planet, sign_list, planet_positions, pid), "planet") \
            if hasattr(house, "associations_of_the_planet") else None
        try:
            with _quiet():
                row["associations"] = _dec_ids_mixed(
                    house.associations_of_the_planet(house_to_planet_list=sign_list,
                                                     planet_positions=planet_positions,
                                                     planet=pid), "planet")
        except Exception as e:
            row["associations"] = str(e)
        for lab, fn, kind in (("planets_aspecting_it", getattr(house, "planets_aspecting_the_planet", None), "planet"),
                              ("raasis_aspecting_it", getattr(house, "raasis_aspecting_the_planet", None), "sign"),
                              ("houses_aspecting_it", getattr(house, "houses_aspecting_the_planet", None), "house"),
                              ("planets_it_aspects", getattr(house, "aspected_planets_of_the_planet", None), "planet"),
                              ("raasis_it_aspects", getattr(house, "aspected_rasis_of_the_planet", None), "sign")):
            if fn is None:
                continue
            try:
                with _quiet():
                    row[lab] = _dec_ids_mixed(fn(sign_list, pid), kind)
            except Exception as e:
                row[lab] = str(e)
        out["planet_aspect_details"][p] = row

    out["raasi_aspect_details"] = {}
    for r in range(12):
        row = {}
        for lab, fn, kind in (("planets_aspecting_sign", getattr(house, "planets_aspecting_the_raasi", None), "planet"),
                              ("raasis_aspecting_sign", getattr(house, "raasis_aspecting_the_raasi", None), "sign"),
                              ("houses_aspecting_sign", getattr(house, "houses_aspecting_the_raasi", None), "house"),
                              ("planets_sign_aspects", getattr(house, "aspected_planets_of_the_raasi", None), "planet"),
                              ("houses_sign_aspects", getattr(house, "aspected_houses_of_the_raasi", None), "house"),
                              ("raasis_sign_aspects", getattr(house, "aspected_raasis_of_the_raasi", None), "sign"),
                              ("raasi_drishti_on_sign", getattr(house, "raasi_drishti_of_the_raasi", None), "sign")):
            if fn is None:
                continue
            try:
                with _quiet():
                    row[lab] = _dec_ids_mixed(fn(sign_list, r), kind)
            except Exception as e:
                row[lab] = str(e)
        out["raasi_aspect_details"][RAASI_NAMES[r]] = row

    _lagna_groups = {}
    for lab, fn in (("trines", getattr(house, "trines_of_the_raasi", None)),
                    ("trikona_aspects", getattr(house, "trikona_aspects_of_the_raasi", None)),
                    ("chathusra_aspects", getattr(house, "chathusra_aspects_of_the_raasi", None)),
                    ("kendra_aspects", getattr(house, "kendra_aspects_of_the_raasi", None)),
                    ("upachaya_aspects", getattr(house, "upachaya_aspects_of_the_raasi", None)),
                    ("dushthana_aspects", getattr(house, "dushthana_aspects_of_the_raasi", None)),
                    ("quadrants", getattr(house, "quadrants_of_the_raasi", None)),
                    ("panapharas", getattr(house, "panapharas_of_the_raasi", None)),
                    ("apoklimas", getattr(house, "apoklimas_of_the_raasi", None)),
                    ("dushthanas", getattr(house, "dushthanas_of_the_raasi", None)),
                    ("upachayas", getattr(house, "upachayas_of_the_raasi", None)),
                    ("chathusras", getattr(house, "chathusras_of_the_raasi", None)),
                    ("aspected_kendras", getattr(house, "aspected_kendras_of_raasi", None))):
        if fn is None:
            continue
        try:
            with _quiet():
                _lagna_groups[lab] = _dec_ids_mixed(fn(asc_sign), "sign")
        except Exception as e:
            _lagna_groups[lab] = str(e)
    out["lagna_sign_aspect_groups"] = _lagna_groups

    _misc = {}
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        prow = {}
        try:
            _ph = p_to_h.get(pid)
            with _quiet():
                prow["is_yogakaraka"] = bool(house.is_yoga_kaaraka(asc_sign, pid, _ph))
        except Exception as e:
            prow["is_yogakaraka"] = str(e)
        try:
            with _quiet():
                prow["strong_signs"] = _dec_ids_mixed(house.strong_signs_of_planet(pid), "sign")
        except Exception as e:
            prow["strong_signs"] = str(e)
        _misc[p] = prow
    out["planet_functional_extras"] = _misc
    try:
        with _quiet():
            out["functional_neutral_lord_signs"] = _dec_ids_mixed(
                house.functional_neutral_lord_houses(asc_sign), "sign")
    except Exception as e:
        out["functional_neutral_lord_signs"] = str(e)
    try:
        with _quiet():
            _moon_sign = _sign_of_long(F["ppl"]["Moon"])
            _sr = house.stronger_rasi(sign_list, asc_sign, _moon_sign)
        out["stronger_rasi_lagna_vs_moon"] = {
            "lagna_sign": RAASI_NAMES[asc_sign], "moon_sign": RAASI_NAMES[_moon_sign],
            "stronger": (RAASI_NAMES[int(_sr) % 12] if isinstance(_sr, (int, float)) else _sr)}
    except Exception as e:
        out["stronger_rasi_lagna_vs_moon"] = str(e)
    try:
        with _quiet():
            out["lagna_sign_owner"] = _decode_planet_id(house.house_owner(sign_list, asc_sign))
    except Exception as e:
        out["lagna_sign_owner"] = str(e)
    try:
        with _quiet():
            _rj = house.rudra_from_jd_place(jd, place)

        if isinstance(_rj, (list, tuple)) and len(_rj) >= 3:
            out["rudra_from_jd_place"] = {
                "rudra_sign": RAASI_NAMES[int(_rj[0]) % 12],
                "second_sign": RAASI_NAMES[int(_rj[1]) % 12],
                "trishoola_signs": [RAASI_NAMES[int(x) % 12] for x in _rj[2]]}
        else:
            out["rudra_from_jd_place"] = _rj
    except Exception as e:
        out["rudra_from_jd_place"] = str(e)
    try:
        with _quiet():
            out["maheshwara_from_planet_positions"] = _decode_planet_id(
                house.maheshwara_from_planet_positions(planet_positions))
    except Exception as e:
        out["maheshwara_from_planet_positions"] = str(e)

    def _dec_longs(v):
        try:
            return [{"house": i + 1, "longitude": round(float(x), 4),
                     "sign": RAASI_NAMES[int(float(x) // 30) % 12],
                     "degree_in_sign": round(float(x) % 30, 4)} for i, x in enumerate(v)]
        except Exception:
            return v
    _bmv = {}
    for lab, fn, kw in (("default", getattr(drik, "bhaava_madhya", None), {}),
                        ("swe_porphyry_P", getattr(drik, "bhaava_madhya_swe", None), {"house_code": "P"}),
                        ("kp", getattr(drik, "bhaava_madhya_kp", None), {}),
                        ("sripathi", getattr(drik, "bhaava_madhya_sripathi", None), {})):
        if fn is None:
            continue
        try:
            with _quiet():
                try:
                    _bmv[lab] = _dec_longs(fn(jd, place, **kw))
                except TypeError:


                    _alt = {"house_code": "hsys", "hsys": "house_code"}
                    _kw2 = {_alt.get(k, k): v for k, v in kw.items()}
                    if _kw2 == kw:
                        raise
                    with _quiet():
                        _bmv[lab] = _dec_longs(fn(jd, place, **_kw2))
        except Exception as e:
            _bmv[lab] = str(e)
    try:
        with _quiet():


            _bvfn = getattr(drik, "bhaava_madhya_bv_raman", None)
            if _bvfn is not None:
                _bvr = _bvfn(jd, place)
            else:
                _bvr = charts._bhaava_madhya_new(jd=jd, place=place, bhava_madhya_method=4)
        rows = []


        for _pos, item in enumerate(_bvr):
            try:
                (b0, b1, b2), pls = item[1], item[2]
                rows.append({"house": _pos + 1,
                             "house_rasi": RAASI_NAMES[int(item[0]) % 12],
                             "begin_middle_end_longitudes": [round(float(x), 4) for x in (b0, b1, b2)],
                             "occupants": [("Lagna" if x == "L" else _decode_planet_id(x)) for x in pls]})
            except Exception:
                rows.append(item)
        _bmv["bv_raman"] = rows
    except Exception as e:
        _bmv["bv_raman"] = str(e)
    _bmv["note"] = ("Bhava madhyas = house midpoints under 4 doctrines. The engine's "
                    "houses remain WHOLE-SIGN; these are the degree-based alternatives "
                    "PyJHora can compute (SWE-Porphyry / KP / Sripathi / BV Raman).")


    try:
        _ukp = env["utils"]; _dkp = drik
        _kp_cusp_fn = getattr(_dkp, "bhaava_madhya_kp", None)
        _kp_lord_fn = getattr(_ukp, "kp_lords_for_longitude", None)
        if _kp_cusp_fn and _kp_lord_fn:
            with _quiet():
                _cusps = _kp_cusp_fn(jd, place)
            _rows = []
            for _i, _cl in enumerate(list(_cusps)[:12]):
                _cl = float(_cl) % 360.0
                _lab = "C%d" % (_i + 1)
                _res = _kp_lord_fn(_lab, _cl, include_sign_lord=True, levels=5)
                _v = _res[_lab] if isinstance(_res, dict) else _res

                _rows.append({
                    "house": _i + 1,
                    "cusp_longitude": round(_cl, 4),
                    "cusp_sign": RAASI_NAMES[int(_cl // 30) % 12],
                    "cusp_degree_in_sign": round(_cl % 30, 4),
                    "kp_star_number_1_249": int(_v[0]),
                    "sign_lord": _planet_name(_v[1]),
                    "star_lord": _planet_name(_v[2]),
                    "sub_lord": _planet_name(_v[3]),
                    "pratyantara_lord": _planet_name(_v[4]),
                    "sookshma_lord": _planet_name(_v[5]),
                    "praana_lord": _planet_name(_v[6]),
                    "deha_lord": _planet_name(_v[7]) if len(_v) > 7 else None,
                })
            _bmv["kp_cuspal_lords"] = {
                "cusps": _rows,
                "__note__": ("Wrapper-composed from library primitives: cusps = "
                             "drik.bhaava_madhya_kp (Placidus per docstring; house 1 cusp "
                             "= ascendant, house 10 cusp = MC), lords = "
                             "utils.kp_lords_for_longitude (library KP micro-lord "
                             "calculator; Vimshottari-proportional sub/pratyantara/"
                             "sookshma/praana/deha from the star lord) + the KP star "
                             "number (1..249). Use for KP cuspal sub-lord analysis; the "
                             "engine's houses remain WHOLE-SIGN elsewhere."),
            }
        else:
            _bmv["kp_cuspal_lords"] = {
                "__error__": "drik.bhaava_madhya_kp or utils.kp_lords_for_longitude "
                             "absent in this build"}
    except Exception as e:
        _bmv["kp_cuspal_lords"] = {"__error__": str(e)}
    out["bhava_madhya_variants"] = _bmv


    try:
        _lons13 = _planetary_longitude(planet_positions)
        _asc13 = _sign_of_long(_lons13[LAGNA])
        _star13 = {p: _nak_lord_of_long(_lons13[p]) for p in PLANET_ORDER}

        def _four_fold13(house_of_planet, lord_of_house):
            by_p = {p: {"level_1": [], "level_2": [], "level_3": [], "level_4": []}
                    for p in PLANET_ORDER}
            by_h = {hh: {"level_1": [], "level_2": [], "level_3": [], "level_4": []}
                    for hh in range(1, 13)}
            for p in PLANET_ORDER:
                sl = _star13.get(p)
                ph = house_of_planet.get(p)
                if ph:                                    
                    by_p[p]["level_2"].append(ph)
                    by_h[ph]["level_2"].append(p)
                for hh in range(1, 13):                   
                    if lord_of_house.get(hh) == p:
                        by_p[p]["level_4"].append(hh)
                        by_h[hh]["level_4"].append(p)
                if sl:                                    
                    sl_h = house_of_planet.get(sl)
                    if sl_h:
                        by_p[p]["level_1"].append(sl_h)
                        by_h[sl_h]["level_1"].append(p)
                    for hh in range(1, 13):
                        if lord_of_house.get(hh) == sl:
                            by_p[p]["level_3"].append(hh)
                            by_h[hh]["level_3"].append(p)
            for p in by_p:
                for lv in by_p[p]:
                    by_p[p][lv] = sorted(set(by_p[p][lv]))
            for hh in by_h:
                for lv in by_h[hh]:
                    by_h[hh][lv] = sorted(set(by_h[hh][lv]),
                                          key=PLANET_ORDER.index)
            return {"by_planet": by_p,
                    "by_house": {str(hh): by_h[hh] for hh in range(1, 13)}}


        _ws_houses13 = {p: _house_number(_asc13, _sign_of_long(_lons13[p]))
                        for p in PLANET_ORDER}
        _ws_lords13 = {hh: SIGN_LORDS[(_asc13 + hh - 1) % 12]
                       for hh in range(1, 13)}
        _ws_frame13 = _four_fold13(_ws_houses13, _ws_lords13)

        _kp_frame13 = None
        try:
            with _quiet():
                _cusps13 = [float(c) % 360.0
                            for c in list(drik.bhaava_madhya_kp(jd, place))[:12]]
            if len(_cusps13) == 12:
                def _cusp_house13(lon):
                    for i in range(12):
                        lo = _cusps13[i]
                        hi = _cusps13[(i + 1) % 12]
                        if lo <= hi:
                            if lo <= lon < hi:
                                return i + 1
                        elif lon >= lo or lon < hi:        
                            return i + 1
                    return None
                _kp_houses13 = {p: _cusp_house13(_lons13[p]) for p in PLANET_ORDER}
                _kp_lords13 = {hh: SIGN_LORDS[int(_cusps13[hh - 1] // 30) % 12]
                               for hh in range(1, 13)}
                _kp_frame13 = _four_fold13(_kp_houses13, _kp_lords13)
        except Exception:
            _kp_frame13 = None
        out["kp_significators"] = {
            "whole_sign_frame": _ws_frame13,
            "kp_cuspal_frame": (_kp_frame13 if _kp_frame13 is not None else
                                {"__error__": "drik.bhaava_madhya_kp unavailable"}),
            "convention": (
                "KP four-fold significators, priority "
                "A > B > C > D — level_1/A: planet is in the STAR of an occupant "
                "of the house; level_2/B: planet OCCUPIES the house; level_3/C: "
                "planet is in the STAR of the house's lord; level_4/D: planet IS "
                "the house's sign lord. by_planet lists the houses each planet "
                "signifies; by_house lists the planets signifying each house "
                "(keys '1'..'12'). whole_sign_frame counts houses from the lagna "
                "sign (engine convention, == core.planets[].house); kp_cuspal_"
                "frame uses the Placidus drik.bhaava_madhya_kp cusps (orthodox "
                "KP) for occupancy and cusp-sign lords — the SAME cusps as "
                "bhava_madhya_variants.kp_cuspal_lords. Rahu/Ketu signify through "
                "star lord and occupancy (levels A–C); they own no houses in the "
                "7-lord scheme (the Jaimini/KP co-lordship variant Ketu~Scorpio / "
                "Rahu~Aquarius is disclosed, not applied). For KP event timing, "
                "intersect these significators with kp_cuspal_lords' star/sub "
                "lords — a house delivers through planets signifying it at the "
                "highest applicable level whose sub-lord also activates it."),
        }
    except Exception as e:
        out["kp_significators"] = {"__error__": str(e)}

    try:
        with _quiet():
            _bm = charts.benefics_and_malefics(jd, place)
        if isinstance(_bm, (list, tuple)) and len(_bm) == 2:
            out["functional_benefics_malefics"] = {
                "benefics": _dec_ids_mixed(_bm[0], "planet"),
                "malefics": _dec_ids_mixed(_bm[1], "planet"),
                "note": "charts.benefics_and_malefics(jd, place) — functional (lagna-based) lists."}
        else:
            out["functional_benefics_malefics"] = _bm
    except Exception as e:
        out["functional_benefics_malefics"] = str(e)
    try:
        with _quiet():
            _pk = charts.get_pachakadi_sambhandha(planet_positions)


        _rel_names = ["paachaka", "bodhaka", "kaaraka", "vedhaka"]
        _pkdec = {}
        for k, v in (_pk or {}).items():
            nm = _decode_planet_id(k)
            try:
                idx = int(v[0])
                ent = v[1]
                _pkdec[nm] = {
                    "relation": _rel_names[idx] if idx < len(_rel_names) else idx,
                    "relation_index": idx,
                    "with_planet": _decode_planet_id(ent[0]),
                    "house_offset_from_planet": int(ent[1]),
                    "table_char": (str(ent[2]) if ent[2] else None),
                }
            except Exception:
                _pkdec[nm] = v
        out["pachakadi_sambhandha"] = _pkdec
        out["pachakadi_sambhandha_note"] = (
            "Panchakadi relation satisfied at birth for each listed planet: relation is one of "
            "paachaka/bodhaka/kaaraka/vedhaka; with_planet sits house_offset_from_planet houses "
            "from the key planet; table_char 'E' is the library's own vedha-table marker.")
    except Exception as e:
        out["pachakadi_sambhandha"] = str(e)
    try:
        with _quiet():
            out["order_planets_from_kendras_of_lagna_sign"] = _dec_ids_mixed(
                charts.order_planets_from_kendras_of_raasi(planet_positions, asc_sign), "planet")
    except Exception as e:
        out["order_planets_from_kendras_of_lagna_sign"] = str(e)


    try:
        utils = env["utils"]
        _c1d = utils.get_house_planet_list_from_planet_positions(planet_positions)
        pin = {}
        for r in range(12):
            try:
                ids = house.planets_in_the_house(r, chart_1d=_c1d, planet_positions=planet_positions)
                names = []
                for i in (ids or []):
                    if isinstance(i, str) and not str(i).isdigit():
                        names.append("Lagna" if str(i).upper() == "L" else str(i))
                    else:
                        ii = int(i)
                        names.append(PLANET_ORDER[ii] if 0 <= ii < len(PLANET_ORDER) else str(ii))
                pin[RAASI_NAMES[r]] = names
            except Exception as e:
                pin[RAASI_NAMES[r]] = "__error__: %s" % e
        out["planets_in_each_raasi"] = pin
    except Exception as e:
        out["planets_in_each_raasi"] = {"__error__": str(e)}
    try:
        sign_of = {}
        for row in planet_positions or []:
            try:
                sign_of[str(row[0])] = int(row[1][0])
            except Exception:
                continue
        h_of = {k: ((v - asc_sign) % 12) + 1 for k, v in sign_of.items()}
        moon_h = h_of.get("1")
        sun_h = h_of.get("0")   
        rel = {}
        for p in PLANET_ORDER:
            pid = _planet_id(p)
            ph = h_of.get(str(pid)) if pid is not None else None
            if ph is None:
                continue
            rel[p] = {
                "house_from_lagna": ph,
                "relative_house_from_lagna": s(house.get_relative_house_of_planet, 1, ph),
                "relative_house_from_moon": (s(house.get_relative_house_of_planet, moon_h, ph)
                                             if moon_h is not None else None),
                "relative_house_from_sun": (s(house.get_relative_house_of_planet, sun_h, ph)
                                            if sun_h is not None else None),
            }
        if "L" in h_of:
            rel["Lagna"] = {
                "house_from_lagna": h_of["L"],
                "relative_house_from_moon": (s(house.get_relative_house_of_planet, moon_h, h_of["L"])
                                             if moon_h is not None else None),
                "relative_house_from_sun": (s(house.get_relative_house_of_planet, sun_h, h_of["L"])
                                            if sun_h is not None else None),
            }
        out["relative_houses"] = rel
    except Exception as e:
        out["relative_houses"] = {"__error__": str(e)}
    return out


def _as_int(v):
    """Coerce a value likely to be a numpy integer to a plain Python int (JSON-safe)."""
    try:
        if hasattr(v, "item"):
            return int(v.item())
        if isinstance(v, float) and float(v).is_integer():
            return int(v)
        return v
    except Exception:
        return v


def _normalize_int_grid(grid):
    """Recursively convert numpy ints to plain ints in a nested list."""
    if isinstance(grid, (list, tuple)):
        return [_normalize_int_grid(x) for x in grid]
    return _as_int(grid)


def _normalize_int_tuple(tup):
    """Normalize a tuple of arrays/lists (pindas) to plain ints."""
    if isinstance(tup, (list, tuple)):
        return [_normalize_int_tuple(x) for x in tup]
    return _as_int(tup)


def _try_arg_sets(fn, arg_sets):
    """Call `fn` with each candidate arg-set until one succeeds; return the result.
 The candidate order is the KNOWN-correct signature first, so robust fallback never
 overrides a working call ."""
    last = None
    for args in arg_sets:
        try:
            with _quiet():
                return fn(*args)
        except Exception as e:
            last = e
    return {"__error__": str(last)}


_SHADBALA_COMPONENTS = [
    ("sthana_bala", "_sthana_bala"), ("dig_bala", "_dig_bala"),
    ("kaala_bala", "_kaala_bala"), ("drik_bala", "_drik_bala"),
    ("naisargika_bala", "_naisargika_bala"), ("cheshta_bala", "_cheshta_bala"),
    ("ana_bala", "_anayadya_bala"), ("uchcha_bala", "_uchcha_bala"),
    ("kendra_bala", "_kendra_bala"), ("sapthavargaja_bala", "_sapthavargaja_bala"),
    ("drekkana_bala", "_drekkana_bala"), ("navamsa_bala", "_navamsa_bala"),
    ("divaratri_bala", "_divaratri_bala"), ("nathonnata_bala", "_nathonnath_bala"),
    ("paksha_bala", "_paksha_bala"), ("tribhaga_bala", "_tribhaga_bala"),
    ("abda_bala", "_abda_bala"), ("masa_bala", "_masa_bala"),
    ("vaara_bala", "_vaara_bala"), ("hora_bala", "_hora_bala"),
    ("ayana_bala", "_ayana_bala"), ("yuddha_bala", "_yuddha_bala"),
    ("ishta_phala", "_ishta_phala"), ("subha_phala", "_subha_rashmi"),
]


def build_strength_full(env, h, jd, place, planet_positions):
    """Every Shadbala sub-component + the vargeeya/vimsopaka balas + shad_bala total.

 Each component is a list in planet order (Sun..Saturn) which we label; the
 special ones that need different inputs are guarded individually."""
    strength = env["strength"]
    charts = env["charts"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}

    out["shad_bala"] = s(strength.shad_bala, jd, place)


    out["shad_bala_summary"] = _decode_shadbala_summary(out.get("shad_bala"),
                                                        env["const"])


    const = env["const"]
    utils = env["utils"]
    def _shadbala_args(fn_name):
        if fn_name in ("_uchcha_bala", "_kendra_bala"):
            return (planet_positions,)
        if fn_name in ("_drekkana_bala", "_navamsa_bala"):
            factor = 3 if fn_name == "_drekkana_bala" else 9
            try:


                _n = getattr(const, "_pp_count_upto_ketu", 10)
                _dv = charts.divisional_chart(
                    jd, place, divisional_chart_factor=factor)[:_n]
                return (utils.get_planet_house_dictionary_from_planet_positions(_dv),)
            except Exception:
                return None
        return (jd, place)
    for lab, fn_name in _SHADBALA_COMPONENTS:
        fn = getattr(strength, fn_name, None)
        if not fn:
            out[lab] = {"__error__": f"Upstream strength function {fn_name} unavailable."}
            continue
        args = _shadbala_args(fn_name)
        if args is None:
            out[lab] = {"__error__": f"{lab}: divisional chart unavailable; not computable"}
            continue
        try:
            r = fn(*args)
            if fn_name in ("_drekkana_bala", "_navamsa_bala") and isinstance(r, dict):
                r = {_decode_planet_id(k): v for k, v in r.items()}
            out[lab] = r
        except Exception as e:


            out[lab] = {"__error__": f"{lab}: {e} (not computable in this PyJHora build; "
                                    f"the composed shad_bala total is unaffected)"}

    for lab, fn in (("pancha_vargeeya", strength.pancha_vargeeya_bala),
                    ("dwadhasa_vargeeya", strength.dwadhasa_vargeeya_bala)):
        try:
            out[lab] = fn(jd, place)
        except Exception as e:
            out[lab] = str(e)

    out["bhava_bala"] = s(strength.bhava_bala, jd, place)
    out["bhava_drishti_bala"] = s(strength.bhava_drishti_bala, jd, place)
    out["harsha_bala"] = s(strength.harsha_bala, _dob(h), _tob(h), place)


    for n in ["vimsopaka_shadvarga_of_planets", "vimsopaka_sapthavarga_of_planets",
              "vimsopaka_dasavarga_of_planets", "vimsopaka_shodhasavarga_of_planets",
              "vaiseshikamsa_shadvarga_of_planets", "vaiseshikamsa_sapthavarga_of_planets",
              "vaiseshikamsa_dhasavarga_of_planets", "vaiseshikamsa_shodhasavarga_of_planets"]:
        fn = getattr(charts, n, None)
        if fn:
            out[n.replace("_of_planets", "")] = _try_arg_sets(
                fn, [(jd, place), (planet_positions,), (jd, place, planet_positions)])


    try:
        _ip12 = out.get("ishta_phala")
        if isinstance(_ip12, (list, tuple)) and len(_ip12) == 7:
            out["kashta_phala_complement"] = [round(60.0 - float(v), 4)
                                              for v in _ip12]
            out["ishta_kashta_note"] = (
                "ishta_phala = the library's own 0..60 dignity "
                "score (higher = more benefic results in the planet's dashas and "
                "significant transits); kashta_phala_complement = 60 − ishta_phala, "
                "wrapper-defined on the library's scale using the documented complement formula and "
                "modern software convention. The classical rashmi-product ishta/"
                "kashta doctrine is absent from PyJHora and was not reimplemented "
                "(disclosed, not invented). subha_phala (_subha_rashmi) is the "
                "library's separate auspicious-ray value.")
        else:
            out["kashta_phala_complement"] = {"__error__": "ishta_phala unavailable"}
    except Exception as e:
        out["kashta_phala_complement"] = {"__error__": str(e)}


    try:
        for _k12 in list(out.keys()):
            _v12 = out[_k12]
            if isinstance(_v12, (list, tuple)) and len(_v12) == 7 and all(
                    isinstance(x, (int, float)) and not isinstance(x, bool)
                    for x in _v12):
                out[_k12 + "_by_planet"] = {PLANET_NAMES[i]: round(float(x), 4)
                                            for i, x in enumerate(_v12)}
        out["by_planet_note"] = (
            "every raw 7-element component list in this "
            "section now has a decoded <key>_by_planet twin (row order Sun, Moon, "
            "Mars, Mercury, Jupiter, Venus, Saturn — the library's shadbala order, "
            "verified against shad_bala's own rows). Raw lists remain unchanged for "
            "backward parity; 12-element lists (bhava_bala etc.) are per-HOUSE and "
            "are deliberately NOT planet-twinned.")
    except Exception:
        pass
    return out


def build_ashtakavarga_deep(env, h, jd, place, planet_positions):
    """Full Ashtakavarga: binna + samudhaya + prastara, sodhana (trikona/ekadhipatya),
 sodhya pindas, and vimsopaka — using the correct house-indexed notation."""
    utils = env["utils"]
    ashtakavarga = env["ashtakavarga"]
    charts = env["charts"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}

    h2p = utils.get_house_planet_list_from_planet_positions(planet_positions)
    out["houses_sign_indexed"] = h2p
    res = None
    try:
        res = ashtakavarga.get_ashtaka_varga(h2p)
        out["binna_ashtakavarga"] = res[0]
        out["samudhaya_ashtakavarga"] = res[1]
        out["prastara_ashtakavarga"] = res[2]
    except Exception as e:
        out["__error__"] = str(e)


    try:
        if res and len(res) > 1 and isinstance(res[1], (list, tuple)):
            _sav = [int(v) for v in res[1]]
            _lagna_sign = _sign_of_long(_planetary_longitude(planet_positions)[LAGNA])
            out["samudhaya_by_sign"] = {RAASI_NAMES[i]: _sav[i] for i in range(12)}
            out["samudhaya_by_house"] = {("H%d" % hh): _sav[(_lagna_sign + hh - 1) % 12]
                                         for hh in range(1, 13)}


            out["binna_by_sign"] = {
                (BAV_ROW_NAMES[pi] if pi < len(BAV_ROW_NAMES) else f"Row_{pi}"):
                    {RAASI_NAMES[i]: int(v) for i, v in enumerate(row)}
                for pi, row in enumerate(res[0])}
            out["bindu_labels_note"] = (
                "binna rows follow PyJHora's BAV "
                "order (get_ashtaka_varga docstring '0=Sun..7=Lagnam'): index 0 = "
                "Sun, then Moon, Mars, Mercury, Jupiter, Venus, Saturn, and index 7 "
                "= LAGNA — the ascendant's own BAV row. The previous label used "
                "PLANET_NAMES[7] = 'Rahu', mislabeling the Lagna row (Rahu/Ketu have "
                "NO BAV rows). samudhaya index 0 = Aries. *_by_house uses whole-sign "
                "houses counted from the lagna sign.")
    except Exception:
        pass  


    binna = res[0] if res else None
    trikona = None
    if binna is not None:


        try:
            trikona = ashtakavarga._trikona_sodhana(copy.deepcopy(binna))
            out["sodhana_trikona"] = _normalize_int_grid(trikona)
        except Exception as e:
            out["sodhana_trikona"] = str(e)
        try:
            out["sodhana_ekadhipatya"] = _normalize_int_grid(
                ashtakavarga._ekadhipatya_sodhana(trikona, h2p))
        except Exception as e:
            out["sodhana_ekadhipatya"] = str(e)
        try:
            out["sodhya_pindas"] = _normalize_int_tuple(
                ashtakavarga.sodhaya_pindas(copy.deepcopy(binna), h2p))


            _sp12 = out["sodhya_pindas"]
            if isinstance(_sp12, (list, tuple)) and len(_sp12) == 3 and all(
                    isinstance(a, (list, tuple)) and len(a) == 7 for a in _sp12):
                _n7 = PLANET_NAMES[:7]
                out["sodhya_pindas_decoded"] = {
                    "raasi_pindas": {_n7[i]: int(v) for i, v in enumerate(_sp12[0])},
                    "graha_pindas": {_n7[i]: int(v) for i, v in enumerate(_sp12[1])},
                    "shodhya_pindas": {_n7[i]: int(v) for i, v in enumerate(_sp12[2])},
                    "__note__": (
                        "sodhaya_pindas returns (raasi, graha, "
                        "shodhya) pindas — each 7 values indexed 0=Sun..6=Saturn per "
                        "the library docstring; shodhya = raasi + graha elementwise "
                        "(verified). Pindas classically feed pindayu longevity and "
                        "transit-strength readings. Rasimana-multiplier variants "
                        "(PVR book Virgo=6 vs alternate Virgo=5) follow the library's "
                        "const.ashtakavarga_rasimana_multipliers — disclosed in "
                        "sodhaya_pindas' own docstring. Raw arrays remain in "
                        "sodhya_pindas."),
                }
        except Exception as e:
            out["sodhya_pindas"] = str(e)


    out["__upstream_note__"] = (
        "sodhana_ekadhipatya/sodhya_pindas: upstream issue naturalstupid/PyJHora#52 "
        "(4.8.7: only each planet's own sign-pair reduced, Sun & Moon skipped) is FIXED in "
        "the PyJHora 5.0 dev line this build targets — verified present in the installed "
        "ashtakavarga source. If you run this wrapper against stock 4.8.7, treat these two "
        "outputs as affected by #52.")

    for n in ["vimsopaka_shadvarga_of_planets", "vimsopaka_shodhasavarga_of_planets"]:
        fn = getattr(charts, n, None)
        if fn:
            try:
                out[n.replace("_of_planets", "")] = fn(jd, place)
            except Exception as e:
                out[n.replace("_of_planets", "")] = str(e)
    return out


def _house_list_from_rows(rows):
    """From `[[pid,[sign,deg]],...]` build the two PyJHora lists:
 (sign_indexed_list, house_from_asc_indexed_list), both with 'L' placed."""
    sign_list = ["" for _ in range(12)]
    house_list = ["" for _ in range(12)]
    asc_sign = None
    for pid, val in rows:
        if pid == "L":
            asc_sign = int(val[0])
    if asc_sign is None:
        asc_sign = 0
    for pid, val in rows:
        sign = int(val[0])
        house = (sign - asc_sign) % 12
        tok = "L" if pid == "L" else str(pid)
        sign_list[sign] = (sign_list[sign] + "/" + tok).strip("/")
        house_list[house] = (house_list[house] + "/" + tok).strip("/")
    return sign_list, house_list


def _tajaka_months_elapsed(jd_now, h):
    """Return a calendar-based fallback Tajaka month from 1 through 12.
    Use this only when the exact annual-start Julian day is unavailable. The
    preferred path anchors months to the actual solar-return instant; the return
    month itself is month one of the new annual year."""
    try:
        own_y = _jd_to_ymd(jd_now)[0]
        own_m = _jd_to_ymd(jd_now)[1]
        tot = (own_y - int(h.Date.year)) * 12 + (own_m - int(h.Date.month))
        return ((tot % 12) + 1) if tot >= 0 else 1
    except Exception:
        return 1


def _tajaka_month_from_annual_start(jd_now, annual_start, jd, place, years_elapsed, env):
    """Measure the Tajaka month from the actual solar-return Julian day.
    Read the annual-chart start, convert it to a Julian day, and count elapsed
    one-twelfth solar-year intervals through the reference instant. Return None on
    failure so the caller can use the disclosed calendar fallback."""
    if jd_now is None:
        return None
    try:
        if not isinstance(annual_start, (list, tuple)) or not annual_start:
            return None
        date_part = annual_start[0]
        if not isinstance(date_part, (list, tuple)) or len(date_part) < 3:
            return None
        y, m, d = int(date_part[0]), int(date_part[1]), int(date_part[2])
        hm = annual_start[1] if len(annual_start) > 1 else "00:00:00"
        if isinstance(hm, str):
            parts = [int(x) for x in hm.split(":")[:3] + ["0", "0", "0"][:max(0, 3 - hm.count(":"))]]
            parts = parts + [0] * (3 - len(parts))
            hr, mn, sc = parts[0], parts[1], parts[2]
        else:
            hr, mn, sc = 0, 0, 0
        start_jd = env["utils"].julian_day_number((y, m, d), (hr, mn, int(sc)))
        solar_year_days = 365.2425
        slice_days = solar_year_days / 12.0
        month = int((jd_now - start_jd) // slice_days) + 1
        return max(1, min(12, month))
    except Exception:
        return None


def _tajaka_years_elapsed(jd_now, h):
    """Tajaka year NUMBER (1 = the birth/solar-return year) as of `jd_now`.

 `years` passed to `tajaka.annual_chart(jd, place, years=N)` is the index of the annual
 chart, which increments each time the solar return (birth month/day) passes. A simple
 `current_year - birth_year` (the previous fix) ignores the birthday boundary — a date
 BEFORE this year's birthday belongs to the annual chart that started LAST year. We check
 whether the birthday has passed (month/day comparison) before incrementing.
 """
    try:
        own_y, own_m, own_d = _jd_to_ymd(jd_now)
        by, bm, bd = int(h.Date.year), int(h.Date.month), int(h.Date.day)
        base = own_y - by

        if (own_m, own_d) < (bm, bd):
            base -= 1
        return max(0, base) + 1
    except Exception:

        try:
            return max(1, _jd_to_ymd(jd_now)[0] - int(h.Date.year))
        except Exception:
            return 1


def build_tajaka_deep(env, h, jd, place, planet_positions, jd_now=None, annual_year=None,
                      tajaka_month=None):
    """Deeper Tajaka: monthly & sixty-hour charts, Lord of the Month, Muntha for the
 month, and all Tajaka Yogas (ithasala, eesarpha, nakta, yamaya, manahoo, kamboola,
 radda, duhphali-kutta, ishkavala, induvara) plus Tajaka aspects.

 `tajaka_month` (1..12) explicitly selects the month; otherwise it is derived from
 `jd_now`. It MUST be resolved before the monthly chart / Lord of the Month are
 computed so the label and the chart always agree ."""
    tajaka = env["tajaka"]
    tajaka_yoga = env["tajaka_yoga"]
    out = {}


    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}

    years_elapsed = 1
    if annual_year is not None:
        try:
            years_elapsed = max(1, int(annual_year))
        except Exception:
            years_elapsed = 1
    elif jd_now is not None:
        years_elapsed = _tajaka_years_elapsed(jd_now, h)
    out["years_elapsed"] = years_elapsed


    annual_pp = None
    annual_jd = None
    try:
        ac = tajaka.annual_chart(jd, place, years=years_elapsed)

        if isinstance(ac, (tuple, list)) and ac and isinstance(ac[0], (list, tuple)):
            annual_pp = ac[0]


        try:
            if isinstance(ac, (tuple, list)) and len(ac) > 1 and isinstance(ac[1], (list, tuple)) \
                    and len(ac[1]) == 2:
                (ay, am, ad_), atime = ac[1][0], ac[1][1]
                _parts = [int(float(x)) for x in str(atime).replace(":", " ").split()][:3]
                while len(_parts) < 3:
                    _parts.append(0)
                annual_jd = env["utils"].julian_day_number(
                    (int(ay), int(am), int(ad_)), tuple(_parts))
        except Exception:
            annual_jd = None
    except Exception:
        annual_pp = None
    out["annual_chart_used"] = annual_pp is not None
    if annual_pp is None:
        annual_pp = planet_positions   
        out["__annual_warning__"] = "annual_chart unavailable; Tajaka values use natal positions"


    if tajaka_month is not None:
        try:
            months_elapsed = max(1, min(12, int(tajaka_month)))
        except Exception:
            months_elapsed = None
    else:
        months_elapsed = None
    if months_elapsed is None:
        _m_from_jd = None
        try:
            with _quiet():
                _ac = tajaka.annual_chart(jd, place, years=years_elapsed)
            annual_start = _ac[1] if isinstance(_ac, (tuple, list)) and len(_ac) > 1 else None
            _m_from_jd = _tajaka_month_from_annual_start(jd_now, annual_start, jd, place,
                                                         years_elapsed, env)
        except Exception:
            _m_from_jd = None
        if _m_from_jd is not None:
            months_elapsed = max(1, min(12, int(_m_from_jd)))
        else:
            months_elapsed = max(1, min(12, int(_tajaka_months_elapsed(jd_now, h))))
    out["months_elapsed"] = months_elapsed
    out["month_anchor"] = ("solar-return JD" if months_elapsed == _m_from_jd else "explicit/fallback") \
        if tajaka_month is None else "explicit --tajaka-month"
    out["monthly_chart"] = s(tajaka.monthly_chart, jd, place, years=years_elapsed, months=months_elapsed)
    out["lord_of_the_month"] = s(tajaka.lord_of_the_month, jd, place, years_elapsed, months_elapsed)

    shc = int(env.get("_sixty_hour_count", 1) or 1)
    out["sixty_hour_chart"] = s(tajaka.sixty_hour_chart, jd, place, years=years_elapsed,
                                months=months_elapsed, sixty_hour_count=shc)
    out["varsha_pravesh"] = s(tajaka.varsha_pravesh, jd, place, years=years_elapsed)
    out["maasa_pravesh"] = s(tajaka.maasa_pravesh, jd, place, years=years_elapsed, months=months_elapsed)


    def _asc_sign(ppp):
        for pid, val in ppp:
            if pid == "L":
                return int(val[0])
        return 0
    annual_asc = _asc_sign(annual_pp)
    out["annual_ascendant_sign"] = RAASI_NAMES[annual_asc] if 0 <= annual_asc < 12 else annual_asc
    out["kendras_panaparas_apoklimas"] = {
        "kendras": [((annual_asc + k) % 12) for k in (0, 3, 6, 9)],
        "panaparas": [((annual_asc + k) % 12) for k in (1, 4, 7, 10)],
        "apoklimas": [((annual_asc + k) % 12) for k in (2, 5, 8, 11)],
    }


    hpl, _hl = _house_list_from_rows(annual_pp)
    out["tajaka_aspects"] = {}
    for p in PLANET_ORDER:
        pid = _planet_id(p)
        if pid is None:
            continue
        r = s(tajaka.aspects_of_the_planet, hpl, pid)
        if isinstance(r, (tuple, list)) and len(r) == 2:
            out["tajaka_aspects"][p] = {
                "aspected_planets": _decode_planet_id_list(r[1]) if isinstance(r[1], (list, tuple)) else r[1],
                "aspected_houses": [("H%d" % (int(_h) % 12 + 1)) for _h in (r[0] or [])],
            }
        else:
            out["tajaka_aspects"][p] = r


    if tajaka_yoga is None:
        out["tajaka_yogas"] = {"__error__": "tajaka_yoga module not available in this "
                                            "PyJHora build (the rest of tajaka_deep is "
                                            "unaffected)"}
    else:
        yg = {}
        for name, fn in (("ithasala_pairs", tajaka_yoga.get_ithasala_yoga_planet_pairs),
                         ("eesarpha_pairs", tajaka_yoga.get_eesarpha_yoga_planet_pairs),
                         ("kamboola_pairs", tajaka_yoga.get_kamboola_yoga_planet_pairs),
                         ("gairi_kamboola_pairs", tajaka_yoga.get_gairi_kamboola_yoga_planet_pairs),
                         ("radda_pairs", tajaka_yoga.get_radda_yoga_planet_pairs),
                         ("manahoo_pairs", tajaka_yoga.get_manahoo_yoga_planet_pairs),
                         ("khallasara_pairs", tajaka_yoga.get_khallasara_yoga_planet_pairs),
                         ("duhphali_kutta_pairs", tajaka_yoga.get_duhphali_kutta_yoga_planet_pairs),
                         ("nakta_triples", tajaka_yoga.get_nakta_yoga_planet_triples),
                         ("yamaya_triples", tajaka_yoga.get_yamaya_yoga_planet_triples)):


            if name == "duhphali_kutta_pairs":
                yg[name] = _try_arg_sets(fn, [(annual_jd or jd, place), (annual_pp,)])
                continue
            try:
                with _quiet():
                    yg[name] = fn(annual_pp)
            except Exception as e:
                yg[name] = str(e)

        try:
            appn = _planetary_longitude(annual_pp)
            htp = {p: ((_sign_of_long(appn.get(p, 0)) - annual_asc) % 12 + 1) for p in PLANET_ORDER if p in appn}
            htp["L"] = 1
            yg["ishkavala"] = s(tajaka_yoga.ishkavala_yoga, htp)
            yg["induvara"] = s(tajaka_yoga.induvara_yoga, htp)
        except Exception as e:
            yg["ishkavala"] = str(e)
        out["tajaka_yogas"] = yg
    out["tajaka_uses"] = "annual (varsha) chart positions"


    def _sign_names(sl):
        try:
            return [RAASI_NAMES[int(x) % 12] for x in (sl or [])]
        except Exception:
            return sl
    def _pl_ids(pl):

        res_l = []
        for x in (pl or []):
            if isinstance(x, str) and x.strip().upper() == "L":
                res_l.append("Lagna")
            elif isinstance(x, str) and x.strip().isdigit():
                res_l.append(_decode_planet_id(int(x)))
            else:
                res_l.append(_decode_planet_id(x))
        return res_l
    _typed_fns = [
        ("trinal", getattr(tajaka, "trinal_aspects_of_the_raasi", None)),
        ("sextile", getattr(tajaka, "sextile_aspects_of_the_raasi", None)),
        ("square", getattr(tajaka, "square_aspects_of_the_raasi", None)),
        ("opposition", getattr(tajaka, "opposition_aspects_of_the_raasi", None)),
        ("conjunction", getattr(tajaka, "conjunction_aspects_of_the_raasi", None)),
        ("benefic", getattr(tajaka, "benefic_aspects_of_the_raasi", None)),
        ("malefic", getattr(tajaka, "malefic_aspects_of_the_raasi", None)),
        ("neutral", getattr(tajaka, "neutral_aspects_of_the_raasi", None)),
        ("semi_sextile", getattr(tajaka, "semi_sextile_aspects_of_the_raasi", None)),
    ]
    try:


        det = {}
        for r in range(12):
            row = {}
            for lbl, fn in _typed_fns:
                if fn is None:
                    continue
                try:
                    res = fn(hpl, r)
                    if isinstance(res, (tuple, list)) and len(res) == 2:
                        row[lbl] = {
                            "raasis": _sign_names(res[0]),
                            "planets": _pl_ids(res[1]),
                        }
                    else:
                        row[lbl] = res
                except Exception as e:
                    row[lbl] = ("none (sign has no planet — library conjunction-lookup "
                                "limitation: %s)" % e) if "not in list" in str(e) else "__error__: %s" % e
            det[RAASI_NAMES[r]] = row
        out["tajaka_raasi_aspect_details"] = det
    except Exception as e:
        out["tajaka_raasi_aspect_details"] = {"__error__": str(e)}
    try:
        typed = {}
        for _lbl, _fn in _typed_fns:
            if _fn is None:
                continue
            try:
                _r = _fn(hpl, annual_asc)
                if isinstance(_r, (tuple, list)) and len(_r) == 2:
                    typed[_lbl] = {"raasis": _sign_names(_r[0]),
                                   "planets": _pl_ids(_r[1])}
                else:
                    typed[_lbl] = _sign_names(_r)
            except Exception as _e:
                typed[_lbl] = "__error__: %s" % _e
        out["tajaka_lagna_sign_aspect_breakdown"] = typed
    except Exception as e:
        out["tajaka_lagna_sign_aspect_breakdown"] = {"__error__": str(e)}
    try:
        pairs = []
        _ip = yg.get("ithasala_pairs")
        if isinstance(_ip, (list, tuple)):
            for _pr in _ip:
                if isinstance(_pr, (list, tuple)) and len(_pr) == 2:
                    pairs.append(("ithasala", int(_pr[0]), int(_pr[1])))
        if not pairs:
            pairs = [("reference:Sun-Moon", 0, 1), ("reference:Jupiter-Venus", 4, 5)]
        ith = {}
        _ith_types = {1: "Varthamaana ithasala", 2: "Bhavishya ithasala", 3: "Poorna ithasala"}
        for _tag, a, b in pairs[:8]:
            nm = "%s-%s" % (PLANET_ORDER[a], PLANET_ORDER[b]) if max(a, b) < len(PLANET_ORDER) else "%d-%d" % (a, b)
            key = nm if _tag == "ithasala" else _tag
            try:
                within = tajaka.both_planets_within_their_deeptamsa(annual_pp, a, b)
                if isinstance(within, (tuple, list)) and len(within) == 2:
                    within = {"within_deeptamsa": bool(within[0]),
                              "ithasala_type": _ith_types.get(int(within[1]) if str(within[1]).isdigit() else None, within[1])}
            except Exception as _e:
                within = "__error__: %s" % _e
            try:
                appr = tajaka.both_planets_approaching(annual_pp, a, b)
            except Exception as _e:
                appr = "__error__: %s" % _e
            try:

                have = tajaka.planets_have_aspects(hpl, a, b)
            except Exception as _e:
                have = "__error__: %s" % _e
            ith[key] = {
                "pair": [PLANET_ORDER[a], PLANET_ORDER[b]],
                "from_ithasala_yoga_list": (_tag == "ithasala"),
                "planets_have_aspects": have,
                "both_approaching": appr,
                "within_deeptamsa": within,
            }
        out["ithasala_deeptamsa_details"] = ith
    except Exception as e:
        out["ithasala_deeptamsa_details"] = {"__error__": str(e)}
    try:
        hmap = {}
        for p, pid in (("Jupiter", 4), ("Saturn", 6), ("Mars", 2), ("Venus", 5), ("Mercury", 3)):
            row = {}
            for hh in (1, 2, 5, 7, 9, 10, 11):
                try:
                    _b = tajaka.planet_has_benefic_aspect_on_house(hpl, pid, hh)
                except Exception as _e:
                    _b = str(_e)
                try:
                    _m = tajaka.planet_has_malefic_aspect_on_house(hpl, pid, hh)
                except Exception as _e:
                    _m = str(_e)
                row["H%d" % hh] = {"benefic_aspect": _b, "malefic_aspect": _m}
            hmap[p] = row
        out["planet_aspect_on_houses_tajaka"] = hmap
    except Exception as e:
        out["planet_aspect_on_houses_tajaka"] = {"__error__": str(e)}
    try:


        _r = s(tajaka.annual_chart_approximate, _dob(h), _tob(h), place, years=years_elapsed)
        if isinstance(_r, dict) and str(_r.get("__error__", "")) in ("0", "'0'"):


            out["annual_chart_approximate"] = {
                "__note__": ("Table-71 weekday-drift approximation has no entry for %s completed "
                             "year(s) (library raises KeyError 0 for this age); the exact "
                             "solar-return annual_chart above is authoritative." % years_elapsed)}
        elif isinstance(_r, (list, tuple)) and _r and not isinstance(_r, dict) and "__error__" not in str(_r[0])[:12]:
            _rows = _r[0] if isinstance(_r[0], (list, tuple)) else _r
            dec = {}
            for item in _rows or []:
                try:
                    key, (sgn, deg) = item[0], item[1]
                    nm = "Lagna" if key == "L" else _decode_planet_id(key)
                    dec[nm] = {"sign": RAASI_NAMES[int(sgn) % 12], "degree_in_sign": round(float(deg), 4)}
                except Exception:
                    continue
            _extra = None
            for _x in _r[1:]:
                if isinstance(_x, (int, float)) and not isinstance(_x, bool):
                    _extra = _x
                    break
            out["annual_chart_approximate"] = {
                "positions": dec, "returned_jd_or_count": _extra,
                "note": ("Table-71 weekday-drift APPROXIMATION of the annual (varsha) chart — "
                         "crosscheck only; the exact solar-return annual_chart above is authoritative."),
            }
        else:
            out["annual_chart_approximate"] = _r
    except Exception as e:
        out["annual_chart_approximate"] = {"__error__": str(e)}


    try:
        _tj = env.get("tajaka")
        if _tj is not None and annual_pp is not None:
            def _aries_first_list(pp):
                lst = [""] * 12
                for _r in pp:
                    try:
                        _pid = _r[0]
                        _sgn = _r[1][0]
                        _nm = "L" if str(_pid) in ("L", "l") else str(_pid)
                        _i = int(_sgn) % 12
                        lst[_i] = (lst[_i] + "/" + _nm) if lst[_i] else _nm
                    except Exception:
                        continue
                return lst
            _h2p21 = _aries_first_list(annual_pp)
            _p_to_h21 = env["utils"].get_planet_house_dictionary_from_planet_positions(annual_pp)
            _asc21 = _p_to_h21.get("L")
            _tjx = {}
            try:
                _aspects = {}
                for _k, _lbl in ((0, "1st"), (4, "5th"), (7, "8th"), (10, "11th")):
                    _rs = (_asc21 + _k) % 12
                    _r = s(_tj.aspects_of_the_raasi, _h2p21, _rs)
                    _aspects["%s (%s)" % (_lbl, RAASI_NAMES[_rs])] = _r
                _tjx["aspects_of_the_raasi"] = _aspects
            except Exception as _e:
                _tjx["aspects_of_the_raasi"] = {"__error__": str(_e)}
            try:
                with _quiet():
                    _tjx["planet_aspects_from_chart"] = _tj.planet_aspects_from_chart(_h2p21)
            except Exception as _e:
                _tjx["planet_aspects_from_chart"] = {"__error__": str(_e)}


            def _bpa21(jd_, place_, p1, p2):
                try:
                    _sp = env["drik"].planets_speed_info(jd_, place_)
                    s1 = float(_sp[p1][1]); s2 = float(_sp[p2][1])
                    chk1 = (s1 > 0 and s2 > 0) and (s1 > s2)
                    chk2 = (s1 > 0 and s2 < 0) and (s1 > s2)
                    chk3 = (s1 > 0 and s2 < 0) and (s2 > s1)
                    chk4 = (s1 > 0 and s2 < 0) and (s2 > s1)
                    return bool(chk1 or chk2 or chk3 or chk4)
                except Exception as _e:
                    return {"__error__": str(_e)}
            _tjx["both_planets_approaching_sun_moon"] = _bpa21(jd, place, 0, 1)
            _tjx["both_planets_approaching_jupiter_saturn"] = _bpa21(jd, place, 4, 6)


            _st21x = env.get("strength")
            if _st21x is not None:
                _tjx["annual_house_groups"] = {
                    "kendras": s(_st21x.kendras, _asc21 + 1),
                    "panaparas": s(_st21x.panapharas, _asc21 + 1),
                    "apoklimas": s(_st21x.apoklimas, _asc21 + 1),
                    "numbering": "1-based absolute (Aries=1); same as house_vars.house_groups",
                }
            _tjx["__note__"] = (
                "tajaka.aspects_of_the_raasi on the annual chart's 1st/5th/8th/"
                "11th (Tajika aspect doctrine; house_planet_dict is the ARIES-first "
                "fixed-zodiac list per tajaka's own docstring), planet_aspects_from_chart "
                "(per-planet aspect map), both_planets_approaching = the ittasan/"
                "separation test (upstream tuple-vs-int bug corrected: speed index [1]), "
                "kendras/panaparas/apoklimas of the varsha lagna.")
            out["tajaka_raasi_aspects"] = _tjx
    except Exception as e:
        out["tajaka_raasi_aspects"] = {"__error__": str(e)}
    return out


def build_varga_transits(env, h, jd, place, transit_jd, natal_planet_positions, division=None):
    """Transits measured in a DIVISIONAL chart (or the mixed D1+D9) — next/prev entry
 dates and conjunctions in the divisional frame, plus the divisional positions."""
    charts = env["charts"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    division = int(division) if division else 9
    try:
        tr = charts.divisional_chart(transit_jd, place, divisional_chart_factor=division)
        tpl = _planetary_longitude(tr)


        try:
            ndiv = charts.divisional_chart(jd, place, divisional_chart_factor=division)
            ndiv_lon = _planetary_longitude(ndiv)
            div_asc_sign = _sign_of_long(ndiv_lon[LAGNA])
        except Exception:
            ndiv_lon = None
            div_asc_sign = None
        rows = []
        for p in PLANET_ORDER:
            if p not in tpl:
                continue

            if ndiv_lon is not None and p in ndiv_lon:
                ns = _sign_of_long(ndiv_lon[p])
            else:
                npl = _planetary_longitude(natal_planet_positions)
                ns = _sign_of_long(npl[p]) if p in npl else None
            if ns is None:
                continue
            _asc = div_asc_sign if div_asc_sign is not None else _sign_of_long(
                _planetary_longitude(natal_planet_positions)[LAGNA])
            rows.append({"planet": p,
                         "transit_D%d_sign" % division: RAASI_NAMES[_sign_of_long(tpl[p])],
                         "transit_house_from_D%d_lagna" % division: _house_number(_asc, _sign_of_long(tpl[p])),
                         "natal_D%d_sign" % division: RAASI_NAMES[ns],
                         "natal_D%d_house" % division: _house_number(_asc, ns)})
        out["divisional_" + str(division)] = {"sign": "D%d" % division, "transits": rows}
    except Exception as e:
        out["divisional_" + str(division)] = str(e)

    for direction in (1, -1):
        dirdot = "next" if direction == 1 else "previous"
        for p in PLANET_ORDER:
            pid = _planet_id(p)
            if pid is None:
                continue
            fn = getattr(charts, dirdot + "_planet_entry_date_divisional_chart", None)
            if fn:
                try:


                    _ev = fn(transit_jd, place, pid, divisional_chart_factor=division)
                    out.setdefault(dirdot + "_entry_dates", {})[p] = _decode_entry_pair(_ev)
                except Exception as e:
                    out.setdefault(dirdot + "_entry_dates", {})[p] = str(e)


    try:
        _fnc = getattr(charts, "next_conjunction_of_planet_pair_divisional_chart", None)
        if _fnc:
            conj = {}
            for lbl, a, b in (("Jupiter-Saturn", 4, 6), ("Jupiter-Venus", 4, 5), ("Sun-Moon", 0, 1)):
                try:
                    with _quiet():
                        r = _fnc(transit_jd, place, a, b, divisional_chart_factor=division)
                    if isinstance(r, (tuple, list)) and r and isinstance(r[0], (int, float)):
                        try:
                            from jhora import utils as _u2
                            _y, _m, _d, _fh = _u2.jd_to_gregorian(r[0])
                            _ds = "%04d-%02d-%02d %s" % (int(_y), int(_m), int(_d), _hours_to_hhmm(_fh))
                        except Exception:
                            _y, _m, _d = _jd_to_ymd(r[0])
                            _ds = "%04d-%02d-%02d" % (_y, _m, _d)
                        conj[lbl] = {
                            "date": _ds,
                            "planet1_longitude": round(float(r[1]), 4) if len(r) > 1 else None,
                            "planet2_longitude": round(float(r[2]), 4) if len(r) > 2 else None,
                        }
                    else:
                        conj[lbl] = r
                except Exception as e:
                    conj[lbl] = "__error__: %s" % e
            out["next_conjunctions_divisional"] = conj
    except Exception as e:
        out["next_conjunctions_divisional"] = {"__error__": str(e)}


    try:
        _fn_next = getattr(charts, "next_planet_entry_date_mixed_chart", None)
        _fn_prev = getattr(charts, "previous_planet_entry_date_mixed_chart", None)
        _mix_entries = {}
        for _lbl, _fn in (("next", _fn_next), ("previous", _fn_prev)):
            if _fn is None:
                continue
            _per_planet = {}
            for _p in (0, 1, 2, 3, 4, 5, 6):        
                try:
                    with _quiet():
                        _ev = _fn(transit_jd, place, _p, 1, None, division, None)
                    _per_planet[_planet_name(_p)] = _decode_entry_pair(_ev)
                except Exception as _e:
                    _per_planet[_planet_name(_p)] = str(_e)
            _mix_entries[_lbl] = {
                "per_planet_D1xD%d" % division: _per_planet,
                "__note__": ("charts.%s_planet_entry_date_mixed_chart(jd, "
                             "place, planet, 1, None, %d, None) — entry dates measured "
                             "on the D1xD%d mixed frame." % (_lbl, division, division))}
        out["mixed_chart_entry_dates"] = _mix_entries
    except Exception as e:
        out["mixed_chart_entry_dates"] = {"__error__": str(e)}
    return out


def build_eclipse_deep(env, h, jd, place):
    """Full eclipse surface: solar/lunar, next/prev, type + global location + timing."""
    from jhora.panchanga import eclipse as ec
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}


    out["is_solar_eclipse"] = s(env["drik"].is_solar_eclipse, jd, place)
    _ile = getattr(env["drik"], "is_lunar_eclipse", None)
    if _ile:
        out["is_lunar_eclipse"] = s(_ile, jd, place)

    try:
        out["next_solar_eclipse_global"] = list(ec.next_solar_eclipse(jd, place, show_maximum_eclipse_global_location=True))
    except Exception as e:
        out["next_solar_eclipse_global"] = str(e)
    try:
        out["prev_solar_eclipse_global"] = list(ec.next_solar_eclipse(jd, place, search_backward=True, show_maximum_eclipse_global_location=True))
    except Exception as e:
        out["prev_solar_eclipse_global"] = str(e)
    try:
        out["next_lunar_eclipse_global"] = list(ec.next_lunar_eclipse(jd, place, show_maximum_eclipse_global_location=True))
    except Exception as e:
        out["next_lunar_eclipse_global"] = str(e)
    try:
        out["prev_lunar_eclipse_global"] = list(ec.next_lunar_eclipse(jd, place, search_backward=True, show_maximum_eclipse_global_location=True))
    except Exception as e:
        out["prev_lunar_eclipse_global"] = str(e)
    return out


def _html_to_text(x):
    """PyJHora's bundled prediction resources are HTML fragments (<html><b>..<br>..).
 Convert to clean plain text so the JSON carries prose, not markup."""
    if not isinstance(x, str):
        return x
    import re as _re
    t = _re.sub(r"(?i)<br\s*/?>", "\n", x)
    t = _re.sub(r"(?i)</?b>", "", t)
    t = _re.sub(r"<[^>]+>", "", t)
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&nbsp;", " "),
                 ("&#39;", "'"), ("&quot;", '"'), ("&mdash;", "—"), ("&ndash;", "–")):
        t = t.replace(a, b)
    return "\n".join(l.strip() for l in t.splitlines()).strip()


def _patch_life_span_range(lon_mod):
    """PyJHora's prediction.longevity.life_span_range crashes under Python 3 when
 all three aayu votes agree: `counter.keys()[0]` (dict_keys is not subscriptable).
 Primary fix — minimal documented source-level surgery: re-exec the function with that
 ONE expression changed to `list(counter.keys())[0]`, applied through the compat-patch
 manager so the original is restored at run exit. No-op if the build is already fixed.

 `inspect.getsource` fails on .pyc-only / zip-bundled installs
 (OSError/TypeError). In that case fall back to a FAITHFUL py3 reimplementation of the
 same three-vote algorithm (amsa/pinda/hora-lagna aayu groups, majority vote, same
 tie-breaks) — verified equal to the source-patched result on the reference charts."""
    import inspect
    try:
        src = inspect.getsource(lon_mod.life_span_range).replace("\r", "")
    except Exception:
        src = None
    if src is not None:
        if "counter.keys()[0]" not in src:
            return  
        try:
            fixed_src = src.replace("counter.keys()[0]", "list(counter.keys())[0]")
            ns = dict(vars(lon_mod))
            exec(compile(fixed_src, "<life_span_range_py3_fix>", "exec"), ns)
            _apply_compat_patch(lon_mod, "life_span_range", ns["life_span_range"],
                                reason="life_span_range crashes under py3 when all three aayu "
                                       "votes agree (counter.keys()[0] not subscriptable). 4.8.7 "
                                       "broken; 5.0-dev fixed ONLY the two-vote branch (max(...)) — "
                                       "the three-vote branch still carries the py2 expression, so "
                                       "this patch remains required (auto-no-ops once removed "
                                       "upstream)")
            return
        except Exception:
            pass  

    try:
        _ns = vars(lon_mod)
        _charts, _house, _drik, _const = _ns["charts"], _ns["house"], _ns["drik"], _ns["const"]
        import collections as _collections

        def _get_aayu(sign1, sign2):
            if sign1 in _const.fixed_signs and sign2 in _const.fixed_signs:
                return 0
            elif sign1 in _const.movable_signs and sign2 in _const.movable_signs:
                return 2
            elif sign1 in _const.dual_signs and sign2 in _const.dual_signs:
                return 1
            elif ((sign1 in _const.fixed_signs and sign2 in _const.movable_signs) or
                  (sign1 in _const.movable_signs and sign2 in _const.fixed_signs)):
                return 1
            elif ((sign1 in _const.dual_signs and sign2 in _const.movable_signs) or
                  (sign1 in _const.movable_signs and sign2 in _const.dual_signs)):
                return 0
            elif ((sign1 in _const.fixed_signs and sign2 in _const.dual_signs) or
                  (sign1 in _const.dual_signs and sign2 in _const.fixed_signs)):
                return 2
            return None

        def life_span_range_py3(jd, place):
            planet_positions = _charts.rasi_chart(jd, place)
            asc_house = planet_positions[0][1][0]
            eigth_house = (asc_house + 7) % 12
            moon_house = planet_positions[2][1][0]
            lagna_lord = _house.house_owner_from_planet_positions(planet_positions, asc_house)
            lagna_lord_house = planet_positions[lagna_lord + 1][1][0]
            eighth_lord = _house.house_owner_from_planet_positions(planet_positions, eigth_house)
            eighth_lord_house = planet_positions[eighth_lord + 1][1][0]
            hora_lagna = _drik.hora_lagna(jd, place)[0]
            _aayu_group = [_get_aayu(lagna_lord_house, eighth_lord_house),
                           _get_aayu(asc_house, moon_house),
                           _get_aayu(asc_house, hora_lagna)]
            counter = _collections.Counter(_aayu_group)
            if len(counter) == 1:            
                return list(counter.keys())[0]   
            elif len(counter) == 2:          
                return max(counter, key=counter.get)
            else:                            
                ret = _aayu_group[-1]
                if moon_house == asc_house or moon_house == (asc_house + 6) % 12:
                    ret = _aayu_group[1]
                return ret

        _apply_compat_patch(lon_mod, "life_span_range", life_span_range_py3,
                            reason="life_span_range py2-only three-vote branch "
                                   "(counter.keys()[0] not subscriptable); "
                                   "inspect.getsource is unavailable in this install, so a "
                                   "faithful py3 reimplementation of the same algorithm "
                                   "replaces it (same aayu votes + tie-breaks)")
    except Exception:
        pass  


def build_chakras(env, h, jd, place, planet_positions):
    """Build headless Kota and Sarvatobhadra computational data views.
    The pinned implementations are attached to PyQt widgets, so this wrapper
    reproduces their chart-data and placement logic without importing a UI. The
    source does not implement Sarvatobhadra vedha penetrations; none are invented."""
    drik = env["drik"]; utils = env["utils"]; const = env["const"]
    house = env["house"]
    out = {}

    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}

    lons = _planetary_longitude(planet_positions)
    bodies = PLANET_ORDER + [LAGNA]


    try:
        moon_lon = lons["Moon"]
        nak, pada, _rem = drik.nakshatra_pada(moon_lon)
        nak = int(nak); pada = int(pada)
        circle_idx = list(const.abhijit_order_of_stars)   
        circle_full = [NAKSHATRAS[i] for i in circle_idx]
        circle_short = [utils.NAKSHATRA_SHORT_LIST[i] for i in circle_idx]
        zone_names = ["Baahya (%s)" % utils.resource_strings.get("baahya_str", "Exterior"),
                      "Praakaara (%s)" % utils.resource_strings.get("praakaara_str", "Wall"),
                      "Durgantara (%s)" % utils.resource_strings.get("durgantara_str", "Interior"),
                      "Sthambha (%s)" % utils.resource_strings.get("sthamba_str", "Pillar")]
        rings = []
        for ri, row in enumerate(const.kota_chakra_star_placement_from_birth_star):
            idxs = [(nak - 1 + (e - 1)) % 28 for e in row]
            rings.append({"ring": ri + 1, "zone": zone_names[ri],
                          "positions_from_birth_star": [int(e) for e in row],
                          "stars": [circle_full[i] for i in idxs],
                          "stars_short": [circle_short[i] for i in idxs]})
        planets_by_zone = {z["zone"]: [] for z in rings}
        body_zones = {}
        for nm in bodies:
            try:
                pnak, ppada, _r = drik.nakshatra_pada(lons[nm])
                pshort = utils.NAKSHATRA_SHORT_LIST[int(pnak) - 1]
                found = next((z["zone"] for z in rings if pshort in z["stars_short"]), None)
                body_zones[nm] = {"nakshatra": NAKSHATRAS[int(pnak) - 1],
                                  "nakshatra_index": int(pnak), "pada": int(ppada),
                                  "zone": found}
                if found:
                    planets_by_zone[found].append(nm)
            except Exception as e:
                body_zones[nm] = {"__error__": str(e)}
        moon_sign = _sign_of_long(moon_lon)
        _ho = getattr(house, "house_owner_from_planet_positions", None)
        kota_lord = None
        if _ho is not None:
            r = s(_ho, planet_positions, moon_sign)
            if isinstance(r, int):
                kota_lord = _planet_name(r)
        if kota_lord is None:
            kota_lord = SIGN_LORDS[moon_sign]
        paala_id = const.kota_paala_lord_for_star_paadha[nak - 1][pada - 1]
        out["kota_chakra"] = {
            "birth_star": {"nakshatra": NAKSHATRAS[nak - 1], "nakshatra_index": nak,
                           "pada": pada},
            "star_circle_order": circle_full,
            "rings_outer_to_inner": rings,
            "planets_by_zone": planets_by_zone,
            "body_zones": body_zones,
            "kota_lord": kota_lord,
            "kota_paala": _planet_name(int(paala_id)),
            "__note__": ("DATA PORT of jhora/ui/chakra.py KotaChakra + jhora/const.py tables "
                         "(kota_chakra_star_placement_from_birth_star: 4 rings, outer-to-inner = "
                         "Baahya/Praakaara/Durgantara/Sthambha, star positions counted from the "
                         "birth (Moon) star through the 28-star circle with Abhijit inserted "
                         "after UttaraShada; kota_paala_lord_for_star_paadha: protector by birth "
                         "star + pada). Zone semantics per the library's own captions: Exterior / "
                         "Wall / Interior / Pillar. Classical reading (outer rings = distant/mild "
                         "effects, inner = immediate/intense) is interpretive doctrine, NOT "
                         "computed by the library."),
        }
    except Exception as e:
        out["kota_chakra"] = {"__error__": str(e)}


    try:
        grid_raw = [
            ["ii", 23, 24, 25, 26, 27, 1, 2, "a"],
            [22, "rii", "g", "s", "d", "ch", "l", "u", 3],
            [28, "kh", "ai", 11, 12, 1, "lu", "a", 4],
            [21, "j", 10, "ah", "Rikita<br>Fri", "o", 2, "v", 5],
            [20, "bh", 9, "Jaya<br>Thu", "Pooma<br>Sat", "Nanda<br>Sun<br>Tue", 3, "k", 6],
            [19, "y", 8, "am", "Bhadra<br>Mon<br>Wed", "au", 4, "h", 7],
            [18, "n", "e", 7, 6, 5, "luu", "d", 8],
            [17, "ri", "t", "r", "p", "t~", "m", "uu", 9],
            ["i", 16, 15, 14, 13, 12, 11, 10, "aa"],
        ]
        cells = []
        star_cell = {}
        for i in range(9):
            for j in range(9):
                v = grid_raw[i][j]
                border = (i in (0, 8)) or (j in (0, 8))
                if isinstance(v, int) and border:
                    cells.append({"row": i, "col": j, "type": "nakshatra",
                                  "value": NAKSHATRAS[v - 1], "index": int(v)})
                    star_cell[int(v)] = (i, j)
                elif isinstance(v, int):
                    cells.append({"row": i, "col": j, "type": "rasi",
                                  "value": RAASI_NAMES[v - 1], "index": int(v)})
                else:
                    txt = str(v).replace("<br>", " ")
                    kind = ("tithi_group_vara" if any(t in txt for t in
                            ("Nanda", "Bhadra", "Jaya", "Rikita", "Pooma"))
                            else "syllable")
                    cells.append({"row": i, "col": j, "type": kind, "value": txt})
        sbc_bodies = {}
        for nm in bodies:
            try:
                pnak, ppada, _r = drik.nakshatra_pada(lons[nm])
                rc = star_cell.get(int(pnak))
                sbc_bodies[nm] = {"nakshatra": NAKSHATRAS[int(pnak) - 1],
                                  "nakshatra_index": int(pnak), "pada": int(ppada),
                                  "grid_row": rc[0] if rc else None,
                                  "grid_col": rc[1] if rc else None}
            except Exception as e:
                sbc_bodies[nm] = {"__error__": str(e)}
        tithi_cell = None
        try:
            ti = int(s(drik.tithi, jd, place)[0])
            grp = ["Nanda", "Bhadra", "Jaya", "Rikita", "Pooma"][(ti - 1) % 5]
            hit = next((c for c in cells if c["type"] == "tithi_group_vara"
                        and c["value"].startswith(grp)), None)
            tithi_cell = {"tithi_index": ti, "group": grp,
                          "grid_row": hit["row"] if hit else None,
                          "grid_col": hit["col"] if hit else None,
                          "cell_label": hit["value"] if hit else None}
        except Exception:
            tithi_cell = None
        out["sarvatobhadra_chakra"] = {
            "grid_9x9": grid_raw,
            "cells": cells,
            "bodies": sbc_bodies,
            "birth_tithi_group_cell": tithi_cell,
            "__note__": ("DATA PORT of jhora/ui/chakra.py Sarvatobadra._grid_label_values "
                         "(hardcoded 9x9): border integers = nakshatras 1-28 (Abhijit included), "
                         "interior integers = rasis 1-12, strings = vowel/consonant syllables "
                         "plus the five tithi-group cells with their weekday pairings (Nanda "
                         "Sun/Tue, Bhadra Mon/Wed, Jaya Thu, Rikita Fri, Pooma Sat); planet cells "
                         "resolve via drik.nakshatra_pada exactly as the widget does. DISCLOSURE: "
                         "PyJHora computes NO vedha (obstruction/penetration) relationships for "
                         "this chakra anywhere in the library; vedha penetrations "
                         "are NOT a missing extraction; the vedha rules are classical doctrine the "
                         "interpreter applies to this grid data."),
        }
    except Exception as e:
        out["sarvatobhadra_chakra"] = {"__error__": str(e)}
    return out


def build_aayu(env, h, jd, place, planet_positions):
    """Expose classical strength tables behind the catalog aayu dashas.
    Include base-year, reduction, increase, and method-variant data where supported
    by the pinned source. These values are strength indices for permitted analysis,
    never a basis for predicting a death date or lifespan."""
    aayu = env.get("aayu")
    out = {}
    if aayu is None:
        return {"__error__": "jhora.horoscope.dhasa.graha.aayu unavailable in this build"}
    const = env["const"]

    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}

    def dec(dct):
        if not isinstance(dct, dict):
            return dct
        res = {}
        for k, v in dct.items():
            if k == const._ascendant_symbol:
                nm = LAGNA
            elif isinstance(k, int) and 0 <= k <= 6:
                nm = _planet_name(k)
            else:
                continue   
            res[nm] = round(float(v), 4) if isinstance(v, (int, float)) else v
        return res

    try:
        pp = planet_positions[:const._pp_count_upto_ketu]
        with _quiet():
            aayu._get_global_constants(jd, place)   
        factors = {
            "astangata_combustion": dec(s(aayu._astangata_harana, pp)),
            "shatru_kshetra_enemy_sign": dec(s(aayu._shatru_kshetra_harana, pp)),
            "chakrapata_above_horizon": dec(s(aayu._chakrapata_harana, pp)),
            "krurodaya_malefic_rising": dec(s(aayu._krurodaya_harana, pp)),
        }
        try:
            if "method" in inspect.signature(aayu._chakrapata_harana).parameters:
                factors["chakrapata_method1_santhanam"] = dec(
                    s(aayu._chakrapata_harana, pp, method=1))
        except Exception:
            pass
        out["harana_factors"] = factors
        out["bharana_factors_amsayu_only"] = dec(s(aayu._bharana, pp))

        systems = {}
        for nm, fn in (("pindayu", aayu._pindayu), ("nisargayu", aayu._nisargayu)):
            base = s(fn, pp, False)
            fin = s(fn, pp, True)
            fin1 = s(fn, pp, True, 1)
            entry = {"base_years_by_planet": dec(base),
                     "final_years_by_planet": dec(fin),
                     "final_years_by_planet_method1_santhanam": dec(fin1)}
            if isinstance(base, dict):
                entry["base_total_years"] = round(sum(float(v) for v in base.values()), 4)
            if isinstance(fin, dict):
                entry["final_total_years"] = round(sum(float(v) for v in fin.values()), 4)
            if isinstance(fin1, dict):
                entry["final_total_years_method1_santhanam"] = round(
                    sum(float(v) for v in fin1.values()), 4)
            systems[nm] = entry
        a_base1 = s(aayu._amsayu, pp, False)
        a_base2 = s(aayu._amsayu, pp, False, 2)
        a_fin1 = s(aayu._amsayu, pp, True)
        a_fin2 = s(aayu._amsayu, pp, True, 2)
        systems["amsayu"] = {
            "base_years_by_planet_method1_santhanam": dec(a_base1),
            "base_years_by_planet_method2_varahamihira": dec(a_base2),
            "final_years_by_planet_method2_varahamihira": dec(a_fin2),
            "final_years_by_planet_method1_santhanam": dec(a_fin1),
            "final_total_years_method2_varahamihira": (
                round(sum(float(v) for v in a_fin2.values()), 4)
                if isinstance(a_fin2, dict) else None),
            "final_total_years_method1_santhanam": (
                round(sum(float(v) for v in a_fin1.values()), 4)
                if isinstance(a_fin1, dict) else None),
            "composition": ("final = base x bharana (increase: x3 retrograde/exalted/svakshetra, "
                            "x2 sva-navamsa/sva-drekkana/vargottama) x harana-min"),
        }
        out["systems"] = systems

        at = s(aayu._get_aayur_type, pp)
        _atmap = {"L": "Amsayu (Lagna)", 0: "Pindayu (Sun)", 1: "Nisargayu (Moon)"}
        out["aayur_type"] = {
            "raw": at, "decoded": _atmap.get(at, str(at)),
            "determined_by": "strongest of Lagna / Sun / Moon (library _stronger_of_lagna_sun_moon)",
        }
        lag = s(aayu._lagna_longevity, jd, place)
        lag_s = s(aayu._lagna_longevity_santhanam, jd, place)
        out["lagna_longevity_years"] = round(float(lag), 4) if isinstance(lag, (int, float)) else lag
        out["lagna_longevity_years_santhanam"] = (
            round(float(lag_s), 4) if isinstance(lag_s, (int, float)) else lag_s)
        try:
            _lon_params = list(inspect.signature(aayu.longevity).parameters)
        except Exception:
            _lon_params = ["jd", "place"]
        if len(_lon_params) >= 3 and _lon_params[:2] == ["dob", "tob"]:
            _uy, _um, _ud, _ufh = env["utils"].jd_to_gregorian(jd)
            _uh = int(_ufh); _umn = int((_ufh - _uh) * 60); _usc = int(round(((_ufh - _uh) * 60 - _umn) * 60))
            pub = s(aayu.longevity, env["drik"].Date(int(_uy), int(_um), int(_ud)), (_uh, _umn, _usc), place)
        else:
            pub = s(aayu.longevity, jd, place)
        if isinstance(pub, tuple) and len(pub) == 2 and isinstance(pub[0], (int, float)):
            out["longevity_public"] = {
                "total_years": round(float(pub[0]), 4),
                "aayur_type_raw": pub[1],
                "aayur_type": _atmap.get(pub[1], str(pub[1])),
                "composition": ("sum of the auto-selected aayu system's mahadasha durations "
                                "(including the lagna period)"),
            }
        else:
            out["longevity_public"] = pub
        out["catalog_parity"] = ("Per system: final_total_years + lagna_longevity_years equals the "
                                 "sum of all_dashas.aayu_<system> mahadasha durations (amsayu uses "
                                 "the method-2 total) - parity cross-check within 0.05 years.")
        out["__note__"] = ("PRIVATE-API extraction from jhora.horoscope.dhasa.graha.aayu after the "
                           "library's own _get_global_constants initializer; the module carries a "
                           "'DO NOT USE THIS YET - NOT FULLY IMPLEMENTED YET' docstring warning and "
                           "_krurodaya_harana a TODO - the same functions nevertheless drive the "
                           "validated 56/56 catalog aayu dashas. Harana composition per "
                           "_apply_harana: per planet the final factor = the MINIMUM across the "
                           "four haranas (Santhanam rule - only the strongest reduction applies, "
                           "they do not multiply). Rahu/Ketu keys can appear in raw factor dicts "
                           "but are never consumed. Longevity values are classical-doctrine "
                           "strength indices, NOT death predictions. Methods: 1 = Santhanam (BPHS lineage), "
                           "2 = Varahamihira (the library default; the catalog amsayu timeline uses "
                           "method 2).")
    except Exception as e:
        out["__error__"] = str(e)
    return out


def build_prediction(env, h, jd, place, planet_positions):
    """PyJHora's bundled prediction TEXT resources + the Parashari life-span category.

 IMPORTANT SEMANTICS: `bundled_texts.*` are PRE-WRITTEN interpretive prose shipped with
 the library (sources: 'How to judge a horoscope' — B.V. Raman; ChinmayaAstrolger.com;
 planet-in-house and house-lord-placement compendiums). They are NOT computed from this
 chart beyond selecting the blocks for the Janma Rasi / placements — quote them as
 library reference text, never as engine-derived facts.
 `life_span_range` IS computed (prediction.longevity.life_span_range): a coarse
 Parashari longevity bracket (0=Alpayu, 1=Madhyayu, 2=Poornayu) — never a date."""
    out = {}
    gen = env.get("prediction_general")
    lon = env.get("prediction_longevity")
    if gen is None and lon is None:
        out["__error__"] = "prediction modules not available in this PyJHora build"
        return out
    if gen is not None:
        try:
            with _quiet():
                r = gen.get_prediction_details(jd, place)
            keymap = {"Janma rasi_1": "janma_rasi_bv_raman_text",
                      "Janma rasi_2": "janma_rasi_chinmaya_text",
                      "Planets": "planets_in_houses_texts",
                      "Houses": "house_lords_placement_texts"}
            texts = {}
            for k, v in (r or {}).items():
                texts[keymap.get(k, k)] = _html_to_text(v)
            out["bundled_texts"] = texts
            out["bundled_texts_note"] = (
                "Pre-written reference prose bundled with PyJHora (BV Raman / ChinmayaAstrolger / "
                "planet-in-house & house-lord compendiums), selected by this chart's Janma Rasi and "
                "placements. Library text, not a computed claim.")
        except Exception as e:
            out["bundled_texts"] = {"__error__": str(e)}
    if lon is not None:
        _patch_life_span_range(lon)
        try:
            idx = int(lon.life_span_range(jd, place))
            names = {0: "Alpayu (short life)", 1: "Madhyayu (middle life)", 2: "Poornayu (full life)"}
            out["life_span_range"] = {"index": idx, "category": names.get(idx, "unknown")}

            out["longevity_bracket"] = out["life_span_range"]
        except Exception as e:
            out["life_span_range"] = {"__error__": str(e)}
        try:
            out["longevity_reference_constants"] = {
                "nakshathra_year": getattr(lon, "nakshathra_year", None),
                "one_year_days": getattr(lon, "one_year_days", None),
                "turns_of_moon": getattr(lon, "turns_of_moon", None),
                "jcd_year_factor": getattr(lon, "jcd_year_factor", None),
            }
        except Exception:
            pass
    return out


def build_alt_engines(env, h, jd, place, planet_positions):
    """ALTERNATIVE computation engines shipped with PyJHora, exposed for CROSSCHECKS only.

 The Surya-Siddhanta module carries its author's own header: 'WORK STILL IN PROGRESS —
 NOT WORKING FOR SOME PLANETS YET'. The Drik (Swiss Ephemeris) values elsewhere in this
 document are authoritative; every ss.* value here is experimental context. Entry points
 that are internally broken in this build are REPORTED (not silently dropped)."""
    out = {}
    ss = env.get("surya_sidhantha")
    drik = env["drik"]
    if ss is None:
        out["__error__"] = "surya_sidhantha module not available in this PyJHora build"
        return out
    out["__label__"] = ("Surya-Siddhanta crosscheck values (module self-labelled work-in-progress). "
                        "Drik values elsewhere in this document are authoritative.")


    _orig_vaara = getattr(drik, "vaara", None)
    try:
        if callable(_orig_vaara):
            drik.vaara = lambda j, p=None, show_vedic_day=True: \
                _orig_vaara(j, p if p is not None else place, show_vedic_day)
        try:
            _ka_fn = getattr(ss, "kali_ahargana", None) or getattr(ss, "kali_ahargana_days", None)
            if _ka_fn is not None:
                try:
                    out["kali_ahargana_surya_siddhanta"] = int(round(float(_ka_fn(jd))))
                except TypeError:
                    out["kali_ahargana_surya_siddhanta"] = int(round(float(_ka_fn(jd, place))))
            else:
                out["kali_ahargana_surya_siddhanta"] = {"status": "unavailable_in_build"}
        except Exception as e:
            out["kali_ahargana_surya_siddhanta"] = {"__error__": str(e)}
    finally:
        if _orig_vaara is not None:
            drik.vaara = _orig_vaara
    try:
        _kk_fn = getattr(ss, "ahargana_khanda_khaadyaka", None)
        if _kk_fn is not None:
            out["ahargana_khanda_khaadyaka"] = round(float(_kk_fn(jd)), 4)
        else:
            out["ahargana_khanda_khaadyaka"] = {"status": "unavailable_in_build", "note": "Removed in PyJHora >=5.0.2"}
    except Exception as e:
        out["ahargana_khanda_khaadyaka"] = {"__error__": str(e)}
    try:
        if hasattr(ss, "sunrise_set"):
            r = ss.sunrise_set(jd, place)
            _sr_h, _sr_s, _ss_h, _ss_s = float(r[0]), r[1], float(r[2]), r[3]
        else:
            _sr = ss.sunrise(jd, place)
            _st = ss.sunset(jd, place)
            _sr_h, _sr_s = float(_sr[0]), _sr[1]
            _ss_h, _ss_s = float(_st[0]), _st[1]
        out["sunrise_set_surya_siddhanta"] = {
            "sunrise_hours": round(_sr_h, 4), "sunrise_hms": _sr_s,
            "sunset_hours": round(_ss_h, 4), "sunset_hms": _ss_s,
            "note": ("Local solar-time approximation from the SS sun-declination semidiurnal arc; "
                     "no equation of time / longitude correction. Compare with the Drik "
                     "sunrise/sunset in panchanga."),
        }
    except Exception as e:
        out["sunrise_set_surya_siddhanta"] = {"__error__": str(e)}


    try:
        sun_long = drik.solar_longitude(jd)
        if isinstance(sun_long, (list, tuple)):
            sun_long = sun_long[0]
        fn = getattr(ss, "ascendant_new", None)
        if fn is not None:
            try:
                r = fn(jd, place, sun_long)
                out["ascendant_surya_siddhanta_new"] = {
                    "sign_index": int(r[0]), "sign": RAASI_NAMES[int(r[0]) % 12],
                    "degree_in_sign": round(float(r[1]), 4),
                    "note": ("EXPERIMENTAL — module author labels it 'NOT WORKING STILL UNDER "
                             "TESTING'; may differ materially from the Drik Lagna in core.* — "
                             "never substitute it for the authoritative ascendant."),
                }
            except Exception as e:
                out["ascendant_surya_siddhanta_new"] = {"__error__": str(e)}
    except Exception as e:
        out["ascendant_surya_siddhanta_new"] = {"__error__": str(e)}
    out["unavailable_in_this_build"] = {
        "solar_month_and_date": "expects a subscriptable panchanga_date; unusable in this build",
        "ascendant_old": "author-labelled 'NOT WORKING STILL UNDER TESTING'; raises a tuple/real TypeError in this build",
        "pradosham_dates": "use vratha.pradosham_dates instead (exposed in the vratha section)",
    }


    class _PlanetListAdapter(dict):
        def index(self, key):
            return list(self.keys()).index(key)

    try:
        if not isinstance(drik.planet_list, _PlanetListAdapter):
            _apply_compat_patch(
                drik, "planet_list", _PlanetListAdapter(drik.planet_list),
                reason="ss.* (Surya-Siddhanta) calls planet_list.index(swe_number); 5.0 "
                       "made planet_list a dict with no .index() — adapter restores the "
                       "old list-position semantics while keeping every dict behaviour")


        _orig_vaara21 = getattr(drik, "vaara", None)
        if callable(_orig_vaara21) and "vaara_shim_21" not in getattr(_orig_vaara21, "__name__", ""):
            def _vaara_shim_21(j, p=None, show_vedic_day=True, _orig=_orig_vaara21):
                return _orig(j, p if p is not None else place, show_vedic_day)
            _vaara_shim_21.__name__ = "vaara_shim_21"
            _apply_compat_patch(
                drik, "vaara", _vaara_shim_21,
                reason="ss.kali_ahargana (inside ss.tithi/nakshatra/planet_positions) "
                       "calls drik.vaara(jd) without the required place; shim binds "
                       "this chart's place")


        if not hasattr(ss, "place"):
            _apply_compat_patch(ss, "place", place,
                                reason="ss.tithi/ss.nakshatra reference a bare global "
                                       "'place' (NameError); bound to this chart's Place")
        try:
            with _quiet():
                _pp_fn = getattr(ss, "planet_positions", None) or getattr(ss, "planetary_positions", None)
                _pp_ss = _pp_fn(jd, place) if _pp_fn is not None else []
            _rows = []
            for _r in (_pp_ss or [])[:10]:
                try:
                    _sgn = int(_r[1][0]) % 12
                    _rows.append({"body": _planet_name(_r[0]) if isinstance(_r[0], int) else str(_r[0]),
                                  "sign": RAASI_NAMES[_sgn],
                                  "degree": round(float(_r[1][1]), 4)})
                except Exception:
                    _rows.append(str(_r))

            _charts21 = env.get("charts")
            _dr = {}
            if _charts21 is not None:
                _drik_pp = _charts21.rasi_chart(jd, place)[:10]
                for _r in _drik_pp:
                    try:
                        _nm = _planet_name(_r[0])
                        _dr[_nm] = {"sign": RAASI_NAMES[int(_r[1][0]) % 12],
                                    "degree": round(float(_r[1][1]), 4)}
                    except Exception:
                        pass
            out["surya_siddhanta_planet_positions"] = {
                "positions": _rows,
                "drik_crosscheck": _dr,
                "__label__": ("Surya-Siddhanta (classical siddhanta) positions vs "
                              "Drik (Swiss Ephemeris). the "
                              "sighra stage is FIXED wrapper-side — the sighra anomaly is "
                              "recomputed from the manda-corrected longitude (upstream used "
                              "a stale closure value) and Mercury/Venus now use the correct "
                              "inferior-planet composition (geocentric = TRUE SUN + sighra "
                              "fala; upstream was off ~150 deg Venus / ~40 deg Mercury). "
                              "With the fix, Mercury lands ~0.5 deg from Drik; Venus keeps "
                              "a ~15-20 deg residual, the CLASSICAL model's documented "
                              "inherent error for Venus, not a bug. The MODERN manda "
                              "periphery table (upstream's default) is retained — "
                              "empirically closer to the ephemeris than the classical "
                              "table (const.planet_mandaphala_periphery). Large deltas "
                              "remain EXPECTED for the fast Moon; the module author labels "
                              "the whole engine work-in-progress — never substitute for "
                              "the Drik chart."),
            }
        except Exception as e:
            out["surya_siddhanta_planet_positions"] = {"__error__": str(e)}
        for _fn_name, _call in (("tithi", lambda: ss.tithi(jd, place)),
                                 ("nakshatra", lambda: ss.nakshatra(jd, place))):
            try:
                with _quiet():
                    _r21 = _call()
                out["surya_siddhanta_" + _fn_name] = _r21
            except Exception as e:
                out["surya_siddhanta_" + _fn_name] = {"__error__": str(e)}
    except Exception as e:
        out["surya_siddhanta_extras"] = {"__error__": str(e)}
    return out


def _exp_json(v):
    """Recursively JSON-sanitize jhora.experiments output (datetime/date/tuple/numpy → plain
 JSON values; anything exotic → str). Experiment modules return rich Python objects that
 would otherwise hit the serialization masker."""
    import datetime as _dt
    if isinstance(v, dict):
        return {str(k): _exp_json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_exp_json(x) for x in v]
    if isinstance(v, _dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, _dt.date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        return int(v)
    if isinstance(v, float):
        return round(v, 4)
    if hasattr(v, "item"):
        try:
            return _exp_json(v.item())
        except Exception:
            pass
    return str(v)


def _expand_md_ad_segments_shim(vdb_info):
    """Adapter for jhora.experiments.marriage*: those modules were written against the OLD
 get_vimsottari_dhasa_bhukthi row format (md, ad, 'YYYY-MM-DD ...') but PyJHora 4.8.7
 returns (lords_chain, (Y, M, D, fractional_hours), duration_years) — hence their stock
 expander dies with "'float' object has no attribute 'split'". This shim rebuilds the
 [{'md','ad','pd','start','end'}, ...] segment list the scorers expect. Verified to
 produce sane scored windows with marriage2/marriage5."""
    import datetime as _dt
    segs = []
    if not vdb_info:
        return segs
    starts = []
    for row in vdb_info:
        try:
            lords = row[0]
            md = int(lords[0]) if len(lords) > 0 else None
            ad = int(lords[1]) if len(lords) > 1 else None
            y, m, d, fh = row[1]
            starts.append((md, ad,
                           _dt.datetime(int(y), int(m), int(d)) + _dt.timedelta(hours=float(fh))))
        except Exception:
            continue
    starts.sort(key=lambda t: t[2])
    for i, (md, ad, st) in enumerate(starts):
        en = (starts[i + 1][2] - _dt.timedelta(seconds=1) if i < len(starts) - 1
              else _dt.datetime(9999, 12, 31, 23, 59, 59))
        segs.append({"md": md, "ad": ad, "pd": None, "start": st, "end": en})
    return segs


def build_experiments(env, h, jd, place, planet_positions, marriage_window=None, deep=False):
    """EXPERIMENTAL research-grade predictors from jhora.experiments (opt-in: --experiments).

 Contents: PVR-style marriage-window scorers (marriage5 primary, marriage2 variant),
 Jupiter+Saturn double-transit scans and sensitive-point scans. These are the library
 author's research heuristics — NOT classical Parashari/Jaimini doctrine. Every consumer
 must treat them as hypotheses requiring corroboration from the decoded dasha + transits
 sections. The heavy degree-locked scan runs only with deep=True (--experiments-deep)."""
    out = {}
    out["__label__"] = ("EXPERIMENTAL research predictors (jhora.experiments). NOT classical doctrine — "
                        "hypotheses only; corroborate against dasha + transits before quoting.")


    if not any(env.get(k) for k in ("exp_marriage5", "exp_marriage2",
                                    "exp_double_transit", "exp_sensitive_point")):
        out["status"] = "deprecated_upstream"
        out["note"] = ("jhora.experiments was REMOVED in the PyJHora 5.0 dev line; every "
                       "predictor below carries a typed not-available marker. Marriage/"
                       "timing conclusions rest on the classical sections (Vimsottari + "
                       "Narayana + transits, which include the double-transit crosschecks).")
    yb = h.Date.year
    w0 = w1 = None
    if marriage_window:
        try:
            w0, w1 = int(marriage_window[0]), int(marriage_window[1])
        except Exception:
            w0 = w1 = None
    if w0 and w1:
        age_range = (max(15, min(w0, w1) - yb), min(80, max(w0, w1) - yb))
    else:
        age_range = (20, 35)
    out["marriage_age_range_used"] = list(age_range)
    out["marriage_calendar_window"] = [w0, w1] if (w0 and w1) else "default (from age range)"


    for mk in ("exp_marriage5", "exp_marriage2"):
        mod = env.get(mk)
        if mod is not None and hasattr(mod, "_expand_to_md_ad_segments"):
            _apply_compat_patch(mod, "_expand_to_md_ad_segments", _expand_md_ad_segments_shim,
                                reason="experiments.marriage* scorers expect the OLD "
                                       "(md, ad, 'YYYY-MM-DD..') row format; 4.8.7/5.0 return "
                                       "(lords_chain, (Y,M,D,fh), dur_years) — shim rebuilds "
                                       "the segment list (NOTE: jhora.experiments was REMOVED "
                                       "in 5.0; patch applies only when the package exists)")

    def _dec_windows(rows):
        res = []
        for w in rows or []:
            if not isinstance(w, dict):
                res.append(_exp_json(w))
                continue
            row = {}
            ww = w.get("window")
            try:
                row["year"] = w.get("year")
                row["month"] = w.get("month")
                if isinstance(ww, (tuple, list)) and len(ww) == 2:
                    row["window_start"] = ww[0].strftime("%Y-%m-%d") if hasattr(ww[0], "strftime") else str(ww[0])
                    row["window_end"] = ww[1].strftime("%Y-%m-%d") if hasattr(ww[1], "strftime") else str(ww[1])
                row["score"] = w.get("score")
                row["candidate_id"] = w.get("candidate_id")
                row["reasons"] = _exp_json(w.get("reasons"))
                if "_year_ev" in w:
                    row["year_evidence"] = _exp_json(w.get("_year_ev"))
            except Exception:
                row = _exp_json(w)
            res.append(row)
        return res

    m5 = env.get("exp_marriage5")
    if m5 is not None:
        try:
            with _quiet():
                rows = m5.predict_marriage_windows_from_jd_place(jd, place, start_year=w0, end_year=w1)
            out["marriage5_windows"] = _dec_windows(rows)
            out["marriage5_note"] = ("Top-K scored candidate months (Vimsottari MD/AD gating + ithasala orb + "
                                     "Jupiter transit + Sudarsana-chakra year support + varshaphala triggers). "
                                     "reasons.md_ad_pd_names is already decoded; score is a research heuristic.")
        except Exception as e:
            out["marriage5_windows"] = {"__error__": str(e)}
    else:
        out["marriage5_windows"] = {"__error__": "jhora.experiments.marriage5 not available"}
    m2 = env.get("exp_marriage2")
    if m2 is not None:
        try:
            with _quiet():
                rows = m2.predict_marriage_windows_from_jd_place(jd, place, start_year=w0, end_year=w1)
            out["marriage2_windows_variant"] = _dec_windows(rows)
        except Exception as e:
            out["marriage2_windows_variant"] = {"__error__": str(e)}
    else:
        out["marriage2_windows_variant"] = {
            "__error__": "jhora.experiments.marriage2 not available "
                         "(the jhora.experiments package was REMOVED in PyJHora 5.0)"}

    dtm = env.get("exp_double_transit")
    if dtm is not None:
        try:
            with _quiet():
                rows = dtm.double_transit_marriage_windows(jd, place, marriage_age_range=age_range,
                                                           step_days=30.0)
            dec = []
            for r in rows or []:
                rr = dict(r) if isinstance(r, dict) else {"raw": r}
                d = rr.get("date")
                if isinstance(d, (tuple, list)) and len(d) >= 3:
                    rr["date"] = "%04d-%02d-%02d%s" % (
                        int(d[0]), int(d[1]), int(d[2]),
                        (" " + _hours_to_hhmm(d[3])) if len(d) > 3 else "")
                for k in ("sat_sign", "jup_sign"):
                    if isinstance(rr.get(k), int):
                        rr[k + "_name"] = RAASI_NAMES[int(rr[k]) % 12]
                dec.append(_exp_json(rr))
            out["double_transit_windows"] = dec
            out["double_transit_note"] = (
                "Jupiter+Saturn double-transit sampling every 30 days over ages %d-%d. "
                "*_targets are HOUSE numbers (from Lagna); ok/lagna_ok/chandra_ok are the "
                "module's own boolean gates." % age_range)
        except Exception as e:
            out["double_transit_windows"] = {"__error__": str(e)}
        if deep:
            try:
                with _quiet():
                    rows = dtm.double_transit_marriage_windows_degree_locked(
                        jd, place, marriage_age_range=age_range)
                out["double_transit_degree_locked"] = _exp_json(rows)
                out["double_transit_degree_locked_note"] = (
                    "Degree-locked variant (±3° orb, pair windows) — slow scan (~15s+); "
                    "empty list = no degree-locked window found in range.")
            except Exception as e:
                out["double_transit_degree_locked"] = {"__error__": str(e)}
    else:
        out["double_transit_windows"] = {
            "__error__": "jhora.experiments.double_transit not available "
                         "(the jhora.experiments package was REMOVED in PyJHora 5.0)"}

    spm = env.get("exp_sensitive_point")
    if spm is not None:
        for nm, fn in (("scan_dt_perfect_fit", getattr(spm, "scan_dt_perfect_fit_windows", None)),
                       ("scan_part3_with_7th_target",
                        getattr(spm, "scan_part3_with_7th_target_windows", None))):
            if fn is None:
                continue
            try:
                with _quiet():
                    rows = fn(jd, place, marriage_age_range=age_range, print_diagnostics=False)
                dec = []
                for r in rows or []:
                    if not isinstance(r, dict):
                        dec.append(_exp_json(r))
                        continue
                    rr = _exp_json(r)
                    for k in ("start_jd", "end_jd"):
                        v = r.get(k)
                        if isinstance(v, (tuple, list)) and len(v) >= 3:
                            rr[k] = "%04d-%02d-%02d%s" % (
                                int(v[0]), int(v[1]), int(v[2]),
                                (" " + _hours_to_hhmm(v[3])) if len(v) > 3 else "")
                    smp = r.get("sample")
                    if isinstance(smp, dict) and "sev_lord_id" in smp and isinstance(rr.get("sample"), dict):
                        try:
                            rr["sample"]["sev_lord"] = PLANET_ORDER[int(smp["sev_lord_id"]) % 9]
                        except Exception:
                            pass
                    dec.append(rr)
                out[nm] = dec
            except Exception as e:
                out[nm] = {"__error__": str(e)}
    else:
        for nm in ("scan_dt_perfect_fit", "scan_part3_with_7th_target"):
            out[nm] = {"__error__": "jhora.experiments.sensitive_point not available "
                                    "(the jhora.experiments package was REMOVED in PyJHora 5.0)"}
    return out


def build_prashna(env, h, jd, place, planet_positions, number=None, system="kp249",
                  query_house=None):
    """WRAPPER Prashna / horary.

 PyJHora has NO Ashtamangala/Tambula module (library scan is still true
 for those English spellings). It DOES ship number-to-lagna helpers under the
 spelling `prasna` (utils.get_prasna_lagna_KP_249_*, get_prasna_lagna_108_*,
 get_prasna_lagna_nadi_* plus const.prasna_kp_249_dict — 249 entries). This
 section:
 * treats the supplied datetime as the QUESTION MOMENT (same D1 chart);
 * extracts the eight classical Ashtamangala *limbs as FACTS* from panchanga
 + lagna/hora (not a yes/no oracle);
 * maps an optional querent number through the library KP-249 / 108 / nadi-150
 tables to a prasna lagna;
 * reports Trisphuta / Chatur / Pancha sphuta of the question moment;
 * lists occupants/lord of an optional query house.

 HARD RULE: this is a FACT SHEET. It never invents a yes/no answer.
 """
    drik = env["drik"]; utils = env["utils"]; const = env["const"]
    sphuta = env.get("sphuta")
    out = {
        "__note__": ("wrapper Prashna. Question moment = the chart datetime. "
                     "Library helpers used: utils.get_prasna_lagna_KP_249_for_rasi_chart, "
                     "get_prasna_lagna_108_for_rasi_chart, get_prasna_lagna_nadi_for_rasi_chart, "
                     "const.prasna_kp_249_dict, sphuta.tri/chatur/pancha_sphuta. "
                     "There is still no Ashtamangala/Tambula *oracle* in PyJHora — limbs "
                     "below are decoded panchanga facts, not a binary answer."),
        "question_moment": {
            "date": "%04d-%02d-%02d" % (h.Date.year, h.Date.month, h.Date.day),
            "time": str(getattr(h, "birth_time", None)),
            "julian_day_local": jd,
        },
    }
    ppl = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(ppl[LAGNA])
    out["prasna_lagna_from_chart"] = {
        "sign_index": asc_sign, "sign": RAASI_NAMES[asc_sign],
        "longitude": round(ppl[LAGNA], 4),
        "nakshatra": _nakshatra_of_long(ppl[LAGNA])[0],
        "nakshatra_pada": _nakshatra_of_long(ppl[LAGNA])[1],
        "note": "Ascendant at the question moment (the horary lagna).",
    }


    limbs = {}
    try:
        t = drik.tithi(jd, place)
        tn, tp = _tithi_name(t[0])
        limbs["tithi"] = {"index": t[0], "name": tn, "paksha": tp}
        if len(t) > 2:
            limbs["tithi"].update(_span_times(t[1], t[2]))
    except Exception as e:
        limbs["tithi"] = {"__error__": str(e)}
    try:
        n = drik.nakshatra(jd, place)
        limbs["nakshatra"] = {"index": n[0], "name": NAKSHATRAS[(int(n[0]) - 1) % 27],
                              "pada": n[1] if len(n) > 1 else None}
    except Exception as e:
        limbs["nakshatra"] = {"__error__": str(e)}
    try:
        y = drik.yogam(jd, place)
        limbs["yoga"] = {"index": y[0], "name": YOGA_NAMES[(int(y[0]) - 1) % 27]}
    except Exception as e:
        limbs["yoga"] = {"__error__": str(e)}
    try:
        k = drik.karana(jd, place)
        limbs["karana"] = {"index": k[0], "name": _karana_name(k[0])}
    except Exception as e:
        limbs["karana"] = {"__error__": str(e)}
    try:
        w = drik.vaara(jd, place)
        limbs["vara"] = {"index": w, "name": WEEKDAY_NAMES[int(w) % 7]}
    except Exception as e:
        limbs["vara"] = {"__error__": str(e)}
    limbs["lagna"] = dict(out["prasna_lagna_from_chart"])
    try:

        VARA_LORDS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
        CHALDAEAN = ["Sun", "Venus", "Mercury", "Moon", "Saturn", "Jupiter", "Mars"]
        def _jd_of(x):
            if isinstance(x, (int, float)) and not isinstance(x, bool) and 2000000 < float(x) < 3000000:
                return float(x)
            if isinstance(x, (list, tuple)):
                for it in x:
                    v = _jd_of(it)
                    if v is not None:
                        return v
            return None
        sr_jd = _jd_of(drik.sunrise(jd, place))
        w_idx = int(drik.vaara(jd, place)) % 7
        hrs = (jd - sr_jd) * 24.0 if sr_jd is not None else None
        if hrs is not None and hrs < 0:
            w_idx = (w_idx - 1) % 7
            sr_jd = _jd_of(drik.sunrise(jd - 1, place))
            hrs = (jd - sr_jd) * 24.0 if sr_jd is not None else None
        if hrs is not None:
            k = int(hrs) % 24
            start = CHALDAEAN.index(VARA_LORDS[w_idx])
            limbs["hora"] = {"lord": CHALDAEAN[(start + k) % 7], "hora_index_of_day": k,
                             "hours_since_sunrise": round(hrs, 4)}
        else:
            limbs["hora"] = {"__error__": "sunrise JD unavailable"}
    except Exception as e:
        limbs["hora"] = {"__error__": str(e)}
    try:
        moon_sign = _sign_of_long(ppl["Moon"])
        limbs["chandra_rasi"] = {"sign_index": moon_sign, "sign": RAASI_NAMES[moon_sign],
                                 "house_from_lagna": _house_number(asc_sign, moon_sign)}
    except Exception as e:
        limbs["chandra_rasi"] = {"__error__": str(e)}
    out["ashtamangala_limbs"] = {
        "limbs": limbs,
        "__note__": ("Classical Kerala Ashtamangala Prashna uses eight lots (tithi, "
                     "nakshatra, yoga, karana, vara, lagna, hora, chandra-rasi among "
                     "the common limbs). These are FACTS of the question moment. The "
                     "library has no tambula/coin-toss / yes-no reducer — do NOT invent one."),
    }


    sys_name = (system or "kp249").lower().replace("-", "").replace("_", "")
    num_block = {"system_requested": sys_name, "number": number}
    if number is None:
        num_block["__note__"] = ("No --prashna-number given. Pass 1..249 (KP), 1..108 (nadi-108) "
                                 "or 1..1800 (nadi-150) to resolve a number-prasna lagna.")
    else:
        try:
            n = int(number)
            if sys_name in ("kp249", "kp", "249"):
                if n < 1 or n > 249:
                    num_block["__error__"] = "KP-249 number must be 1..249 (got %s)" % n
                else:
                    row = const.prasna_kp_249_dict[n]
                    nak, sd, ed = int(row[1]), float(row[2]), float(row[3])
                    lib_rasi = int(utils.get_prasna_lagna_KP_249_for_rasi_chart(n))
                    num_block.update({
                        "system": "KP-249 (const.prasna_kp_249_dict)",
                        "number": n,
                        "rasi_index": lib_rasi, "sign": RAASI_NAMES[lib_rasi % 12],
                        "nakshatra_index": nak,
                        "nakshatra": NAKSHATRAS[nak % 27],
                        "span_in_sign_deg": [round(sd, 6), round(ed, 6)],
                        "sign_lord": _decode_planet_id(row[4]) if len(row) > 4 else None,
                        "star_lord": _decode_planet_id(row[5]) if len(row) > 5 else None,
                        "sub_lord": _decode_planet_id(row[6]) if len(row) > 6 else None,
                        "house_from_chart_lagna": _house_number(asc_sign, lib_rasi % 12),
                    })
            elif sys_name in ("nadi108", "108", "nadi"):
                if n < 1 or n > 108:
                    num_block["__error__"] = "nadi-108 number must be 1..108 (got %s)" % n
                else:

                    lib_rasi = int(utils.get_prasna_lagna_108_for_rasi_chart(n))
                    corr = (n - 1) // 9   
                    num_block.update({
                        "system": "nadi-108 (utils.get_prasna_lagna_108_for_rasi_chart)",
                        "number": n,
                        "library_rasi_index": lib_rasi,
                        "library_sign": (RAASI_NAMES[lib_rasi] if 0 <= lib_rasi <= 11
                                         else "OUT_OF_RANGE_%s" % lib_rasi),
                        "corrected_rasi_index": corr,
                        "corrected_sign": RAASI_NAMES[corr % 12],
                        "correction_note": ("library formula is number//9, which maps 108->12 "
                                            "(invalid) and 9->1 (Taurus) instead of (n-1)//9. "
                                            "Cite corrected_sign; library_sign is the raw helper."),
                        "navamsa_index": int(utils.get_prasna_lagna_108_for_navamsa(n)),
                        "house_from_chart_lagna": _house_number(asc_sign, corr % 12),
                    })
            elif sys_name in ("nadi150", "150", "nadiamsa"):
                if n < 1 or n > 1800:
                    num_block["__error__"] = "nadi-150 number must be 1..1800 (got %s)" % n
                else:
                    lib_rasi = int(utils.get_prasna_lagna_nadi_for_rasi_chart(n))
                    corr = (n - 1) // 150
                    num_block.update({
                        "system": "nadi-150 (utils.get_prasna_lagna_nadi_for_rasi_chart)",
                        "number": n,
                        "library_rasi_index": lib_rasi,
                        "library_sign": (RAASI_NAMES[lib_rasi] if 0 <= lib_rasi <= 11
                                         else "OUT_OF_RANGE_%s" % lib_rasi),
                        "corrected_rasi_index": corr % 12,
                        "corrected_sign": RAASI_NAMES[corr % 12],
                        "correction_note": "library uses number//150; corrected uses (n-1)//150.",
                        "house_from_chart_lagna": _house_number(asc_sign, corr % 12),
                    })
            else:
                num_block["__error__"] = "unknown --prashna-system %r (use kp249|nadi108|nadi150)" % system
        except Exception as e:
            num_block["__error__"] = str(e)
    out["number_prasna"] = num_block


    dob = drik.Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    sph = {}
    if sphuta is not None:
        for name in ("tri_sphuta", "chatur_sphuta", "pancha_sphuta"):
            fn = getattr(sphuta, name, None)
            if not fn:
                continue
            try:
                with _quiet():
                    res = fn(dob, tob, place)
                sph[name] = ({k: _strip_html(v) for k, v in res.items()}
                             if isinstance(res, dict) else _decode_sphuta(res)
                             if "_decode_sphuta" in globals() else res)
            except Exception as e:
                sph[name] = {"__error__": str(e)}
    else:
        sph["__error__"] = "sphuta module unavailable"
    out["sphutas_of_question"] = sph


    qh = 7 if query_house is None else int(query_house)
    if qh < 1 or qh > 12:
        out["query_house"] = {"__error__": "query house must be 1..12"}
    else:
        sign = (asc_sign + qh - 1) % 12
        occ = [p for p in PLANET_ORDER if _house_number(asc_sign, _sign_of_long(ppl[p])) == qh]
        lord = SIGN_LORDS[sign]
        lord_house = None
        try:
            lord_house = _house_number(asc_sign, _sign_of_long(ppl[lord]))
        except Exception:
            pass
        out["query_house"] = {
            "house": qh,
            "sign": RAASI_NAMES[sign],
            "sign_lord": lord,
            "occupants": occ,
            "lord_occupies_house": lord_house,
            "defaulted_to_7th": query_house is None,
            "__note__": ("Default query house = 7 (the classical 'question/other party' "
                         "bhava) when --query-house is omitted. Occupants and lord are "
                         "whole-sign from the question-moment lagna."),
        }
    return out


def build_verdicts(doc):
    """FAST ledger: every combination is present | absent | unknown.

 Stops two AIs from disagreeing on the same JSON: one treating a missing
 yogas_all key as absent, the other as unevaluated; one treating a list as
 present, the other as 'not a boolean'. Readers MUST cite verdicts.by_name[X]
 and MUST NOT infer presence from a missing key.
 """
    by_name = {}
    sources = []

    def put(name, val, source):
        key = str(name)
        v = _verdict_from_value(val)
        v["source"] = source
        prior = by_name.get(key)
        if prior and prior.get("status") == "conflict":
            prior["evidence"].append(v)
            return
        if prior and prior["present"] is not None:
            if v["present"] is None:
                return
            if prior["present"] != v["present"]:
                by_name[key] = {"present": None, "status": "conflict", "source": "multiple",
                                "evidence": [prior, v]}
                return
        by_name[key] = v
        sources.append(source)

    yo = doc.get("yogas") or {}
    if isinstance(yo, dict):
        for k, val in yo.items():
            if k.startswith("__") or k in ("computed_yogas", "__capability__"):
                continue
            put(k, val, "yogas")
        comp = yo.get("computed_yogas") or {}
        if isinstance(comp, dict):
            for k, val in comp.items():
                if k.startswith("__"):
                    continue
                put(k, val, "yogas.computed_yogas")

    ya = doc.get("yogas_all") or {}
    if isinstance(ya, dict):
        pres = ya.get("yogas_present") or {}
        if isinstance(pres, dict):
            for k, val in pres.items():
                put(k, {"present": True, "detail": val}, "yogas_all.yogas_present")
        for k in ya.get("yogas_absent") or []:
            put(k, False, "yogas_all.yogas_absent")

    ds = doc.get("doshas") or {}
    if isinstance(ds, dict):
        checked = ds.get("doshas_checked") or {}
        if isinstance(checked, dict):
            for k, val in checked.items():
                put(k, val, "doshas.doshas_checked")
        for typed in ("manglik", "kala_sarpa", "pitru_dosha", "shrapit", "kalathra", "ganda_moola"):
            if typed in ds:
                put(typed, ds[typed], "doshas." + typed)

    ry = doc.get("raja_yogas") or {}
    if isinstance(ry, dict):
        for i in (1, 2, 3):
            k = "other_raja_yoga_%d" % i
            if k in ry:
                put(k, ry[k], "raja_yogas")

    present = sorted(k for k, v in by_name.items() if v.get("present") is True)
    absent = sorted(k for k, v in by_name.items() if v.get("present") is False)
    unknown = sorted(k for k, v in by_name.items() if v.get("present") is None)
    return {
        "by_name": by_name,
        "present": present,
        "absent": absent,
        "unknown": unknown,
        "counts": {"present": len(present), "absent": len(absent), "unknown": len(unknown),
                   "total": len(by_name)},
        "__note__": ("THE ONLY allowed source for 'is combination X present?'. "
                     "present=true/false/null. A name missing from by_name was NOT evaluated "
                     "(do not call it absent). yogas_all.yogas_present is a PRESENT-only "
                     "subset — use yogas_absent / this ledger for negatives. Cite "
                     "verdicts.by_name[<name>].present, never guess from a list vs bool."),
    }


VEDIC_ASPECT_OFFSETS = {
    "Sun": (6,), "Moon": (6,), "Mercury": (6,), "Venus": (6,),
    "Mars": (3, 6, 7),      
    "Jupiter": (4, 6, 8),   
    "Saturn": (2, 6, 9),    
    "Rahu": (6,), "Ketu": (6,),
}


COMBUSTION_ORBS_BPHS = {"Moon": 12.0, "Mars": 17.0, "Mercury": 14.0,
                        "Jupiter": 11.0, "Venus": 10.0, "Saturn": 15.0}
COMBUSTION_ORBS_BPHS_RETRO = {"Mercury": 12.0, "Venus": 8.0}

_TS_GRAMMAR = (
    "Grammar (comma = AND of conditions; planet/sign/nakshatra names are "
    "case-insensitive): 'Jupiter in 5' (natal house from Lagna) | 'Saturn in "
    "12 from Moon' | 'Jupiter in Scorpio' (sign) | 'Moon in Rohini' "
    "(nakshatra) | 'Saturn conjunct Sun' (transit planet in the natal "
    "planet's SIGN) | 'Jupiter aspect Venus' (Vedic drishti of the TRANSIT "
    "planet onto the NATAL planet's sign) | 'Jupiter on 10' (occupies OR "
    "aspects natal house 10) | 'double-transit 10' (Jupiter AND Saturn both "
    "'on' house 10 — the K.N.Rao double-transit principle) | 'Mercury "
    "retrograde' | 'Venus combust' (BPHS orb vs the transit Sun) | 'Mars "
    "direct'."
)


def _ts_parse_condition(text):
    """Parse ONE transit-search condition (case-insensitive) -> dict | raises ValueError."""
    import re as _re
    t = " ".join(str(text).strip().split())
    if not t:
        raise ValueError("empty condition")
    low = t.lower()
    planets = {p.lower(): p for p in PLANET_ORDER}
    signs = {s.lower(): s for s in RAASI_NAMES}
    naks = {n.lower(): n for n in NAKSHATRAS[:27]}

    m = _re.match(r"^(dt|double[- ]transit)\s+(\d{1,2})(?:\s+from\s+(moon|lagna))?$", low)
    if m:
        hno = int(m.group(2))
        if not 1 <= hno <= 12:
            raise ValueError("house must be 1..12 in %r" % text)
        return {"kind": "double_transit", "house": hno,
                "frame": (m.group(3) or "lagna")}

    m = _re.match(r"^([a-z]+)\s+(retrograde|retro|direct)$", low)
    if m and m.group(1) in planets:
        return {"kind": "motion", "planet": planets[m.group(1)],
                "retro": m.group(2) != "direct"}

    m = _re.match(r"^([a-z]+)\s+(combust|asta)$", low)
    if m and m.group(1) in planets:
        if m.group(1) in ("sun",):
            raise ValueError("the Sun is never combust")
        return {"kind": "combust", "planet": planets[m.group(1)]}

    m = _re.match(r"^([a-z]+)\s+(conjunct|with|on)\s+([a-z]+)$", low)
    if m and m.group(1) in planets and m.group(3) in planets:
        return {"kind": "conjunct_natal", "planet": planets[m.group(1)],
                "natal_planet": planets[m.group(3)]}

    m = _re.match(r"^([a-z]+)\s+aspects?\s+([a-z]+)$", low)
    if m and m.group(1) in planets and m.group(2) in planets:
        return {"kind": "aspect_natal", "planet": planets[m.group(1)],
                "natal_planet": planets[m.group(2)]}

    m = _re.match(r"^([a-z]+)\s+on\s+(\d{1,2})(?:\s+from\s+(moon|lagna))?$", low)
    if m and m.group(1) in planets:
        hno = int(m.group(2))
        if not 1 <= hno <= 12:
            raise ValueError("house must be 1..12 in %r" % text)
        return {"kind": "on_house", "planet": planets[m.group(1)], "house": hno,
                "frame": (m.group(3) or "lagna")}

    m = _re.match(r"^([a-z]+)\s+in\s+(\d{1,2})(?:\s+from\s+(moon|lagna))?$", low)
    if m and m.group(1) in planets:
        hno = int(m.group(2))
        if not 1 <= hno <= 12:
            raise ValueError("house must be 1..12 in %r" % text)
        return {"kind": "in_house", "planet": planets[m.group(1)], "house": hno,
                "frame": (m.group(3) or "lagna")}

    m = _re.match(r"^([a-z]+)\s+in\s+([a-z]+)$", low)
    if m and m.group(1) in planets:
        word = m.group(2)
        if word in signs:
            return {"kind": "in_sign", "planet": planets[m.group(1)],
                    "sign": signs[word]}
        if word in naks:
            return {"kind": "in_nakshatra", "planet": planets[m.group(1)],
                    "nakshatra": naks[word]}
        raise ValueError("unknown sign/nakshatra %r in %r" % (m.group(2), text))
    raise ValueError("cannot parse condition %r. %s" % (text, _TS_GRAMMAR))


def _ts_pretty(cond):
    k = cond["kind"]
    if k == "in_house":
        return "%s transiting natal house %d (from %s)" % (
            cond["planet"], cond["house"], cond["frame"].title())
    if k == "on_house":
        return ("%s occupying or aspecting natal house %d (from %s)"
                % (cond["planet"], cond["house"], cond["frame"].title()))
    if k == "double_transit":
        return ("Jupiter AND Saturn both occupying or aspecting house %d "
                "(from %s) — double-transit principle" % (cond["house"], cond["frame"]))
    if k == "in_sign":
        return "%s transiting %s" % (cond["planet"], cond["sign"])
    if k == "in_nakshatra":
        return "%s transiting nakshatra %s" % (cond["planet"], cond["nakshatra"])
    if k == "conjunct_natal":
        return "%s transiting the natal %s's sign (sign conjunction)" % (
            cond["planet"], cond["natal_planet"])
    if k == "aspect_natal":
        return "%s's Vedic drishti on the natal %s's sign" % (
            cond["planet"], cond["natal_planet"])
    if k == "motion":
        return "%s %s" % (cond["planet"], "retrograde" if cond["retro"] else "direct")
    if k == "combust":
        return "%s combust (BPHS orb vs transit Sun)" % cond["planet"]
    return str(cond)


def _ts_evaluate(conds, ctx):
    """Evaluate AND of all conditions against a context built per scan instant.

 ctx = {"trans": {planet: lon}, "natal": {planet: lon}, "asc_sign": int,
 "moon_sign": int, "retro": set(planetnames), "sun_lon": float}
 """
    def aspected_signs(planet, from_sign):
        return {(from_sign + off) % 12 for off in VEDIC_ASPECT_OFFSETS.get(planet, ())}

    def frame_sign(frame):
        return ctx["moon_sign"] if frame == "moon" else ctx["asc_sign"]

    for c in conds:
        k = c["kind"]
        if k == "motion":
            if c["retro"] != (c["planet"] in ctx["retro"]):
                return False
        elif k == "combust":
            p, s = c["planet"], ctx["sun_lon"]
            lon = ctx["trans"].get(p)
            if lon is None:
                return False
            d = abs(lon - s) % 360.0
            d = min(d, 360.0 - d)
            orb = COMBUSTION_ORBS_BPHS_RETRO.get(p, COMBUSTION_ORBS_BPHS.get(p, 15.0)) \
                if p in ctx["retro"] else COMBUSTION_ORBS_BPHS.get(p, 15.0)
            if d >= orb:
                return False
        elif k == "in_house":
            lon = ctx["trans"].get(c["planet"])
            if lon is None:
                return False
            if _house_number(frame_sign(c["frame"]), _sign_of_long(lon)) != c["house"]:
                return False
        elif k == "on_house":
            lon = ctx["trans"].get(c["planet"])
            if lon is None:
                return False
            t_sign = _sign_of_long(lon)
            target_sign = (frame_sign(c["frame"]) + c["house"] - 1) % 12
            if t_sign != target_sign and target_sign not in aspected_signs(c["planet"], t_sign):
                return False
        elif k == "double_transit":
            f = frame_sign(c["frame"])
            target_sign = (f + c["house"] - 1) % 12
            for pl in ("Jupiter", "Saturn"):
                lon = ctx["trans"].get(pl)
                if lon is None:
                    return False
                t_sign = _sign_of_long(lon)
                if t_sign != target_sign and target_sign not in aspected_signs(pl, t_sign):
                    return False
        elif k == "in_sign":
            lon = ctx["trans"].get(c["planet"])
            if lon is None or RAASI_NAMES[_sign_of_long(lon)] != c["sign"]:
                return False
        elif k == "in_nakshatra":
            lon = ctx["trans"].get(c["planet"])
            if lon is None:
                return False
            nak, _pada, _frac = _nakshatra_of_long(lon)
            if nak != c["nakshatra"]:
                return False
        elif k == "conjunct_natal":
            lon = ctx["trans"].get(c["planet"])
            nat = ctx["natal"].get(c["natal_planet"])
            if lon is None or nat is None:
                return False
            if _sign_of_long(lon) != _sign_of_long(nat):
                return False
        elif k == "aspect_natal":
            lon = ctx["trans"].get(c["planet"])
            nat = ctx["natal"].get(c["natal_planet"])
            if lon is None or nat is None:
                return False
            if _sign_of_long(nat) not in aspected_signs(c["planet"], _sign_of_long(lon)):
                return False
        else:
            return False
    return True


def _scan_positions(env, jd_t, place):
    """Sidereal longitudes of the 9 grahas at jd_t (one rasi_chart call)."""
    with _quiet():
        pos = env["charts"].rasi_chart(jd_t, place)
    return _planetary_longitude(pos)


def _jd_to_iso_hhmm(jd_t, utils_mod):
    try:
        y, m, d, fh = utils_mod.jd_to_gregorian(float(jd_t))
        midnight = dt.datetime(int(y), int(m), int(d))
        return (midnight + dt.timedelta(minutes=round(fh * 60))).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError, OverflowError):
        return None


def _iso_to_jd(s, utils_mod):
    """'YYYY-MM-DD[ HH:MM]' -> JD (local-clock convention, like the rest of the doc)."""
    try:
        y, mo, d = [int(x) for x in s[:10].split("-")]
        hh = int(s[11:13]) if len(s) > 11 else 0
        mm = int(s[14:16]) if len(s) > 14 else 0
        return utils_mod.julian_day_number((y, mo, d), (hh, mm, 0))
    except Exception:
        return None


def build_transit_search(env, h, jd, place, natal_planet_positions, specs,
                         jd_from, jd_to, step_days=1.0, max_days=3660):
    """scan a date range and return the WINDOWS in which every
 condition of each spec holds simultaneously.

 Method (disclosed in the output): daily scan at 12:00 local (the same JD
 convention as the transits section), state-change bisection to ~hour
 precision, sign-based conjunction/aspect doctrine, BPHS combustion orbs,
 retrograde detected from day-over-day longitude regression (normalized to
 (-180,180] so the wraparound never misfires).
 """
    utils = env["utils"]
    natal_long = _planetary_longitude(natal_planet_positions)
    asc_sign = _sign_of_long(natal_long[LAGNA])
    moon_sign = _sign_of_long(natal_long["Moon"])
    sun_lon_natal_note = natal_long.get("Sun")

    span_days = float(jd_to) - float(jd_from)
    clipped = False
    if span_days > max_days:
        jd_to = jd_from + max_days
        clipped = True
        span_days = max_days
    if span_days <= 0 or step_days <= 0:
        return {"__error__": "transit-search range is empty, reversed, or uses an invalid step"}

    def ctx_at(jd_t, prev_long=None):
        trans = _scan_positions(env, jd_t, place)
        retro = set()
        if prev_long is not None:
            for p in PLANET_ORDER:
                a, b = prev_long.get(p), trans.get(p)
                if a is None or b is None:
                    continue
                delta = (b - a + 180.0) % 360.0 - 180.0
                if delta < 0:
                    retro.add(p)
        return {"trans": trans, "natal": natal_long, "asc_sign": asc_sign,
                "moon_sign": moon_sign, "retro": retro,
                "sun_lon": trans.get("Sun")}, trans

    queries = []
    for spec in specs:
        spec = str(spec).strip()
        conds, parse_errs = [], []
        for part in spec.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                conds.append(_ts_parse_condition(part))
            except ValueError as e:
                parse_errs.append(str(e))
        q = {"spec": spec,
             "from": _jd_to_iso_hhmm(jd_from, utils),
             "to": _jd_to_iso_hhmm(jd_to, utils)}
        if parse_errs or not conds:
            q["__error__"] = "; ".join(parse_errs) or "No transit condition was supplied."
            q["grammar"] = _TS_GRAMMAR
            queries.append(q)
            continue
        q["parsed"] = [_ts_pretty(c) for c in conds]
        eff_step, step_policy = _recommended_step_days(conds, span_days, requested_step=step_days)
        bisect_steps = _recommended_bisection_steps(eff_step)
        q["step_days"] = round(eff_step, 6)
        q["step_policy"] = step_policy
        q["bisection_steps"] = bisect_steps
        q["boundary_precision_minutes"] = round((eff_step * 1440.0) / (2 ** bisect_steps), 2)

        grid = [jd_from + index * eff_step for index in range(math.ceil(span_days / eff_step))]
        if not grid or grid[-1] < jd_to - 1e-9:
            grid.append(jd_to)
        else:
            grid[-1] = jd_to
        retro_probe_dt = min(eff_step, 0.25)
        prev_long = _scan_positions(env, jd_from - retro_probe_dt, place)
        windows = []
        open_win = None
        last_state = None
        cur_long = None
        for i, jd_t in enumerate(grid):
            ctx, cur_long = ctx_at(jd_t, prev_long)
            state = _ts_evaluate(conds, ctx)
            if last_state is not None and state != last_state:

                lo, hi = grid[i - 1], jd_t
                for _ in range(bisect_steps):
                    mid = (lo + hi) / 2.0
                    mid_prev = _scan_positions(env, mid - retro_probe_dt, place)
                    mctx, _ = ctx_at(mid, mid_prev)
                    if _ts_evaluate(conds, mctx) == last_state:
                        lo = mid
                    else:
                        hi = mid
                boundary = (lo + hi) / 2.0
                b_iso = _jd_to_iso_hhmm(boundary, utils)
                if last_state:
                    if open_win is not None:
                        open_win["end"] = b_iso
                        windows.append(open_win)
                        open_win = None
                else:
                    open_win = {"start": b_iso, "end": None,
                                "motion_at_start": (
                                    "retrograde" if any(
                                        (lambda d: d < 0)(
                                            (cur_long.get(c.get("planet"), 0)
                                             - prev_long.get(c.get("planet"), 0) + 180.0) % 360.0 - 180.0)
                                        for c in conds if c.get("planet") in PLANET_ORDER)
                                    else "direct")}
            if state and open_win is None and (last_state is None or not last_state):
                if last_state is None:

                    open_win = {"start": q["from"], "end": None,
                                "open_start": True, "motion_at_start": "unknown"}
            last_state = state
            prev_long = cur_long
        if open_win is not None:
            open_win["end"] = q["to"]
            if last_state:
                open_win["open_end"] = True
            windows.append(open_win)
        _iana_tz = env.get("_iana_timezone")
        for w in windows:
            s_jd = _iso_to_jd(w["start"], utils)
            e_jd = _iso_to_jd(w["end"], utils)
            w["days"] = (round(e_jd - s_jd, 2)
                         if s_jd is not None and e_jd is not None else None)
            _annotate_window_timezone(w, place.timezone, _iana_tz)
        q["windows"] = windows
        q["window_count"] = len(windows)
        q["true_days"] = round(sum(w.get("days") or 0.0 for w in windows), 1)
        q["time_frame"] = _build_time_frame_descriptor(place.timezone, _iana_tz)
        queries.append(q)

    out = {
        "queries": queries,
        "step_days": step_days,
        "adaptive_stepping": True,
        "time_frame": _build_time_frame_descriptor(place.timezone, env.get("_iana_timezone")),
        "range_days": round(span_days, 1),
        "range_clipped_to_maximum": clipped,
        "conventions": {
            "scan": ("One chart per step in the fixed birth-offset frame, including the end of the scan. Boundary "
                     "instants refined by 7-step bisection (~11-minute precision, "
                     "reported to the minute)."),
            "houses": ("Whole-sign houses from the natal Lagna (or the natal Moon "
                       "with 'from Moon') — identical convention to the rest of "
                       "this document."),
            "conjunction": ("Sign-based: the transit planet is 'conjunct' a natal "
                            "planet when both occupy the same sign (classical "
                            "gochara practice; no Western orbs)."),
            "aspects": ("Vedic graha drishti, sign-based: every graha the 7th; "
                        "Mars additionally 4th & 8th; Jupiter 5th & 9th; Saturn "
                        "3rd & 10th; nodes 7th only (BPHS gives them no special "
                        "aspect — schools granting nodes 5/7/9 are NOT silently "
                        "followed)."),
            "combustion": ("BPHS orbs vs the TRANSIT Sun: Moon 12°, Mars 17°, "
                           "Mercury 14° (12° retro), Jupiter 11°, Venus 10° "
                           "(8° retro), Saturn 15° — same table as "
                           "planet_flags.combustion_detail."),
            "retrograde": ("Detected from day-over-day longitude regression "
                           "(normalized arc) — identical verdict to "
                           "drik.planets_in_retrograde at scan resolution."),
            "double_transit": ("'on a house' = occupying it OR aspecting it with "
                               "Vedic drishti; the double-transit condition holds "
                               "when BOTH Jupiter and Saturn are 'on' the same "
                               "house (K.N. Rao school timing principle)."),
            "moon_in_nakshatra": "27 nakshatras (Abhijit not used here).",
        },
        "__note__": ("the engine's first CONDITION->WINDOW search. The "
                     "transits section answers 'where is everything on date D'; "
                     "this answers 'between which dates does condition C hold'. "
                     "Windows can be multiple for one spec when a planet "
                     "retrogrades back in and out of the condition. open_start/"
                     "open_end flag windows truncated by the scan range. The "
                     "Sun's natal longitude is %.3f (context only)."
                     % (sun_lon_natal_note or 0.0)),
    }
    return out


def build_asta_udaya(env, h, jd, place, jd_now=None, window_start=None,
                     window_end=None, step_days=1.0):
    """per-graha combustion (asta) windows and emergence (udaya)
 instants across a date range.

 Model (Indian panchanga convention, disclosed): a graha is ASTA (set /
 combust) while its elongation from the Sun is inside the BPHS combustion
 orb; UDAYA (rise / emergence) is the exit crossing. True heliacal
 visibility needs arcus-visionis geometry (latitude, altitude, ecliptic
 angle) which the panchanga tradition replaces by these fixed orbs — we
 follow the panchanga model and say so. The exact Sun-graha conjunction
 (elongation crossing 0°) inside each window is reported too.
 """
    utils = env["utils"]
    if window_start is None or window_end is None:
        return None
    ws, we = str(window_start).strip(), str(window_end).strip()
    if len(ws) == 10:
        ws += " 00:00"
    if len(we) == 10:
        we += " 23:59"
    jd_from, jd_to = _iso_to_jd(ws, utils), _iso_to_jd(we, utils)
    if jd_from is None or jd_to is None or jd_to <= jd_from:
        return {"__error__": "bad --asta-udaya window %r..%r" % (ws, we)}

    def elong(jd_t):
        trans = _scan_positions(env, jd_t, place)
        sun = trans.get("Sun")
        res = {}
        for p in PLANET_ORDER:
            if p in ("Sun", "Rahu", "Ketu"):
                continue
            lon = trans.get(p)
            if lon is None:
                continue
            d = (lon - sun) % 360.0
            d = d - 360.0 if d > 180.0 else d     
            res[p] = d
        return res

    def orb_of(p, retro):
        base = COMBUSTION_ORBS_BPHS.get(p)
        if base is None:
            return None
        return COMBUSTION_ORBS_BPHS_RETRO.get(p, base) if retro else base

    def retro_set(jd_t):
        a = _scan_positions(env, jd_t - 1.0, place)
        b = _scan_positions(env, jd_t, place)
        out = set()
        for p in PLANET_ORDER:
            if a.get(p) is None or b.get(p) is None:
                continue
            if ((b[p] - a[p] + 180.0) % 360.0 - 180.0) < 0:
                out.add(p)
        return out

    n_days = int(jd_to - jd_from) + 1
    prev_elong = elong(jd_from)
    by_planet = {}
    exacts = {}          
    open_w = {}
    for i in range(1, n_days + 1):
        jd_t = jd_from + i
        cur_elong = elong(jd_t)
        cur_retro = retro_set(jd_t)
        for p in COMBUSTION_ORBS_BPHS:
            if p not in cur_elong or p not in prev_elong:
                continue
            orb = orb_of(p, p in cur_retro)
            if orb is None:
                continue
            was = abs(prev_elong[p]) < orb
            now = abs(cur_elong[p]) < orb
            if was != now:

                lo, hi = jd_t - 1.0, jd_t
                for _ in range(7):
                    mid = (lo + hi) / 2.0
                    m_el = elong(mid)
                    m_orb = orb_of(p, p in cur_retro)
                    if (abs(m_el[p]) < m_orb) == was:
                        lo = mid
                    else:
                        hi = mid
                b_iso = _jd_to_iso_hhmm((lo + hi) / 2.0, utils)
                if now:   
                    open_w[p] = {"asta_start": b_iso, "udaya": None,
                                 "retrograde_during": p in cur_retro}
                else:     
                    if p in open_w:
                        open_w[p]["udaya"] = b_iso
                        open_w[p]["asta_end"] = b_iso
                        by_planet.setdefault(p, []).append(open_w.pop(p))
                    else:
                        by_planet.setdefault(p, []).append(
                            {"udaya": b_iso, "asta_start": None,
                             "note": "already combust at scan start"})

        for p in COMBUSTION_ORBS_BPHS:
            if p not in cur_elong or p not in prev_elong:
                continue
            if (prev_elong[p] < 0) != (cur_elong[p] < 0):
                lo, hi = jd_t - 1.0, jd_t
                for _ in range(7):
                    mid = (lo + hi) / 2.0
                    m_el = elong(mid)
                    if (m_el[p] < 0) == (prev_elong[p] < 0):
                        lo = mid
                    else:
                        hi = mid
                exacts.setdefault(p, []).append(
                    _jd_to_iso_hhmm((lo + hi) / 2.0, utils))
        prev_elong = cur_elong
    for p, w in open_w.items():
        w["asta_end"] = None
        w["udaya"] = None
        w["open_end"] = True
        by_planet.setdefault(p, []).append(w)

    for p, ex_list in exacts.items():
        wins = by_planet.get(p, [])
        for ex in ex_list:
            ex_jd = _iso_to_jd(ex, utils)
            for w in wins:
                if w.get("exact_conjunction_with_sun") is not None:
                    continue
                a = _iso_to_jd(w.get("asta_start") or "", utils)
                b = _iso_to_jd(w.get("asta_end") or w.get("udaya") or "", utils)
                if a is not None and b is not None and a <= ex_jd <= b:
                    w["exact_conjunction_with_sun"] = ex
                    break

    currently = None
    if jd_now is not None:
        el = elong(jd_now)
        rt = retro_set(jd_now)
        currently = {p: (abs(el[p]) < orb_of(p, p in rt))
                     for p in COMBUSTION_ORBS_BPHS if p in el}

    for p in list(by_planet):
        for w in by_planet[p]:
            a, u = _iso_to_jd(w.get("asta_start") or "", utils), \
                   _iso_to_jd(w.get("udaya") or w.get("asta_end") or "", utils)
            if a is not None and u is not None:
                w["asta_days"] = round(u - a, 1)
    return {
        "window": {"from": ws, "to": we},
        "currently_combust_at_now": currently,
        "by_planet": by_planet,
        "conventions": {
            "asta": ("|elongation| < BPHS orb (Moon 12°, Mars 17°, Mercury 14°/12° "
                     "retro, Jupiter 11°, Venus 10°/8° retro, Saturn 15°) — the "
                     "panchanga combustion model, same orbs as "
                     "planet_flags.combustion_detail."),
            "udaya": ("the exit crossing of the orb — the classical panchanga "
                      "'rise' of the graha. True heliacal first-visibility "
                      "(arcus visionis) is a different, latitude-dependent "
                      "model and is NOT claimed here."),
            "nodes": "Rahu/Ketu are never combust (no Solar proximity concept).",
        },
        "__note__": ("asta/udaya WINDOW scanner — the birth-time "
                     "planet_flags.combustion_detail answers 'is X combust at "
                     "birth'; this section answers 'WHEN does Venus set and "
                     "rise again' across a range. Daily scan + bisection, ~"
                     "minute precision."),
    }


TROPICAL_YEAR_DAYS = 365.242190  

def build_progressions(env, h, jd, place, planet_positions, jd_now=None):
    """secondary progressions, day-for-a-year, on the SIDEREAL zodiac.

 LABELLED FRAME (like KP): the technique is of Western origin; the engine
 runs it on the same Lahiri sidereal zodiac as everything else and the
 reading must NAME it 'progressions (labelled)' rather than presenting it
 as Parashari. Convention: jd_prog = jd_birth + age_in_tropical_years —
 one day of real time per year of life, evaluated at the birth place.
 """
    utils = env["utils"]
    if jd_now is None:
        return {"__note__": "requires --now (progressions are age-anchored)"}
    age_years = (float(jd_now) - float(jd)) / TROPICAL_YEAR_DAYS
    if age_years < 0:
        return {"__error__": "--now precedes the birth date"}
    jd_prog = float(jd) + age_years          
    prog_long = _scan_positions(env, jd_prog, place)
    natal_long = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(natal_long[LAGNA])
    prog_asc_sign = _sign_of_long(prog_long[LAGNA])

    progressed = []
    for p in PLANET_ORDER:
        lon = prog_long.get(p)
        nat = natal_long.get(p)
        if lon is None:
            continue
        s = _sign_of_long(lon)
        nak, pada, _f = _nakshatra_of_long(lon)


        swept_past_natal = None
        if nat is not None:
            swept = (lon - nat) % 360.0
            max_sweep = age_years * 13.2 * 1.5   
            swept_past_natal = bool(0.0 < swept <= max_sweep)
        progressed.append({
            "planet": p,
            "progressed_longitude": round(lon, 4),
            "progressed_sign": RAASI_NAMES[s],
            "progressed_degree": round(_deg_in_sign(lon), 4),
            "progressed_nakshatra": nak, "progressed_nakshatra_pada": pada,
            "progressed_nakshatra_lord": _nak_lord_of_long(lon),
            "house_from_natal_lagna": _house_number(asc_sign, s),
            "house_from_progressed_lagna": _house_number(prog_asc_sign, s),
            "natal_sign": RAASI_NAMES[_sign_of_long(nat)] if nat is not None else None,
            "changed_sign_since_birth": (
                _sign_of_long(lon) != _sign_of_long(nat)) if nat is not None else None,
            "swept_past_natal_place": swept_past_natal,
            "natal_longitude": round(nat, 4) if nat is not None else None,
        })


    prog_tithi = None
    next_new = next_full = None
    try:
        sun, moon = prog_long.get("Sun"), prog_long.get("Moon")
        el = (moon - sun) % 360.0
        t_idx = int(el / 12.0)
        paksha = "Shukla" if t_idx < 15 else "Krishna"
        tname = (TITHI_NAMES[t_idx] if t_idx < 14 else
                 ("Purnima" if t_idx == 14 else "Amavasya"))
        prog_tithi = {"elongation_deg": round(el, 3), "tithi_index": t_idx,
                      "tithi": tname, "paksha": paksha}


        def _el_at(jx):
            pl = _scan_positions(env, jx, place)
            return (pl.get("Moon", 0.0) - pl.get("Sun", 0.0)) % 360.0
        lo, hi = jd_prog, jd_prog + 32.0
        target = 0.0 if el < 180.0 else 180.0
        found = None
        step = 1.0
        cur = lo
        while cur < hi:
            nxt = cur + step
            e_cur, e_nxt = _el_at(cur), _el_at(nxt)
            def _crossed(a, b, tgt):
                d1 = (b - a) % 360.0
                x = (tgt - a) % 360.0
                return 0.0 < x <= d1
            tgt2 = (target + 180.0) % 360.0
            if _crossed(e_cur, e_nxt, target) or _crossed(e_cur, e_nxt, tgt2):
                a_, b_ = cur, nxt
                hit = target if _crossed(e_cur, e_nxt, target) else tgt2
                for _ in range(7):
                    mid = (a_ + b_) / 2.0
                    e_m = _el_at(mid)
                    if _crossed(e_cur, e_m, hit):
                        a_ = mid
                    else:
                        b_ = mid
                found = (a_ + b_) / 2.0
                found_kind = "progressed_new_moon" if abs(hit) < 1e-9 else "progressed_full_moon"
                break
            cur = nxt
        if found is not None:

            info = {"kind": found_kind,
                    "at_progressed_age_years": round(found - float(jd), 3),
                    "date_real_time": _jd_to_iso_hhmm(
                        float(jd) + (found - float(jd)) * TROPICAL_YEAR_DAYS, utils),
                    "__note__": ("progressed lunation instants are PROGRESSED-time "
                                 "events; date_real_time maps the progressed age back "
                                 "to the real-time calendar date (age x tropical-year).")}
            if found_kind == "progressed_new_moon":
                next_new = info
            else:
                next_full = info
    except Exception as e:
        prog_tithi = {"__error__": str(e)}


    solar_ingress = None
    try:
        lo, hi = jd_prog, jd_prog + 1.0
        def _sun(jx):
            return _scan_positions(env, jx, place).get("Sun", 0.0)
        s_lo, s_hi = _sun(lo), _sun(hi)
        if int(s_lo // 30.0) != int(s_hi // 30.0):
            a_, b_ = lo, hi
            for _ in range(7):
                mid = (a_ + b_) / 2.0
                if int(_sun(mid) // 30.0) == int(s_lo // 30.0):
                    a_ = mid
                else:
                    b_ = mid
            jx = (a_ + b_) / 2.0
            solar_ingress = {
                "enters_sign": RAASI_NAMES[int(_sun(jx) // 30.0) % 12],
                "at_progressed_age_years": round(jx - float(jd), 3),
                "date_real_time": _jd_to_iso_hhmm(
                    float(jd) + (jx - float(jd)) * TROPICAL_YEAR_DAYS, utils)}
    except Exception as e:
        solar_ingress = {"__error__": str(e)}

    return {
        "method": ("secondary progressions, day-for-a-year: jd_progressed = "
                   "jd_birth + age_in_tropical_years (%.6f days/year), evaluated "
                   "at the birth place on the Lahiri sidereal zodiac"
                   % TROPICAL_YEAR_DAYS),
        "frame_label": ("LABELLED — Western-origin technique projected onto this "
                        "engine's sidereal zodiac; cite as 'progressions "
                        "(labelled)', exactly like the KP-labelled frames. It is "
                        "NOT Parashari and must not be blended into Parashari "
                        "claims without naming the frame."),
        "age_years": round(age_years, 4),
        "reference_date": _jd_to_iso_hhmm(float(jd_now), utils),
        "progressed_positions": progressed,
        "progressed_lagna": {
            "sign": RAASI_NAMES[prog_asc_sign],
            "house_from_natal_lagna": _house_number(asc_sign, prog_asc_sign),
            "note": "the Ascendant of the progressed chart at the birth place"},
        "progressed_lunation": prog_tithi,
        "next_progressed_lunation": next_new or next_full,
        "next_progressed_solar_ingress": solar_ingress,
        "__note__": ("Secondary progressions are provided as an explicitly "
                     "labelled Western-origin framework. Crossings (progressed body over its natal "
                     "place) stay rare/never for the slow grahas — the meaningful "
                     "progressed movers are the Sun (~1 deg/year), Moon (~13 "
                     "deg/progressed-year) and the progressed lunation cycle."),
    }


AVAKAHADA_VARNA_BY_ELEMENT = {"fire": "Kshatriya", "earth": "Vaishya",
                              "air": "Shudra", "water": "Brahmin"}
AVAKAHADA_ELEMENTS = ["fire", "earth", "air", "water"] * 3   
AVAKAHADA_VASHYA = ["Chatushpada", "Chatushpada", "Manava", "Jalachara",
                    "Vanachara", "Manava", "Manava", "Keeta", "dual",
                    "dual", "Manava", "Jalachara"]
AVAKAHADA_VASHYA_DUAL = {  
    "Sagittarius": ("Manava", "Chatushpada"),
    "Capricorn": ("Chatushpada", "Jalachara"),
}
AVAKAHADA_GANA = (["Deva", "Manushya", "Rakshasa", "Manushya", "Deva", "Rakshasa",
                   "Deva", "Deva", "Rakshasa", "Rakshasa", "Manushya", "Manushya",
                   "Deva", "Rakshasa", "Deva", "Rakshasa", "Deva", "Rakshasa",
                   "Rakshasa", "Manushya", "Manushya", "Deva", "Rakshasa", "Rakshasa",
                   "Manushya", "Manushya", "Deva"])
AVAKAHADA_NADI = (["Adi", "Madhya", "Antya", "Antya", "Madhya", "Adi", "Adi",
                   "Madhya", "Adi", "Antya", "Madhya", "Antya", "Adi", "Madhya",
                   "Antya", "Madhya", "Adi", "Antya", "Adi", "Antya", "Madhya",
                   "Antya", "Adi", "Antya", "Adi", "Madhya", "Antya"])
AVAKAHADA_YONI = [
    ("Ashwa", "Horse", "Male"), ("Gaja", "Elephant", "Male"), ("Aja", "Sheep", "Female"),
    ("Sarpa", "Serpent", "Male"), ("Sarpa", "Serpent", "Female"), ("Shwan", "Dog", "Female"),
    ("Marjara", "Cat", "Female"), ("Aja", "Sheep", "Male"), ("Marjara", "Cat", "Male"),
    ("Mushaka", "Rat", "Male"), ("Mushaka", "Rat", "Female"), ("Gau", "Cow", "Male"),
    ("Mahisha", "Buffalo", "Female"), ("Vyaghra", "Tiger", "Female"), ("Mahisha", "Buffalo", "Male"),
    ("Vyaghra", "Tiger", "Male"), ("Mriga", "Deer", "Female"), ("Mriga", "Deer", "Male"),
    ("Shwan", "Dog", "Male"), ("Vanara", "Monkey", "Male"), ("Nakula", "Mongoose", "Female"),
    ("Vanara", "Monkey", "Female"), ("Simha", "Lion", "Female"), ("Ashwa", "Horse", "Female"),
    ("Simha", "Lion", "Male"), ("Gau", "Cow", "Female"), ("Gaja", "Elephant", "Female"),
]
AVAKAHADA_YONI_ENEMIES = {  
    "Ashwa": "Mahisha", "Mahisha": "Ashwa", "Gaja": "Simha", "Simha": "Gaja",
    "Aja": "Vanara", "Vanara": "Aja", "Sarpa": "Nakula", "Nakula": "Sarpa",
    "Shwan": "Mriga", "Mriga": "Shwan", "Marjara": "Mushaka", "Mushaka": "Marjara",
    "Vyaghra": "Gau", "Gau": "Vyaghra",
}
AVAKAHADA_PAYA = ["Swarna (Gold)", "Rajata (Silver)", "Tamra (Copper)",
                  "Loha (Iron)"]   
AVAKAHADA_NAMA_AKSHARA = [
    ("Chu", "Che", "Cho", "La"), ("Li", "Lu", "Le", "Lo"), ("A", "I", "U", "E"),
    ("O", "Va", "Vi", "Vu"), ("Ve", "Vo", "Ka", "Ki"), ("Ku", "Gha", "Ing", "Chha"),
    ("Ke", "Ko", "Ha", "Hi"), ("Hu", "He", "Ho", "Da"), ("Di", "Du", "De", "Do"),
    ("Ma", "Mi", "Mu", "Me"), ("Mo", "Ta", "Ti", "Tu"), ("Te", "To", "Pa", "Pi"),
    ("Pu", "Sha", "Na", "Tha"), ("Pe", "Po", "Ra", "Ri"), ("Ru", "Re", "Ro", "Ta"),
    ("Ti", "Tu", "Te", "To"), ("Na", "Ni", "Nu", "Ne"), ("No", "Ya", "Yi", "Yu"),
    ("Ye", "Yo", "Bha", "Bhi"), ("Bhu", "Dha", "Pha", "Dha"), ("Bhe", "Bho", "Ja", "Ji"),
    ("Ju", "Je", "Jo", "Gha"), ("Ga", "Gi", "Gu", "Ge"), ("Go", "Sa", "Si", "Su"),
    ("Se", "So", "Da", "Di"), ("Du", "Tha", "Jha", "Da"), ("De", "Do", "Cha", "Chi"),
]


def build_avakahada(env, h, jd, place, planet_positions):
    """the Avakhada chakra — classical birth-details table every
 professional Jyotish software prints (JHD's 'Miscellaneous' page). All
 fields derive from the Moon (and lagna) with standard, unanimous tables;
 every value is wrapper-computed and the tables are disclosed."""
    ppl = _planetary_longitude(planet_positions)
    moon_lon = ppl["Moon"]
    m_sign = _sign_of_long(moon_lon)
    m_deg = _deg_in_sign(moon_lon)
    nak, pada, _f = _nakshatra_of_long(moon_lon)
    nak_idx = NAKSHATRAS.index(nak) if nak in NAKSHATRAS else None
    l_sign = _sign_of_long(ppl[LAGNA])

    varna = AVAKAHADA_VARNA_BY_ELEMENT[AVAKAHADA_ELEMENTS[m_sign]]
    vashya = AVAKAHADA_VASHYA[m_sign]
    if vashya == "dual":
        half = 0 if m_deg < 15.0 else 1
        vashya = "%s (Moon in %s half)" % (
            AVAKAHADA_VASHYA_DUAL[RAASI_NAMES[m_sign]][half],
            "first" if half == 0 else "second")
    yoni = AVAKAHADA_YONI[nak_idx] if nak_idx is not None and nak_idx < 27 else None
    yoni_name = yoni[0] if yoni else None
    out = {
        "rashi": {"sign": RAASI_NAMES[m_sign], "sankrit": RAASI_SANKRIT[m_sign],
                  "lord": SIGN_LORDS[m_sign], "element": AVAKAHADA_ELEMENTS[m_sign],
                  "tatva": {"fire": "Agni", "earth": "Prithvi", "air": "Vayu",
                            "water": "Jala"}[AVAKAHADA_ELEMENTS[m_sign]]},
        "varna": varna,
        "vashya": vashya,
        "nakshatra": {"name": nak, "pada": pada, "lord": _nak_lord_of_long(moon_lon)},
        "yoni": ({"sanskrit": yoni[0], "english": yoni[1], "sex": yoni[2],
                  "enemy_yoni": {"sanskrit": AVAKAHADA_YONI_ENEMIES.get(yoni_name, "")},
                  } if yoni else None),
        "gana": AVAKAHADA_GANA[nak_idx] if nak_idx is not None else None,
        "nadi": AVAKAHADA_NADI[nak_idx] if nak_idx is not None else None,
        "paya": (AVAKAHADA_PAYA[nak_idx % 4] if nak_idx is not None else None),
        "nama_akshara": {
            "syllables_for_padas": (list(AVAKAHADA_NAMA_AKSHARA[nak_idx])
                                    if nak_idx is not None else None),
            "syllable_for_birth_pada": (AVAKAHADA_NAMA_AKSHARA[nak_idx][pada - 1]
                                        if nak_idx is not None else None),
            "note": ("the four nama syllables of the Moon's nakshatra, pada 1..4 — "
                     "used for naming (nama-karana); the birth-pada syllable is "
                     "the classical first-syllable choice for the native's name")},
        "lagna_reference": {"lagna_sign": RAASI_NAMES[l_sign],
                            "lagna_varna": AVAKAHADA_VARNA_BY_ELEMENT[AVAKAHADA_ELEMENTS[l_sign]],
                            "lagna_tatva": AVAKAHADA_ELEMENTS[l_sign]},
        "conventions": {
            "varna": "by Moon-sign element: water=Brahmin, fire=Kshatriya, earth=Vaishya, air=Shudra.",
            "vashya": ("by Moon sign; Sagittarius & Capricorn are dual-half signs "
                       "(Manava/Chatushpada and Chatushpada/Jalachara) — resolved "
                       "by the Moon's half of the sign."),
            "gana": "Deva/Manushya/Rakshasa by Moon nakshatra (standard table).",
            "yoni": ("14 yonis by Moon nakshatra with the 7 classical enemy pairs "
                     "(Horse-Buffalo, Elephant-Lion, Sheep-Monkey, Serpent-Mongoose, "
                     "Dog-Deer, Cat-Rat, Tiger-Cow)."),
            "nadi": "Adi/Madhya/Antya by Moon nakshatra (standard 9-9-9 table).",
            "paya": "Swarna/Rajata/Tamra/Loha repeating by nakshatra index (the common cycle).",
            "nama": "the standard 27x4 syllable table (regional recension variants exist).",
        },
        "__note__": ("wrapper-computed Avakhada chakra from the Moon (and "
                     "lagna) — PyJHora ships no avakahada API (cross-check: no "
                     "avakha* symbol anywhere in the package), so these are "
                     "standard classical tables applied to the same Lahiri "
                     "longitudes the rest of the document uses. Used for "
                     "compatibility cross-checks (varna/vashya/yoni/gana/nadi "
                     "also feed the South-Indian porutham tradition), naming, "
                     "and birth-details completeness."),
    }


    try:
        _Hor21 = env.get("Horoscope")
        _mix = {}
        for _pair_name, _f1, _f2 in (("D1xD9", 1, 9), ("D1xD10", 1, 10)):
            _frame = {}
            for _label, _method in (
                    ("ava_saha_yoga", "get_ava_saha_yoga_for_mixed_chart"),
                    ("special_lagnas", "get_special_lagnas_for_mixed_chart"),
                    ("sphutas", "get_sphutas_for_mixed_chart"),
                    ("chara_karakas", "get_chara_karakas_for_mixed_chart")):
                _fn = getattr(_Hor21, _method, None)
                if _fn is None:
                    continue
                try:
                    with _quiet():
                        _frame[_label] = _fn(h, jd, place, varga_factor_1=_f1,
                                             varga_factor_2=_f2)
                except Exception as _e:
                    _frame[_label] = {"__error__": str(_e)}
            _mix[_pair_name] = _frame
        out["mixed_chart_frames"] = {
            "D1xD9": _mix.get("D1xD9"),
            "D1xD10": _mix.get("D1xD10"),
            "__note__": ("Horoscope.get_*_for_mixed_chart(jd, place, "
                         "varga_factor_1, varga_factor_2) — ava_saha/special lagnas/"
                         "sphutas/chara karakas read on cross-varga frames. D1xD9 = "
                         "the inner (navamsa) nature layer; D1xD10 = the career "
                         "manifestation layer.")}
    except Exception as e:
        out["mixed_chart_frames"] = {"__error__": str(e)}
    return out


REMEDY_GEMSTONES = {
    "Sun":     {"gem": "Ruby (Manikya)", "metal": "Gold", "finger": "Ring finger",
                "day": "Sunday", "weight_guideline": "3-6 carats"},
    "Moon":    {"gem": "Natural Pearl (Moti)", "metal": "Silver", "finger": "Little finger",
                "day": "Monday", "weight_guideline": "5-7 carats"},
    "Mars":    {"gem": "Red Coral (Moonga)", "metal": "Gold/Copper", "finger": "Ring finger",
                "day": "Tuesday", "weight_guideline": "5-8 carats"},
    "Mercury": {"gem": "Emerald (Panna)", "metal": "Gold", "finger": "Little finger",
                "day": "Wednesday", "weight_guideline": "4-6 carats"},
    "Jupiter": {"gem": "Yellow Sapphire (Pukhraj)", "metal": "Gold", "finger": "Index finger",
                "day": "Thursday", "weight_guideline": "5-7 carats"},
    "Venus":   {"gem": "Diamond / White Sapphire", "metal": "Silver/Platinum", "finger": "Middle finger",
                "day": "Friday", "weight_guideline": "0.5-1.5 carats (diamond)"},
    "Saturn":  {"gem": "Blue Sapphire (Neelam)", "metal": "Silver", "finger": "Middle finger",
                "day": "Saturday", "weight_guideline": "4-6 carats"},
    "Rahu":    {"gem": "Hessonite (Gomed)", "metal": "Silver", "finger": "Middle finger",
                "day": "Saturday", "weight_guideline": "5-7 carats"},
    "Ketu":    {"gem": "Cat's Eye (Lehsunia)", "metal": "Silver", "finger": "Middle finger",
                "day": "Tuesday", "weight_guideline": "4-6 carats"},
}
REMEDY_MANTRAS = {
    "Sun":     {"beeja": "Om Hraam Hreem Hraum Sah Suryaya Namah",
                "vedic": "Om Asyaa Varunasya... (Aditya Hridayam / Surya Gayatri: Om Bhaskaraya Vidmahe, Divakaraya Dheemahi, Tanno Suryah Prachodayat)",
                "japa_count": 7000, "weekday": "Sunday"},
    "Moon":    {"beeja": "Om Shraam Shreem Shraum Sah Chandraya Namah",
                "vedic": "Chandra Gayatri: Om Padmaadhyaaya Vidmahe, Himatantraaya Dheemahi, Tanno Chandrah Prachodayat",
                "japa_count": 11000, "weekday": "Monday"},
    "Mars":    {"beeja": "Om Kraam Kreem Kraum Sah Bhaumaya Namah",
                "vedic": "Angaraka Gayatri / Hanuman Chalisa (Subrahmanya worship in the South)",
                "japa_count": 10000, "weekday": "Tuesday"},
    "Mercury": {"beeja": "Om Braam Breem Braum Sah Budhaaya Namah",
                "vedic": "Vishnu Sahasranaama / Budha Gayatri",
                "japa_count": 9000, "weekday": "Wednesday"},
    "Jupiter": {"beeja": "Om Graam Greem Graum Sah Gurave Namah",
                "vedic": "Brihaspati Gayatri / Guru-vaara Vishnu worship",
                "japa_count": 19000, "weekday": "Thursday"},
    "Venus":   {"beeja": "Om Draam Dreem Draum Sah Shukraaya Namah",
                "vedic": "Lakshmi worship / Shukra Gayatri",
                "japa_count": 16000, "weekday": "Friday"},
    "Saturn":  {"beeja": "Om Praam Preem Praum Sah Shanaishcharaaya Namah",
                "vedic": "Shani Gayatri / Hanuman Chalisa on Saturdays",
                "japa_count": 23000, "weekday": "Saturday"},
    "Rahu":    {"beeja": "Om Bhraam Bhreem Bhraum Sah Raahave Namah",
                "vedic": "Durga Saptashati / Durga worship",
                "japa_count": 18000, "weekday": "Saturday"},
    "Ketu":    {"beeja": "Om Straam Streem Straum Sah Ketave Namah",
                "vedic": "Ganesha worship / Ketu Gayatri",
                "japa_count": 17000, "weekday": "Tuesday"},
}
REMEDY_DANA = {
    "Sun": ["wheat", "jaggery", "red cloth", "copper", "ruby (to a worthy brahmana, per shastra)"],
    "Moon": ["rice", "milk", "white cloth", "silver", "pearl"],
    "Mars": ["red lentils (masoor)", "red cloth", "copper", "coral"],
    "Mercury": ["green gram (moong)", "green cloth", "bronze/brass", "emerald"],
    "Jupiter": ["chana dal", "turmeric", "yellow cloth", "gold", "yellow sapphire"],
    "Venus": ["white rice/sugar", "white cloth", "silver", "diamond substitute"],
    "Saturn": ["black sesame", "black cloth", "iron", "mustard oil", "blue sapphire"],
    "Rahu": ["black gram", "blankets (to the needy)", "coal/iron", "hessonite"],
    "Ketu": ["multi-coloured/gray items", "feeding dogs", "cat's eye"],
}
REMEDY_DEITIES = {
    "Sun": "Lord Surya (the Adityas)", "Moon": "Goddess Parvati / Chandra",
    "Mars": "Lord Subrahmanya / Sri Hanuman", "Mercury": "Lord Vishnu / Sri Hayagriva",
    "Jupiter": "Lord Shiva / Sri Dattatreya / Brihaspati", "Venus": "Goddess Lakshmi / Sri Parashurama",
    "Saturn": "Lord Shani / Sri Hanuman (Saturday worship)", "Rahu": "Goddess Durga / Sri Bhairava",
    "Ketu": "Sri Ganesha / Lord Bhairava",
}


def build_remedies(env, h, jd, place, planet_positions, jd_now=None):
    """rule-based remedial measures (upachara) with CONTRAINDICATION
 logic. The professional rule the engine encodes: GEMSTONES strengthen a
 graha — prescribe them ONLY for functionally suitable grahas (lagna lord,
 trine lords, yogakaraka, Moon-lord) that are weak/afflicted; for
 functionally difficult grahas (dusthana lords) prescribe PROPITIATION
 (mantra, dana, deity, vrata) instead — strengthening a dusthana lord with
 a gemstone amplifies the difficulty. Every line carries its evidence path
 so verify_reading.py can check the reading quotes them honestly."""
    ppl = _planetary_longitude(planet_positions)
    asc_sign = _sign_of_long(ppl[LAGNA])

    owned_houses = {p: [] for p in PLANET_ORDER}
    for hno in range(1, 13):
        sign = (asc_sign + hno - 1) % 12
        owned_houses[SIGN_LORDS[sign]].append(hno)
    lagna_lord = SIGN_LORDS[asc_sign]
    moon_sign = _sign_of_long(ppl["Moon"])
    moon_lord = SIGN_LORDS[moon_sign]


    try:
        with _quiet():
            _retro = {str(n) for n in _decode_id_list(env["drik"].planets_in_retrograde(jd, place))}
    except Exception:
        _retro = set()
    try:
        _sun_rem = ppl.get("Sun")
        _comb = {
            _pn for _pn in PLANET_ORDER
            if _evaluate_combustion(_pn, ppl.get(_pn), _sun_rem, _pn in _retro).get("is_combust") is True
        }
    except Exception:
        _comb = set()
    rahu_sign = _sign_of_long(ppl["Rahu"])
    ketu_sign = _sign_of_long(ppl["Ketu"])


    running_md = running_ad = None
    if jd_now is not None:
        try:
            from jhora.horoscope.dhasa.graha import vimsottari
            with _quiet():
                _rr = vimsottari.get_running_dhasa_for_given_date(jd_now, jd, place)
            if isinstance(_rr, (list, tuple)) and len(_rr) >= 2:
                _md, _ad = _rr[0], _rr[1]
                running_md = _vimsottari_name(_md[0][0]) if _md else None
                running_ad = _vimsottari_name(_ad[0][1]) if _ad else None
        except Exception:
            running_md = running_ad = None

    by_planet = {}
    for p in PLANET_ORDER:
        lon = ppl[p]
        sign = _sign_of_long(lon)
        house = _house_number(asc_sign, sign)
        dig = _dignity(p, sign)
        houses_owned = owned_houses.get(p, [])
        reasons = []
        if dig == "Debilitated":
            reasons.append({"reason": "debilitated",
                            "evidence": "core.planets[?].dignity == 'Debilitated'"})
        if p in _comb:
            reasons.append({"reason": "combust",
                            "evidence": "core.planets[?].is_combust == true"})
        if p in _retro:
            reasons.append({"reason": "retrograde (strength nuance: retrograde in "
                                      "own/exalted sign is a strength, in enemy "
                                      "signs an affliction)",
                            "evidence": "core.planets[?].is_retrograde == true"})
        if house in (6, 8, 12) and dig not in ("Exalted", "Own_sign"):
            reasons.append({"reason": "placed in dusthana house %d" % house,
                            "evidence": "core.planets[?].house == %d" % house})
        if sign == rahu_sign or sign == ketu_sign:
            reasons.append({"reason": "conjunct a node (sign conjunction with %s)"
                            % ("Rahu" if sign == rahu_sign else "Ketu"),
                            "evidence": "core.planets[?] sign == core.planets[? Rahu/Ketu] sign"})
        dusthana_only = bool(houses_owned) and all(hn in (6, 8, 12) for hn in houses_owned)
        owns_dusthana = any(hn in (6, 8, 12) for hn in houses_owned)
        trine_lord = any(hn in (1, 5, 9) for hn in houses_owned)
        yogakaraka = any(hn in (1, 4, 7, 10) for hn in houses_owned) and trine_lord


        suitable = (p == lagna_lord or p == moon_lord or trine_lord or yogakaraka)
        if dusthana_only:
            suitable = False
        gem_advice = dict(REMEDY_GEMSTONES[p])
        if suitable:
            gem_advice["suitable"] = True
            gem_advice["why"] = (
                "%s rules house(s) %s (lagna lord / trine / yogakaraka / Moon-lord "
                "class) — strengthening it supports the chart's benefic channels."
                % (p, houses_owned or "none"))
            if reasons:
                gem_advice["why"] += " Flagged for attention: " + "; ".join(
                    r["reason"] for r in reasons) + "."
        else:
            gem_advice = {"suitable": False,
                          "gem": REMEDY_GEMSTONES[p]["gem"],
                          "why": (("%s rules only dusthana house(s) %s — gemstones "
                                   "STRENGTHEN a graha and would amplify the "
                                   "difficulty channel; propitiate instead "
                                   "(mantra/dana below). Classical contraindication."
                                   % (p, houses_owned))
                                  if dusthana_only else
                                  ("%s owns house(s) %s — functionally mixed for this "
                                   "lagna; prefer propitiation (mantra/dana) over "
                                   "gemstone unless a qualified Jyotishi weighs the "
                                   "whole chart." % (p, houses_owned)))}
        by_planet[p] = {
            "natal_state": {"sign": RAASI_NAMES[sign], "house": house,
                            "dignity": dig, "houses_owned": houses_owned,
                            "is_retrograde": p in _retro, "is_combust": p in _comb},
            "needs_attention": reasons,
            "functional_class": {
                "lagna_lord": p == lagna_lord, "moon_sign_lord": p == moon_lord,
                "trine_lord": trine_lord, "yogakaraka": yogakaraka,
                "dusthana_lord": owns_dusthana, "dusthana_lord_only": dusthana_only},
            "prescriptions": {
                "gemstone": gem_advice,
                "mantra": dict(REMEDY_MANTRAS[p]),
                "dana": REMEDY_DANA[p],
                "deity": REMEDY_DEITIES[p],
                "vrata": ("fast or simplify meals on %s (the graha's weekday), "
                          "108 repetitions of the beeja mantra for 40 days"
                          % REMEDY_MANTRAS[p]["weekday"]),
            },
        }

    return {
        "lagna_lord": lagna_lord,
        "moon_sign_lord": moon_lord,
        "running_dasha_lords": {"mahadasha": running_md, "antardasha": running_ad,
                                "note": ("propitiate the running MD/AD lords while "
                                         "their periods run — classical upachara "
                                         "timing; from vimsottari.get_running_"
                                         "dhasa_for_given_date at --now")},
        "by_planet": by_planet,
        "general_measures": [
            {"measure": "strengthen the lagna lord (%s)" % lagna_lord,
             "how": "mantra/dana per by_planet.%s.prescriptions; gemstone only if "
                    "by_planet.%s.prescriptions.gemstone.suitable is true" % (lagna_lord, lagna_lord)},
            {"measure": "worship of the family deity (kula-devata) and Guru",
             "how": "the classical first remedy in every tradition; universal"},
            {"measure": "charity on the graha's weekday",
             "how": "dana items per by_planet.<graha>.prescriptions.dana"},
        ],
        "conventions": {
            "gemstone_rule": ("gemstones STRENGTHEN; prescribe only for lagna lord / "
                              "trine lords / yogakaraka / Moon-lord (and never to "
                              "strengthen a dusthana-only lord) — the professional "
                              "contraindication this engine encodes"),
            "counts": "japa counts are the classical standard (Surya 7000 ... Shani 23000)",
            "co_lords": "Parashari lordship (Scorpio=Mars, Aquarius=Saturn) — Jaimini co-lords live in house_vars.dual_sign_rulers",
        },
        "__note__": ("Deterministic, rule-based traditional remedy table. Gem, mantra, "
                     "donation and deity sets are supplied by this wrapper because PyJHora "
                     "does not provide remedy constants. Confirm every needs_attention "
                     "citation before discussing a remedy. These are optional traditional "
                     "practices, never substitutes for qualified professional care or the "
                     "native's own effort and free will."),
    }


def _annotate_vimsottari_sandhi(env, h, jd, place, planet_positions, summary,
                                sandhi_percent=10.0, jd_now=None, entry_charts=4,
                                year_days=None):
    """annotate the decoded vimsottari timeline with
 * end dates (start + duration x dasha-year length)
 * chidra flags (the LAST antardasha inside every mahadasha — the
 'rupture' period before a MD handover)
 * sandhi zones (the final sandhi_percent of every MD and AD — the
 handover overlap where results of both periods mix; 10% is the
 common software default, configurable via --sandhi-percent)
 * pravesha (entry) charts — the transit snapshot AT the next dasha
 boundaries (where the grahas sit when a new MD/AD begins)."""
    utils = env["utils"]
    if not summary:
        return None
    if year_days is None:
        try:
            year_days = float(env["drik"].dhasa_year_duration(jd=jd, place=place))
        except Exception:
            year_days = 365.256363
    pct = max(1.0, min(50.0, float(sandhi_percent or 10.0))) / 100.0

    rows = []
    for r in summary:
        s_jd = _iso_to_jd(r.get("start") or "", utils)
        dur = float(r.get("duration_years") or 0.0)
        if s_jd is None or dur <= 0:
            rows.append(dict(r, end=None, chidra=False, sandhi_zone_start=None))
            continue
        e_jd = _iso_to_jd(r.get("end") or "", utils) or s_jd + dur * year_days
        tail = e_jd - (e_jd - s_jd) * pct
        rows.append(dict(r, _s_jd=s_jd, _e_jd=e_jd,
                         end=_jd_to_iso_hhmm(e_jd, utils),
                         sandhi_zone_start=_jd_to_iso_hhmm(tail, utils)))

    md_bounds = {}
    for i, r in enumerate(rows):
        md_bounds.setdefault(r.get("mahadasha"), []).append(i)
    for md, idxs in md_bounds.items():
        rows[idxs[-1]]["chidra"] = True
        for i in idxs[:-1]:
            rows[i]["chidra"] = False

    if jd_now is not None:
        for r in rows:
            s, e = r.get("_s_jd"), r.get("_e_jd")
            r["is_running"] = bool(s is not None and e is not None and s <= jd_now < e)
            tz = r.get("sandhi_zone_start")
            r["in_sandhi_zone"] = bool(
                tz and r["is_running"] and _iso_to_jd(tz, utils) <= jd_now)
    for r in rows:
        r.pop("_s_jd", None)
        r.pop("_e_jd", None)


    entries = []
    if entry_charts and jd_now is not None:
        natal_long = _planetary_longitude(planet_positions)
        natal_asc = _sign_of_long(natal_long[LAGNA])
        cands = []
        for r in rows:
            e = None
            s_jd = _iso_to_jd(r.get("start") or "", utils)
            if s_jd is not None and s_jd > jd_now:
                e = s_jd
            if e is not None:
                cands.append((e, r))
        cands.sort(key=lambda x: x[0])
        for e_jd, r in cands[:int(entry_charts)]:
            try:
                trans = _scan_positions(env, e_jd, place)
                tasc = _sign_of_long(trans[LAGNA])
                pos = {}
                for p in PLANET_ORDER:
                    lon = trans.get(p)
                    if lon is None:
                        continue
                    pos[p] = {"sign": RAASI_NAMES[_sign_of_long(lon)],
                              "degree": round(_deg_in_sign(lon), 2),
                              "house_from_natal_lagna":
                                  _house_number(natal_asc, _sign_of_long(lon))}
                entries.append({
                    "begins": _jd_to_iso_hhmm(e_jd, utils),
                    "period": "%s > %s" % (r.get("mahadasha"), r.get("antardasha")),
                    "entry_chart": {"planets": pos,
                                    "entry_lagna_sign": RAASI_NAMES[tasc],
                                    "entry_lagna_house_from_natal_lagna":
                                        _house_number(natal_asc, tasc)},
                })
            except Exception as ex:
                entries.append({"begins": _jd_to_iso_hhmm(e_jd, utils),
                                "period": "%s > %s" % (r.get("mahadasha"), r.get("antardasha")),
                                "__error__": str(ex)})

    out = {
        "timeline_annotated": rows,
        "sandhi_percent": pct * 100.0,
        "dasha_year_days": round(year_days, 6),
        "conventions": {
            "sandhi": ("the final %.0f%% of every MD and AD period — the handover "
                       "zone where the outgoing period's results fade and the "
                       "incoming one's begin (configurable --sandhi-percent; 10%% "
                       "is the common convention)" % (pct * 100.0)),
            "chidra": ("the LAST antardasha inside each mahadasha (chidra = "
                       "'gap/rupture') — classically a period of closure, "
                       "endings and turbulence before the next MD's agenda "
                       "begins"),
            "pravesha": ("the chart of the INSTANT a dasha begins (dasha-pravesha) "
                         "— transiting grahas mapped onto natal houses; read it "
                         "as the 'weather at the handover'"),
        },
        "dasha_entry_charts": entries,
        "__note__": ("Sandhi, chidra and entry-chart annotations accompany "
                     "the period timeline. The timeline rows "
                     "and their dates come from the SAME vimsottari call as "
                     "dasha.vimsottari_timeline; durations converted with the "
                     "engine's own dasha-year length (dasha_year_days above)."),
    }
    return out


def build_charts_extras(env, h, jd, place, planet_positions):
    """Compute additional chart-layer factors through headless library calls.
    Include finer divisional charts, D24, all-element D2, solar sub-planets,
    dedicated arudha longitudes, benefic/malefic classifications, amsa rulers, and
    chart-element reference positions with per-section error guards."""
    charts = env["charts"]
    drik = env["drik"]
    out = {}
    def s(fn, *a, **k):
        try:
            with _quiet():
                return fn(*a, **k)
        except Exception as e:
            return {"__error__": str(e)}
    dob = drik.Date(h.Date.year, h.Date.month, h.Date.day)
    tob = _tob(h)
    try:
        _r = s(charts.kalamsa_chart, planet_positions)
        out["kalamsa_d60"] = _decode_sign_deg_rows(_r, {}) if _r and "__error__" not in _r else _r
    except Exception as e:
        out["kalamsa_d60"] = {"__error__": str(e)}
    try:
        _r = s(charts.siddhamsa_chart, planet_positions)
        out["siddhamsa_d24"] = _decode_sign_deg_rows(_r, {}) if _r and "__error__" not in _r else _r
    except Exception as e:
        out["siddhamsa_d24"] = {"__error__": str(e)}
    try:
        _r = s(charts.hora_chart, planet_positions, 1)
        out["hora_d2_parasara_pvr"] = _decode_sign_deg_rows(_r, {}) if _r and "__error__" not in _r else _r
    except Exception as e:
        out["hora_d2_parasara_pvr"] = {"__error__": str(e)}
    try:


        out["hora_d2_all_elements"] = {
            "__note__": ("charts.hora_chart_all_chart_elements is unavailable in this "
                         "build (forwards exclude_non_planets= to a function that "
                         "dropped the kwarg). Use hora_d2_parasara_pvr + "
                         "chart_element_rasi_positions instead.")}
    except Exception as e:
        out["hora_d2_all_elements"] = {"__error__": str(e)}
    try:


        if not hasattr(charts, "dob"):
            _apply_compat_patch(charts, "dob", dob,
                                reason="solar_upagraha_longitudes references a bare "
                                       "global 'dob' (NameError); bound to this chart's DOB")
        if not hasattr(charts, "tob"):
            _apply_compat_patch(charts, "tob", tob,
                                reason="solar_upagraha_longitudes references a bare "
                                       "global 'tob' (NameError); bound to this chart's TOB")
        if not hasattr(charts, "place"):
            _apply_compat_patch(charts, "place", place,
                                reason="solar_upagraha_longitudes references a bare "
                                       "global 'place' (NameError); bound to this chart's Place")


        _r = s(charts.solar_upagraha_longitudes, planet_positions, "dhuma")
        _names = {"Dm": "Dhooma", "Vp": "Vyatipaata", "Pv": "Paridhi",
                  "Ic": "Chapa (Indrachaapa)", "Uk": "Upaketu"}
        if isinstance(_r, (list, tuple)) and _r and not isinstance(_r, dict) \
                and "__error__" not in str(_r[0])[:12]:
            _ups = {_names.get(row[0], row[0]): row[1] for row in _r if isinstance(row, (list, tuple)) and len(row) >= 2}
        else:
            _ups = _r
        out["solar_upagrahas"] = _ups
    except Exception as e:
        out["solar_upagrahas"] = {"__error__": str(e)}
    try:
        _r = s(charts.arudha_lagna_longitudes, dob, tob, place)
        out["arudha_lagna_longitudes"] = _r
    except Exception as e:
        out["arudha_lagna_longitudes"] = {"__error__": str(e)}
    try:
        out["malefics_d1"] = s(charts.malefics, jd, place)
        out["benefics_d1_note"] = "charts.benefics(jd, place) is already wired into other sections"
    except Exception as e:
        out["malefics_d1"] = {"__error__": str(e)}
    try:
        _r = s(charts.amsa_rulers, planet_positions, 9)
        out["amsa_rulers_d9"] = _r
    except Exception as e:
        out["amsa_rulers_d9"] = {"__error__": str(e)}
    try:
        out["chart_element_rasi_positions"] = s(charts.chart_element_rasi_positions, jd, place)
    except Exception as e:
        out["chart_element_rasi_positions"] = {"__error__": str(e)}
    try:
        out["amsa_resources"] = s(charts.get_amsa_resources)
    except Exception as e:
        out["amsa_resources"] = {"__error__": str(e)}
    out["__note__"] = (
        "Additional headless charts.* computational functions. "
        "kalamsa D60 and siddhamsa D24 complete the varga ladder beyond D30; "
        "solar_upagrahas are the five solar sub-planets (Dhooma etc.) used for "
        "mischief-timing readings; malefics is jhora's per-chart classification "
        "(functional malefics for THIS lagna — cross-check remedies.needs_attention).")
    return out


def build_hijri_section(env, h, jd, place):
    """the Islamic-calendar layer — Umm al-Qura lunar date + Islamic
 prayer times for the birth day. Unlocked by the wrapper's pyIslam.praytimes
 shim + the `hijridate` package. Festivals that depend on this live in the
 vratha section; this section is the raw calendar + daily-worship layer."""
    out = {}
    hijri = _ensure_hijri()
    if hijri is None:
        out["__error__"] = ("jhora.panchanga.hijri unimportable — the pyIslam "
                            "compat shim or the 'hijridate' package is unavailable")
        return out
    try:
        _ld = hijri.islamic_lunar_date(jd, place)
        _months = ["Muharram", "Safar", "Rabi al-Awwal", "Rabi al-Thani", "Jumada al-Awwal",
                   "Jumada al-Thani", "Rajab", "Shaban", "Ramadan", "Shawwal",
                   "Dhu al-Qidah", "Dhu al-Hijjah"]
        _y, _m, _d = (int(_ld[0]), int(_ld[1]), int(_ld[2])) if isinstance(
            _ld, (list, tuple)) and len(_ld) >= 3 else (None, None, None)
        out["islamic_lunar_date"] = {
            "year": _y, "month_number": _m,
            "month_name": _months[_m - 1] if _m and 1 <= _m <= 12 else None,
            "day": _d,
            "table": "Umm al-Qura civil table (hijridate package)"}
    except Exception as e:
        out["islamic_lunar_date"] = {"__error__": str(e)}
    try:
        _pt = hijri.islamic_prayer_times(jd, place)
        out["islamic_prayer_times_birth_day"] = {
            "fajr": round(_pt[0], 4), "sunrise": round(_pt[1], 4),
            "dhuhr": round(_pt[2], 4), "asr": round(_pt[3], 4),
            "maghrib": round(_pt[4], 4), "isha": round(_pt[5], 4),
            "method": "ISNA 15deg/15deg (hijri default; angles per method selectable "
                      "via jhora's ISLAMIC_PRAYER_OPTIONS)",
            "hours_are_local": True}
    except Exception as e:
        out["islamic_prayer_times_birth_day"] = {"__error__": str(e)}
    out["__note__"] = (
        "hijri support — jhora.panchanga.hijri imports via the wrapper's "
        "pyIslam.praytimes interface shim (real pyIslam absent in this environment) "
        "+ the 'hijridate' Umm al-Qura table package. Prayer times are computed by the "
        "shim from Swiss-Ephemeris rise/set/transit + classical hour-angle formulas; "
        "they are labelled shim-sourced and are NOT the Drik panchanga values.")
    return out


def _resolve_place_offline(name):
    """offline-first place resolution against jhora's SQLite world atlas
 (geonames_places_5k.db, 68,520 cities — the wrapper downloads it into
 jhora/data/ at install time). Resolution order: exact name -> base name before
 the first comma -> give up (caller falls back to the geocoder). NEVER uses
 jhora's built-in Google/IP fallbacks (the Google one returned a wrong-country
 location in testing — e.g. a China coordinate for 'Porbandar, India')."""
    import sqlite3 as _sq
    out = None
    try:
        import jhora as _j
        _db = os.path.join(_j.__path__[0], "data", "geonames_places_5k.db")
        if not os.path.exists(_db):
            return None
        conn = _sq.connect(_db)
        try:
            base = (name or "").split(",")[0].strip()
            for _n, _exact in ((name, True), (base, True), (base, False)):
                if not _n:
                    continue
                if _exact:
                    rows = conn.execute(
                        "SELECT place_name, state, country, latitude, longitude, "
                        "timezone_hours FROM places WHERE place_name = ? COLLATE NOCASE "
                        "LIMIT 6", (_n,)).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT place_name, state, country, latitude, longitude, "
                        "timezone_hours FROM places WHERE place_name LIKE ? "
                        "COLLATE NOCASE LIMIT 6", ("%" + _n + "%",)).fetchall()
                if rows:
                    out = {
                        "matched_name": rows[0][0],
                        "state": rows[0][1], "country": rows[0][2],
                        "lat": float(rows[0][3]), "lon": float(rows[0][4]),
                        "tz": float(rows[0][5]),
                        "candidates": [
                            {"name": r[0], "state": r[1], "country": r[2],
                             "lat": float(r[3]), "lon": float(r[4]), "tz": float(r[5])}
                            for r in rows],
                        "source": "jhora offline SQLite atlas (geonames_places_5k.db)",
                    }
                    return out
        finally:
            conn.close()
    except Exception:
        return None
    return out


SECTIONS = {
    "core":        (lambda h, jd, place, pp, env: build_core(env, h, jd, place, pp), True),
    "panchanga":   (lambda h, jd, place, pp, env: build_panchanga(env, h, jd, place), True),
    "planet_flags":(lambda h, jd, place, pp, env: build_planet_flags(env, h, jd, place, pp), True),
    "house_vars":  (lambda h, jd, place, pp, env: build_house_variables(env, h, jd, place, pp), True),
    "doshas":      (lambda h, jd, place, pp, env: build_doshas(env, h, jd, place, pp), True),
    "karakas":     (lambda h, jd, place, pp, env: build_karakas(env, h, jd, place, pp), True),
    "vargas":      (lambda h, jd, place, pp, env: build_vargas(env, h, jd, place, pp, [2, 3, 7, 9, 10, 12]), True),
    "special":     (lambda h, jd, place, pp, env: build_special(env, h, jd, place), True),
    "dasha":       (lambda h, jd, place, pp, env: build_dhasa(env, h, jd, place, pp, None), True),
    "applicability": (lambda h, jd, place, pp, env: build_applicability(env, h, jd, place), True),
    "narayana":    (lambda h, jd, place, pp, env: build_narayana(env, h, jd, place, pp, None), False),
    "rasi_dasha":  (lambda h, jd, place, pp, env: build_rasi_dasha_interpretation(env, h, jd, place, pp), False),
    "sphutas":     (lambda h, jd, place, pp, env: build_sphutas(env, h, jd, place), False),
    "sahams":      (lambda h, jd, place, pp, env: build_sahams(env, h, jd, place, pp), False),
    "arudhas":     (lambda h, jd, place, pp, env: build_arudhas_and_specials(env, h, jd, place, pp), False),
    "strengths":   (lambda h, jd, place, pp, env: build_strengths(env, h, jd, place, pp), False),
    "ashtakavarga":(lambda h, jd, place, pp, env: build_ashtakavarga(env, h, jd, place, pp), False),


    "yogas":       (lambda h, jd, place, pp, env: build_yogas(env, h, jd, place, pp), True),
    "yogas_all":   (lambda h, jd, place, pp, env: build_yogas_all(env, h, jd, place, pp), False),
    "raja_yogas":  (lambda h, jd, place, pp, env: build_raja_yogas(env, h, jd, place, pp), False),
    "tajaka":      (lambda h, jd, place, pp, env: build_tajaka(env, h, jd, place), False),
    "vargas_all":  (lambda h, jd, place, pp, env: build_vargas(env, h, jd, place, pp, _VARGAS_ALL, label_varga_factors=True), False),
    "all_dashas":  (lambda h, jd, place, pp, env: build_all_dashas(env, h, jd, place, pp), False),
    "dasha_decoded": (lambda h, jd, place, pp, env: build_dasha_decoded(env, h, jd, place, pp), False),
    "running_dashas": (lambda h, jd, place, pp, env: build_running_dashas(env, h, jd, place, None), False),
    "muhurta":     (lambda h, jd, place, pp, env: build_muhurta(env, h, jd, place), False),
    "vratha":      (lambda h, jd, place, pp, env: build_vratha(env, h, jd, place), False),
    "eclipses":    (lambda h, jd, place, pp, env: build_eclipse_deep(env, h, jd, place), False),
    "house_systems": (lambda h, jd, place, pp, env: build_house_systems(env, h, jd, place, pp), False),
    "strength_full": (lambda h, jd, place, pp, env: build_strength_full(env, h, jd, place, pp), False),
    "ashtakavarga_deep": (lambda h, jd, place, pp, env: build_ashtakavarga_deep(env, h, jd, place, pp), False),
    "tajaka_deep": (lambda h, jd, place, pp, env: build_tajaka_deep(env, h, jd, place, pp, None), False),
    "varga_transits": (lambda h, jd, place, pp, env: {"__note__": "requires --transit YYYY-MM-DD"}, False),
    "prediction":  (lambda h, jd, place, pp, env: build_prediction(env, h, jd, place, pp), False),
    "chakras":     (lambda h, jd, place, pp, env: build_chakras(env, h, jd, place, pp), True),
    "aayu":        (lambda h, jd, place, pp, env: build_aayu(env, h, jd, place, pp), False),
    "alt_engines": (lambda h, jd, place, pp, env: build_alt_engines(env, h, jd, place, pp), False),
    "experiments": (lambda h, jd, place, pp, env: {"__note__": "requires --experiments flag"}, False),
    "prashna":     (lambda h, jd, place, pp, env: build_prashna(env, h, jd, place, pp), False),


    "avakahada":   (lambda h, jd, place, pp, env: build_avakahada(env, h, jd, place, pp), True),
    "remedies":    (lambda h, jd, place, pp, env: build_remedies(env, h, jd, place, pp, None), False),
    "progressions": (lambda h, jd, place, pp, env: build_progressions(env, h, jd, place, pp, None), False),
    "asta_udaya":  (lambda h, jd, place, pp, env: {"__note__": "requires --asta-udaya FROM,TO"}, False),


    "charts_extras": (lambda h, jd, place, pp, env: build_charts_extras(env, h, jd, place, pp), False),
    "hijri":       (lambda h, jd, place, pp, env: build_hijri_section(env, h, jd, place), False),
}


QUERY_PROFILE_NAMES = (
    "deep", "nature", "marriage", "career", "timing", "health", "children",
    "money", "muhurta", "prashna", "compatibility",
)

QUERY_PROFILE_FULL = frozenset({
    "deep", "nature", "marriage", "career", "timing", "health", "children",
    "money", "compatibility",
})
QUERY_PROFILE_NARROW = {
    "muhurta": [
        "core", "panchanga", "muhurta", "vratha", "planet_flags",
        "house_vars", "special", "yogas", "applicability",
    ],
    "prashna": [
        "core", "panchanga", "prashna", "planet_flags",
        "house_vars", "doshas", "yogas", "karakas", "special",
    ],
}


def sections_for_query_profile(profile):
    """Return SECTIONS keys for --query-profile. Unknown names raise ValueError."""
    name = (profile or "").strip().lower()
    if name not in QUERY_PROFILE_NAMES:
        raise ValueError(
            "unknown --query-profile %r (choose from %s)"
            % (profile, ", ".join(QUERY_PROFILE_NAMES))
        )
    if name in QUERY_PROFILE_NARROW:
        return list(QUERY_PROFILE_NARROW[name])
    return [k for k in SECTIONS.keys() if k != "experiments"]


SECTION_DESCRIPTIONS = {
    "core": "Lagna + all 9 grahas: sign, degree, nakshatra+pada, navamsa, dignity, retro/combust, houses (whole-sign)",
    "panchanga": "Tithi (incl. at_true_sunrise), yoga, karana, nakshatra, vara, sunrise/sunset, dagdha rasis, samvatsara",
    "planet_flags": "Retrograde/combust lists + per-graha combustion detail (orbs, cazimi)",
    "house_vars": "House tables + house_groups (kendras/trikonas/upachayas/dusthanas, lords, planet_membership)",
    "doshas": "Manglik (multi-reference), Kala Sarpa, Pitru, Guru Chandala etc. with evidence",
    "karakas": "Chara karakas (AK/AmK...), sthira/naisargika, Jaimini karaka order",
    "vargas": "Core vargas D2/D3/D7/D9/D10/D12 with per-varga lagna + placements",
    "special": "Special lagnas (Hora/Ghati/Bhava/Pranapada/Indu/Sree/Bhrigu Bindu...) + graha & solar upagrahas",
    "dasha": "Vimsottari timeline (MD/AD) decoded + sandhi/chidra/entry charts + fine_dasha calendar",
    "applicability": "Which dasha systems/vargas apply to this chart (rasi predicates)",
    "narayana": "Narayana dasa (rasi dasa) timeline + interpretation",
    "rasi_dasha": "Rasi-dasha family interpretation layer (LARGE)",
    "sphutas": "Sphutas (sensitive points): prana/deha/mrityu, tri-sphuta, beeja/kshetra etc.",
    "sahams": "Sahams (special lalias points) with fortunes/misfortunes classification",
    "arudhas": "Arudha padas (AL, A7, A10, A11...) graha + bhava + chart-method variants",
    "strengths": "Shad bala summary + vimshopaka (compact)",
    "ashtakavarga": "Ashtakavarga bindus per graha + sarvashtakavarga (compact)",
    "yogas": "Curated yoga verdicts (Pancha Mahapurusha, Gajakesari, Kemadruma...)",
    "yogas_all": "The FULL yoga catalog verdicts (240+ predicates) — feeds verdicts",
    "raja_yogas": "Named raja-yoga predicates over all 36 pairs (dharma-karmadhipati, neecha-bhanga, vipareetha)",
    "tajaka": "Tajaka (annual chart) aspects + year lords",
    "vargas_all": "ALL 25+ vargas with per-varga placements (LARGE-ish)",
    "all_dashas": "56 dasha systems raw timelines (LARGE — corroborate with dasha, never quote raw ids)",
    "dasha_decoded": "The 56-system timelines DECODED to lord names + dates (XL — extract by system)",
    "running_dashas": "Running MD/AD/PD per system at --now (compact, high-value)",
    "muhurta": "Muhurta (electional) windows + rahu kalam/yamagantam etc.",
    "vratha": "Vrata/festival days, pradosham, pancha paksha (bird rhythm)",
    "eclipses": "Eclipse windows near birth",
    "house_systems": "Equal/Placidus/Sripati/KP house-cusp comparison",
    "strength_full": "Full shad bala component tables + ranks + minimum-compliance",
    "ashtakavarga_deep": "Full ashtakavarga with kakshyas + transit corridors",
    "tajaka_deep": "Tajaka deep: muntha, varshaphala lords, year analysis",
    "varga_transits": "Transits mapped into varga frames (D1xDN mixed) — needs --transit",
    "prediction": "Bundled classical prediction texts (Raman/Chinmaya) selected by placements + life-span bracket",
    "chakras": "Chakra placements (Sudarshana, Kota etc.)",
    "aayu": "Aayu harana (longevity allocation) tables",
    "alt_engines": "Surya-Siddhanta crosscheck values (author-labelled experimental)",
    "prashna": "Prashna (horary) chart — needs --prashna",
    "experiments": "Experimental research predictors (marriage windows etc.) — opt-in",
    "avakahada": "Avakhada chakra: varna/vashya/yoni/gana/nadi/paya/nama-akshara + mixed-chart frames",
    "remedies": "Rule-based remedies with gemstone contraindication + running-dasha propitiation",
    "progressions": "Secondary progressions (day-for-a-year, LABELLED Western-origin)",
    "asta_udaya": "Combustion/emergence window scanner — needs --asta-udaya FROM,TO",
    "charts_extras": "Deep varga layer: D60 kalamsa, D24, hora PVR, solar upagrahas, amsa rulers",
    "hijri": "Islamic calendar layer (hijri date + prayer times)",
    "transits": "Gochara: graha transit houses from Lagna+Moon, sade-sati, double-transit — needs --transit",
}
SECTION_SIZE_CLASS = {   
    "dasha_decoded": "XL", "all_dashas": "XL", "rasi_dasha": "XL",
    "narayana": "L", "dasha": "L", "panchanga": "L", "tajaka": "L",
    "house_systems": "L", "vratha": "L", "verdicts": "L", "vargas_all": "L",
    "special": "L",
    "running_dashas": "M", "prediction": "M", "tajaka_deep": "M", "sahams": "M",
    "core": "M", "arudhas": "M", "charts_extras": "M", "remedies": "M",
    "chakras": "M", "muhurta": "M", "strength_full": "M", "transits": "M",
    "sphutas": "M", "ashtakavarga_deep": "M", "varga_transits": "M",
    "planet_flags": "M", "strengths": "M", "yogas_all": "M", "vargas": "M",
    "ashtakavarga": "S", "progressions": "S", "house_vars": "S", "aayu": "S",
    "doshas": "S", "avakahada": "S", "karakas": "S", "applicability": "S",
    "yogas": "S", "raja_yogas": "S", "doshas": "S", "hijri": "S",
    "prashna": "M", "experiments": "L",
}


def _resolve_json_path(doc, path):
    """Resolve 'a.b[2].c' (or a bare top-level key) against doc.
 Returns (found, value). Tolerates single top-level names."""
    import re as _re
    node = doc
    tokens = [t for t in path.split(".") if t]
    for tok in tokens:
        m = _re.match(r"^([A-Za-z_][\w]*)((?:\[\d+\])*)$", tok)
        if not m:
            return False, None
        key, idxs = m.group(1), m.group(2)
        if isinstance(node, dict) and key in node:
            node = node[key]
        else:
            return False, None
        for i in _re.findall(r"\[(\d+)\]", idxs or ""):
            i = int(i)
            if isinstance(node, (list, tuple)) and i < len(node):
                node = node[i]
            else:
                return False, None
    return True, node


def _closest_json_path(doc, path, depth=2):
    """Best-effort suggestion for a failed path (collect paths up to depth)."""
    found = []

    def walk(node, prefix, d):
        if d <= 0:
            return
        if isinstance(node, dict):
            for k in list(node)[:400]:
                found.append(prefix + k)
                walk(node[k], prefix + k + ".", d - 1)
        elif isinstance(node, (list, tuple)) and node:
            found.append(prefix + "[0]")
            walk(node[0], prefix + "[0].", d - 1)

    walk(doc, "", depth)
    best, score = None, -1
    import difflib
    for cand in found:
        s = difflib.SequenceMatcher(None, path, cand).ratio()
        if s > score:
            best, score = cand, s
    return best if score > 0.5 else None


_FROM_CHART_STATE = {"path": None, "doc": None}


def _apply_from_chart_overlay(args, chart_path):
    """data layer: load birth identity + engine settings from an
 already-computed chart's __meta__ and overlay them onto `args`, so the
 normal pipeline recomputes (only the requested sections) with ZERO
 retyping and ZERO drift from the original run.

 Overlaid (chart wins — deterministic): name/date/time/lat/lon/tz from
 __meta__.birth, ayanamsa, node mode, native gender, and the now-reference
 date (reproducibility: recomputed running-dasha anchors match the original
 file). Everything else (--sections, --out, --merge, transit-search, ...)
 stays under the caller's control. Returns (ok, message).
 """
    import os as _os
    if not _os.path.exists(chart_path):
        return False, "chart file not found: %s" % chart_path
    try:
        with open(chart_path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except Exception as e:
        return False, "cannot parse chart JSON: %s" % e
    meta = doc.get("__meta__") or {}
    birth = meta.get("birth") or {}
    if not (birth.get("date") and birth.get("time") is not None
            and birth.get("lat") is not None):
        return False, ("chart %s has no __meta__.birth identity "
                       "(pre-file?) — recompute from birth data instead"
                       % chart_path)
    args.name = birth.get("name") or args.name
    args.date = str(birth["date"])
    args.time = str(birth["time"])
    resolved = meta.get("place_resolved") or {}
    args.lat = float(resolved.get("lat", birth["lat"]))
    args.lon = float(resolved.get("lon", birth["lon"]))
    args.tz = float(resolved.get("tz", birth.get("tz", args.tz)))
    args.place = None                    
    if meta.get("ayanamsa"):
        args.ayanamsa = str(meta["ayanamsa"])
    args.mean_nodes = str(meta.get("nodes", "")).strip().lower() == "mean"
    if meta.get("native_gender") in ("male", "female"):
        args.gender = meta["native_gender"]
    if meta.get("now_reference_date") and not getattr(args, "_now_explicit", False):
        args.now = str(meta["now_reference_date"])   

    if args.out == "chart.json":
        _stem, _ = _os.path.splitext(chart_path)
        args.out = _stem + ".sections.json"
    _FROM_CHART_STATE["path"] = chart_path
    _FROM_CHART_STATE["doc"] = doc
    return True, ""


def _merge_from_chart_doc(doc, args):
    """--merge: fold the freshly computed sections back into the
 source chart (in place, atomic tmp+rename) and return the MERGED doc for
 serialization. Meta/legend/available/notes come from the FRESH run (same
 birth identity — it was overlaid); sections_computed becomes the UNION so
 the index reflects everything the file now holds."""
    base = _FROM_CHART_STATE["doc"]
    if base is None:
        return doc
    for k, v in doc.items():
        if k.startswith("__"):
            continue
        base[k] = v
    for k in ("__meta__", "__legend__", "__available__", "__notes__"):
        if k in doc:
            base[k] = doc[k]


    base.setdefault("__meta__", {})["sections_computed"] = sorted(
        k for k in base.keys() if not k.startswith("__"))
    args.out = _FROM_CHART_STATE["path"]        
    return base


def _slice_extract_value(value, spec, max_rows=0):
    """extract slices: filter a resolved value by the @SPEC suffix.

 Supported specs (path@SPEC):
 YYYY-MM-DD..YYYY-MM-DD date window on a LIST OF ROW DICTS carrying
 'start' (and optionally 'end') ISO strings —
 keeps rows OVERLAPPING the window. Either side
 may be empty (open-ended): @1919-01-01.. or @..1930-12-31
 present on a DICT whose values carry 'present' — keeps
 only the present=true entries (the verdicts/
 doshas ledger, yogas_all-style catalogs).
 Returns (value, info_dict_or_None). info carries kept/total counts so the
 agent can see the filter worked (never a silent empty set)."""
    spec = (spec or "").strip()
    if not spec:
        return value, None
    if spec.lower() == "present":
        if not isinstance(value, dict):
            return None, {"error": "@present needs a dict of {name: {present: ...}}"}
        kept = {k: v for k, v in value.items()
                if isinstance(v, dict) and v.get("present") is True}
        return kept, {"filter": "present", "kept": len(kept), "total": len(value)}
    if ".." in spec:
        frm, to = (spec.split("..", 1) + [""])[:2]
        frm, to = frm.strip(), to.strip()
        if not (frm or to):
            return None, {"error": "empty window"}
        if not isinstance(value, list):
            return None, {"error": "@window needs a list of rows with start/end"}
        rows, total = [], 0
        for r in value:
            if not isinstance(r, dict) or "start" not in r:
                continue
            total += 1
            s = str(r.get("start", ""))
            e = str(r.get("end", "") or "")
            if frm and s < frm and not (e and e >= frm):
                continue                    
            if to and s > to:
                continue                    
            rows.append(r)
        if max_rows and len(rows) > max_rows:
            rows = rows[:max_rows]
        return rows, {"filter": "window %s..%s" % (frm or "open", to or "open"),
                      "kept": len(rows), "total": total,
                      "capped": bool(max_rows and len(rows) == max_rows)}
    return None, {"error": "unknown slice spec %r (use FROM..TO or present)" % spec}


def run_extract_mode(chart_path, extract=None, index=False, max_rows=0):
    """data-access mode: operate on an ALREADY-computed chart file —
 no recomputation, no birth data needed. Returns the exit code."""
    import os as _os
    if not _os.path.exists(chart_path):
        print("chart file not found: %s" % chart_path, file=sys.stderr)
        return 2
    try:
        with open(chart_path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except Exception as e:
        print("cannot parse chart JSON: %s" % e, file=sys.stderr)
        return 2

    if index or not extract:

        print("# chart index: %s" % chart_path)
        rows = []
        total = 0
        for k in doc:
            try:
                size = len(json.dumps(doc[k], ensure_ascii=False))
            except Exception:
                size = 0
            total += size
            keys = ""
            if isinstance(doc[k], dict):
                keys = ", ".join(list(doc[k].keys())[:10]) + \
                       (" ..." if len(doc[k]) > 10 else "")
            rows.append((size, k, keys))
        rows.sort(reverse=True)
        for size, k, keys in rows:
            print("%9d B %-18s %s" % (size, k, keys))
        print("# total: %d B (%.1f MB) — extract with: "
              "compute_chart.py --chart %s --extract section.path" %
              (total, total / 1048576.0, chart_path))
        if extract:
            pass  
        else:
            return 0

    if extract:
        ok_all = True
        out = {}
        for raw_spec in [p.strip() for p in extract.split(",") if p.strip()]:


            if "@" in raw_spec:
                p, spec = raw_spec.split("@", 1)
            else:
                p, spec = raw_spec, ""
            found, value = _resolve_json_path(doc, p)
            if not found:
                ok_all = False
                hint = _closest_json_path(doc, p)
                print("[extract] path not found: %s%s" %
                      (p, (" — did you mean: %s?" % hint) if hint else ""),
                      file=sys.stderr)
                continue
            if spec:
                value, info = _slice_extract_value(value, spec, max_rows=max_rows)
                if info and info.get("error"):
                    ok_all = False
                    print("[extract] slice error on %s: %s" % (raw_spec, info["error"]),
                          file=sys.stderr)
                    continue
                out[raw_spec] = value
                if info:
                    out[raw_spec + "__info"] = info
            else:
                out[p] = value
        print(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        return 0 if ok_all else 1


def technique_catalog():
    from engine.specialist_registry import registry
    return registry(DASHA_CATALOG, _VARGAS_ALL, _STANDARD_VARGAS, _SHADBALA_COMPONENTS, _VRATHA_FINDERS)


def computation_catalog():
    """Dependency-free catalog generated from the actual engine dispatcher."""
    from engine.compute_inventory import catalog
    return catalog(SECTIONS, SECTION_DESCRIPTIONS)


def print_section_catalog():
    """the enriched --list-sections catalog."""
    profile_of = {}
    for name in QUERY_PROFILE_NAMES:
        try:
            for sec in sections_for_query_profile(name):
                profile_of.setdefault(sec, []).append(
                    "ALL" if name in QUERY_PROFILE_FULL else name)
        except Exception:
            pass
    print("SECTIONS (S <10KB | M 10-100KB | L 100-500KB | XL >500KB typical)")
    print("-" * 100)
    for k, (_, on) in SECTIONS.items():
        prof = profile_of.get(k, [])
        prof_txt = ("profiles: " + ",".join(prof)) if prof else "flag-gated"
        desc = SECTION_DESCRIPTIONS.get(k, "")
        size = SECTION_SIZE_CLASS.get(k, "?")
        print("%-16s %-3s %-7s %s" % (k, size, "[FAST]" if on else "",
                                       desc[:70]))
        print("%18s %s" % ("", prof_txt))
    print("-" * 100)
    print("compute: --query-profile <p> the always-deep topic sheet")
    print(" --sections a,b,c ONLY these sections (token-sized)")
    print(" --full / --fast-full everything / deep-minus-heavy")
    print("access: --chart FILE --index section sizes of an EXISTING chart")
    print(" --chart FILE --extract p1,p2 just those subtrees, zero recompute")
    print(" --extract p@FROM..TO date-window slice of a row table")
    print(" --extract p@present only present=true verdict/dosha entries")
    print(" --max-rows N cap sliced lists (token safety net)")
    print("grow: --from-chart FILE --sections s1,s2 recompute JUST those sections")
    print(" (birth data from the chart's __meta__)")
    print(" ... --merge fold them back into the chart file")
    print("example: compute_chart.py --chart chart.json --extract "
          "running_dashas,dasha.vimsottari_timeline@1919-01-01..1948-12-31")


def main():
    ap = argparse.ArgumentParser(description="PyJHora computation engine -> expert JSON")
    ap.add_argument("--name", default="Native")
    ap.add_argument("--lat", type=float, default=None)
    ap.add_argument("--lon", type=float, default=None)
    ap.add_argument("--tz", type=float, default=None)
    ap.add_argument("--place", default=None, help="place name instead of coords (Nominatim)")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (required for computation)")
    ap.add_argument("--time", default=None, help="HH:MM:SS local (required; never guessed)")
    ap.add_argument("--ayanamsa", default="LAHIRI")
    ap.add_argument("--mean-nodes", action="store_true", help="use Mean Rahu/Ketu")
    ap.add_argument("--out", default="chart.json")
    ap.add_argument("--full", action="store_true", help="compute + dump deep tables")
    ap.add_argument("--fast-full", action="store_true",
                    help="faster natal sheet skipping heavy specialist catalogs "
                         "(all_dashas, dasha_decoded, yogas_all, varga_transits, "
                         "running_dashas, ashtakavarga_deep, tajaka_deep, vratha); "
                         "omitted sections can be computed on demand via 'astro include --compute'")
    ap.add_argument("--core-only", action="store_true",
                    help="compute verified natal core and standard reading sections only; "
                         "compute specialist sections on demand")
    ap.add_argument("--iana-timezone", default=None,
                    help="optional IANA civil timezone (e.g. Asia/Kolkata, America/New_York) "
                         "recorded in provenance and used for civil-time labels on transit windows")
    ap.add_argument("--now", default=None,
                    help="reference 'current' date YYYY-MM-DD for running dashas + Tajaka "
                         "anchoring. defaults to TODAY when omitted "
                         "— running dashas are now always computed. Pass an explicit date "
                         "for reproducible artifacts.")
    ap.add_argument("--transit", default=None,
                    help="YYYY-MM-DD to also compute transits against the natal chart")
    ap.add_argument("--sections", default=None,
                    help="comma-separated section names to compute (default: the standard set). "
                         "Use --list-sections to see all.")
    ap.add_argument("--query-profile", default=None, choices=list(QUERY_PROFILE_NAMES),
                    help="plan-first deep set for a question type. "
                         "deep/marriage/career/timing/health/children/money/compatibility "
                         "= full natal sheet minus experiments (always-deep; not FAST). "
                         "muhurta/prashna = focused election/horary sets. "
                         "Implies --transit at --now when --transit is omitted. "
                         "Overridden by explicit --sections. See docs/OUTPUT_CONTRACT.md and instructions/topics.json.")
    ap.add_argument("--list-sections", action="store_true",
                    help="print the section catalog (sizes, profiles, descriptions) and exit")
    ap.add_argument("--chart", default=None,
                    help="data-access mode: operate on an ALREADY-computed chart "
                         "JSON (no recomputation, no birth data needed). Use with "
                         "--index and/or --extract. Extract specs may carry a slice: "
                         "PATH@FROM..TO (date window on row tables) or PATH@present "
                         "(verdict/dosha dicts, only present=true entries).")
    ap.add_argument("--from-chart", default=None, metavar="FILE",
                    help="data layer: recompute sections for the chart ALREADY "
                         "saved in FILE — birth data, ayanamsa, node mode, gender and "
                         "the now-reference are taken from its __meta__ (never retyped, "
                         "zero drift). Combine with --sections to compute ONLY what you "
                         "now need; add --merge to fold the new sections back INTO the "
                         "file (the chart becomes a living on-demand cache).")
    ap.add_argument("--merge", action="store_true",
                    help="with --from-chart: merge the recomputed sections back into the "
                         "source chart file (atomic tmp+rename). Without it a separate "
                         "FILE.sections.json is written.")
    ap.add_argument("--max-rows", type=int, default=0, metavar="N",
                    help="cap SLICED list extracts (@window) at N rows "
                         "(0 = unlimited). A safety net for token budgets; never "
                         "truncates unsliced extracts.")
    ap.add_argument("--index", action="store_true",
                    help="with --chart: list every section's byte size + top-level keys")
    ap.add_argument("--extract", default=None,
                    help="with --chart: comma-separated dot-paths to print (e.g. "
                         "running_dashas,dasha.vimsottari_timeline,core.planets[2]); "
                         "zero recompute — the token-budget way to read a big chart")
    ap.add_argument("--match-date", default=None, help="partner DOB YYYY-MM-DD for compatibility")
    ap.add_argument("--match-time", default=None, help="partner birth time HH:MM:SS")
    ap.add_argument("--match-lat", type=float, default=None)
    ap.add_argument("--match-lon", type=float, default=None)
    ap.add_argument("--match-tz", type=float, default=None,
                    help="partner timezone offset (e.g. 5.5). when omitted the partner "
                         "tz is resolved FROM THE PARTNER'S OWN COORDINATES (library "
                         "utils.get_place_timezone_offset, DST-aware at the partner birth date), "
                         "NOT defaulted to the native's --tz; the native tz is only a last-resort "
                         "fallback. Whatever was used is disclosed via match.timezone_note. With "
                         "--match-place the library geocodes the tz and this flag is ignored.")
    ap.add_argument("--match-place", default=None, help="partner place name instead of coords")
    ap.add_argument("--transit-conjunctions", action="store_true",
                    help="also compute all planet-pair next-conjunction dates (36 searches; default off)")
    ap.add_argument("--transit-no-events", action="store_true",
                    help="skip the per-planet retrograde/stationary/entry event-date search (default: computed)")
    ap.add_argument("--fine-dasha", default=None,
                    help="emit a fine sub-period calendar (L3 pratyantar/L4 sukshma) for an ISO window "
                         "'YYYY-MM-DD,YYYY-MM-DD'; uses --now as the anchor. --max-depth controls depth.")
    ap.add_argument("--max-depth", type=int, default=4, choices=range(2,7), help="fine-dasha recursion depth (2..6)")
    ap.add_argument("--varga-factors", help="comma-separated subset of registered vargas_all factors")
    ap.add_argument("--dasha-systems", help="comma-separated subset of registered Dasha systems")
    ap.add_argument("--narayana-depth", type=int, default=3,
                    help="Narayana running-chain depth (1..6); uses --now as the anchor")
    ap.add_argument("--running-depth", type=int, default=3,
                    help="dhasa_level_index passed to each running-dasha system. "
                         "(): default raised 2→3 so the default chain reaches "
                         "Mahadasha→Antardasha→Pratyantar for timing work")
    ap.add_argument("--annual-year", type=int, default=None,
                    help="explicit Tajaka annual-year number (>=1); else derived from --now")
    ap.add_argument("--varga-division", type=int, default=9,
                    help="divisional chart factor for varga_transits (default D9)")
    ap.add_argument("--tajaka-month", type=int, default=None,
                    help="Tajaka month within the annual year (1..12); else derived from --now")
    ap.add_argument("--sixty-hour-count", type=int, default=1,
                    help="sixty-hour subdivision count for the Tajaka sixty-hour chart (default 1)")
    ap.add_argument("--arudha-base", type=int, default=0,
                    help="Arudha counting convention (0/1/2) passed to bhava_arudha_longitudes (default 0)")
    ap.add_argument("--experiments", action="store_true",
                    help="run EXPERIMENTAL research predictors (marriage-window scorers, "
                         "double-transit + sensitive-point scans; adds ~10s)")
    ap.add_argument("--experiments-deep", action="store_true",
                    help="also run the heavy degree-locked double-transit scan (~15s+); "
                         "implies --experiments")
    ap.add_argument("--marriage-window", default=None,
                    help="calendar-year range 'Y1,Y2' for the marriage experiments "
                         "(default: derived from ages 20-35)")
    ap.add_argument("--alt-engines", action="store_true",
                    help="include the Surya-Siddhanta alternative-engine crosscheck section "
                         "(also included automatically by --full)")
    ap.add_argument("--prediction", action="store_true",
                    help="include the prediction section (PyJHora's bundled interpretive prose "
                         "+ the computed life-span bracket) in a non-full run; --full always "
                         "includes it. Off by default: the default run is a pure fact sheet.")
    ap.add_argument("--dasha-year-duration", type=int, default=None, choices=range(1, 9),
                    metavar="1..8",
                    help="const.DHASA_YEAR_DURATION for year-length-sensitive computations: "
                         "1=mean sidereal, 2=true sidereal (library default), 3=mean tropical, "
                         "4=true tropical, 5=savana, 6=mean lunar, 7=true lunar, 8=Gregorian")


    ap.add_argument("--vimsottari-star-position", type=int, default=None,
                    help="Vimsottari star_position_from_moon (library default 1)")
    ap.add_argument("--vimsottari-tribhagi", action="store_true",
                    help="Vimsottari use_tribhagi_variation=True")
    ap.add_argument("--vimsottari-rasi-bhukthi", action="store_true",
                    help="Vimsottari use_rasi_bhukthi_variation=True")
    ap.add_argument("--vimsottari-seed-star", type=int, default=None,
                    help="Vimsottari seed_star (library default 3)")
    ap.add_argument("--vimsottari-chart-method", type=int, default=None,
                    help="Vimsottari chart_method (library default 1)")
    ap.add_argument("--match-method", default=None,
                    help="Ashtakoota method; default 'North' = classic numeric 0..36 scoring. "
                         "PyJHora 5.0: method=None falls back to const.default_chart_type and "
                         "yields BOOLEAN pass/fail lists — we pin North unless overridden.")
    ap.add_argument("--gender", default="unspecified", choices=("male", "female", "unspecified"),
                    help="gender of the NATIVE (chart subject). Ashtakoota "
                         "matching is directional (bride→groom); the male side feeds the "
                         "boy_* inputs. Also passed to gender-aware yoga predicates "
                         "(mahabhagya). Default: male.")
    ap.add_argument("--match-gender", default="female", choices=("male", "female"),
                    help="gender of the PARTNER given via --match-* (default: female). "
                         "Same-gender pairs are computed with the native on the boy side "
                         "and labelled in match.genders.note.")
    ap.add_argument("--bhava-method", default=None,
                    help="house system for the bhava_method_selected block: 1=KN Rao, "
                         "2=Parashari whole-sign, 3=KP, 4=BV Raman, 5=nakshatra-pada equal, "
                         "O/S=Sripathi variants, or western letters (P=Placidus, K=Koch, "
                         "C=Campanus, R=Regiomontanus, A/E=Equal, B=Alcabitus, V=Vehlow, ...) "
                         "— western letters auto-enable const.include_western_house_systems "
                         "for this run only")
    ap.add_argument("--bhava-from", default=None, choices=["sun", "moon"],
                    help="reference planet for the ascendant when computing bhava cusps "
                         "(PyJHora 5.0 reference_planet_for_ascendant; default = Lagna)")
    ap.add_argument("--bhava-asc-start", action="store_true",
                    help="treat the ascendant as the START of house 1 instead of its middle "
                         "(ascendant_is_middle_of_house=False)")
    ap.add_argument("--bhava-starts-with-ascendant", action="store_true",
                    help="pass bhava_starts_with_ascendant=True to bhava_chart_houses")
    ap.add_argument("--allow-unverified-runtime", action="store_true",
                    help="Diagnostic computation only; results are explicitly non-authoritative")
    ap.add_argument("--stock", action="store_true",
                    help="install NO wrapper compatibility patches (pure upstream behavior; "
                         "paths broken upstream surface as guarded __error__ fields) — "
                         "__meta__.engine_mode records which mode produced the document")

    ap.add_argument("--prashna", action="store_true",
                    help="include wrapper Prashna/horary. Datetime = question moment. Facts only.")
    ap.add_argument("--prashna-number", type=int, default=None,
                    help="querent number 1..249 (KP) / 1..108 / 1..1800. Implies --prashna.")
    ap.add_argument("--match-search", action="store_true",
                    help="run Match.get_matching_partners (which nakshatra/pada "
                         "partners pass >= 18/36 + mahendra/vedha/rajju/sthree-dheerga)")
    ap.add_argument("--prashna-system", default="kp249",
                    help="number-prasna table: kp249 | nadi108 | nadi150")
    ap.add_argument("--query-house", type=int, default=None,
                    help="Prashna query house 1..12 (default 7). Implies --prashna.")

    ap.add_argument("--transit-search", action="append", default=None,
                    metavar="SPEC",
                    help=("find the date WINDOWS in which SPEC holds. Grammar: "
                          "'Jupiter in 5' | 'Saturn in 12 from Moon' | 'Jupiter in "
                          "Scorpio' | 'Moon in Rohini' | 'Saturn conjunct Sun' | "
                          "'Jupiter aspect Venus' | 'Jupiter on 10' (occupies OR "
                          "aspects) | 'double-transit 10' | 'Mercury retrograde' | "
                          "'Venus combust'. Comma = AND. Repeat the flag for "
                          "independent queries."))
    ap.add_argument("--transit-search-from", default=None, metavar="YYYY-MM-DD",
                    help="scan start (default: --now)")
    ap.add_argument("--transit-search-to", default=None, metavar="YYYY-MM-DD",
                    help="scan end (default: start + 2 years; capped at 10 years)")
    ap.add_argument("--asta-udaya", default=None, metavar="FROM,TO",
                    help=("compute combustion (asta) + emergence (udaya) windows for "
                          "the grahas across the date range, e.g. "
                          "'2026-10-01,2028-10-01'"))
    ap.add_argument("--sandhi-percent", type=float, default=10.0,
                    help="dasha sandhi zone as %% of the period (default 10)")
    ap.add_argument("--entry-charts", type=int, default=4,
                    help="dasha-pravesha (entry) charts to compute: next N dasha "
                         "boundaries from --now (default 4; 0 disables)")
    args = ap.parse_args()
    from engine.specialist_registry import validate_selection
    selected_vargas = selected_dashas = None
    if args.varga_factors is not None or args.dasha_systems is not None:
        try:
            selected_vargas, selected_dashas = validate_selection(
                [int(x) for x in args.varga_factors.split(",")] if args.varga_factors is not None else None,
                [x.strip() for x in args.dasha_systems.split(",")] if args.dasha_systems is not None else None,
                registered_factors=_VARGAS_ALL, registered_systems={r[0] for r in DASHA_CATALOG},
                sections=[s.strip() for s in (args.sections or "").split(",")])
        except ValueError as exc:
            ap.error(str(exc))
    if getattr(args, "prashna_number", None) is not None or getattr(args, "query_house", None) is not None:
        args.prashna = True
    if args.experiments_deep:
        args.experiments = True


    args._now_explicit = args.now is not None
    _now_defaulted = args.now is None
    if _now_defaulted:
        args.now = dt.date.today().isoformat()


    if getattr(args, "chart", None):
        if not (getattr(args, "index", False) or getattr(args, "extract", None)):
            print("--chart needs --index and/or --extract PATHS", file=sys.stderr)
            return 2
        return run_extract_mode(args.chart, extract=args.extract,
                                index=getattr(args, "index", False),
                                max_rows=getattr(args, "max_rows", 0) or 0)


    if getattr(args, "from_chart", None):
        if args.merge and not args.sections:
            print("--merge without --sections would rewrite the chart with the "
                  "default FAST set — pass --sections explicitly", file=sys.stderr)
            return 2
        _ok, _msg = _apply_from_chart_overlay(args, args.from_chart)
        if not _ok:
            print(_msg, file=sys.stderr)
            return 2

    if args.list_sections:
        print_section_catalog()
        return

    if not getattr(args, "from_chart", None):
        missing = []
        if not args.date:
            missing.append("--date")
        if not args.time:
            missing.append("--time")
        if not args.place and (args.lat is None or args.lon is None or args.tz is None):
            missing.append("either --place or all of --lat/--lon/--tz")
        if missing:
            print("birth input required (no example values are assumed): " + ", ".join(missing), file=sys.stderr)
            return 2
    if args.match_date and not args.match_time:
        print("--match-time is required with --match-date; noon is never assumed", file=sys.stderr)
        return 2
    if args.match_date and (args.gender == "unspecified" or args.match_gender == "unspecified"):
        print("directional compatibility requires explicit --gender and --match-gender", file=sys.stderr)
        return 2


    if args.sections:
        _unknown = [s.strip() for s in args.sections.split(",")
                    if s.strip() and s.strip() not in SECTIONS]
        if _unknown:
            print("[sections] unknown section(s): %s\n[sections] valid: %s" %
                  (", ".join(_unknown), ", ".join(SECTIONS.keys())), file=sys.stderr)
            return 2

    _reset_dasha_cache()

    _installed_info = _inspect_engine_installation()
    if not _installed_info["runtime_verified"] and not args.allow_unverified_runtime:
        print("Unverified computation runtime: " + "; ".join(_installed_info["runtime_failures"])
              + ". Run setup.py --repair --compute-only.", file=sys.stderr)
        return 2
    env = _imports()
    drik = env["drik"]; utils = env["utils"]
    Horoscope = env["Horoscope"]; charts = env["charts"]
    _installed_version = _pyjhora_version(env)
    _dyd_arg = args.dasha_year_duration
    if _dyd_arg is None:
        # Always pin the configured convention explicitly (TRUE_SIDEREAL_YEAR by default)
        # so an upstream PyJHora default change never silently shifts period dates.
        _dyd_enum = getattr(env["const"].DHASA_YEAR_DURATION, _DEFAULT_DASHA_YEAR_MODE)
    else:
        _dyd_enum = env["const"].DHASA_YEAR_DURATION(int(_dyd_arg))
    _vims_opts = {"star_position_from_moon": args.vimsottari_star_position,
                  "use_tribhagi_variation": True if args.vimsottari_tribhagi else None,
                  "use_rasi_bhukthi_variation": True if args.vimsottari_rasi_bhukthi else None,
                  "seed_star": args.vimsottari_seed_star,
                  "chart_method": args.vimsottari_chart_method}
    env["_match_method"] = args.match_method
    env["_iana_timezone"] = getattr(args, "iana_timezone", None)

    env["_match_search"] = bool(getattr(args, "match_search", False))


    env["_gender"] = {"male": 0, "female": 1}.get(str(args.gender).lower())
    env["_bhava_opts"] = {"method": args.bhava_method, "reference": args.bhava_from,
                          "asc_start": args.bhava_asc_start,
                          "starts_with_asc": args.bhava_starts_with_ascendant}


    with _isolated_pyjhora_config(drik, env["const"],
                                  {"set_rahu_ketu_as_true_nodes": False if args.mean_nodes else True},
                                  args.ayanamsa,
                                  dasha_year_duration=int(_dyd_enum),
                                  install_patches=not args.stock):
        date = dt.datetime.strptime(args.date, "%Y-%m-%d").date()


        _offline = _resolve_place_offline(args.place) if args.place else None
        if args.place and _offline is not None:
            h = Horoscope(latitude=_offline["lat"], longitude=_offline["lon"],
                          timezone_offset=_offline["tz"],
                          date_in=drik.Date(date.year, date.month, date.day),
                          birth_time=args.time)
        elif args.place:
            h = Horoscope(place_with_country_code=args.place,
                          date_in=drik.Date(date.year, date.month, date.day),
                          birth_time=args.time)
        else:
            h = Horoscope(latitude=args.lat, longitude=args.lon, timezone_offset=args.tz,
                          date_in=drik.Date(date.year, date.month, date.day),
                          birth_time=args.time)
        jd = h.julian_day
        place = h.Place
        jd_ut = env["utils"].julian_day_utc(jd, place)
        _, _dyd_effective = _resolve_effective_dasha_year(
            env["const"], drik, jd, place, requested=_dyd_arg
        )
        import swisseph as swe
        with _trace_calc_ut(swe) as _core_swiss_calls:
            planet_positions = charts.rasi_chart(jd, place)
        _swiss_info = _effective_swiss_flags_info(
            drik, env["const"], jd_ut, calls=_core_swiss_calls,
            node_id=swe.MEAN_NODE if args.mean_nodes else swe.TRUE_NODE)
        if not _swiss_info.get("verified"):
            _installed_info["runtime_failures"].append(
                "natal ephemeris calls did not establish complete Swiss/sidereal provenance")
            if not args.allow_unverified_runtime:
                raise RuntimeError("Natal Swiss Ephemeris provenance check failed: "
                                   + json.dumps(_swiss_info, default=str))


        doc = {
            "__meta__": {
                "engine": "PyJHora",
                "version": _installed_version,
                "runtime_version": _installed_info.get("runtime_version") or _installed_version,
                "distribution_version": _installed_info.get("distribution_version") or _installed_version,
                "swiss_ephemeris_version": _installed_info.get("swiss_ephemeris_version"),
                "calculation_version": _WRAPPER_CALC_VERSION,
                "source_revision": _installed_info.get("source_commit_installed"),
                "runtime_verified": _installed_info["runtime_verified"],
                "runtime_failures": _installed_info["runtime_failures"],
                "installation_attestation": _installed_info["installation_attestation"],
                "core_ephemeris_verified": _swiss_info.get("verified") is True,
                "diagnostic_only": not (_installed_info["runtime_verified"] and _swiss_info.get("verified")),
                "source_revision_expected": _PINNED_PYJHORA_COMMIT,
                "source_revision_matches_pin": _installed_info.get("revision_matches_baseline", False),
                "method": "Drik sidereal",
                "ayanamsa": args.ayanamsa.upper(),
                "query_profile": getattr(args, "query_profile", None),
                "schema_version": 2,
                "houses": "whole-sign from Ascendant",
                "nodes": "Mean" if args.mean_nodes else "True",
                "engine_mode": "stock" if args.stock else "wrapper",
                "dasha_year_duration": _dyd_effective,
                "combustion_rule": _DEFAULT_COMBUSTION_RULE,
                "tithi_end_method": _DEFAULT_TITHI_END_METHOD,
                "effective_swiss_flags": _swiss_info,
                "ephemeris_digests": _installed_info.get("ephemeris_digests", {}),
                "iana_timezone": getattr(args, "iana_timezone", None),
                "now_reference_date": args.now,
                "now_defaulted_to_today": _now_defaulted,
                "native_gender": args.gender,
                "birth": {
                    "name": args.name, "date": args.date, "time": args.time,
                    "lat": place.latitude, "lon": place.longitude, "tz": place.timezone,
                    "place": getattr(place, "name", "") or (args.place or ""),
                    "utc_datetime": (
                        dt.datetime.fromisoformat(f"{args.date}T{args.time if len(args.time.split(':')) == 3 else args.time + ':00'}")
                        - dt.timedelta(hours=float(place.timezone))
                    ).replace(tzinfo=dt.timezone.utc).isoformat(timespec="seconds"),
                },
                "place_resolved": {
                    "name": getattr(place, "name", "") or (args.place or ""),
                    "lat": place.latitude, "lon": place.longitude, "tz": place.timezone,
                    "elevation": getattr(place, "elevation", 0.0),
                },
                "place_resolution": (
                    {"mode": "offline_atlas", "matched": _offline["matched_name"],
                     "state": _offline["state"], "country": _offline["country"],
                     "candidates": _offline["candidates"], "source": _offline["source"]}
                    if (args.place and _offline is not None) else
                    {"mode": "geocoder_or_coordinates"}
                ),
                "julian_day_local": jd,
                "julian_day_ut": jd_ut,
                "julian_day_date_only": getattr(h, "julian_utc", None),
                "sections_computed": (args.sections.split(",") if args.sections
                                      else ("ALL" if args.full else "default")),
            },
            "__legend__": {
                "sign_index": "0=Aries through 11=Pisces.",
                "planet_names": "Named planet maps use Sun through Ketu. Numeric IDs inside raw library arrays are not names.",
                "house_numbers": "Whole-sign houses from the Ascendant; house 1 contains the Ascendant.",
                "nakshatra": "Birth-star names are decoded and pada is 1..4.",
                "dignity": "Dignity covers sign placement only; use planet_flags and strength sections for other conditions.",
                "raw_dashas": "Use decoded dasha sections for lord names. Raw all_dashas arrays retain library numeric IDs.",
                "prediction_texts": "Bundled prediction prose is library text, not computed fact or a substitute for supplied references.",
                "life_span_range": "Longevity brackets and strength tables must never be converted into death predictions.",
                "alt_engines": "Alternative-engine values are crosschecks; Drik values are the default authority.",
                "error_fields": "Unavailable values are marked explicitly; acknowledge and skip them rather than guessing.",
            },
            "__available__": _features(),
            "__notes__": {
                "whole_sign_houses": "House 1 is the Ascendant sign and all houses use whole-sign counting.",
                "dasha_lords": "Use decoded dasha timelines for names and dates; corroborate with raw catalogs only after decoding their IDs.",
                "unknown_values": "An unavailable value is not an absent or negative indication; disclose its effect and do not guess.",
            },
        }

        FAST_FULL_EXCLUDE = {
            "all_dashas", "dasha_decoded", "yogas_all", "varga_transits",
            "running_dashas", "ashtakavarga_deep", "tajaka_deep", "vratha",
            "alt_engines", "prediction", "progressions", "hijri",
        }
        CORE_READING_SECTIONS = [
            "core", "panchanga", "planet_flags", "house_vars", "doshas", "karakas",
            "vargas", "vargas_all", "arudhas", "strengths", "ashtakavarga", "yogas",
            "raja_yogas", "applicability", "dasha", "narayana",
        ]
        if args.sections:
            requested = [s.strip() for s in args.sections.split(",") if s.strip()]
        elif getattr(args, "core_only", False):
            requested = [k for k in CORE_READING_SECTIONS if k in SECTIONS]
        elif getattr(args, "query_profile", None):
            requested = sections_for_query_profile(args.query_profile)
            if args.query_profile == "prashna":
                args.prashna = True


            if not args.transit:
                args.transit = args.now
        elif args.full:
            requested = [k for k, (_, on) in SECTIONS.items()]
        elif args.fast_full:
            requested = [k for k, (_, on) in SECTIONS.items() if k not in FAST_FULL_EXCLUDE]
        else:
            requested = [k for k, (_, on) in SECTIONS.items() if on]


        if not args.experiments:
            requested = [k for k in requested if k != "experiments"]
        if (args.full or args.fast_full) and not args.prashna:
            requested = [k for k in requested if k != "prashna"]
        if (args.full or args.fast_full) and not args.asta_udaya:
            requested = [k for k in requested if k != "asta_udaya"]
        if args.alt_engines and "alt_engines" not in requested:
            requested.append("alt_engines")
        if args.prediction and "prediction" not in requested:
            requested.append("prediction")
        if getattr(args, "prashna", False) and "prashna" not in requested:
            requested.append("prashna")

        _mw = None
        if args.marriage_window:
            try:
                _mw = [int(x.strip()) for x in args.marriage_window.split(",") if x.strip()]
                if len(_mw) != 2:
                    _mw = None
            except Exception:
                _mw = None


        _asta_window = None
        if args.asta_udaya:
            _parts = [p.strip() for p in args.asta_udaya.split(",") if p.strip()]
            if len(_parts) == 2:
                _asta_window = _parts
            if "asta_udaya" not in requested:
                requested.append("asta_udaya")
        if args.transit_search and "progressions" not in requested:
            pass   

        transits_present = None
        _transit_jd = None
        if args.transit:
            td = dt.datetime.strptime(args.transit, "%Y-%m-%d").date()
            try:
                tjd = utils.julian_day_number((td.year, td.month, td.day), (12, 0, 0))
                _transit_jd = tjd
                transits_present = build_transits(env, h, jd, place, planet_positions, tjd,
                                                  compute_conjunctions=args.transit_conjunctions,
                                                  compute_events=not args.transit_no_events)
            except Exception as e:
                transits_present = {"__error__": str(e)}


        jd_now = None
        if args.now:
            nowd = dt.datetime.strptime(args.now, "%Y-%m-%d").date()
            try:
                jd_now = utils.julian_day_number((nowd.year, nowd.month, nowd.day), (12, 0, 0))
            except Exception:
                jd_now = None

        for key in requested:
            builder = SECTIONS.get(key, (None, None))[0]
            if builder is None:
                continue
            try:
                if key == "dasha":
                    doc["dasha"] = build_dhasa(env, h, jd, place, planet_positions, jd_now,
                                               vims_opts=_vims_opts,
                                               dasha_duration_type=_dyd_enum,
                                               running_depth=args.running_depth,
                                               sandhi_percent=args.sandhi_percent,
                                               entry_charts=args.entry_charts)
                elif key == "narayana":
                    doc["narayana"] = build_narayana(env, h, jd, place, planet_positions, jd_now,
                                                     max_level=args.narayana_depth)
                elif key == "tajaka":
                    doc["tajaka"] = build_tajaka(env, h, jd, place, jd_now, annual_year=args.annual_year)
                elif key == "tajaka_deep":
                    env["_sixty_hour_count"] = args.sixty_hour_count
                    doc["tajaka_deep"] = build_tajaka_deep(env, h, jd, place, planet_positions, jd_now,
                                                           annual_year=args.annual_year,
                                                           tajaka_month=args.tajaka_month)
                elif key == "vargas_all" and selected_vargas is not None:
                    doc[key] = build_vargas(env, h, jd, place, planet_positions, selected_vargas, label_varga_factors=True)
                elif key == "all_dashas" and selected_dashas is not None:
                    doc[key] = _cached_all_dashas(env, h, jd, place, planet_positions, selected_dashas)
                elif key == "dasha_decoded" and selected_dashas is not None:
                    raw = _cached_all_dashas(env, h, jd, place, planet_positions, selected_dashas)
                    doc[key] = build_dasha_decoded(env, h, jd, place, planet_positions, raw=raw)
                elif key == "running_dashas":
                    doc["running_dashas"] = build_running_dashas(env, h, jd, place, jd_now,
                                                                 level_index=args.running_depth, systems=selected_dashas)
                elif key == "arudhas":
                    doc[key] = build_arudhas_and_specials(env, h, jd, place, planet_positions,
                                                         arudha_base=args.arudha_base)
                elif key == "varga_transits":
                    if transits_present is not None:
                        doc["varga_transits"] = build_varga_transits(env, h, jd, place, _transit_jd,
                                                                     planet_positions,
                                                                     division=args.varga_division)
                    else:
                        doc["varga_transits"] = {"__note__": "requires --transit YYYY-MM-DD"}
                elif key == "prashna":
                    doc["prashna"] = build_prashna(
                        env, h, jd, place, planet_positions,
                        number=getattr(args, "prashna_number", None),
                        system=getattr(args, "prashna_system", "kp249"),
                        query_house=getattr(args, "query_house", None))
                elif key == "remedies":
                    doc["remedies"] = build_remedies(env, h, jd, place, planet_positions, jd_now)
                elif key == "progressions":
                    doc["progressions"] = build_progressions(env, h, jd, place,
                                                              planet_positions, jd_now)
                elif key == "asta_udaya":
                    if _asta_window:
                        doc["asta_udaya"] = build_asta_udaya(
                            env, h, jd, place, jd_now=jd_now,
                            window_start=_asta_window[0], window_end=_asta_window[1])
                    else:
                        doc["asta_udaya"] = {"__note__": "requires --asta-udaya FROM,TO"}
                elif key == "experiments":
                    if args.experiments:
                        doc["experiments"] = build_experiments(env, h, jd, place, planet_positions,
                                                               marriage_window=_mw,
                                                               deep=args.experiments_deep)
                    else:
                        doc["experiments"] = {"__note__": "requires --experiments flag"}
                else:
                    doc[key] = builder(h, jd, place, planet_positions, env)
            except Exception as e:
                doc[key] = {"__error__": str(e)}

        if transits_present is not None:
            doc["transits"] = transits_present


        if args.fine_dasha:
            win = [w.strip() for w in args.fine_dasha.split(",") if w.strip()]
            if len(win) == 2:
                try:
                    doc["fine_dasha"] = build_fine_dhasa(
                        env, h, jd, place, jd_now=jd_now,
                        window_start=win[0], window_end=win[1],
                        max_depth=args.max_depth,
                        step_days=0.5 if args.max_depth >= 5 else 1.0,
                        sandhi_percent=args.sandhi_percent,
                        vims_opts={**_vims_opts, "dhasa_duration_type": _dyd_enum})
                except Exception as e:
                    doc["fine_dasha"] = {"__error__": str(e)}


        if args.transit_search:
            try:
                _tsf = args.transit_search_from or args.now
                _tsf_date = dt.datetime.strptime(_tsf[:10], "%Y-%m-%d").date()
                _ts_from = utils.julian_day_number(
                    (_tsf_date.year, _tsf_date.month, _tsf_date.day), (0, 0, 0))
                if args.transit_search_to:
                    _tst_date = dt.datetime.strptime(args.transit_search_to[:10], "%Y-%m-%d").date()
                else:
                    _tst_date = _tsf_date + dt.timedelta(days=730)
                _tst_date += dt.timedelta(days=1)
                _ts_to = utils.julian_day_number(
                    (_tst_date.year, _tst_date.month, _tst_date.day), (0, 0, 0))
                doc["transit_search"] = build_transit_search(
                    env, h, jd, place, planet_positions, args.transit_search,
                    _ts_from, _ts_to)
            except Exception as e:
                doc["transit_search"] = {"__error__": str(e)}


        if args.match_date:
            doc["match"] = build_match(
                env, h, jd, place, planet_positions,
                {"date": args.match_date, "time": args.match_time,
                 "lat": args.match_lat, "lon": args.match_lon,


                 "tz": args.match_tz,
                 "place": args.match_place,
                 "gender": args.gender, "match_gender": args.match_gender})


        try:
            doc["verdicts"] = build_verdicts(doc)
        except Exception as e:
            doc["verdicts"] = {"__error__": str(e)}

        # Persist the selection separately from actual output, including
        # flag-gated results. Missing is not a calculated negative.
        requested_outputs = set(requested) | {"verdicts"}
        for flag, section in ((args.transit, "transits"), (args.fine_dasha, "fine_dasha"),
                              (args.transit_search, "transit_search"), (args.match_date, "match")):
            if flag:
                requested_outputs.add(section)
        doc["__computation__"] = {
            "requested_outputs": sorted(requested_outputs),
            "selection_scope": "engine_invocation",
            "varga_factors": selected_vargas,
            "dasha_systems": selected_dashas,
            "reference_date": args.now,
            "transit_date": args.transit,
            "fine_dasha_request": args.fine_dasha,
            "transit_search_specs": args.transit_search,
            "transit_search_from": args.transit_search_from,
            "transit_search_to": args.transit_search_to,
        }

        # Capture full patch provenance BEFORE _restore_compat_patches runs on context exit,
        # including any mid-run patches installed by aayu, alt_engines, or experiments.
        _patch_snapshot = _compat_patch_report()
        doc["__meta__"]["compatibility_patches"] = _patch_snapshot
        for _failed_patch in _patch_snapshot.get("failed", []):
            if not _failed_patch.get("required", True):
                continue
            for _aff_sec in _failed_patch.get("affected_sections", ()):
                if _aff_sec in doc and isinstance(doc[_aff_sec], dict):
                    doc[_aff_sec]["__patch_degraded__"] = {
                        "__error__": (
                            f"Required compatibility patch {_failed_patch['module']}."
                            f"{_failed_patch['attribute']} failed: {_failed_patch['error']}"
                        )
                    }


    if getattr(args, "from_chart", None) and getattr(args, "merge", False):
        raise ValueError("In-place engine merge cannot preserve per-section provenance. Compute a separate snapshot instead.")


    masked_count = 0

    def json_default(obj):
        nonlocal masked_count
        value, ok = _json_coerce(obj)
        if ok:
            return value
        masked_count += 1
        return {"__error__": f"Unsupported output value of type {type(obj).__name__}"}

    # Round-trip once to normalize Python/library-specific types before writing.
    def nonfinite(value):
        return {"__error__": f"Non-finite computed value ({value})"}

    doc = json.loads(json.dumps(doc, default=json_default), parse_constant=nonfinite)
    doc["__meta__"]["serialization_masked_count"] = masked_count

    _err_manifest = []
    def _collect_errors(o, path, current_section):
        if isinstance(o, dict):
            for k, v in o.items():
                sp = f"{path}.{k}" if path else str(k)


                sec = current_section
                if k == "__error__":
                    _err_manifest.append({"section": sec, "path": sp,
                                         "error": str(v)[:160], "code": "computation_failed"})
                else:
                    _collect_errors(v, sp, sec)
        elif isinstance(o, (list, tuple)):
            for i, v in enumerate(o):
                _collect_errors(v, f"{path}[{i}]", current_section)
        elif isinstance(o, str) and o and any(m in o for m in _ERR_STRING_MARKERS):

            _err_manifest.append({"section": current_section, "path": path,
                                  "error": o[:160], "code": "plain_string_error"})
    for _sec in list(doc.keys()):
        if _sec.startswith("__"):
            continue
        _collect_errors(doc[_sec], "", _sec)
    _err_seen = set(); _uniq = []
    for e in _err_manifest:
        k = (e["section"], e["path"], e["error"])
        if k not in _err_seen:
            _err_seen.add(k); _uniq.append(e)
    doc["__errors__"] = _uniq

    doc["__status__"] = {}
    for _sec in [k for k in doc.keys() if not k.startswith("__")]:
        _n = sum(1 for e in _uniq if e["section"] == _sec)
        doc["__status__"][_sec] = {"status": ("ok" if _n == 0 else "error"),
                                   "errors": _n}


    output_parent = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(output_parent, exist_ok=True)
    _tmp_out = args.out + ".tmp"
    with open(_tmp_out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, allow_nan=False)
    os.replace(_tmp_out, args.out)
    print(f"Wrote {args.out}  (sections: {', '.join(doc.keys())})"
          + (f"; {masked_count} value(s) stringified (see __meta__.serialization_masked_count)"
             if masked_count else ""))


if __name__ == "__main__":


    sys.exit(main() or 0)
