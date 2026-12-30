#!/usr/bin/env python3
"""Conservative offline gain/format print of a single approved WAV. No compressor or limiter."""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile
from wav_check import measure, meter, need
from intake import linked


def checked(file,expected,executable):
    result=measure(file,expected)
    need(not result['errors'],'invalid, silent or wrong format: '+str(result['errors']))
    result.update(meter(file,executable))
    need(result['true_peak_dbtp'] is not None and result['integrated_lufs'] is not None,'meter unavailable')
    return result


def print_master(a):
    import numpy as np
    import soundfile as sf
    need(a.source.is_file() and not linked(a.source) and a.source.suffix.lower() in ('.wav','.wave','.bwf'),'choose an approved local WAVE')
    need(not a.out.exists() and not a.out.is_symlink() and a.out.suffix.lower()=='.wav','new .wav required')
    need(-80<=a.gain_db<=24 and -70<a.ceiling_dbtp<=0,'invalid gain or ceiling')
    subtype,bits,kind={'float32':('FLOAT',32,'float'),'pcm24':('PCM_24',24,'PCM'),'pcm16':('PCM_16',16,'PCM')}[a.format]
    need((kind=='PCM' and a.dither in ('none','tpdf')) or (kind=='float' and a.dither is None),
         'PCM requires an explicit dither decision; float expects no --dither')
    stat=a.source.stat()
    before=checked(a.source,{},a.ffmpeg)
    need(before['channels'] in (1,2) and not before['warnings'],'inspect multichannel, silent-channel or full-scale source first')
    need(before['integrated_lufs']>-70,'loudness too low for this path')
    need(before['true_peak_dbtp']+a.gain_db<=a.ceiling_dbtp+1e-8,'estimated peak exceeds ceiling; do not force loudness')
    expected={k:before[k] for k in ('rate','channels','frames')}
    expected.update(bits=bits,encoding=kind)
    need(before['frames']*before['channels']*(bits//8)<2**32-65536,'use RF64 workflow')
    gain=10**(a.gain_db/20)
    rng=np.random.default_rng(814725)
    with tempfile.TemporaryDirectory(dir=a.out.parent,prefix='level-check-') as d:
        tmp=Path(d)/'candidate.wav'
        with sf.SoundFile(a.source) as source, sf.SoundFile(tmp,'w',samplerate=before['rate'],channels=before['channels'],subtype=subtype,format='WAV') as sink:
            for x in source.blocks(blocksize=65536,dtype='float64',always_2d=True):
                y=x*gain
                need(np.isfinite(y).all() and np.max(np.abs(y))<1,'peak outside range')
                if kind=='PCM':
                    scale=1<<(bits-1)
                    q=y*scale
                    if a.dither=='tpdf':q+=rng.random(q.shape)-rng.random(q.shape)
                    q=np.rint(q)
                    need(q.min()>-scale and q.max()<scale-1,'quantized samples at full scale')
                    y=q/scale
                sink.write(y)
        after=checked(tmp,expected,a.ffmpeg)
        need(not after['warnings'] and after['true_peak_dbtp']<=a.ceiling_dbtp,'measured peak or channel warning; no delivery')
        now=a.source.stat()
        need((stat.st_mtime_ns,stat.st_size,stat.st_ino)==(now.st_mtime_ns,now.st_size,now.st_ino),'source changed')
        with tmp.open('rb') as src,a.out.open('xb') as dest:
            shutil.copyfileobj(src,dest)
        need(tmp.stat().st_size==a.out.stat().st_size,'incomplete output; do not deliver')
    return {'processing':'linear gain only; no mastering limiter, no sample-rate conversion or metadata copying',
            'gain_db':a.gain_db,'dither':a.dither,'before':before,'after':after,'listening':'pending'}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--gain-db',type=float,required=True);p.add_argument('--ceiling-dbtp',type=float,required=True)
    p.add_argument('--format',choices=('float32','pcm24','pcm16'),required=True)
    p.add_argument('--dither',choices=('none','tpdf'));p.add_argument('--ffmpeg',default='ffmpeg')
    from struct import error as StructError
    from subprocess import TimeoutExpired
    try:
        print(json.dumps(print_master(p.parse_args()),indent=2,allow_nan=False))
    except (OSError,ValueError,RuntimeError,ImportError,TimeoutExpired,StructError,OverflowError) as exc:
        p.error(str(exc))
