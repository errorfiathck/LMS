"""Idempotent repair from existing attempt evidence; never changes exam results."""
from django.core.management.base import BaseCommand
from django.db import transaction
from learning.models import Script, ScriptAssignment, TrainingPresence, AuditLog
from learning.exam_time import exam_totals


@transaction.atomic
def repair(assignment_id,script_id,apply=False):
    Script.all_objects.select_for_update().get(pk=script_id)
    assignment=ScriptAssignment.objects.select_for_update().get(pk=assignment_id)
    # Avoid racing a running attempt's presence samples or live projections.
    active=set(assignment.quiz_attempts.filter(finished_at__isnull=True).values_list('resource_id',flat=True))
    times=exam_totals(assignment)
    changes=[]
    for progress in assignment.progress.select_for_update().select_related('resource'):
        old=(progress.engaged_seconds,progress.page_seconds)
        interaction=progress.engaged_seconds
        if progress.resource.kind=='test' and progress.resource_id in times and progress.resource_id not in active:
            interaction=times[progress.resource_id]
            page=interaction
        else:
            page=max(progress.page_seconds,interaction)
        if abs(interaction-old[0])>.001 or abs(page-old[1])>.001:
            changes.append({'resource_id':str(progress.resource_id),'before':list(old),'after':[interaction,page]})
            if apply:
                progress.engaged_seconds=interaction;progress.page_seconds=page
                progress.save(update_fields=['engaged_seconds','page_seconds'])
    presence=TrainingPresence.objects.select_for_update().filter(assignment=assignment).first()
    baseline=None
    if presence and presence.baseline_page_seconds<presence.baseline_interaction_seconds:
        baseline={'before':presence.baseline_page_seconds,'after':presence.baseline_interaction_seconds}
        if apply:
            presence.baseline_page_seconds=presence.baseline_interaction_seconds
            presence.save(update_fields=['baseline_page_seconds'])
    if apply and (changes or baseline):
        AuditLog.objects.create(action='training_times_reconciled',object_type='script_assignment',object_id=str(assignment.pk),metadata={'user_id':assignment.user_id,'script_id':str(script_id),'source':'saved_exam_attempts_and_credited_interaction','resources':changes,'baseline':baseline})
    return len(changes),bool(baseline)


class Command(BaseCommand):
    help='Reconcile saved exam time and enforce page presence >= credited interaction. Dry-run unless --apply.'
    def add_arguments(self,parser):
        parser.add_argument('--apply',action='store_true')
    def handle(self,*args,**options):
        resources=baselines=assignments=0
        for pk,script_id in ScriptAssignment.objects.values_list('pk','script_id').iterator():
            count,baseline=repair(pk,script_id,options['apply'])
            resources+=count;baselines+=int(baseline);assignments+=bool(count or baseline)
        self.stdout.write(f"{'Applied' if options['apply'] else 'Dry-run'}: {assignments} assignments, {resources} resource totals, {baselines} presence baselines.")
