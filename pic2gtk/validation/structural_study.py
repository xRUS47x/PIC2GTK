"""Synthetic reconstruction and result-ledger validation helpers."""
import io
from collections import Counter
from pathlib import Path
import numpy as np
from PIL import Image
from pic2gtk.core.integrity import sha,require
from pic2gtk.core.models import emit,qualify,validate
from pic2gtk.rendering.pixels import premultiply,metrics
from pic2gtk.storage.frame_codec import pack_frame,unpack_frame
from pic2gtk.optimization.optimize import l1
from pic2gtk.reconstruction.search import search
from pic2gtk.reconstruction.policy import POLICY,next_lane

def png_target(path):
    p=Path(path);require(p.is_file(),'PNG input file not found: '+str(p));require(p.stat().st_size<=4*1024*1024,'PNG input exceeds 4 MiB')
    raw=p.read_bytes()
    with Image.open(io.BytesIO(raw)) as im:
        require(im.format=='PNG' and 2<=im.width<=512 and 2<=im.height<=512 and im.width*im.height<=65536,'PNG dimensions (2..512, <=65536 pixels)')
        f=premultiply(im.convert('RGBA'))
    require(f[...,3].any(),'fully transparent PNG')
    return f,sha(raw)

def evaluate(native,target,c,config,method):
    begin=native.physical
    if config.get('policy'):require(config['policy']==POLICY,'use original engine for historical policy execution')
    result,frame=search(native,target,config['budget'],c['seed'],method,beam_width=config['beam_width'],epochs=config['epochs'],time_limit=config.get('time_limit'))
    p=native.physical;f=native.frame(result['model'],c['w'],c['h']);require(np.array_equal(f,frame),'P2 winner replay drift')
    result.update(frame=pack_frame(f),canonical_css=native.last_canonical,canonical_sha256=sha(native.last_canonical.encode()) if native.last_canonical else None,replay_physical=native.physical-p,metrics=metrics(target,f))
    if 'truth' in c:
        sw,sh=c['scale'];p=native.physical;target_scale=native.frame(c['truth'],sw,sh);scaled=native.frame(result['model'],sw,sh)
        result.update(scale_target=pack_frame(target_scale),scale_frame=pack_frame(scaled),scale_mae=l1(target_scale,scaled)/target_scale.size,scale_physical=native.physical-p)
    else:result['scale_physical']=0
    result['total_physical']=native.physical-begin
    return result

