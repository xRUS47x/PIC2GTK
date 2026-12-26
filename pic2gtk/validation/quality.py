"""Report paired quality measurements without declaring a stable release."""
from pic2gtk.storage.frame_codec import unpack_frame
from pic2gtk.optimization.portfolio import eligible
MAX_RELATIVE_REGRESSION=.10
MAX_ABSOLUTE_REGRESSION=.10

def assess(plan, report):
    """Report outcomes, including tail regression; never auto-enable mathematics."""
    by_id = {c['id']: c for c in plan['cases']}
    severe = []
    for r in report['rows']:
        t = unpack_frame(by_id[r['id']]['target'])
        a, b = r['structural_l1'], r['adaptive_l1']
        # Avoid meaningless large relative changes for near-exact images.
        if b-a > MAX_ABSOLUTE_REGRESSION*t.size and b-a > MAX_RELATIVE_REGRESSION*a:
            severe.append(dict(id=r['id'], structural_mae=a/t.size, adaptive_mae=b/t.size, relative_regression=(b-a)/max(1,a)))
    scale_regressions = [r for r in report['scales'] if r['adaptive_mae']-r['structural_mae'] > max(MAX_ABSOLUTE_REGRESSION,MAX_RELATIVE_REGRESSION*r['structural_mae'])]
    families = {c['family'] for c in plan['cases']}
    seeds = {c['seed'] for c in plan['cases']}
    applicable = [c for c in plan['cases'] if eligible(unpack_frame(c['target']))]
    median_gain = report['median_relative_gain']
    checks = dict(complete=report['incomplete']==0 and len(report['rows'])==len(plan['cases']), native=plan['runtime']['mode']=='canonical-pair', no_severe_regression=not severe, nonnegative_median=median_gain is not None and median_gain>=0, no_severe_scale_regression=not scale_regressions)
    coverage = dict(families=len(families), seeds=len(seeds), eligible_cases=len(applicable), cases=len(plan['cases']), scale_pairs=len(report['scales']))
    return dict(schema='rc5-quality-gate-v1', checks=checks, coverage=coverage, severe=severe, scale_regressions=scale_regressions, median_relative_gain=median_gain, paired_gate='PASS' if all(checks.values()) else 'NO_GO', default='structural', stable='MANUAL_RELEASE_REVIEW_REQUIRED')
