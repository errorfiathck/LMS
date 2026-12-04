import React from 'react';
import {createPortal} from 'react-dom';
import {defaultPayrollColumns,payrollColumns,savePayrollColumns,type PayrollColumns} from './payrollColumns';

type Values = Record<string, number | boolean>;
type Policy = {values: Values; defaults: Values; revision: number};
const groups = [
 ['حقوق و مزایا', {
  base:'حقوق پایه پیش‌فرض کاربرگ جدید', labor_base:'پایه گروه اول فروش', progressive_base:'پایه گروه پلکانی',
  seniority:'سنوات ماه کامل (ریال)', month_days:'روزهای مبنای ماه (روز)', marriage:'حق تأهل ماه کامل', child:'حق اولاد ماه کامل برای هر فرزند',
  child_cap:'سقف فرزندان مشمول (نفر)',
 }],
 ['فروش و پورسانت', {
  minimum_sales:'حداقل فروش مشمول پورسانت', middle_sales:'آستانه گروه دوم', progressive_sales:'سقف گروه دوم',
  first_percent:'نرخ ماه اول (٪)', lower_percent:'نرخ گروه اول (٪)', middle_percent:'نرخ گروه دوم (٪)',
  block_size:'اندازه هر پله فروش', block_1:'پورسانت پله اول', block_2:'پورسانت پله دوم',
  block_3:'پورسانت پله سوم', block_4:'پورسانت پله چهارم', block_5:'پورسانت پله پنجم', block_6:'پورسانت هر پله از ششم به بعد',
 }],
 ['بیمه', {
  insurance:'حق بیمه ماه کامل', first_month_waiver:'معافیت بیمه ماه اول',
  academy_insurance:'پرداخت بیمه گروه دوم توسط آکادمی', progressive_waiver:'معافیت بیمه گروه پلکانی',
 }],
 ['مرخصی و کسر کار', {
  leave_minutes:'سهمیه پیش‌فرض کاربرگ جدید (دقیقه)', leave_single:'پاداش ساعتی مرخصی فرد مجرد',
  leave_married:'پاداش ساعتی متأهل بدون فرزند', leave_one_child:'پاداش ساعتی متأهل با یک فرزند',
  leave_two_children:'پاداش ساعتی با دو فرزند یا بیشتر', shortfall_hourly:'کسر هر ساعت کسری کار',
 }],
] as const;

