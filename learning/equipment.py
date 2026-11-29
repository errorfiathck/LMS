"""Delegated SIM/phone inventory, sharing custody and evidence with personnel."""
import csv,io
from pathlib import Path
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction,IntegrityError
from django.db.models import Q,Exists,OuterRef,Count,Value
from django.db.models.functions import Concat,Length,Right,Substr
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from .personnel_models import EquipmentItem,EquipmentDocument,EquipmentHistoryEntry,PersonnelRecord as Record,PersonnelAttachment
from .personnel import require,audit
from .personnel_files import validate_document,save_document
from .uploads import store_private_upload
from .phones import normalize_phone_number
from .equipment_identity import aliases
from .iranian_dates import parse_jalali,jalali_string

ROOT='/api/admin/personnel/inventory/'
def records(item):
    return Record.objects.filter(kind=item.kind,reference__in=aliases(item.kind,item.identifier)).select_related('user').prefetch_related('attachments')
def current(item):return records(item).filter(status='active',archived_at__isnull=True).first()
def phone_search(field,value):
    query=Q(**{field+'__icontains':value})|Q(**{field+'__in':aliases('sim',value)})
    if value.startswith('09'):query|=Q(**{field+'__icontains':'+98'+value[1:]})
    if value.startswith('+98') and len(value)>3:query|=Q(**{field+'__icontains':'0'+value[3:]})
    return query
def person(user):return {'id':user.pk,'name':user.get_full_name().strip() or user.username,'phone':user.username,'active':user.is_active}
def attachment(obj,base):
    return {'id':str(obj.pk),'name':obj.name,'size':obj.size,'mime_type':obj.mime_type,'url':ROOT+f'{base}/{obj.pk}/'}
def custody(row):
    return {'id':str(row.pk),'person':person(row.user),'assigned_at':row.occurred_at,'date_jalali':jalali_string(row.occurred_at),'ended_at':row.ended_at,'ended_date_jalali':jalali_string(row.ended_at) if row.ended_at else None,'status':row.status,'archived':bool(row.archived_at),'details':row.details,'documents':[attachment(a,'evidence') for a in row.attachments.all()]}
def summary(item):
    row=current(item)
    return {'id':str(item.pk),'kind':item.kind,'identifier':item.identifier,'name':item.name,'registered_owner':item.registered_owner,'provider':item.provider,'removed_at':item.removed_at,'assigned':bool(row),'assignment':custody(row) if row else None,'created_at':item.created_at}
def history_entry(row):
    return {'id':str(row.pk),'title':row.title,'details':row.details,'date_jalali':jalali_string(row.occurred_at)}

def detail(item):
    return {**summary(item),'history':[custody(r) for r in records(item)],'events':[history_entry(r) for r in item.history_entries.all()],'documents':[attachment(a,'documents') for a in item.documents.order_by('-created_at')]}
def clean_identity(kind,value):
    value=str(value or '').strip()
    if kind=='sim':
        value=normalize_phone_number(value)
        if not value:raise ValidationError('شماره سیم‌کارت معتبر وارد کنید.')
    elif kind=='phone':
        value=value.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789')).upper()
        if not value or len(value)>200 or any(ord(c)<32 for c in value):raise ValidationError('شماره سریال معتبر (حداکثر ۲۰۰ نویسه) وارد کنید.')
    else:raise ValidationError('نوع دارایی معتبر نیست.')
    return value

