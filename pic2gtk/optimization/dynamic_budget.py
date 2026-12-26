"""Non-barrier, fixed-total native budget scheduling.

Only a chain's OWNER extends its cap at a durable grant boundary. Each
non-exhausted explorer remains eligible; higher-quality/productive chains
receive larger leases, not exclusive ownership of all remaining budget.
"""
import math
from pic2gtk.core.integrity import require
from pic2gtk.optimization.depth import split

SCHEMA='dynamic-budget-v1'
CONVERTED='dynamic-budget-converted-v1'

def initial(budget,n,cost):
    require(type(budget) is int and budget>=32*n and budget%cost==0,'dynamic budget')
    unit=max(256*cost,min(2048*cost,budget//(8*n)//cost*cost))
    # Avoid starving the initial analytical shortlist in short jobs, but
    # retain at least half the budget for dynamic allocation when possible.
    fraction=max(budget//4//cost*cost,min(budget//2//cost*cost,90*cost*n))
    pilot=min(budget,max(32*n,min(n*unit,fraction)))
    caps=split(pilot,n,cost)
    return caps,dict(schema=SCHEMA,original=budget,extra=0,quantum=unit,
        reserve=budget-pilot,initial=caps,granted=[0]*n,returned=[0]*n,
        grants=[0]*n,samples=[None]*n)

def convert(rows,budget,cost,async_flag):
    _,state=initial(budget,len(rows),cost)
    state.update(schema=CONVERTED,initial=[r['cap'] for r in rows],reserve=0,
                 baseline_physical=[r['physical'] for r in rows],baseline_async=async_flag)
    verify(state,rows,budget,cost)
    return state

def productivity(state,r):
    old=state['samples'][r['idx']]
    if old is None or r['l1'] is None or r['physical']<=old['physical']:
        return 0.
    return max(0,old['l1']-r['l1'])/max(1,r['physical']-old['physical'])

def time_gain(state,r):
    old=state['samples'][r['idx']]
    if old is None or r['l1'] is None or r['physical']<=old['physical']:
        return 0.
    elapsed=r['seconds']-old['seconds']
    return max(0,old['l1']-r['l1'])/elapsed if elapsed>=.001 else 0.

def matched_pilot(pilot):
    """Standardize both groups to identical depth weights, no extrapolation."""
    from statistics import median
    from pic2gtk.optimization.diversity import explorer
    strata={}
    for i,sample in enumerate(pilot):
        if sample and sample['physical']>0:
            group=0 if explorer(i) else 1
            strata.setdefault(sample['physical'],[[],[]])[group].append(sample['l1'])
    pairs=[]
    for depth,(left,right) in sorted(strata.items()):
        weight=min(len(left),len(right))
        if weight>=2:
            pairs.append(dict(depth=depth,counts=[len(left),len(right)],weight=weight,
                              explore=median(left),exchange=median(right)))
    counts=[sum(p['counts'][i] for p in pairs) for i in range(2)]
    if not pairs or sum(counts)*4<3*len(pilot):
        return None
    def average(k):
        return sum(p['weight']*p[k] for p in pairs)/sum(p['weight'] for p in pairs)
    def preference(a,b):
        if abs(a-b)<=.02*max(a,b):return 'balanced'
        return 'explore' if a<b else 'exchange'
    a,b=average('explore'),average('exchange')
    strong={preference(p['explore'],p['exchange']) for p in pairs}-{'balanced'}
    mode=preference(a,b) if len(strong)<=1 else 'balanced'
    return dict(mode=mode,explore=a,exchange=b,counts=counts,depths=pairs)


def workload(state,rows,idx,pilot):
    from statistics import median
    from pic2gtk.optimization.diversity import explorer
    match=matched_pilot(pilot)
    if not match:return None
    mode=match['mode']
    r=rows[idx]
    gains=[time_gain(state,x) for x in rows if x['l1'] is not None]
    gain=time_gain(state,r)
    active=gain>0 and gain>=median(gains)
    favored=mode!='balanced' and explorer(idx)==(mode=='explore')
    return dict(**match,
                gain_per_second=gain,productive=active,favored=favored)

def diversity(feedback,rows,idx):
    # A score tie alone is never evidence of identical models.
    signatures=feedback.get('signatures',{})
    valid={x['idx']:signatures[str(x['idx'])] for x in rows
           if str(x['idx']) in signatures and x['status'] not in ('error','interrupted')
           and x['l1'] is not None}
    if idx not in valid:return {}
    css,shape=valid[idx]
    return dict(copies=sum(v[0]==css for v in valid.values()),
                family_size=sum(v[1]==shape for v in valid.values()),
                distinct_css=len({v[0] for v in valid.values()}),
                distinct_families=len({v[1] for v in valid.values()}))


def rotate(state,physical,waiting,cost):
    """Bound the head start while amortizing cold resume across a full lease."""
    return (waiting is not None and state['reserve']>=cost and
            physical-waiting>=state['quantum'])


def fair_share(state,rows,idx,cost,requested):
    """Protect one lease for each other live island before spending surplus."""
    # For short jobs retain half the reserve for ranking. With two or more
    # leases per chain, protect up to 1.5 leases against arrival-order bias.
    reserve=state['original']-sum(state['initial'])
    share=min(state['quantum'],reserve//(2*len(rows)*cost)*cost)
    if reserve>=2*state['quantum']*len(rows):
        share=(3*state['quantum']//(2*cost))*cost
    pending=sum(x['idx']!=idx and not state['grants'][x['idx']]
                and x['status'] in ('running','queued','paused') for x in rows)
    first=not state['grants'][idx]
    share=min(share,state['reserve']//max(1,pending+int(first))//cost*cost)
    cap=state['reserve']-pending*share
    return min(cap,max(requested,share if first else 0))


def grant(state,rows,idx,cost,*,manual=False,feedback=None):
    """Mutates only aggregate lease ledger, within caller's transaction."""
    r=rows[idx];available=state['reserve']
    if available<cost or any(x['l1']==0 for x in rows) or r['l1'] is None:
        return 0
    eligible=[x for x in rows if x['l1'] is not None and
        (x['status']!='done' or x['stop']=='budget' or manual and x['stop']=='portfolio-exhausted')]
    if r not in eligible:return 0
    if feedback is not None and not state['grants'][idx]:
        # A first lease must not lose rank to deeper incumbent searches.
        eligible=[x for x in eligible if x['physical']==r['physical']]
    ranked=sorted(eligible,key=lambda x:(x['l1'],-productivity(state,x),x['idx']))
    productive=sorted(eligible,key=lambda x:(-time_gain(state,x),-productivity(state,x),x['l1'],x['idx']))
    q=state['quantum'];rank=ranked.index(r)
    if rank<max(1,(len(ranked)+2)//3) or productive[0]==r and time_gain(state,r)>0:
        q*=2
    elif rank>=max(1,(2*len(ranked)+2)//3) and productivity(state,r)==0:
        q=max(224*cost,q//2)
    weight=1.
    info=workload(state,rows,idx,feedback["pilot"]) if feedback is not None else None
    if info:
        info.update(diversity(feedback,rows,idx))
        if info['productive']:
            weight=1.5
        elif info.get('copies',0)>=3 and state['samples'][idx] and time_gain(state,r)==0:
            weight=.6
        elif info.get('family_size')==1 and r['l1']<=ranked[0]['l1']*1.025:
            weight=1.25
        elif info['favored']:
            weight=1.2
        elif state['samples'][idx] and rank>=len(ranked)//2 and time_gain(state,r)==0:
            weight=.65
    # Near the tail, leave room for every other unfinished explorer.
    live=sum(x['status'] in ('running','queued','paused','interrupted','error') or x['idx']==idx for x in rows)
    q=min(q,max(112*cost,available//max(1,live)//cost*cost))
    if info:
        q=min(2*state['quantum'],max(cost,int(q*weight)//cost*cost))
    if feedback is not None:
        # Continuous ties in score and progress must not create an index bonus.
        if len(eligible)>1 and all(x['l1']==r['l1'] and not productivity(state,x) for x in eligible):
            q=min(q,state['quantum'])
        q=fair_share(state,rows,idx,cost,q)
    add=min(available,q//cost*cost)
    if not add:return 0
    if feedback is not None:
        key='neutral' if not info else 'duplicate' if weight==.6 else 'rare' if weight==1.25 else 'progress' if weight==1.5 else 'other'
        tally=feedback.setdefault('allocation_counts',{})
        tally[key]=tally.get(key,0)+1
    if info and add:
        feedback['last']=dict(info,chain=idx,weight=weight,grant=add)
        feedback['decisions']=feedback.get('decisions',0)+1
        feedback['by_mode'][info['mode']]+=add
    state['reserve']-=add;state['granted'][idx]+=add;state['grants'][idx]+=1
    state['samples'][idx]=dict(physical=r['physical'],l1=r['l1'],seconds=r['seconds'])
    return add

def verify(state,rows,budget,cost):
    n=len(rows)
    keys={'schema','original','extra','quantum','reserve','initial','granted','returned','grants','samples'}
    require(type(state) is dict and state.get('schema') in (SCHEMA,CONVERTED),'dynamic schema')
    converted=state['schema']==CONVERTED
    require(set(state)==keys|({'baseline_physical','baseline_async'} if converted else set()),'dynamic fields')
    for k in ('original','extra','reserve','quantum'):
        require(type(state[k]) is int and state[k]>=0 and state[k]%cost==0,'dynamic scalar ledger')
    caps,ref=initial(state['original'],n,cost)
    if converted:
        caps=state['initial'];ref['reserve']=0
        require(type(caps) is list and len(caps)==n and all(type(x) is int and x>=0 and x%cost==0 for x in caps) and sum(caps)==state['original'],'converted caps')
        baseline=state['baseline_physical']
        require(type(state['baseline_async']) is bool and type(baseline) is list and len(baseline)==n and all(type(x) is int and 0<=x<=min(caps[i],rows[i]['physical']) and x%cost==0 for i,x in enumerate(baseline)),'converted baseline')
    require(state['initial']==caps and state['quantum']==ref['quantum'] and state['original']+state['extra']==budget,'dynamic initial ledger')
    for k in ('granted','returned','grants'):
        require(type(state[k]) is list and len(state[k])==n and all(type(x) is int and x>=0 and (k=='grants' or x%cost==0) for x in state[k]),'dynamic chain ledger')
    require(type(state['samples']) is list and len(state['samples'])==n,'dynamic samples')
    for i,r in enumerate(rows):
        a,b,count=state['granted'][i],state['returned'][i],state['grants'][i]
        require(caps[i]+a-b==r['cap'] and r['physical']<=r['cap'] and count*cost<=a<=count*2*state['quantum'],'dynamic cap/grant accounting')
        sample=state['samples'][i]
        require((sample is None)==(count==0),'dynamic sample presence')
        if sample is not None:
            require(set(sample)=={'physical','l1','seconds'} and type(sample['seconds']) in (int,float) and math.isfinite(sample['seconds']) and sample['seconds']>=0 and type(sample['physical']) is int and 0<sample['physical']<=r['physical'] and sample['physical']%cost==0 and type(sample['l1']) is int and r['l1'] is not None and sample['l1']>=r['l1']>=0,'dynamic sample ancestry')
    require(ref['reserve']+state['extra']+sum(state['returned'])-sum(state['granted'])==state['reserve'] and sum(r['cap'] for r in rows)+state['reserve']==budget,'dynamic budget conservation')
