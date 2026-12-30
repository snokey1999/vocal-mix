#!/usr/bin/env python3
"""Prepare aligned, level-matched review media locally. Never play, upload, or claim to listen."""
import argparse
import json
import math
from pathlib import Path
import secrets


def require(test, why):
    if not test: raise ValueError(why)


def db(ratio):
    return round(20*math.log10(ratio),3) if ratio>0 else None


def excerpt(path, start, duration):
    with sf.SoundFile(path) as f:
        sr=f.samplerate
        require(f.channels in (1,2) and 8000<=sr<=384000, 'expected mono/stereo audio at a supported rate')
        require(math.isfinite(start) and 0<=start<f.frames/sr,'bad start')
        i,k=round(start*sr),round(duration*sr)
        require(i+k<=f.frames and k<=11520000, 'interval outside file or too large')
        f.seek(i)
        y=f.read(k,always_2d=True)
    require(len(y)==k and np.isfinite(y).all(),'invalid interval')
    require(np.max(np.abs(y))>1e-7,'silent source; check range before comparing')
    return sr,i,y


def rms(y):
    return float(np.sqrt(np.mean(np.square(y))))


def correlation(x,y):
    v=x-x.mean(); w=y-y.mean()
    divisor=rms(v)*rms(w)
    return round(float(np.mean(v*w))/divisor,4) if divisor>1e-14 else None


def diagnostics(x,sr):
    d={'sample_peak_dbfs':db(float(np.max(abs(x)))), 'rms_dbfs':db(rms(x)),
       'channels':x.shape[1], 'dc_by_channel':[round(float(v),7) for v in x.mean(axis=0)]}
    if x.shape[1]!=2: return d
    left,right=x.T; mid=(left+right)*.5; side=(left-right)*.5
    d.update(lr_corr=correlation(left,right),fold_loss_db=db(rms(mid)/rms(x)),
             complete_mono_null=not np.any(mid),mid_dbfs=db(rms(mid)),side_dbfs=db(rms(side)))
    flags=[]
    step=round(sr*.2)
    for i in range(0,len(x)-step+1,step):
        sl=slice(i,i+step);lv=rms(x[sl])
        if lv<1e-5: continue
        ratio=rms(mid[sl])/lv
        if ratio<.5:flags.append(round(i/sr,4))
    d['fold_review_starts_s']=flags
    return d


