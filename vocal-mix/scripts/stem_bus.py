#!/usr/bin/env python3
"""Audit or print an explicitly approved static/automated stereo sum of aligned stems. No devices."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path

from intake import AUDIO, inventory, linked


def check(condition,text):
    if not condition: raise ValueError(text)


def num(x,lo,hi):
    check(type(x) in (int,float) and lo<=x<=hi,'invalid numeric control')
    return x


def unique(items):
    obj={}
    for k,v in items:
        check(k not in obj,'duplicate plan field')
        obj[k]=v
    return obj


def identity(p):
    s=p.stat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)


def db(x):
    return round(20*math.log10(x),4) if x>0 else None


def run(a):
    import numpy as np
    import soundfile as sf
    check(not linked(a.plan) and a.plan.is_file() and a.plan.stat().st_size<1048576,'choose a local plan smaller than 1 MiB')
    doc=json.loads(a.plan.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
    check(isinstance(doc,dict) and set(doc)=={'same_origin_confirmed','tracks'} and doc['same_origin_confirmed'] is True,
          'confirm common origin and name every track')
    tracks=doc['tracks'];check(type(tracks) is list and 1<=len(tracks)<=256,'need 1..256 tracks')
    paths=[]
    for item in tracks:
        check(isinstance(item,dict) and set(item)<={'file','db','pan','ride'} and 'file' in item,'unsupported track field')
        s=item['file'];check(isinstance(s,str) and s and not any(c in s for c in ('/','\\',':','\0')) and Path(s).suffix.lower() in AUDIO,'use plain sibling media filenames')
        path=a.plan.parent/s
        check(not linked(path) and path.is_file(),'missing or linked source')
        paths.append(path)
    allfiles=paths+([a.reference] if a.reference else [])
    check(not any(linked(p) or not p.is_file() for p in allfiles),'linked or missing input')
    ids=[identity(p) for p in allfiles]
    check(len({(i[0],i[1]) if i[1] else p.resolve() for p,i in zip(allfiles,ids)})==len(ids),'duplicate stem or reference in sum')
    inv=inventory(allfiles)
    check(not inv['issues'],'; '.join(inv['issues']))
    meta=inv['media']; rate=meta[0]['rate']; total=meta[0]['frames']
    if a.output:
        check(a.output.suffix.lower()=='.wav' and not a.output.exists() and not a.output.is_symlink(),'new WAV path required')
        check(total*8<2**32-65536,'too large for WAV; use a dedicated RF64 workflow')
    if a.reference:check(meta[-1]['channels']==2,'reference must be stereo')
    controls=[]
    for item,m in zip(tracks,meta):
        base=num(item.get('db',0),-150,36)
        if m['channels']==1:
            check('pan' in item,'mono requires explicit pan -100..100')
            angle=(num(item['pan'],-100,100)+100)*math.pi/400
            scale=np.round([math.cos(angle),math.sin(angle)],14)
        else:
            check('pan' not in item,'stereo stays as printed; do not re-pan')
            scale=np.ones(2)
        ride=item.get('ride',[]);check(isinstance(ride,list),'ride requires [time_s, dB] pairs')
        last=-1;times=[];gains=[]
        for pt in ride:
            check(type(pt) is list and len(pt)==2,'ride requires [time_s, dB] pairs')
            t=num(pt[0],0,total/rate);check(t>last,'ride times must increase');last=t
            times.append(t);gains.append(num(pt[1],-100,24))
        controls.append((10**(base/20)*scale,times,gains))

    def mix(w=None):
        peak=power=err=0.0
        with ExitStack() as stack:
            files=[stack.enter_context(sf.SoundFile(p)) for p in allfiles]
            for i in range(0,total,32768):
                k=min(32768,total-i); bus=np.zeros((k,2)); ts=None
                for f,(scale,times,gains) in zip(files,controls):
                    x=f.read(k,always_2d=True)
                    check(len(x)==k and np.isfinite(x).all(),'invalid audio')
                    y=x*scale
                    if times:
                        if ts is None: ts=np.arange(i,i+k)/rate
                        y*=np.power(10,np.interp(ts,times,gains)/20)[:,None]
                    bus+=y
                check(np.isfinite(bus).all(),'invalid sum')
                peak=max(peak,float(np.max(np.abs(bus))))
                power+=float(np.sum(bus*bus))
                if a.reference:
                    ref=files[-1].read(k,always_2d=True)
                    check(len(ref)==k and np.isfinite(ref).all(),'invalid reference')
                    err+=float(np.sum((bus-ref)**2))
                if w is not None:w.write(bus)
        check([identity(p) for p in allfiles]==ids,'media changed; discard any candidate output')
        return peak,power,err
    peak,power,err=mix()
    result={'frames':total,'rate':rate,'track_count':len(tracks),'sample_peak_dbfs':db(peak),
            'rms_dbfs':db(math.sqrt(power/(total*2))),'notes':inv['notes'],'printed':False}
    if a.reference:
        result['exact_null_in_float64']=err==0
        result['residual_rms_dbfs']=db(math.sqrt(err/(2*total)))
    if a.output:
        check(0<peak<1,'silent or full-scale sum; adjust balance explicitly, no automatic limiting')
        with a.output.open('xb') as out:
            with sf.SoundFile(out,'w',samplerate=rate,channels=2,format='WAV',subtype='FLOAT') as w:
                check(mix(w)==(peak,power,err),'inconsistent read; discard candidate')
        check(sf.info(a.output).frames==total,'output length mismatch')
        result['printed']=True;result['format']='stereo float32 intermediate; recheck actual output before release'
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan',type=Path)
    p.add_argument('--reference',type=Path,help='optional aligned stereo file to subtract, never included in the sum')
    p.add_argument('--output',type=Path,help='new stereo float WAV; omit for analysis only')
    try:
        print(json.dumps(run(p.parse_args()),indent=2,ensure_ascii=False,allow_nan=False))
    except (OSError,ImportError,RuntimeError,ValueError,OverflowError,TypeError) as exc:
        p.error(str(exc))
