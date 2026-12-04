import React from 'react';
const csrf=()=>decodeURIComponent(document.cookie.split('; ').find(value=>value.startsWith('csrftoken='))?.slice(10)||'');

export type PayrollReceipt = {id:string; name:string; mime:string; url:string};

function ReceiptLink({receipt}:{receipt:PayrollReceipt}){
 const [failed,setFailed]=React.useState(false);
 return <a className="pay-receipt-link" href={receipt.url} target="_blank" rel="noopener noreferrer">
  {receipt.mime.startsWith('image/')&&!failed&&<img src={receipt.url} alt="" loading="lazy" onError={()=>setFailed(true)}/>}
  <span>مشاهده رسید ↗</span><small title={receipt.name}>{receipt.name}</small>
 </a>;
}

export function PayrollReceipts({endpoint,receipts,canEdit,disabled,onChange,onBusy}:{endpoint:string; receipts:PayrollReceipt[]; canEdit:boolean; disabled:boolean; onChange:(receipts:PayrollReceipt[])=>void|Promise<void>; onBusy?:(busy:boolean)=>void}){
 const [busy,setBusy]=React.useState(false);
 const [error,setError]=React.useState('');
 const [notice,setNotice]=React.useState('');
 const [confirmId,setConfirmId]=React.useState<string|null>(null);

 async function change(method:'POST'|'DELETE', file?:File, receipt?:PayrollReceipt){
  if(busy||disabled)return;
  setError('');setNotice('');
  if(file&&(!file.size||file.size>10000000)){
   setError('فایل رسید باید حداکثر ۱۰ مگابایت باشد.');return;
  }
  const body=file?new FormData():undefined;
  if(file)body!.set('receipt',file);
  const url=receipt?endpoint+'&receipt='+encodeURIComponent(receipt.id):endpoint;
  setBusy(true);onBusy?.(true);
  try{
   const response=await fetch(url,{method,body,credentials:'include',headers:{'X-CSRFToken':csrf()},signal:AbortSignal.timeout(60000)});
   const data=await response.json();
   if(!response.ok)throw Error(data.detail||'تغییر رسید انجام نشد.');
   setConfirmId(null);
   await onChange(data.receipts);
   setNotice(method==='POST'?'رسید پیوست شد.':'رسید حذف شد.');
  }catch(error){
   setError((error as Error).message);
  }finally{
   setBusy(false);onBusy?.(false);
  }
 }

 return <div className="pay-receipts">
  {canEdit&&<label className={'pay-receipt-upload '+(disabled||busy?'disabled':'')}>{busy?'در حال پردازش…':'+ افزودن رسید'}
   <input type="file" aria-label="افزودن رسید" accept="application/pdf,image/png,image/jpeg,image/webp" disabled={disabled||busy} onChange={event=>{
    const file=event.currentTarget.files?.[0];
    event.currentTarget.value='';
    if(file)void change('POST',file);
   }}/>
  </label>}
  {!receipts.length&&<small>رسیدی ثبت نشده است.</small>}
  {receipts.length>0&&<ul className="pay-receipt-items">
   {receipts.map(receipt=><li key={receipt.id}>
    <ReceiptLink receipt={receipt}/>
    {canEdit&&(confirmId===receipt.id?<div className="pay-receipt-confirm">
     <button type="button" disabled={disabled||busy} onClick={()=>void change('DELETE',undefined,receipt)}>تأیید حذف</button>
     <button type="button" disabled={busy} onClick={()=>setConfirmId(null)}>انصراف</button>
    </div>:<button type="button" className="pay-receipt-delete" disabled={disabled||busy} onClick={()=>setConfirmId(receipt.id)}>حذف رسید</button>)}
   </li>)}
  </ul>}
  {error&&<small className="pay-error" role="alert">{error}</small>}
  {notice&&<small role="status">{notice}</small>}
 </div>;
}
