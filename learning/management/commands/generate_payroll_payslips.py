"""Fill missing presentation documents without changing existing payroll amounts."""
import json
from django.core.management.base import BaseCommand
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from learning.models import PayrollMonth,PayrollPayment,AuditLog
from learning.payroll import details,rial_response,bounds
from learning.payroll_payslips import build_payslip,TEMPLATE_VERSION

class Command(BaseCommand):
    help='Generate missing monthly payslips; existing generated payslips are never overwritten.'
    def add_arguments(self,parser):
        parser.add_argument('--apply',action='store_true')
        parser.add_argument('--upgrade-template',action='store_true')
    def handle(self,*args,**options):
        count=0
        for pk in PayrollMonth.objects.values_list('pk',flat=True).iterator():
            with transaction.atomic():
                row=PayrollMonth.objects.select_for_update().select_related('user').get(pk=pk)
                pay=PayrollPayment.objects.filter(worksheet=row).first()
                if pay and pay.snapshot.get('generated_payslip'):
                    if not options['upgrade_template'] or pay.snapshot['generated_payslip'].get('template_version',0)>=TEMPLATE_VERSION:continue
                count+=1
                if not options['apply']:continue
                if pay and pay.snapshot:
                    snapshot=dict(pay.snapshot)
                else:
                    month,start,end=bounds(row.month)
                    snapshot=json.loads(json.dumps(rial_response(details(row.user,month,start,end)),cls=DjangoJSONEncoder))
                slip=build_payslip(row.user,snapshot,issued_at=pay.updated_at if pay else row.updated_at)
                pay=pay or PayrollPayment(worksheet=row,account_holder=snapshot['name'],iban=snapshot['iban'])
                previous=dict(pay.snapshot)
                pay.snapshot={**snapshot,'generated_payslip':slip};pay.revision+=1;pay.save()
                AuditLog.objects.create(action='payroll_payslip_generated',object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'revision':pay.revision,'backfill':True,'previous_snapshot':previous})
        self.stdout.write(f'{"Generated" if options["apply"] else "Missing"} payslips: {count}')
