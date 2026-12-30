#!/usr/bin/env python3
"""Offline smoke tests on generated fixtures only. No DAW, network or user media."""
import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parent


def run(tool, *args, code=0, text=False):
    proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT/(tool+'.py')), *map(str,args)],
                          capture_output=True, encoding='utf-8', timeout=60)
    if proc.returncode != code:
        raise RuntimeError(f'{tool}: exit {proc.returncode}, expected {code}: {proc.stderr[:250]} {proc.stdout[:250]}')
    if text:
        return proc.stdout
    return json.loads(proc.stdout) if proc.stdout else {}


def check(test, label):
    if not test:
        raise RuntimeError(label)
    print('PASS:', label)


def write(path, data, channels=1, width=2):
    with wave.open(str(path),'wb') as f:
        f.setparams((channels,width,24000,0,'NONE',''))
        f.writeframes(data)


def tone(ct):
    k = 2*math.pi*220*2**(ct/1200)/24000
    return b''.join(struct.pack('<h',round(9000*math.sin(k*i))) for i in range(24000))


def preflight_cases(d, a, b):
    for label in ('Codex 6.3', 'codex6.10', 'gpt-6.3-codex', 'codex-7.0.1'):
        z=run('preflight', 'model', '--active-model', label)
        check(z['status']=='version_ok' and not z['user_consent_granted_by_script'], 'active label: '+label)
    for label in ('Codex 6.2.99', 'GPT-6.3', 'auto', 'Codex 6.3? or 5.9', 'uncodex-7.1'):
        z=run('preflight', 'model', '--active-model', label, code=3)
        check(z['needs_confirmation'] and z['status']=='ask_and_wait', 'wait on: '+label)
    for label,code in [('gpt-6.3-astra',0), ('GPT-6.3 Astra',0), ('gpt-6.2-astra',3), ('custom-6.3',3)]:
        z=run('preflight','model','--codex-session','--active-model',label,code=code)
        check(z['needs_confirmation']==(code==3),'verified session classification: '+label)
    run('preflight', 'model', '--active-model', 'gpt-6.3-astra', code=3)
    z=run('preflight', 'model', code=3)
    check(z['reason']=='unverified' and z['needs_confirmation'], 'no trusted model: ask and stop')
    z=run('preflight', 'tools')
    check(not z['tested'] and not z['devices_opened'], 'discovery is not a runtime test')
    run('intake','--mode','mix',code=3)
    for mode in ('mix','revision'):
        z=run('intake','--mode',mode,'--stems',a,code=3)
        check(z['backing']['basis']=='missing' and 'groups' not in z, 'missing backing blocks '+mode)
    z=run('intake','--mode','mix','--stems',a,'--backing',b)
    check(len(z['groups']['media'])==2 and not z['backing']['content_verified_by_script'], 'explicit backing, file header only')
    run('intake','--mode','mix','--stems',a,'--backing',a,code=2)
    run('intake','--mode','master','--mix',a,'--backing',b,code=2)
    run('intake','--mode','mix','--stems',a,'--backing-in-session',code=2)
    z=run('intake','--mode','revision','--stems',a,'--standalone','vocal-only')
    check(z['backing']['basis']=='vocal-only','standalone vocal revision is not a backing mix')
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        project=Path(tmp)/'test.als'; project.touch()
        z=run('intake','--mode','mix','--project',project,'--backing-in-session')
        check(z['backing']['basis']=='session_declared' and not z['project_candidates'][0]['inspected_in_host'], 'manual session declaration only')


