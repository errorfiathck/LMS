import hashlib
"""Private monthly payment rooms; issued snapshots never change on a GET."""
from pathlib import Path
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape
from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import FileResponse, HttpResponse
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.core.serializers.json import DjangoJSONEncoder
import json
import secrets
from django.template.loader import render_to_string
from .payroll_payslips import build_payslip,TEMPLATE_VERSION,simple_payslip,employee_payslip,formatted
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .models import PayrollMonth, PayrollPayment, AuditLog
from .payroll import bounds, details, rial_response
from .payroll_settings import DEFAULTS, policy_values
from .payroll_compensation import prorated_rials
from .payroll_receipts import receipt_entries, receipt_id, receipt_links, store_receipt_entries
from .personnel import require
from .personnel_files import validate_document
from .uploads import store_private_upload
from .sheba import normalize_sheba,valid_sheba,sheba_bank,SHEBA_BANKS

class PaymentInput(serializers.ModelSerializer):
    iban=serializers.CharField(max_length=80,allow_blank=True,required=False)
    bank_name=serializers.CharField(read_only=True)
    revision=serializers.IntegerField(min_value=0,required=True)
    worksheet_revision=serializers.IntegerField(min_value=0,required=True)
    class Meta:
        model=PayrollPayment
        fields=['account_holder','bank_name','iban','reference','notes','revision','worksheet_revision']
        extra_kwargs={'notes':{'max_length':10000}}
    def validate_iban(self,value):
        value=normalize_sheba(value)
        if value and not valid_sheba(value):
            raise serializers.ValidationError('شماره شبای معتبر شامل IR و ۲۴ رقم وارد کنید.')
        return value

def worksheet(request,user_id,*,allow_unsaved=False):
    month,start,end=bounds(request.query_params.get('month',''))
    rows=PayrollMonth.objects.select_for_update().select_related('user')
    if allow_unsaved:
        row=rows.filter(user_id=user_id,month=month).first()
        if row is None:
            row=PayrollMonth(user=get_object_or_404(get_user_model(),pk=user_id),month=month)
    else:
        row=get_object_or_404(rows,user_id=user_id,month=month)
    return row,start,end

def stale_worksheet(snapshot,current):
    return (snapshot.get('revision') != current['revision']
            or snapshot.get('calculation_policy', DEFAULTS) != current.get('calculation_policy', DEFAULTS)
            or any(
        Decimal(str(snapshot.get(key,0)))!=Decimal(str(current[key]))
        for key in ('leave_bonus','work_shortfall_deduction','effective_base_salary','insurance_deduction','employer_insurance','child_allowance','marital_allowance','marital_allowance_adjustment','commission','total_salary')
    ))


