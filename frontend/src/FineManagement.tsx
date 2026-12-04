import React from 'react';
import {moneyDigits} from './MoneyInput';

type Fine={id:string;title:string;reason:string;amount:string;date:string};
type Action='edit'|'waive'|'delete';
const money=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const dates=new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeZone:'Asia/Tehran'});

export function FineManagement({user,month,rows,canEdit,onChanged}:{user:number;month:string;rows:Fine[];canEdit:boolean;onChanged:()=>void|Promise<void>}){
 const [query,setQuery]=React.useState('');
 const [edit,setEdit]=React.useState<Fine|null>(null);
 const [amount,setAmount]=React.useState('');
 const [reason,setReason]=React.useState('');
 const [busy,setBusy]=React.useState('');
 const [error,setError]=React.useState('');
 const [notice,setNotice]=React.useState('');
 const [removed,setRemoved]=React.useState<string[]>([]);
 const [updated,setUpdated]=React.useState<Record<string,string>>({});
 const visible=rows.filter(row=>!removed.includes(row.id));
 const matching=visible.filter(row=>(row.title+' '+row.reason).includes(query.trim()));

 async function apply(row:Fine,action:Action){
  if(!canEdit||busy)return;
  setBusy(row.id);setError('');setNotice('');
  try{
   const response=await fetch(`/api/admin/personnel/payroll/${user}/fines/manage/`,{
    method:'POST',credentials:'same-origin',signal:AbortSignal.timeout(20000),
    headers:{'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(v=>v.startsWith('csrftoken='))?.slice(10)||''},
    body:JSON.stringify({month,record_id:row.id,action,expected_total_minor:String(Math.round(Number(row.amount)*10)),
     ...(action==='edit'?{amount,reason}:{})}),
   });
   const data=await response.json();
   if(!response.ok)throw Error(data.detail||Object.values(data).flat().join(' ')||'ثبت انجام نشد.');
   if(action==='edit'){
    setUpdated(values=>({...values,[row.id]:amount}));
    setEdit(null);
   }else setRemoved(ids=>[...ids,row.id]);
   setNotice(action==='delete'?'جریمه حذف شد.':action==='waive'?'جریمه بخشوده شد.':'مبلغ جریمه به‌روز شد.');
   await onChanged();
  }catch(err){setError((err as Error).message)}
  finally{setBusy('')}
 }

 return <section className="fine-manager fine-manager-direct" aria-label="مدیریت جرایم">
  <h3>مدیریت جرایم · {money.format(visible.length)} مورد</h3>
  {visible.length>0&&<input type="search" aria-label="جست‌وجوی جریمه" placeholder="جست‌وجوی عنوان یا علت جریمه…" value={query} onChange={event=>setQuery(event.target.value)}/>}
  {notice&&<p role="status" className="pay-success">{notice}</p>}
  {error&&<p role="alert" className="pay-error">{error}</p>}
  {!matching.length&&<p>{visible.length?'جریمه‌ای با این جست‌وجو یافت نشد.':'جریمه‌ای در این ماه ثبت نشده است.'}</p>}
  <div className="fine-card-list">
   {matching.map(item=>{
    const row={...item,amount:updated[item.id]??item.amount};
    return <article key={row.id}>
     <header><div><strong>{row.title}</strong><small>{dates.format(new Date(row.date))}</small></div><b>{money.format(Number(row.amount))} ریال</b></header>
     {row.reason&&<p>{row.reason}</p>}
     {canEdit&&<footer>
      <button type="button" disabled={!!busy} onClick={()=>{setEdit(row);setAmount(row.amount);setReason('');setError('')}}>ویرایش مبلغ</button>
      <button type="button" disabled={!!busy} onClick={()=>void apply(row,'waive')}>بخشودگی کامل</button>
      <button type="button" disabled={!!busy} className="fine-delete" onClick={()=>void apply(row,'delete')}>حذف</button>
     </footer>}
     {edit?.id===row.id&&canEdit&&<form className="fine-action-editor" onSubmit={event=>{event.preventDefault();void apply(row,'edit')}}>
      <label>مبلغ جدید (ریال)<input required dir="ltr" inputMode="decimal" value={amount} onChange={event=>{
       const value=moneyDigits(event.target.value).replace('٫','.');
       if(/^\d*(\.\d?)?$/.test(value))setAmount(value);
      }}/></label>
      <label>علت تغییر<input required value={reason} maxLength={2000} onChange={event=>setReason(event.target.value)}/></label>
      <button type="submit" disabled={!!busy||!reason.trim()||!amount}>ذخیره مبلغ</button>
      <button type="button" disabled={!!busy} onClick={()=>setEdit(null)}>انصراف</button>
     </form>}
    </article>;
   })}
  </div>
 </section>;
}