def protection_cases(d, a, b):
    lock=d/'original.json'
    def guard(action, *args, code=0):
        return run('revision_guard', action, '--root', d, *args, code=code)
    cmd=['--manifest', lock, a.name, b.name]
    guard('snapshot', *cmd); guard('snapshot', *cmd, code=2)
    z=guard('verify', *cmd)
    check(z['unchanged']==2 and str(d) not in lock.read_text(encoding='utf8'), 'fingerprint, no absolute paths or overwrite')
    guard('verify', '--manifest', lock, a.name, code=2)
    for bad in ('../B.wav', 'x:B.wav', 'folder/B.wav', 'B.wav'):
        guard('snapshot','--manifest',d/'unexpected.json',b.name,bad,code=2)
    check(not (d/'unexpected.json').exists(),'bad names, duplicates and set changes refused')
    old=b.read_bytes(); b.write_bytes(a.read_bytes())
    z=guard('verify', *cmd, code=3)
    check(z['changed']==[b.name],'same-length concurrent replacement found')
    z=guard('delivery',a.name,b.name,code=1)
    check('same sample data' in z['warnings'][0] and not z['alignment_proven'],'duplicate audio and unknown origin flagged')
    b.rename(d/'renamed.wav')
    z=guard('verify', *cmd, code=3)
    check(z['missing']==[b.name],'missing locked source blocks submission')
    b.write_bytes(old)
    guard('delivery',a.name,b.name,'--frames',24001,code=3)
    edit=d/'revision.wav'; raw=bytearray(a.read_bytes()[44:]); raw[200] ^= 1; raw[398] ^= 1
    write(edit, raw)
    cmp=[a.name,edit.name,'--allow-frames',100,200]
    z=guard('region',*cmp)
    check(z['changed_inside']==2 and z['changed_outside']==0,'exact protection at half-open boundaries')
    raw[400] ^= 1; write(edit,raw)
    z=guard('region',*cmp,code=3)
    check(z['first_outside_frame']==200 and z['changed_outside']==1,'a single frame outside authorisation is found')
    guard('region', *cmp, '--allow-frames',199,260,code=2)
    guard('region', a.name,edit.name,'--allow-frames',0,24000,code=2)
    write(edit,raw[:-2]); guard('region',a.name,edit.name,code=2)
    print('PASS: wrong length, overlapping and unprotected comparisons refused')


