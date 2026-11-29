"""Authoritative timed attempts, negative marking and repeatable training cycles."""
import math
import uuid
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from rest_framework.response import Response
from .script_policy import policy_for, exam_seconds
from .models import QuizAttempt, QuizQuestionReport, ScriptAssignment, ScriptResourceProgress, ScriptActivityEvent, ScriptPenalty

PASS_MARK=75
ABSENCE_GRACE_SECONDS=5 * 60
# A missed heartbeat cannot establish the exact crash time. Allow one polling
# interval plus network jitter before starting the inferred absence window.
DISCONNECT_TOLERANCE_SECONDS=15

def pass_mark(questions):
    value=questions[0].get('pass_percent',PASS_MARK) if questions else PASS_MARK
    return value if type(value) is int and 1<=value<=100 else PASS_MARK

def absence_deadline(attempt):
    return attempt.away_since+timedelta(seconds=ABSENCE_GRACE_SECONDS) if attempt.away_since else attempt.last_seen_at+timedelta(seconds=ABSENCE_GRACE_SECONDS+DISCONNECT_TOLERANCE_SECONDS)

def finalize_due(assignment,progress,attempt,now):
    if attempt.resume_seconds is not None:
        return False
    deadline = absence_deadline(attempt)
    if deadline < attempt.expires_at and now > deadline:
        if policy_for(assignment.script, assignment)['allow_exam_resume']:
            interrupted_at = attempt.away_since or attempt.last_seen_at
            attempt.resume_seconds = math.ceil((attempt.expires_at - interrupted_at).total_seconds())
            attempt.save(update_fields=['resume_seconds'])
            record_interruption(attempt, 'quiz_interrupted', deadline)
        else:
            finish_attempt(assignment, progress, attempt, 'absence', deadline)
        return True
    if now>=attempt.expires_at:
        finish_attempt(assignment,progress,attempt,'timeout',attempt.expires_at);return True
    return False

def record_interruption(attempt, action, at):
    ScriptActivityEvent.objects.create(
        assignment=attempt.assignment, resource=attempt.resource, action=action,
        metadata={'attempt_id': str(attempt.pk), 'at': at.isoformat()},
    )


def marking_for(questions, policy=None):
    values=questions[0].get('_marking') if questions else None
    values=values if isinstance(values,dict) else policy or {}
    return {'negative_marking':values.get('negative_marking',True),
            'negative_errors':values.get('negative_errors',3),
            'negative_deduction':values.get('negative_deduction',1)}