def item_values(data):
    kind=data.get('kind');identifier=clean_identity(kind,data.get('identifier'))
    name=str(data.get('name','')).strip()
    if len(name)>200:raise ValidationError('نام باید حداکثر ۲۰۰ نویسه باشد.')
    provider=str(data.get('provider') or '').strip() if kind=='sim' else ''
    if len(provider)>100:raise ValidationError('نام اپراتور باید حداکثر ۱۰۰ نویسه باشد.')
    owner=str(data.get('registered_owner') or '').strip() if kind=='sim' else ''
    if len(owner)>200:raise ValidationError('نام مالک ثبتی باید حداکثر ۲۰۰ نویسه باشد.')
    return {'kind':kind,'identifier':identifier,'name':name,'provider':provider,'registered_owner':owner}

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def inventory(request):
    require(request,'inventory',request.method=='POST')
    if request.method=='POST':
        values=item_values(request.data)
        try:
            with transaction.atomic():
                if EquipmentItem.objects.filter(kind=values['kind'],identifier__in=aliases(values['kind'],values['identifier'])).exists():raise ValidationError('این شماره یا سریال قبلاً ثبت شده است.')
                obj=EquipmentItem.objects.create(**values);audit(request,'equipment_created',obj,values)
        except IntegrityError:raise ValidationError('این شماره یا سریال قبلاً ثبت شده است.')
        return Response(detail(obj),status=201)
    kind=request.query_params.get('kind','sim')
    if kind not in ('sim','phone'):raise ValidationError('نوع دارایی معتبر نیست.')
    rows=EquipmentItem.objects.filter(kind=kind).annotate(is_assigned=Exists(Record.objects.filter(kind=OuterRef('kind'),status='active',archived_at__isnull=True).filter(Q(reference=OuterRef('identifier'))|Q(kind='sim',reference=Concat(Value('0'),Substr(OuterRef('identifier'),4)))|Q(kind='sim',reference=Concat(Value('+98'),Substr(OuterRef('identifier'),2))))))
    removed=request.query_params.get('removed')=='1'
    rows=rows.filter(removed_at__isnull=not removed)
    counts=rows.aggregate(total=Count('pk'),assigned=Count('pk',filter=Q(is_assigned=True)))
    status=request.query_params.get('status','all')
    if status not in ('all','assigned','available'):raise ValidationError('فیلتر وضعیت معتبر نیست.')
    if status!='all':rows=rows.filter(is_assigned=status=='assigned')
    search=request.query_params.get('search','').strip()[:200].translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))
    if search:
        match=Record.objects.filter(kind=OuterRef('kind'),status='active',archived_at__isnull=True).filter(Q(reference=OuterRef('identifier'))|Q(kind='sim',reference=Concat(Value('0'),Substr(OuterRef('identifier'),4)))|Q(kind='sim',reference=Concat(Value('+98'),Substr(OuterRef('identifier'),2)))).filter(Q(user__first_name__icontains=search)|Q(user__last_name__icontains=search)|phone_search('user__username',search))
        identity_query=phone_search('identifier',search) if kind=='sim' else Q(identifier__icontains=search)
        rows=rows.annotate(person_match=Exists(match)).filter(identity_query|Q(name__icontains=search)|Q(provider__icontains=search)|Q(registered_owner__icontains=search)|Q(person_match=True))
    # Apply correlated custody filters together so they refer to the same delivery.
    custody_rows=Record.objects.filter(kind=OuterRef('kind'),status='active',archived_at__isnull=True).filter(Q(reference=OuterRef('identifier'))|Q(kind='sim',reference=Concat(Value('0'),Substr(OuterRef('identifier'),4)))|Q(kind='sim',reference=Concat(Value('+98'),Substr(OuterRef('identifier'),2))))
    options={key:list(rows.exclude(**{key:''}).order_by(key).values_list(key,flat=True).distinct()) for key in ('provider','registered_owner','name')}
    for field in ('provider','registered_owner','name'):
        value=request.query_params.get(field,'').strip()
        if value:rows=rows.filter(**{field:value})
    owner_state=request.query_params.get('owner_state','')
    if owner_state not in ('','known','missing'):raise ValidationError('فیلتر مالک معتبر نیست.')
    if owner_state:rows=rows.exclude(registered_owner='') if owner_state=='known' else rows.filter(registered_owner='')
    recipient=request.query_params.get('recipient','').strip()[:200]
    if recipient:custody_rows=custody_rows.filter(Q(user__first_name__icontains=recipient)|Q(user__last_name__icontains=recipient)|phone_search('user__username',recipient))
    from_date=request.query_params.get('date_from','');to_date=request.query_params.get('date_to','')
    start=parse_jalali(from_date) if from_date else None
    end=parse_jalali(to_date)+timedelta(days=1) if to_date else None
    if start and end and start>=end:raise ValidationError('تاریخ شروع باید پیش از تاریخ پایان باشد.')
    date_field=request.query_params.get('date_field','created')
    if date_field not in ('created','delivery'):raise ValidationError('نوع تاریخ معتبر نیست.')
    if date_field=='created':
        if start:rows=rows.filter(created_at__gte=start)
        if end:rows=rows.filter(created_at__lt=end)
    else:
        if start:custody_rows=custody_rows.filter(occurred_at__gte=start)
        if end:custody_rows=custody_rows.filter(occurred_at__lt=end)
    if recipient or (date_field=='delivery' and (start or end)):rows=rows.annotate(custody_match=Exists(custody_rows)).filter(custody_match=True)
    documents=request.query_params.get('documents','')
    if documents not in ('','yes','no'):raise ValidationError('فیلتر اسناد معتبر نیست.')
    if documents:
        # Include documents attached to any delivery in the asset history.
        history=Record.objects.filter(kind=OuterRef('kind'),attachments__isnull=False).filter(Q(reference=OuterRef('identifier'))|Q(kind='sim',reference=Concat(Value('0'),Substr(OuterRef('identifier'),4)))|Q(kind='sim',reference=Concat(Value('+98'),Substr(OuterRef('identifier'),2))))
        rows=rows.annotate(own_docs=Exists(EquipmentDocument.objects.filter(item_id=OuterRef('pk'))),history_docs=Exists(history))
        condition=Q(own_docs=True)|Q(history_docs=True)
        rows=rows.filter(condition) if documents=='yes' else rows.exclude(condition)
    ordering=request.query_params.get('ordering','identifier')
    if ordering not in ('identifier','-identifier','created_at','-created_at','name','registered_owner'):raise ValidationError('ترتیب نمایش معتبر نیست.')
    rows=rows.order_by(ordering,'id')
    try:offset=max(0,int(request.query_params.get('offset',0)))
    except ValueError:raise ValidationError('صفحه معتبر نیست.')
    return Response({'results':[summary(i) for i in rows[offset:offset+40]],'count':rows.count(),'offset':offset,'filter_options':options,'counts':{**counts,'available':counts['total']-counts['assigned']}})