def scan_cases(d):
    import numpy as np
    import soundfile as sf
    path=d/'cues.wav'; rate=24000
    x=np.sin(np.arange(4*rate)*2*np.pi*240/rate)*.25
    y=np.c_[x,x]; y[:6000]=0; y[-6000:]=0; y[21600:27600]=0
    y[36000:42000,0]=0; y[45600:50400,1]*=-1; y[71998:72002,1]=1
    sf.write(path,y,rate,subtype='PCM_24')
    z=run('full_scan',path,code=1)
    cues={row['kind']:row for row in z['examples']}
    check(z['frames_checked']==len(x) and z['counts']['internal_quiet']==1 and cues['internal_quiet']['start_s']==.9
          and cues['internal_quiet']['end_s']==1.15,'internal silence spans blocks; leading and trailing silence excluded')
    check(cues['quiet_left']['start_s']==1.5 and cues['mono_loss']['start_s']==1.9, 'one-sided and mono loss cues')
    check(cues['rail']['channel']==2 and cues['rail']['start_frame']==71998 and cues['rail']['end_frame']==72002,
          '24-bit full-scale run coalesced across reads')
    text=run('full_scan',path,'--text',code=1,text=True)
    check('曲中近静音' in text and '未听音' in text and '0.90000' in text,'screen-reader time list')
    y[:]=0; sf.write(path,y,rate,subtype='FLOAT'); z=run('full_scan',path,code=2)
    check(z['silent_channels']==[1,2] and not z['audio_reviewed'] and not z['counts'],'silent print is not a pass')
    y[0,0]=float('nan'); sf.write(path,y,rate,subtype='FLOAT'); run('full_scan',path,code=2)
    y[:,0]=.12; y[0,0]=.5; y[-1,0]=.5; sf.write(path,y,rate,subtype='FLOAT')
    z=run('full_scan',path,code=1)
    check(z['counts']['dc_offset']==1 and z['counts']['hot_end']==1 and z['silent_channels']==[2], 'DC, end risk and silent side')
    sf.write(path,x,rate,subtype='PCM_16'); z=run('full_scan',path)
    check(z['status']=='no_flags' and not z['audio_reviewed'],'clean mono control without listening claim')
    x[6000:12000]=0; x[48000:54000]=0; sf.write(path,x,rate,subtype='PCM_16')
    z=run('full_scan',path,'--limit',1,code=1)
    check(z['counts']['internal_quiet']==2 and z['omitted']==1,'example cap preserves total count')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--audio',action='store_true',help='also check optional pitch and delay estimators')
    p.add_argument('--meter',action='store_true',help='also test FFmpeg on PATH')
    p.add_argument('--review',action='store_true',help='also verify matched excerpts, mono and PNG (optional libraries)')
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix='vocal-mix-') as folder:
        d=Path(folder).resolve()
        a,b,c = d/'元音 A.wav',d/'B.wav',d/'bad.wav'
        write(a,tone(-39)); write(b,tone(3))
        preflight_cases(d, a, b)
        protection_cases(d, a, b)
        if args.audio:
            scan_cases(d)
        z = run('wav_check',a,'--rate',24000,'--bits',16,'--frames',24000,'--channels',1)
        check(z['frames']==24000 and -12<z['sample_peak_dbfs'][0]<-11,'mono PCM and Unicode path')
        z=run('wav_check',a,'--frames',25000,code=2)
        check(bool(z['errors']),'unexpected duration detected')
        c.write_bytes(a.read_bytes()[:-64]);run('wav_check',c,code=2)
        write(c,b'\x00\x00\x80\xff\xff\x7f'*250,channels=2,width=3)
        z=run('wav_check',c,code=1)
        check(z['rail_hits']==[250,250],'truncation and 24-bit rails')
        write(c,bytes(48000));z=run('wav_check',c,code=2)
        check(bool(z['errors']),'empty signal detected')
        source=a.read_bytes()
        ext=struct.pack('<HHIIHHHHI',65534,1,24000,48000,2,16,22,16,4)+bytes.fromhex('0100000000001000800000aa00389b71')
        body=b'WAVEfmt '+struct.pack('<I',len(ext))+ext+source[36:]
        c.write_bytes(b'RIFF'+struct.pack('<I',len(body))+body)
        z=run('wav_check',c);check(z['frames']==24000 and z['bits']==16,'WAVE extensible PCM')
        raw=source[44:]; total=80+len(raw)
        ds=struct.pack('<IQQQI',28,total-8,len(raw),24000,0)
        c.write_bytes(b'RF64'+bytes([255])*4+b'WAVEds64'+ds+source[12:40]+bytes([255])*4+raw)
        z=run('wav_check',c);check(z['frames']==24000 and z['encoding']=='PCM','RF64 sizes and data length')
        write(c,bytes(48000))
        beat=run('vocal_probe','beat',100,'1/8D','1/8T')
        check([q['interval_ms'] for q in beat]==[450,200],'dotted and triplet timing')
        item='''    <ITEM
      POSITION {pos}
      LENGTH 4
      LOOP 0
      SOFFS 1
      PLAYRATE 2 1 0
      <SOURCE WAVE
        FILE "元音 A.wav"
      >
    >
'''
        doc='''<REAPER_PROJECT 0.1
  MASTER_FX 1
  <TRACK
    NAME "Voice B"
    FX 1
    VOLPAN 1 -0.76 -1 -1 1
    PANMODE 3
    <FXCHAIN
      BYPASS 0 0 0
      <JS "test filter" ""
      >
    >
'''+item.format(pos=2)+item.format(pos=9)+item.format(pos=15).replace('LOOP 0','LOOP 1')+'''  >
  <TRACK
    PANMODE 3
    VOLPAN 1 0.05 -1 -1 1
  >
  <TRACK
    PANMODE 3
    VOLPAN 1 0.80 -1 -1 1
    <PANENV2
      PT 2 0 0
    >
  >
>
'''
        session=d/'check.RPP';session.write_text(doc,encoding='utf-8')
        z=run('rpp_audit',session,'--locate',a.name,1.6,'--wings',1,2,3,'--min-pan',55)
        check([x.get('project_s') for x in z['occurrences']]==[2.3,9.3,None], 'repeated items, speed, offset and ambiguous loop')
        check([x['status'] for x in z['static_pan_only']]==['static only: in range','below limit','verify in host'], 'static pan limit vs envelope')
        check(len(z['tracks'][0]['fx'])==1 and session.read_text(encoding='utf-8')==doc, 'saved FX and source integrity')
        session.write_text(doc.replace('  MASTER_FX 1','  SAMPLERATE 48000 1 0'),encoding='utf-8')
        z=run('rpp_audit',session,'--device-rate',44100,'--system-rate',44100,code=3)
        check(z['sample_rate_preflight']['state']=='hold','mismatched device and project blocked')
        z=run('rpp_audit',session,'--device-rate',48000,'--system-rate',48000)
        check(z['sample_rate_preflight']['state']=='rates_match_only','matching rates are not a hardware guarantee')
        run('rpp_audit',session,'--device-rate',48000,'--system-rate',44100,code=3)
        run('rpp_audit',session,'--device-rate','disconnected',code=3)
        run('rpp_audit',session,'--device-rate','unknown',code=3)
        run('rpp_audit',session,'--system-rate',48000,code=3)
        session.write_text(doc.replace('  MASTER_FX 1','  SAMPLERATE 48000 0 0'),encoding='utf-8')
        run('rpp_audit',session,'--device-rate',48000,code=3)
        print('PASS: inherited rate, missing hardware and shared-mode conflicts blocked')
        session.write_text(doc[:-2],encoding='utf-8');run('rpp_audit',session,code=2)
        print('PASS: broken project refused')
        for ext,host in [('.rpp','REAPER'),('.ptx','Pro Tools'),('.song','Studio One'),('.logicx','Logic Pro'),('.cpr','Cubase'),('.als','Ableton Live')]:
            f=d/('demo'+ext)
            if ext=='.logicx': f.mkdir();(f/'hidden.als').touch()
            else:f.touch()
            z=run('intake','--project',f)
            check(len(z['project_candidates'])==1 and host in z['project_candidates'][0]['host_hint'] and not z['devices_opened'],'file hint only: '+host)
        z=run('intake','--project',d,code=1)
        check(len(z['project_candidates'])==7 and z['issues'],'no autoselection, no descent into package')
        z=run('intake','--mode','master','--mix',a)
        run('intake','--mode','master','--mix',a,'--stems',b,code=2)
        run('intake','--mode','master','--project',session,code=2)
        run('intake','--mix',a,'--stems',a,code=2)
        check('groups' not in z and z['print']['media'][0]['channels']==1,'master-only accepts one print; no implicit stems')
        def bwf(path,t):
            src=a.read_bytes(); payload=bytes(338)+struct.pack('<Q',t)+bytes(256)
            out=src[:12]+b'bext'+struct.pack('<I',len(payload))+payload+src[12:]
            path.write_bytes(out[:4]+struct.pack('<I',len(out)-8)+out[8:])
        early,late=d/'early.wav',d/'late.wav';bwf(early,0);bwf(late,2**32+33)
        z=run('intake','--stems',early,late,code=1)
        check(z['groups']['media'][1]['bwf_start_samples']==2**32+33 and 'BWF' in str(z['issues']),'64-bit BWF mismatch')
        z=run('revision_guard','delivery','--root',d,early.name,late.name,code=3)
        check('conflicting bwf_start_samples' in z['issues'],'BWF conflict stops delivery')
        run('revision_guard','region','--root',d,early.name,late.name,code=2)
        z=run('revision_guard','delivery','--root',d,early.name,'--frames',24000,'--channels',1,'--bits',16,'--encoding','PCM')
        check(not z['hold'] and not z['alignment_proven'],'explicit delivery specifications')
        short=d/'short.wav';write(short,tone(0)[:400]);run('intake','--stems',a,short,code=1)
        print('PASS: mismatched handoff lengths detected')
        if args.audio:
            plan=d/'plan.json';mix=d/'sum.wav'
            def save_plan(items):plan.write_text(json.dumps({'same_origin_confirmed':True,'tracks':items}),encoding='utf8')
            save_plan([{'file':a.name,'pan':-100},{'file':b.name,'pan':100,'ride':[[0,-6],[.5,0]]}]);base=a.read_bytes()
            z=run('stem_bus',plan);check(not z['printed'] and not mix.exists(),'stem sum dry-run')
            run('stem_bus',plan,'--output',mix);run('stem_bus',plan,'--output',mix,code=2)
            z=run('stem_bus',plan,'--reference',mix)
            import soundfile as sf
            import numpy as np
            x,r=sf.read(mix);left=sf.read(a)[0];right=sf.read(b)[0]
            check(x.shape==(24000,2) and np.max(abs(x[:,0]-left))<1e-6 and np.max(abs(x[12000:,1]-right[12000:]))<1e-6 and abs(x[10,1]/right[10]-10**(-5.995/20))<.0001 and z['residual_rms_dbfs']<-120,'explicit pan, gain ride and null check')
            for bad in [[{'file':a.name}], [{'file':a.name,'pan':0}]*2,[{'file':'../outside.wav','pan':0}],[{'file':early.name,'pan':0},{'file':late.name,'pan':0}],[{'file':mix.name,'pan':0}]]:
                save_plan(bad);run('stem_bus',plan,code=2)
            save_plan([{'file':a.name,'pan':100,'db':32}]);unsafe=d/'too-loud.wav';run('stem_bus',plan,'--output',unsafe,code=2)
            check(not unsafe.exists() and base==a.read_bytes(),'refuse invalid, duplicated or clipping sums; preserve sources')
        if args.review:
            import numpy as np
            import soundfile as sf
            from PIL import Image
            tone_a=sf.read(a)[0];loud=d/'loud.wav';low=d/'low.wav';out=d/'review'
            sf.write(loud,np.c_[tone_a,tone_a],24000,subtype='FLOAT');sf.write(low,np.c_[tone_a,tone_a]*.5,24000,subtype='FLOAT')
            cmd=['mix_review',loud,low,'--start',0,'--seconds',1,'--out',out,'--graph','--blind']
            meta=run(*cmd);run(*cmd,code=2)
            x,r=sf.read(out/'X.wav');y,r=sf.read(out/'Y.wav');img=Image.open(out/'compare.png');img.verify();img.close()
            check(np.max(abs(x-y))<2e-6 and sf.info(out/'compare.wav').frames==60000 and meta['graph_created'] and not meta['audio_reviewed'] and not meta['graph_reviewed'],'blind matching, image and no fabricated review')
            sf.write(low,np.c_[tone_a,-tone_a],24000,subtype='FLOAT');alt=d/'fold'
            run('mix_review',loud,low,'--start',0,'--seconds',1,'--out',alt,'--rms')
            notes=json.loads((alt/'review.json').read_text())['files']['B']
            check(notes['complete_mono_null'] and notes['lr_corr']==-1 and len(notes['fold_review_starts_s'])==5,'anti-phase cancellation and local timestamps')
            run('mix_review',loud,a,'--start',0,'--seconds',1,'--out',d/'nope',code=2)
            print('PASS: no implicit mono/stereo substitutions')
        if args.audio:
            z=run('vocal_probe','pitch',a,'--after',b,'--target-hz',220,'--start',.2,'--end',.7)
            check(abs(z['before']['median_ct']+39)<2 and abs(z['after']['median_ct']-3)<2,'signed cents before and after')
            z=run('vocal_probe','pitch',c,'--target-hz',220,'--start',.2,'--end',.7)
            check('median_ct' not in z['before'],'no pitch invented for silence')
            pulse=bytearray(24000*4)
            struct.pack_into('<h',pulse,9600*4,8000);struct.pack_into('<h',pulse,16800*4+2,3000)
            write(c,pulse,channels=2)
            z=run('vocal_probe','taps',c,'--at',.1,'--window',.85)
            check([v[0]['peak_ms'] for v in z['channel_peaks']]==[300,600],'stereo impulse timing')
        if args.meter:
            z=run('wav_check',a,'--meter')
            check(-13<z['true_peak_dbtp']<-10 and -20<z['integrated_lufs']<-13,'FFmpeg R128 and true peak')

            z=run('wav_check',a,'--meter','--target-lufs',-7,'--ceiling-dbtp',-6,code=1)
            check(z['linear_gain_plan']['shortfall_lu']>0,'conflicting peak ceiling and target reported')
            if args.audio:
                dest=d/'master.wav';base=a.read_bytes()
                cmd=['master_print',a,'--out',dest,'--ceiling-dbtp',-1,'--format','pcm24','--dither','tpdf','--gain-db']
                run(*cmd,20,code=2);check(not dest.exists(),'master gain refused above ceiling')
                z=run(*cmd,-2);run(*cmd,-2,code=2)
                check(z['after']['bits']==24 and z['after']['frames']==24000 and abs(z['after']['true_peak_dbtp']-z['before']['true_peak_dbtp']+2)<.2 and base==a.read_bytes(),'single-print gain, TPDF, peak recheck and no overwrite')


if __name__=='__main__':
    main()
