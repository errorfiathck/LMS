"""Display-only learning highlights; never change results or impose penalties."""
def performance_highlight(*,started=False,completed=False,average=None,failed=False):
    if failed:return 'poor'
    if not started and not completed:return 'not_started'
    if average is not None and average<75:return 'poor'
    if completed:return 'good'
    if average is not None and average>=75:return 'good'
    return 'neutral'

def combine_highlights(values):
    values=list(values)
    if 'poor' in values:return 'poor'
    if values and all(v=='not_started' for v in values):return 'not_started'
    if values and all(v=='good' for v in values):return 'good'
    return 'neutral'
