"""Compare throughput and quality at matched budgets and times."""

def gate(plan,groups):
    """Report throughput, comparable final loss and wall time frontier separately."""
    results=[]
    for case in plan['cases']:
        for n in plan['workers']:
            by={g['arm']:g for g in groups if g['case']==case and g['workers']==n}
            a,b=by['independent'],by['dynamic']
            if plan['repeats']<3 or plan['mode']!='canonical-pair' or any(g['status']!='MEASURED' for g in (a,b)):
                results.append(dict(case=case,workers=n,status='INCOMPLETE'));continue
            ratio=b['median_draws_per_second']/a['median_draws_per_second']
            same_budget=a['full_budget'] and b['full_budget']
            quality=b['median_l1']<=a['median_l1']
            comparable=[(x['median_l1'],y['median_l1']) for x,y in zip(a['time_frontier'],b['time_frontier']) if x['median_l1'] is not None]
            time_ok=bool(comparable) and all(y is not None and y<=x for x,y in comparable)
            results.append(dict(case=case,workers=n,rate_ratio=ratio,full_budget=same_budget,quality_not_worse=quality,time_frontier_not_worse=time_ok,
                status='PASS' if ratio>=.90 and same_budget and quality and time_ok else 'FAIL'))
    return results
