import React from 'react';
import {SolarDateField,solarToday} from './SolarDateField';
import {newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './attendanceHolidays.css';

type Holiday={id:number;day:string;title:string};
const fa=new Intl.NumberFormat('fa-IR');
const label=(day:string)=>new Date(day+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'full'});
function gregorian(value:string){
    const normalized=normalizeRegistrationDate(value);
    if(!normalized)throw Error('تاریخ شمسی را کامل و معتبر وارد کنید.');
    const [year,month,day]=normalized.split('/').map(Number);
    return new Date(newYear(year)+((month<=6?(month-1)*31:186+(month-7)*30)+day-1)*86400000).toISOString().slice(0,10);
}
async function api(method='GET',body?:unknown){
    const response=await fetch('/api/admin/attendance/holidays/',{
        method,credentials:'include',signal:AbortSignal.timeout(15000),
        headers:body?{'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(c=>c.startsWith('csrftoken='))?.slice(10)||''}:{},
        body:body?JSON.stringify(body):undefined,
    });
    if(response.status===204)return null;
    const data=await response.json();
    if(!response.ok)throw Error(data.detail||Object.values(data).flat().join('، ')||'عملیات انجام نشد.');
    return data;
}
export function AttendanceHolidays({canWrite}:{canWrite:boolean}){
    const id=React.useId();
    const [rows,setRows]=React.useState<Holiday[]>([]);
    const [day,setDay]=React.useState(solarToday);
    const [title,setTitle]=React.useState('');
    const [scope,setScope]=React.useState('upcoming');
    const [loading,setLoading]=React.useState(true);
    const [busy,setBusy]=React.useState(false);
    const [error,setError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    const [revision,reload]=React.useReducer(n=>n+1,0);
    const lock=React.useRef(false);
    React.useEffect(()=>{
        let alive=true;
        setLoading(true);
        api().then(data=>{if(alive){setRows(data.results);setError('')}})
            .catch(e=>{if(alive)setError(e.message)})
            .finally(()=>{if(alive)setLoading(false)});
        return ()=>{alive=false};
    },[revision]);
    async function save(event:React.FormEvent){
        event.preventDefault();
        if(lock.current)return;
        lock.current=true;setBusy(true);setError('');setNotice('');
        try{
            const result=await api('POST',{day:gregorian(day),title});
            setNotice('تعطیلی ثبت شد. غیبت و جریمه خودکار برای این روز محاسبه نمی‌شود.'+(result.corrected_fines?' '+fa.format(result.corrected_fines)+' جریمه قبلی لغو شد.':''));
            setTitle('');setScope('all');reload();
        }catch(e){setError((e as Error).message)}
        finally{lock.current=false;setBusy(false)}
    }
    async function remove(row:Holiday){
        if(lock.current)return;
        if(!window.confirm('تعطیلی '+label(row.day)+' حذف شود؟ قوانین روز کاری برای این تاریخ اعمال می‌شوند.'))return;
        lock.current=true;setBusy(true);setError('');setNotice('');
        try{await api('DELETE',{day:row.day});setNotice('تعطیلی حذف شد.');reload()}
        catch(e){setError((e as Error).message)}
        finally{lock.current=false;setBusy(false)}
    }
    const today=gregorian(solarToday());
    const visible=rows.filter(row=>scope==='all'||(scope==='past'?row.day<today:row.day>=today));
    return <section className="leave-page holiday-settings" dir="rtl" aria-labelledby={id}>
        <header className="leave-approval-header"><span className="leave-approval-icon" aria-hidden="true">◷</span><div><p>تقویم کاری سازمان</p><h3 id={id}>روزهای تعطیل</h3></div></header>
        <div className="leave-body">
            <div className="holiday-weekly"><span aria-hidden="true">✓</span><div><strong>جمعه‌ها تعطیل هستند</strong><p>غیبت و جریمه خودکار حضور در جمعه‌ها ثبت نمی‌شود.</p></div><b>هر هفته</b></div>
            {error&&<p className="leave-alert" role="alert">{error} <button type="button" disabled={busy} onClick={reload}>بارگذاری دوباره</button></p>}
            {notice&&<p className="leave-notice" role="status">{notice}</p>}
            {canWrite&&<form onSubmit={save} className="holiday-form">
                <h4>افزودن تعطیلی مناسبتی</h4>
                <fieldset disabled={busy||loading}>
                    <SolarDateField id={id+'date'} label="تاریخ تعطیلی (شمسی)" value={day} onChange={setDay} invalid={!!error} description={id+'hint'}/>
                    <label><span>مناسبت <small>اختیاری</small></span><input value={title} maxLength={120} onChange={e=>setTitle(e.target.value)} placeholder="مثلاً تعطیلی اعلام‌شده سازمان"/></label>
                    <button className="leave-primary">{busy?'در حال ذخیره…':'ثبت روز تعطیل'}</button>
                </fieldset>
                <p id={id+'hint'}>جمعه‌ها نیازی به ثبت ندارند. جریمه‌های خودکار قبلیِ تاریخ انتخابی، پس از ثبت تعطیلی لغو می‌شوند.</p>
            </form>}
            <div className="holiday-list-heading"><div><h4>تعطیلی‌های مناسبتی</h4><small>{fa.format(visible.length)} تاریخ</small></div><label>نمایش<select value={scope} onChange={e=>setScope(e.target.value)}><option value="upcoming">امروز و روزهای آینده</option><option value="past">روزهای گذشته</option><option value="all">همه تاریخ‌ها</option></select></label></div>
            {loading?<p role="status">در حال دریافت تقویم…</p>:!visible.length?<p className="leave-empty">تعطیلی مناسبتی در این بازه ثبت نشده است.</p>:<div className="holiday-list">{visible.map(row=><article key={row.id}><span className="holiday-date-icon" aria-hidden="true">◷</span><div><h4>{row.title||'تعطیلی سازمان'}</h4><p>{label(row.day)}</p></div>{canWrite&&<button disabled={busy} type="button" onClick={()=>void remove(row)}>حذف تعطیلی</button>}</article>)}</div>}
        </div>
    </section>;
}
