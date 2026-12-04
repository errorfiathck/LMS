from .attendance_schedule import hours as scheduled_hours
"""Read-only attendance decision support; shares the authoritative daily roster."""
import hashlib
from collections import Counter,defaultdict
from datetime import datetime,timedelta,time
from types import SimpleNamespace
from django.utils import timezone
from django.core.cache import cache
from rest_framework import serializers
from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from .attendance_roster import roster_data
from .attendance_report import current_policy,departure_time,TZ
from .personnel import require

def issue_explanation(kind, person, day, policy):
    attendance=person.get('attendance') or {}
    stamp=lambda value: datetime.fromisoformat(value).astimezone(TZ).strftime('%H:%M:%S') if isinstance(value,str) else value.astimezone(TZ).strftime('%H:%M:%S') if value else 'ثبت نشده'
    date=day.isoformat()
    if kind=='late':
        return f"در تاریخ {date}، ورود ساعت {stamp(attendance.get('entry'))} ثبت شده است؛ شروع موظفی {policy.start_time.strftime('%H:%M')} و تأخیر محاسبه‌شده پس از اعمال مرخصی مجاز {attendance.get('late_minutes') or 0} دقیقه است. آستانه هشدار تأخیر غیرعادی {max(30,policy.late_threshold_minutes)} دقیقه است."
    if kind=='absent':
        return f"در تاریخ {date}، پس از موعد شروع {policy.start_time.strftime('%H:%M')} و مهلت {policy.late_threshold_minutes} دقیقه‌ای، ورود معتبر یا مرخصی تأییدشده‌ای در گزارش روز یافت نشد. این هشدار نبودِ سابقه را نشان می‌دهد و به‌تنهایی اثبات غیبت نیست؛ اتصال دستگاه و مجوزها بررسی شوند."
    if kind=='missing_checkout':
        return f"در تاریخ {date}، ورود ساعت {stamp(attendance.get('entry'))} ثبت شده ولی آخرین بازه تردد هنوز باز است و خروج معتبر برای بستن آن یافت نشد. روز گزارش پایان یافته یا ساعت بررسی از ۲۱:۰۰ گذشته است. تعداد اسکن‌های روز: {len(person.get('events',[]))}."
    if kind=='unmapped':
        return f"در تاریخ {date}، برای این کارمند اتصال قابل شناسایی به کد دستگاه و حضور معتبر یافت نشد. بدون اتصال دستگاه، غیبت قطعی یا ساعات حضور قابل استنتاج نیست. کد پرسنل در بخش اتصال دستگاه بررسی شود."
    if kind=='leave_pending':
        pending=[r for r in person.get('leave',[]) if r['status']=='pending']
        return f"{len(pending)} درخواست مرخصی در انتظار تصمیم برای تاریخ {date} وجود دارد: "+'؛ '.join(f"{stamp(r['start'])} تا {stamp(r['end'])} · {r.get('title','مرخصی')}" for r in pending)
    if kind=='early':
        events=[e for e in person.get('events',[]) if e.get('early_departure_seconds',0)>0]
        return f"در تاریخ {date} خروج زودهنگام ثبت شده است: "+'؛ '.join(f"ساعت {stamp(e['time'])} · {round(e['early_departure_seconds']/60)} دقیقه پیش از موعد مرخصی" for e in events)
    return 'جزئیات این مورد در گزارش روز قابل بررسی است.'


class Filters(serializers.Serializer):
    start=serializers.DateField()
    end=serializers.DateField()
    team=serializers.IntegerField(min_value=1,required=False)
    search=serializers.CharField(max_length=100,required=False,allow_blank=True)
    def validate(self,data):
        today=timezone.now().astimezone(TZ).date()
        if data['end']>today or not 0<=(data['end']-data['start']).days<=365:
            raise serializers.ValidationError('بازه باید حداکثر ۳۶۶ روز باشد و در آینده نباشد.')
        return data

