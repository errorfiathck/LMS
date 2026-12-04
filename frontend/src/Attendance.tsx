import {normalLinkClick,attendanceLink,attendanceView} from './sectionLinks';
import {DateHoursSettings} from './DateHoursSettings';
import {AttendanceOverview} from './AttendanceOverview';
import {PersonalAttendanceSettings} from './PersonalAttendanceSettings';
import {DepartureSettings} from './DepartureSettings';
import {CheckoutSettings} from './CheckoutSettings';
import {LeaveRules} from './LeaveRules';
import {AttendanceHolidays} from './AttendanceHolidays';
import {AttendanceRecovery} from './AttendanceRecovery';
import {AttendanceSuspensions} from './AttendanceSuspensions';
import {LeaveAccessSettings} from './LeaveAccessSettings';
import {LeavePage,AbsenceSettings,LeaveApprovalSettings} from './Leave';
import {createPortal} from 'react-dom';
import React from 'react';
import {SolarDateField,solarToday} from './SolarDateField';
import {newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './attendance.css';
import './attendance-settings.css';
type Scan = {id:number; time:string; kind:string; serial:string; timestamp_source:'server'|'legacy'};
type Row = {id:number; day:string; name:string; user_id:number|null; entry:string; exit:string|null; minutes:number; late_minutes:number|null; penalty_tomans:number; penalty_exempt?:boolean; status:string; events:Scan[]};
type Report = {results:Row[]; count:number; teams:{id:number;name:string}[]; summary:{days:number;open:number;minutes:number;penalty_tomans:number}};
const labels:Record<string,string> = {open:'خروج ثبت نشده',closed:'تکمیل شده',unmapped:'نیازمند اتصال'};
const scanLabels:Record<string,string> = {exit_not_allowed:'خروج ثبت نشد · پیش از ۱۸:۰۰ و بدون مرخصی تأییدشده',entry:'ورود',exit:'خروج',too_early:'خروج زودهنگام · کمتر از ۱۰ دقیقه',duplicate:'اسکن هم‌زمان',after_hours:'ورود ثبت نشد · پس از ساعت ۱۸:۰۰'};
const fa = new Intl.NumberFormat('fa-IR');
const stamp = (s:string|null) => s ? new Date(s).toLocaleTimeString('fa-IR',{timeZone:'Asia/Tehran',hour:'2-digit',minute:'2-digit'}) : '—';
const receiptFormat = new Intl.DateTimeFormat('fa-IR', {
    timeZone: 'Asia/Tehran', dateStyle: 'medium', timeStyle: 'medium',
});
const duration = (minutes:number) => `${fa.format(Math.floor(minutes/60))} ساعت و ${fa.format(minutes%60)} دقیقه`;

function gregorian(raw:string) {
    const valid = normalizeRegistrationDate(raw);
    if (!valid) throw Error('تاریخ شروع و پایان را وارد کنید.');
    const [y,m,d] = valid.split('/').map(Number);
    return new Date(newYear(y)+((m<=6?(m-1)*31:186+(m-7)*30)+d-1)*86400000).toISOString().slice(0,10);
}

function solarDate(date:Date) {
    const parts = new Intl.DateTimeFormat('en-US-u-ca-persian',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(date);
    return ['year','month','day'].map(key=>parts.find(part=>part.type===key)?.value).join('/');
}

const root = '/api/admin/attendance/';
const csrfToken = () => document.cookie.split('; ').find(value=>value.startsWith('csrftoken='))?.slice(10) || '';

type AttendanceProps = {userId?:number; administrative?:boolean; canWrite?:boolean; personnelPicker?:React.ReactNode};

export function Attendance(props:AttendanceProps) {
    const [view,setView] = React.useState<'overview'|'roster'|'logs'|'settings'|'leave'>(attendanceView);
    const [visitedLogs,setVisitedLogs]=React.useState(attendanceView()==='logs');
    React.useEffect(()=>{const update=()=>{const next=attendanceView();setView(next);if(next==='logs')setVisitedLogs(true)};window.addEventListener('hashchange',update);return()=>window.removeEventListener('hashchange',update)},[]);
    if(!props.administrative)return <AttendanceLog {...props}/>;
    return <>
        <nav className="clock-roster-tabs workspace-segments" aria-label="نماهای حضور و غیاب">
            {([['overview','نمای کلی'],['roster','وضعیت روزانه پرسنل'],['logs','گزارش تردد'],['settings','تنظیمات'],['leave','درخواست‌های مرخصی']] as const).map(([key,label])=><a key={key} href={attendanceLink(key)} aria-current={view===key?'page':undefined} aria-pressed={view===key} onClick={e=>{if(normalLinkClick(e)){e.preventDefault();location.hash=attendanceLink(key);setView(key);if(key==='logs')setVisitedLogs(true)}}}>{label}</a>)}
        </nav>
        {view==='overview'&&<AttendanceOverview onNavigate={next=>{if(next==='logs')setVisitedLogs(true);setView(next)}}/>}
        {view==='roster'&&<AttendanceRoster/>}
        {visitedLogs&&<div hidden={view!=='logs'}><AttendanceLog administrative canWrite={props.canWrite} active={view==='logs'}/></div>}
        {view==='settings'&&<AttendanceSettings {...props}/>}
        {view==='leave'&&<LeavePage admin canWrite={props.canWrite}/>}
    </>;
}

const settingsAreas = [
    {key:'hours',title:'ساعت کاری و تأخیر',description:'ساعت شروع، مبالغ جریمه و افراد معاف',icon:'clock'},
    {key:'leave',title:'قوانین مرخصی',description:'تأیید خودکار، محدودیت افراد و پیامک مدیران',icon:'calendar'},
    {key:'holidays',title:'تقویم و تعطیلی‌ها',description:'تعطیلی جمعه و روزهای مناسبتی',icon:'calendar'},
    {key:'absence',title:'غیبت و معافیت‌ها',description:'قانون غیبت، تاریخ اجرا و افراد معاف',icon:'shield'},
    {key:'devices',title:'اتصال دستگاه',description:'انتخاب پرسنل و اتصال کدهای تردد',icon:'device'},
] as const;
type SettingsArea = typeof settingsAreas[number]['key'];
function SettingsIcon({kind}:{kind:string}) {
    return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {kind==='clock'?<><circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/></>:kind==='calendar'?<><rect x="4" y="5" width="16" height="16" rx="3"/><path d="M8 3v4m8-4v4M4 10h16m-11 5 2 2 4-4"/></>:kind==='shield'?<><path d="m12 3 8 3v6c0 5-8 9-8 9S4 17 4 12V6l8-3Z"/><path d="m8 12 3 3 5-6"/></>:<><rect x="6" y="3" width="12" height="18" rx="3"/><path d="M10 7h4m-4 5h4m-2 5h.01"/></>}
    </svg>;
}
function AttendanceSettings({canWrite=false,personnelPicker,userId}:AttendanceProps) {
    const id=React.useId();
    const [area,setArea]=React.useState<SettingsArea>(()=>settingsAreas.find(a=>a.key===new URLSearchParams(location.hash.split('?')[1]||'').get('area'))?.key||'hours');
    const [visited,setVisited]=React.useState<SettingsArea[]>(settingsAreas.map(a=>a.key));
    const current=settingsAreas.find(item=>item.key===area)!;
    return <section className="clock-page clock-workspace attendance-settings" dir="rtl" aria-labelledby={id}>
        <header className="as-hero workspace-hero workspace-hero-attached">
            <span className="as-hero-icon"><SettingsIcon kind="shield"/></span>
            <div><p>مدیریت قوانین و دسترسی‌ها</p><h2 id={id}>تنظیمات حضور و غیاب</h2><span>تنظیمات را بر اساس موضوع مرور و مدیریت کنید.</span></div>
            <span className="as-access">{canWrite?'دسترسی مدیریت':'فقط مشاهده'}</span>
        </header>
        <div className="as-layout">
            <nav className="as-nav" aria-label="دسته‌بندی تنظیمات حضور و غیاب">
                {settingsAreas.filter(item=>item.key!=='devices'||personnelPicker).map(item=><a key={item.key} href={attendanceLink('settings',item.key)} aria-pressed={area===item.key} aria-controls={id+'-'+item.key} onClick={e=>{if(!normalLinkClick(e))return;e.preventDefault();history.replaceState(null,'',attendanceLink('settings',item.key));setArea(item.key);setVisited(old=>old.includes(item.key)?old:[...old,item.key])}}>
                    <span className="as-nav-icon"><SettingsIcon kind={item.icon}/></span><span><b>{item.title}</b><small>{item.description}</small></span><span className="as-chevron" aria-hidden="true">‹</span>
                </a>)}
                <p className="as-nav-note">هر بخش دکمه ذخیره مستقل دارد. جابه‌جایی بین بخش‌ها، تغییرات واردشده را حفظ می‌کند.</p>
            </nav>
            <div className="as-content">
                <header className="as-section-heading"><div><h3>{current.title}</h3><p>{current.description}</p></div><span className="as-section-number">{fa.format(settingsAreas.findIndex(item=>item.key===area)+1)} / {fa.format(settingsAreas.length)}</span></header>
                <div id={id+'-hours'} hidden={area!=='hours'} className="as-panel"><AttendancePolicyForm canWrite={canWrite}/></div>
                {visited.includes('leave')&&<div id={id+'-leave'} hidden={area!=='leave'} className="as-panel"><LeaveRules canWrite={canWrite}/><LeaveApprovalSettings canWrite={canWrite}/><AttendanceSuspensions canWrite={canWrite}/><LeaveAccessSettings canWrite={canWrite}/></div>}
                {visited.includes('holidays')&&<div id={id+'-holidays'} hidden={area!=='holidays'} className="as-panel"><AttendanceHolidays canWrite={canWrite}/></div>}
                {visited.includes('absence')&&<div id={id+'-absence'} hidden={area!=='absence'} className="as-panel"><DepartureSettings canWrite={canWrite}/><CheckoutSettings canWrite={canWrite}/><TardinessExemptions canWrite={canWrite} checkout/><AbsenceSettings canWrite={canWrite}/><TardinessExemptions canWrite={canWrite} absence/></div>}
                {personnelPicker&&visited.includes('devices')&&<div id={id+'-devices'} hidden={area!=='devices'} className="as-panel"><section className="clock-settings-card" aria-label="اتصال دستگاه">
                    <h4>اتصال دستگاه به پرونده پرسنلی</h4><p className="clock-note">فرد را انتخاب کنید؛ سپس کد دستگاه و اتصال‌های موجود او را بررسی کنید.</p>
                    {personnelPicker}{userId&&<ClockMappings key={userId} userId={userId}/>}
                </section></div>}
            </div>
        </div>
    </section>;
}

const emptyLogFilters = {status:'',search:'',team:'',serial:'',active:'',penalty:''};
function AttendanceLog({userId,administrative=false,active=true,canWrite=false}:AttendanceProps & {active?:boolean}) {
    const today = solarToday();
    const id = React.useId();
    const [start,setStart] = React.useState(today.slice(0,8)+'01');
    const [end,setEnd] = React.useState(today);
    const [range,setRange] = React.useState(()=>({start:gregorian(start),end:gregorian(end)}));
    const [filters,setFilters] = React.useState(emptyLogFilters);
    const [applied,setApplied] = React.useState(filters);
    const [pagination,setPagination] = React.useState({userId,page:1});
    const page = pagination.userId===userId ? pagination.page : 1;
    const setPage = (page:number) => setPagination({userId,page});
    const [tick,refresh] = React.useReducer(value=>value+1,0);
    const [loaded,setLoaded] = React.useState<{params:string;report:Report}|null>(null);
    const [teams,setTeams] = React.useState<Report['teams']>([]);
    const [devices,setDevices] = React.useState<Links['devices']>([]);
    const [deviceError,setDeviceError] = React.useState('');
    const [error,setError] = React.useState('');
    const [dateError,setDateError] = React.useState('');
    const [loading,setLoading] = React.useState(false);
    const [updated,setUpdated] = React.useState<{params:string;time:Date}|null>(null);
    const params = new URLSearchParams({...range,...applied,page:String(page),...(userId?{user_id:String(userId)}:{})}).toString();

    const data = loaded?.params===params ? loaded.report : null;

    React.useEffect(()=>{
        if(!active)return;
        const controller = new AbortController();
        setLoading(true);
        setError('');
        const deadline=window.setTimeout(()=>{
            controller.abort();
            setLoading(false);
            setError('دریافت گزارش بیش از حد طول کشید.');
        },12000);
        fetch(root+'?'+params,{credentials:'include',signal:controller.signal}).then(async response=>{
            if (!response.ok) throw Error('دریافت ترددها ناموفق بود.');
            return response.json() as Promise<Report>;
        }).then(result=>{
            if (controller.signal.aborted) return;
            const finalPage=Math.max(1,Math.ceil(result.count/50));
            if(page>finalPage){setPagination({userId,page:finalPage});return}
            setLoaded({params,report:result});
            setTeams(result.teams);
            setUpdated({params,time:new Date()});
        }).catch(error=>{if (!controller.signal.aborted) setError(error.message)})
            .finally(()=>{window.clearTimeout(deadline);if (!controller.signal.aborted) setLoading(false)});
        return ()=>{window.clearTimeout(deadline);controller.abort()};
    },[active,params,tick,page,userId]);

    React.useEffect(()=>{
        if (!administrative||!active) return;
        const controller = new AbortController();
        fetch(root+'mappings/',{credentials:'include',signal:controller.signal}).then(async response=>{
            if (!response.ok) throw Error('فهرست دستگاه‌ها دریافت نشد.');
            return response.json() as Promise<Links>;
        }).then(result=>{
            if (controller.signal.aborted) return;
            setDevices(result.devices);
            setDeviceError('');
        }).catch(error=>{if (!controller.signal.aborted) setDeviceError(error.message)});
        return ()=>controller.abort();
    },[active,administrative,tick]);

    React.useEffect(()=>{
        if(!active)return;
        const update = ()=>{if (document.visibilityState==='visible') refresh()};
        const timer = window.setInterval(update,30000);
        window.addEventListener('focus',update);
        return ()=>{clearInterval(timer);window.removeEventListener('focus',update)};
    },[active]);

    function apply(from=start,to=end,nextFilters=filters) {
        try {
            const next = {start:gregorian(from),end:gregorian(to)};
            const days = (Date.parse(next.end)-Date.parse(next.start))/86400000;
            if (days<0 || days>92) throw Error('بازه را به ترتیب و حداکثر ۹۳ روز انتخاب کنید.');
            setDateError('');
            setPage(1);
            setRange(next);
            setApplied(nextFilters);
            refresh();
        } catch (error) {setDateError((error as Error).message)}
    }

    function preset(days:number) {
        const finish = solarToday();
        const begin = days===0 ? finish : days===-1 ? finish.slice(0,8)+'01' : solarDate(new Date(Date.now()-(days-1)*86400000));
        setStart(begin);
        setEnd(finish);
        apply(begin,finish);
    }

    const select = (name:keyof typeof filters,label:string,options:[string,string][]) => <label>{label}
        <select value={filters[name]} onChange={event=>setFilters({...filters,[name]:event.target.value})}>
            <option value="">همه</option>
            {options.map(([value,title])=><option key={value} value={value}>{title}</option>)}
        </select>
    </label>;

    const latestReceipt = devices.reduce<string|null>((latest, device) =>
        !latest || Date.parse(device.last_received) > Date.parse(latest) ? device.last_received : latest, null);
    const stats = [
        ['روز حضور',data && fa.format(data.summary.days)],
        ['حضور ثبت‌شده',data && duration(data.summary.minutes)],
        ['خروج ثبت‌نشده',data && fa.format(data.summary.open)],
        ['جریمه محاسبه‌شده (تومان)',data && fa.format(data.summary.penalty_tomans)],
    ];

    return <section className={'clock-page'+(administrative?' clock-workspace':'')} dir="rtl" aria-labelledby={id+'title'}>
        <header className={administrative?'clock-roster-hero workspace-hero workspace-hero-attached':'clock-heading'}>
            <div>{administrative&&<p>مدیریت حضور و غیاب</p>}
                <h3 id={id+'title'}>{administrative?'گزارش تردد':'ورود و خروج'}</h3>
                <span>زمان تهران · خروج از ۱۸:۰۰ یا در بازه مرخصی تأییدشده؛ حداقل ۱۰ دقیقه پس از ورود.</span>
            </div>
            <button type="button" className="clock-primary" onClick={refresh} disabled={loading}>به‌روزرسانی اکنون</button>
        </header>
        <div className={administrative?'clock-workspace-body':undefined}>
        {administrative && <p className="clock-device-receipt">
            <strong>آخرین اسکن دریافتی</strong>{' '}
            {deviceError ? 'دریافت زمان ناموفق بود' : latestReceipt
                ? <time dateTime={latestReceipt}>{receiptFormat.format(new Date(latestReceipt))}</time>
                : 'زمانی در دسترس نیست'}
        </p>}
        {administrative&&<AttendanceRecovery canWrite={canWrite} active={active} onRecovered={refresh}/>}
        {userId && <ClockMappings key={userId} userId={userId} onSaved={refresh}/>}
        <div className="clock-stats" aria-label="خلاصه بازه انتخاب‌شده">{stats.map(([title,value])=><div key={title}><span>{title}</span><strong>{value??'—'}</strong></div>)}</div>
        <section className={administrative?'clock-report-filters':undefined} aria-label="فیلترهای گزارش">
        {administrative&&<h4>فیلترهای گزارش</h4>}
        <div className="clock-presets" aria-label="بازه‌های سریع">
            {([[0,'امروز'],[7,'۷ روز اخیر'],[30,'۳۰ روز اخیر'],[-1,'این ماه شمسی']] as const).map(([days,label])=><button type="button" key={days} onClick={()=>preset(days)}>{label}</button>)}
        </div>
        <form className="clock-filters" onSubmit={event=>{event.preventDefault();apply()}}>
            <SolarDateField id={id+'start'} label="از تاریخ" value={start} onChange={setStart} invalid={!!dateError} description={id+'hint'}/>
            <SolarDateField id={id+'end'} label="تا تاریخ" value={end} onChange={setEnd} invalid={!!dateError} description={id+'hint'}/>
            {administrative && <>
                <label>نام، نام کاربری یا کد دستگاه<input type="search" maxLength={100} value={filters.search} onChange={event=>setFilters({...filters,search:event.target.value})}/></label>
                {select('team','تیم فعلی',teams.map(team=>[String(team.id),team.name]))}
                {select('active','وضعیت همکاری',[['1','فعال'],['0','غیرفعال']])}
                {select('serial','دستگاه',devices.map(device=>[device.serial_number,device.serial_number]))}
            </>}
            {select('status','وضعیت تردد',Object.entries(labels).filter(([value])=>administrative||value!=='unmapped'))}
            {select('penalty','جریمه',[['1','دارای جریمه'],['0','بدون جریمه']])}
            <div className="clock-report-actions">
                <button className="clock-primary">اعمال فیلترها</button>
                <button type="button" onClick={()=>{
                    const finish=solarToday();
                    const begin=finish.slice(0,8)+'01';
                    setStart(begin);setEnd(finish);setFilters(emptyLogFilters);
                    apply(begin,finish,emptyLogFilters);
                }}>بازنشانی</button>
            </div>
        </form>
        <p id={id+'hint'} className="clock-note">تاریخ‌ها شمسی هستند. مدت حضور، مجموع بازه‌های کامل ورود و خروج است.</p>
        {dateError && <p role="alert">{dateError}</p>}
        </section>
        {(error||deviceError) && <div role="alert">{error||deviceError} <button type="button" onClick={refresh}>تلاش دوباره</button></div>}
        <div className="clock-results-head">
            <div><h4>ترددهای ثبت‌شده {data&&<span className="clock-badge">{fa.format(data.count)} ردیف</span>}</h4>
                <div className="clock-sync" role="status">{loading?'در حال به‌روزرسانی…':updated?.params===params?'آخرین به‌روزرسانی گزارش '+stamp(updated.time.toISOString()):error?'گزارش در دسترس نیست.':'در انتظار دریافت اطلاعات'}</div></div>
            <a href={root+'?'+params+'&export=csv'}>خروجی CSV</a>
        </div>
        <div className="clock-table" aria-busy={loading}>
            <table>
                <thead><tr>{[...(administrative?['پرسنل']:[]),'تاریخ','اولین ورود','آخرین خروج','مدت حضور','تأخیر (دقیقه)','جریمه محاسبه‌شده (تومان)','وضعیت','جزئیات'].map(title=><th key={title} scope="col">{title}</th>)}</tr></thead>
                <tbody>{data?.results.map(row=><tr key={row.id}>
                    {administrative && <td>{row.name}</td>}
                    <td>{new Date(row.day+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran'})}</td>
                    <td className="clock-time">{stamp(row.entry)}</td>
                    <td className="clock-time">{stamp(row.exit)}</td>
                    <td>{duration(row.minutes)}</td>
                    <td>{row.late_minutes===null?'—':fa.format(row.late_minutes)}</td>
                    <td>{row.penalty_exempt?<span className="clock-badge open">معاف از جریمه</span>:row.user_id?fa.format(row.penalty_tomans):'—'}</td>
                    <td><span className={'clock-badge '+row.status}>{labels[row.status]}</span></td>
                    <td><details><summary>{fa.format(row.events.length)} اسکن</summary>
                        <ol className="clock-timeline">{row.events.map(scan=><li key={scan.id}><b>{scanLabels[scan.kind]}</b><time dateTime={scan.time}>{stamp(scan.time)}</time><small>{scan.timestamp_source==='legacy'?'زمان دستگاه (سابقه قبلی)':'زمان سرور'} · <bdi>{scan.serial}</bdi></small></li>)}</ol>
                    </details></td>
                </tr>)}</tbody>
            </table>
            {!loading && data?.count===0 && <div className="clock-empty"><strong>ترددی با این فیلترها یافت نشد.</strong></div>}
        </div>
        {data && data.count>0 && <footer className="clock-footer"><span>{fa.format(data.count)} ردیف · صفحه {fa.format(page)}</span><div>
            <button disabled={page===1||loading} onClick={()=>setPage(page-1)}>قبلی</button>
            <button disabled={page*50>=data.count||loading} onClick={()=>setPage(page+1)}>بعدی</button>
        </div></footer>}
        </div>
    </section>;
}

const policyFields = [
    ['start_time','شروع رسمی'],
    ['late_threshold_minutes','آستانه جریمه (دقیقه)'],
    ['extra_penalty_tomans','جریمه هر دقیقه تأخیر (تومان)'],
    ['leave_return_penalty_tomans','جریمه هر دقیقه تأخیر بازگشت از مرخصی (تومان)'],
] as const;
type Policy = Record<typeof policyFields[number][0],string|number>;

function AttendancePolicyForm({canWrite}:{canWrite:boolean}) {
    const [policy,setPolicy] = React.useState<Policy|null>(null);
    const [error,setError] = React.useState('');
    const [message,setMessage] = React.useState('');
    const [saving,setSaving] = React.useState(false);
    const [revision,reload]=React.useReducer(n=>n+1,0);
    React.useEffect(()=>{
        setError('');
        const controller = new AbortController();
        fetch(root+'policy/',{credentials:'include',signal:controller.signal}).then(async response=>{
            if (!response.ok) throw Error('تنظیمات حضور دریافت نشد.');
            return response.json() as Promise<Policy>;
        }).then(result=>{if(!controller.signal.aborted)setPolicy(result)}).catch(error=>{if (!controller.signal.aborted) setError(error.message)});
        return ()=>controller.abort();
    },[revision]);

    async function save(event:React.FormEvent) {
        event.preventDefault();
        setSaving(true);
        setError('');
        setMessage('');
        try {
            const response = await fetch(root+'policy/',{method:'PUT',credentials:'include',headers:{'Content-Type':'application/json','X-CSRFToken':csrfToken()},body:JSON.stringify(Object.fromEntries(policyFields.map(([field])=>[field,policy?.[field]])))});
            if (!response.ok) throw Error('تنظیمات ذخیره نشد. مقادیر و سطح دسترسی را بررسی کنید.');
            setPolicy(await response.json());
            setMessage('تنظیمات ذخیره شد.');
        } catch (error) {setError((error as Error).message)}
        finally {setSaving(false)}
    }

    return <>
        <section className="clock-settings-card" aria-label="ساعت کاری و جریمه">
        <h4>ساعت کاری و جریمه تأخیر</h4>
        <p className="clock-note">محاسبه جریمه در گزارش بر اساس تنظیمات فعلی است. نرخ بازگشت از مرخصی برای جریمه‌های جدید اعمال می‌شود؛ مقدار صفر این جریمه را غیرفعال می‌کند.</p>
        {!canWrite&&<p className="clock-note">دسترسی شما به این تنظیمات فقط برای مشاهده است.</p>}
        {!policy&&!error&&<p role="status">در حال دریافت تنظیمات…</p>}
        {policy && <form onSubmit={save}>
            {policyFields.map(([field,label])=><label key={field}>{label}<input required
                type={field==='start_time'?'time':'number'} min={field==='start_time'?undefined:0}
                max={field==='late_threshold_minutes'?1439:field==='start_time'?undefined:2147483647}
                value={policy[field]} disabled={saving||!canWrite}
                onChange={event=>{setMessage('');setPolicy({...policy,[field]:event.target.value})}}/></label>)}
            {canWrite && <button className="clock-primary" disabled={saving}>{saving?'در حال ذخیره…':'ذخیره تنظیمات'}</button>}
        </form>}
        {error && <p role="alert">{error} {!policy&&<button type="button" onClick={reload}>تلاش دوباره</button>}</p>}
        {message && <p role="status" className="clock-success">{message}</p>}
        </section>
        <DateHoursSettings canWrite={canWrite}/><TardinessExemptions canWrite={canWrite}/>
    </>;
}

type ExemptPerson={id:number;name:string;phone:string;active:boolean};
const exemptionUrl=root+'policy/exemptions/';

function TardinessExemptions({canWrite,absence=false,checkout=false}:{canWrite:boolean;absence?:boolean;checkout?:boolean}){
    const endpoint=exemptionUrl+(checkout?'?kind=checkout':absence?'?kind=absence':'');
    const [selected,setSelected]=React.useState<ExemptPerson[]|null>(null);
    const [results,setResults]=React.useState<ExemptPerson[]>([]);
    const [query,setQuery]=React.useState('');
    const [searching,setSearching]=React.useState(false);
    const [busy,setBusy]=React.useState(false);
    const [version,refresh]=React.useReducer(n=>n+1,0);
    const [error,setError]=React.useState('');
    const [searchError,setSearchError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    React.useEffect(()=>{
        const controller=new AbortController();
        setError('');
        fetch(endpoint,{credentials:'include',signal:controller.signal})
            .then(async r=>{if(!r.ok)throw Error();const data=await r.json();if(!controller.signal.aborted)setSelected(data)})
            .catch(()=>{if(!controller.signal.aborted)setError('فهرست افراد معاف دریافت نشد.')});
        return ()=>controller.abort();
    },[version]);
    React.useEffect(()=>{
        setResults([]);setSearchError('');
        if(!canWrite||!query.trim()){setSearching(false);return}
        const controller=new AbortController();
        setSearching(true);
        const timer=setTimeout(async ()=>{
            try{
                const r=await fetch(endpoint+(absence||checkout?'&':'?')+new URLSearchParams({search:query.trim()}),{credentials:'include',signal:controller.signal});
                if(!r.ok)throw Error();
                setResults(await r.json());
            }catch{if(!controller.signal.aborted)setSearchError('جست‌وجوی پرسنل انجام نشد.')}
            finally{if(!controller.signal.aborted)setSearching(false)}
        },250);
        return ()=>{clearTimeout(timer);controller.abort()};
    },[canWrite,query,version]);

    async function change(person:ExemptPerson,add:boolean){
        setBusy(true);setError('');setNotice('');
        try{
            const r=await fetch(endpoint,{method:add?'PUT':'DELETE',credentials:'include',
                headers:{'Content-Type':'application/json','X-CSRFToken':csrfToken()},body:JSON.stringify({user_id:person.id})});
            if(!r.ok)throw Error();
            setSelected(items=>add?[...(items||[]),person]:(items||[]).filter(item=>item.id!==person.id));
            refresh();
            setNotice(add?'معافیت ثبت شد.':'معافیت برداشته شد.');
        }catch{setError('تغییر معافیت ذخیره نشد. دوباره تلاش کنید.')}
        finally{setBusy(false)}
    }
    return <section className="clock-exemptions">
        <h4>معافیت از جریمه {checkout?'عدم ثبت خروج':absence?'غیبت':'تأخیر'} {selected&&<span className="clock-badge">{fa.format(selected.length)} نفر</span>}</h4>
        <p className="clock-note">{checkout?'افراد این فهرست علاوه بر معافیت‌های عمومی، از جریمه عدم ثبت خروج معاف هستند.':absence?'افراد این فهرست از جریمه خودکار غیبت معاف هستند.':'تأخیر این افراد همچنان ثبت می‌شود. معافیت در محاسبه جریمه اعمال می‌شود.'}</p>
        {canWrite&&<label>جست‌وجوی پرسنل<input type="search" placeholder="نام یا شماره تماس" value={query} onChange={e=>{setResults([]);setQuery(e.target.value)}}/></label>}
        {canWrite&&query.trim()&&<div className="clock-exempt-results" aria-label="نتیجه جست‌وجوی پرسنل">
            {searching?<p role="status">در حال جست‌وجو…</p>:searchError?<p role="alert">{searchError} <button type="button" onClick={refresh}>تلاش دوباره</button></p>:results.length?<ul>{results.map(person=><li key={person.id}>
                <span><b>{person.name}</b><small><bdi>{person.phone}</bdi></small></span>
                <button type="button" disabled={busy||!selected} aria-label={`معاف کردن ${person.name}`} onClick={()=>void change(person,true)}>＋ معاف کردن</button>
            </li>)}</ul>:<p role="status">پرسنل واجد شرایطی یافت نشد.</p>}
        </div>}
        <h5>افراد معاف</h5>
        {selected===null?<p role="status">{error?'فهرست در دسترس نیست.':'در حال دریافت فهرست…'}</p>:selected.length?<ul>{selected.map(person=><li key={person.id}>
            <span><b>{person.name}</b><small><bdi>{person.phone}</bdi>{!person.active&&' · پایان همکاری'}</small></span>
            {canWrite&&<button type="button" disabled={busy} aria-label={`لغو معافیت ${person.name}`} onClick={()=>void change(person,false)}>لغو معافیت</button>}
        </li>)}</ul>:<p className="clock-note">هنوز فردی معاف نشده است.</p>}
        {error&&<p role="alert">{error} <button type="button" onClick={()=>{setError('');refresh()}}>بازخوانی فهرست</button></p>}
        {notice&&<p role="status" className="clock-success">{notice}</p>}
    </section>;
}

type Links={devices:{serial_number:string;last_received:string}[];declared_device_serial:string;mappings:{serial:string;enrollid:number;source:string}[]};
function ClockMappings({onSaved,userId}:{onSaved?:()=>void;userId:number}){
 const [links,K]=React.useState<Links|null>(null),[version,V]=React.useState(0),[serial,S]=React.useState(''),[code,C]=React.useState(''),[message,M]=React.useState(''),[error,X]=React.useState(''),[busy,B]=React.useState(false),[write,W]=React.useState(false);
 React.useEffect(()=>{const c=new AbortController();fetch('/api/admin/personnel/capabilities/',{credentials:'include',signal:c.signal}).then(r=>r.json()).then(d=>{if(!c.signal.aborted)W(d.grants?.attendance==='write')}).catch(()=>{});return()=>c.abort()},[]);
 React.useEffect(()=>{const c=new AbortController();fetch('/api/admin/attendance/mappings/?user_id='+userId,{credentials:'include',signal:c.signal}).then(async r=>{if(!r.ok)throw Error('وضعیت اتصال دستگاه دریافت نشد.');return r.json()}).then((d:Links)=>{if(!c.signal.aborted){K(d);if(d.devices.length===1)S(d.devices[0].serial_number)}}).catch(e=>{if(e.name!=='AbortError')X(e.message)});return()=>c.abort()},[userId,version]);
 async function save(e:React.FormEvent){e.preventDefault();B(true);M('');X('');try{const csrf=csrfToken();const r=await fetch('/api/admin/attendance/mappings/',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:JSON.stringify({source:'zamanpardaz',serial,enrollid:Number(code),user_id:userId})});if(!r.ok)throw Error('اتصال انجام نشد؛ ممکن است این کد قبلاً به فرد دیگری متصل شده باشد.');M('اتصال انجام شد. تمام ترددهای قبلی و بعدی این کد به‌صورت خودکار در همین پرونده نمایش داده می‌شوند.');V(v=>v+1);onSaved?.()}catch(e){X((e as Error).message)}finally{B(false)}}
 return <div className="clock-link"><div className="clock-link-status"><strong>{!links?'بررسی اتصال…':links.mappings.some(m=>links.devices.some(d=>d.serial_number===m.serial))?'ثبت خودکار فعال است':links.mappings.length?'اتصال ثبت شده؛ سریال دریافت‌شده را بررسی کنید':'یک بار کد دستگاه را متصل کنید'}</strong><span>شناسه اعلام‌شده دستگاه: <bdi>54C9E409</bdi></span></div>{links?.mappings.map(m=><p key={m.source+m.serial+m.enrollid}>کد <b>{fa.format(m.enrollid)}</b> · سریال پیام <bdi>{m.serial}</bdi> · متصل به صاحب این پرونده</p>)}{write&&<details><summary>{links?.mappings.length?'اتصال کد یا دستگاه دیگر':'راه‌اندازی ثبت خودکار'}</summary><p>کد فرد در دستگاه را یک بار وارد کنید. پس از اتصال، ثبت ورود و خروج نیازی به اقدام دستی ندارد.</p><form onSubmit={save}><label>سریال ارسال‌کننده<select required value={serial} onChange={e=>S(e.target.value)}><option value="">دستگاه را انتخاب کنید</option>{links?.devices.map(d=><option key={d.serial_number} value={d.serial_number}>{d.serial_number}</option>)}</select></label><label>کد فرد در دستگاه<input required type="number" step="1" min="0" max="9007199254740991" value={code} onChange={e=>C(e.target.value)}/></label><button className="clock-primary" disabled={busy||!links||!serial}> {busy?'در حال اتصال…':'اتصال به این پرونده'}</button></form><p className="clock-note">سریال پیام ممکن است با شناسه روی بدنه دستگاه متفاوت باشد؛ سریال دریافت‌شده از سرور استفاده می‌شود.</p></details>}{message&&<p role="status" className="clock-success">{message}</p>}{error&&<p role="alert">{error} <button onClick={()=>{X('');V(v=>v+1)}}>بررسی دوباره</button></p>}</div>
}

type RosterStatus = 'all'|'present'|'absent'|'late'|'leave'|'leave_pending'|'unmapped'|'suspended'|'exempt'|'holiday';
type RosterPerson = {
    id:number; name:string; status:Exclude<RosterStatus,'all'>; active:boolean; teams:string[]; codes:string[]; device_linked:boolean;
    attendance:Omit<Row,'events'>|null; events:Scan[]; leave:{id:string;start:string;end:string;status:'pending'|'approved';title:string;details:string;minutes:number;day_minutes:number}[];
    penalty_state:'recorded'|'exempt'|'none'; recorded_penalty:number|string|null;
};
type RosterReport = {
    results:RosterPerson[]; count:number; page_size:number; totals:Record<RosterStatus,number>;
    teams:Report['teams']; day:string; start_time:string; late_threshold_minutes:number; holiday_title:string|null;
};
const rosterKinds = {
    all:{label:'همه پرسنل', icon:'◈'},
    present:{label:'حاضر', icon:'✓'},
    absent:{label:'غایب بدون مرخصی', icon:'—'},
    exempt:{label:'معاف از جریمه',icon:'◇'},
    holiday:{label:'تعطیل',icon:'◷'},
    suspended:{label:'تعلیق · مرخصی بدون حقوق',icon:'Ⅱ'},
    late:{label:'با تأخیر', icon:'◷'},
    leave:{label:'مرخصی تأییدشده', icon:'◇'},
    leave_pending:{label:'مرخصی در انتظار تأیید', icon:'◷'},
    unmapped:{label:'بدون اتصال دستگاه', icon:'○'},
} as const;
const rosterDefaults = {team:'', active:'1', search:'', checkout:'all', penalty:'all', device_link:'all'};
const rosterDay = (day:string) => new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'full'}).format(new Date(day+'T12:00:00Z'));

function AttendanceRoster(){
    const id=React.useId();
    const [day,setDay]=React.useState(solarToday);
    const [dateError,setDateError]=React.useState('');
    const [filters,setFilters]=React.useState(rosterDefaults);
    const [applied,setApplied]=React.useState(()=>({...rosterDefaults,day:gregorian(solarToday())}));
    const [status,setStatus]=React.useState<RosterStatus>('all');
    const [page,setPage]=React.useState(1);
    const [tick,refresh]=React.useReducer(n=>n+1,0);
    const [loading,setLoading]=React.useState(true);
    const [error,setError]=React.useState('');
    const [teams,setTeams]=React.useState<RosterReport['teams']>([]);
    const [selected,setSelected]=React.useState<{person:RosterPerson;day:string}|null>(null);
    const searchParams=new URLSearchParams({...applied,status,page:String(page)});
    if(!applied.team)searchParams.delete('team');
    const params=searchParams.toString();
    const filterKey=new URLSearchParams(applied).toString();
    const [loaded,setLoaded]=React.useState<{params:string;filterKey:string;data:RosterReport}|null>(null);
    const data=loaded?.params===params?loaded.data:null;
    const filterSummary=loaded?.filterKey===filterKey?loaded.data:null;

    React.useEffect(()=>{
        const controller=new AbortController();
        setLoading(true);
        setError('');
        const timeout=window.setTimeout(()=>{setError('دریافت فهرست بیش از حد طول کشید.');setLoading(false);controller.abort()},15000);
        fetch(root+'roster/?'+params,{credentials:'include',signal:controller.signal}).then(async response=>{
            const result=await response.json().catch(()=>null);
            if(!response.ok||!result||!Array.isArray(result.results)||!Array.isArray(result.teams)){
                throw Error(result?.day?.[0]||'فهرست پرسنل دریافت نشد.');
            }
            if(!controller.signal.aborted){
                const lastPage=Math.max(1,Math.ceil(result.count/result.page_size));
                if(page>lastPage){setPage(lastPage);return}
                setLoaded({params,filterKey,data:result});
                setTeams(result.teams);
            }
        }).catch(e=>{if(!controller.signal.aborted)setError(e instanceof TypeError?'ارتباط با سرور برقرار نشد.':e.message)})
          .finally(()=>{window.clearTimeout(timeout);if(!controller.signal.aborted)setLoading(false)});
        return ()=>{window.clearTimeout(timeout);controller.abort()};
    },[params,filterKey,page,tick]);

    function apply(value=day,next=filters){
        try{
            const date=gregorian(value);
            if(date>gregorian(solarToday()))throw Error('یک روز گذشته یا امروز را انتخاب کنید.');
            setDateError('');
            setApplied({...next,day:date});
            setPage(1);
            refresh();
        }catch(e){setDateError((e as Error).message)}
    }

    const filter=(key:'team'|'active'|'checkout'|'penalty'|'device_link',label:string,options:[string,string][])=><label>{label}
        <select value={filters[key]} onChange={e=>setFilters({...filters,[key]:e.target.value})}>
            {options.map(([value,title])=><option key={value} value={value}>{title}</option>)}
        </select>
    </label>;
    return <section className="clock-page clock-roster" dir="rtl" aria-labelledby={id+'title'}>
        <header className="clock-roster-hero workspace-hero workspace-hero-attached">
            <div><p>مدیریت حضور و غیاب</p><h2 id={id+'title'}>وضعیت روزانه پرسنل</h2><span>{rosterDay(applied.day)}</span></div>
            {filterSummary&&<div className="clock-roster-policy"><span>شروع رسمی <b dir="ltr">{filterSummary.start_time}</b></span><span>آستانه تأخیر <b>{fa.format(filterSummary.late_threshold_minutes)} دقیقه</b></span></div>}
        </header>
        {filterSummary?.holiday_title!=null&&<p className="holiday-roster-note" role="status"><strong>{filterSummary.holiday_title||'تعطیلی سازمان'}</strong> · در این تاریخ غیبت و جریمه خودکار حضور محاسبه نمی‌شود.</p>}
        <form className="clock-filters clock-roster-filters" onSubmit={e=>{e.preventDefault();apply()}}>
            <SolarDateField id={id+'day'} label="روز گزارش" value={day} onChange={setDay} invalid={!!dateError} description={id+'note'}/>
            <label>جستجوی پرسنل<input type="search" value={filters.search} maxLength={100} placeholder="نام، نام کاربری یا کد دستگاه" onChange={e=>setFilters({...filters,search:e.target.value})}/></label>
            {filter('team','تیم در روز انتخابی',[['','همه تیم‌ها'],...teams.map((team):[string,string]=>[String(team.id),team.name])])}
            {filter('active','وضعیت فعلی همکاری',[['1','فعال'],['0','غیرفعال'],['all','همه']])}
            {filter('device_link','اتصال به دستگاه',[['all','همه'],['linked','متصل'],['unlinked','بدون اتصال']])}
            {filter('checkout','وضعیت خروج',[['all','همه'],['open','خروج ثبت نشده'],['closed','خروج ثبت شده']])}
            {filter('penalty','وضعیت جریمه',[['all','همه'],['recorded','جریمه ثبت‌شده'],['exempt','معاف از جریمه'],['none','بدون جریمه ثبت‌شده']])}
            <div className="clock-roster-actions">
                <button type="submit" className="clock-primary">اعمال فیلترها</button>
                <button type="button" onClick={()=>{const today=solarToday();setDay(today);setFilters(rosterDefaults);setStatus('all');apply(today,rosterDefaults)}}>بازنشانی</button>
            </div>
        </form>
        <p id={id+'note'} className="clock-note">حاضران شامل افراد دارای تأخیر هستند. «غایب بدون مرخصی» یعنی برای فرد متصل به دستگاه، ورود یا مرخصی ثبت‌شده‌ای در این روز وجود ندارد. فهرست مرخصی تأییدشده شامل تمام افراد دارای مرخصی در روز انتخابی است، حتی اگر ورود ثبت کرده باشند. فیلترهای بالا روی همه فهرست‌ها اعمال می‌شوند.</p>
        {dateError&&<p role="alert">{dateError}</p>}
        <div className="clock-roster-kinds" role="group" aria-label="فیلتر وضعیت حضور">
            {(Object.keys(rosterKinds) as RosterStatus[]).map(key=><button type="button" key={key}
                className={'clock-roster-kind '+key} aria-pressed={status===key}
                onClick={()=>{setStatus(key);setPage(1)}}>
                <span aria-hidden="true" className="clock-roster-icon">{rosterKinds[key].icon}</span>
                <span>{rosterKinds[key].label}</span><b>{filterSummary?fa.format(filterSummary.totals[key]):'—'}</b>
            </button>)}
        </div>
        {error&&<p role="alert">{error} <button type="button" onClick={refresh}>تلاش دوباره</button></p>}
        {loading&&<p role="status" className="clock-sync">در حال دریافت وضعیت پرسنل…</p>}
        {data&&<div className="clock-roster-list" aria-busy={loading}>
            <div className="clock-roster-list-head"><strong>{rosterKinds[status].label} · {fa.format(data.count)} نفر</strong><button type="button" onClick={refresh} disabled={loading}>به‌روزرسانی</button></div>
            {data.results.map(person=><button className="clock-roster-row" type="button" key={person.id} onClick={()=>setSelected({person,day:data.day})}>
                <span className="clock-roster-avatar" aria-hidden="true">{person.name.trim().slice(0,1)}</span>
                <span className="clock-roster-name"><strong>{person.name}</strong><small>{person.teams.join('، ')||'بدون تیم'}{!person.active&&' · غیرفعال'}</small>{person.leave.filter(item=>item.status===(status==='leave_pending'?'pending':'approved')).map(item=><small key={item.id}>{item.status==='approved'?'مرخصی تأییدشده':'در انتظار تأیید'} · {receiptFormat.format(new Date(item.start))} تا {receiptFormat.format(new Date(item.end))} · {duration(item.day_minutes)} در این روز{item.details&&' · '+item.details}</small>)}</span>
                <span className={'clock-roster-tag '+person.status}>{rosterKinds[person.status].label}</span>
                <span className="clock-roster-entry">{person.attendance?<><small>اولین ورود</small> <b>{stamp(person.attendance.entry)}</b></>:<span aria-hidden="true">—</span>}</span>
                <span aria-hidden="true" className="clock-roster-arrow">‹</span>
            </button>)}
            {!data.count&&<div className="clock-empty">فردی با این فیلترها یافت نشد.</div>}
            {data.count>data.page_size&&<footer className="clock-footer"><span>صفحه {fa.format(page)} از {fa.format(Math.ceil(data.count/data.page_size))}</span><div>
                <button type="button" disabled={page<=1||loading} onClick={()=>setPage(page-1)}>قبلی</button>
                <button type="button" disabled={page*data.page_size>=data.count||loading} onClick={()=>setPage(page+1)}>بعدی</button>
            </div></footer>}
        </div>}
        {selected&&<RosterDetails person={selected.person} day={selected.day} onClose={()=>setSelected(null)}/>}
    </section>;
}

function RosterDetails({person,day,onClose}:{person:RosterPerson;day:string;onClose:()=>void}){
    const ref=React.useRef<HTMLDialogElement>(null);
    const title=React.useId();
    React.useEffect(()=>{
        const dialog=ref.current!;
        const trigger=document.activeElement as HTMLElement|null;
        dialog.showModal();
        return ()=>{dialog.close();trigger?.focus()};
    },[]);
    const [settings,setSettings]=React.useState(false);
    const row=person.attendance;
    const metrics=[
        ['اولین ورود',stamp(row?.entry??null)],
        ['آخرین خروج',stamp(row?.exit??null)],
        ['حضور ثبت‌شده',row?duration(row.minutes):'—'],
        ['تأخیر',row?.late_minutes!=null?fa.format(row.late_minutes)+' دقیقه':'—'],
        ['جریمه ثبت‌شده',person.recorded_penalty!==null?fa.format(Number(person.recorded_penalty))+' تومان':person.penalty_state==='exempt'?'معاف از جریمه':'ثبت نشده'],
        ['اتصال به دستگاه',person.device_linked?'متصل':'بدون اتصال'],
        ['کد دستگاه',person.codes.join('، ')||'—'],
    ];
    return createPortal(<dialog ref={ref} className="clock-roster-dialog" dir="rtl" aria-labelledby={title} onClose={onClose}>
        <header><div><small>{rosterDay(day)}</small><h3 id={title}>{person.name}</h3><span>{person.teams.join('، ')||'بدون تیم'}</span></div>
            <button type="button" autoFocus aria-label="بستن جزئیات" onClick={()=>ref.current?.close()}>×</button>
        </header>
        <div className="clock-roster-detail"><button className="clock-primary" onClick={()=>setSettings(!settings)}>{settings?'بازگشت به جزئیات':'⚙ تنظیمات اختصاصی پرسنل'}</button>{settings&&<PersonalAttendanceSettings userId={person.id}/> }
            <span className={'clock-roster-tag '+person.status}>{rosterKinds[person.status].label}</span>
            <dl>{metrics.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
            {person.leave.length>0&&<section><h4>مرخصی ثبت‌شده</h4><ul>{person.leave.map(item=><li key={item.id}>{item.status==='pending'?'در انتظار تأیید':'تأییدشده'} · {receiptFormat.format(new Date(item.start))} تا {receiptFormat.format(new Date(item.end))} · {duration(item.day_minutes)} در روز انتخابی{item.title&&' · '+item.title}{item.details&&<p>{item.details}</p>}</li>)}</ul></section>}
            {!row&&<p>ورود معتبری برای این فرد در روز انتخابی ثبت نشده است.</p>}
            {person.events.length>0&&<section><h4>ترددهای ثبت‌شده</h4><ol className="clock-timeline">{person.events.map(scan=><li key={scan.id}>
                <b>{scanLabels[scan.kind]||scan.kind}</b><time dateTime={scan.time}>{receiptFormat.format(new Date(scan.time))}</time><small>دستگاه <bdi>{scan.serial}</bdi></small>
            </li>)}</ol></section>}
        </div>
    </dialog>,document.body);
}
