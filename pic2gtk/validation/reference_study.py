"""Validate synthetic reference search ledgers."""
from collections import Counter
from pic2gtk.core.integrity import require,sha,encode
from pic2gtk.core.models import emit,qualify,validate
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.optimization.optimize import l1

def audit_reference(ref,target,case,config,mode):
    """Independently count accepted native pairs from the compact ledgers.
    Profile counters include rejected attempts, so are not enough on their own.
    No claim to replay all discarded candidates.
    """
    require(ref['target_sha256']==case['target_sha256'] and ref['optimizer']==mode,'RC3 identity')
    q=ref['request'];require(q==request(case,config,mode),'reference request binding')
    ex=ref['execution'];rt=config['runtime'];require(ex['gtk']==rt['gtk'] and ex['numpy']==rt['numpy'] and ex['python']==rt['python'] and ex['scope']=='native','RC3/P1 runtime drift')
    require(len(ref['stages'])==2,'RC3 stage count');lastp=lastr=0;lastscore=None;lastattempt=0;phase_index=0;seen=set();counts=[]
    for stage,cap in zip(ref['stages'],(config['bootstrap'],config['bootstrap']+config['additional'])):
        require(stage['cap']==cap and stage['reserved']<=cap and lastp<=stage['physical']<=stage['reserved'] and lastr<=stage['reserved'],'reference cap')
        f=unpack_frame(stage['frame']);require(f.shape==target.shape and l1(target,f)==stage['l1'] and stage['mae']==stage['l1']/target.size and (lastscore is None or stage['l1']<=lastscore),'RC3 winner pixels/monotonicity')
        qualify(stage['css']);require(sha(stage['css'].encode())==stage['css_sha256'],'RC3 CSS hash')
        total=reserved=0;measured=Counter();qualified=Counter();gains=Counter()
        for phase in stage['phases']:
            require(phase['name']==f'phase_{phase_index:06d}' and len(phase['record_sha256'])==64,'phase order');phase_index+=1
            ph=0
            for row in phase['ledger']:
                h,a,lane,n,ok,gain,err=row
                require(h not in seen and len(h)==64 and type(a) is int and a>lastattempt and type(n) is int and 0<=n<=2 and type(ok) is bool and type(gain) is bool and (not gain or ok) and ((ok and n==2 and err is None) or (not ok and isinstance(err,str))),'reference ledger')
                seen.add(h);lastattempt=a;ph+=n;measured[lane]+=1
                if ok:qualified[lane]+=1
                if gain:gains[lane]+=1
            require(ph==phase['physical'] and phase['reserved']==2*len(phase['ledger']),'phase accounting')
            total+=ph;reserved+=phase['reserved']
        prof=stage['profile'];require(prof['sealed'] and prof['optimizer']['mode']==mode and prof['physical_delta']==total and prof['reserved']==stage['reserved'] and prof['measured']==dict(measured) and prof['gains']==dict(gains),'profile/ledger consistency')
        require(total==stage['physical']-lastp and reserved==stage['reserved']-lastr,'stage accounting')
        require(stage['stop'] in ('budget','exact','exhausted') and stage['seconds']>=0,'stage status')
        counts.append(dict(physical=total,reserved=reserved,seed_pairs=qualified.get('seed',0),adaptive_pairs=sum(n for k,n in qualified.items() if k.startswith(('poll:','block:'))),qualified=dict(qualified)))
        lastp,lastr,lastscore=stage['physical'],stage['reserved'],stage['l1']
    return counts

def request(c,config,mode):
    return dict(budget=config['bootstrap']+config['additional'],memory=False,margins=None,trim=False,seed_css=emit(c['start']) if c['start'] is not None else '',storage='compact',workers='serial',optimizer=mode,seed_offset=c['seed'])
