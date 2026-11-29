from django.db import transaction
from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.response import Response
from .access import ScopedAdmin
from .models import Script,ScriptResource,AuditLog

@api_view(['POST'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def archive(request,resource_id):
    stage=get_object_or_404(ScriptResource.all_objects,pk=resource_id,parent__isnull=True)
    script=Script.objects.select_for_update().get(pk=stage.script_id)
    stage.refresh_from_db()
    if stage.archived_at:return Response({'id':str(stage.pk)})
    assignments=list(script.assignments.select_for_update())
    ids=[stage.pk,*ScriptResource.all_objects.filter(parent=stage).values_list('pk',flat=True)]
    if script.assignments.filter(quiz_attempts__resource_id__in=ids,quiz_attempts__finished_at__isnull=True).exists():
        return Response({'detail':'این مرحله آزمون فعال دارد؛ پس از پایان آزمون بایگانی کنید.'},status=409)
    ScriptResource.all_objects.filter(pk__in=ids).update(archived_at=timezone.now())
    from .views import _advance_script_stage
    for assignment in assignments:
        if assignment.ended_at:
            continue
        snapshot=assignment.result_snapshot
        snapshot={**snapshot,'pending_reviews':[key for key in snapshot.get('pending_reviews',[]) if key!=str(stage.pk)]}
        assignment.result_snapshot=snapshot;assignment.save(update_fields=['result_snapshot'])
        assignment.progress.filter(resource_id__in=ids).update(last_heartbeat_at=None,last_page_heartbeat_at=None)
        if not assignment.progress.filter(resource__archived_at__isnull=True,state__in=['available','in_progress']).exists():
            _advance_script_stage(assignment,stage,timezone.now())
    AuditLog.objects.create(actor=request.user,action='stage_archived',object_type='script_resource',object_id=str(stage.pk),metadata={'results_preserved':True,'script_id':str(script.pk)})
    return Response({'id':str(stage.pk)})

@api_view(['GET','POST'])
@permission_classes([ScopedAdmin])
@transaction.atomic
def library(request):
    if request.method=='GET':
        if request.query_params.get('choices')=='1':
            return Response(list(Script.objects.filter(archived_at__isnull=True).values('id','title')))
        from django.db.models import Prefetch
        rows=ScriptResource.all_objects.filter(archived_at__isnull=False,parent__isnull=True).select_related('script').prefetch_related(Prefetch('children',queryset=ScriptResource.all_objects.order_by('ordering','id'),to_attr='archived_children')).order_by('-archived_at')
        return Response([{'id':str(r.pk),'title':r.title,'kind':r.kind,'script':r.script.title,'script_id':str(r.script_id),'archived_at':r.archived_at,'resources':len(r.archived_children),'children':[{'id':str(c.pk),'title':c.title,'kind':c.kind} for c in r.archived_children]} for r in rows])
    source=get_object_or_404(ScriptResource.all_objects,pk=request.data.get('archive_id'),archived_at__isnull=False,parent__isnull=True)
    script=get_object_or_404(Script.objects.select_for_update(),pk=request.data.get('script_id'),archived_at__isnull=True)
    from .script_curriculum import freeze_before_addition,sync_assignments
    from .script_policy import policy_for
    freeze_before_addition(script)
    fields=['title','kind','required','estimated_seconds','quiz_time_limit_seconds','source_duration_seconds','text_content','storage_key','mime_type','file_size','quiz']
    ordering=(script.resources.filter(parent__isnull=True).aggregate(n=Max('ordering'))['n'] or 0)+1
    copy=ScriptResource.objects.create(script=script,ordering=ordering,**{k:getattr(source,k) for k in fields})
    for child in ScriptResource.all_objects.filter(parent=source).order_by('ordering','id'):
        ScriptResource.objects.create(script=script,parent=copy,ordering=child.ordering,**{k:getattr(child,k) for k in fields})
    if policy_for(script)['include_new_stages']:sync_assignments(script)
    AuditLog.objects.create(actor=request.user,action='stage_archive_reused',object_type='script_resource',object_id=str(copy.pk),metadata={'archive_id':str(source.pk)})
    return Response({'id':str(copy.pk)},status=201)
