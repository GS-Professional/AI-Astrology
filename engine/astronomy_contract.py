"""Observe actual core ephemeris calls and compute polar whole-sign angles."""
from contextlib import contextmanager
from math import isfinite


@contextmanager
def trace_calc_ut(swe):
    """Trace the actual calls, not a separately calculated diagnostic Sun.

    Caller must own the engine configuration lock. Restore even on failure.
    Only this explicitly scoped computation is certified by the trace.
    """
    calls = []
    original = swe.calc_ut

    def observed(jd, body, flags=swe.FLG_SWIEPH | swe.FLG_SPEED):
        result = original(jd, body, flags)
        calls.append((float(jd), int(body), int(flags), int(result[1])))
        return result

    swe.calc_ut = observed
    try:
        yield calls
    finally:
        swe.calc_ut = original


def summarize_core_trace(swe, calls, jd_ut, *, node_id, sidereal=True):
    required = set(range(swe.SUN, swe.SATURN + 1)) | {node_id}
    observed = {}
    for jd, body, request, returned in calls:
        if abs(jd - jd_ut) > 1e-6 or body not in required:
            continue
        observed.setdefault(body, set()).add((request, returned))
    missing = sorted(required - observed.keys())
    modes = sorted({pair for pairs in observed.values() for pair in pairs})
    returns = [ret for _, ret in modes]
    # A node is calculated mathematically, not interpolated from a planetary
    # ephemeris file. Keep its flags but require SWIEPH for physical planets.
    physical = [ret for body, pairs in observed.items() if body != node_id
                for _, ret in pairs]
    active = bool(physical) and all(r & swe.FLG_SWIEPH and not r & swe.FLG_MOSEPH for r in physical)
    sidereal_ok = bool(returns) and all(bool(r & swe.FLG_SIDEREAL) == sidereal for r in returns)
    return {
        "scope": "charts.rasi_chart at natal UT only; other techniques not certified",
        "observation": "actual_calc_ut_calls",
        "verified": not missing and active and sidereal_ok,
        "requested_flags": modes[0][0] if len(modes) == 1 else None,
        "returned_flags": modes[0][1] if len(modes) == 1 else None,
        "observed_modes": [{"requested_flags": a, "returned_flags": b} for a,b in modes],
        "by_swiss_body": {str(body): [{"requested_flags": a, "returned_flags": b}
                                     for a,b in sorted(pairs)] for body,pairs in sorted(observed.items())},
        "missing_swiss_bodies": missing,
        "swieph_ephemeris_active": active,
        "moshier_fallback": any(r & swe.FLG_MOSEPH for r in physical),
        "sidereal_active": bool(returns) and all(r & swe.FLG_SIDEREAL for r in returns),
        "call_count": len(calls),
    }


def whole_sign_ascendant(swe, jd_local, latitude, longitude, offset_hours, *, sidereal=True):
    """Swiss angle, at the exact local instant converted once to UT."""
    if not all(isfinite(v) for v in (jd_local, latitude, longitude, offset_hours)) or abs(latitude) >= 90:
        raise ValueError("Whole-sign ascendant unavailable at the geographic pole or invalid coordinates.")
    flags = swe.FLG_SIDEREAL if sidereal else 0
    _, angles = swe.houses_ex(jd_local - offset_hours / 24.0, latitude, longitude, b"W", flags)
    angle = float(angles[0])
    if not isfinite(angle):
        raise ValueError("Swiss Ephemeris returned an invalid ascendant.")
    return angle % 360.0


def whole_sign_ascendant_speed(swe, jd_local, latitude, longitude, offset_hours, *, sidereal=True):
    """Numerical central derivative in degrees per day, not sidereal rotation.

    A discontinuity or ill-conditioned result is unavailable, not an invented
    constant speed. Compare two scales to detect the unstable derivative.
    """
    def derivative(seconds):
        delta = seconds / 86400.0
        args = (latitude, longitude, offset_hours)
        a = whole_sign_ascendant(swe, jd_local - delta, *args, sidereal=sidereal)
        b = whole_sign_ascendant(swe, jd_local + delta, *args, sidereal=sidereal)
        return ((b - a + 180.0) % 360.0 - 180.0) / (2 * delta)
    coarse, fine = derivative(2.0), derivative(1.0)
    if not isfinite(fine) or abs(coarse - fine) > max(0.05, abs(fine) * 0.005):
        raise ValueError("Ascendant speed unavailable near a discontinuity.")
    return fine
