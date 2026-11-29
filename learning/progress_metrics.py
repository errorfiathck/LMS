"""Bulk, read-only performance summaries with Tehran active-day denominators."""
from collections import defaultdict
from datetime import datetime,time,timedelta
from django.utils import timezone
from .iranian_dates import TEHRAN
from .models import QuizAttempt,TrainingTimeInterval,ScriptActivityEvent,ScriptResourceProgress

def performance_metrics(ids):
    data={str(pk):{'days':set(),'page':defaultdict(list),'engaged':defaultdict(list),'scores':[],'attempts':0,'failed':0,'unanswered':0,'started_at':None} for pk in ids}
    def span(item,left,right,engaged,visible):
        left=left.astimezone(TEHRAN);right=min(right,timezone.now()).astimezone(TEHRAN)
        while left<right:
            day=left.date();end=min(right,datetime.combine(day+timedelta(days=1),time.min,TEHRAN))
            pair=(left.timestamp(),end.timestamp())
            if engaged:item['days'].add(day);item['engaged'][day].append(pair)
            if visible or engaged:item['page'][day].append(pair)
            left=end
    for interval in TrainingTimeInterval.objects.filter(assignment_id__in=ids).values('assignment_id','start','end','state','visible').iterator():
        item=data[str(interval['assignment_id'])]
        span(item,interval['start'],interval['end'],interval['state'] in ('active','background_audio','note_taking','exam'),interval['visible'] and interval['state']!='disconnected')
    for attempt in QuizAttempt.objects.filter(assignment_id__in=ids).values('assignment_id','started_at','finished_at','score','passed','unanswered').iterator():
        item=data[str(attempt['assignment_id'])];item['days'].add(attempt['started_at'].astimezone(TEHRAN).date())
        if item['started_at'] is None or attempt['started_at']<item['started_at']:item['started_at']=attempt['started_at']
        if attempt['finished_at']:
            item['attempts']+=1;item['failed']+=not attempt['passed'];item['unanswered']+=attempt['unanswered']
            if attempt['score'] is not None:item['scores'].append(attempt['score'])
    for event in ScriptActivityEvent.objects.filter(assignment_id__in=ids,action='exam_presence').values('assignment_id','metadata').iterator():
        try:span(data[str(event['assignment_id'])],datetime.fromisoformat(event['metadata']['start']),datetime.fromisoformat(event['metadata']['end']),True,True)
        except (KeyError,ValueError,TypeError):continue
    for progress in ScriptResourceProgress.objects.filter(assignment_id__in=ids,completed_at__isnull=False).values('assignment_id','completed_at'):
        data[str(progress['assignment_id'])]['days'].add(progress['completed_at'].astimezone(TEHRAN).date())
    def union(parts):
        end=None;total=0
        for left,right in sorted(parts):
            total+=max(0,right-max(left,end if end is not None else left));end=max(right,end or right)
        return total
    result={}
    for pk,item in data.items():
        days=item['days'];scores=item['scores'];count=len(days)
        result[pk]={'active_days':count,'average_page_seconds':sum(union(item['page'][day]) for day in days)/count if count and item['page'] else None,'average_engaged_seconds':sum(union(item['engaged'][day]) for day in days)/count if count and item['engaged'] else None,'average_score':sum(scores)/len(scores) if scores else None,'highest_score':max(scores) if scores else None,'lowest_score':min(scores) if scores else None,'finished_attempts':item['attempts'],'failed_attempts':item['failed'],'unanswered_questions':item['unanswered'],'started_at':item['started_at']}
    return result
