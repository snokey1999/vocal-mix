#!/usr/bin/env python3
"""Explicit local file snapshots, protected WAVE regions and common-range print checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import stat
import struct

from wav_check import header, measure, need

WAVE = {'.wav', '.wave', '.bwf'}
BLOCK = 1024 * 1024


def regular(path, folder=False):
    need('..' not in path.parts and not str(path).startswith(('//', '\\\\')), 'use local, non-traversing paths')
    path = path.absolute()
    for node in (*reversed(path.parents), path):
        st = node.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not getattr(st, 'st_file_attributes', 0) & 0x400,
             'links and reparse points are not accepted')
    need(stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode), 'wrong file type')
    return st


def identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def reserved(name):
    return os.path.isreserved(name) if hasattr(os.path, 'isreserved') else PureWindowsPath(name).is_reserved()


def siblings(root, names):
    regular(root, folder=True)
    need(1 <= len(names) <= 512 and len({n.casefold() for n in names}) == len(names),
         'provide 1..512 distinct filenames')
    for name in names:
        need(name and not any(c in name for c in '/\\:') and not any(ord(c) < 32 for c in name)
             and not name.endswith((' ', '.')) and not reserved(name),
             'use explicit sibling filenames, no directories or devices')
    return [root / name for name in names]


def inspect_set(paths):
    seen, initial = set(), {}
    for path in paths:
        st = regular(path)
        key = (st.st_dev, st.st_ino) if st.st_ino else path.resolve()
        need(key not in seen, 'duplicate source, alias or hard link')
        seen.add(key)
        initial[path] = identity(st)
    return initial


def stable(initial):
    for path, old in initial.items():
        need(identity(regular(path)) == old, 'file changed during check; discard result')


def digest(f, remaining):
    h = hashlib.sha256()
    while remaining:
        block = f.read(min(BLOCK, remaining))
        need(bool(block), 'short read')
        h.update(block)
        remaining -= len(block)
    return h.hexdigest()


def snapshot(paths):
    before = inspect_set(paths)
    rows = {}
    for p in paths:
        size = before[p][2]
        with p.open('rb') as f:
            entry = {'bytes': size, 'sha256': digest(f, size)}
            if p.suffix.lower() in WAVE:
                f.seek(0)
                entry['wave'] = header(f, size)
            rows[p.name] = entry
    stable(before)
    return {'schema': 'vocal-mix/locked-files/1', 'files': rows}


def save(files, out):
    need(out.suffix.lower() == '.json', 'choose a NEW .json file')
    regular(out.parent, folder=True)
    result = snapshot(files)
    with out.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write('\n')
    return {'recorded': len(files), 'audio_modified': False}


def verify(paths, manifest):
    basis = inspect_set([manifest])
    need(manifest.suffix.lower() == '.json' and basis[manifest][2] <= 4 * BLOCK, 'invalid manifest')
    doc = json.loads(manifest.read_text(encoding='utf-8'))
    need(isinstance(doc, dict) and doc.get('schema') == 'vocal-mix/locked-files/1'
         and isinstance(doc.get('files'), dict), 'not a locked-file snapshot')
    original = doc['files']
    # Paths are always the caller's separate allowlist, never read from a JSON file.
    need(set(original) == {p.name for p in paths}, 'name set differs; recheck explicit selections')
    found, missing = [], []
    for p in paths:
        try:
            regular(p)
            found.append(p)
        except FileNotFoundError:
            missing.append(p.name)
    now = snapshot(found)['files']
    stable(basis)
    changed = [key for key in now if original[key] != now[key]]
    return {'missing': missing, 'changed': changed, 'unchanged': len(now) - len(changed),
            'hold': bool(missing or changed)}


def compare(paths, windows):
    initial = inspect_set(paths)
    a, b = paths
    with a.open('rb') as left, b.open('rb') as right:
        info = header(left, initial[a][2])
        need(info == header(right, initial[b][2]), 'WAVE format, length or BWF origin mismatch')
        total, rate = info['frames'], info['rate']
        width = info['channels'] * (info['container_bits'] // 8)
        end = 0
        segments = []
        for lo, hi in sorted(windows):
            need(end <= lo < hi <= total, 'allowed ranges must be disjoint, nonempty and in bounds')
            segments.extend([(end, lo, False), (lo, hi, True)])
            end = hi
        segments.append((end, total, False))
        first, last, changes = None, None, [0, 0]
        protected = sum(hi - lo for lo, hi, allowed in segments if not allowed)
        need(protected > 0, 'no protected frames remain')
        for lo, hi, allowed in segments:
            while lo < hi:
                n = min(BLOCK // width, hi - lo)
                x, y = left.read(n * width), right.read(n * width)
                need(len(x) == len(y) == n * width, 'short read')
                if x != y:
                    for offset in range(0, n * width, width):
                        if x[offset:offset+width] != y[offset:offset+width]:
                            changes[allowed] += 1
                            if not allowed:
                                last = lo + offset // width
                                if first is None:
                                    first = last
                lo += n
    stable(initial)
    return {'rate': rate, 'frames': total, 'protected_frames': protected,
            'changed_inside': changes[1], 'changed_outside': changes[0],
            'first_outside_frame': first, 'last_outside_frame': last,
            'first_outside_s': None if first is None else round(first / rate, 9),
            'hold': bool(changes[0]), 'comparison': 'raw WAVE data frames, not metadata or listening'}


def delivery(paths, args):
    before = inspect_set(paths)
    expected = {key: getattr(args, key) for key in ('rate', 'frames', 'bits', 'channels', 'encoding')}
    rows, seen, issues, warnings = {}, {}, [], []
    for p in paths:
        z = measure(p, expected)
        with p.open('rb') as f:
            h = header(f, before[p][2])
            payload = digest(f, h['frames'] * h['channels'] * (h['container_bits'] // 8))
        key = (h['channels'], h['container_bits'], h['encoding'], payload)
        if key in seen:
            warnings.append(f'{p.name}: same sample data as {seen[key]}; check roles')
        seen[key] = p.name
        rows[p.name] = z
        issues.extend(f'{p.name}: {e}' for e in z['errors'])
        warnings.extend(f'{p.name}: {w}' for w in z['warnings'])
    stable(before)
    for field in ('rate', 'frames', 'bwf_start_samples'):
        unique = {r[field] for r in rows.values()}
        if len(unique - {None}) > 1:
            issues.append(f'conflicting {field}')
        if field == 'bwf_start_samples' and None in unique and len(rows) > 1:
            warnings.append('BWF origin not available for all files; confirm by reference')
    if len({(r['bits'], r['encoding']) for r in rows.values()}) > 1:
        warnings.append('mixed encoding or bit depth: check specifications')
    return {'files': rows, 'issues': issues, 'warnings': warnings, 'hold': bool(issues),
            'alignment_proven': False, 'listened': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('snapshot', 'verify', 'delivery', 'region'):
        p = sub.add_parser(name)
        p.add_argument('--root', type=Path, required=True, help='local directory of explicitly named files')
        p.add_argument('files', nargs=2 if name == 'region' else '+', help='plain filenames in root')
        if name in ('snapshot', 'verify'):
            p.add_argument('--manifest', type=Path, required=True, help='local JSON path, relative to cwd or absolute')
        if name == 'region':
            p.add_argument('--allow-frames', nargs=2, type=int, action='append', default=[],
                           metavar=('START', 'END'), help='zero-based half-open interval, repeatable')
        if name == 'delivery':
            for key in ('rate', 'bits', 'frames', 'channels'):
                p.add_argument('--' + key, type=int)
            p.add_argument('--encoding', choices=('PCM', 'float'))
    a = parser.parse_args()
    try:
        paths = siblings(a.root, a.files)
        if a.action == 'snapshot':
            result = save(paths, a.manifest)
        elif a.action == 'verify':
            result = verify(paths, a.manifest)
        elif a.action == 'region':
            result = compare(paths, a.allow_frames)
        else:
            result = delivery(paths, a)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 3 if result.get('hold') else 1 if result.get('warnings') else 0
    except (OSError, ValueError, struct.error, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    raise SystemExit(main())
