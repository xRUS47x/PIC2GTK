"""Read-only validation of stored winners, checkpoint state and accounting.
Not a native replay of every discarded candidate (those frames are not retained).
"""
from collections import Counter
from pathlib import Path
import io,json,math,zipfile
import numpy as np
from pic2gtk.core.integrity import require,sha,encode,digest
from pic2gtk.core.models import emit,qualify
from pic2gtk.export.compact import selector_name, DEFAULT_SELECTOR
from pic2gtk.rendering.pixels import metrics,png_bytes,diff_png
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.storage.store import ROOT,unseal,check_winner,target_key,MAX_BUDGET
from pic2gtk.storage.state import Session,member_in
from pic2gtk.reconstruction.overlay import objective
from pic2gtk.reconstruction.policy import LANES


def finite(n):return type(n) in (float,int) and math.isfinite(n)

def check_state(s,target,keys,cap,seed,cost):
    session=Session(target,keys,s);a=s['search'];p=s['policy'];best=session.member(a['best'])
    if a.get('alpha_geometry') is not None:
        from pic2gtk.reconstruction.geometry import Box
        require(a['alpha_geometry']==Box.of(target).descriptor() and Box.of(target).active,'alpha geometry checkpoint binding')
    require(a['seed']==seed and a['cost']==cost and 0<a['physical']<=a['budget']<=cap<=MAX_BUDGET and 1<=a['beam_width']<=8 and 1<=a['epochs']<=32,'search checkpoint cap/seed')
    require(type(a['event_count']) is int and a['event_count']>0 and 0<=best.serial<a['event_count'],'event count')
    require(set(p['spent'])==set(LANES) and set(p['gain'])==set(LANES) and set(p['attempts'])==set(LANES),'lane schema')
    for key in ('spent','gain','attempts'):require(all(type(v) is int and v>=0 for v in p[key].values()),'lane counter')
    require(sum(p['spent'].values())+a['initial_physical']==a['physical'] and sum(p['gain'].values())==a['initial_l1']-best.l1 and sum(p['attempts'].values())==p['dispatch_count'],'lane accounting')
    if 'cost_policy' in p:
        z=p['cost_policy'];require(set(z)=={'analytical'} and set(z['analytical'])==set(LANES) and all(type(v) is int and v>=0 for v in z['analytical'].values()),'cost counters')
    if 'peer_exchange' in p:
        z=p['peer_exchange'];require(set(z)=={'received','physical','gain','last'} and all(type(z[k]) is int and z[k]>=0 for k in ('received','physical','gain')),'peer counters')
        require(z['physical']==z['received']*cost<=sum(p['spent'].values()) and z['gain']<=sum(p['gain'].values()) and z['received']<=p['dispatch_count'],'peer accounting')
        last=z['last']
        if z['received']:
            require(set(last)=={'source_idx','source_physical','source_checkpoint_sha256','css_sha256','frame_sha256','l1','local_physical'} and all(type(last[k]) is int and last[k]>=0 for k in ('source_idx','source_physical','l1','local_physical')),'peer provenance')
            require(all(isinstance(last[k],str) and len(last[k])==64 and all(ch in '0123456789abcdef' for ch in last[k]) for k in ('source_checkpoint_sha256','css_sha256','frame_sha256')),'peer hashes')
            require(last['css_sha256'] in session.seen and best.l1<=last['l1'] and 0<last['source_physical'] and a['initial_physical']<last['local_physical']<=a['physical'] and z['gain']>=z['received'],'peer provenance bounds')
        else:require(last is None and z['gain']==0,'empty peer state')
    if 'peer_rejected' in p:
        from pic2gtk.optimization.peer_replay import validate
        require('peer_exchange' in p,'peer quarantine policy binding')
        validate(p['peer_rejected'],target,session.seen,a,p,cost)
    if 'mathematical' in p:
        from pic2gtk.optimization.portfolio import check_stats
        z=p['mathematical'];check_stats(z)
        require(sum(v['physical'] for v in z.values())==sum(p['spent'].values()) and sum(v['gain'] for v in z.values())==sum(p['gain'].values()),'mathematical accounting')
        require(z['structural']['calls']==p['dispatch_count'] and z['basis']['calls']+z['coupled']['calls']<=p['dispatch_count']//2,'mathematical grant count')
    require(a['initial_css_sha256'] in session.seen and a['initial_l1']>=best.l1 and finite(a['seconds']) and a['seconds']>=a['initial_seconds']>=0,'initial measurement')
    hist=a['history'];require(hist and hist[-1]['l1']==best.l1 and hist[-1]['event']==best.serial,'best history')
    prev=None
    for h in hist:
        require(type(h['l1']) is int and h['l1']>=0 and 0<h['physical']<=a['physical'] and 0<=h['event']<a['event_count'] and finite(h['seconds']) and 0<=h['seconds']<=a['seconds']+1e-8,'history entry')
        if prev:require(h['l1']<prev['l1'] and h['physical']>=prev['physical'] and h['event']>=prev['event'] and h['seconds']>=prev['seconds'],'history ordering')
        prev=h
    require(len(a['beam'])<=a['beam_width'] and len(p['archive'])<=max(12,a['beam_width']*5) and len(p['queues'])<=12,'portfolio bounds')
    frames=1;seen_archive=set()
    for m in a['beam']+[r[1] for r in p['archive']]:
        q=session.member(m);require(q.l1>=best.l1 and q.serial<a['event_count'] and m['css_sha256'] in session.seen,'portfolio measurement');frames+=1
    for k,m in p['archive']:
        model=m['model'];sig=[len(model['layers']),sum(l['type']=='radial' for l in model['layers']),bool(model['border']['width']),bool(model['shadows'])];require(k==sig and tuple(k) not in seen_archive,'archive signature');seen_archive.add(tuple(k))
    require(set(p['attempted'])<=session.seen and set(p['expanded'])<=session.seen and len(set(p['attempted']))==len(p['attempted']) and len(set(p['expanded']))==len(p['expanded']),'search ancestry fingerprints')
    require(all(k in session.seen and type(v) is int and v>0 for k,v in p['visits']),'visit counters')
    queued=0
    for parent,queue in p['queues']:
        require(parent in p['expanded'] and len(queue)<=30,'proposal queue ancestry')
        for rank,op,css,m,pred in queue:require(emit(m)==css and qualify(css) and finite(rank) and finite(pred),'proposal queue model');queued+=1
    for css,risk in p['risk_cache']:require(qualify(css) and (risk is None or finite(risk) and risk>=0),'scale priority cache')
    require(p['exit_reason'] in ('budget-or-deadline','idle-limit','proposal-safety-limit'),'checkpoint exit')
    x=p.get('escape')
    if x is not None:
        require(type(x['active']) is bool,'escape active flag')
        for k in ('rounds','spent','gain','empty','stale','proposals','duplicates','fit_failures'):
            require(type(x[k]) is int and x[k]>=0,'escape counter '+k)
        require(x['rounds']<=p['dispatch_count'] and x['spent']<=sum(p['spent'].values()) and x['gain']<=sum(p['gain'].values()) and x['duplicates']<=x['proposals'] and x['empty']<=x['rounds'] and x['stale']<=x['rounds'],'escape counter bounds')
        require(all(k.startswith('escape-') and type(v) is int and v>0 for k,v in x['moves'].items()) and sum(x['moves'].values())<=x['proposals']-x['duplicates'],'escape move counters')
        from pic2gtk.optimization.escape import RADII
        require(type(x['radius_index']) is int and 0<=x['radius_index']<len(RADII),'escape radius slot')
        for k,total in (('radius_spent',x['spent']),('radius_gain',x['gain']),('radius_visits',x['rounds'])):
            require(len(x[k])==len(RADII) and all(type(v) is int and v>=0 for v in x[k]) and sum(x[k])==total,'escape radius accounting '+k)
        if x['active']:
            require(type(x['start_seen']) is int and 0<=x['start_seen']<=len(keys) and len(keys)-x['start_seen']==sum(x['moves'].values()) and x['spent']<=cost*sum(x['moves'].values()),'escape unique CSS accounting')
            require(type(x['start_physical']) is int and x['start_physical']+x['spent']==a['physical'] and x['start_l1']-x['gain']==best.l1,'escape phase accounting')
            if x['anchor'] is not None:
                m=session.member(x['anchor']);require(m.l1>=best.l1 and x['anchor']['css_sha256'] in session.seen and m.serial<a['event_count'],'escape anchor ancestry');frames+=1
        else:require(x['start_physical'] is None and x['start_l1'] is None and x['start_seen'] is None and x['anchor'] is None and x['rounds']==x['spent']==x['gain']==0,'inactive escape state')
    return dict(frames=frames,queued_models=queued,dispatches=p['dispatch_count'],seen=len(keys),physical=a['physical'],history=len(hist),lane_physical=p['spent'],l1=best.l1)


def audit(store,job_id=None):
    totals=Counter();details=[]
    with store.tx() as c:
        require([r[0] for r in c.execute('PRAGMA integrity_check')]==['ok'] and not c.execute('PRAGMA foreign_key_check').fetchall(),'SQLite integrity')
        jobs=c.execute('SELECT * FROM jobs'+(' WHERE id=?' if job_id else '')+' ORDER BY created',(job_id,) if job_id else ()).fetchall();require(not job_id or jobs,'unknown job')
        for j in jobs:
            _,target=store._job_target(c,j);runtime=json.loads(j['runtime']);cfg=json.loads(j['config']);cost=2 if runtime['mode']=='canonical-pair' else 1
            obj=objective(target)
            if obj is not None:require(cfg.get('overlay_info')==obj.info and not any(cfg[k] for k in ('remember','reuse','adaptive_math')),'overlay job binding')
            if 'alpha_geometry' in cfg:
                from pic2gtk.reconstruction.geometry import Box
                require(cfg['alpha_geometry']==Box.of(target).descriptor(),'job alpha support mismatch')
            require(selector_name(cfg.get('output_selector',DEFAULT_SELECTOR))==cfg.get('output_selector',DEFAULT_SELECTOR),'job selector binding')
            require(runtime['mode']==store.mode and j['desired'] in ('run','pause'),'job runtime/status');rows=c.execute('SELECT * FROM chains WHERE job=? ORDER BY idx',(j['id'],)).fetchall()
            require(len(rows)==cfg['chains'] and sum(r['cap'] for r in rows)+cfg.get('quality_depth',{}).get('reserve',0)+cfg.get('dynamic_budget',{}).get('reserve',0)==j['budget'] and j['budget']<=MAX_BUDGET,'job allocation')
            require(type(cfg.get('worker_limit',len(rows))) is int and 1<=cfg.get('worker_limit',len(rows))<=len(rows),'worker limit')
            require(cfg.get('worker_mode','manual') in ('auto','manual'),'worker mode')
            if 'quality_depth' in cfg:
                from pic2gtk.optimization.depth import verify
                require('cooperation' not in cfg,'depth/pioneer incompatibility')
                verify(cfg['quality_depth'],rows,j['budget'],cost)
            if 'dynamic_budget' in cfg:
                from pic2gtk.optimization.dynamic_budget import verify,CONVERTED
                expected_async=cfg['dynamic_budget'].get('baseline_async') if cfg['dynamic_budget']['schema']==CONVERTED else len(rows)>=2
                require('cooperation' not in cfg and 'quality_depth' not in cfg and bool(cfg.get('async_cooperation'))==expected_async,'dynamic mode binding')
                verify(cfg['dynamic_budget'],rows,j['budget'],cost)
                if 'tail_donation' in cfg:
                    from pic2gtk.optimization.tail import verify as verify_tail
                    verify_tail(cfg['tail_donation'],rows,cfg['dynamic_budget'],cost)
            if 'chain_warm' in cfg:
                from pic2gtk.core.models import validate
                require(type(cfg['chain_warm']) is dict,'chain warm schema')
                for i,w in cfg['chain_warm'].items():
                    require(i.isdigit() and i==str(int(i)) and 0<int(i)<len(rows) and set(w)=={'model','frame_sha256'} and validate(w['model']) and isinstance(w['frame_sha256'],str) and len(w['frame_sha256'])==64 and all(ch in '0123456789abcdef' for ch in w['frame_sha256']),'chain warm identity')
            require(all(type(cfg.get(k,False)) is bool for k in ('async_cooperation','cost_aware')),'cost/cooperation flags')
            require(not cfg.get('async_cooperation') or (len(rows)>=2 and 'cooperation' not in cfg),'async cooperation binding')
            from pic2gtk.optimization.diversity import settings,explorer,summary
            diversity=cfg.get('peer_diversity')
            if diversity is not None:require(cfg.get('async_cooperation') and len(rows)>=4 and diversity==settings(cost),'diversity config')
            co=cfg.get('cooperation')
            if co is not None:
                from pic2gtk.storage.state import member_in
                require(type(co) is dict and co.get('schema')=='pioneer-v1' and co.get('phase') in ('pioneer','released') and type(co.get('initial_chains')) is int and 2<=co['initial_chains']<=len(rows) and type(co.get('pioneer_budget')) is int and 32<=co['pioneer_budget']<=j['budget'] and co['pioneer_budget']%cost==0,'cooperation schema')
                if co['phase']=='pioneer':
                    require(set(co)=={'schema','phase','initial_chains','pioneer_budget'} and 'chain_warm' not in cfg and len(rows)==co['initial_chains'] and rows[0]['status']!='done' and all(r['physical']==0 and r['commits']==0 and r['status'] in ('queued','paused') for r in rows[1:]),'cooperation pioneer isolation')
                else:
                    require(set(co)=={'schema','phase','initial_chains','pioneer_budget','source_member','source_physical','source_checkpoint_sha256'},'cooperation release schema')
                    src=member_in(co['source_member'],target)
                    source_hash=co['source_checkpoint_sha256']
                    require(type(co['source_physical']) is int and 0<co['source_physical']<=rows[0]['physical'] and co['source_physical']%cost==0 and rows[0]['l1']<=src.l1 and rows[0]['validation']>=cost and isinstance(source_hash,str) and len(source_hash)==64 and all(ch in '0123456789abcdef' for ch in source_hash),'cooperation source provenance')
                    if rows[0]['checkpoint_sha']==source_hash:
                        require(unseal(rows[0]['checkpoint'],source_hash)['search']['best']==co['source_member'],'cooperation source checkpoint')
                    warm=dict(model=src.model,frame_sha256=co['source_member']['frame']['sha256'])
                    require(all(cfg.get('chain_warm',{}).get(str(i))==warm for i in range(1,co['initial_chains'])),'cooperation immutable warm seed')
            job=dict(id=j['id'],name=j['name'],budget=j['budget'],runtime=runtime,target_sha256=j['target'],alpha_geometry=cfg.get('alpha_geometry'),output_selector=cfg.get('output_selector',DEFAULT_SELECTOR),chains=[])
            job['pipeline']=store._pipeline(c,j['id'],sum(r['physical'] for r in rows))
            if 'migration' in cfg:job['migration']=cfg['migration']
            if 'recovery' in cfg:
                z=cfg['recovery'];warm=cfg['warm']
                require(z['schema']=='recovery-branch-v1' and z['source_job']!=j['id'] and z['target_sha256']==j['target'],'recovery provenance')
                require(0<=z['historical_physical']<=z['historical_budget'] and z['new_budget']==z['historical_budget']-z['historical_physical']+z['extra']<=j['budget'] and z['extra']>=0,'recovery budget lineage')
                require(warm['frame_sha256']==z['frame_sha256'] and sha(emit(warm['model']).encode())==z['css_sha256'],'recovery seed binding')
                job['recovery']=z
            if 'quality_depth' in cfg:job['quality_depth']=cfg['quality_depth']
            if 'dynamic_budget' in cfg:job['dynamic_budget']=cfg['dynamic_budget']
            if 'tail_donation' in cfg:
                require('dynamic_budget' in cfg,'tail without dynamic budget');job['tail_donation']=cfg['tail_donation']
            if obj is not None:job['overlay']=obj.info
            if co is not None:job['cooperation']={k:v for k,v in co.items() if k!='source_member'}
            peer_index={}
            require(type(cfg.get('peer_quarantine',{})) is dict,'peer quarantine index')
            for i,r in enumerate(rows):
                require(r['idx']==i and r['seed']==cfg['seed']+i*104729 and r['cap']%cost==0 and 0<=r['physical']<=r['cap'] and r['status'] in ('queued','running','paused','done','interrupted','error') and (r['owner'] is not None)==(r['status']=='running') and type(r['validation']) is int and r['validation']>=0,'chain allocation/status')
                keys=[bytes(x[0]).hex() for x in c.execute('SELECT hash FROM seen WHERE job=? AND idx=?',(j['id'],i))];require(len(keys)==r['seen_count'],'fingerprint count')
                d={k:r[k] for k in ('idx','seed','cap','status','physical','validation','seconds','l1','stop','error','commits','seen_count','checkpoint_sha','winner_sha')}
                if r['checkpoint']:
                    s=unseal(r['checkpoint'],r['checkpoint_sha']);v=unseal(r['winner'],r['winner_sha']);a=check_state(s,target,keys,r['cap'],r['seed'],cost);best=check_winner(v,target,runtime)
                    from pic2gtk.optimization.portfolio import eligible
                    require(('mathematical' in s['policy'])==bool(cfg.get('adaptive_math',False) and eligible(target)),'job mathematical policy binding')
                    require(('cost_policy' in s['policy'])==cfg.get('cost_aware',False) and ('peer_exchange' in s['policy'])==cfg.get('async_cooperation',False),'experimental job policy binding')
                    peer=s['policy'].get('peer_exchange')
                    if peer and peer['last']:
                        last=peer['last'];src=last['source_idx']
                        require(src!=i and 0<=src<len(rows) and rows[src]['physical']>=last['source_physical'] and rows[src]['l1']<=last['l1'],'peer source binding')
                        if rows[src]['checkpoint_sha']==last['source_checkpoint_sha256']:
                            m=unseal(rows[src]['winner'],rows[src]['winner_sha'])['member']
                            require(m['css_sha256']==last['css_sha256'] and m['frame']['sha256']==last['frame_sha256'],'peer retained source binding')
                    if peer is not None:d['peer_exchange']=peer
                    rejected=s['policy'].get('peer_rejected',[])
                    if diversity and explorer(i):require(peer['received']==0 and not rejected,'protected explorer exchange')
                    if rejected:
                        from pic2gtk.optimization.peer_replay import LIMIT
                        for q in rejected:
                            src=q['source_idx']
                            require(0<=src<len(rows) and src!=i and rows[src]['physical']>=q['source_physical'] and rows[src]['l1']<=q['expected']['l1'],'quarantine peer source ancestry')
                            if rows[src]['checkpoint_sha']==q['source_checkpoint_sha256']:
                                m=unseal(rows[src]['winner'],rows[src]['winner_sha'])['member']
                                require(m==q['expected'],'quarantine retained source binding')
                        peer_index['c'+str(i)]=len(rejected)
                        d['peer_rejected']=rejected
                        d['peer_circuit_open']=len(rejected)>=LIMIT
                        totals['peer_rejected']+=len(rejected)
                        totals['peer_rejected_physical']+=sum(q['physical'] for q in rejected)
                    if 'cost_policy' in s['policy']:d['cost_policy']=s['policy']['cost_policy']
                    require(s['search']['best']==v['member'] and a['l1']==r['l1']==best.l1 and a['physical']==r['physical'] and r['commits']==a['dispatches']+1,'checkpoint columns')
                    if r['status']=='done':require(v['replayed'] and r['validation']>=cost and r['stop'] in ('exact','budget','portfolio-exhausted'),'completed native replay')
                    d['compact_draws']=v.get('compact_draws',0);d['compact_proof']=v.get('compact') is not None;totals['current_compact_physical']+=v.get('compact_draws',0)
                    d['recommendation_draws']=v.get('recommendation_draws',0)
                    d['recommendation_pair_draws']=v.get('recommendation_pair_draws',0)
                    totals['current_recommendation_physical']+=d['recommendation_draws']+d['recommendation_pair_draws']
                    if v.get('recommendation'):
                        rec=v['recommendation'];d['recommendation_metrics']=rec['metrics'];d['recommendation_complexity']=rec['complexity']
                    if v.get('border_variant'):
                        bv=v['border_variant'];d['border_variant_draws']=bv['draws'];d['border_variant_metrics']=bv['metrics'];d['border_variant_overlay_metrics']=bv['overlay_metrics'];totals['current_border_variant_physical']+=bv['draws']
                    totals.update({k:a[k] for k in ('frames','queued_models','dispatches','seen','history')});totals['winners']+=1;d.update(mae=v['metrics']['mae'],css_sha256=v['member']['css_sha256'],frame_sha256=v['member']['frame']['sha256'],lane_physical=a['lane_physical'],replayed=v['replayed'],escape={k:v for k,v in s['policy'].get('escape',{}).items() if k!='anchor'},mathematical=s['policy'].get('mathematical'),last_improvement=s['search']['history'][-1],history_count=len(s['search']['history']),checkpoint_bytes=len(r['checkpoint']))
                    if obj is not None:d['overlay_metrics']=v['overlay_metrics']
                else:require(r['physical']==0 and r['commits']==0 and not keys and r['l1'] is None and r['winner'] is None,'uninitialized chain')
                totals['search_physical']+=r['physical'];totals['validation_physical']+=r['validation'];totals['chains']+=1;job['chains'].append(d)
            job['search_diversity']=summary(job['chains'],diversity)
            require(cfg.get('peer_quarantine',{})==peer_index,'peer quarantine index binding')
            for r in c.execute('SELECT * FROM scales WHERE job=?',(j['id'],)):
                v=unseal(r['source'],r['source_sha']);check_winner(v,target,runtime);totals['scale_tasks']+=1
                if r['status']=='done':
                    x=unseal(r['result'],r['result_sha']);f=unpack_frame(x['frame']);require(f.shape==(r['h'],r['w'],4) and x['size']==[r['w'],r['h']] and x['runtime']==runtime and x['source_sha']==r['source_sha'] and x['css_sha256']==v['member']['css_sha256'] and x['physical']==cost,'scale result binding')
                    if 'compact_matches' in x:
                        require(v.get('compact') and x.get('compact_css_sha256')==v['compact']['css_sha256'] and x.get('compact_physical')==1 and type(x['compact_matches']) is bool,'scale compact comparison binding')
                        totals['compact_scale_physical']+=1
                    ref=store._target(c,r['reference'])[1] if r['reference'] else None
                    require(x['metrics']==(metrics(ref,f) if ref is not None else None) and x['reference_sha256']==(sha(ref.tobytes()) if ref is not None else None),'scale reference metrics');totals['scale_physical']+=cost;totals['scale_results']+=1
                else:require(r['result'] is None,'unfinished scale result')
            details.append(job);totals['jobs']+=1
        for r in c.execute('SELECT * FROM memory'):
            _,t=store._target(c,r['target']);runtime=json.loads(r['runtime']);v=unseal(r['winner'],r['winner_sha']);p=check_winner(v,t,runtime);require(runtime['mode']==store.mode and v['replayed'] and p.l1==r['l1'] and target_key(t)==r['target_key'] and sha(r['runtime'].encode())==r['runtime_key'],'memory identity');totals['memory_winners']+=1
        totals['targets']=c.execute('SELECT count(*) FROM targets').fetchone()[0]
    return dict(schema='p3-store-audit-v1',status='PASS',scope='stored state, winner pixels and accounting; not a replay of every rejected proposal',mode=store.mode,source_manifest=digest(ROOT/'SHA256SUMS.txt'),totals=dict(totals),jobs=details)


def diagnostic(store,jid):
    # Export bounded current winner evidence, not the entire growing seen table.
    j=store.job(jid);require(j['status'] not in ('running','queued','pausing') and not any(s['status'] in ('running','queued') for s in j['scales']),'pause or finish before diagnostic export')
    report=audit(store,jid);out=io.BytesIO();inventory={}
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        def put(name,data):z.writestr(name,data);inventory[name]=sha(data)
        put('audit.json',encode(report));put('job.json',encode(j));put('source_SHA256SUMS.txt',(ROOT/'SHA256SUMS.txt').read_bytes())
        if j.get('initial_plan') is not None:
            put('strategy_decision.json',encode(j['initial_plan']))
        if j.get('overlay'):
            for name in ('source.png','observed.png','background.png','mask.png')+ (('composite.png',) if j['best'] else ()):put('artifacts/'+name,store.artifact(jid,name,j['best']['generation'] if j['best'] else None)[0])
        for name in ['target.png']+(['best.png','diff.png','best.css','compact.css','full.css','winner.json']+(['canonical.css'] if store.mode=='canonical-pair' else []) if j['best'] else []):put('artifacts/'+name,store.artifact(jid,name,j['best']['generation'] if j['best'] else None)[0])
        if j['best'] and j['best'].get('border_variant'):
            v=j['best']['border_variant']
            for name in ['shadow-full.css']+(['shadow-compact.css'] if v['compact'] else [])+(['shadow.png'] if v['rendered'] else []):
                put('artifacts/'+name,store.artifact(jid,name,j['best']['generation'])[0])
        for s in j['scales']:
            if s['status']=='done':
                for name in ['preview.png','result.json']+(['diff.png'] if s['reference'] else []):put('scales/'+s['id']+'/'+name,store.scale_result(jid,s['id'],name)[0])
        z.writestr('inventory.json',encode(inventory))
    return out.getvalue()
