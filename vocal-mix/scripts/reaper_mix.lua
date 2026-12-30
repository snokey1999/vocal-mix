-- Lua module for REAPER. No work on load. No save, quit, transport, plugin insertion or network.
-- Pass literal absolute paths from a separate task-local ReaScript. Never run untrusted project scripts.
local r = reaper
local M = {}
local function bound(path)
  assert(type(path)=='string' and path~='' and (path:match('^%a:[/\\]') or path:match('^/')), 'absolute local project path required')
  local project, current = r.EnumProjects(-1, '')
  assert(project and current==path, 'wrong tab or project: refusing operation')
  return project
end
local function param(track, fx, id)
  local ok, name = r.TrackFX_GetParamName(track, fx, id, '')
  local formatted, value = r.TrackFX_GetFormattedParamValue(track, fx, id, '')
  assert(ok, 'unavailable parameter')
  return name, formatted and value:match('^%s*(.-)%s*$') or '', r.TrackFX_GetParamNormalized(track, fx, id)
end
local function track_at(proj, i)
  assert(type(i)=='number' and i>=0 and i%1==0 and i<=r.CountTracks(proj), 'track number out of bounds')
  return assert(i==0 and r.GetMasterTrack(proj) or r.GetTrack(proj,i-1), 'track not found')
end
local function fx_at(t, slot)
  assert(type(slot)=='number' and slot%1==0 and slot>=1 and slot<=r.TrackFX_GetCount(t), 'FX slot out of bounds')
  local j=slot-1
  local ok, name=r.TrackFX_GetFXName(t,j,'')
  assert(ok, 'FX unavailable')
  return j,name
