import React from 'react';
import {SolarDateField,solarToday} from './SolarDateField';
import {newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './leave.css';
import './leave-request.css';

const fa=new Intl.NumberFormat('fa-IR');
function leaveDuration(minutes:number){const h=Math.floor(minutes/60),m=minutes%60;return [h?fa.format(h)+' ساعت':'',m?fa.format(m)+' دقیقه':''].filter(Boolean).join(' و ')||'۰ دقیقه'}
const statuses:Record<string,string>={pending:'در انتظار بررسی',approved:'تأیید شده',rejected:'رد شده',cancelled:'لغو شده'};
const dateLabel=(day:string)=>new Date(day+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'long'});
function gregorian(value:string){
    const normalized=normalizeRegistrationDate(value);
    if(!normalized)throw Error('تاریخ را کامل وارد کنید.');
    const [year,month,day]=normalized.split('/').map(Number);
    return new Date(newYear(year)+((month<=6?(month-1)*31:186+(month-7)*30)+day-1)*86400000).toISOString().slice(0,10);
}
type LeaveRow={used_minutes?:number;credited_minutes?:number;id:string;name:string;day:string;minutes:number;status:string;reason:string;decision:string;start:string;end:string};
type Balance={limit_minutes:number;used_minutes:number;pending_minutes:number;remaining_minutes:number};
async function api(url:string,method='GET',body?:unknown){
    const response=await fetch(url,{method,credentials:'include',signal:AbortSignal.timeout(15000),
        headers:body?{'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(s=>s.startsWith('csrftoken='))?.slice(10)||''}:{},
        body:body?JSON.stringify(body):undefined});
    const data=await response.json().catch(()=>null);
    if(!response.ok)throw Object.assign(Error(data?.detail||Object.values(data||{}).flat().join(' ')||'عملیات انجام نشد.'),{eligibility:data?.eligibility});
    return data;
}
export function LeavePage({admin=false,canWrite=false,previewUserId}:{admin?:boolean;canWrite?:boolean;previewUserId?:string}){
    const id=React.useId();
    const [day,setDay]=React.useState(solarToday);
    const [start,setStart]=React.useState('10:00');
    const [chosenStart,setChosenStart]=React.useState<string|null>(null);
    const [end,setEnd]=React.useState<string|null>(null);
    const startTime=chosenStart??start;
    const asMinutes=(value:string)=>{const [h,m]=value.split(':').map(Number);return h*60+m};
    const asTime=(minutes:number)=>`${String(Math.floor(minutes/60)%24).padStart(2,'0')}:${String(minutes%60).padStart(2,'0')}`;
    const endTime=end??asTime(asMinutes(start)+20);
    const requestedMinutes=asMinutes(endTime)-asMinutes(startTime);
    const durationValid=requestedMinutes>0&&asMinutes(startTime)>=asMinutes(start)&&asMinutes(endTime)<=asMinutes(start)+480;
    const [sosAllowed,setSosAllowed]=React.useState(false);
    const [sos,setSos]=React.useState(false);
    const [sosBalance,setSosBalance]=React.useState({limit:0,remaining:0,used:0});
    const [leaveOptions,setLeaveOptions]=React.useState<any>({});
    const [acceptFee,setAcceptFee]=React.useState(false);
    const [reason,setReason]=React.useState('');
    const [status,setStatus]=React.useState('pending');
    const [search,setSearch]=React.useState('');
    const [searchTerm,setSearchTerm]=React.useState('');
    const actionLock=React.useRef(false);
    React.useEffect(()=>{
        const timer=window.setTimeout(()=>setSearchTerm(search.trim()),250);
        return ()=>window.clearTimeout(timer);
    },[search]);
    const [from,setFrom]=React.useState('');
    const [to,setTo]=React.useState('');
    const [rows,setRows]=React.useState<LeaveRow[]>([]);
    const [total,setTotal]=React.useState(0);
    const [eligibility,setEligibility]=React.useState<{allowed:boolean;reasons:string[];active_script?:boolean}|null>(null);
    const [eligibilityLoading,setEligibilityLoading]=React.useState(!admin);
    const [balance,setBalance]=React.useState<Balance|null>(null);
    const [loading,setLoading]=React.useState(true);
    const [busy,setBusy]=React.useState(false);
    const [error,setError]=React.useState('');
    const [decisionError,setDecisionError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    const [version,refresh]=React.useReducer(n=>n+1,0);
    const [note,setNote]=React.useState<Record<string,string>>({});
    React.useEffect(()=>{
        let alive=true;
        setLoading(true);setError('');setBalance(null);if(!admin){setEligibility(null);setEligibilityLoading(true)}
        let url=previewUserId?`/api/admin/users/${previewUserId}/staff-panel/?section=leave&`:'/api/leave/requests/';
        try{
            if(admin){
                const params=new URLSearchParams({status,search:searchTerm});
                if(from)params.set('start',gregorian(from));
                if(to)params.set('end',gregorian(to));
                if(from&&to&&gregorian(from)>gregorian(to))throw Error('تاریخ پایان باید پس از تاریخ شروع باشد.');
                url='/api/admin/attendance/leave/?'+params;
            }else url+=(previewUserId?'':'?')+'day='+gregorian(day);
        }
        catch(e){setError((e as Error).message);setLoading(false);setEligibilityLoading(false);return}
        api(url).then(data=>{if(alive){setLeaveOptions(data.leave_options||{});setRows(data.results);setSosAllowed(!!data.sos_eligibility?.allowed);setSosBalance(data.sos||{limit:0,remaining:0});setTotal(data.count??data.results.length);setBalance(data.allowance||null);setStart(data.start_time||'10:00');if(!admin){setEligibility(data.eligibility??{allowed:true,reasons:[]})}}})
            .catch(e=>{if(alive)setError(e.message)}).finally(()=>{if(alive){setLoading(false);setEligibilityLoading(false)}});
        return ()=>{alive=false};
    },[admin,day,status,searchTerm,from,to,version,previewUserId]);
    async function submit(event:React.FormEvent){
        event.preventDefault();if(previewUserId||actionLock.current||!durationValid||loading||eligibilityLoading||!(eligibility?.allowed||(sos&&sosAllowed))||!balance||(requestedMinutes>balance.remaining_minutes&&!(sos&&leaveOptions.sos_exceed_allowance)))return;actionLock.current=true;setBusy(true);setError('');setNotice('');
        try{
            const result=await api('/api/leave/requests/','POST',{day:gregorian(day),start_time:startTime,end_time:endTime,reason,sos,accept_sos_fee:acceptFee});
            setNotice(result.status==='approved'?'مرخصی شما به‌صورت خودکار تأیید شد. نتیجه از طریق پیامک اطلاع‌رسانی می‌شود.':'درخواست مرخصی ثبت شد و در انتظار تأیید مدیریت است.');setReason('');setSos(false);refresh();
        }catch(e){setError((e as Error).message);const denied=(e as {eligibility?:{allowed:boolean;reasons:string[]}}).eligibility;if(denied)setEligibility(denied)}finally{actionLock.current=false;setBusy(false)}
    }
    async function decide(row:LeaveRow,next:string){
        if(actionLock.current)return;actionLock.current=true;
        setBusy(true);setDecisionError('');setNotice('');
        try{
            await api('/api/admin/attendance/leave/','PUT',{id:row.id,status:next,note:note[row.id]||''});
            setNotice('نتیجه بررسی ثبت شد و پیامک اطلاع‌رسانی در صف ارسال قرار گرفت.');refresh();
        }catch(e){setDecisionError((e as Error).message)}finally{actionLock.current=false;setBusy(false)}
    }
    return <section className={'leave-page leave-workspace'+(!admin?' leave-personal':'')} dir="rtl" aria-labelledby={id}>
        <header className="leave-hero workspace-hero workspace-hero-attached"><div><p>حضور و مرخصی</p><h2 id={id}>{admin?'درخواست‌های مرخصی':'مرخصی من'}</h2><span>{admin?'بررسی و تصمیم‌گیری درباره درخواست‌های پرسنل':'سهمیه ماهانه ۲۰ ساعت · هر روز کاری ۸ ساعت'}</span></div>{admin&&<a className="leave-direct-link" href="#admin-leave">لینک مستقیم این صفحه ↗</a>}</header>
        <div className="leave-body">
            {error&&<p role="alert" className="leave-alert">{error} <button type="button" onClick={refresh}>تلاش دوباره</button></p>}
            {decisionError&&<p role="alert" className="leave-alert">{decisionError}</p>}
            {notice&&<p role="status" className="leave-notice">{notice}</p>}
            {!admin&&<>
                <div className="leave-balance workspace-metrics">{[
                    ['مانده قابل درخواست',balance?.remaining_minutes],['استفاده‌شده',balance?.used_minutes],['در انتظار تأیید',balance?.pending_minutes],
                ].map(([label,value])=><div key={String(label)}><span>{label}</span><strong>{value==null?'—':leaveDuration(Number(value))}</strong></div>)}</div>
                {!eligibilityLoading&&eligibility&&!eligibility.allowed&&!(sos&&sosAllowed)&&<section className="leave-blocked" role="status"><h3>امکان ثبت درخواست مرخصی ندارید</h3>{eligibility.reasons.map(reason=><p key={reason}>{reason}</p>)}</section>}
                {(!eligibility||eligibility.allowed||(sosAllowed&&sosBalance.remaining>0))&&<form onSubmit={submit} className="leave-form leave-request-form">
                    <fieldset disabled={!!previewUserId||busy||loading||eligibilityLoading||!(eligibility?.allowed||(sos&&sosAllowed))} className="leave-request-fields">
                    <div className="lr-form-heading"><span aria-hidden="true">＋</span><div><h3>درخواست مرخصی جدید</h3><p>تاریخ و مدت دقیق را انتخاب کنید؛ بازه مرخصی پیش از ثبت نمایش داده می‌شود.</p></div></div>
                    <section className="lr-date-section"><SolarDateField id={id+'date'} label="تاریخ مرخصی (شمسی)" value={day} onChange={setDay} invalid={!!error} description={id+'hint'}/></section>
                    {eligibility?.active_script&&<p className="leave-notice">اسکریپت فعال دارید؛ مرخصی کمتر از ۸ ساعت و با تأیید مدیر قابل ثبت است.</p>}
                    <section className="lr-duration" aria-labelledby={id+'duration'}>
                        <div className="lr-section-heading"><h4 id={id+'duration'}>بازه زمانی مرخصی</h4><span>به وقت تهران</span></div>
                        <div className="lr-duration-inputs">
                            <label>زمان شروع<input type="time" dir="ltr" required value={startTime} onChange={e=>setChosenStart(e.target.value)}/></label>
                            <label>زمان پایان<input type="time" dir="ltr" required value={endTime} onChange={e=>setEnd(e.target.value)}/></label>
                            <div className="lr-duration-total"><small>مدت کل</small><strong>{durationValid?leaveDuration(requestedMinutes):'—'}</strong></div>
                        </div>
                        <p className={'lr-duration-hint'+(!durationValid?' is-invalid':'')}>{durationValid?'سهمیه بر اساس مدت این بازه محاسبه می‌شود.':'پایان باید بعد از شروع باشد و هر دو زمان در شیفت کاری قرار بگیرند.'}</p>
                    </section>
                    <section className="leave-notice"><label style={{display:'flex',alignItems:'center',gap:12}}><input style={{width:20,minHeight:20}} type="checkbox" checked={sos} disabled={!sosBalance.remaining||!sosAllowed} onChange={e=>setSos(e.target.checked)}/><strong>SOS · مرخصی اضطراری</strong></label><p>اعتبار باقی‌مانده: {sosBalance.remaining} از {sosBalance.limit} در ماه شمسی انتخابی. ظرفیت روزانه طبق تنظیمات SOS بررسی می‌شود؛ اسکریپت فعال مانع SOS نیست؛ ممنوعیت‌های فردی همچنان اعمال می‌شوند. اعتبار مصرف‌شده با لغو درخواست برنمی‌گردد.</p><p>{leaveOptions.terms}</p>{sos&&<label><input type="checkbox" checked={acceptFee} onChange={e=>setAcceptFee(e.target.checked)}/> هزینه را می‌پذیرم: {fa.format(sosBalance.used?leaveOptions.sos_repeat_fee_rials:balance?.remaining_minutes===0?leaveOptions.sos_first_fee_rials:0)} ریال. SOS دوم و بعدی معادل نرخ روزانه تنظیم‌شده است.</label>}</section><label className="leave-reason lr-reason">توضیح درخواست <span>اختیاری</span><textarea value={reason} maxLength={2000} rows={3} placeholder="در صورت نیاز، توضیح کوتاهی برای مدیر بنویسید…" onChange={e=>setReason(e.target.value)}/></label>
                    <p id={id+'hint'} className="lr-policy-note">سهمیه بر اساس ماه شمسی تاریخ انتخابی است. درخواست‌های در انتظار تأیید نیز از مانده قابل درخواست کسر می‌شوند.</p>
                    {balance&&durationValid&&(requestedMinutes>balance.remaining_minutes&&!(sos&&leaveOptions.sos_exceed_allowance))&&<p className="leave-alert" role="status">{balance.remaining_minutes===0?'سهمیه این ماه تکمیل شده است.':`مدت انتخابی از مانده سهمیه (${leaveDuration(balance.remaining_minutes)}) بیشتر است.`}</p>}
                    </fieldset>
                    <footer className="lr-submit"><span>{busy?'در حال ارسال درخواست…':loading||eligibilityLoading?'در حال بررسی امکان درخواست…':durationValid?`درخواست ${leaveDuration(requestedMinutes)}`:'مدت معتبر وارد کنید'}</span><button className="leave-primary" disabled={!!previewUserId||busy||loading||eligibilityLoading||!(eligibility?.allowed||(sos&&sosAllowed))||!balance||!durationValid||(requestedMinutes>balance.remaining_minutes&&!(sos&&leaveOptions.sos_exceed_allowance))}>{busy?'در حال ثبت…':'ثبت درخواست مرخصی ←'}</button></footer>
                </form>}

            </>}
            {admin&&<div className="leave-filters">
                <SolarDateField id={id+'from'} label="از تاریخ" value={from} onChange={setFrom} invalid={!!error} description={id}/>
                <SolarDateField id={id+'to'} label="تا تاریخ" value={to} onChange={setTo} invalid={!!error} description={id}/>
                <label>وضعیت<select value={status} onChange={e=>setStatus(e.target.value)}><option value="all">همه درخواست‌ها</option>{Object.entries(statuses).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label><label>جست‌وجوی پرسنل<input placeholder="نام یا نام خانوادگی…" maxLength={100} type="search" value={search} onChange={e=>setSearch(e.target.value)}/></label><button disabled={loading||busy} onClick={refresh} type="button">به‌روزرسانی</button>
                {(from||to||search||status!=='pending')&&<button type="button" className="leave-reset" onClick={()=>{setFrom('');setTo('');setSearch('');setSearchTerm('');setStatus('pending')}}>پاک‌کردن فیلترها</button>}</div>}
            <div className="leave-list-heading"><h3>{admin?'فهرست درخواست‌ها':'سوابق درخواست‌های من'}</h3>{!loading&&!error&&<span>{fa.format(rows.length)}{total>rows.length?` از ${fa.format(total)}`:''} درخواست</span>}</div>
            {loading?<p role="status">در حال دریافت اطلاعات…</p>:error?null:!rows.length?<p className="leave-empty">درخواستی با این فیلترها پیدا نشد.</p>:<div className="leave-request-grid">{rows.map(row=><article className="leave-card" data-status={row.status} key={row.id}>
                <header><div><h4>{admin?row.name:dateLabel(row.day)}</h4>{admin&&<small>{dateLabel(row.day)}</small>}</div><span className={'leave-status '+row.status}>{statuses[row.status]||row.status}</span></header>
                <dl><div><dt>مدت مرخصی</dt><dd>{leaveDuration(row.minutes)}</dd></div><div><dt>بازه زمانی</dt><dd>{new Date(row.start).toLocaleTimeString('fa-IR',{timeZone:'Asia/Tehran',hour:'2-digit',minute:'2-digit'})} تا {new Date(row.end).toLocaleTimeString('fa-IR',{timeZone:'Asia/Tehran',hour:'2-digit',minute:'2-digit'})}</dd></div></dl>
                {row.status==='approved'&&<p className="clock-note">مصرف‌شده: {leaveDuration(row.used_minutes??row.minutes)} · بازگشت به سهمیه: {leaveDuration(row.credited_minutes??0)}</p>}
                {row.reason&&<div className="leave-request-reason"><small>توضیح درخواست</small><p className="leave-text">{row.reason}</p></div>}
                {row.decision&&<div className="leave-manager-response"><small>نتیجه بررسی</small><p className="leave-text">{row.decision}</p></div>}
                {admin&&canWrite&&['pending','approved'].includes(row.status)&&<div className="leave-decision"><label>توضیح مدیریت / علت لغو (اختیاری)<input disabled={busy} value={note[row.id]||''} maxLength={200} onChange={e=>setNote({...note,[row.id]:e.target.value})} placeholder="توضیح تصمیم مدیریت…"/></label>{row.status==='pending'&&<><button disabled={busy} className="leave-primary" onClick={()=>void decide(row,'approved')}>تأیید درخواست</button><button disabled={busy} className="leave-reject" onClick={()=>void decide(row,'rejected')}>رد درخواست</button></>}<button type="button" className="leave-reject" style={{gridColumn:'1 / -1'}} disabled={busy} onClick={()=>{if(window.confirm('مرخصی این فرد لغو و سهمیه آن بازگردانده شود؟ سوابق و خروج‌های مجاز قبلی حفظ می‌شوند.'))void decide(row,'cancelled')}}>لغو مرخصی و بازگرداندن سهمیه</button></div>}

            </article>)}</div>}
        </div>
    </section>;
}

export function AbsenceSettings({canWrite}:{canWrite:boolean}){
    const [policy,setPolicy]=React.useState<Record<string,unknown>|null>(null);
    const [amount,setAmount]=React.useState('2208000');
    const [day,setDay]=React.useState('');
    const [error,setError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    const [busy,setBusy]=React.useState(false);
    const [revision,reload]=React.useReducer(n=>n+1,0);
    const id=React.useId();
    React.useEffect(()=>{
        let alive=true;setError('');
        api('/api/admin/attendance/policy/').then(data=>{
            if(!alive)return;
            setPolicy(data);setAmount(String(data.absence_penalty_tomans));
            if(data.absence_effective_date){
                const parts=new Intl.DateTimeFormat('en-US-u-ca-persian',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(data.absence_effective_date+'T12:00:00Z'));
                setDay(['year','month','day'].map(k=>parts.find(p=>p.type===k)?.value).join('/'));
            }
        }).catch(e=>{if(alive)setError(e.message)});
        return ()=>{alive=false};
    },[revision]);
    async function save(event:React.FormEvent){
        event.preventDefault();if(!canWrite||!policy||busy)return;setBusy(true);setError('');setNotice('');
        try{
            const next=await api('/api/admin/attendance/policy/','PUT',{
                absence_penalty_tomans:Number(amount),absence_effective_date:day?gregorian(day):null,
            });
            setPolicy(next);setNotice('تنظیمات غیبت ذخیره شد.');
        }catch(e){setError((e as Error).message)}finally{setBusy(false)}
    }
    return <section className="leave-page"><div className="leave-body">
        <h3>جریمه غیبت بدون مرخصی</h3>
        <p id={id+'hint'}>بررسی خودکار پس از ساعت ۱۸:۱۰ تهران انجام می‌شود. ثبت مرخصی در انتظار یا تأییدشده مانع جریمه غیبت است. خالی بودن تاریخ شروع، این قانون را غیرفعال می‌کند.</p>
        {error&&<p role="alert">{error} {!policy&&<button type="button" onClick={reload}>تلاش دوباره</button>}</p>}{notice&&<p role="status">{notice}</p>}
        {!policy&&!error&&<p role="status">در حال دریافت تنظیمات…</p>}
        <form onSubmit={save} className="leave-form"><fieldset className="as-absence-fields" disabled={!canWrite||!policy||busy}>
            <label>مبلغ جریمه (تومان)<input type="number" min={0} max={2147483647} required value={amount} disabled={!canWrite||busy} onChange={e=>setAmount(e.target.value)}/></label>
            <SolarDateField id={id} label="تاریخ شروع قانون غیبت" value={day} onChange={setDay} invalid={!!error} description={id+'hint'}/>
            {canWrite&&<button className="leave-primary" disabled={!policy||busy}>ذخیره قانون غیبت</button>}
        </fieldset></form>
    </div></section>;
}


export function LeaveApprovalSettings({canWrite}:{canWrite:boolean}){
    const id=React.useId();
    const [scriptHourly,setScriptHourly]=React.useState(true);
    const [enabled,setEnabled]=React.useState(false);
    const [limit,setLimit]=React.useState('3');
    const [options,setOptions]=React.useState<any>({team_limits:{}});
    const [teams,setTeams]=React.useState<{id:number;name:string}[]>([]);
    const [loaded,setLoaded]=React.useState(false);
    const [busy,setBusy]=React.useState(false);
    const [error,setError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    const [version,reload]=React.useReducer(n=>n+1,0);
    React.useEffect(()=>{
        let alive=true;
        setLoaded(false);setError('');
        api('/api/admin/attendance/leave/rules/').then(d=>setTeams(d.teams||[])).catch(()=>{});
        api('/api/admin/attendance/policy/').then(data=>{
            if(alive){setOptions({...data.leave_options,team_limits:data.leave_options?.team_limits||{},sos_limit:data.leave_sos_monthly_limit});setScriptHourly(data.active_script_hourly_leave);setEnabled(data.leave_auto_approve);setLimit(String(data.leave_auto_daily_limit));setLoaded(true)}
        }).catch(e=>{if(alive)setError(e.message)});
        return ()=>{alive=false};
    },[version]);
    async function save(event:React.FormEvent){
        event.preventDefault();if(busy)return;setBusy(true);setError('');setNotice('');
        try{
            const next=await api('/api/admin/attendance/policy/','PUT',{
                leave_options:Object.fromEntries(Object.entries(options).filter(([k])=>k!=='sos_limit')),leave_sos_monthly_limit:options.sos_limit??2,leave_auto_approve:enabled,leave_auto_daily_limit:Number(limit),active_script_hourly_leave:scriptHourly,
            });
            setScriptHourly(next.active_script_hourly_leave);setEnabled(next.leave_auto_approve);setLimit(String(next.leave_auto_daily_limit));
            setNotice('تنظیمات ذخیره شد؛ این قانون برای درخواست‌های جدید اعمال می‌شود.');
        }catch(e){setError((e as Error).message)}finally{setBusy(false)}
    }
    return <section className="leave-page leave-approval" aria-labelledby={id}>
        <header className="leave-approval-header"><span className="leave-approval-icon" aria-hidden="true">✓</span><div><p>مدیریت هوشمند مرخصی</p><h3 id={id}>تأیید خودکار درخواست‌ها</h3></div><span className="leave-approval-tag">قابل تنظیم</span></header>
        <div className="leave-body">
            {error&&<p role="alert" className="leave-alert">{error} {!loaded&&<button type="button" onClick={reload}>تلاش دوباره</button>}</p>}
            {notice&&<p role="status" className="leave-notice">{notice}</p>}
            {!loaded&&!error&&<p role="status">در حال دریافت تنظیمات…</p>}
            <form onSubmit={save} className="leave-approval-form">
                <label className="leave-approval-toggle"><input type="checkbox" checked={scriptHourly} disabled={!loaded||!canWrite||busy} onChange={e=>setScriptHourly(e.target.checked)}/><span><strong>مرخصی ساعتی برای افراد دارای اسکریپت فعال</strong><small>کمتر از ۸ ساعت، با تأیید مدیر؛ مرخصی یک روز کامل مجاز نیست.</small></span></label>
                <label className="leave-approval-toggle"><input type="checkbox" checked={enabled} disabled={!loaded||!canWrite||busy} onChange={e=>{setEnabled(e.target.checked);setNotice('')}} aria-describedby={id+'hint'}/><span><strong>فعال‌سازی تأیید خودکار</strong><small>تأیید فوری درخواست‌های واجد شرایط، تا سقف ظرفیت روزانه</small></span><span className={'leave-approval-state '+(enabled?'is-on':'')}>{enabled?'فعال':'غیرفعال'}</span></label>
                <div className="leave-approval-capacity"><div><h4>ظرفیت تأیید خودکار در هر روز</h4><p id={id+'hint'}>فقط افرادی که در این تاریخ به‌صورت خودکار تأیید شده‌اند در ظرفیت شمارش می‌شوند. مدیر می‌تواند درخواست‌های در انتظار را پس از تکمیل ظرفیت هم بررسی و تأیید کند.</p></div><label>حداکثر تعداد افراد<input type="number" min={1} max={1000} step={1} required value={limit} disabled={!loaded||!canWrite||busy} onChange={e=>{setLimit(e.target.value);setNotice('')}}/><small>نفر در هر تاریخ · پیش‌فرض ۳ نفر</small></label></div>
                <fieldset className="leave-approval-capacity"><legend>سهمیه و هزینه‌های اضطراری · ریال</legend><div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(210px,1fr))',gap:20,width:'100%'}}>{([['monthly_minutes','سهمیه ماهانه (دقیقه)',1200],['sos_first_fee_rials','SOS اول پس از اتمام سهمیه (ریال)',10000000],['sos_repeat_fee_rials','SOS دوم و بعد · معادل حقوق یک روز (ریال)',5541850]] as const).map(([key,title,fallback])=><label key={key}>{title}<input type="text" inputMode="numeric" disabled={!canWrite||busy} value={Number(options[key]??fallback).toLocaleString('en-US')} onChange={e=>{const v=e.target.value.replace(/,/g,'');if(/^\d*$/.test(v))setOptions({...options,[key]:Number(v)})}}/></label>)}<label>حداکثر SOS ماهانه<input type="number" min="0" max="100" value={options.sos_limit??2} onChange={e=>setOptions({...options,sos_limit:Number(e.target.value)})}/></label></div></fieldset>
                <fieldset className="leave-approval-capacity"><legend>ظرفیت روزانه هر تیم</legend><div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(180px,1fr))',gap:16,width:'100%'}}>{teams.map(t=><label key={t.id}>{t.name}<input type="number" min="0" max="1000" placeholder="بدون سقف" value={options.team_limits?.[t.id]??''} onChange={e=>{const limits={...options.team_limits};if(e.target.value==='')delete limits[t.id];else limits[t.id]=Number(e.target.value);setOptions({...options,team_limits:limits})}}/></label>)}</div><p>همه تأییدهای عادی شمرده می‌شوند. عضو چند تیم باید ظرفیت تمام تیم‌های خود را رعایت کند. سقف عمومی بالا فقط تأیید خودکار را کنترل می‌کند.</p></fieldset>
                <label className="leave-approval-toggle"><input type="checkbox" checked={options.sos_exempt_capacity??true} onChange={e=>setOptions({...options,sos_exempt_capacity:e.target.checked})}/> SOS خارج از ظرفیت روزانه تیم</label>
                <label className="leave-approval-toggle"><input type="checkbox" checked={options.sos_exceed_allowance??true} onChange={e=>setOptions({...options,sos_exceed_allowance:e.target.checked})}/> اجازه SOS پس از تکمیل سهمیه</label>
                <label>شرایط و توضیحات قابل نمایش به کارکنان<textarea rows={3} maxLength={4000} value={options.terms||''} onChange={e=>setOptions({...options,terms:e.target.value})}/></label>
                <div className="leave-approval-rules"><div><span aria-hidden="true">◷</span><p><strong>سهمیه ماهانه محفوظ است</strong><small>سهمیه تنظیم‌شده و تداخل بازه‌ها بررسی می‌شوند.</small></p></div><div><span aria-hidden="true">✉</span><p><strong>پیامک نتیجه درخواست</strong><small>پس از تأیید خودکار، تأیید مدیر یا رد درخواست ارسال می‌شود.</small></p></div></div>
                <footer><p>تغییر تنظیمات، نتیجه درخواست‌های قبلی را تغییر نمی‌دهد.</p>{canWrite?<button className="leave-primary" disabled={!loaded||busy}>{busy?'در حال ذخیره…':'ذخیره تنظیمات مرخصی'}</button>:<span>دسترسی فقط برای مشاهده</span>}</footer>
            </form>
        </div>
    </section>;
}