@api_view(['GET','PATCH','DELETE'])
@permission_classes([IsAdminUser])
def item_detail(request,item_id):
    require(request,'inventory',request.method!='GET')
    item=get_object_or_404(EquipmentItem,pk=item_id)
    if request.method=='DELETE' or (request.method=='PATCH' and request.data.get('restore') is True):
        with transaction.atomic():
            item=get_object_or_404(EquipmentItem.objects.select_for_update(),pk=item_id,kind='sim')
            removing=request.method=='DELETE'
            if removing != bool(item.removed_at):
                item.removed_at=timezone.now() if removing else None
                item.save(update_fields=['removed_at'])
                audit(request,'equipment_removed' if removing else 'equipment_restored',item)
        return Response(detail(item))
    if request.method=='PATCH':
        values=item_values({'kind':item.kind,'identifier':item.identifier,
                            'name':request.data.get('name',item.name),
                            'registered_owner':request.data.get('registered_owner',item.registered_owner),'provider':request.data.get('provider',item.provider)})
        with transaction.atomic():
            item.name=values['name']
            item.registered_owner=values['registered_owner']
            item.provider=values['provider']
            item.save(update_fields=['name','provider','registered_owner'])
            audit(request,'equipment_updated',item,values)
    return Response(detail(item))

@api_view(['POST'])
@permission_classes([IsAdminUser])
def assign(request,item_id):
    require(request,'inventory',True)
    assigned_at=parse_jalali(request.data.get('date_jalali',''))
    if assigned_at.date()>timezone.localtime(timezone.now(),assigned_at.tzinfo).date():raise ValidationError('تاریخ تحویل نمی‌تواند در آینده باشد.')
    notes=str(request.data.get('details','')).strip()
    if len(notes)>20000:raise ValidationError('توضیحات بیش از حد طولانی است.')
    uid=request.data.get('user_id')
    if uid is not None and (type(uid) is not int or uid<=0):raise ValidationError('پرسنل معتبر انتخاب کنید.')
    target=get_object_or_404(get_user_model(),pk=uid,is_active=True) if uid else None
    try:
        with transaction.atomic():
            item=get_object_or_404(EquipmentItem.objects.select_for_update(),pk=item_id)
            if item.removed_at:
                return Response({'detail':'برای تغییر تحویل‌گیرنده، سیم‌کارت را به موجودی بازگردانید.'},status=409)
            row=current(item)
            expected=request.data.get('current_assignment_id','missing')
            if expected != (str(row.pk) if row else None):return Response({'detail':'وضعیت تخصیص تغییر کرده است؛ جزئیات را دوباره باز کنید.'},status=409)
            latest=records(item).order_by('-occurred_at').first()
            if latest and assigned_at.date()<(latest.ended_at or latest.occurred_at).astimezone(assigned_at.tzinfo).date():raise ValidationError('تاریخ جدید نمی‌تواند پیش از آخرین تحویل باشد.')
            if row and target and row.user_id==target.pk:raise ValidationError('این دارایی از قبل به همین شخص اختصاص دارد.')
            # Same-day return/transfer keeps event ordering within the entered civil date.
            if row and assigned_at<row.occurred_at:assigned_at=row.occurred_at
            if row:
                row.status='closed';row.ended_at=assigned_at;row.save(update_fields=['status','ended_at','updated_at'])
            if target:
                row=Record.objects.create(user=target,kind=item.kind,title=item.name or ('سیم‌کارت' if item.kind=='sim' else 'گوشی'),reference=item.identifier,occurred_at=assigned_at,details=notes,created_by=request.user,source='inventory')
            elif not row:raise ValidationError('این دارایی در حال حاضر تحویل کسی نیست.')
            elif notes and item.kind == 'sim':
                EquipmentHistoryEntry.objects.create(item=item,occurred_at=assigned_at,title='بازگشت به موجودی',details=notes)
            audit(request,'equipment_assigned' if target else 'equipment_returned',item,{'user':target.pk if target else row.user_id,'date_jalali':jalali_string(assigned_at),'record':str(row.pk)})
    except IntegrityError:raise ValidationError('تخصیص هم‌زمان ثبت شده است؛ وضعیت را بازخوانی کنید.')
    return Response(detail(item))