def grade(questions,answers,policy=None):
    correct=sum(answer==q.get('answer_index') for q,answer in zip(questions,answers) if answer is not None)
    wrong=sum(answer is not None and answer!=q.get('answer_index') for q,answer in zip(questions,answers))
    marking=marking_for(questions,policy)
    errors=marking['negative_errors'];deduction=marking['negative_deduction'] if marking['negative_marking'] else 0
    units=max(0,errors*correct-deduction*wrong);denominator=max(1,errors*len(questions))
    score=float((Decimal(units)*100/denominator).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    return {'score':score,'passed':units*100>=pass_mark(questions)*denominator,'correct':correct,'wrong':wrong,'unanswered':len(questions)-correct-wrong}

def save_answers(attempt,data,strict=False):
    answers=data.get('answers')
    valid=isinstance(answers,list) and len(answers)==len(attempt.questions) and all(a is None or type(a)is int and 0<=a<len(attempt.questions[i]['options']) for i,a in enumerate(answers))
    if not valid:
        if strict:
            from rest_framework.exceptions import ValidationError
            raise ValidationError('پاسخ‌های آزمون معتبر نیستند.')
        return
    revision=data.get('answer_revision',attempt.answer_revision+1)
    if type(revision)is not int or not 0<=revision<=9_007_199_254_740_991:
        from rest_framework.exceptions import ValidationError
        raise ValidationError('ترتیب پاسخ‌ها معتبر نیست.')
    if revision>attempt.answer_revision:
        attempt.answers = answers
        attempt.answer_revision = revision
        index = data.get('question_index')
        if type(index) is int and 0 <= index < len(answers):
            attempt.question_index = index
        attempt.save(update_fields=['answers', 'answer_revision', 'question_index'])

def serialize_attempt(attempt,penalty_amounts=None):
    from .penalty_records import effective_penalty_amount
    return {'id':str(attempt.pk),'started_at':attempt.started_at,'expires_at':attempt.expires_at,'finished_at':attempt.finished_at,'reason':attempt.reason,
        'answers':attempt.answers,'answer_revision':attempt.answer_revision,
        'question_index':attempt.question_index,'resume_seconds':attempt.resume_seconds,'resume_version':attempt.resume_version,'score':attempt.score,'passed':attempt.passed,'correct':attempt.correct,'wrong':attempt.wrong,'unanswered':attempt.unanswered,
        'failure_number':attempt.failure_number,'penalty_tomans':(penalty_amounts[attempt.penalty_id] if penalty_amounts is not None else effective_penalty_amount(attempt.penalty)) if attempt.penalty_id else 0,
        'restart_required':bool(attempt.finished_at and not attempt.passed and attempt.reason!='script_archived'),'away_since':attempt.away_since,'absence_deadline':absence_deadline(attempt) if not attempt.finished_at else None,'pass_percent':pass_mark(attempt.questions),'marking':marking_for(attempt.questions)}

def reply(assignment,progress,attempt=None):
    from .views import _script_penalty,_script_rating
    questions = None
    reported_questions = []
    if attempt and not attempt.finished_at and attempt.resume_seconds is None:
        questions = [{key: question[key] for key in ('question', 'options')} for question in attempt.questions]
        reported_questions = list(QuizQuestionReport.objects.filter(attempt_id=attempt.pk).values_list('question_index', flat=True))
    return {'attempt':serialize_attempt(attempt) if attempt else None,'questions':questions,'reported_questions':reported_questions,'server_now':timezone.now(),'pass_percent':pass_mark(attempt.questions if attempt else progress.resource.quiz),
        'marking':marking_for(attempt.questions) if attempt else marking_for(progress.resource.quiz,policy_for(assignment.script,assignment)),
        'time_limit_seconds':exam_seconds(assignment, progress.resource),
        'state':progress.state,'failed_attempts':progress.failed_attempts,'penalty':_script_penalty(assignment),'performance':_script_rating(assignment),
        'script_ended':bool(assignment.ended_at),'outcome':assignment.outcome,'score':attempt.score if attempt else None,'passed':attempt.passed if attempt else False,'restart_required':bool(attempt and attempt.finished_at and not attempt.passed)}

def reset_training(assignment,failed_resource=None,*,review_retry=False):
    from .script_results import deferred_exams
    deferred = set(deferred_exams(assignment))
    rows=list(assignment.progress.filter(resource__archived_at__isnull=True).select_related('resource').order_by('resource__ordering','resource_id'))
    ordered=[]
    def append_tree(parent_id):
        for row in rows:
            if row.resource.parent_id==parent_id:
                ordered.append(row);append_tree(row.resource_id)
    append_tree(None)
    failed_index=next((i for i,p in enumerate(ordered) if failed_resource and p.resource_id==failed_resource.pk),len(ordered))
    from .script_updates import exemptions
    exempted = exemptions(assignment)
    checkpoints=[i for i,p in enumerate(ordered[:failed_index]) if p.resource.kind=='test' and p.state=='completed' and
                 (str(p.resource_id) in exempted or p.quiz_score is not None)]
    restart_stage = assignment.result_snapshot.get('admin_restart_stage')
    restart_floor = next(
        (i for i, row in enumerate(ordered[:failed_index+1]) if str(row.resource_id) == restart_stage), 0,
    )
    boundary=max(checkpoints[-1] if checkpoints else -1, restart_floor-1)
    reset=ordered[boundary+1:failed_index+1] if review_retry else ordered[boundary+1:]
    reset = [row for row in reset if str(row.resource_id) not in deferred]
    first=reset[0].resource_id if reset else None
    children=[p for p in reset if p.resource.parent_id==first]
    first_child=children[0].resource_id if children else None
    for p in reset:
        p.state='available' if p.resource_id in [first,first_child] else 'locked'
        p.engaged_seconds=p.page_seconds=p.position_seconds=0
        p.started_at=p.completed_at=p.last_heartbeat_at=p.last_page_heartbeat_at=p.position_saved_at=None
        p.quiz_answers=[];p.quiz_score=None
    ScriptResourceProgress.objects.bulk_update(reset,['state','engaged_seconds','page_seconds','position_seconds','started_at','completed_at','last_heartbeat_at','last_page_heartbeat_at','position_saved_at','quiz_answers','quiz_score'])
    assignment.outcome='active';assignment.ended_at=None;assignment.tracking_token=None
    fields=['outcome','ended_at','tracking_token']
    if review_retry:
        retries = assignment.result_snapshot.get('review_retries', {}).copy()
        retries[str(failed_resource.pk)] = [str(p.resource_id) for p in reset if p.resource.parent_id is None]
        assignment.result_snapshot = {**assignment.result_snapshot, 'review_retries': retries}
        fields.append('result_snapshot')
    assignment.save(update_fields=fields)
    return {'checkpoint_resource_id':str(ordered[boundary].resource_id) if boundary>=0 else None,'restart_resource_id':str(first) if first else None}

def finish_attempt(assignment,progress,attempt,reason,now):
    if attempt.finished_at:return
    result=grade(attempt.questions,attempt.answers)
    if reason=='cheating':result.update(score=0,passed=False)
    for key,value in result.items():setattr(attempt,key,value)
    attempt.finished_at=min(now,attempt.expires_at) if reason=='timeout' else now
    attempt.reason=reason
    attempt.resource_snapshot=list(assignment.progress.order_by('resource__ordering','resource_id').values('resource_id','state','engaged_seconds','page_seconds','position_seconds','quiz_score','quiz_answers'))
    for row in attempt.resource_snapshot:row['resource_id']=str(row['resource_id'])
    progress.quiz_answers=attempt.answers;progress.quiz_score=attempt.score
    progress.last_heartbeat_at=progress.last_page_heartbeat_at=None
    paused_seconds = sum(
        event.metadata.get('paused_seconds', 0)
        for event in assignment.activity_events.filter(resource=progress.resource, action='quiz_resumed',
                                                     metadata__attempt_id=str(attempt.pk))
    )
    modern=assignment.activity_events.filter(action='quiz_started',metadata__attempt_id=str(attempt.pk),metadata__presence_tracking=True).exists()
    elapsed = 0 if modern else max(0, (attempt.finished_at - attempt.started_at).total_seconds() - paused_seconds)
    progress.engaged_seconds += elapsed
    progress.page_seconds += elapsed
    from .script_results import deferred_exams
    exam_id = str(progress.resource_id)
    deferred = exam_id in deferred_exams(assignment)
    if attempt.passed:
        progress.state='completed';progress.completed_at=now
    else:
        progress.failed_attempts+=1
        if deferred:
            progress.state='completed'
            progress.quiz_score=None
        else:
            progress.completed_at=None
    progress.save()
    attempt.failure_number = progress.failed_attempts
    # First prolonged absence is a warning, even if this is a repeat failure.
    # Count across this user's exams, not merely this resource/assignment.
    repeated_absence=reason=='absence' and QuizAttempt.objects.filter(assignment__user_id=assignment.user_id,reason='absence',finished_at__isnull=False).exclude(pk=attempt.pk).exists()
    policy = policy_for(assignment.script, assignment)
    fine = 0
    if repeated_absence:
        fine = policy['absence_fine']
    elif reason != 'absence' and not attempt.passed and attempt.failure_number >= policy['failure_threshold']:
        fine = policy['failure_fine']
    if fine:
        attempt.penalty=ScriptPenalty.objects.create(assignment=assignment,resource=progress.resource,amount_tomans=fine)
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='penalty_applied',metadata={'attempt_id':str(attempt.pk),'amount_tomans':fine,'failure_number':attempt.failure_number,'reason':reason})
    attempt.save()
    if attempt.penalty_id:
        from .personnel_models import PersonnelRecord
        record=PersonnelRecord.objects.filter(source='learning_penalty',external_id=str(attempt.penalty_id)).first()
        if record:
            reason_text='خروج بیش از پنج دقیقه از برگه آزمون' if reason=='absence' else 'تکرار مردودی در همین آزمون طبق تنظیمات اسکریپت'
            record.details=f'علت: {reason_text}؛ آزمون: {progress.resource.title}؛ نمره: {attempt.score}٪؛ حدنصاب: {pass_mark(attempt.questions)}٪؛ نتیجه: '+('قبول' if attempt.passed else 'مردود')
            record.save(update_fields=['details','updated_at'])
    metadata={**result,'pass_percent':pass_mark(attempt.questions if attempt else progress.resource.quiz),'answers':attempt.answers,'attempt_id':str(attempt.pk),'reason':reason,'failed_attempts':progress.failed_attempts,'failure_number':attempt.failure_number}
    ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_passed' if attempt.passed else 'quiz_failed',metadata=metadata)
    if reason=='absence':
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_absence',metadata={'attempt_id':str(attempt.pk),'score':attempt.score,'passed':attempt.passed,'grace_seconds':ABSENCE_GRACE_SECONDS,'penalty_tomans':fine,'warning_only':not bool(attempt.penalty_id)})
    if reason in ('cheating','timeout'):
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_cheating' if reason=='cheating' else 'quiz_timeout',metadata={'attempt_id':str(attempt.pk),'score':attempt.score})
    # Retain every cycle's results even though progress must restart.
    assignment.result_snapshot={**assignment.result_snapshot,'version':2,'attempts':[{'id':e.pk,'resource_id':str(e.resource_id),'created_at':e.created_at.isoformat(),'passed':e.action=='quiz_passed',**e.metadata} for e in assignment.activity_events.filter(action__in=['quiz_passed','quiz_failed']).order_by('created_at','pk')]}
    assignment.save(update_fields=['result_snapshot'])
    if attempt.passed:
        if deferred:
            assignment.result_snapshot['certificate_deferred_exams'] = [key for key in deferred_exams(assignment) if key != exam_id]
            assignment.save(update_fields=['result_snapshot'])
        if not deferred or not assignment.progress.filter(resource__parent__isnull=True,state__in=['available','in_progress']).exists():
            from .views import _advance_script_stage
            _advance_script_stage(assignment,progress.resource,now)
    elif not deferred:
        from .script_updates import pending
        is_review = str(progress.resource_id) in pending(assignment)
        checkpoint=reset_training(assignment,progress.resource,review_retry=is_review)
        ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='script_restarted',metadata={'attempt_id':str(attempt.pk),'failure_number':attempt.failure_number,**checkpoint})
    from .script_updates import apply_deferred_updates
    apply_deferred_updates(assignment)
    progress.refresh_from_db()

