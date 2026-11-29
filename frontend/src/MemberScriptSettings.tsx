import React from 'react';
import {createPortal} from 'react-dom';
import './memberScriptSettings.css';
type Policy=Record<string,number|boolean>;
type Overrides={policy?:Policy;extra_time_percent?:number;exam_minutes?:Record<string,number>};
type Data={rest_today:{break_seconds:number;remaining_seconds:number;recorded_break_seconds:number;break_allowance_seconds:number};revision:number;name:string;script:string;overrides:Overrides;defaults:Policy;effective:Policy;can_edit:boolean;active_exam:boolean;exams:{id:string;title:string;base_seconds:number;effective_seconds:number}[]};
const fa=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const rules=[
 {key:'daily_target_incremental',title:'تعداد مراحل جدید در هر روز',help:'روشن: تعداد مراحل جدید روزانه؛ خاموش: رسیدن به شماره مرحله ثابت. تنها تکمیل نخست هر مرحله شمرده می‌شود.',boolean:true},
 {key:'daily_target_enabled',title:'هدف ثابت پایان روز',help:'بررسی تکمیل تا مرحله هدف، در نیمه‌شب تهران؛ شروع از فردای ذخیره.',boolean:true},
 {key:'daily_target_stage',title:'شماره مرحله هدف',help:'تکمیل تمام مراحل تا این شماره؛ هدف ثابت است و روزانه افزایش نمی‌یابد.',min:1,max:10000},
 {key:'daily_target_fine',title:'جریمه روزانه نرسیدن به هدف',help:'تومان؛ صفر یعنی بدون جریمه',min:0,max:1000000000},
 {key:'daily_target_skip_holidays',title:'معافیت روزهای تعطیل',help:'تعطیلات ثبت‌شده سازمان و جمعه‌ها',boolean:true},
 {key:'daily_target_skip_leave',title:'معافیت روز دارای مرخصی تأییدشده',help:'هر بازه مرخصی تأییدشده در روز، آن روز را معاف می‌کند.',boolean:true},
 {key:'negative_marking',title:'نمره منفی آزمون',help:'کسر امتیاز بابت پاسخ اشتباه؛ پاسخ بی‌پاسخ جریمه ندارد.',boolean:true},
 {key:'negative_errors',title:'تعداد اشتباه برای کسر امتیاز',help:'به‌ازای این تعداد پاسخ اشتباه، امتیاز پاسخ صحیح کسر می‌شود.',min:1,max:100},
 {key:'negative_deduction',title:'امتیاز صحیح کسرشده',help:'تعداد امتیاز پاسخ صحیح که به‌ازای نسبت تعیین‌شده کسر می‌شود.',min:1,max:100},
 {key:'allow_skip',title:'عبور از آموزش',help:'نمایش گزینه «این را از قبل می‌دانم» برای مراحل آموزشی.',boolean:true},
 {key:'allow_defer',title:'عبور از آزمون',help:'ادامه مسیر بدون قبولی؛ شرایط دریافت گواهی همچنان باید تکمیل شود.',boolean:true},
 {key:'allow_exam_resume',title:'ادامه آزمون قطع‌شده',help:'امکان ادامه پس از وقفه طولانی یا قطع ارتباط.',boolean:true},
 {key:'failure_threshold',title:'حدنصاب مردودی برای جریمه',help:'تعداد مردودی طبق منطق هر آزمون',min:1,max:100},
 {key:'failure_fine',title:'جریمه مردودی',help:'تومان؛ صفر یعنی بدون جریمه',min:0,max:1000000000},
 {key:'absence_fine',title:'جریمه خروج مکرر از آزمون',help:'تومان؛ مطابق روال هشدار و تکرار خروج',min:0,max:1000000000},
];
export function MemberScriptSettingsButton({scriptId,userId,name}:{scriptId:string;userId:number;name?:string}){
 const [open,setOpen]=React.useState(false);
 return <><button type="button" className="sm-button" onClick={()=>setOpen(true)} aria-haspopup="dialog">⚙ تنظیمات فردی{name?` · ${name}`:''}</button>{open&&<SettingsDialog scriptId={scriptId} userId={userId} onClose={()=>setOpen(false)}/>}</>;
}
function SettingsDialog({scriptId,userId,onClose}:{scriptId:string;userId:number;onClose:()=>void}){
 const ref=React.useRef<HTMLDialogElement>(null),id=React.useId();
 const [dirty,setDirty]=React.useState(false),[busy,setBusy]=React.useState(false);
 const close=()=>{if(!busy&&(!dirty||window.confirm('تغییرات ذخیره نشده است. بدون ذخیره خارج می‌شوید؟')))onClose()};
 React.useEffect(()=>{const d=ref.current!;d.showModal();return()=>d.close()},[]);
 return createPortal(<dialog ref={ref} className="mss-dialog" dir="rtl" aria-labelledby={id} onCancel={e=>{e.preventDefault();close()}}><header><div><span>مدیریت مسیر یادگیری</span><h2 id={id}>تنظیمات اختصاصی عضو</h2></div><button type="button" className="sm-button" disabled={busy} onClick={close}>بستن ×</button></header><div className="mss-body"><MemberScriptSettings scriptId={scriptId} userId={userId} onDirty={setDirty} onBusy={setBusy}/></div></dialog>,document.body);
}
export function MemberScriptSettings({scriptId,userId,onDirty,onBusy}:{scriptId:string;userId:number;onDirty?:(dirty:boolean)=>void;onBusy?:(busy:boolean)=>void}){
 const [data,setData]=React.useState<Data>(),[draft,setDraft]=React.useState<Overrides>({}),[error,setError]=React.useState(''),[notice,setNotice]=React.useState(''),[busy,setBusy]=React.useState(false),[version,setVersion]=React.useState(0),[query,setQuery]=React.useState('');
 const [section,setSection]=React.useState<'time'|'rest'|'rules'>('time');
 const [resetRest,setResetRest]=React.useState(false);
 const lock=React.useRef(false);const url=`/api/admin/scripts/${scriptId}/members/${userId}/settings/`;
 const dirty=resetRest||(!!data&&JSON.stringify(draft)!==JSON.stringify(data.overrides));
 React.useEffect(()=>{onDirty?.(dirty)},[dirty,onDirty]);
 React.useEffect(()=>{onBusy?.(busy)},[busy,onBusy]);
 React.useEffect(()=>{const c=new AbortController();setData(undefined);setError('');fetch(url,{cache:'no-store',signal:c.signal}).then(async r=>{if(!r.ok)throw new Error('دریافت تنظیمات انجام نشد.');return r.json() as Promise<Data>}).then(d=>{if(!c.signal.aborted){setData(d);setDraft(d.overrides);setResetRest(false)}}).catch(e=>{if(!c.signal.aborted)setError(e.message)});return()=>c.abort()},[url,version]);
 const save=async()=>{if(!data||lock.current)return;lock.current=true;setBusy(true);setError('');setNotice('');try{
  const csrf=document.cookie.split('; ').find(c=>c.startsWith('csrftoken='))?.slice(10)||'';
  const r=await fetch(url,{method:'PATCH',headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:JSON.stringify({revision:data.revision,reset_break_usage:resetRest,policy:draft.policy??{},extra_time_percent:draft.extra_time_percent??0,exam_minutes:draft.exam_minutes??{}})});
  const result=await r.json();if(!r.ok)throw new Error(result.detail||'ذخیره انجام نشد. مقدارها را بررسی کنید.');setData(result);setDraft(result.overrides);setResetRest(false);setNotice('تنظیمات این عضو ذخیره شد. پیشرفت و نتایج قبلی حفظ شده‌اند.');
 }catch(e){setError(e instanceof Error?e.message:'ذخیره انجام نشد.')}finally{lock.current=false;setBusy(false)}};
 const override=(key:string,value:number|boolean|undefined)=>setDraft(old=>{const policy={...old.policy};if(value===undefined)delete policy[key];else policy[key]=value;return {...old,policy}});
 return <section className="mss-settings" aria-label="تنظیمات اختصاصی اسکریپت">
 {error&&<div className="notice" role="alert">{error} <button type="button" className="sm-button" disabled={busy} onClick={()=>{if(!dirty||window.confirm('تغییرات ذخیره‌نشده کنار گذاشته شود؟'))setVersion(v=>v+1)}}>بازخوانی</button></div>}
 {notice&&<div className="success-notice" role="status">{notice}</div>}
 {!data?(!error&&<p role="status">در حال دریافت تنظیمات…</p>):<form onSubmit={e=>{e.preventDefault();void save()}}>
 <div className="mss-hero"><div><span className="mss-eyebrow">تنظیمات این عضو در همین اسکریپت</span><h3>{data.name}</h3><p>{data.script}</p></div><span className="mss-badge">{Object.keys(draft.policy??{}).length+Object.keys(draft.exam_minutes??{}).length+(draft.extra_time_percent?1:0)} تنظیم اختصاصی</span></div>
 <p className="mss-explanation">گزینه‌های بدون تنظیم اختصاصی، از تنظیمات عمومی اسکریپت پیروی می‌کنند. تغییرات باعث شروع دوباره مسیر یا حذف نتایج نمی‌شوند.</p>
 {!data.can_edit&&<p className="notice">دسترسی شما فقط برای مشاهده است.</p>}
 {data.active_exam&&<p className="mss-warning" role="status">عضو اکنون آزمون فعال دارد. تغییر زمان، شمارش‌معکوس این آزمون را تغییر نمی‌دهد و در شروع آزمون بعدی اعمال می‌شود.</p>}
 <nav className="mss-navigation" aria-label="بخش‌های تنظیمات فردی"><button type="button" aria-pressed={section==='time'} onClick={()=>setSection('time')}><span aria-hidden="true">◷</span><strong>زمان آزمون‌ها</strong><small>افزایش کلی و زمان هر آزمون</small></button><button type="button" aria-pressed={section==='rest'} onClick={()=>setSection('rest')}><span aria-hidden="true">☕</span><strong>استراحت این عضو</strong><small>سهمیه، افزایش و بازنشانی</small></button><button type="button" aria-pressed={section==='rules'} onClick={()=>setSection('rules')}><span aria-hidden="true">⚙</span><strong>قوانین این عضو</strong><small>عبور، استراحت و جرایم</small></button></nav>
 <fieldset hidden={section!=='time'} onInvalid={()=>setSection('time')} disabled={busy||!data.can_edit} className="mss-fieldset"><legend>زمان آزمون‌ها</legend>
 <label className="mss-percent">افزایش زمان تمام آزمون‌ها<div><input aria-label="درصد افزایش زمان آزمون‌ها" type="number" min="0" max="300" step="1" required value={draft.extra_time_percent??0} onChange={e=>setDraft({...draft,extra_time_percent:Number(e.target.value)})}/><span>درصد بیشتر</span></div><small>برای مثال: ۲۰٪، آزمون ۳۰ دقیقه‌ای را به ۳۶ دقیقه تبدیل می‌کند.</small></label>
 <section className="mss-exams"><h4>زمان اختصاصی آزمون‌ها <small>{fa.format(data.exams.length)} آزمون</small></h4><p>زمان اختصاصی هر آزمون بر افزایش درصدی اولویت دارد. همه زمان‌ها به دقیقه هستند.</p><input type="search" aria-label="جست‌وجوی آزمون" placeholder="جست‌وجوی نام آزمون…" value={query} onChange={e=>setQuery(e.target.value)}/>
 <div className="mss-exam-list">{data.exams.filter(x=>x.title.replace(/ي/g,'ی').replace(/ك/g,'ک').includes(query.trim().replace(/ي/g,'ی').replace(/ك/g,'ک'))).map(exam=>{const custom=draft.exam_minutes?.[exam.id];const effective=custom??Math.ceil(exam.base_seconds*(100+(draft.extra_time_percent??0))/100)/60;return <article key={exam.id}><div><strong>{exam.title}</strong><small>پایه: {fa.format(exam.base_seconds/60)} دقیقه · زمان نهایی: <b>{fa.format(effective)} دقیقه</b></small></div><div className="mss-exam-control"><label><input type="checkbox" checked={custom!==undefined} onChange={e=>setDraft(old=>{const times={...old.exam_minutes};if(e.target.checked)times[exam.id]=Math.ceil(effective);else delete times[exam.id];return {...old,exam_minutes:times}})}/>زمان اختصاصی</label>{custom!==undefined&&<input type="number" aria-label={`زمان ${exam.title} به دقیقه`} min="1" max="720" required value={custom} onChange={e=>setDraft({...draft,exam_minutes:{...draft.exam_minutes,[exam.id]:Number(e.target.value)}})}/>}</div></article>})}{!data.exams.length&&<p>این اسکریپت آزمونی ندارد.</p>}{data.exams.length>0&&!data.exams.some(x=>x.title.includes(query.trim()))&&<p role="status">آزمونی با این نام پیدا نشد.</p>}</div></section>
 </fieldset>
 <fieldset hidden={section!=='rest'} onInvalid={()=>setSection('rest')} disabled={busy||!data.can_edit} className="mss-fieldset mss-rest"><legend>مدیریت استراحت این عضو</legend>
 <div className="mss-rest-summary"><div><small>سهمیه انتخاب‌شده روزانه</small><strong>{fa.format(Number(draft.policy?.break_minutes??data.defaults.break_minutes))} دقیقه</strong></div><div><small>مصرف امروز پس از بازنشانی‌ها</small><strong>{fa.format(data.rest_today.break_seconds/60)} دقیقه</strong></div><div><small>مانده پس از ذخیره</small><strong>{fa.format(Math.max(0,Number(draft.policy?.break_minutes??data.defaults.break_minutes)-(resetRest?0:data.rest_today.break_seconds/60)))} دقیقه</strong></div></div>
 <label className="mss-rest-toggle"><input type="checkbox" checked={draft.policy?.break_minutes!==undefined} onChange={e=>override('break_minutes',e.target.checked?data.defaults.break_minutes:undefined)}/><span><strong>سهمیه اختصاصی برای این عضو</strong><small>بدون این گزینه، سهمیه عمومی اسکریپت ({fa.format(Number(data.defaults.break_minutes))} دقیقه) اعمال می‌شود.</small></span></label>
 <label>مدت استراحت روزانه (دقیقه)<input aria-label="مدت استراحت روزانه" type="number" min="0" max="480" step="1" required disabled={draft.policy?.break_minutes===undefined} value={Number(draft.policy?.break_minutes??data.defaults.break_minutes)} onChange={e=>override('break_minutes',Number(e.target.value))}/></label>
 <div className="mss-rest-actions">{[-30,-15,15,30].map(delta=><button type="button" className="sm-button" key={delta} onClick={()=>override('break_minutes',Math.max(0,Math.min(480,Number(draft.policy?.break_minutes??data.defaults.break_minutes)+delta)))}>{delta>0?'+':'−'}{fa.format(Math.abs(delta))} دقیقه</button>)}<button type="button" className="sm-button" onClick={()=>override('break_minutes',undefined)}>بازگشت سهمیه به پیش‌فرض</button></div>
 <p className="mss-explanation">سهمیه بین صفر تا ۴۸۰ دقیقه است؛ در ساعات کاری و بر اساس روز تهران محاسبه می‌شود. کاهش سهمیه، مصرف ثبت‌شده را پاک نمی‌کند. تغییرات فقط برای همین عضو و همین اسکریپت است.</p>
 <div className="mss-rest-reset"><div><strong>بازنشانی مصرف امروز</strong><p>مصرف محاسبه‌شده امروز برای سهمیه صفر می‌شود؛ تاریخچه فعالیت، زمان‌ها و نتایج حفظ می‌شوند و این اقدام با نام مدیر ثبت می‌شود. فردا سهمیه روزانه به‌طور معمول آغاز خواهد شد.</p><small>استراحت ثبت‌شده امروز: {fa.format(data.rest_today.recorded_break_seconds/60)} دقیقه</small></div><button type="button" className="sm-button" aria-pressed={resetRest} onClick={()=>{if(resetRest)setResetRest(false);else if(window.confirm('مصرف استراحت امروز این عضو بازنشانی شود؟ تاریخچه حفظ می‌شود. برای اعمال باید ذخیره کنید.'))setResetRest(true)}}>{resetRest?'لغو بازنشانی امروز':'بازنشانی مصرف امروز'}</button></div>{resetRest&&<p role="status" className="mss-warning">بازنشانی امروز پس از ذخیره اعمال می‌شود.</p>}
 </fieldset>
 <fieldset hidden={section!=='rules'} onInvalid={()=>setSection('rules')} disabled={busy||!data.can_edit} className="mss-fieldset"><legend>دسترسی، استراحت و جرایم</legend><div className="mss-rule-grid">{rules.map(rule=>{const value=draft.policy?.[rule.key],inherited=data.defaults[rule.key];return <article key={rule.key} data-custom={value!==undefined}><header><strong>{rule.title}</strong><label><input type="checkbox" checked={value!==undefined} onChange={e=>override(rule.key,e.target.checked?inherited:undefined)}/>اختصاصی</label></header><p>{rule.help}</p>{rule.boolean?<select aria-label={rule.title} disabled={value===undefined} value={String(value??inherited)} onChange={e=>override(rule.key,e.target.value==='true')}><option value="true">مجاز</option><option value="false">غیرمجاز</option></select>:<input aria-label={rule.title} type="number" required min={rule.min} max={rule.max} step="1" disabled={value===undefined} value={Number(value??inherited)} onChange={e=>override(rule.key,Number(e.target.value))}/>}<small>{value===undefined?'از تنظیمات عمومی':'تنظیم اختصاصی این عضو'} · پیش‌فرض: {typeof inherited==='boolean'?(inherited?'مجاز':'غیرمجاز'):fa.format(inherited)}</small></article>})}</div></fieldset>
 <footer className="mss-footer"><button type="submit" className="sm-button accent" disabled={busy||!data.can_edit||!dirty}>{busy?'در حال ذخیره…':'ذخیره تنظیمات فردی'}</button><button type="button" className="sm-button" disabled={busy||!data.can_edit} onClick={()=>{if(window.confirm('همه تنظیمات اختصاصی حذف و تنظیمات عمومی اسکریپت استفاده شود؟')){setDraft({policy:{},extra_time_percent:0,exam_minutes:{}});setResetRest(false);setNotice('برای اعمال بازگشت به پیش‌فرض، ذخیره را بزنید.')}}}>بازگشت به پیش‌فرض</button><span role="status">{dirty?'تغییرات ذخیره نشده است':'تنظیمات به‌روز است'}</span></footer>
 </form>}
 </section>;
}
