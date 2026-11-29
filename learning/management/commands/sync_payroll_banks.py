"""Repair destination-bank labels from valid stored Shebas without touching payroll."""
from django.core.management.base import BaseCommand
from django.db import transaction
from learning.models import PayrollPayment,PayrollMonth,AuditLog
from learning.sheba import sheba_bank

class Command(BaseCommand):
    help='Detect destination banks for existing payment rooms; use --apply to persist verified labels.'
    def add_arguments(self,parser):parser.add_argument('--apply',action='store_true')
    def handle(self,*args,**options):
        changed=0;unresolved=0
        for pk in PayrollPayment.objects.values_list('pk',flat=True).iterator():
            with transaction.atomic():
                row=PayrollPayment.objects.only('worksheet_id').get(pk=pk)
                PayrollMonth.objects.select_for_update().get(pk=row.worksheet_id)
                pay=PayrollPayment.objects.select_for_update().select_related('worksheet').get(pk=pk)
                bank=sheba_bank(pay.iban)
                if bank['status']!='known':unresolved+=1;continue
                if pay.bank_name==bank['name'] and pay.iban==bank['iban']:continue
                changed+=1
                if not options['apply']:continue
                previous=pay.bank_name
                pay.bank_name=bank['name'];pay.iban=bank['iban'];pay.revision+=1
                pay.save(update_fields=['bank_name','iban','revision','updated_at'])
                AuditLog.objects.create(action='payroll_bank_detected',object_type='payroll',object_id=str(pay.worksheet_id),metadata={'month':pay.worksheet.month,'user':pay.worksheet.user_id,'bank_code':bank['code'],'previous_bank':previous,'bank_name':bank['name']})
        self.stdout.write(f'{"Updated" if options["apply"] else "Pending"} bank labels: {changed}; unresolved Shebas: {unresolved}')