def output(row,pay,current):
    bank=sheba_bank(pay.iban if pay else current['iban'])
    result={'payment_status':'completed' if pay and pay.completed_at else 'in_progress' if row.pk else 'not_started','completed_at':pay.completed_at if pay else None,'bank_codes':SHEBA_BANKS,'bank_status':bank['status'],'bank_code':bank['code'],'revision':pay.revision if pay else 0,'worksheet_revision':row.revision,
        'account_holder':pay.account_holder if pay else current['name'],'iban':pay.iban if pay else current['iban'],
        'bank_name':bank['name'], 'reference':pay.reference if pay else '', 'notes':pay.notes if pay else '',
        'snapshot':pay.snapshot if pay else current,'issued':bool(pay),'stale':bool(pay and not pay.completed_at and stale_worksheet(pay.snapshot,current)),
        'updated_at':pay.updated_at if pay else None}
    generated=pay.snapshot.get('generated_payslip') if pay else None
    result['generated_payslip']={'url':f'/api/admin/personnel/payroll/{row.user_id}/payment/generated/?month={row.month}', 'data':simple_payslip(generated,pay.snapshot)} if generated else None
    fingerprint_source = pay.snapshot if pay and pay.completed_at and ({'commission_correction', 'post_payment_adjustment'} & pay.snapshot.keys()) else current
    result['payslip_outdated']=bool(pay and (not generated or generated.get('template_version')!=TEMPLATE_VERSION or generated.get('source_fingerprint')!=build_payslip(row.user,fingerprint_source)['source_fingerprint']))
    receipts=receipt_links(pay,row.user_id,row.month)
    result['receipts']=receipts
    result['receipt']=receipts[0] if receipts else None
    uploaded=pay.payslip if pay else {}
    result['payslip']={'name':uploaded['name'],'url':f'/api/admin/personnel/payroll/{row.user_id}/payment/payslip/?month={row.month}&v={hashlib.sha256(uploaded["key"].encode()).hexdigest()[:12]}'} if uploaded else None
    return result

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def payment(request,user_id):
    require(request,'payroll',request.method=='POST')
    row,start,end=worksheet(request,user_id,allow_unsaved=request.method=='GET')
    pay=PayrollPayment.objects.select_for_update().filter(worksheet=row).first() if row.pk else None
    current=rial_response(details(row.user,row.month,start,end))
    if request.method=='POST':
        form=PaymentInput(data=request.data);form.is_valid(raise_exception=True)
        data=dict(form.validated_data)
        if data.pop('worksheet_revision')!=row.revision or data.pop('revision')!=(pay.revision if pay else 0):
            return Response({'detail':'اطلاعات تغییر کرده است؛ اتاق پرداخت را بازخوانی کنید.'},status=409)
        if pay and pay.completed_at:
            if not request.FILES.get('receipt') or request.FILES.get('payslip') or any(value!=getattr(pay,key) for key,value in data.items()):
                return Response({'detail':'برای پرداخت تکمیل‌شده فقط جایگزینی رسید مجاز است.'},status=409)
            upload=request.FILES['receipt']
            extension,mime=validate_document(upload,'receipt')
            key,path=store_private_upload(upload,category='payroll-payments',extension=extension)
            try:
                previous=pay.receipt
                pay.receipt=store_receipt_entries([{'key':key,'name':Path(upload.name).name[:200],'mime':mime},*receipt_entries(pay)[1:]])
                pay.revision+=1;pay.save(update_fields=['receipt','revision','updated_at'])
                AuditLog.objects.create(actor=request.user,action='payroll_receipt_replaced',object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'previous_receipt':previous,'revision':pay.revision})
            except Exception:
                path.unlink(missing_ok=True)
                raise
            return Response(output(row,pay,current),headers={'Cache-Control':'private, no-store'})
        uploads={}
        for field in ['receipt','payslip']:
            if request.FILES.get(field):
                uploads[field]=(request.FILES[field],validate_document(request.FILES[field],'receipt'))
        pay=pay or PayrollPayment(worksheet=row)
        previous={"snapshot":pay.snapshot,"receipt":pay.receipt,"payslip":pay.payslip,"iban":pay.iban,"account_holder":pay.account_holder,"bank_name":pay.bank_name} if pay.pk else {}
        for key,value in data.items():setattr(pay,key,value)
        bank=sheba_bank(pay.iban)
        if not pay.account_holder.strip() or bank['status']!='known':
            raise serializers.ValidationError('نام صاحب حساب و شماره شبای معتبر با بانک قابل شناسایی الزامی است. برای کد بانک ناشناخته، فهرست بانک‌ها باید به‌روزرسانی شود.')
        pay.iban=bank['iban'];pay.bank_name=bank['name']
        paths=[]
        try:
            for field,(upload,(extension,mime)) in uploads.items():
                key,path=store_private_upload(upload,category='payroll-payments',extension=extension);paths.append(path)
                entry={'key':key,'name':Path(upload.name).name[:200],'mime':mime}
                if field=='receipt':
                    pay.receipt=store_receipt_entries([*receipt_entries(pay),entry])
                else:
                    pay.payslip=entry
            pay.snapshot=json.loads(json.dumps(current,cls=DjangoJSONEncoder))
            pay.snapshot['generated_payslip']=build_payslip(row.user,pay.snapshot)
            if 'receipt' in uploads:
                from django.utils import timezone
                pay.completed_at=timezone.now();pay.completed_by=request.user
            pay.revision+=1;pay.save()
            if 'receipt' in uploads:
                AuditLog.objects.create(actor=request.user,action='payroll_payment_complete',object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'revision':pay.revision,'automatic_receipt_completion':True})
            AuditLog.objects.create(actor=request.user,action='payroll_payment_saved',object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'revision':pay.revision,'previous':previous})
        except Exception:
            for path in paths:path.unlink(missing_ok=True)
            raise
    return Response(output(row,pay,current),headers={'Cache-Control':'private, no-store'})

