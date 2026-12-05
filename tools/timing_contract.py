"""Shared, local-time dasha evidence contract. No ephemeris dependencies.

All normalized spans are half-open. An open row establishes its start only.
A negative requires complete, consistent evidence at the requested depth.
"""
from datetime import datetime, timedelta
import hashlib
import json


def digest(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def bound(value, inclusive_day=False):
    if not isinstance(value, str) or not value:
        return None
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return None
        return stamp + timedelta(days=1) if inclusive_day and len(value) == 10 else stamp
    except (ValueError, OverflowError):
        return None


def span(start, end, inclusive_day_end=True):
    lo, hi = bound(start), bound(end, inclusive_day_end)
    return (lo, hi) if lo is not None and hi is not None and lo < hi else None


def positive_depth(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def required_depth(declarations, observed, minimum):
    """Reconcile source-specific requested depths conservatively, not by truncation."""
    valid = {name: value for name, value in declarations.items() if positive_depth(value)}
    invalid = [name for name, value in declarations.items() if not positive_depth(value)]
    return max([minimum, observed, *valid.values()]), valid, invalid


def fact(row, *, system, section, effective_span=None):
    """Project the source into typed leaf and row references; never derive a lord from a sign."""
    path = row['evidence_path']
    if system == 'narayana' and section == 'coarse':
        lords = [row.get('maha_lord'), row.get('antar_lord')]
        signs = [row.get('maha_sign'), row.get('antar_sign')]
        lord_paths = [path + '.maha_lord', path + '.antar_lord']
        sign_paths = [path + '.maha_sign', path + '.antar_sign']
        level = 2
    elif system == 'narayana':
        lords, signs = row.get('lord_chain'), row.get('sign_chain')
        lord_paths = sign_paths = [f'{path}.signs[{i}]' for i in range(len(lords or []))]
        level = row.get('level')
    elif section == 'coarse':
        lords, signs = [row.get('mahadasha'), row.get('antardasha')], []
        lord_paths = [path + '.mahadasha', path + '.antardasha']
        sign_paths, level = [], 2
    else:
        lords, signs = row.get('chain') if section == 'fine' else row.get('lords'), []
        field = 'lords' if 'lords' in row else 'chain'
        lord_paths = [f'{path}.{field}[{i}]' for i in range(len(lords))] if isinstance(lords, (list, tuple)) else []
        sign_paths, level = [], row.get('level')
    lords = list(lords) if isinstance(lords, (list, tuple)) else []
    signs = list(signs) if isinstance(signs, (list, tuple)) else []
    level = level if positive_depth(level) else len(lords)
    # An overlong chain cannot establish positions outside its declared level.
    lords, signs = lords[:level], signs[:level]
    bounds = effective_span or span(row.get('start'), row.get('end'), not bool(row.get('end_evidence_path')))
    start = bound(row.get('start'))
    return {'system': system, 'row_path': path, 'level': level,
            'lords': lords, 'signs': signs, 'lord_paths': lord_paths[:level], 'sign_paths': sign_paths[:level],
            'start': bounds[0].isoformat() if bounds else start.isoformat() if start else None,
            'end': bounds[1].isoformat() if bounds else None,
            'start_only': bool(not bounds and not row.get('end') and start),
            'end_path': row.get('end_evidence_path') or (path + '.end' if row.get('end') else None),
            'variant': row.get('variant') or row.get('profile_id') or None}


def assess(facts, start, end, depth, *, lords=(), level=None, chain=None, identity='lord', quantifier='any'):
    """Assess an existential or whole-window predicate over independent source rows.

    A complete chain at level N establishes its ancestors. At each segment,
    disagreement in any relevant ancestor invalidates the dependent judgment.
    Distinct successive chains are not conflicts. Duplicate facts do not vote.
    """
    if identity not in ('lord', 'sign') or quantifier not in ('any', 'whole'):
        raise ValueError('identity must be lord|sign and quantifier any|whole')
    if level is not None and not positive_depth(level):
        raise ValueError('level must be a positive integer')
    if chain is not None and (not isinstance(chain, (list, tuple)) or not chain or
                              any(not isinstance(v, str) or not v for v in chain)):
        raise ValueError('chain must be a nonempty ordered list')
    if chain is not None and (lords or level is not None):
        raise ValueError('chain cannot be combined with lords or level')
    target_depth = len(chain) if chain is not None else level or depth
    query = span(start, end)
    field = 'lords' if identity == 'lord' else 'signs'
    pointer_field = 'lord_paths' if identity == 'lord' else 'sign_paths'
    if isinstance(lords, str) or any(not isinstance(v, str) or not v for v in lords):
        raise ValueError('lords must be a sequence of names')
    wanted = set(lords)
    valid = []
    points = []
    if query:
        for f in facts:
            bounds = span(f.get('start'), f.get('end'), False)
            if bounds and bounds[0] < query[1] and query[0] < bounds[1]:
                valid.append((max(query[0], bounds[0]), min(query[1], bounds[1]), f))
            elif f.get('start_only'):
                stamp = bound(f.get('start'))
                if stamp is not None and query[0] <= stamp < query[1]:
                    points.append((stamp, f))
    observed = max([0] + [f['level'] for _, _, f in valid] + [f['level'] for _, f in points])
    matches, checked, conflicts = [], [], []
    active_names = set()
    proven = None
    full_match = bool(query)
    any_match = False
    full_known = bool(query)

    def inspect(rows, lo, hi, point=False):
        nonlocal proven, full_match, any_match, full_known
        if not point:
            checked.extend(f['row_path'] for f in rows)
        # Only compare shared ancestors, with separate sign and planetary identity.
        # Unknown values are not disagreement; different explicit variants are alternatives.
        variants = {f['variant'] for f in rows if f['variant'] is not None}
        disagree = len(variants) > 1
        values = {key: {} for key in ('lords', 'signs')}
        for f in rows:
            for key in values:
                for i, val in enumerate(f[key][:target_depth]):
                    if isinstance(val, str) and val.strip():
                        values[key].setdefault(i, set()).add(val)
        disagree |= any(len(names) > 1 for fields in values.values() for names in fields.values())
        if disagree:
            conflicts.append({'start': lo.isoformat(), 'end': hi.isoformat() if hi else None,
                              'paths': sorted({f['row_path'] for f in rows}),
                              'reason': 'incompatible simultaneous chains or variants'})
        known_depth = 0
        # Require a complete source chain, not a mosaic of unrelated partial rows.
        for f in rows:
            n = 0
            for i, val in enumerate(f[field][:target_depth]):
                if not isinstance(val, str) or not val.strip():
                    break
                if f['system'] == 'narayana' and identity == 'lord' and (i >= len(f['signs']) or not f['signs'][i]):
                    break
                n += 1
            known_depth = max(known_depth, n)
        if not point:
            known_depth = 0 if disagree else known_depth
            proven = known_depth if proven is None else min(proven, known_depth)
            full_known &= known_depth >= target_depth
        segment_match = False
        if not disagree:
            for f in rows:
                vals = f[field]
                if chain is not None:
                    indices = list(range(len(chain))) if vals[:len(chain)] == list(chain) else []
                elif level is not None:
                    indices = [level - 1] if len(vals) >= level and vals[level - 1] in wanted else []
                else:
                    indices = [i for i, val in enumerate(vals[:target_depth]) if val in wanted]
                # A claimed lord must be paired with its actual Narayana sign.
                if f['system'] == 'narayana' and identity == 'lord':
                    indices = [i for i in indices if i < len(f['signs']) and f['signs'][i]]
                if not indices:
                    continue
                segment_match = True
                matches.append({'row_path': f['row_path'], 'leaf_paths': [f[pointer_field][i] for i in indices if i < len(f[pointer_field])],
                                'boundary_path': f['end_path'], 'level': f['level'],
                                'chain': vals, 'start': lo.isoformat(), 'end': hi.isoformat() if hi else None,
                                'start_only': point})
            for names in values[field].values():
                active_names.update(names)
        any_match |= segment_match
        if not point:
            full_match &= segment_match

    if query:
        # Sweep over the finite partition induced by exact source boundaries.
        edges = sorted({*query, *(x for a, b, _ in valid for x in (a, b))})
        for lo, hi in zip(edges, edges[1:]):
            inspect([f for a, b, f in valid if a <= lo and hi <= b], lo, hi)
        for stamp, f in points:
            inspect([r for a, b, r in valid if a <= stamp < b] + [r for s, r in points if s == stamp], stamp, None, True)
    variants = {f['variant'] for _, _, f in valid if f['variant'] is not None}
    variants.update(f['variant'] for _, f in points if f['variant'] is not None)
    if len(variants) > 1:
        conflicts.append({'reason': 'multiple explicit variants; select one profile before evaluation',
                          'variants': sorted(variants), 'paths': sorted({f['row_path'] for _, _, f in valid} | {f['row_path'] for _, f in points})})
    if conflicts:
        status = 'unknown'
    elif (any_match if quantifier == 'any' else full_match):
        status = 'met'
    else:
        status = 'failed' if full_known else 'unknown'
    # Stable de-duplication of pointers; a row can cover multiple adjacent segments.
    paths = []
    for m in matches if status == 'met' else []:
        for p in (m['row_path'], *m['leaf_paths'], m['boundary_path']):
            if p and p not in paths:
                paths.append(p)
    if status != 'met':
        paths = sorted(set(checked) | {p for c in conflicts for p in c['paths']})
    return {'status': status, 'paths': paths, 'matches': matches if status == 'met' else [],
            'conflicts': conflicts, 'requested_depth': target_depth, 'available_depth': observed,
            'proven_depth': proven or 0, 'complete': full_known and not conflicts,
            'active_names': sorted(active_names), 'quantifier': quantifier, 'identity': identity}
