"""Experimental deterministic cost proxy, never a native score substitute."""
def next_cost_lane(spent, gain, attempts, analytical, cost, pixels):
    from pic2gtk.reconstruction.policy import next_lane, LANES
    # Retain identical startup and fairness boundaries as the protected policy.
    a,b=LANES
    total=sum(spent.values())
    if not all(attempts.values()) or any(4*spent[lane]<total and attempts[lane]<=attempts[LANES[1-LANES.index(lane)]]+1 for lane in LANES) or abs(attempts[a]-attempts[b])>3:
        return next_lane(spent,gain,attempts,cost)
    # A full analytical image evaluation has a pixel-dependent cost; counts
    # are an intentionally coarse proxy (not measured elapsed time).
    weight=max(1,(pixels+1023)//1024)
    wa=spent[a]+weight*analytical[a]+64*cost
    wb=spent[b]+weight*analytical[b]+64*cost
    left=(gain[a]+1)*wb;right=(gain[b]+1)*wa
    return a if left>right else b if right>left else min(LANES,key=lambda x:(spent[x],attempts[x],LANES.index(x)))