@api_view(['GET'])
@permission_classes([IsAdminUser])
def people(request):
    require(request,'inventory')
    search=request.query_params.get('search','').strip()[:150].translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))
    rows=get_user_model().objects.all()
    if request.query_params.get('include_terminated') != '1':rows=rows.filter(is_active=True)
    for term in search.split():
        rows=rows.filter(Q(first_name__icontains=term)|Q(last_name__icontains=term)|phone_search('username',term))
    return Response([person(u) for u in rows.order_by('first_name','last_name','pk')[:50]])

@api_view(['POST'])
@permission_classes([IsAdminUser])
def import_items(request):
    require(request,'inventory',True)
    upload=request.FILES.get('file');kind=request.data.get('kind')
    if not upload or upload.size>1_000_000 or not upload.name.lower().endswith('.csv'):raise ValidationError('فایل CSV تا ۱ مگابایت انتخاب کنید.')
    try:
        reader=csv.DictReader(io.StringIO(upload.read().decode('utf-8-sig')))
        field='phone_number' if kind=='sim' else 'serial_number'
        if not reader.fieldnames or field not in reader.fieldnames:raise ValidationError(f'ستون {field} در فایل لازم است.')
        values=[];seen=set()
        for index,row in enumerate(reader,2):
            if index>501:raise ValidationError('هر فایل حداکثر ۵۰۰ ردیف داشته باشد.')
            try:v=item_values({'kind':kind,'identifier':row.get(field),'name':row.get('name') or '','registered_owner':row.get('registered_owner') or '','provider':row.get('provider') or ''})
            except ValidationError as e:raise ValidationError(f'ردیف {index}: {e.detail}')
            if v['identifier'] in seen:raise ValidationError(f'شناسه تکراری در ردیف {index}.')
            seen.add(v['identifier']);values.append(v)
        if not values:raise ValidationError('فایل فاقد ردیف اطلاعات است.')
    except (UnicodeError,csv.Error):raise ValidationError('فایل CSV با کدگذاری UTF-8 معتبر انتخاب کنید.')
    with transaction.atomic():
        added=0
        for v in values:
            if not EquipmentItem.objects.filter(kind=v['kind'],identifier__in=aliases(v['kind'],v['identifier'])).exists():
                EquipmentItem.objects.create(**v);added+=1
        audit(request,'equipment_imported',EquipmentItem(),{'kind':kind,'added':added,'existing':len(values)-added})
    return Response({'added':added,'existing':len(values)-added},status=201)

