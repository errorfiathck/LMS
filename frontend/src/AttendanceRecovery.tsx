import React from 'react';
import {SolarDateField,solarToday} from './SolarDateField';
import {newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './attendance-recovery.css';

type Job={id:string;day:string;serial:string;state:string;scanned:number;restored:number;corrected:number;existing:number;unmapped:number;message:string;created_at:string;finished_at:string|null};
const labels:Record<string,string>={queued:'در صف بازیابی',fetching:'دریافت از دستگاه',applying:'ثبت و بررسی سوابق',succeeded:'بازیابی کامل شد',failed:'بازیابی انجام نشد'};
const running=(job?:Job)=>!!job&&['queued','fetching','applying'].includes(job.state);
const fa=new Intl.NumberFormat('fa-IR');
function gregorian(value:string){
 const valid=normalizeRegistrationDate(value);if(!valid)throw Error('تاریخ بازیابی را کامل و صحیح وارد کنید.');
 const [y,m,d]=valid.split('/').map(Number);
 return new Date(newYear(y)+((m<=6?(m-1)*31:186+(m-7)*30)+d-1)*86400000).toISOString().slice(0,10);
}
async function api(method='GET',body?:unknown){
 const response=await fetch('/api/admin/attendance/recovery/',{method,credentials:'include',signal:AbortSignal.timeout(12000),headers:body?{'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(x=>x.startsWith('csrftoken='))?.slice(10)||''}:{},body:body?JSON.stringify(body):undefined});
 const data=await response.json().catch(()=>null);
 if(!response.ok){if(response.status===409&&data?.job)return {conflict:data.job};throw Error(data?.detail||Object.values(data||{}).flat().join(' ')||'ارتباط با بخش بازیابی برقرار نشد.')}
 return data;
}
export function AttendanceRecovery({canWrite,active,onRecovered}:{canWrite:boolean;active:boolean;onRecovered:()=>void}){
 const id=React.useId();const [open,setOpen]=React.useState(false);
 const [day,setDay]=React.useState(solarToday);const [serial,setSerial]=React.useState('');
 const [earliest,setEarliest]=React.useState('');
 const [devices,setDevices]=React.useState<string[]>([]);const [configured,setConfigured]=React.useState(false);
 const [jobs,setJobs]=React.useState<Job[]>([]);const [loaded,setLoaded]=React.useState(false);
 const [error,setError]=React.useState('');const [submitting,setSubmitting]=React.useState(false);
 const requestLock=React.useRef(false);const requestId=React.useRef<string|null>(null);
 const observed=React.useRef<Record<string,string>>({});
 const [revision,reload]=React.useReducer(x=>x+1,0);
 const job=jobs[0];const busy=running(job);const disabled=submitting||busy;
 React.useEffect(()=>{
  if(!active)return;let alive=true;let inFlight=false;
  async function load(){
   if(inFlight)return;inFlight=true;
   try{
    const data=await api();if(!alive)return;
    setEarliest(data.earliest_day||'');setDevices(data.devices);setConfigured(data.configured);setLoaded(true);setError('');
    setSerial(value=>data.devices.includes(value)?value:data.devices[0]||'');
    setJobs(data.results);
    if(requestId.current&&data.results.some((row:Job)=>row.id===requestId.current))requestId.current=null;
    for(const row of data.results as Job[]){
     if(observed.current[row.id]&&observed.current[row.id]!==row.state&&row.state==='succeeded')onRecovered();
     observed.current[row.id]=row.state;
    }
   }catch(e){if(alive)setError((e as Error).message)}finally{inFlight=false}
  }
  void load();const timer=window.setInterval(()=>{if(document.visibilityState==='visible')void load()},busy?3000:30000);
  return ()=>{alive=false;window.clearInterval(timer)};
 },[active,busy,revision,onRecovered]);
 async function submit(event:React.FormEvent){
  event.preventDefault();if(requestLock.current||disabled)return;requestLock.current=true;setSubmitting(true);setError('');
  try{
   const date=gregorian(day);if(date>gregorian(solarToday()))throw Error('تاریخ بازیابی نمی‌تواند پس از امروز باشد.');
   requestId.current??=crypto.randomUUID();
   const result=await api('POST',{id:requestId.current,day:date,serial});
   const next=result.conflict||result;observed.current[next.id]=next.state;if(next.state==='succeeded')onRecovered();
   setJobs(old=>[next,...old.filter(row=>row.id!==next.id)].slice(0,8));requestId.current=null;reload();
  }catch(e){setError((e as Error).message)}finally{requestLock.current=false;setSubmitting(false)}
 }
 return <section className="clock-recovery" aria-labelledby={id+'title'}>
  <div className="clock-recovery-intro"><span className="clock-recovery-icon" aria-hidden="true">↻</span><div><h4 id={id+'title'}>بازیابی سوابق دستگاه</h4><p>اگر اینترنت قطع شده، سوابق ذخیره‌شده دستگاه را دوباره بررسی کنید.</p></div><button type="button" className="clock-recovery-trigger" aria-expanded={open} aria-controls={id+'panel'} onClick={()=>setOpen(!open)}>{open?'بستن بازیابی':'بازیابی اطلاعات مفقود'} <span aria-hidden="true">{open?'−':'+'}</span></button></div>
  {open&&<div id={id+'panel'} className="clock-recovery-panel">
   <div className="clock-recovery-explainer"><strong>یک بررسی کامل، بدون ثبت تکراری</strong><p>تاریخ را انتخاب کنید. سیستم سوابق حافظه دستگاه را دریافت و با گزارش تطبیق می‌دهد؛ موارد مفقود با زمان اصلی و به وقت تهران ثبت می‌شوند.</p></div>
   {error&&<p role="alert" className="clock-recovery-error">{error} <button type="button" onClick={reload}>بررسی دوباره</button></p>}
   {!loaded&&!error&&<p role="status">در حال دریافت وضعیت بازیابی…</p>}
   {loaded&&!configured&&<p className="clock-recovery-error">اتصال بازیابی دستگاه هنوز روی سرور پیکربندی نشده است.</p>}
   <form onSubmit={submit} className="clock-recovery-form">
    <fieldset disabled={disabled||!canWrite} className="clock-recovery-date"><SolarDateField id={id+'day'} label="تاریخ مورد بررسی" value={day} onChange={v=>{if(!disabled){setDay(v);requestId.current=null}}} invalid={!!error} description={id+'note'}/></fieldset>
    <label>دستگاه<select value={serial} disabled={disabled||!canWrite} onChange={e=>{setSerial(e.target.value);requestId.current=null}}>{!devices.length&&<option value="">دستگاهی در دسترس نیست</option>}{devices.map(value=><option key={value} value={value}>{value}</option>)}</select></label>
    {canWrite?<button className="clock-primary" disabled={!loaded||!configured||disabled||!serial}>{submitting?'در حال ارسال…':busy?'بازیابی در حال اجراست…':'شروع بررسی و بازیابی'}</button>:<p>دسترسی شما فقط برای مشاهده است.</p>}
   </form>
   <p id={id+'note'} className="clock-recovery-note">{earliest&&<>بازیابی از {new Date(earliest+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran'})} در دسترس است. </>}دستگاه باید به اینترنت متصل باشد. سوابق دستگاه حذف نمی‌شوند و بازیابی، جریمه جدیدی بر اساس زمان اتصال مجدد ایجاد نمی‌کند.</p>
   {job&&<div className={'clock-recovery-result '+job.state} aria-live="polite" aria-atomic="true">
    <header><strong>{labels[job.state]||job.state}</strong><time>{new Date(job.day+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'medium'})}</time></header>
    {running(job)&&<><div className="clock-recovery-progress" role="progressbar" aria-label={labels[job.state]}><span/></div><ol className="clock-recovery-steps">{['در صف','دریافت سوابق','تطبیق و ثبت'].map((label,index)=><li key={label} className={index===['queued','fetching','applying'].indexOf(job.state)?'current':''}>{label}</li>)}</ol><p>می‌توانید این صفحه را ترک کنید؛ بازیابی روی سرور ادامه دارد.</p></>}
    {job.state==='succeeded'&&<><div className="clock-recovery-counts">{[['بررسی‌شده',job.scanned],['بازیابی‌شده',job.restored],['زمان اصلاح‌شده',job.corrected],['از قبل موجود',job.existing]].map(([label,value])=><div key={String(label)}><strong>{fa.format(Number(value))}</strong><span>{label}</span></div>)}</div><p>{job.scanned===0?job.message:job.restored===0&&job.corrected===0?'همه سوابق این روز در سیستم موجود است؛ مورد مفقودی پیدا نشد.':'سوابق بازیابی شد و گزارش تردد به‌روز شد.'}</p>{job.unmapped>0&&<p className="clock-recovery-warning">{fa.format(job.unmapped)} رکورد نیازمند اتصال کد دستگاه به پرونده پرسنلی است.</p>}</>}
    {job.state==='failed'&&<p role="alert">{job.message} با انتخاب «شروع بررسی و بازیابی» می‌توانید دوباره تلاش کنید.</p>}
   </div>}
   {jobs.length>1&&<details className="clock-recovery-history"><summary>تاریخچه بازیابی‌ها</summary><ul>{jobs.slice(1,5).map(row=><li key={row.id}><span>{new Date(row.day+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran'})}</span><span>{labels[row.state]}</span><span>{fa.format(row.restored)} رکورد بازیابی</span></li>)}</ul></details>}
  </div>}
 </section>;
}
