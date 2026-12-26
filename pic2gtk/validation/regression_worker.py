"""Bounded benchmark worker notification helper."""
import queue,time

def wait_message(channel,processes,deadline):
    """Report child initialization failures promptly rather than wait 90 s
    for each never-arriving ready message. Nonzero process exit is fatal."""
    while True:
        left=deadline-time.monotonic()
        if left<=0:raise TimeoutError('benchmark worker deadline')
        try:
            row=channel.get(timeout=min(.1,left))
        except queue.Empty:
            dead=[p for p in processes if p.exitcode not in (None,0)]
            if dead:raise RuntimeError('benchmark worker exited: '+str([(p.pid,p.exitcode) for p in dead]))
            continue
        if 'error' in row:raise RuntimeError(row['error'])
        return row