end
-- options: {installed=true, params={{track=1,slot=1,ids={0,1}}, {track=2,slot=1,all=true}}}
-- Track and slot are one-based (master=0); parameter id is ZERO-based. Empty options read no params.
function M.snapshot(path, output, options)
  local p=bound(path)
  options=options or {}
  assert(type(output)=='string' and output:match('%.tsv$') and not output:find('[\r\n\t]'), 'new TSV path required')
  assert(output:match('^%a:[/\\]') or output:match('^/'), 'absolute output path required')
  local f=io.open(output,'rb')
  if f then f:close(); error('report already exists') end
  local rows={}
  local function row(...)
    local fields={}
    for h=1,select('#',...) do
      local s=tostring(select(h,...)):gsub('[\t\r\n]',' ')
      if s:match('^%s*[=+@%-]') and not tonumber(s) then s="'"..s end
      fields[h]=s
    end
    rows[#rows+1]=table.concat(fields,'\t')
  end
  row('project', r.GetAppVersion(), 'dirty',r.IsProjectDirty(p),'duration_s',r.GetProjectLength(p),'effective_bpm_at_zero',r.TimeMap2_GetDividedBpmAtTime(p,0),'master_display',r.Master_GetTempo())
  for _,sec in ipairs(options.times or {}) do
    assert(type(sec)=='number' and sec>=0,'invalid project time')
    local q=r.TimeMap2_timeToQN(p,sec)
    local function ms(qn) return (r.TimeMap2_QNToTime(p,q+qn)-sec)*1000 end
    row('tempo_at',sec,'effective_bpm',r.TimeMap2_GetDividedBpmAtTime(p,sec),'next_quarter_ms',ms(1),'next_eighth_ms',ms(0.5))
  end
  local _,targets=r.GetSetProjectInfo_String(p,'RENDER_TARGETS','',false)
  row('render_targets',targets)
  for j=0,r.CountTempoTimeSigMarkers(p)-1 do
    local ok,t,_,_,bpm,n,d,linear=r.GetTempoTimeSigMarker(p,j)
    if ok then row('tempo',t,bpm,n,d,linear) end
  end
  for i=0,r.CountTracks(p) do
    local tr=track_at(p,i)
    local _,name=r.GetTrackName(tr,'')
    local function get(k) return r.GetMediaTrackInfo_Value(tr,k) end
    row('track',i,name,r.GetTrackGUID(tr),'vol_linear',get('D_VOL'),'pan_raw',get('D_PAN'),'pan_mode',get('I_PANMODE'),
        'mute',get('B_MUTE'),'solo',get('I_SOLO'),'channels',get('I_NCHAN'),'fx_enabled',get('I_FXEN'),'main',get('B_MAINSEND'))
    for e=0,r.CountTrackEnvelopes(tr)-1 do
      local env=r.GetTrackEnvelope(tr,e)
      local _,en=r.GetEnvelopeName(env,'')
      row('envelope',i,en,r.CountEnvelopePoints(env),r.CountAutomationItems(env))
    end
    for j=0,r.GetTrackNumSends(tr,0)-1 do
      local function send(k) return r.GetTrackSendInfo_Value(tr,0,j,k) end
      local dest=send('P_DESTTRACK')
      row('send',i,'to',dest and r.GetTrackGUID(dest) or '?','src',send('I_SRCCHAN'),'dst',send('I_DSTCHAN'),
          'mode',send('I_SENDMODE'),'vol_linear',send('D_VOL'),'pan_raw',send('D_PAN'),'mute',send('B_MUTE'))
    end
    for slot=1,r.TrackFX_GetCount(tr) do
      local j,n=fx_at(tr,slot)
      local count=r.TrackFX_GetNumParams(tr,j)
      row('fx',i,slot,n,r.TrackFX_GetFXGUID(tr,j),count,'enabled',r.TrackFX_GetEnabled(tr,j),'offline',r.TrackFX_GetOffline(tr,j))
    end
    for k=0,r.CountTrackMediaItems(tr)-1 do
      local item=r.GetTrackMediaItem(tr,k)
      local function info(key) return r.GetMediaItemInfo_Value(item,key) end
      local active=r.GetActiveTake(item)
      row('item',i,k+1,info('D_POSITION'),info('D_LENGTH'),'mute',info('B_MUTE'),'loop',info('B_LOOPSRC'))
      for t=0,r.CountTakes(item)-1 do
        local take=r.GetTake(item,t)
        if take then
          local function tk(key) return r.GetMediaItemTakeInfo_Value(take,key) end
          local src=r.GetMediaItemTake_Source(take)
          local filename=src and r.GetMediaSourceFileName(src,'') or ''
          row('take',i,k+1,t+1,'active',take==active,filename:match('[^\\/]*$'),'rate_hz',src and r.GetMediaSourceSampleRate(src) or 0,
              'offset_s',tk('D_STARTOFFS'),'playrate',tk('D_PLAYRATE'),'pitch_st',tk('D_PITCH'),'warp_count',r.GetTakeNumStretchMarkers(take),
              'take_fx',r.TakeFX_GetCount(take))
        end
      end
    end
  end
  for _,rule in ipairs(options.params or {}) do
    local t=track_at(p,rule.track)
    local j,name=fx_at(t,rule.slot)
    local count=r.TrackFX_GetNumParams(t,j)
    local function emit(id)
      assert(id>=0 and id<count and id%1==0, 'parameter index out of bounds')
      row('param',rule.track,rule.slot,name,id,param(t,j,id))
    end
    if rule.all then for i=0,count-1 do emit(i) end else for _,id in ipairs(rule.ids or {}) do emit(id) end end
  end
  if options.installed then
    if r.EnumInstalledFX then
      local n=0
      while n<50000 do
        local ok,name,ident=r.EnumInstalledFX(n)
        if not ok or ok==0 then break end
        row('listed_only',name,ident); n=n+1
      end
      row('listed_count',n,n>=50000 and 'capped' or 'host enumeration')
    else row('listed_only','API unavailable') end
  end
  assert(bound(path)==p,'project changed')
  row('end','top-level normal track FX only, not audio verification')
  local file=assert(io.open(output,'wb'))
  assert(file:write(table.concat(rows,'\n')..'\n')); assert(file:close())
end

-- Single parameter, on a disposable saved copy ONLY. Never infer normalized values from display units.
function M.set_verified(path, spec)
  local p=bound(path)
  assert(type(spec.source)=='string' and spec.source~='' and spec.source~=path and spec.copy_confirmed==true,'a separate verified project copy is required')
  assert(r.GetPlayStateEx(p)==0 and r.IsProjectDirty(p)==0,'stop transport and use a clean scratch copy')
  local t=track_at(p,spec.track)
  local j,n=fx_at(t,spec.slot)
  assert(r.GetTrackGUID(t)==spec.track_guid and r.TrackFX_GetFXGUID(t,j)==spec.fx_guid and spec.fx_name==n,'instance mismatch')
  assert(not r.TrackFX_GetOffline(t,j) and r.TrackFX_GetEnabled(t,j) and r.GetMediaTrackInfo_Value(t,'I_FXEN')>0,'FX not active')
  local id=spec.id
  assert(id%1==0 and id>=0 and id<r.TrackFX_GetNumParams(t,j),'parameter index out of bounds')
  assert(not r.GetFXEnvelope(t,j,id,false),'parameter has automation; use envelope-aware edit')
  local name,prev,norm=param(t,j,id)
  assert(name==spec.parameter and prev~='' and prev==spec.before and math.abs(norm-spec.before_norm)<1e-6,'stale value or wrong control')
  assert(type(spec.after)=='string' and spec.after~='' and spec.after~=prev and spec.norm>=0 and spec.norm<=1,'invalid target')
  r.Undo_BeginBlock2(p)
  local ok,err=pcall(function()
    assert(r.TrackFX_SetParamNormalized(t,j,id,spec.norm),'write refused')
    local _,actual=param(t,j,id)
    assert(actual==spec.after,'display mismatch: '..actual)
  end)
  if not ok then pcall(r.TrackFX_SetParamNormalized,t,j,id,norm) end
  r.Undo_EndBlock2(p,'Vocal mix: '..name,-1)
  if not ok then error(tostring(err)..'; discard scratch copy without saving') end
  return name,prev,spec.after
end
return M