export function PayrollSettings({period, request, columns, onColumnsChange, canEdit, onSaved}:{
 onSaved:()=>void; period:string; columns:PayrollColumns; onColumnsChange:(value:PayrollColumns)=>void; canEdit:boolean; request:(url:string, payload?:unknown)=>Promise<Policy>;
}){
 const dialog=React.useRef<HTMLDialogElement>(null);
 const title=React.useId();
 const [policy,setPolicy]=React.useState<Policy>();
 const [draft,setDraft]=React.useState<Record<string,string|boolean>>({});
 const [busy,setBusy]=React.useState(false);
 const [error,setError]=React.useState('');
 const [notice,setNotice]=React.useState('');
 const [applyCompleted,setApplyCompleted]=React.useState(false);
 const [group,setGroup]=React.useState(0);
 const [columnDraft,setColumnDraft]=React.useState(columns);
 const columnTab=group===groups.length;
 const columnDirty=JSON.stringify(columns)!==JSON.stringify(columnDraft);
 const url='/api/admin/personnel/payroll/settings/?month='+encodeURIComponent(period);
 const toDraft=(value:number|boolean)=>typeof value==='boolean'?value:String(value);
 const setValues=(values:Values)=>setDraft(Object.fromEntries(Object.entries(values).map(([key,value])=>[key,toDraft(value)])));
 const dirty=policy&&Object.entries(policy.values).some(([key,value])=>draft[key]!==toDraft(value));
 async function load(){
  setBusy(true);setError('');setNotice('');setPolicy(undefined);
  try{const result=await request(url);setPolicy(result);setValues(result.values)}
  catch(err){setError((err as Error).message)}
  finally{setBusy(false)}
 }
 function canDiscard(){return !(dirty||columnDirty)||window.confirm('تغییرات ذخیره‌نشده کنار گذاشته شود؟')}
 function close(){if(!busy&&canDiscard())dialog.current?.close()}
 async function save(event:React.FormEvent){
  event.preventDefault();
  if(columnTab){
   try{
    const next={...columnDraft, labels:Object.fromEntries(Object.entries(columnDraft.labels).map(([key,value])=>[key,value.trim()]))};
    savePayrollColumns(next);onColumnsChange(next);setColumnDraft(next);
    setError('');setNotice('نمای جدول ذخیره شد.');
   }catch{setError('ذخیره نمای جدول در این مرورگر ممکن نیست.')}
   return;
  }
  if(!policy||busy||!dirty||!canEdit)return;
  if(Object.values(draft).some(value=>value==='')){setError('مقادیر خالی را تکمیل کنید.');return}
  const values=Object.fromEntries(Object.entries(draft).map(([key,value])=>[key,typeof value==='boolean'?value:Number(value)]));
  setBusy(true);setError('');setNotice('');
  try{
   const result=await request(url,{...values,revision:policy.revision,apply_completed:applyCompleted});
   setPolicy(result);setValues(result.values);
   setNotice('تنظیمات ذخیره شد؛ جدول با محاسبات جدید به‌روز می‌شود.');onSaved();
  }catch(err){setError((err as Error).message)}
  finally{setBusy(false)}
 }
 return <>
  <button type="button" className="pay-policy-trigger" onClick={()=>{
   setApplyCompleted(false);setColumnDraft(columns);setError('');setNotice('');
   setGroup(canEdit?0:groups.length);dialog.current?.showModal();
   if(canEdit)void load();
  }}>تنظیمات حقوق و دستمزد</button>
  {createPortal(<dialog className="pay-policy" dir="rtl" ref={dialog} aria-labelledby={title} onCancel={event=>{event.preventDefault();close()}}>
   <header><div><small>دوره {period}</small><h2 id={title}>تنظیمات حقوق و دستمزد</h2></div><button type="button" className="pay-policy-close" onClick={close} disabled={busy} aria-label="بستن تنظیمات">×</button></header>
   <form onSubmit={save}>
    <nav aria-label="گروه‌های تنظیمات">
     {canEdit&&groups.map(([label],index)=><button type="button" key={label} aria-pressed={group===index} onClick={()=>{setGroup(index);setError('');setNotice('')}}>{label}</button>)}
     <button type="button" aria-pressed={columnTab} onClick={()=>{setGroup(groups.length);setError('');setNotice('')}}>نمای جدول</button>
    </nav>
    <div className="pay-policy-body">
     {error&&<p role="alert" className="pay-policy-error">{error} {!policy&&!columnTab&&<button type="button" disabled={busy} onClick={()=>void load()}>تلاش دوباره</button>}</p>}
     {!policy&&busy&&!columnTab&&<p role="status">در حال بارگیری تنظیمات…</p>}
     {columnTab?<><p>عنوان و نمایش ستون‌ها برای همین مرورگر ذخیره می‌شود. هنگام ویرایش ردیف، همه ستون‌ها در دسترس‌اند.</p><div className="pay-policy-columns">
      {payrollColumns.map((label,index)=><div key={label}>
       <label><input type="checkbox" aria-label={'نمایش '+label} disabled={index===0} checked={!columnDraft.hidden.includes(index)} onChange={event=>setColumnDraft({
        ...columnDraft,hidden:event.target.checked?columnDraft.hidden.filter(i=>i!==index):[...columnDraft.hidden,index],
       })}/><span>{label}</span></label>
       <input type="text" aria-label={'عنوان ستون '+label} maxLength={70} placeholder={label} value={columnDraft.labels[index]??''} onChange={event=>setColumnDraft({...columnDraft,labels:{...columnDraft.labels,[index]:event.target.value}})}/>
      </div>)}
     </div></>:policy&&<>
      <p>مبالغ به ریال‌اند. قواعد برای دوره انتخاب‌شده اعمال می‌شوند.</p>
      <div className="pay-policy-fields">
       {Object.entries(groups[group][1]).map(([key,label])=><label key={key}>
        {typeof policy.defaults[key]==='boolean'?
         <><input type="checkbox" checked={draft[key]===true} disabled={busy} onChange={event=>setDraft({...draft,[key]:event.target.checked})}/>{label}</>:
         <>{label}<input type="number" dir="ltr" required min={0} step={1} value={String(draft[key]??'')} disabled={busy} onChange={event=>setDraft({...draft,[key]:event.target.value})}/></>}
       </label>)}
      </div>
     </>}
    </div>
    {!columnTab&&policy&&<label className="pay-policy-apply"><input type="checkbox" checked={applyCompleted} disabled={busy} onChange={e=>setApplyCompleted(e.target.checked)}/><span><strong>اعمال روی پرداخت‌های تکمیل‌شده این ماه</strong><small>فیش‌ها و مبالغ محاسباتی به‌روز می‌شوند؛ رسید، تاریخ پرداخت و مبلغ واریز اولیه در سوابق حفظ می‌شوند. مقادیر اختصاصی دستی حفظ خواهند شد.</small></span></label>}
    <footer>
     {notice&&<p role="status" className="pay-policy-notice">{notice}</p>}
     <button type="button" disabled={busy||(!columnTab&&!policy)} onClick={()=>{
      if(columnTab)setColumnDraft(defaultPayrollColumns);
      else if(policy)setValues(policy.defaults);
      setNotice('');
     }}>بازگردانی پیش‌فرض‌ها</button>
     <button type="submit" className="pay-policy-save" disabled={busy||!(columnTab?columnDirty:dirty)}>{busy?'در حال ذخیره…':columnTab?'ذخیره نمای جدول':'ذخیره تنظیمات'}</button>
    </footer>
   </form>
  </dialog>,document.body)}
 </>;
}
