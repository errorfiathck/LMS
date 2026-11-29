import React from 'react';

const amountFields = [
 ['effective_base_salary', 'مبلغ کارکرد'],
 ['commission', 'پورسانت فروش'],
 ['leave_bonus', 'پاداش مانده مرخصی'],
 ['insurance_deduction', 'کسر حق بیمه'],
 ['work_shortfall_deduction', 'مبلغ کسر کار'],
] as const;

const salesFields = [['ai_sales', 'فروش هوش مصنوعی'], ['trading_sales', 'فروش تریدینگ']] as const;
type Amounts = Record<(typeof amountFields | typeof salesFields)[number][0], string | number>;

export function PayrollPaidAdjustment({revision, amounts, disabled, onSave, sales=false}:{
 revision:number;
 amounts:Amounts;
 disabled:boolean;
 sales?:boolean;
 onSave:(data:Record<string,string|number>)=>Promise<boolean>;
}){
 const details=React.useRef<HTMLDetailsElement>(null);
 async function submit(event:React.FormEvent<HTMLFormElement>){
  event.preventDefault();
  const form=event.currentTarget;
  const data:Record<string,string|number>={payment_revision:revision};
  for(const [name,value] of new FormData(form)){
   if(typeof value==='string'&&value.trim())data[name]=value.trim();
  }
  if(await onSave(data)){
   form.reset();
   if(details.current)details.current.open=false;
  }
 }

 return <details ref={details} className="pay-paid-adjustment">
  <summary>{sales?'اصلاح فروش پس از پرداخت':'اصلاح سایر مبالغ پس از پرداخت'}</summary>
  <form onSubmit={submit}>
   <small>{sales?'مبلغ جدید را به ریال وارد کنید. پورسانت بر اساس فروش اصلاح‌شده محاسبه می‌شود، مگر آنکه دستی تعیین شده باشد.':'فقط مبلغ‌هایی را که باید تغییر کنند وارد کنید. مبالغ به ریال‌اند.'}</small>
   {(sales?salesFields:amountFields).map(([name,label])=><label key={name}>{label}<input name={name} type="number" inputMode="decimal" dir="ltr" min={0} max={10000000000000} step={sales?10:0.01} placeholder={String(Number(amounts[name]))} disabled={disabled}/></label>)}
   <label>علت اصلاح<input name="reason" required maxLength={1000} disabled={disabled}/></label>
   <button type="submit" disabled={disabled}>ثبت و صدور فیش اصلاحی</button>
  </form>
 </details>;
}
