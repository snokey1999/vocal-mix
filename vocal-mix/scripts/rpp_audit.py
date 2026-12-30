#!/usr/bin/env python3
"""Read saved REAPER text projects. No hosts, media access, mutations or plug-in decoding."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re



def number(fields, index=0, default=None):
    try:
        x = float(fields[index])
        return x if math.isfinite(x) else default
    except (ValueError, IndexError):
        return default


def first(text):
    text = text.strip()
    if not text:
        return ''
    if text[0] in ('"', "'", '`'):
        return text[1:].split(text[0], 1)[0]
    return text.split()[0]


def leaf(name):
    return name.replace('\\', '/').rsplit('/', 1)[-1]


def take():
    return {'offset_s': 0.0, 'rate': 1.0, 'pitch_st': 0.0, 'sources': [], 'stretch': False}


def audit(file):
    h = hashlib.sha256()
    report = {'project': file.name, 'tracks': [], 'master_fx': [], 'envelopes': [],
              'markers': [], 'ara_chunks': 0, 'tempo_points': 0,
              'limits': 'Saved text only. Verify active takes, automation, FX, routing, media and rendering in host.'}
    stack = []
    tr = it = tk = None
    pending = {}
    with file.open('rb') as f:
        for line_no, binary in enumerate(f, 1):
            h.update(binary)
            line = binary.strip()
            if line_no == 1:
                line = line.removeprefix(b'\xef\xbb\xbf')
            if not line:
                continue
            parent = stack[-1] if stack else ''
            if line == b'>':
                if not stack:
                    raise ValueError('unmatched closing chunk at line %d' % line_no)
                ended = stack.pop()
                if ended == 'TRACK' and stack == ['REAPER_PROJECT']:
                    tr = None
                if ended == 'ITEM':
                    it = tk = None
                if ended in ('FXCHAIN', 'MASTERFXLIST', 'TAKEFX', 'FXCHAIN_REC'):
                    pending = {}
                continue
            if not line.startswith(b'<') and (not parent or parent in ('ARA', 'ARASRC', 'VST', 'JS', 'AU', 'CLAP', 'NOTES')):
                if not parent:
                    raise ValueError('unexpected content outside project')
                continue
            text = line.decode('utf-8')
            words = text.split(maxsplit=1)
            tag = words[0]
            rest = words[1] if len(words) > 1 else ''
            vals = rest.split()
            if tag.startswith('<'):
                name = tag[1:]
                if not stack and (name != 'REAPER_PROJECT' or 'root' in report):
                    raise ValueError('expected one REAPER_PROJECT')
                if not stack:
                    report['root'] = name
                if name == 'TRACK' and parent == 'REAPER_PROJECT':
                    tr = {'index': len(report['tracks'])+1, 'id': first(rest), 'name': '',
                          'items': [], 'fx': [], 'receives': [], 'envelopes': []}
                    report['tracks'].append(tr)
                elif name == 'ITEM' and tr is not None and parent == 'TRACK':
                    tk = take()
                    it = {'item': len(tr['items'])+1, 'takes': [tk], 'loop': None}
                    tr['items'].append(it)
                elif name == 'TAKE' and it is not None:
                    tk = take()
                    it['takes'].append(tk)
                elif name == 'SOURCE' and tk is not None:
                    tk['sources'].append({'type': first(rest)})
                elif name in ('VST','JS','AU','CLAP','DX','LV2','VIDEO_EFFECT','CONTAINER'):
                    fx = {'kind': name, 'name': first(rest), 'chain': parent, **pending}
                    pending = {}
                    (tr['fx'] if tr is not None else report['master_fx']).append(fx)
                elif name in ('ARA', 'ARASRC'):
                    report['ara_chunks'] += 1
                elif 'ENV' in name and not name.startswith('ENVIRONMENT'):
                    (tr if tr is not None else report)['envelopes'].append(name)
                stack.append(name)
                continue
            if parent == 'REAPER_PROJECT':
                if tag in ('TEMPO','SAMPLERATE','PROJOFFS','RENDER_RANGE','RENDER_FMT','RENDER_DITHER','RENDER_TRIM','MASTER_NCH','MASTER_FX'):
                    report[tag.lower()+'_raw'] = rest
                elif tag in ('RENDER_FILE','RENDER_PATTERN'):
                    report[tag.lower()] = leaf(first(rest))
                elif tag == 'MARKER':
                    report['markers'].append({'id': first(rest), 'seconds': number(vals, 1)})
            elif parent == 'TEMPOENVEX' and tag == 'PT':
                report['tempo_points'] += 1
            elif parent in ('FXCHAIN','MASTERFXLIST','TAKEFX','FXCHAIN_REC','CONTAINER') and tag == 'BYPASS':
                pending = {'bypass_raw': rest}
            elif tr is not None and parent == 'TRACK':
                if tag == 'NAME':
                    tr['name'] = first(rest)
                elif tag == 'VOLPAN':
                    gain = number(vals)
                    tr['fader_db'] = round(20*math.log10(gain), 3) if gain and gain > 0 else None
                    tr['gain'] = gain
                    pan = number(vals, 1)
                    tr['pan_percent'] = None if pan is None else round(100*pan, 5)
                elif tag in ('MUTESOLO','MAINSEND','NCHAN','FX','PANMODE','ISBUS','AUTOMODE','TRACKID'):
                    tr['fx_enabled' if tag=='FX' else tag.lower()] = rest
                elif tag == 'AUXRECV':
                    tr['receives'].append({'from_track': int(vals[0])+1, 'raw':rest})
            elif it is not None and parent in ('ITEM','TAKE'):
                if tag == 'TAKE':
                    tk = take()
                    it['takes'].append(tk)
                elif tag in ('POSITION','LENGTH'):
                    it[tag.lower()+'_s'] = number(vals)
                elif tag in ('MUTE','LOOP','FADEIN','FADEOUT','IGUID'):
                    it[tag.lower()] = rest
                elif tag in ('GUID','ARAMOD'):
                    tk[tag.lower()] = rest
                elif tag == 'NAME':
                    tk['name'] = first(rest)
                elif tag == 'SM':
                    tk['stretch'] = True
                elif tag == 'SOFFS':
                    tk['offset_s'] = number(vals)
                elif tag == 'PLAYRATE':
                    tk['rate'] = number(vals)
                    tk['pitch_st'] = number(vals, 2)
            elif tk is not None and parent == 'SOURCE' and tag == 'FILE' and tk['sources']:
                tk['sources'][-1]['file'] = leaf(first(rest))
    if stack or 'root' not in report:
        raise ValueError('missing or truncated project chunks')
    report['sha256'] = h.hexdigest()
    return report


def locate(report, name, seconds):
    # Return all possible occurrences. Never silently select a take, section or loop.
    rows = []
    for tr in report['tracks']:
        for it in tr['items']:
            for tk in it['takes']:
                if not any(src.get('file') == leaf(name) for src in tk['sources']):
                    continue
                row = {'track':tr['index'], 'item':it['item'], 'take':tk.get('guid'),
                       'item_mute':it.get('mute'), 'track_mutesolo':tr.get('mutesolo')}
                a, length = it.get('position_s'), it.get('length_s')
                off, rate = tk['offset_s'], tk['rate']
                if (None in (a, length, off, rate) or rate <= 0 or len(it['takes']) != 1 or
                    tk['stretch'] or it['loop'] != '0' or len(tk['sources']) != 1 or
                    tk['sources'][0]['type'] not in ('WAVE','MP3','FLAC','AIFF','VORBIS','OPUS')):
                    row['status'] = 'manual: check source, loop, warp or active take'
                else:
                    t = a + (seconds-off)/rate
                    row['status'] = 'candidate' if a <= t < a+length else 'outside item'
                    if row['status'] == 'candidate':
                        row['project_s'] = round(t, 7)
                rows.append(row)
    return rows


def rate_gate(data, hardware, shared=None):
    """Compare a declared project clock with explicit observations, never open a device."""
    vals = data.get('samplerate_raw','').split()
    project = number(vals)
    explicit = number(vals,1) == 1
    reason = []
    if not explicit or project is None or project < 1000:
        reason.append('project rate unspecified, inherited or not enforced')
    if hardware in ('unknown', 'disconnected', None):
        reason.append('live device rate not verified' if hardware != 'disconnected' else 'device disconnected')
    else:
        hardware = int(hardware)
        if hardware < 1000:
            raise ValueError('pass a live device rate in Hz, unknown, or disconnected')
        if explicit and project and project != hardware:
            reason.append('project and hardware rates differ')
        if shared is not None and shared != hardware:
            reason.append('shared playback and hardware rates differ')
    return {'state': 'hold' if reason else 'rates_match_only', 'reasons':reason,
            'project_hz':project, 'explicit':explicit, 'reported_device':hardware,
            'reported_shared_hz':shared, 'device_access':False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('project', type=Path)
    p.add_argument('--locate', nargs=2, metavar=('MEDIA_BASENAME','SOURCE_SECONDS'))
    p.add_argument('--wings', nargs='+', type=int, help='one-based harmony track numbers')
    p.add_argument('--min-pan', type=float, help='absolute percent, not degrees')
    p.add_argument('--device-rate', help='observed live Hz, unknown or disconnected; hold exits 3')
    p.add_argument('--system-rate', type=int, help='observed shared-mode Hz, not a substitute for hardware')
    args = p.parse_args()
    try:
        data = audit(args.project)
        data['sample_rate_preflight'] = rate_gate(data,args.device_rate,args.system_rate)
        if args.locate:
            media, sec = args.locate
            if not (0 <= float(sec) < math.inf):
                p.error('invalid source seconds')
            data['occurrences'] = locate(data, media, float(sec))
        if args.wings or args.min_pan is not None:
            if not args.wings or args.min_pan is None or not 0 <= args.min_pan <= 100:
                p.error('provide --wings and --min-pan 0..100 together')
            data['static_pan_only'] = []
            for i in args.wings:
                if not 1 <= i <= len(data['tracks']):
                    p.error('missing track %d' % i)
                t = data['tracks'][i-1]
                pan = t.get('pan_percent')
                status = ('verify in host' if pan is None or t.get('panmode') not in ('0','3','5') or
                          any('PAN' in tag or 'WIDTH' in tag for tag in t['envelopes']) else
                          'below limit' if abs(pan) < args.min_pan else 'static only: in range')
                data['static_pan_only'].append({'track':i,'percent':pan,'status':status})
        print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
        if (args.device_rate is not None or args.system_rate is not None) and data['sample_rate_preflight']['state'] == 'hold':
            raise SystemExit(3)
    except (OSError, ValueError, IndexError) as e:
        p.error(str(e))


if __name__ == '__main__':
    main()
