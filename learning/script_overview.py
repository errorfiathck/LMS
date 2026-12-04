from datetime import timedelta
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.response import Response
from .access import ScopedAdmin
from .models import Script,ScriptAssignment

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def overview(request):
    from .personnel import require
    require(request,'training')
    end=timezone.now();start=(end.astimezone(__import__('zoneinfo').ZoneInfo('Asia/Tehran'))-timedelta(days=9)).replace(hour=0,minute=0,second=0,microsecond=0)
    assignments=ScriptAssignment.objects.filter(assigned_at__gte=start,assigned_at__lte=end)
    return Response({'recent_people':assignments.values('user_id').distinct().count(),'recent_assignments':assignments.count(),'start':start.isoformat(),'end':end.isoformat(),'scripts':list(Script.objects.filter(archived_at__isnull=True).values('id','title','is_published'))})

@api_view(['GET'])
@permission_classes([ScopedAdmin])
def recent_progress(request):
    from .script_progress import ProgressFilters,progress_rows,STATUSES,export_csv
    from .progress_metrics import performance_metrics
    from .personnel_models import Team
    from .performance_highlights import performance_highlight
    from .iranian_dates import TEHRAN
    form=ProgressFilters(data=request.query_params);form.is_valid(raise_exception=True)
    filters=form.validated_data
    now=timezone.now();start=(now.astimezone(TEHRAN)-timedelta(days=9)).replace(hour=0,minute=0,second=0,microsecond=0)
    rows=[];summary={s:0 for s in STATUSES};exams=[]
    for script in Script.objects.filter(assignments__assigned_at__gte=start,assignments__assigned_at__lte=now).distinct():
        found,_,tests=progress_rows(script,filters);exams+=tests
        for row in found:
            if start<=row['assigned_at']<=now:
                row['script_id']=str(script.pk);row['script_title']=script.title;rows.append(row);summary[row['status']]+=1
    rows.sort(key=lambda r:(r['name'],r['assignment_id']))
    size=filters['page_size'];page=min(filters['page'],max(1,(len(rows)+size-1)//size))
    displayed=rows if filters.get('export') else rows[(page-1)*size:page*size]
    metrics=performance_metrics([r['assignment_id'] for r in displayed])
    for row in displayed:
        row.update(metrics[row['assignment_id']]);row['performance']=performance_highlight(started=bool(row['started_at'] or row['completed_stages'] or row['active_days']),completed=row['completed_stages']==row['total_stages'] and bool(row['total_stages']),average=row['average_score'],failed=row['outcome']=='failed')
    if filters.get('export'):return export_csv(rows)
    return Response({'results':displayed,'count':len(rows),'summary':summary,'page':page,'exams':exams,'teams':list(Team.objects.filter(deleted_at__isnull=True).values('id','name'))})
