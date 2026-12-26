"""Bounded donation of a dynamic donor's own unused lease, at a durable boundary."""
from pic2gtk.core.integrity import require

LIMIT=128
SCHEMA='tail-donation-v1'

def settings():
    return dict(schema=SCHEMA,events=[])

def plan(state,rows,idx,cost,workers,quantum,reserve):
    # No speculation while other islands are waiting, or while free reserve
    # already exists. Never take another owner's running lease.
    if reserve or len(state['events'])>=LIMIT or any(r['l1']==0 for r in rows):return None
    if any(r['status'] in ('queued','paused','interrupted','error') for r in rows):return None
    active=sum(r['status']=='running' for r in rows)
    idle=max(0,workers-active)
    donor=rows[idx];remaining=donor['cap']-donor['physical']
    if not idle or donor['status']!='running' or donor['l1'] is None:return None
    # At least 256 native draws per recipient; leave the donor at least half
    # of its remaining budget and enough depth for several dispatches.
    minimum=256*cost
    if remaining<4*minimum:return None
    candidates=sorted((r for r in rows if r['status']=='done' and r['stop']=='budget' and r['l1'] is not None and r['cap']==r['physical']),key=lambda r:(r['l1'],r['idx']))
    n=min(idle,len(candidates),remaining//(4*minimum))
    if n<=0:return None
    # Each donation must fit the existing grant bound; one grant/recipient.
    each=min(quantum,remaining//(2*n)//cost*cost)
    if each<minimum:return None
    return dict(donor=idx,physical=donor['physical'],old_cap=donor['cap'],new_cap=donor['cap']-each*n,
                grants=[[r['idx'],each,r['physical']] for r in candidates[:n]],active=active,workers=workers)

def verify(state,rows,dynamic,cost):
    require(type(state) is dict and set(state)=={'schema','events'} and state['schema']==SCHEMA and type(state['events']) is list and len(state['events'])<=LIMIT,'tail ledger schema')
    given=[0]*len(rows);received=[0]*len(rows);last=[0]*len(rows)
    for e in state['events']:
        require(set(e)=={'donor','physical','old_cap','new_cap','grants','active','workers'} and all(type(e[k]) is int for k in ('donor','physical','old_cap','new_cap','active','workers')),'tail event')
        i=e['donor'];require(0<=i<len(rows) and last[i]<=e['physical']<=rows[i]['physical'] and 0<e['physical']<=e['new_cap']<e['old_cap'] and all(e[k]%cost==0 for k in ('physical','new_cap','old_cap')),'tail donor bound')
        require(0<e['active']<e['workers']<=len(rows) and 1<=len(e['grants'])<=e['workers']-e['active'],'tail idle slots')
        ids=set();total=0
        for g in e['grants']:
            require(type(g) is list and len(g)==3 and all(type(v) is int for v in g),'tail recipient record')
            j,amount,physical=g
            require(0<=j<len(rows) and j!=i and j not in ids and 256*cost<=amount<=dynamic['quantum'] and amount%cost==0 and 0<physical<=rows[j]['physical'] and physical%cost==0,'tail recipient bound')
            ids.add(j);total+=amount;received[j]+=amount
        require(total==e['old_cap']-e['new_cap'] and total*2<=e['old_cap']-e['physical'],'tail conservation')
        given[i]+=total;last[i]=e['physical']
    require(all(given[i]<=dynamic['returned'][i] and received[i]<=dynamic['granted'][i] for i in range(len(rows))),'tail dynamic ledger binding')