@api_view(['POST'])
@permission_classes([IsAdminUser])
def upload_document(request,item_id,assignment_id=None):
    require(request,'inventory',True)
    upload=request.FILES.get('file');suffix,mime=validate_document(upload,'agreement')
    if mime.startswith('image/'):
        try:
            import av
            with av.open(io.BytesIO(upload.read())) as image:
                stream=image.streams.video[0]
                if not 0<stream.codec_context.width*stream.codec_context.height<=24_000_000:raise ValueError()
                next(image.decode(stream))
        except Exception:raise ValidationError('تصویر قابل خواندن نیست یا ابعاد آن بیش از حد بزرگ است.') from None
        finally:upload.seek(0)
    path=None
    try:
        with transaction.atomic():
            item=get_object_or_404(EquipmentItem.objects.select_for_update(),pk=item_id)
            row=current(item)
            if assignment_id:
                row=get_object_or_404(records(item),pk=assignment_id)
            elif request.data.get('current_assignment_id') != (str(row.pk) if row else ''):
                return Response({'detail':'تخصیص تغییر کرده است؛ ابتدا جزئیات را به‌روزرسانی کنید.'},status=409)
            if row:doc,path=save_document(row,upload)
            else:
                key,path=store_private_upload(upload,category='equipment',extension=suffix)
                doc=EquipmentDocument.objects.create(item=item,name=Path(upload.name).name[:200],storage_key=key,mime_type=mime,size=upload.size)
            audit(request,'equipment_undertaking_uploaded',item,{'document':str(doc.pk),'user':row.user_id if row else None})
    except Exception:
        if path:path.unlink(missing_ok=True)
        raise
    return Response(detail(item),status=201)

@api_view(['GET'])
@permission_classes([IsAdminUser])
def document_content(request,document_id,ledger=False):
    require(request,'inventory')
    if ledger:
        obj=get_object_or_404(PersonnelAttachment.objects.select_related('record'),pk=document_id,record__kind__in=['sim','phone'])
        get_object_or_404(EquipmentItem,kind=obj.record.kind,identifier__in=aliases(obj.record.kind,obj.record.reference))
    else:obj=get_object_or_404(EquipmentDocument,pk=document_id)
    root=Path(settings.VIDEO_ROOT).resolve();path=(root/obj.storage_key).resolve()
    if not path.is_relative_to(root) or not path.is_file():return Response({'detail':'فایل یافت نشد.'},status=404)
    audit(request,'equipment_undertaking_viewed',obj)
    response=FileResponse(path.open('rb'),content_type=obj.mime_type,filename=obj.name,as_attachment=request.query_params.get('download')=='1')
    response['Cache-Control']='private, no-store';response['X-Content-Type-Options']='nosniff';response['X-Frame-Options']='SAMEORIGIN';response['Content-Security-Policy']="default-src 'none'; frame-ancestors 'self'; sandbox"
    return response


