"""Lossless, bounded discovery of any JSON snapshot, using RFC 6901 pointers."""
import hashlib
import json
import re


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def escape(token):
    return str(token).replace('~', '~0').replace('/', '~1')


def resolve(document, pointer):
    if not isinstance(pointer, str) or (pointer and not pointer.startswith('/')):
        raise ValueError('invalid_pointer: expected an RFC 6901 JSON pointer (root is empty).')
    node = document
    for part in pointer.split('/')[1:]:
        if re.search(r'~(?![01])', part):
            raise ValueError('invalid_pointer: invalid escape.')
        token = part.replace('~1', '/').replace('~0', '~')
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and re.fullmatch(r'0|[1-9][0-9]*', token) and len(token) < 20 and int(token) < len(node):
            node = node[int(token)]
        else:
            raise ValueError(f'missing_pointer: {pointer!r}')
    return node


def describe(value, pointer):
    if isinstance(value, dict):
        kind = 'object'
    elif isinstance(value, list):
        kind = 'array'
    elif value is None:
        kind = 'null'
    elif isinstance(value, bool):
        kind = 'boolean'
    elif isinstance(value, (int, float)):
        kind = 'number'
    else:
        kind = 'string'
    result = {'pointer': pointer, 'kind': kind, 'bytes': len(canonical_bytes(value))}
    if kind in ('array', 'object'):
        result['children'] = len(value)
    if isinstance(value, dict) and '__error__' in value:
        result['state'] = 'computation_error'
    elif value is None:
        result['state'] = 'null'
    else:
        result['state'] = 'stored'
    return result


def wire_size(value):
    # Same wire format as astro.print_bounded_json, including final newline.
    return len(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8')) + 1


def browse(document, identity, *, pointer='', mode='children', cursor=None, max_bytes=16384, limit=50):
    if not 1024 <= max_bytes <= 2_000_000 or not 1 <= limit <= 1000:
        raise ValueError('invalid_budget: max_bytes 1024..2000000, limit 1..1000 required.')
    if mode not in ('children', 'value'):
        raise ValueError('invalid_mode: children or value required.')
    node = resolve(document, pointer)
    binding = digest({'source': identity, 'pointer': pointer, 'mode': mode, 'limit': limit, 'max_bytes': max_bytes})
    offset = 0
    if cursor is not None:
        m = re.fullmatch(r'([0-9a-f]{64}):([1-9][0-9]{0,18})', cursor)
        if not m or m[1] != binding or mode != 'children':
            raise ValueError('stale_cursor: snapshot, pointer, mode or budgets changed.')
        offset = int(m[2])
    base = {'schema': 'snapshot_browser.v1', 'source_snapshot': identity, 'node': describe(node, pointer)}
    if mode == 'value':
        out = {**base, 'value': node}
        if wire_size(out) > max_bytes:
            raise ValueError('response_budget_exceeded: browse children or increase the explicit budget.')
        return out
    if isinstance(node, dict):
        keys = sorted(node)
    elif isinstance(node, list):
        keys = range(len(node))
    else:
        keys = ()
    count = len(keys)
    if offset and offset >= count:
        raise ValueError('cursor_out_of_range: no children at this offset.')
    out = {**base, 'total_children': count, 'offset': offset, 'entries': []}
    def finish(result, end):
        return {**result, 'returned_children': end-offset, 'complete': end == count,
                'continuation': None if end == count else f'{binding}:{end}'}
    end = offset
    for key in keys[offset:offset+limit]:
        child = describe(node[key], pointer + '/' + escape(key))
        candidate = {**out, 'entries': [*out['entries'], child]}
        if wire_size(finish(candidate, end+1)) > max_bytes:
            break
        out = candidate
        end += 1
    result = finish(out, end)
    if (end == offset and offset < count) or wire_size(result) > max_bytes:
        raise ValueError('response_budget_exceeded: cannot fit one child descriptor; increase budget.')
    return result
