#!/usr/bin/env python3
"""Offline handoff inventory. No DAW, no devices, no opening proprietary sessions."""
import argparse
import json
import struct
from pathlib import Path
from wav_check import header

HOSTS = {'.rpp':'REAPER', '.ptx':'Pro Tools', '.ptf':'Pro Tools (legacy)',
         '.song':'Studio One / Studio Pro', '.project':'possible Studio One Project; confirm',
         '.logicx':'Logic Pro', '.logic':'Logic (legacy)', '.cpr':'Cubase', '.als':'Ableton Live',
         '.npr':'Nuendo', '.flp':'FL Studio', '.bwproject':'Bitwig Studio', '.sesx':'Adobe Audition',
         '.dawproject':'DAWproject interchange', '.aaf':'AAF interchange', '.omf':'OMF interchange'}
AUDIO = {'.wav','.bwf','.wave','.aif','.aiff','.flac','.caf','.mp3','.m4a','.ogg','.opus','.w64'}


def linked(p):
    return p.is_symlink() or bool(getattr(p.lstat(),'st_file_attributes',0) & 0x400)


def candidates(path):
    if linked(path):
        raise ValueError('choose a local file or directory, not a link')
    if path.suffix.lower() in HOSTS or path.is_file():
        items=[path]
    else:
        items=sorted(path.iterdir(),key=lambda x:x.name.casefold())
    return [{'file':p.name, 'host_hint': HOSTS[p.suffix.lower()],
             'kind':'package' if p.is_dir() else 'file', 'inspected_in_host':False}
            for p in items if p.suffix.lower() in HOSTS and not linked(p) and
            (p.is_file() or (p.suffix.lower()=='.logicx' and p.is_dir()))]


def info(p):
    if linked(p) or not p.is_file():
        raise ValueError('media must be a local regular file')
    if p.suffix.lower() in ('.wav','.bwf','.wave'):
        with p.open('rb') as f:
            z=header(f,p.stat().st_size)
    else:
        import soundfile as sf
        with sf.SoundFile(p) as f:
            z={'encoding':f.subtype,'rate':f.samplerate,'channels':f.channels,'frames':f.frames}
    if z['frames']<=0 or z['rate']<=0:
        raise ValueError('missing audio')
    return dict(file=p.name,duration_s=round(z['frames']/z['rate'],7),**z)


def inventory(items):
    z={'media':[], 'issues':[], 'notes':[]}
    issues=z['issues']
    for path in items:
        try:
            item=info(path)
            z['media'].append(item)
            if item['channels'] not in (1,2):
                issues.append(path.name+': needs dedicated multichannel check')
            if path.suffix.lower() in ('.mp3','.m4a','.ogg','.opus'):
                z['notes'].append(path.name+': verify lossy encoding, offset and padding')
        except (OSError, ValueError, RuntimeError, ImportError, struct.error) as exc:
            issues.append(path.name+': '+str(exc))
    rows=z['media']
    if not rows:
        issues.append('no readable media')
    if len({x['rate'] for x in rows})>1:
        issues.append('different sample rates')
    if len({x['frames'] for x in rows})>1:
        issues.append('different frame counts; check common range and tails')
    origins=[x.get('bwf_start_samples') for x in rows]
    if len({x for x in origins if x is not None})>1:
        issues.append('different BWF time references; do not auto-align')
    if len(rows)>1:
        z['notes'].append('Equal lengths or timestamps do not prove alignment. Confirm common origin by reference.')
        if None in origins:
            z['notes'].append('some timestamps unavailable')
        if len({(x['encoding'],x.get('bits')) for x in rows})>1:
            z['notes'].append('mixed encodings or depths; confirm intended processing stages')
    return z


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['audit','mix','revision','master','stem-master','export'],default='audit')
    p.add_argument('--project',type=Path,help='one project or a non-recursive list of candidates')
    p.add_argument('--mix',type=Path,help='approved stereo/mono print or separate reference, never part of the stem sum')
    p.add_argument('--stems',type=Path,nargs='+',help='explicit audio files only')
    music=p.add_mutually_exclusive_group()
    music.add_argument('--backing',type=Path,nargs='+',help='confirmed backing or instrument stems, not reference audio')
    music.add_argument('--backing-in-session',action='store_true',help='only after verifying backing in this session')
    music.add_argument('--standalone',choices=['vocal-only','a-cappella','instrumental','technical-only'],
                       help='only for an explicit independent task, not to bypass missing backing')
    a=p.parse_args()
    mix_job=a.mode in ('mix','revision')
    if not (a.project or a.mix or a.stems or a.backing) and (not mix_job or a.standalone):
        p.error('specify inputs')
    if (a.backing or a.backing_in_session or a.standalone) and not mix_job:
        p.error('backing declarations are for mix or revision only')
    if a.backing_in_session and not a.project: p.error('identify the verified session with --project')
    if a.mode=='master' and (not a.mix or a.project or a.stems):
        p.error('master-only: supply just --mix with the approved print, not tracks or a project')
    if a.mode=='stem-master' and not a.stems: p.error('supply the approved groups with --stems')
    if a.mix and a.mix.suffix.lower() not in AUDIO: p.error('expected an audio print for --mix')
    report={'mode':a.mode,'devices_opened':False,'header_only':True,'issues':[]}
    if mix_job:
        report['backing']={'basis': 'named_files' if a.backing else 'session_declared' if a.backing_in_session
                           else a.standalone or 'missing', 'content_verified_by_script':False}
        if not (a.backing or a.backing_in_session or a.standalone):
            report['issues'].append('Ask for corresponding backing audio or instrument stems before mixing.')
            print(json.dumps(report,indent=2))
            return 3
        if a.backing:
            report['backing']['files']=[x.name for x in a.backing]
    try:
        if a.project:
            hits=candidates(a.project);report['project_candidates']=hits
            if len(hits)!=1: report['issues'].append('no unique session; do not infer the baseline')
        if a.mix:
            report['print']=inventory([a.mix]);report['issues']+=report['print']['issues']
        groups=(a.stems or [])+(a.backing or [])
        if groups:
            if any(x.suffix.lower() not in AUDIO for x in groups): p.error('select audio stems only')
            items=groups+([a.mix] if a.mix else [])
            if any(linked(x) for x in items): p.error('links are not accepted')
            ids=[(x.stat().st_dev,x.stat().st_ino) if x.stat().st_ino else x.resolve() for x in items]
            if len(set(ids))!=len(ids): p.error('duplicate media or reference included in stems')
            report['groups']=inventory(groups);report['issues']+=report['groups']['issues']
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        return 1 if report['issues'] else 0
    except (ValueError,OSError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    raise SystemExit(main())
