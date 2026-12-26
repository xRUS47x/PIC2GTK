"""Conservative portfolio diversity. Policy is persisted per new async job.

Only donor ordering and opportunities to exchange change. Native acceptance,
quarantine, search budgets and safety checks remain authoritative.
"""
from collections import Counter

def settings(cost):
    return dict(schema='peer-diversity-v1',period=4,cooldown_physical=256*cost,window_basis_points=250)

def explorer(idx):
    return idx%4==0

def due(cfg,idx,state):
    if explorer(idx) or state is None:return False
    policy=state['policy'];physical=state['search']['physical']
    last=policy['peer_exchange']['last']
    return ((policy['dispatch_count']+idx)%cfg['period']==0
            and (last is None or physical-last['local_physical']>=cfg['cooldown_physical']))

def upper(cfg,score):
    return score+score*cfg['window_basis_points']//10000

def select(candidates,*,population=0):
    # Do not amplify a majority through small improvements. A clearly
    # better peer still passes the caller's strict score and replay checks.
    if population:
        copies=Counter(c['member']['css_sha256'] for c in candidates)
        candidates=[c for c in candidates if 2*copies[c['member']['css_sha256']]<population
                    or c.get('breakthrough',False)]

    if not candidates:return None
    counts=Counter(c['member']['css_sha256'] for c in candidates)
    return min(candidates,key=lambda c:(counts[c['member']['css_sha256']],c['member']['l1'],c['source_idx']))

def summary(chains,cfg):
    winners=[c for c in chains if c.get('css_sha256')]
    best=min((c['l1'] for c in winners),default=None)
    return dict(policy=cfg,protected_chains=sum(explorer(c['idx']) for c in chains) if cfg else 0,
                winner_css_unique=len({c['css_sha256'] for c in winners}),winners=len(winners),
                best_score_chains=sum(c['l1']==best for c in winners),
                peer_receives=sum(c.get('peer_exchange',{}).get('received',0) for c in chains))