def audit_arm(a,target,c,config,method):
    cost=2 if config['runtime']['mode']=='canonical-pair' else 1
    require(a['method']==method and a['budget']==config['budget'] and a['seed']==c['seed'] and a['beam_width']==config['beam_width'] and a['epochs']==config['epochs'] and a['time_limit']==config.get('time_limit'),'arm identity')
    require(0<a['physical']<=a['budget'] and a['seconds']>=0 and a['stop'] in ('epoch-limit','portfolio-exhausted','fixed-complete','budget','exact','time'),'search cap/status')
    f=unpack_frame(a['frame']);require(f.shape==target.shape and l1(target,f)==a['l1'] and a['mae']==a['l1']/target.size and metrics(target,f)==a['metrics'],'winner frame/metrics')
    validate(a['model']);css=emit(a['model']);qualify(css);require(sha(css.encode())==a['css_sha256'] and sha(f.tobytes())==a['frame_sha256'],'winner CSS/frame seal')
    if cost==2:require(qualify(a['canonical_css']) and sha(a['canonical_css'].encode())==a['canonical_sha256'],'canonical winner seal')
    else:require(a['canonical_css'] is None and a['canonical_sha256'] is None,'source-only scope')
    require(a['replay_physical']==cost,'winner replay count')
    events=a['events'];counts=Counter();seen=set();qualified={};history=[];physical=0;last_time=0.;best=None;winner=None;seed_best=None;seed_physical=0;seed_css=None;seed_time=0.;seeds_done=False;rejects=0;roles=Counter();anchors=set();duplicate_probes=0
    modern=a.get('policy') is not None
    if config.get('policy') in ('qualified-v2',POLICY):require(modern,'missing policy evidence')
    if modern:
        require(a['policy'] in (('qualified-v2',POLICY) if method=='structural' else ('fixed-v1',)),'policy identity')
        if method=='structural' and config.get('policy'):require(a['policy']==config['policy'],'declared policy drift')
    def improve(score,physical,seconds,event):
        nonlocal best,winner
        if best is None or score<best:
            best=score;winner=event;history.append(dict(l1=score,physical=physical,seconds=seconds,event=event))
    for i,e in enumerate(events):
        require(e['kind'] in ('measure','local') and len(e['css_sha256'])==64 and type(e['delta']) is int and e['delta']>=0 and e['physical']==physical+e['delta'] and e['physical']<=a['budget'] and last_time<=e['seconds']<=a['seconds'],'event accounting')
        counts[e['operation']]+=1
        if e['parent'] is not None:seeds_done=True;require(e['parent'] in qualified,'unqualified parent')
        else:require(not seeds_done and e['kind']=='measure' and e['operation'].startswith(('flat','seed-')),'seed sequence')
        if e['kind']=='measure':
            require(e['css_sha256'] not in seen and e['delta']<=cost,'structural duplicate/cost');seen.add(e['css_sha256'])
            if 'error' in e:rejects+=1;require(isinstance(e['error'],str),'reject evidence')
            else:
                require(e['delta']==cost and type(e['l1']) is int and 0<=e['l1']<=target.size*255 and type(e['late']) is bool and len(e['frame_sha256'])==64,'qualified structural pair')
                require(e['late']==(a['time_limit'] is not None and e['seconds']>a['time_limit']),'structural deadline')
                if not e['late']:
                    qualified[e['css_sha256']]=e['l1'];improve(e['l1'],e['physical'],e['seconds'],i)
                    if not seeds_done and (seed_best is None or e['l1']<seed_best):seed_best=e['l1'];seed_css=e['css_sha256']
            if not seeds_done:seed_physical=e['physical'];seed_time=e['seconds']
        else:
            require(e['operation']=='local-fit' and e['parent'] is not None and e['offset_physical']==physical and last_time<=e['offset_seconds']<=e['seconds'] and cost<=e['delta']<=e['cap'],'local block accounting')
            if modern:
                role=e['fit_role'];require(role in ('fixed','initial-fit','optical-qualification','growth-qualification','edit-qualification','incumbent-fit','compact-fit'),'fit role');roles[role]+=1
                require(e['parent'] not in anchors,'repeated fit anchor');anchors.add(e['parent'])
                duplicates=sum(p['css_sha256'] in seen for p in e['probes']);require(duplicates==e['cross_fit_duplicate_probes'],'cross-fit duplicate evidence');duplicate_probes+=duplicates
            local=e['history'];require(e['eligible']==(a['time_limit'] is None or e['offset_seconds']+local[-1]['seconds']<=a['time_limit']) and abs(e['offset_seconds']+e['local_seconds']-e['seconds'])<=1e-6,'local deadline/bound')
            require(local and local[0]['physical']==cost and local[0]['l1']==qualified[e['parent']] and local[-1]['l1']==e['l1'],'local anchor/final')
            prev=local[0];j=0;native_rejected=0;probe_physical=cost;probe_time=prev['seconds'];cur=prev['l1']
            for p in e['probes']:
                require(probe_physical<=p['physical']<=e['delta'] and p['physical']-probe_physical<=cost and probe_time<=p['seconds']<=e['seconds']-e['offset_seconds']+1e-8,'local probe bounds')
                seen.add(p['css_sha256'])
                if 'rejected' in p:native_rejected+=1
                else:
                    require(p['physical']-probe_physical==cost and p['late']==(e['local_time_limit'] is not None and p['seconds']>e['local_time_limit']) and p['accepted']==(p['l1']<cur and not p['late']),'local native accept rule')
                    if p['accepted']:
                        j+=1;cur=p['l1'];require(local[j]==dict(physical=p['physical'],seconds=p['seconds'],l1=cur),'local history/probe match')
                        if e['eligible']:improve(cur,physical+p['physical'],e['offset_seconds']+p['seconds'],i)
                probe_physical=p['physical'];probe_time=p['seconds']
            require(j==len(local)-1 and cur==e['l1'] and probe_physical==e['delta'] and native_rejected==e['native_rejections'],'local accounting')
            rejects+=native_rejected
            if e['eligible']:qualified[e['css_sha256']]=e['l1']
            seen.add(e['css_sha256'])
        physical=e['physical'];last_time=e['seconds']
    require(seed_best==a['initial_l1'] and seed_css==a['initial_css_sha256'] and seed_physical==a['initial_physical'] and seed_time<=a['initial_seconds']<=a['seconds'],'initial phase accounting')
    if a['time_limit'] is not None:require(all(x['seconds']<=a['time_limit'] for x in history),'late global winner')
    require(history==a['history'] and best==a['l1'] and winner==a['winning_event'] and events[winner]['css_sha256']==a['css_sha256'] and events[winner]['frame_sha256']==a['frame_sha256'],'global native winner history')
    require(physical==a['physical'] and dict(counts)==a['counts'] and rejects==a['native_rejections'] and a['analytical_proposals']>=sum(counts.values())-counts['local-fit'],'search accounting')
    if modern:
        require(a['cross_fit_duplicate_probes']==duplicate_probes,'total cross-fit duplicate count')
        stats=a['policy_stats']
        if method=='structural':
            require(a['stop']!='epoch-limit' and roles==Counter(stats['fit_roles']) and len(anchors)==stats['qualified_fit_anchors'] and 'fixed' not in roles,'portfolio fit accounting')
            require(0<=stats['idle_epochs']<=stats['epochs_executed'] and 0<=stats['stale_epochs']<=stats['epochs_executed'] and 0<=stats['archive_size']<=max(12,a['beam_width']*5) and stats['archive_depths']==sorted(set(stats['archive_depths'])) and all(0<=x<=10 for x in stats['archive_depths']) and len(stats['archive_depths'])<=stats['archive_size'],'portfolio bounds')
            require(stats['expanded_parents']<=stats['proposal_batches'] and (a['policy']==POLICY or stats['proposal_batches']<=stats['expanded_parents']+1) and stats['exit_reason'] in ('budget-or-deadline','shortlists-depleted','idle-limit','proposal-safety-limit'),'portfolio termination evidence')
            if a['stop']=='portfolio-exhausted':require(stats['exit_reason']!='budget-or-deadline','unexplained early stop')
            if a['policy']==POLICY:audit_dispatches(a,cost)
        else:require(not stats and all(k=='fixed' for k in roles),'fixed policy evidence')
    if method=='fixed':require(all(e['kind']=='local' or e['parent'] is None for e in events) and counts['local-fit']<=1,'fixed structure control')
    if 'truth' in c:
        t=unpack_frame(a['scale_target']);s=unpack_frame(a['scale_frame']);sw,sh=c['scale'];require(t.shape==s.shape==(sh,sw,4) and l1(t,s)/t.size==a['scale_mae'] and a['scale_physical']==2*cost,'scale validation')
    else:require(a['scale_physical']==0 and 'scale_mae' not in a,'no invented real scale reference')
    require(a['total_physical']==a['physical']+a['replay_physical']+a['scale_physical'],'arm physical total')