def quiz_activity(request,assignment,progress):
    action=str(request.data.get('action','quiz_status'));now=timezone.now()
    attempt_id=request.data.get('attempt_id')
    if attempt_id:
        try:attempt_id=uuid.UUID(str(attempt_id))
        except (ValueError,TypeError):return Response({'detail':'شناسه آزمون معتبر نیست.'},status=400)
    # Closed attempts are immutable and replayable, including after a restart.
    attempt=QuizAttempt.objects.select_for_update().filter(assignment=assignment,resource=progress.resource,pk=attempt_id).first() if attempt_id else QuizAttempt.objects.select_for_update().filter(assignment=assignment,resource=progress.resource,finished_at__isnull=True).first()
    if attempt and attempt.finished_at and action != 'quiz_defer':
        from .script_updates import pending
        if str(progress.resource_id) in pending(assignment) and attempt.passed:return Response({'detail':'این آزمون به‌روزرسانی شده است؛ یک تلاش جدید شروع کنید.'},status=409)
        return Response(reply(assignment,progress,attempt))
    if attempt and action not in ('quiz_status', 'open') and attempt.resume_version != request.data.get('resume_version', 0):
        return Response(reply(assignment, progress, attempt))
    if attempt and action in ('quiz_status','quiz_presence','heartbeat','open','answer','quiz_submit','quiz_position','quiz_away','quiz_cheat','visibility_hidden','close','quiz_defer'):
        from .exam_time import sample_exam
        if request.data.get('visible',True) is True or action in ('quiz_away','quiz_cheat','visibility_hidden','close'):
            sample_exam(assignment,progress,attempt,now)
    if attempt and finalize_due(assignment, progress, attempt, now):
        return Response(reply(assignment, progress, attempt))
    if attempt and attempt.resume_seconds is not None:
        if action == 'quiz_resume' and request.data.get('visible') is True:
            interrupted_at = attempt.expires_at - timedelta(seconds=attempt.resume_seconds)
            attempt.expires_at = now + timedelta(seconds=attempt.resume_seconds)
            attempt.last_seen_at = now
            attempt.away_since = None
            attempt.resume_seconds = None
            attempt.resume_version += 1
            attempt.save(update_fields=['expires_at', 'last_seen_at', 'away_since', 'resume_seconds', 'resume_version'])
            ScriptActivityEvent.objects.create(
                assignment=assignment, resource=progress.resource, action='quiz_resumed',
                metadata={'attempt_id': str(attempt.pk), 'paused_seconds': max(0, (now - interrupted_at).total_seconds())},
            )
        return Response(reply(assignment, progress, attempt))
    if attempt and action == 'quiz_resume':
        return Response(reply(assignment, progress, attempt))
    if progress.state=='locked' and not attempt:return Response({'detail':'ابتدا بخش آموزشی مربوط به این آزمون را دوباره کامل کنید.'},status=403)
    if action=='complete':return Response({'detail':'برای تکمیل این مرحله باید آزمون را بگذرانید.'},status=400)
    if action in ('quiz_status','quiz_presence','heartbeat','open'):
        if progress.state=='locked' and not attempt:return Response({'detail':'ابتدا بخش آموزشی مربوط به این آزمون را دوباره کامل کنید.'},status=403)
        if progress.state=='completed' and not attempt and str(progress.resource_id) not in assignment.result_snapshot.get('certificate_deferred_exams', []):attempt=QuizAttempt.objects.filter(assignment=assignment,resource=progress.resource,passed=True).first()
        if attempt and not attempt.finished_at and request.data.get('visible',True) is True:
            if attempt.away_since:
                ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_returned',metadata={'attempt_id':str(attempt.pk),'away_seconds':max(0,(now-attempt.away_since).total_seconds())})
            attempt.away_since=None;attempt.last_seen_at=now;attempt.save(update_fields=['away_since','last_seen_at'])
        return Response(reply(assignment,progress,attempt))
    from .script_results import deferred_exams
    exam_id = str(progress.resource_id)
    deferred = exam_id in deferred_exams(assignment)
    if action == 'quiz_defer':
        if not policy_for(assignment.script, assignment)['allow_defer']:
            return Response({'detail':'ادامه مسیر با آزمون مردود در تنظیمات این اسکریپت غیرفعال است.'}, status=403)
        if deferred and (not attempt or attempt.finished_at):
            return Response(reply(assignment, progress))
        if (assignment.ended_at and not deferred) or not assignment.acknowledged_at or progress.state == 'completed':
            return Response({'detail':'این آزمون اکنون قابل موکول کردن نیست.'}, status=409)
        active = assignment.quiz_attempts.filter(finished_at__isnull=True).first()
        if active and (not attempt or active.pk != attempt.pk):
            return Response({'detail':'ابتدا آزمون فعال را به پایان برسانید.'}, status=409)
        if attempt and attempt.finished_at and (attempt.passed or assignment.quiz_attempts.filter(
                resource=progress.resource, started_at__gt=attempt.started_at).exists()):
            return Response({'detail':'وضعیت آزمون تغییر کرده است. صفحه را تازه کنید.'}, status=409)
        if attempt and not attempt.finished_at:
            save_answers(attempt, request.data)
            attempt.finished_at = now
            attempt.reason = 'deferred'
            attempt.save(update_fields=['finished_at', 'reason'])
        from .views import _advance_script_stage
        from .script_updates import pending, apply_deferred_updates
        if not deferred:
            assignment.result_snapshot['certificate_deferred_exams'] = [*deferred_exams(assignment), exam_id]
            assignment.save(update_fields=['result_snapshot'])
        progress.state = 'completed'
        progress.quiz_score = None
        progress.completed_at = now
        progress.last_heartbeat_at = progress.last_page_heartbeat_at = None
        progress.save(update_fields=['state', 'quiz_score', 'completed_at', 'last_heartbeat_at', 'last_page_heartbeat_at'])
        ScriptActivityEvent.objects.create(assignment=assignment, resource=progress.resource, action='quiz_deferred',
            metadata={'attempt_id': str(attempt.pk)} if attempt else {})
        frontier = assignment.progress.filter(resource__parent__isnull=True, state__in=['available','in_progress']).exists()
        if exam_id in pending(assignment) or not frontier:
            _advance_script_stage(assignment, progress.resource, now)
        apply_deferred_updates(assignment)
        return Response(reply(assignment, progress))
    if action=='quiz_start':
        if (progress.state not in ('available','in_progress') or assignment.ended_at) and not (deferred and progress.state == 'completed' and assignment.outcome!='failed'):return Response({'detail':'این آزمون اکنون قابل شروع نیست.'},status=403)
        if not assignment.acknowledged_at:return Response({'detail':'ابتدا راهنمای مسیر را تأیید کنید.'},status=400)
        if not attempt_id:return Response({'detail':'شناسه شروع آزمون الزامی است.'},status=400)
        if attempt is None:
            if QuizAttempt.objects.filter(assignment=assignment,finished_at__isnull=True).exists():return Response({'detail':'آزمون دیگری فعال است.'},status=409)
            if QuizAttempt.objects.filter(pk=attempt_id).exists():return Response({'detail':'شناسه آزمون تکراری است.'},status=409)
            questions=[dict(question) for question in progress.resource.quiz]
            if not questions:return Response({'detail':'پرسشی برای این آزمون ثبت نشده است.'},status=400)
            questions[0]['_marking']=marking_for([],policy_for(assignment.script,assignment))
            attempt=QuizAttempt.objects.create(id=attempt_id,assignment=assignment,resource=progress.resource,started_at=now,
                last_seen_at=now,expires_at=now+timedelta(seconds=exam_seconds(assignment, progress.resource)),questions=questions,answers=[None]*len(questions))
            progress.state='in_progress';progress.quiz_answers=attempt.answers;progress.quiz_score=None;progress.started_at=now;progress.save()
            ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_started',metadata={'attempt_id':str(attempt.pk),'expires_at':attempt.expires_at.isoformat(),'rules_version':2,'presence_tracking':True})
        return Response(reply(assignment,progress,attempt))
    if not attempt:return Response({'detail':'ابتدا دکمه شروع آزمون را بزنید.'},status=409)
    if not attempt_id:return Response({'detail':'شناسه آزمون الزامی است.'},status=400)
    if action in ('answer','quiz_submit','quiz_position'):
        save_answers(attempt,request.data,strict=True)
        progress.quiz_answers=attempt.answers;progress.save(update_fields=['quiz_answers'])
        if action=='quiz_submit':finish_attempt(assignment,progress,attempt,'submitted',now)
    elif action in ('quiz_away','quiz_cheat','visibility_hidden','close'):
        save_answers(attempt,request.data)
        if not attempt.away_since:
            attempt.away_since=now;attempt.save(update_fields=['away_since'])
            ScriptActivityEvent.objects.create(assignment=assignment,resource=progress.resource,action='quiz_away',metadata={'attempt_id':str(attempt.pk),'grace_seconds':ABSENCE_GRACE_SECONDS})
    elif action=='quiz_expire':
        return Response({'detail':'زمان آزمون هنوز پایان نیافته است.'},status=409)
    else:return Response({'detail':'عملیات آزمون معتبر نیست.'},status=400)
    return Response(reply(assignment,progress,attempt))

@transaction.atomic
def expire_attempt(attempt_id):
    reference=QuizAttempt.objects.filter(pk=attempt_id,finished_at__isnull=True).values('assignment_id','assignment__script_id','resource_id').first()
    if not reference:return False
    from .models import Script
    Script.all_objects.select_for_update().get(pk=reference['assignment__script_id'])
    assignment=ScriptAssignment.objects.select_for_update().get(pk=reference['assignment_id'])
    attempt=QuizAttempt.objects.select_for_update().get(pk=attempt_id)
    if attempt.finished_at:return False
    progress=ScriptResourceProgress.objects.select_for_update().select_related('resource').get(assignment=assignment,resource_id=attempt.resource_id)
    return finalize_due(assignment,progress,attempt,timezone.now())
