#!/usr/bin/env python3
"""Local note timing, dry-vocal nucleus comparison and wet impulse diagnostics. No source edits."""
import argparse
import json
import math
import re
from pathlib import Path


def positive(value):
    x = float(value)
    if not 0 < x < math.inf:
        raise argparse.ArgumentTypeError('expected finite positive value')
    return x


def division(bpm, note):
    m = re.fullmatch(r'1/(1|2|4|8|16|32|64|128)([DT]?)', note.upper())
    if not m:
        raise ValueError('use a division such as 1/8, 1/8D or 1/8T')
    ms = 60000/bpm * 4/int(m[1]) * {'':1, 'D':1.5, 'T':2/3}[m[2]]
    return {'quarter_bpm':bpm, 'note':note, 'interval_ms':round(ms,4),
            'nominal_4_arrivals_ms':[round(k*ms,4) for k in range(1,5)]}


def excerpt(path, a, b, pad=0):
    import numpy as np
    import soundfile as sf
    if not (0 <= a < b < math.inf) or b-a > 30:
        raise ValueError('select 0..30 seconds within the file')
    with sf.SoundFile(path) as f:
        rate = f.samplerate
        lo,hi = max(0, round((a-pad)*rate)), min(f.frames,round((b+pad)*rate))
        if round(b*rate)>f.frames or lo>=hi:
            raise ValueError('interval outside file')
        f.seek(lo)
        x = f.read(hi-lo, always_2d=True)
    if not np.isfinite(x).all() or len(x)!=hi-lo:
        raise ValueError('bad or partial samples')
    return x,rate,lo/rate


def nucleus(path, settings):
    import numpy as np
    import parselmouth as pm
    a,b = settings.start,settings.end
    x,rate,offset = excerpt(path,a,b,.08)
    channel = settings.channel or 1
    if x.shape[1]!=1 and settings.channel is None:
        raise ValueError('select an isolated monophonic channel explicitly with --channel (1-based)')
    if not 1<=channel<=x.shape[1]:
        raise ValueError('missing channel')
    x = x[:,channel-1].copy()
    q = settings.target_hz
    floor, ceiling = settings.floor,settings.ceiling
    if not 0 < floor < q < ceiling < rate/2:
        raise ValueError('expected floor < target < ceiling < Nyquist')
    if np.max(np.abs(x))<1e-8:
        return {'status':'no signal'}
    obj = pm.Sound(x,sampling_frequency=rate).to_pitch_ac(time_step=.005, pitch_floor=floor, pitch_ceiling=ceiling)
    t = obj.xs()+offset
    hz = obj.selected_array['frequency']
    strength = obj.selected_array['strength']
    region = (t>=a)&(t<b)
    valid = region & (hz>0) & (strength>=.55)
    n = int(valid.sum())
    coverage = n/max(1, int(region.sum()))
    result = {'measured_frames':n,'voiced_fraction':round(coverage,3),'status':'review'}
    if n<8 or coverage<.60:
        result['status']='low confidence: no pitch conclusion'
        return result
    cents = 1200*np.log2(hz[valid]/q)
    low,mid,high = np.percentile(cents,[10,50,90])
    result.update(p10_ct=round(float(low),2), median_ct=round(float(mid),2),
                  p90_ct=round(float(high),2), span_ct=round(float(high-low),2),
                  first_to_last_quarter_ct=round(float(np.median(cents[-(n//4):])-np.median(cents[:n//4])),2))
    if np.max(np.abs(cents))>700 or high-low>300:
        result['status']='check octave, transition, note target or contamination'
    return result


def taps(args):
    import numpy as np
    x,sr,start = excerpt(args.wet,args.at,args.at+args.window)
    if x.shape[1] not in (1,2):
        raise ValueError('expected a mono/stereo isolated impulse return')
    channels=[]
    for v in x.T:
        y = np.abs(v)
        hits = np.flatnonzero(y>=10**(args.threshold_db/20))
        groups = np.split(hits, np.flatnonzero(np.diff(hits)>sr*args.gap_ms/1000)+1)
        events=[]
        for group in groups[:24]:
            if group.size:
                i = group[np.argmax(y[group])]
                events.append({'peak_ms':round(float(1000*(start+i/sr-args.at)),3),
                               'dbfs':round(float(20*np.log10(y[i])),2)})
        channels.append(events)
    return {'channel_peaks':channels,'status':'review distinct impulse groups' if any(channels) else 'no detected taps'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode', required=True)
    beat = sub.add_parser('beat')
    beat.add_argument('bpm', type=positive)
    beat.add_argument('notes',nargs='+')
    pitch = sub.add_parser('pitch')
    pitch.add_argument('before', type=Path)
    pitch.add_argument('--after', type=Path)
    pitch.add_argument('--start',type=float,required=True)
    pitch.add_argument('--end',type=float,required=True)
    pitch.add_argument('--target-hz',type=positive,required=True)
    pitch.add_argument('--floor',type=positive,default=60)
    pitch.add_argument('--ceiling',type=positive,default=900)
    pitch.add_argument('--channel',type=int)
    pulse = sub.add_parser('taps')
    pulse.add_argument('wet',type=Path)
    pulse.add_argument('--at',type=float,required=True)
    pulse.add_argument('--window',type=positive,default=2)
    pulse.add_argument('--threshold-db',type=float,default=-65)
    pulse.add_argument('--gap-ms',type=positive,default=15)
    args = p.parse_args()
    try:
        if args.mode=='beat':
            result = [division(args.bpm, n) for n in args.notes]
        elif args.mode=='pitch':
            result = {'file_seconds':[args.start,args.end], 'target_hz':args.target_hz,
                      'estimator':'Praat AC, not a Melodyne readout', 'before':nucleus(args.before,args)}
            if args.after:
                result['after']=nucleus(args.after,args)
        else:
            if not -200<=args.threshold_db<=0:
                raise ValueError('threshold must be -200..0 dBFS')
            result = taps(args)
        print(json.dumps(result,indent=2,allow_nan=False))
    except (ImportError,RuntimeError,ValueError,OverflowError,OSError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    main()