def audit_dispatches(a,cost):
    from pic2gtk.reconstruction.policy import LANES
    stats=a['policy_stats'];events=a['events'];d=stats['dispatches'];spent=Counter({k:0 for k in LANES});gain=spent.copy();attempts=spent.copy()
    i=next((i for i,e in enumerate(events) if e['parent'] is not None),len(events));physical=a['initial_physical'];best=a['initial_l1'];idle=stale=0
    require(len(d)==stats['epochs_executed'],'dispatch count')
    for x in d:
        lane=x['lane'];require(lane==next_lane(spent,gain,attempts,cost),'scheduler allocation drift');attempts[lane]+=1
        cap=min((80 if lane=='compact' else 112)*cost,a['budget']-physical);cap-=cap%cost
        j=x['end_event'];require(x['grant']==cap and x['start_event']==i and i<=j<=len(events) and x['start_physical']==physical and x['start_l1']==best,'dispatch boundary')
        end=events[j-1]['physical'] if j>i else physical
        require(end==x['end_physical'] and 0<=end-physical<=cap,'dispatch grant accounting')
        new=min([best]+[v['l1'] for v in a['history'] if i<=v['event']<j]);require(new==x['end_l1'],'dispatch gain accounting')
        for e in events[i:j]:
            if e['kind']=='local':require((e['fit_role']=='compact-fit')==(lane=='compact'),'lane fit role')
        spent[lane]+=end-physical;gain[lane]+=best-new;idle=idle+1 if end==physical else 0;stale=stale+1 if best==new else 0;i=j;physical=end;best=new
    require(i==len(events) and physical==a['physical'] and best==a['l1'] and dict(spent)==stats['lane_physical'] and dict(gain)==stats['lane_gain_l1'] and dict(attempts)==stats['lane_attempts'],'dispatch totals')
    require(idle==stats['idle_epochs'] and stale==stats['stale_epochs'] and type(stats['scale_proxy_evaluations']) is int and 0<=stats['scale_proxy_evaluations']<=16*len(d) and stats['scale_proxy_evaluations']%2==0,'dispatch diagnostics')