def chart(xy,rate,labels,output,measurements):
    from PIL import Image,ImageDraw,ImageFont
    width,height=1400,920
    im=Image.new('RGB',(width,height),'#f2f5f6');d=ImageDraw.Draw(im)
    def font(size):
        for name in ('DejaVuSans.ttf','Arial.ttf','LiberationSans-Regular.ttf'):
            try:return ImageFont.truetype(name,size)
            except OSError:pass
        try:return ImageFont.load_default(size=size)
        except TypeError:return ImageFont.load_default()
    big,regular,small=font(29),font(20),font(16)
    ink='#12364b';sub='#3e5568';grid='#d6dfe2'
    def text(x,y,s,f=regular,color=ink):d.text((x,y),s,fill=color,font=f)
    d.rectangle((0,0,width,85),fill=ink)
    text(35,12,'VOCAL MIX    /    A-B review',big,'white')
    text(35,51,'Matched excerpts   |   fixed scales across versions   |   time from excerpt start (s)',small,'#c7e3ec')
    x0,x1=170,1350;w=x1-x0; seconds=len(xy[0])/rate
    joint_peak=max(float(np.max(np.abs(v))) for v in xy)
    n=2**round(math.log2(rate*.046));win=np.hanning(n);hz=np.fft.rfftfreq(n,1/rate)
    low=50;high=min(16000,rate*.46); freqs=np.geomspace(high,low,167)
    ramp=np.array([[10,27,50],[19,67,96],[3,141,148],[169,213,168],[254,201,94],[255,246,220]])
    for k,xx in enumerate(xy):
        y=105+k*385;col=['#187869','#ad5622'][k];d.rounded_rectangle((20,y,1380,y+367),12,fill='white')
        text(42,y+10,labels[k],big,col);text(170,y+15,'L / R waveform    |    shared full height: %.1f dBFS    |    spectrum: channel power, not mono sum'%(db(joint_peak)),small,sub)
        edges=np.linspace(0,len(xx),w+1).astype(int)
        for ch in range(xx.shape[1]):
            yy=y+50+ch*44;cy=yy+22
            text(90,cy-10,'Mono' if xx.shape[1]==1 else ('L','R')[ch],small,sub)
            d.line((x0,cy,x1,cy),fill=grid)
            lo=np.minimum.reduceat(xx[:,ch],edges[:-1]);hi=np.maximum.reduceat(xx[:,ch],edges[:-1])
            for i in range(w):
                d.line((x0+i,cy-20*hi[i]/joint_peak,x0+i,cy-20*lo[i]/joint_peak),fill=col)
        z=np.pad(xx,((n//2,n//2),(0,0)));arr=np.zeros((167,w))
        for j,i in enumerate(edges[:-1]):
            spec=np.abs(np.fft.rfft(z[i:i+n]*win[:,None],axis=0))**2
            amplitude=np.sqrt(spec.mean(axis=1))*(2/win.sum())
            arr[:,j]=np.interp(freqs,hz,amplitude)
        val=np.clip((20*np.log10(np.maximum(1e-8,arr))+90)/90,0,1)*5
        rgb=np.stack([np.interp(val,np.arange(6),c)for c in ramp.T],axis=2).astype('uint8')
        bottom=y+314;im.paste(Image.fromarray(rgb),(x0,bottom-167))
        for h in [100,500,2000,8000,16000]:
            if h<=high:
                pos=bottom-166*math.log(h/low)/math.log(high/low)
                text(51,pos-10,str(h)+' Hz',small,sub)
        for j in range(9):
            xp=x0+w*j/8
            d.line((xp,bottom,xp,bottom+5),fill=sub);text(xp-17,bottom+6,'%.2f'%(j*seconds/8),small,sub)
        intervals=measurements[labels[k]].get('fold_review_starts_s')
        if intervals is not None:
            text(81,y+338,'Mono',small,sub)
            d.rectangle((x0,y+346,x1,y+352),fill=grid)
            for sec in intervals:
                d.rectangle((x0+sec*w/seconds,y+345,x0+min(seconds,sec+.2)*w/seconds,y+353),fill='#e47e18')
    text(37,882,'Log frequency   |   Hann window   |   -90 to 0 dBFS approx.   |   Orange bars: inspect mono fold-down   |   No listening verdict',small,sub)
    im.save(output)


def main(a):
    require(math.isfinite(a.seconds) and .5<=a.seconds<=30,'choose 0.5 to 30 seconds')
    require(not a.out.exists() and not a.out.is_symlink(),'use a new output directory')
    data=[excerpt(a.before,a.start,a.seconds),excerpt(a.after,a.start if a.after_start is None else a.after_start,a.seconds)]
    sr=data[0][0]
    require(sr==data[1][0] and data[0][2].shape==data[1][2].shape,'match excerpt rates and channels first; no implicit conversions')
    if a.graph:
        import PIL.Image
    levels=[]; method='integrated_lufs_estimate'
    if not a.rms:
        try:
            import pyloudnorm as pyln
            meter=pyln.Meter(sr)
            levels=[float(meter.integrated_loudness(t[2]))for t in data]
        except ImportError:
            raise ValueError('install nothing automatically; provide pyloudnorm or request --rms explicitly')
        require(all(math.isfinite(x) for x in levels),'invalid gated loudness; choose an active excerpt')
    else:
        method='rms_dbfs_only';levels=[db(rms(t[2])) for t in data]
    target=min(levels)
    # This is an audition copy. Attenuate only, leave headroom, no compression or mastering.
    trim=min(0.0,min(-4-20*math.log10(np.max(abs(t[2])))-(target-level) for t,level in zip(data,levels)))
    entries=[]; names=['before','after']; labels=['X','Y'] if a.blind else ['A','B']; order=[0,1]
    if a.blind and secrets.randbelow(2):order.reverse()
    for t,lv in zip(data,levels):
        s,first,x=t
        difference=target-lv+trim
        adj=x*10**(difference/20)
        notes=diagnostics(x,sr)
        notes.update(file_start_s=first/s,level=round(lv,4),gain_for_copy_db=round(difference,4))
        entries.append((adj,notes))
    a.out.mkdir(exist_ok=False)
    clips=[]; plot=[];record={'rate':sr,'frames_each':data[0][2].shape[0],'level_method':method,
          'files':{}, 'listening':'pending','visual_inspection':'pending',
          'note':'Metrics use original windows. Review copies alone use attenuation and 5 ms fades. null dB = no energy.'}
    for label,i in zip(labels,order):
        adj,notes=entries[i];record['files'][label]=notes;plot.append(adj);clip=adj.copy()
        edge=round(sr*.005);w=np.sin(np.linspace(0,np.pi/2,edge))**2
        clip[:edge]*=w[:,None];clip[-edge:]*=w[::-1,None]
        sf.write(a.out/(label+'.wav'),clip,sr,subtype='PCM_24');clips.append(clip)
        if clip.shape[1]==2:
            sf.write(a.out/(label+'-mono.wav'),clip.mean(axis=1),sr,subtype='PCM_24')
    if a.blind:
        (a.out/'reveal.txt').write_text('\n'.join(l+' = '+names[i] for l,i in zip(labels,order))+'\n',encoding='utf8')
    gap=np.zeros((round(.5*sr),clips[0].shape[1]))
    sf.write(a.out/'compare.wav',np.concatenate((clips[0],gap,clips[1])),sr,subtype='PCM_24')
    if a.graph: chart(plot,sr,labels,a.out/'compare.png',record['files'])
    (a.out/'review.json').write_text(json.dumps(record,allow_nan=False,indent=2),encoding='utf8')
    print(json.dumps({'labels':labels,'rate':sr,'method':method,'gap_s':.5,'audio_reviewed':False,
                      'graph_created':a.graph,'graph_reviewed':False,'mono_files':clips[0].shape[1]==2}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('before',type=Path);p.add_argument('after',type=Path)
    p.add_argument('--start',type=float,required=True);p.add_argument('--after-start',type=float)
    p.add_argument('--seconds',type=float,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--graph',action='store_true');p.add_argument('--blind',action='store_true')
    p.add_argument('--rms',action='store_true',help='explicit RMS-only compensation instead of LUFS')
    try:
        import numpy as np
        import soundfile as sf
        main(p.parse_args())
    except (ImportError,OSError,ValueError,RuntimeError,OverflowError) as exc:
        p.error(str(exc))
