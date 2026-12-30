#!/usr/bin/env python3
"""Full-file check for local RIFF/RF64 WAVE PCM or float. Optional FFmpeg R128."""
import argparse
import json
import math
import re
import struct
import subprocess
import sys
from pathlib import Path


def need(condition, message):
    if not condition:
        raise ValueError(message)


def header(f, size):
    magic, n, kind = struct.unpack('<4sI4s', f.read(12))
    need(kind == b'WAVE' and magic in (b'RIFF', b'RF64'), 'not RIFF/RF64 WAVE')
    end = n+8 if magic == b'RIFF' else size
    need(end == size, 'RIFF size differs from file size; partial or unfinalized render?')
    fmt = data = long_size = bwf = None
    chunks = 0
    while f.tell() < end:
        chunks += 1
        need(chunks <= 100000, 'unusual chunk count')
        tag, length = struct.unpack('<4sI', f.read(8))
        at = f.tell()
        if tag == b'ds64' and magic == b'RF64':
            need(length >= 28 and long_size is None, 'bad or repeated ds64')
            real, long_size = struct.unpack('<QQ', f.read(16))
            need(real+8 == size, 'RF64 size mismatch')
        if tag == b'data' and length == 0xffffffff:
            need(long_size is not None, 'missing ds64')
            length = long_size
        need(at+length <= end, 'chunk extends past end of file')
        if tag == b'bext':
            need(length >= 346 and bwf is None, 'bad or repeated BWF reference')
            f.seek(at+338)
            bwf = struct.unpack('<Q',f.read(8))[0]
        if tag == b'fmt ':
            need(fmt is None and length >= 16, 'invalid/multiple fmt chunks')
            fmt = f.read(min(length, 40))
        if tag == b'data':
            need(data is None, 'multiple data chunks unsupported')
            data = (at, length)
        f.seek(at+length+(length & 1))
    need(fmt and data and data[1], 'missing fmt or empty data')
    need(magic != b'RF64' or long_size is not None, 'missing RF64 length')
    typ, ch, rate, bps, align, width = struct.unpack('<HHIIHH', fmt[:16])
    bits = width
    if typ == 65534:
        need(len(fmt) >= 40 and int.from_bytes(fmt[16:18], 'little') >= 22 and fmt[26:40] == bytes.fromhex('000000001000800000aa00389b71'),
             'unsupported extensible format')
        bits = int.from_bytes(fmt[18:20], 'little') or width
        typ = int.from_bytes(fmt[24:26], 'little')
    need((typ == 1 and width in (8,16,24,32)) or (typ == 3 and width in (32,64)), 'unsupported encoding')
    need(0 < bits <= width and 0 < ch <= 256 and rate > 0 and bps == rate*align and align == ch*(width//8), 'invalid format')
    need(typ != 3 or bits == width, 'invalid float precision')
    need(data[1] % align == 0, 'partial frame at EOF')
    f.seek(data[0])
    return {'bwf_start_samples':bwf, 'encoding': 'PCM' if typ == 1 else 'float', 'channels': ch, 'rate': rate,
            'bits': bits, 'container_bits': width, 'frames': data[1]//align}


def values(data, h):
    width = h['container_bits']
    if h['encoding'] == 'float':
        code = '<f' if width == 32 else '<d'
        for (x,) in struct.iter_unpack(code, data):
            if not math.isfinite(x):
                raise ValueError('NaN/Inf in audio')
            yield x
    elif width == 24:
        for lo, mid, hi in struct.iter_unpack('<BBb', data):
            yield (hi << 16) | (mid << 8) | lo
    elif width == 8:
        for i in data:
            yield i - 128
    else:
        for (i,) in struct.iter_unpack('<h' if width == 16 else '<i', data):
            yield i


def measure(path, expect):
    stat = path.stat()
    with path.open('rb') as f:
        out = header(f, stat.st_size)
        ch = out['channels']
        scale = 1 if out['encoding'] == 'float' else 1 << (out['container_bits']-1)
        high = 1 if scale == 1 else scale - (1 << (out['container_bits']-out['bits']))
        remaining, peaks, rails = out['frames'], [0]*ch, [0]*ch
        block_align = ch*out['container_bits']//8
        while remaining:
            block = min(remaining, max(1, 262144//block_align))
            raw = f.read(block*block_align)
            need(len(raw) == block*block_align, 'short read')
            unpacked = list(values(raw, out))
            for i in range(ch):
                xs = unpacked[i::ch]
                lo, hi = min(xs), max(xs)
                peaks[i] = max(peaks[i], -lo, hi)
                if lo <= -scale or hi >= high:
                    rails[i] += sum(x <= -scale or x >= high for x in xs)
            remaining -= block
    need((stat.st_size, stat.st_mtime_ns)==(path.stat().st_size,path.stat().st_mtime_ns),'file changed during read')
    out['duration_s'] = round(out['frames']/out['rate'], 8)
    out['sample_peak_dbfs'] = [round(20*math.log10(x/scale),4) if x else None for x in peaks]
    out['rail_hits'] = rails
    out['warnings'] = []
    out['errors'] = []
    for k, v in expect.items():
        if v is not None and v != out[k]:
            out['errors'].append('%s expected %s got %s' % (k,v,out[k]))
    if max(peaks)==0:
        out['errors'].append('all channels silent')
    elif min(peaks)==0:
        out['warnings'].append('silent channel(s)')
    if any(rails):
        out['warnings'].append('full-scale samples; inspect true peak and waveform')
    return out


def meter(path, exe):
    cmd = [exe, '-hide_banner', '-nostdin', '-nostats', '-xerror', '-protocol_whitelist','file',
           '-f','wav','-i',str(path.absolute()),'-map','0:a:0','-af','ebur128=peak=true:framelog=verbose','-f','null','-']
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=600)
    text = r.stderr.decode(errors='replace').rsplit('Summary:', 1)[-1]
    need(r.returncode == 0, 'FFmpeg decode or ebur128 failed')
    result = {}
    for name,key in [('I','integrated_lufs'),('LRA','range_lu'),('Peak','true_peak_dbtp')]:
        m = re.search(r'(?m)^\s*'+name+r':\s*([-+\d.]+|[-+]?inf)\s', text)
        need(m is not None, 'incomplete loudness report')
        v = float(m[1])
        result[key] = v if math.isfinite(v) else None
    return result


def linear_plan(lufs, true_peak, target, ceiling):
    if not all(isinstance(x,(float,int)) and math.isfinite(x) for x in (lufs,true_peak,target,ceiling)) or lufs<=-70:
        raise ValueError('no valid loudness and true peak for gain estimate')
    want=target-lufs
    room=ceiling-true_peak
    candidate=min(room,want)
    return {'requested_change_db':round(want,3),'peak_room_db':round(room,3),
            'conservative_gain_db':round(candidate,3),'estimated_lufs':round(lufs+candidate,3),
            'estimated_dbtp':round(true_peak+candidate,3),'shortfall_lu':round(max(0,want-room),3),
            'note':'Estimate only; no processing. Gating, encoding and rounding require a final remeasurement.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('wav', type=Path)
    for field in ('rate','bits','frames','channels'):
        p.add_argument('--'+field, type=int)
    p.add_argument('--encoding', choices=['PCM','float'])
    p.add_argument('--meter', action='store_true')
    p.add_argument('--ffmpeg', default='ffmpeg', help='trusted FFmpeg executable for --meter')
    p.add_argument('--target-lufs',type=float)
    p.add_argument('--ceiling-dbtp',type=float)
    a = p.parse_args()
    plan=a.target_lufs is not None or a.ceiling_dbtp is not None
    if plan and not (a.meter and a.target_lufs is not None and a.ceiling_dbtp is not None and
                     -70<a.target_lufs<=0 and -70<a.ceiling_dbtp<=0):
        p.error('provide --meter plus a valid pair of --target-lufs and --ceiling-dbtp')
    try:
        initial = a.wav.stat()
        out = measure(a.wav, {k: getattr(a, k) for k in ('rate','bits','frames','channels','encoding')})
        if a.meter:
            try:
                out.update(meter(a.wav, a.ffmpeg))
                if plan:
                    out['linear_gain_plan']=linear_plan(out['integrated_lufs'],out['true_peak_dbtp'],a.target_lufs,a.ceiling_dbtp)
                    if out['linear_gain_plan']['shortfall_lu']>0:
                        out['warnings'].append('target loudness and peak ceiling conflict for linear gain')
                if out['true_peak_dbtp'] is not None and out['true_peak_dbtp'] >= 0:
                    out['warnings'].append('true peak at or above 0 dBTP')
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                out['errors'].append('meter unavailable: '+str(exc))
        final = a.wav.stat()
        need((initial.st_mtime_ns, initial.st_size)==(final.st_mtime_ns,final.st_size), 'file changed during verification')
        print(json.dumps(out, indent=2, allow_nan=False))
        return 2 if out['errors'] else 1 if out['warnings'] else 0
    except (ValueError, OSError, struct.error) as exc:
        print(json.dumps({'error': str(exc) or 'broken wave header'}),file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