def history_date(value):
    result = parse_jalali(value)
    if result.date() > timezone.localtime(timezone.now(), result.tzinfo).date():
        raise ValidationError('تاریخ نمی‌تواند در آینده باشد.')
    return result


@api_view(['POST', 'PATCH'])
@permission_classes([IsAdminUser])
def history_event(request, item_id, event_id=None):
    require(request, 'inventory', True)
    if (request.method == 'PATCH') != bool(event_id):
        return Response(status=405)
    title = str(request.data.get('title') or '').strip()
    notes = str(request.data.get('details') or '').strip()
    if not title or len(title) > 200 or len(notes) > 20000:
        raise ValidationError('عنوان و توضیحات معتبر وارد کنید.')
    date = history_date(request.data.get('date_jalali', ''))
    with transaction.atomic():
        item = get_object_or_404(EquipmentItem.objects.select_for_update(), pk=item_id, kind='sim')
        row = get_object_or_404(item.history_entries, pk=event_id) if event_id else EquipmentHistoryEntry(item=item)
        row.title, row.details, row.occurred_at = title, notes, date
        row.save()
        audit(request, 'equipment_history_updated' if event_id else 'equipment_history_added', item, {'event':str(row.pk)})
    return Response(detail(item), status=200 if event_id else 201)


@api_view(['POST', 'PATCH'])
@permission_classes([IsAdminUser])
def assignment_history(request, item_id, assignment_id=None):
    require(request, 'inventory', True)
    if (request.method == 'PATCH') != bool(assignment_id):
        return Response(status=405)
    notes = str(request.data.get('details') or '').strip()
    if len(notes) > 20000:
        raise ValidationError('توضیحات بیش از حد طولانی است.')
    with transaction.atomic():
        item = get_object_or_404(EquipmentItem.objects.select_for_update(), pk=item_id, kind='sim')
        others = records(item)
        if assignment_id:
            row = get_object_or_404(others, pk=assignment_id)
            others = others.exclude(pk=row.pk)
        else:
            uid = request.data.get('user_id')
            if type(uid) is not int or uid <= 0:
                raise ValidationError('پرسنل معتبر انتخاب کنید.')
            user = get_object_or_404(get_user_model(), pk=uid)
            row = Record(user=user, kind=item.kind, reference=item.identifier, title=item.name or 'سیم‌کارت',
                         source='inventory', created_by=request.user, status='closed')
        start = history_date(request.data.get('date_jalali', ''))
        if row.pk and row.occurred_at and jalali_string(row.occurred_at) == jalali_string(start):
            start = row.occurred_at
        end = None
        if row.status != 'active' or row.archived_at:
            value = request.data.get('ended_date_jalali')
            if value:
                end = history_date(value)
                if row.ended_at and jalali_string(row.ended_at) == jalali_string(end):
                    end = row.ended_at
                elif end.date() == start.astimezone(end.tzinfo).date():
                    end = start
            elif not assignment_id or row.ended_at:
                raise ValidationError('تاریخ بازگشت را وارد کنید.')
        if end and end < start:
            raise ValidationError('تاریخ بازگشت باید در روز تحویل یا پس از آن باشد.')
        if not assignment_id or (start, end) != (row.occurred_at, row.ended_at):
            overlap = others.filter(archived_at__isnull=True).filter(
                Q(ended_at__gt=start) | Q(ended_at__isnull=True, status='active')
            )
            if end:
                overlap = overlap.filter(occurred_at__lt=end)
                if end == start:
                    overlap = overlap.filter(occurred_at__lte=start)
            if overlap.exists():
                raise ValidationError('این بازه با یکی از تحویل‌های ثبت‌شده هم‌پوشانی دارد.')
        row.occurred_at, row.ended_at, row.details = start, end, notes
        row.save()
        audit(request, 'equipment_custody_corrected' if assignment_id else 'equipment_custody_backfilled',
              item, {'record':str(row.pk), 'user':row.user_id})
    return Response(detail(item), status=200 if assignment_id else 201)


