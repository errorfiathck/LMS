import {PayrollReceipts,type PayrollReceipt} from './PayrollReceipts';
import {createPortal} from 'react-dom';
import {defaultPayrollColumns,payrollColumns,type PayrollColumns} from './payrollColumns';
import {payrollAmountTone} from './payrollAmountTone';
import {PayrollPenaltyInvoice,type PayrollPenalty} from './PayrollPenaltyInvoice';
import {roundedPayrollMinutes} from './payrollLeave';
import {PayrollDeductions,shortfallEstimate} from './PayrollDeductions';
import {PayrollTableRewards} from './PayrollTableRewards';
import React from 'react';
import {payrollTotal} from './payrollTotal';
import {MoneyInput} from './MoneyInput';
import {FineManagement} from './FineManagement';
import {PayrollPaidAdjustment} from './PayrollPaidAdjustment';
import './payroll-table.css';
type Person={id:number;name:string;phone:string;teams:string[];payment_status:string};
type Detail={leave_bonus_override_rials?:number;shortfall_override_rials?:number;calculation_policy?:{minimum_sales:number;shortfall_hourly:number};paid_adjustment_revision?:number;post_payment_difference?:string;effective_leave_allowance_minutes:number;unused_leave_minutes:number;leave_bonus:string|number;first_month?:boolean;insurance_waived?:boolean;employer_insurance?:number|string;commission:string|number;commission_band?:string;settled_commission_review?:{policy_amount:string;issued_minus_policy:string};effective_base_salary:string|number;work_shortfall_deduction:string;marital_allowance?:string|number;child_allowance?:string|number;marital_allowance_adjustment?:number|string;rewards:{title:string;amount:number}[]|null;extra_bonus:number;revision:number;saved:boolean;insurance_deduction:number;penalties:string;penalty_records:PayrollPenalty[];work_shortfall_billed_minutes?:number;used_leave_billed_minutes?:number;used_leave_minutes:number;automatic_used_leave_minutes:number;work_shortfall_minutes:number;late_with_leave:number;late_without_leave:number;paid_days:number;working_days_override:number|null;ai_sales:number;trading_sales:number;base_salary:number;total_sales:number;total_salary:string;iban:string;bank_name:string;leave_taken_override_minutes:number|null;leave_override_reason:string};
export type PayrollTablePerson=Person&Detail&{payment?:{payment_status:string;iban:string;bank_name:string;receipts:PayrollReceipt[]}};
const money=(n:number|string)=>new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2}).format(Number(n));
const csrf=()=>decodeURIComponent(document.cookie.split('; ').find(v=>v.startsWith('csrftoken='))?.slice(10)||'');
async function request(url:string,init?:RequestInit){const r=await fetch(url,{credentials:'include',signal:AbortSignal.timeout(30000),...init});const d=await r.json();if(!r.ok)throw Error(d.detail||Object.values(d).flat().map(value=>typeof value==='object'&&value!==null?Object.values(value).flat().join(' '):value).join(' '));return d}
export function PayrollTable({people,period,canEdit,onOpen,columns=defaultPayrollColumns}:{people:PayrollTablePerson[];columns?:PayrollColumns;period:string;canEdit:boolean;onOpen:(id:number)=>void}){
 const [updates,Updates]=React.useState<Record<number,{source:PayrollTablePerson;amount:string}>>({});
 const region=React.useRef<HTMLDivElement>(null);
 const slider=React.useRef<HTMLInputElement>(null);
 const regionId=React.useId();
 const [hasOverflow,setHasOverflow]=React.useState(false);

 React.useLayoutEffect(()=>{
  const viewport=region.current!;
  const control=slider.current!;
  const syncPosition=()=>{control.value=String(Math.max(0,Math.round(-viewport.scrollLeft)))};
  const measure=()=>{
   const maximum=Math.max(0,viewport.scrollWidth-viewport.clientWidth);
   control.max=String(maximum);
   control.style.setProperty('--pay-scroll-thumb',`${100*viewport.clientWidth/Math.max(1,viewport.scrollWidth)}%`);
   setHasOverflow(maximum>0);
   syncPosition();
  };
  const observer=new ResizeObserver(measure);
  observer.observe(viewport);
  if(viewport.firstElementChild)observer.observe(viewport.firstElementChild);
  viewport.addEventListener('scroll',syncPosition,{passive:true});
  measure();
  return ()=>{
   observer.disconnect();
   viewport.removeEventListener('scroll',syncPosition);
  };
 },[]);

 const total=payrollTotal(people.map(p=>updates[p.id]?.source===p?updates[p.id].amount:p.total_salary));
 return <><div className="pay-table-scroll-frame">
 <div id={regionId} ref={region} dir="rtl" className="pay-table-region" role="region" aria-label="جدول کاربرگ حقوق ماهانه" tabIndex={0}><table className="pay-ledger" data-hidden-columns={columns.hidden.join(' ')} role="table"><caption>کاربرگ ماه {period} · تمام مبالغ به ریال</caption><thead role="rowgroup"><tr role="row"> {payrollColumns.map((label,index)=><th scope="col" role="columnheader" key={label}>{columns.labels[index]||label}</th>)}</tr></thead><tbody role="rowgroup">{people.map(p=><PayrollTableRow key={p.id+period} person={p} period={period} canEdit={canEdit} onAmount={amount=>Updates(v=>({...v,[p.id]:{source:p,amount}}))} onOpen={()=>onOpen(p.id)}/>)}</tbody></table></div>
 <label className="pay-column-scroll" hidden={!hasOverflow}>
  <span>پیمایش افقی جدول</span>
  <input ref={slider} type="range" dir="rtl" min={0} max={0} defaultValue={0} aria-controls={regionId}
   onChange={e=>{region.current!.scrollLeft=-e.currentTarget.valueAsNumber}}
   onKeyDown={e=>{
    if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
    e.preventDefault();
    region.current!.scrollLeft+=e.key==='ArrowLeft'?-48:48;
   }}/>
 </label>
 </div><footer className="pay-list-total" aria-label="جمع حقوق فهرست"><div><span className="pay-total-icon" aria-hidden="true">Σ</span><div><h3>جمع خالص حقوق فهرست</h3><p>{money(people.length)} نفر · ماه {period} · مطابق فیلترهای فعلی</p></div></div><div className="pay-total-value" role="status" aria-live="polite"><strong>{total??'—'}</strong><span>ریال</span></div><small>{total===null?'محاسبه جمع ممکن نیست؛ اطلاعات فهرست را بازخوانی کنید.':'مجموع آخرین مبالغ ذخیره‌شده؛ تغییرات ذخیره‌نشده در جمع منظور نمی‌شوند. این مبلغ، وضعیت واریز را نشان نمی‌دهد.'}</small></footer></>
}
function PayrollTableRow({person:p,period,canEdit,onOpen,onAmount}:{person:PayrollTablePerson;period:string;canEdit:boolean;onOpen:()=>void;onAmount:(amount:string)=>void}){
 const[d,D]=React.useState<Detail>(p),[payment,Payment]=React.useState(p.payment),[error,E]=React.useState(''),[notice,N]=React.useState(''),[open,O]=React.useState(false),[busy,B]=React.useState(false);
 React.useEffect(()=>{D(p);Payment(p.payment);Dirty(false);setPaidRewardsDirty(false)},[p]);
 const update=(value:Detail)=>{D(value);onAmount(value.total_salary)};
 const url=`/api/admin/personnel/payroll/${p.id}/?month=${period}&currency=rial`,room=`/api/admin/personnel/payroll/${p.id}/payment/?month=${period}`;
 const formId=React.useId();
 const paidRewardsFormId=React.useId();
 const [paidRewardsDirty,setPaidRewardsDirty]=React.useState(false);
 const [shortfall,Shortfall]=React.useState(p.work_shortfall_minutes);
 React.useEffect(()=>Shortfall(d.work_shortfall_minutes),[d.revision,d.work_shortfall_minutes]);
 const [dirty,Dirty]=React.useState(false);
 async function reload(){try{const data=await request(url);update(data);Dirty(false);if(data.saved)Payment(await request(room))}catch(e){E((e as Error).message)}}
 const locked=p.payment_status==='completed'||payment?.payment_status==='completed';
 const editable=canEdit&&!locked&&!busy;
 async function save(e:React.FormEvent<HTMLFormElement>){e.preventDefault();if(!d||busy)return;const form=e.currentTarget;if(!form.reportValidity())return;const f=new FormData(form);const body:Record<string,unknown>={revision:d.revision};for(const k of ['base_salary','ai_sales','trading_sales','work_shortfall_minutes','additional_penalty','leave_taken_override_minutes','working_days_override']){const raw=f.get(k);body[k]=raw===''?null:Number(raw)}for(const key of ['leave_bonus_override_rials','shortfall_override_rials']){const raw=f.get(key);if(raw!==null)body[key]=raw===''?null:Number(raw)}body.rewards=JSON.parse(String(f.get('rewards')||'[]'));body.penalty_reason=f.get('penalty_reason');body.leave_override_reason=f.get('leave_override_reason');B(true);E('');N('');try{const result=await request(url,{method:'PATCH',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify(body)});update(result);Dirty(false);N('کاربرگ ذخیره شد؛ محاسبات به‌روز شدند.')}catch(e){E((e as Error).message)}finally{B(false)}}
 async function savePaidAdjustment(data:Record<string,unknown>){
  if(busy)return false;
  B(true);E('');N('');
  try{
   const result=await request(url,{method:'PATCH',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify({paid_adjustment:data})});
   update(result);
   setPaidRewardsDirty(false);
   N('فیش اصلاحی صادر شد. رسید پرداخت قبلی حفظ شد.');
   return true;
  }catch(error){E((error as Error).message);return false}
  finally{B(false)}
 }
 async function updateReceipts(receipts:PayrollReceipt[]){
  Payment(old=>({payment_status:old?.payment_status??p.payment_status,iban:old?.iban??d.iban,bank_name:old?.bank_name??d.bank_name,receipts}));
  if(!d.saved)await reload();
 }
 const documentBase=`/api/admin/personnel/payroll/${p.id}/payment`;
 const monthQuery=`?month=${encodeURIComponent(period)}`;
 // Use the same work amount and paid days shown in the row, including settled payments.
 const dailyWorkPay=d.paid_days>0?Number(d.effective_base_salary)/d.paid_days:NaN;
 const shortfallAmount=locked||d.shortfall_override_rials!=null?d.work_shortfall_deduction:Number.isInteger(shortfall)&&shortfall>=0&&shortfall<=44640?shortfallEstimate(shortfall,d.calculation_policy?.shortfall_hourly):null;
 const amount=(name:'base_salary'|'ai_sales'|'trading_sales'|'additional_penalty',label:string)=><label>{label}<MoneyInput key={name+d.revision} name={name} form={formId} disabled={!editable} payrollKind={name==='base_salary'?'earning':name==='additional_penalty'?'deduction':undefined} value={name==='additional_penalty'?0:Number(d[name])} onValue={()=>Dirty(true)}/></label>;
 const overrideAmount=(name:'leave_bonus_override_rials'|'shortfall_override_rials',label:string)=><label>{label}<input key={name+d.revision} form={formId} name={name} disabled={!editable} type="number" inputMode="numeric" min={0} max={10000000000000} step={1} defaultValue={d[name]??''} placeholder="خالی = محاسبه خودکار" onChange={()=>Dirty(true)}/></label>;
 const count=(name:'working_days_override'|'leave_taken_override_minutes'|'work_shortfall_minutes',label:string,max:number,placeholder?:string)=><label>{label}<input key={name+d.revision} form={formId} name={name} disabled={!editable} type="number" min={0} max={max} step={1} defaultValue={d[name]??''} placeholder={placeholder} onChange={e=>{Dirty(true);if(name==='work_shortfall_minutes')Shortfall(e.currentTarget.valueAsNumber)}}/></label>;
 return <><tr role="row" className={dirty||paidRewardsDirty?'pay-row-open':''}><th scope="row" role="rowheader" className="pay-personnel-cell"><button type="button" className="pay-name-link" onClick={onOpen}>{p.name}</button>{d.first_month&&<span className="pay-first-month">ماه اول همکاری</span>}<small>{p.teams.join('، ')||'بدون تیم'}</small><small dir="ltr">{p.phone}</small><span className={'pay-table-status '+(locked?'completed':'')}>{locked?'پرداخت تکمیل‌شده':d.saved?'در حال انجام':'شروع‌نشده'}</span>{amount('base_salary','حقوق پایه')}<form id={formId} onSubmit={save}><button className="pay-row-save" disabled={!editable||!dirty} type="submit">{busy?'در حال ذخیره…':dirty?'✓ ذخیره ردیف':'ذخیره‌شده'}</button></form></th><td role="cell"><strong className={'pay-column-total '+payrollAmountTone(d.insurance_deduction,'deduction')} dir="ltr">{money(d.insurance_deduction)}</strong><small>{d.first_month?'معافیت ماه اول':Number(d.employer_insurance)>0?'پرداخت آکادمی · '+money(Number(d.employer_insurance))+' ریال':d.insurance_waived?'بدون کسر':'متناسب با '+money(d.paid_days)+' روز کارکرد'}</small></td><td role="cell"><PayrollPenaltyInvoice records={d.penalty_records} total={d.penalties}/><button type="button" disabled={dirty||paidRewardsDirty||busy} onClick={()=>O(true)}>مدیریت جرایم</button>{canEdit&&!locked&&<details onInvalidCapture={e=>{e.currentTarget.open=true}}><summary>افزودن جریمه</summary>{amount('additional_penalty','جریمه جدید · ریال')}<input key={'reason'+d.revision} form={formId} name="penalty_reason" disabled={!editable} aria-label="علت جریمه جدید" placeholder="علت جریمه جدید" maxLength={2000} onChange={()=>Dirty(true)}/></details>}</td><td role="cell"><small>مجاز: {money(d.effective_leave_allowance_minutes/60)} ساعت</small><small>استفاده‌شده: {money((d.used_leave_billed_minutes??d.used_leave_minutes)/60)} · مانده: {money(d.unused_leave_minutes/60)} ساعت</small><small>پاداش مانده</small><strong className={'pay-column-total '+payrollAmountTone(d.leave_bonus,'earning')}>{money(d.leave_bonus)} ریال</strong>{locked?(canEdit&&d.paid_adjustment_revision!=null&&<PayrollPaidAdjustment revision={d.paid_adjustment_revision} amounts={d} disabled={busy||paidRewardsDirty} leave={{used:d.used_leave_minutes,shortfall:d.work_shortfall_minutes,automatic:d.automatic_used_leave_minutes}} onSave={savePaidAdjustment}/>):<details className="pay-leave-edit" onInvalidCapture={e=>{e.currentTarget.open=true}}><summary>اصلاح مرخصی و کسر کار</summary><small>برای اصلاح مبلغ، از کادرهای ریالی استفاده کنید. کادرهای دقیقه فقط برای مدت زمان‌اند.</small>{count('leave_taken_override_minutes','مرخصی استفاده‌شده · دقیقه',44640,'خالی = خودکار')}<input key={'leave-reason'+d.revision} form={formId} name="leave_override_reason" disabled={!editable} placeholder="علت اصلاح مرخصی" maxLength={2000} defaultValue={d.leave_override_reason} onChange={()=>Dirty(true)}/>{count('work_shortfall_minutes','کسر کار · دقیقه',44640)}{overrideAmount('leave_bonus_override_rials','پاداش مرخصی · ریال')}{overrideAmount('shortfall_override_rials','مبلغ کسر کار · ریال')}</details>}<div className="pay-shortfall-estimate"><small>کسر کار · {Number.isInteger(shortfall)?money((locked?d.work_shortfall_billed_minutes??shortfall:roundedPayrollMinutes(shortfall))/60):'—'} ساعت {dirty?'· برآورد تا ذخیره':''}</small><strong className={payrollAmountTone(shortfallAmount??0,'deduction')}>{shortfallAmount===null?'—':money(shortfallAmount)} ریال</strong><small>{locked?'مبلغ آخرین فیش صادرشده':'هر ساعت: '+money(d.calculation_policy?.shortfall_hourly??907500)+' ریال'}</small></div></td><td role="cell"><span>با مجوز: {money(d.late_with_leave)}</span><small>بدون مجوز: {money(d.late_without_leave)}</small><PayrollPenaltyInvoice records={d.penalty_records} lateness/></td><td role="cell"><strong className="pay-column-total">{money(d.paid_days)} روز</strong><small>مبلغ کارکرد</small><strong className={'pay-column-total '+payrollAmountTone(d.effective_base_salary,'earning')}>{money(d.effective_base_salary)} ریال</strong>{Number.isFinite(dailyWorkPay)&&<small>روزانه: <span className={payrollAmountTone(dailyWorkPay,'earning')}>{money(dailyWorkPay)} ریال</span></small>}{count('working_days_override','اصلاح کارکرد',31,'خالی = خودکار')}</td><td role="cell"><strong className="pay-column-total" dir="ltr">{money(d.total_sales)}</strong>{locked&&canEdit&&d.paid_adjustment_revision!=null?<><small>هوش مصنوعی · {money(d.ai_sales)} ریال</small><small>تریدینگ · {money(d.trading_sales)} ریال</small><PayrollPaidAdjustment sales revision={d.paid_adjustment_revision} amounts={d} disabled={busy||paidRewardsDirty} onSave={savePaidAdjustment}/></>:<>{amount('ai_sales','هوش مصنوعی')}{amount('trading_sales','تریدینگ')}</>}<div className="pay-commission-summary"><small>{locked?'پورسانت ثبت‌شده در پرداخت':'پورسانت فروش · آخرین ذخیره'}</small><strong className={payrollAmountTone(d.commission,'earning')}>{money(d.commission)} ریال</strong>{d.commission_band==='below_50m'&&!d.first_month&&Number(d.commission)===0&&<small>فروش {money(Number(d.total_sales)/10)} تومان · حداقل فروش مشمول پورسانت {money((d.calculation_policy?.minimum_sales??500000000)/10)} تومان</small>}{d.settled_commission_review&&<><small>پورسانت طبق ضوابط فروش</small><strong className={payrollAmountTone(d.settled_commission_review.policy_amount,'earning')}>{money(d.settled_commission_review.policy_amount)} ریال</strong><small>{Number(d.settled_commission_review.issued_minus_policy)>0?'مازاد در پرداخت':'کسری در پرداخت'} · {money(Math.abs(Number(d.settled_commission_review.issued_minus_policy)))} ریال</small></>}</div></td><td role="cell"><PayrollTableRewards key={d.paid_adjustment_revision??d.revision} initial={d.rewards} legacy={Number(d.extra_bonus)} form={locked?paidRewardsFormId:formId} disabled={locked?(!canEdit||busy||d.paid_adjustment_revision==null):!editable} onDirty={locked?()=>setPaidRewardsDirty(true):()=>Dirty(true)} onPaidSave={locked&&canEdit&&d.paid_adjustment_revision!=null?(rewards,reason)=>void savePaidAdjustment({rewards,reason,payment_revision:d.paid_adjustment_revision}):undefined} onPaidCancel={()=>setPaidRewardsDirty(false)}/>{canEdit&&locked&&d.paid_adjustment_revision!=null&&<PayrollPaidAdjustment revision={d.paid_adjustment_revision} amounts={d} disabled={busy||paidRewardsDirty} onSave={savePaidAdjustment}/>}</td><td role="cell" className="pay-table-net">{d.marital_allowance!=null&&d.child_allowance!=null&&<div className="pay-family-allowances">
 <small>مزایای خانوادگی · {money(d.paid_days)} روز کارکرد</small>
 <small>حق تأهل · <span className={payrollAmountTone(d.marital_allowance,'earning')}>{money(d.marital_allowance)} ریال</span></small>
 <small>حق اولاد · <span className={payrollAmountTone(d.child_allowance,'earning')}>{money(d.child_allowance)} ریال</span></small>
</div>}<PayrollDeductions values={d}/><div className="pay-net-payable"><small>مبلغ خالص قابل پرداخت</small><strong className={'pay-column-total '+payrollAmountTone(d.total_salary,'earning')} dir="ltr">{money(d.total_salary)}</strong>{d.post_payment_difference!=null&&<small>اختلاف با خالص ثبت‌شدهٔ پرداخت · {money(d.post_payment_difference)} ریال</small>}</div></td><td role="cell" className="pay-table-iban"><button className="pay-copy-iban" disabled={!(payment?.iban||d.iban)} onClick={async()=>{try{await navigator.clipboard.writeText(payment?.iban||d.iban);N('شماره شبا کپی شد.')}catch{E('کپی انجام نشد؛ شماره شبا را انتخاب و کپی کنید.')}}} title="کپی شماره شبا"><span dir="ltr">{payment?.iban||d.iban||'ثبت نشده'}</span></button></td><td role="cell" className="pay-table-bank">{payment?.bank_name||d.bank_name||'—'}</td><td role="cell"><div className="pay-table-actions">
 <a className="pay-payslip-link" href={`${documentBase}/generated/${monthQuery}&version=management`} target="_blank" rel="noopener noreferrer">فیش مدیریت ↗</a>
 <a className="pay-payslip-link" href={`${documentBase}/generated/${monthQuery}&version=employee`} target="_blank" rel="noopener noreferrer">فیش پرسنل ↗</a>
 {!d.saved&&<small>پیش‌نمایش ماه</small>}
 </div></td><td role="cell"><div className="pay-table-actions">
 <PayrollReceipts endpoint={`${documentBase}/receipts/${monthQuery}`} receipts={payment?.receipts??[]} canEdit={canEdit} disabled={busy||dirty||paidRewardsDirty} onChange={updateReceipts} onBusy={B}/>
 {dirty&&<small>تغییرات این ردیف ذخیره نشده است.</small>}</div></td></tr>{(error||notice)&&<tr><td colSpan={13}><div role={error?'alert':'status'} className={error?'pay-error':'pay-success'}>{error||notice}{error&&<button type="button" disabled={busy} onClick={()=>{if(!dirty||confirm('تغییرات ذخیره‌نشده کنار گذاشته شود؟')){E('');void reload()}}}>بازخوانی</button>}</div></td></tr>}{open&&createPortal(<dialog className="pay-fine-dialog" dir="rtl" aria-label="مدیریت جرایم" ref={element=>{if(element&&!element.open)element.showModal()}} onClose={()=>O(false)}>
 <header><strong>{p.name}</strong><button type="button" aria-label="بستن مدیریت جرایم" onClick={()=>O(false)}>×</button></header>
 <FineManagement user={p.id} month={period} rows={d.penalty_records} canEdit={canEdit&&!busy&&!dirty&&!paidRewardsDirty} onChanged={reload}/>
 </dialog>,document.body)}</>
}