def xlsx(pay):
    s=pay.snapshot
    rows=[['ماه','نام پرسنل','صاحب حساب','بانک مقصد','شماره شبا','حقوق پایه و اولاد (ریال)','پورسانت (ریال)','پاداش دستی (ریال)','پاداش مرخصی (ریال)','جرایم (ریال)','بیمه (ریال)','خالص پرداختی (ریال)','شناسه پرداخت','یادداشت'],
          [s['month'],s['name'],pay.account_holder,sheba_bank(pay.iban)['name'],pay.iban,*[s[k] for k in ['adjusted_base_salary','commission','extra_bonus','leave_bonus','penalties','insurance_deduction','total_salary']],pay.reference,pay.notes]]
    xml=[]
    for i,row in enumerate(rows,1):
        cells=[]
        for j,value in enumerate(row):
            ref=f'{chr(65+j)}{i}'
            if i==2 and 5<=j<=11:cells.append(f'<c r="{ref}" s="1"><v>{escape(str(value))}</v></c>')
            else:cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>')
        xml.append(f'<row r="{i}">'+''.join(cells)+'</row>')
    b=BytesIO()
    with ZipFile(b,'w',ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="پرداخت" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml','<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf/><xf numFmtId="4" applyNumberFormat="1"/></cellXfs></styleSheet>')
        z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0" rightToLeft="1"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="14" width="26" customWidth="1"/></cols><sheetData>'+''.join(xml)+'</sheetData></worksheet>')
    return b.getvalue()

@api_view(['POST','DELETE'])
@permission_classes([IsAdminUser])
@transaction.atomic
def receipts(request,user_id):
    require(request,'payroll',True)
    user=get_object_or_404(get_user_model().objects.select_for_update(),pk=user_id)
    row,start,end=worksheet(request,user.pk,allow_unsaved=True)
    pay=PayrollPayment.objects.select_for_update().filter(worksheet=row).first() if row.pk else None
    entries=receipt_entries(pay)
    if request.method=='DELETE':
        identifier=request.query_params.get('receipt')
        entry=next((entry for entry in entries if receipt_id(entry)==identifier),None)
        if entry is None:
            return Response({'detail':'رسید پیدا نشد یا قبلاً حذف شده است.'},status=404)
        entries.remove(entry)
        action='removed'
        path=None
    else:
        upload=request.FILES.get('receipt')
        extension,mime=validate_document(upload,'receipt')
        if not row.pk:
            policy=policy_values(row.month)
            row.base_salary=policy['base']//10
            row.seniority_allowance=Decimal(policy['seniority'])/10
            row.leave_allowance_minutes=policy['leave_minutes']
            row.save()
        if not pay:
            current=rial_response(details(user,row.month,start,end))
            snapshot=json.loads(json.dumps(current,cls=DjangoJSONEncoder))
            snapshot['generated_payslip']=build_payslip(user,snapshot)
            pay=PayrollPayment(worksheet=row,snapshot=snapshot,account_holder=current['name'],
                               iban=current['iban'],bank_name=current['bank_name'])
        key,path=store_private_upload(upload,category='payroll-payments',extension=extension)
        entry={'key':key,'name':Path(upload.name).name[:200],'mime':mime}
        entries.append(entry)
        action='added'
    try:
        pay.receipt=store_receipt_entries(entries)
        pay.revision+=1
        pay.save()
        AuditLog.objects.create(actor=request.user,action='payroll_receipt_'+action,object_type='payroll',
                                object_id=str(row.pk),metadata={'month':row.month,'receipt':entry,'revision':pay.revision})
    except Exception:
        if path:
            path.unlink(missing_ok=True)
        raise
    return Response({'receipts':receipt_links(pay,user_id,row.month)},headers={'Cache-Control':'private, no-store'})


@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def document(request,user_id,document):
    require(request,'payroll',request.method=='POST')
    row,start,end=worksheet(request,user_id,allow_unsaved=document=='generated' and request.method=='GET')
    if request.method=='POST':
        if document not in ['generate','complete','reopen']:return Response(status=405)
        pay=PayrollPayment.objects.filter(worksheet=row).first()
        class RevisionInput(serializers.Serializer):
            revision=serializers.IntegerField(min_value=0)
            worksheet_revision=serializers.IntegerField(min_value=0)
        form=RevisionInput(data=request.data);form.is_valid(raise_exception=True)
        if form.validated_data['revision']!=(pay.revision if pay else 0) or form.validated_data['worksheet_revision']!=row.revision:
            return Response({'detail':'اطلاعات تغییر کرده است؛ اتاق پرداخت را بازخوانی کنید.'},status=409)
        if document in ['complete','reopen']:
            if not pay:return Response({'detail':'ابتدا اطلاعات اتاق پرداخت را ذخیره کنید.'},status=400)
            current=rial_response(details(row.user,row.month,start,end))
            if document=='complete':
                if not pay.receipt or not pay.account_holder.strip() or sheba_bank(pay.iban)['status']!='known' or not pay.snapshot.get('generated_payslip'):
                    return Response({'detail':'برای تکمیل، فیش حقوقی، رسید پرداخت و اطلاعات حساب مقصد را ثبت کنید.'},status=400)
                if not pay.completed_at and stale_worksheet(pay.snapshot,current):
                    return Response({'detail':'فیش با کاربرگ فعلی همسان نیست؛ ابتدا بازتولید کنید.'},status=409)
                from django.utils import timezone
                if not pay.completed_at:pay.completed_at=timezone.now();pay.completed_by=request.user
            else:pay.completed_at=None;pay.completed_by=None
            pay.revision+=1;pay.save()
            AuditLog.objects.create(actor=request.user,action='payroll_payment_'+document,object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'revision':pay.revision})
            return Response(output(row,pay,current),headers={'Cache-Control':'private, no-store'})
        if pay and pay.completed_at:return Response({'detail':'پرداخت تکمیل شده است؛ ابتدا آن را به وضعیت در حال انجام بازگردانید.'},status=409)
        current=rial_response(details(row.user,row.month,start,end))
        previous=pay.snapshot if pay else {}
        pay=pay or PayrollPayment(worksheet=row,account_holder=current['name'],iban=current['iban'])
        bank=sheba_bank(pay.iban)
        if bank['status']=='known':pay.iban=bank['iban'];pay.bank_name=bank['name']
        pay.snapshot=json.loads(json.dumps(current,cls=DjangoJSONEncoder))
        pay.snapshot['generated_payslip']=build_payslip(row.user,pay.snapshot)
        pay.revision+=1;pay.save()
        AuditLog.objects.create(actor=request.user,action='payroll_payslip_generated',object_type='payroll',object_id=str(row.pk),metadata={'month':row.month,'revision':pay.revision,'previous_snapshot':previous})
        return Response(output(row,pay,current),headers={'Cache-Control':'private, no-store'})
    if document=='generate':return Response(status=405)
    if document=='generated':
        pay=PayrollPayment.objects.filter(worksheet=row).first() if row.pk else None
        snapshot=pay.snapshot if pay else {}
        slip=snapshot.get('generated_payslip')
        version=request.query_params.get('version','management')
        if version not in ['management','employee']:return Response({'detail':'نسخه فیش نامعتبر است.'},status=400)
        draft=not slip
        detailed=version=='management' and request.query_params.get('detailed')=='1'
        if draft or (not pay.completed_at and request.query_params.get('issued')!='1'):
            current=rial_response(details(row.user,row.month,start,end))
            if draft or stale_worksheet(snapshot,current):
                snapshot=current
                slip=build_payslip(row.user,snapshot)
                draft=True
        if pay is None:
            pay=PayrollPayment(worksheet=row,account_holder=snapshot['name'],iban=snapshot['iban'])
        slip=employee_payslip(slip,snapshot) if version=='employee' else simple_payslip(slip,snapshot)
        actual_insurance=Decimal(str(snapshot.get('insurance_deduction',0)))
        display_insurance=actual_insurance
        if version=='employee' and snapshot.get('insurance_waived') and not actual_insurance:
            policy=snapshot.get('calculation_policy', {})
            month_days=policy.get('month_days',DEFAULTS['month_days'])
            display_insurance=prorated_rials(
                policy.get('insurance',DEFAULTS['insurance']),
                snapshot.get('paid_days',month_days),month_days)
        print_deductions=[{'label':label,'formatted':formatted(display_insurance if key=='insurance_deduction' else snapshot.get(key,0))} for key,label in [('penalties','جرایم'),('insurance_deduction','حق بیمه'),('work_shortfall_deduction','کسر کار'),('salary_advance','مساعده')]]
        print_additions=[]
        if version=='employee':
            subtotal=sum(Decimal(r['amount']) for r in slip['simple_rows'] if r['key'] in ['base','housing','food','marriage','seniority','children'])
            management_bonus=(Decimal(str(snapshot.get('extra_bonus',0)))
                              +Decimal(str(snapshot.get('leave_bonus',0)))
                              +display_insurance-actual_insurance)
            benefits=[
                ('پورسانت فروش', Decimal(str(snapshot.get('commission',0)))),
                ('پاداش مدیریت', management_bonus),
            ]
            shown_deductions=display_insurance+sum(Decimal(str(snapshot.get(key,0))) for key in ('penalties','work_shortfall_deduction','salary_advance'))
            difference=Decimal(str(snapshot['total_salary']))+shown_deductions-subtotal-sum(amount for _,amount in benefits)
            if difference>0:
                benefits.append(('تعدیل کارکرد و مزایا',difference))
            elif difference<0:
                print_deductions.append({'label':'تعدیل کارکرد و مزایا','formatted':formatted(-difference)})
            print_additions=[{'label':label,'formatted':formatted(amount)} for label,amount in benefits]
        nonce=secrets.token_urlsafe(24)
        response=HttpResponse(render_to_string('learning/payroll_employee.html' if version=='employee' else 'learning/payroll_payslip.html',{'snapshot':snapshot,'print_additions':print_additions,'print_deductions':print_deductions,'slip':slip,'version':version,'month_query':row.month,'revision':pay.revision,'account_holder':pay.account_holder,'bank_name':sheba_bank(pay.iban)['name'],'iban':pay.iban,'reference':pay.reference,'nonce':nonce,'draft':draft,'detailed':detailed}),content_type='text/html; charset=utf-8')
        if detailed:
            annex=render_to_string('learning/payroll_detail_annex.html',{'s':snapshot,'pay':pay,'bank':sheba_bank(pay.iban)['name'],'draft':draft})
            response.content=response.content.decode('utf-8').replace('</main>',annex+'</main>')
        response['Content-Security-Policy']=f"default-src 'none'; style-src 'unsafe-inline'; font-src 'self'; script-src 'self' 'nonce-{nonce}'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
        response['X-Frame-Options']='SAMEORIGIN'
    elif document=='export':
        pay=get_object_or_404(PayrollPayment,worksheet=row)
        response=HttpResponse(xlsx(pay),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition']=f'attachment; filename="payment-{row.user_id}-{row.month.replace("/","-")}.xlsx"'
    elif document in ['receipt','payslip']:
        pay=get_object_or_404(PayrollPayment,worksheet=row)
        data=pay.payslip
        if document=='receipt':
            entries=receipt_entries(pay)
            identifier=request.query_params.get('receipt')
            legacy_version=request.query_params.get('v')
            if identifier:
                data=next((entry for entry in entries if receipt_id(entry)==identifier),None)
            elif legacy_version:
                data=next((entry for entry in entries if receipt_id(entry)[:12]==legacy_version),None)
            else:
                data=entries[0] if entries else None
        if not data:return Response(status=404)
        root=Path(settings.VIDEO_ROOT).resolve()
        path=(root/data['key']).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return Response({'detail':'فایل ذخیره‌شده در دسترس نیست.'},status=404)
        response=FileResponse(path.open('rb'),filename=data['name'],content_type=data['mime'])
        response['Content-Security-Policy']="default-src 'none'; frame-ancestors 'self'"
    else:return Response(status=404)
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff'
    return response
