"""Run the protected P2 policy through explicit durable grant boundaries."""
import json
import numpy as np
from pic2gtk.core.integrity import require,sha
from pic2gtk.core.timing import collect,span,stage
from pic2gtk.core.models import emit,qualify,import_css
from pic2gtk.rendering.pixels import metrics
from pic2gtk.export.compact import build_presentation, render_compact
from pic2gtk.export.border_shadow import build_border_variant
from pic2gtk.export.recommendation import build_recommendation
from pic2gtk.storage.frame_codec import pack_frame, unpack_frame
from pic2gtk.core.runtime import version
from pic2gtk.optimization.optimize import l1
from pic2gtk.reconstruction.search import search,Member
from pic2gtk.storage.state import Session,Paused,member_in,member_out
from pic2gtk.storage.store import make_winner,check_winner,unseal,png_decode,sealed


def runtime_of(native):return native.info|version()

def replay_frame(native,model,w,h):
    return getattr(native,'replay_frame',native.frame)(model,w,h)

def canonical_for(native,css):
    if native.exporter is None:return None
    c,error=native.exporter(css);require(error is None and isinstance(c,str) and qualify(c),'canonical export failed');return c


class Yielded(Exception):
    pass

def run_chain(store,native,runtime,jid,idx,owner,shutdown=None,*,benchmark_escape=False,observer=None,profile_enabled=True):
    with collect(profile_enabled) as profiler:
        return _run_chain(store,native,runtime,jid,idx,owner,shutdown,benchmark_escape=benchmark_escape,observer=observer,profiler=profiler)

