"""Fixed daily milestones, evaluated after Tehran midnight, once per assignment/day."""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from .models import DailyStageRuleState, ScriptAssignment, ScriptActivityEvent
from .personnel_models import PersonnelRecord
from .script_policy import policy_for
from .script_visibility import visible_resource_ids

TZ = ZoneInfo('Asia/Tehran')
KEYS = ('daily_target_incremental','daily_target_enabled','daily_target_stage','daily_target_fine',
        'daily_target_skip_holidays','daily_target_skip_leave')


def synchronize(assignment, now=None):
    """Caller locks assignment. Changed rules receive a full prospective day."""
    today = (now or timezone.now()).astimezone(TZ).date()
    policy = policy_for(assignment.script, assignment)
    configuration = {key: policy[key] for key in KEYS}
    resources = list(assignment.script.resources.all())
    roots = sorted((r for r in resources if r.parent_id is None), key=lambda r:(r.ordering,str(r.pk)))
    target = roots[:policy['daily_target_stage']]
    visible = visible_resource_ids(assignment, resources)
    configuration['target_ids'] = [str(r.pk) for r in target]
    configuration['target_accessible'] = (len(target) == policy['daily_target_stage']
        and (visible is None or all(r.pk in visible for r in target)))
    state, created = DailyStageRuleState.objects.get_or_create(assignment=assignment,
        defaults={'configuration':configuration,'next_day':today+timedelta(days=1)})
    if not created and state.configuration != configuration:
        state.configuration = configuration
        state.next_day = today+timedelta(days=1)
        state.save(update_fields=['configuration','next_day'])
    return state


@transaction.atomic
def evaluate(assignment_id, now=None):
    now = now or timezone.now()
    assignment = ScriptAssignment.objects.select_for_update().select_related('script','user').get(pk=assignment_id)
    state = synchronize(assignment, now)
    config = state.configuration
    if not config['daily_target_enabled'] or not assignment.user.is_active or not assignment.script.is_published or assignment.script.archived_at:
        # Do not back-charge inactive/unpublished periods when they become active again.
        state.next_day = now.astimezone(TZ).date()+timedelta(days=1)
        state.save(update_fields=['next_day'])
        return 0
    resources = list(assignment.script.resources.all())
    roots = sorted((r for r in resources if r.parent_id is None), key=lambda r:(r.ordering,str(r.pk)))
    target = roots[:config['daily_target_stage']]
    visible = visible_resource_ids(assignment, resources)
    inaccessible = len(target) != config['daily_target_stage'] or (visible is not None and any(r.pk not in visible for r in target))
    target_ids = {r.pk for r in target}
    issued = 0
    day = state.next_day
    today = now.astimezone(TZ).date()
    # Bounded catch-up; subsequent worker runs resume the cursor.
    for _ in range(31):
        if day >= today: break
        start = datetime.combine(day,time.min,TZ)
        end = start+timedelta(days=1)
        completed = set(assignment.progress.filter(resource_id__in=target_ids).filter(
            Q(completed_at__lt=end) | Q(state='completed',completed_at__isnull=True)).values_list('resource_id',flat=True))
        completed.update(assignment.activity_events.filter(resource_id__in=target_ids,created_at__lt=end,
            action__in=['complete','skip','quiz_passed']).values_list('resource_id',flat=True))
        if config.get('daily_target_incremental'):
            accessible=[root for root in roots if visible is None or root.pk in visible]
            ids={r.pk for r in accessible}
            first={}
            for progress in assignment.progress.filter(resource_id__in=ids):
                if progress.completed_at:first[progress.resource_id]=progress.completed_at
                elif progress.state=='completed':first[progress.resource_id]=assignment.assigned_at
            for event in assignment.activity_events.filter(resource_id__in=ids,action__in=['complete','skip','quiz_passed']).order_by('created_at'):
                if event.resource_id not in first or event.created_at<first[event.resource_id]:first[event.resource_id]=event.created_at
            remaining={pk for pk in ids if pk not in first or first[pk]>=start}
            required=min(config['daily_target_stage'],len(remaining))
            daily={pk for pk in remaining if pk in first and start<=first[pk]<end}
            target_ids=remaining;completed=daily
            inaccessible=not accessible and bool(roots)
            reason='met' if len(daily)>=required else 'missed'
        else:
            reason = 'met' if target_ids <= completed and not inaccessible else 'missed' 
        if inaccessible: reason='inaccessible'
        if assignment.ended_at and assignment.ended_at < end and assignment.result_snapshot.get('reason')=='admin_completed': reason='met'
        if config['daily_target_skip_holidays']:
            from .attendance_holidays import is_holiday
            if is_holiday(day): reason='holiday'
        if config['daily_target_skip_leave'] and PersonnelRecord.objects.filter(user=assignment.user,
            kind='leave',status='approved',archived_at__isnull=True,occurred_at__lt=end,ended_at__gt=start).exists(): reason='leave'
        metadata={'mode':'daily_count' if config.get('daily_target_incremental') else 'fixed_stage','required':required if config.get('daily_target_incremental') else len(target_ids),'day':day.isoformat(),'target_stage':config['daily_target_stage'],
            'completed':len(target_ids & completed),'result':reason,'fine_tomans':0}
        if reason=='missed' and config['daily_target_fine']:
            record, created=PersonnelRecord.objects.get_or_create(source='daily_script_target',
                external_id=f'{assignment.pk}:{day}',defaults={'user':assignment.user,'kind':'penalty',
                'title':'عدم تکمیل هدف روزانه اسکریپت','occurred_at':end,'status':'active',
                'amount_minor':config['daily_target_fine']*100,
                'details':f'{assignment.script.title} · {day.isoformat()} (روز تهران) · هدف روزانه: {config["daily_target_stage"]} ({'تعداد مراحل جدید' if config.get('daily_target_incremental') else 'شماره مرحله ثابت'}) · تکمیل‌شده تا مهلت: {len(target_ids & completed)} از {len(target_ids)}'})
            metadata['fine_tomans']=config['daily_target_fine']
            metadata['record_id']=str(record.pk)
            issued += int(created)
        ScriptActivityEvent.objects.create(assignment=assignment,action='daily_target_review',metadata=metadata)
        day += timedelta(days=1)
    state.next_day=day
    state.save(update_fields=['next_day'])
    return issued


def process(now=None):
    issued=0
    for pk in ScriptAssignment.objects.values_list('pk',flat=True).iterator():
        issued += evaluate(pk, now)
    return issued
