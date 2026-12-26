"""Experimental, deterministic staged allocation of a fixed physical budget.

Only native committed winners influence allocations. Stage transitions occur
after all current claims have finished; no in-flight cap is modified.
"""
from pic2gtk.core.integrity import require

SCHEMA = 'quality-depth-v1'


def split(total, n, cost):
    q, r = divmod(total//cost, n)
    return [(q+(i<r))*cost for i in range(n)]


def initial(budget, chains, cost):
    require(type(budget) is int and budget>=32*chains and budget%cost==0,"depth budget")
    pilot = min(budget, max(32*chains, (budget//4)//cost*cost))
    caps = split(pilot, chains, cost)
    return caps, dict(schema=SCHEMA, reserve=budget-pilot, initial=caps,
                      events=[], stage=1)


def recommend(speed_chains, budget, overlay):
    # Minimum pilot depth for automatic selection, not a measured quality optimum.
    floor = 4096 if overlay else 2048
    return max(1, min(speed_chains, max(1, budget//(4*floor))))


def plan(state, rows, cost, *, manual=False):
    """Select best incumbent and optionally a productive challenger.
    Stage 2 halves the active population; later stages concentrate depth.
    The gain tie-break is based on actual score change since last allocation.
    """
    reserve = state['reserve']
    if reserve < cost or any(r['l1']==0 for r in rows):
        return None
    eligible = [r for r in rows if r['l1'] is not None and
                (r['stop']=='budget' or manual and r['stop']=='portfolio-exhausted')]
    if not eligible:
        return None
    prev = next((e['snapshot'] for e in reversed(state['events']) if e['kind']=='stage'), [])
    baseline = {r['idx']:r for r in prev}
    def gain(r):
        old = baseline.get(r['idx'])
        if old is None or r['physical']<=old['physical']:
            return 0.
        return (old['l1']-r['l1'])/(r['physical']-old['physical'])
    ranked = sorted(eligible,key=lambda r:(r['l1'], -gain(r), r['idx']))
    n = min(len(ranked), max(1, (len(rows)+1)//2) if state['stage']==1 else 2)
    amount = reserve if state['stage']>=2 or manual else max(cost, (reserve//2)//cost*cost)
    n = min(n, amount//cost)
    picked = ranked[:n]
    if n>=2:
        # Keep a productive alternative rather than only duplicating the leader.
        challenger = min(ranked[1:], key=lambda r:(-gain(r),r['l1'],r['idx']))
        if gain(challenger)>0 and challenger not in picked:
            picked[-1]=challenger
    grants = [0]*len(rows)
    for r, add in zip(picked, split(amount,n,cost)):
        grants[r['idx']] = add
    return dict(kind='stage',manual=manual,grants=grants,
                snapshot=[dict(idx=r['idx'],l1=r['l1'],physical=r['physical'],stop=r['stop']) for r in rows])


def verify(state, rows, budget, cost):
    require(type(state) is dict and set(state)=={'schema','reserve','initial','events','stage'} and state['schema']==SCHEMA,'depth schema')
    n=len(rows);caps=state['initial']
    require(type(caps) is list and len(caps)==n and all(type(x) is int and x>=32 and x%cost==0 for x in caps),'depth initial caps')
    caps=list(caps);old=[None]*n
    require(type(state['events']) is list and len(state['events'])<=2048,'depth events')
    # Reconstruct the ledger and every stage choice from the recorded snapshots.
    original=budget-sum(e.get('extra',0) for e in state['events'] if e.get('kind')=='extension')
    initial_caps, replay=initial(original,n,cost)
    require(initial_caps==caps,'depth pilot allocation')
    for e in state['events']:
        if e.get('kind')=='extension':
            a=e.get('extra')
            require(set(e)=={'kind','extra'} and type(a) is int and a>0 and a%cost==0,'depth extension')
            replay['reserve']+=a
        else:
            require(set(e)=={'kind','manual','grants','snapshot'} and e['kind']=='stage' and type(e['manual']) is bool,'depth stage')
            require(not e['manual'] or replay['events'] and replay['events'][-1]['kind']=='extension','depth manual stage provenance')
            snap=e['snapshot'];require(type(snap) is list and len(snap)==n,'depth snapshot')
            for i,r in enumerate(snap):
                require(set(r)=={'idx','l1','physical','stop'} and r['idx']==i and type(r['l1']) is int and r['l1']>=0 and type(r['physical']) is int and 0<r['physical']<=caps[i] and r['physical']%cost==0 and r['stop'] in ('exact','budget','portfolio-exhausted'),'depth snapshot fields')
                require((r['stop']=='exact')==(r['l1']==0) and (r['stop']!='budget' or r['physical']==caps[i]),'depth stop accounting')
                require(rows[i]['physical']>=r['physical'] and rows[i]['l1'] is not None and rows[i]['l1']<=r['l1'] and (old[i] is None or r['physical']>=old[i]['physical'] and r['l1']<=old[i]['l1']),'depth snapshot ancestry')
                old[i]=r
            require(plan(replay,snap,cost,manual=e['manual'])==e,'depth decision replay')
            caps=[x+y for x,y in zip(caps,e['grants'])]
            replay['reserve']-=sum(e['grants']);replay['stage']+=1
        replay['events'].append(e)
    require(replay==state and type(state['reserve']) is int and state['reserve']>=0 and caps==[r['cap'] for r in rows] and sum(caps)+state['reserve']==budget,'depth ledger')
