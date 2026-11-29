from django.core.management.base import BaseCommand
from django.db import transaction

from learning.models import Script, ScriptAssignment
from learning.script_updates import recover_legacy_retry


@transaction.atomic
def recover_assignment(assignment_id, script_id):
    Script.objects.select_for_update().filter(pk=script_id).first()
    assignment = ScriptAssignment.objects.select_for_update().filter(pk=assignment_id, ended_at__isnull=True).first()
    if not assignment or assignment.quiz_attempts.filter(finished_at__isnull=True).exists():
        return False
    return recover_legacy_retry(assignment)


class Command(BaseCommand):
    help = 'Restore the training checkpoint for learners blocked after failing a revised exam.'

    def handle(self, *args, **options):
        candidates = ScriptAssignment.objects.filter(
            ended_at__isnull=True, activity_events__action='script_restarted',
            activity_events__metadata__update_review=True,
        ).values_list('pk', 'script_id').distinct().order_by('pk')
        repaired = sum(recover_assignment(pk, script_id) for pk, script_id in candidates.iterator())
        self.stdout.write(f'Restored training checkpoints for {repaired} assignments.')