@api_view(['GET'])
@permission_classes([IsAdminUser])
def overview(request):
    require(request,'attendance')
    form=Filters(data=request.query_params);form.is_valid(raise_exception=True)
    values=form.validated_data
    key='attendance-overview-v8:'+str(request.user.pk)+':'+hashlib.sha256(str(values).encode()).hexdigest()
    cached=cache.get(key)
    if cached:return Response(cached,headers={'Cache-Control':'private, no-store'})
    now=timezone.now().astimezone(TZ);policy=current_policy()
    from .personnel_models import PersonnelRecord
    fine_totals=Counter()
    for fine in PersonnelRecord.objects.filter(kind='penalty',source='attendance_tardiness',archived_at__isnull=True,occurred_at__gte=datetime.combine(values['start'],time.min,TZ),occurred_at__lt=datetime.combine(values['end']+timedelta(days=1),time.min,TZ)).exclude(status__in=['pending','rejected']):
        fine_totals[fine.user_id,str(fine.external_id).rsplit(':',1)[-1]]+=(fine.amount_minor or 0)/10
    daily_cache={}
    day=values['start'];days=[];people=[];units=defaultdict(lambda:Counter());alerts=[]
    totals=Counter();teams=[];range_late=Counter();person_totals=defaultdict(Counter);person_days=defaultdict(list);all_people={}
    while day<=values['end']:
        params={'day':day.isoformat(),'active':'1','status':'all',**{k:str(v) for k,v in values.items() if k in ('team','search')}}
        daily=roster_data(SimpleNamespace(query_params=params,user=request.user),paginate=False).data
        daily_cache[day]=daily
        teams=daily['teams'];stats=Counter();rows=daily['results']
        for person in rows:
            attendance=person['attendance'];state=person['status']
            shift=datetime.combine(day,scheduled_hours(policy,day)[0],TZ)
            if state=='absent' and day==now.date() and now<shift+timedelta(minutes=policy.late_threshold_minutes):state='not_due'
            all_people[person['id']]={**person,'status':state}
            expected=state not in ('holiday','suspended','exempt','unmapped','not_due')
            person_days[person['id']].append({'day':day.isoformat(),'status':state,'attendance':{**attendance,'events':person.get('events',[])} if attendance else None,'leave':person.get('leave',[]),'holiday':daily['holiday_title'],'late_penalty_rials':fine_totals[person['id'],day.isoformat()] if state=='late' else 0})
            present=bool(attendance)
            person_totals[person['id']]['range_present_days']+=int(present)
            person_totals[person['id']]['range_absent_days']+=int(expected and not present and state=='absent')
            person_totals[person['id']]['range_work_minutes']+=attendance['minutes'] if attendance else 0
            person_totals[person['id']]['range_late_minutes']+=(attendance['late_minutes'] or 0) if attendance else 0
            stats['total']+=1;stats[state]+=1
            stats['expected']+=int(expected)
            stats['present_days']+=int(expected and present)
            stats['absent_days']+=int(expected and not present and state!='leave' and state!='leave_pending')
            if attendance:
                stats['arrivals']+=1;stats['late_count']+=int(state=='late')
                range_late[person['id']]+=int(state=='late')
                stats['late_minutes']+=(attendance['late_minutes'] or 0) if state=='late' else 0
                stats['minutes']+=attendance['minutes']
                # An open session is still running today, not a missing-checkout alert.
                missing=attendance['status']=='open' and (day<now.date() or now.time()>time(21))
                if missing:stats['missing_checkout']+=1
                early=any(e.get('early_departure_seconds',0)>0 for e in person['events'])
                if early:stats['early']+=1
            else:missing=False;early=False
            for unit in person['teams'] or ['بدون تیم']:
                units[unit]['people_days']+=1;units[unit]['expected']+=int(expected)
                units[unit]['present']+=int(expected and present);units[unit]['absent']+=int(expected and not present and state=='absent')
                units[unit]['late']+=int(state=='late');units[unit]['minutes']+=attendance['minutes'] if attendance else 0
            if day==values['end']:
                person={**person,'status':state};people.append(person)
            for kind,condition in [('absent',state=='absent'),('missing_checkout',missing),('unmapped',state=='unmapped'),('late',bool(attendance and (attendance['late_minutes'] or 0)>=max(30,policy.late_threshold_minutes))),('leave_pending',state=='leave_pending'),('early',early)]:
                if condition:alerts.append({'kind':kind,'user_id':person['id'],'name':person['name'],'day':day.isoformat(),'explanation':issue_explanation(kind,person,day,policy)})
        totals.update(stats);days.append({'day':day.isoformat(),'holiday':daily['holiday_title'],**stats})
        day+=timedelta(days=1)
    people=list(all_people.values())
    from .attendance_period import period_cards
    cards=period_cards(people,person_days)
    alerts.sort(key=lambda item:(item['day'],item['name'],item['kind']),reverse=True)
    # Consecutive working-day absences, independent of the visible chart range.
    streaks=Counter();stopped=set();last_absence={}
    for offset in range(14):
        check=values['end']-timedelta(days=offset)
        if check==now.date() and now.time()<time(18):continue
        params={'day':check.isoformat(),'active':'1','status':'all',**{k:str(v) for k,v in values.items() if k in ('team','search')}}
        check_data=daily_cache.get(check)
        if check_data is None:check_data=roster_data(SimpleNamespace(query_params=params,user=request.user),paginate=False).data
        for person in check_data['results']:
            uid=person['id']
            if uid in stopped or person['status']=='holiday':continue
            if person['status']=='absent':
                streaks[uid]+=1
                last_absence.setdefault(uid,check.isoformat())
            else:stopped.add(uid)
    repeated=[{'user_id':p['id'],'name':p['name'],'days':streaks[p['id']],'day':last_absence[p['id']],'kind':'repeated_absence','explanation':f"{streaks[p['id']]} روز کاری متوالی بدون ورود معتبر یا مرخصی تأییدشده در پنجره ۱۴ روزه منتهی به {values['end'].isoformat()} شناسایی شد. آخرین روز: {last_absence[p['id']]}. تعطیلات نادیده گرفته شده و حضور، مرخصی یا تعلیق زنجیره را قطع می‌کند."} for p in people if streaks[p['id']]>=3]
    from .personnel_models import PersonnelRecord
    from .leave_requests import used_leave_minutes
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    range_start=datetime.combine(values['start'],time.min,TZ)
    range_end=min(datetime.combine(values['end']+timedelta(days=1),time.min,TZ),now)
    leave_totals=Counter();reports={}
    for record in PersonnelRecord.objects.filter(user_id__in=[p['id'] for p in people],kind='leave',archived_at__isnull=True,occurred_at__lt=range_end,ended_at__gt=range_start).filter(Q(status='approved')|Q(status='closed',reference__startswith='cancelled_approved:')).select_related('user'):
        from .leave_state import cancellation_end
        effective_end=cancellation_end(record.ended_at,record.reference,record.updated_at) if record.status=='closed' else record.ended_at
        overlap=max(0,(min(effective_end,range_end)-max(record.occurred_at,range_start)).total_seconds())
        span=(record.ended_at-record.occurred_at).total_seconds()
        if overlap and span>0:leave_totals[record.user_id]+=used_leave_minutes([record],reports)*overlap/span
    joined=dict(get_user_model().objects.filter(pk__in=[p['id'] for p in people]).values_list('pk','date_joined'))
    for person in people:
        person['leave_taken_minutes']=round(leave_totals[person['id']],2)
        person['status_days']=person_days[person['id']]
        person['range_late_days']=range_late[person['id']]
        person.update({key:person_totals[person['id']][key] for key in ['range_present_days','range_absent_days','range_work_minutes','range_late_minutes']})
        person['registered_at']=joined[person['id']]
    today_params={'day':now.date().isoformat(),'active':'1','status':'all',**{k:str(v) for k,v in values.items() if k in ('team','search')}}
    today_people=roster_data(SimpleNamespace(query_params=today_params,user=request.user),paginate=False).data['results']
    recent_dates=dict(get_user_model().objects.filter(date_joined__gte=datetime.combine(now.date()-timedelta(days=6),time.min,TZ),date_joined__lte=now).values_list('pk','date_joined'))
    summaries={p['id']:p for p in people}
    for person in today_people:
        if person['status']=='absent' and now<datetime.combine(now.date(),scheduled_hours(policy,now.date())[0],TZ)+timedelta(minutes=policy.late_threshold_minutes):person['status']='not_due'
        person.update({key:summaries.get(person['id'],{}).get(key,0) for key in ['leave_taken_minutes','range_late_days','range_present_days','range_absent_days','range_work_minutes','range_late_minutes']})
        person['status_days']=person_days[person['id']]
        person['registered_at']=joined.get(person['id'],recent_dates.get(person['id']))
    recent=[{**p,'registered_at':recent_dates[p['id']]} for p in today_people if p['id'] in recent_dates]
    expected=totals['expected'];arrivals=totals['arrivals']
    result={'period_cards':cards,'generated_at':now.isoformat(),'start':values['start'],'end':values['end'],'teams':teams,
        'recent_registrations':recent,'today_people':today_people,'today':now.date().isoformat(),'repeated_absences':repeated,'daily':days,'people':people,'alerts':alerts,'units':[{'name':name,**data,'rate':round(100*data['present']/data['expected'],1) if data['expected'] else None} for name,data in units.items()],
        'metrics':{'attendance_rate':round(100*totals['present_days']/expected,1) if expected else None,
        'absence_rate':round(100*totals['absent_days']/expected,1) if expected else None,
        'late_rate':round(100*totals['late_count']/arrivals,1) if arrivals else None,
        'average_late':round(totals['late_minutes']/totals['late_count'],1) if totals['late_count'] else 0,
        'worked_minutes':totals['minutes'],'average_minutes':round(totals['minutes']/arrivals) if arrivals else 0},
        'limitations':['مأموریت، استراحت و گردش تأیید اضافه‌کاری هنوز منبع داده ساختاریافته ندارند؛ صفر محسوب نشده‌اند.','ساعات کار فقط بازه‌های ورود و خروج تکمیل‌شده است. روز جاری و نشست‌های باز نهایی نیستند.','نرخ‌ها بر مبنای کارکنان فعال فعلی، تاریخ ثبت‌نام، تعطیلات و تعلیق محاسبه می‌شوند؛ بازسازی وضعیت استخدام تاریخی کامل نیست.','آمار واحدها هم‌پوشانی دارد؛ یک فرد می‌تواند عضو چند تیم باشد. حضور، معیار بهره‌وری نیست.']}
    cache.set(key,result,30)
    return Response(result,headers={'Cache-Control':'private, no-store'})

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def review(request):
    from .models import AuditLog
    from django.contrib.auth import get_user_model
    from django.shortcuts import get_object_or_404
    require(request,'attendance',request.method=='POST')
    class Input(serializers.Serializer):
        user_id=serializers.IntegerField(min_value=1)
        day=serializers.DateField()
        kind=serializers.ChoiceField(choices=['absent','missing_checkout','unmapped','late','leave_pending','early','repeated_absence'])
        description=serializers.CharField(max_length=4000,required=False)
    form=Input(data=request.data if request.method=='POST' else request.query_params);form.is_valid(raise_exception=True)
    data=form.validated_data;user=get_object_or_404(get_user_model(),pk=data['user_id'])
    if request.method=='POST':
        if not data.get('description'):raise serializers.ValidationError('شرح بررسی الزامی است.')
        AuditLog.objects.create(actor=request.user,action='attendance_issue_reviewed',object_type='auth.User',object_id=str(user.pk),metadata={**data,'day':data['day'].isoformat()})
    notes=AuditLog.objects.filter(action='attendance_issue_reviewed',object_type='auth.User',object_id=str(user.pk),metadata__day=data['day'].isoformat(),metadata__kind=data['kind']).select_related('actor').order_by('-created_at','-pk')[:30]
    return Response({'notes':[{'id':n.pk,'description':n.metadata['description'],'created_at':n.created_at,'author':n.actor.get_full_name() or n.actor.username if n.actor else '—'} for n in notes]},headers={'Cache-Control':'private, no-store'})
