import {payrollAmountTone} from './payrollAmountTone';
import React from 'react';
import {moneyDigits} from './MoneyInput';
type Reward={title:string;amount:number};
export function PayrollTableRewards({initial,legacy,form,disabled,onDirty,onPaidSave,onPaidCancel}:{initial:Reward[]|null;legacy:number;form:string;disabled:boolean;onDirty:()=>void;onPaidSave?:(rewards:Reward[],reason:string)=>void;onPaidCancel?:()=>void}){
 const initialItems=()=>(initial??(legacy?[{title:'پاداش ثبت‌شده قبلی',amount:legacy}]:[])).map(item=>({...item,id:crypto.randomUUID()}));
 const [items,Items]=React.useState(initialItems);
 const [edited,Edited]=React.useState(false);
 const dirty=()=>{Edited(true);onDirty()};
 const rewards=items.map(({title,amount})=>({title,amount}));
 const total=items.reduce((sum,item)=>sum+item.amount,0);
 const format=(n:number)=>new Intl.NumberFormat('en-US').format(n);
 return <section className="table-rewards" aria-label="فهرست پاداش‌های ماهانه"><input type="hidden" name="rewards" form={form} disabled={disabled} value={JSON.stringify(rewards)}/><header><span>جمع پاداش دستی</span><strong dir="ltr" className={payrollAmountTone(total,'earning')}>{format(total)} <small>ریال</small></strong></header><ul>{items.map((item,index)=><li key={item.id}><div className="table-reward-title"><input form={form} disabled={disabled} aria-label={`عنوان پاداش ${index+1}`} required maxLength={200} placeholder="عنوان پاداش…" value={item.title} onChange={e=>{Items(rows=>rows.map(row=>row.id===item.id?{...row,title:e.target.value}:row));dirty()}}/><button type="button" disabled={disabled} title="حذف پاداش" aria-label={`حذف پاداش ${item.title||index+1}`} onClick={()=>{Items(rows=>rows.filter(row=>row.id!==item.id));dirty()}}><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/></svg></button></div><label>مبلغ (ریال)<input form={form} disabled={disabled} aria-label={`مبلغ پاداش ${index+1}`} required className={payrollAmountTone(item.amount,'earning')} inputMode="numeric" dir="ltr" value={format(item.amount)} onFocus={e=>e.target.select()} onChange={e=>{const raw=moneyDigits(e.target.value);const n=Number(raw);if(!/^\d*$/.test(raw)||!Number.isSafeInteger(n)||n>10000000000000){e.target.setCustomValidity('مبلغ صحیح و در محدوده مجاز وارد کنید.');return}e.target.setCustomValidity('');Items(rows=>rows.map(row=>row.id===item.id?{...row,amount:n}:row));dirty()}}/></label></li>)}</ul>{!items.length&&<p>پاداشی ثبت نشده است.</p>}<button type="button" className="table-reward-add" disabled={disabled||items.length>=100} onClick={()=>{Items(rows=>[...rows,{id:crypto.randomUUID(),title:'',amount:0}]);dirty()}}>＋ افزودن پاداش</button><small>{onPaidSave?'تغییر پاداش، فیش اصلاحی صادر می‌کند و رسید پرداخت قبلی حفظ می‌شود.':'مستقل از پورسانت و پاداش مرخصی · ثبت با ذخیره ردیف'}</small>{onPaidSave&&edited&&<form id={form} className="pay-paid-rewards-save" onSubmit={event=>{
  event.preventDefault();
  const reason=String(new FormData(event.currentTarget).get('reason')??'').trim();
  if(reason)onPaidSave(rewards,reason);
 }}><label>علت اصلاح<input name="reason" required pattern={String.raw`.*\S.*`} maxLength={1000} disabled={disabled}/></label><button type="submit" disabled={disabled}>ذخیره پاداش و صدور فیش</button><button type="button" disabled={disabled} onClick={()=>{Items(initialItems());Edited(false);onPaidCancel?.()}}>لغو تغییرات پاداش</button></form>}</section>
}