def sim_custody():
    # Compare the last ten digits for normalized Iranian mobile numbers. The
    # length check keeps non-Iranian inventory numbers on exact matching.
    iranian_forms = (
        Q(reference__startswith='+989', reference_length=13) |
        Q(reference__startswith='09', reference_length=11) |
        Q(reference__startswith='989', reference_length=12) |
        Q(reference__startswith='00989', reference_length=14)
    )
    inventory = EquipmentItem.objects.filter(kind='sim').annotate(
        reference_length=Length('identifier'),
        local_number=Right('identifier', 10),
    )
    inventory_forms = Q()
    for prefix, length in [('+989', 13), ('09', 11), ('989', 12), ('00989', 14)]:
        inventory_forms |= Q(identifier__startswith=prefix, reference_length=length)
    exact = Exists(inventory.filter(identifier=OuterRef('reference')))
    equivalent = Exists(inventory.filter(inventory_forms, local_number=OuterRef('local_number')))
    return Record.objects.filter(kind='sim').annotate(
        reference_length=Length('reference'), local_number=Right('reference', 10),
    ).filter(exact | (iranian_forms & equivalent))


@api_view(['GET'])
@permission_classes([IsAdminUser])
def recipients(request, user_id=None):
    require(request, 'inventory')
    history = sim_custody()
    if user_id is not None:
        user = get_object_or_404(get_user_model(), pk=user_id, pk__in=history.values('user_id'))
        rows = history.filter(user=user).select_related('user').prefetch_related('attachments')
        identities = {alias for row in rows for alias in aliases('sim', row.reference)}
        items = {alias:item for item in EquipmentItem.objects.filter(kind='sim', identifier__in=identities)
                 for alias in aliases('sim', item.identifier)}
        return Response({'person':person(user), 'assignments':[
            {'assignment':custody(row), 'item_id':str(item.pk), 'identifier':item.identifier, 'provider':item.provider}
            for row in rows if (item := items.get(row.reference))
        ]})
    search = request.query_params.get('search', '').strip()[:150].translate(
        str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))
    status = request.query_params.get('status', 'all')
    if status not in ('all', 'assigned', 'former'):
        raise ValidationError('فیلتر وضعیت معتبر نیست.')
    try:
        offset = max(0, min(int(request.query_params.get('offset', 0)), 1_000_000))
    except ValueError:
        raise ValidationError('صفحه معتبر نیست.')
    user_history = history.filter(user_id=OuterRef('pk'))
    rows = get_user_model().objects.annotate(
        has_history=Exists(user_history),
        has_current=Exists(user_history.filter(status='active', archived_at__isnull=True)),
    ).filter(has_history=True)
    if status != 'all':
        rows = rows.filter(has_current=status=='assigned')
    if search:
        rows = rows.annotate(full_name=Concat('first_name', Value(' '), 'last_name')).filter(
            Q(full_name__icontains=search) | phone_search('username', search) |
            Exists(user_history.filter(phone_search('reference', search)))
        )
    return Response({'count':rows.count(), 'results':[
        {**person(user), 'has_current':user.has_current}
        for user in rows.order_by('first_name','last_name','pk')[offset:offset+40]
    ]})