def _run_chain(store,native,runtime,jid,idx,owner,shutdown=None,*,benchmark_escape=False,observer=None,profiler=None):
    job,row,target,saved,seen=store.load_chain(jid,idx,owner,runtime);cfg=json.loads(job['config']);h,w=target.shape[:2]
    if profiler is not None:profiler.bind(jid,idx,row['physical'],store.pipeline_chain(jid,idx))
    from pic2gtk.reconstruction.geometry import Box
    require(cfg.get('alpha_geometry')==Box.of(target).descriptor(),'job alpha geometry identity')
    # Native runtime is tied to the checkpoint. Replay the incumbent separately
    # before resuming; none of these validation draws spend search budget.
    if saved:
        from pic2gtk.storage.audit import check_state
        check_state(saved,target,seen,row['cap'],row['seed'],native.cost)
        m=member_in(saved['search']['best'],target);before=native.physical
        try:
            with span('native_replay'):f=replay_frame(native,m.model,w,h)
        finally:
            store.validation(jid,idx,owner,native.physical-before)
        if not np.array_equal(f,m.frame) and getattr(native,'isolation',None):
            native.isolation.quarantine()
        require(np.array_equal(f,m.frame),'resume incumbent native drift: expected '+sha(m.frame.tobytes())+' actual '+sha(f.tobytes()))
        previous=unseal(row['winner'],row['winner_sha']);require(native.last_canonical==previous['canonical_css'],'resume canonical drift')
    else:previous=None
    prepared=None
    dynamic=bool(cfg.get('dynamic_budget'))
    @stage("checkpoint")
    def commit(state,seen):
        nonlocal previous,prepared
        member=state['search']['best'];css=emit(member['model'])
        canonical=(previous['canonical_css'] if previous and previous['member']['css_sha256']==member['css_sha256'] else canonical_for(native,css))
        winner=previous if previous and not previous['replayed'] and previous['member']==member else make_winner(target,member,canonical,runtime['mode'])
        # The previous winner is immutable during this search; only checkpoint
        # and new fingerprints vary. Seal once per actual winner generation.
        if winner is not previous or prepared is None:prepared=sealed(winner)
        answer=store.commit(jid,idx,owner,state,seen,winner,dynamic=dynamic,prepared_winner=prepared)
        previous=winner
        if observer is not None:observer(state['search'])
        pause,cap=answer if dynamic else (answer,None)
        if pause=='yield':raise Yielded()
        if pause or shutdown is not None and shutdown.is_set():raise Paused()
        return cap
    peer=(lambda l1,keys:store.peer_candidate(jid,idx,owner,target,runtime,l1,keys)) if cfg.get('async_cooperation') else None
    if peer and cfg.get('peer_diversity'):
        from pic2gtk.optimization.diversity import due
        def diverse(l1,keys):
            if not due(cfg['peer_diversity'],idx,session.last):return None
            return store.peer_candidate(jid,idx,owner,target,runtime,l1,keys)
        peer=diverse
    elif dynamic and peer:
        # Keep independent explorer islands, and avoid polling/decompressing
        # other winners at every dispatch. Native peer remeasurement is unchanged.
        def selective(l1,keys):
            nonlocal polls
            polls+=1
            if idx%4==0 or polls%4!=1:return None
            return store.peer_candidate(jid,idx,owner,target,runtime,l1,keys)
        polls=0
        peer=selective
    session=Session(target,seen,saved,commit,warm=cfg.get('chain_warm',{}).get(str(idx),cfg['warm']),peer=peer,cost_aware=cfg.get('cost_aware',False),dynamic_budget=dynamic)
    before=native.physical
    try:
        result,frame=search(native,target,row['cap'],row['seed'],beam_width=cfg['beam_width'],epochs=cfg['patience'],session=session,alpha_aware=True,continuous=True,adaptive_math=cfg.get("adaptive_math",False),escape_start=benchmark_escape)
    except Yielded:
        return None  # atomic release already committed
    except Paused:
        store.leave(jid,idx,owner,'paused');return None
    require(session.last is not None,'missing final checkpoint');member=session.last['search']['best'];require(result['physical']==session.last['search']['physical'] and result['l1']==member['l1'] and result['css_sha256']==member['css_sha256'] and sha(frame.tobytes())==member['frame']['sha256'],'final checkpoint drift')
    require(native.physical-before==result['physical']-(saved['search']['physical'] if saved else 0),'physical accounting across resume')
    before=native.physical
    try:
        with span('native_replay'):verified=replay_frame(native,result['model'],w,h)
    except BaseException:
        store.validation(jid,idx,owner,native.physical-before);raise
    replay=native.physical-before
    if not np.array_equal(frame,verified) or native.last_canonical!=previous['canonical_css']:
        if getattr(native,"isolation",None):native.isolation.quarantine()
        store.validation(jid,idx,owner,replay)
        raise ValueError('final native replay drift: expected '+sha(frame.tobytes())+' actual '+sha(verified.tobytes())+' canonical_equal='+str(native.last_canonical==previous['canonical_css']))
    winner=make_winner(target,member,native.last_canonical,runtime['mode'],True)
    # Presentation work is kept outside search/replay/extension budgets.
    with span('presentation'):proof,draws=build_presentation(native,result['model'],verified)
    winner['compact_draws']=draws
    if proof is not None:winner['compact']=proof
    with span('presentation'):variant=build_border_variant(native,winner,target,verified)
    if variant is not None:winner['border_variant']=variant
    before=native.physical
    with span('presentation'):
        alternative,trial_draws=build_recommendation(native,winner,target,verified,
            [r['model'] for r in session.last['search']['beam']+[a[1] for a in session.last['policy']['archive']]
             if r['l1']<=member['l1']+target.size//4])
    winner['recommendation_draws']=trial_draws
    winner['recommendation_pair_draws']=native.physical-before
    if alternative is not None:winner['recommendation']=alternative
    store.finish(jid,idx,owner,winner,result['physical'],result['seconds'],result['stop'],replay);return result


def run_scale(store,native,runtime,sid,owner):
    row,winner,ref=store.scale_load(sid,owner,runtime);m=winner['member']['model'];before=native.physical;f=native.frame(m,row['w'],row['h']);require(native.last_canonical==winner['canonical_css'],'scale canonical drift')
    result=dict(source_sha=row['source_sha'],css_sha256=winner['member']['css_sha256'],size=[row['w'],row['h']],frame=pack_frame(f),reference_sha256=sha(ref.tobytes()) if ref is not None else None,metrics=metrics(ref,f) if ref is not None else None,physical=native.physical-before,runtime=runtime,scope='native preview without reference' if ref is None else 'comparison against supplied same-family PNG at requested size')
    if winner.get('compact') and hasattr(native,'widgets'):
        proof=winner['compact'];result['compact_css_sha256']=proof['css_sha256'];result['compact_physical']=1
        try:
            q=render_compact(native.widgets.direct.render,proof['css'],row['w'],row['h'])
            result['compact_matches']=bool(np.array_equal(q,f))
        except (ValueError,RuntimeError):
            result['compact_matches']=False
    store.scale_finish(sid,owner,result);return result


def import_qualified(store,native,raw,css):
    """Explicit legacy winner transfer only. Never open old DB/checkpoints writable."""
    t=png_decode(raw);h,w=t.shape[:2];qualify(css);m=import_css(css,t.shape);before=native.physical;a=native.css_frame(css,w,h);b=native.frame(m,w,h);require(np.array_equal(a,b),'legacy source / normalized model drift')
    # Re-render the normalized model for independent replay before remembering.
    f=replay_frame(native,m,w,h);require(np.array_equal(b,f),'legacy winner native replay drift');member=member_out(Member(m,f,l1(t,f),emit(m),0));winner=make_winner(t,member,native.last_canonical,native.info['mode'],True)
    store.import_memory(raw,t,winner,runtime_of(native),'explicit external CSS; native source/model parity and replay');return dict(mae=winner['metrics']['mae'],physical=native.physical-before,css_sha256=member['css_sha256'],runtime=runtime_of(native))
