#!/usr/bin/env python3
"""Build a code-only Skill ZIP, not an archive of the containing workspace."""
import hashlib
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'vocal-mix'
FILES = {'SKILL.md', 'LICENSE.txt', 'agents/openai.yaml', 'scripts/reaper_mix.lua'}
FILES.update('scripts/' + n + '.py' for n in (
    'full_scan', 'intake', 'master_print', 'mix_review', 'preflight', 'revision_guard',
    'rpp_audit', 'selftest', 'stem_bus', 'vocal_probe', 'wav_check'))
FILES.update('references/' + n + '.md' for n in (
    'checks', 'device-safety', 'hosts', 'mastering', 'mix-space', 'preflight', 'reaper',
    'review', 'scope', 'verification', 'vocal-edit', 'workflow'))


def collect():
    files = {}
    for name in sorted(FILES):
        p = SKILL / name
        if not p.is_file() or p.is_symlink() or p.resolve() != p or p.stat().st_size > 256 * 1024:
            raise ValueError('missing, linked or oversized file: ' + name)
        text = p.read_text(encoding='utf-8')
        if '\0' in text:
            raise ValueError('expected text: ' + name)
        files['vocal-mix/' + name] = text.encode('utf-8')
    if files['vocal-mix/LICENSE.txt'] != (ROOT / 'LICENSE').read_text(encoding='utf-8').encode('utf-8'):
        raise ValueError('license mismatch')
    return files


def main():
    files = collect()
    match = re.search(rb'(?m)^  version: "([0-9]+\.[0-9]+\.[0-9]+)"$', files['vocal-mix/SKILL.md'])
    if not match:
        raise ValueError('missing release version')
    out = ROOT / 'dist'
    out.mkdir(exist_ok=True)
    if out.resolve() != out:
        raise ValueError('unexpected destination')
    archive = out / ('vocal-mix-v' + match[1].decode() + '.zip')
    checksum = archive.with_suffix('.zip.sha256')
    if checksum.exists():
        raise FileExistsError(checksum.name)
    with ZipFile(archive, 'x') as z:
        for name, payload in files.items():
            entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, payload, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(archive) as z:
        if z.namelist() != list(files) or z.testzip() or any(z.read(k) != data for k, data in files.items()):
            raise ValueError('failed archive verification')
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    with checksum.open('x', encoding='ascii', newline='\n') as f:
        print(f'{digest}  {archive.name}', file=f)
    print(f'{archive.name}: {len(files)} files; SHA-256 {digest}')


if __name__ == '__main__':
    main()
