import {payrollAmountTone} from './payrollAmountTone';
export type PayrollPenalty = {
 id:string;
 title:string;
 reason:string;
 amount:string;
 date:string;
 late_minutes?:number|null;
};

const lateRate=46000;
const format=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const dateFormat=new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeZone:'Asia/Tehran'});

export function PayrollPenaltyInvoice({records,total,lateness=false}:{
 records:PayrollPenalty[];
 total?:string|number;
 lateness?:boolean;
}){
 const lines=new Map<string,{title:string;quantity:number;units:Set<number>;total:number;late:boolean}>();
 const included=lateness?records.filter(record=>record.late_minutes!=null&&Number(record.amount)>0):records;
 for(const record of included){
  const amount=Number(record.amount);
  const late=record.late_minutes!=null;
  const key=JSON.stringify([record.title,late]);
  const line=lines.get(key)??{title:record.title,quantity:0,units:new Set<number>(),total:0,late};
  line.quantity+=record.late_minutes??1;
  line.total+=amount;
  if(!late)line.units.add(amount);
  lines.set(key,line);
 }
 const sum=Array.from(lines.values()).reduce((value,line)=>value+line.total,0);
 const grandTotal=total==null?sum:Number(total);
 if(!lines.size&&grandTotal===0)return null;
 const undocumented=Math.round((grandTotal-sum)*100)/100;
 return <>
  <table className="pay-penalty-invoice">
   <caption>{lateness?'کسورات تأخیر':'ریز جرایم'} · ریال</caption>
   <thead><tr>{['نوع جریمه','تعداد','مبلغ واحد','مبلغ کل'].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
   <tbody>{Array.from(lines,([key,line])=>{
    const rates=[...line.units].sort((a,b)=>a-b);
    const unit=line.late?format.format(lateRate):rates.length===1?format.format(rates[0]):
     `${format.format(rates[0])} – ${format.format(rates[rates.length-1])}`;
    const adjusted=line.late&&line.total!==line.quantity*lateRate;
    return <tr key={key}>
     <th scope="row">{line.title}</th>
     <td>{format.format(line.quantity)}{line.late&&' دقیقه'}</td>
     <td className={payrollAmountTone(line.late?lateRate:line.total,'deduction')}>{unit}{adjusted&&<span aria-label="مبلغ ثبت‌شده با نرخ واحد متفاوت است"> *</span>}</td>
     <td className={payrollAmountTone(line.total,'deduction')}>{format.format(line.total)}</td>
    </tr>;
   })}{undocumented!==0&&<tr><th scope="row">اختلاف با مبلغ فیش صادرشده</th><td>—</td><td>—</td><td className={payrollAmountTone(undocumented,'deduction')}>{format.format(undocumented)}</td></tr>}</tbody>
   <tfoot>
    <tr><td colSpan={4}><div className="pay-invoice-total">
     <span>{lateness?'جمع تأخیر':'جمع کل جرایم'}</span>
     <strong dir="ltr" className={payrollAmountTone(grandTotal,'deduction')}>{format.format(grandTotal)}</strong>
    </div></td></tr>
   </tfoot>
  </table>
  {included.length>0&&<details className="pay-penalty-details">
   <summary>جزئیات{lateness?' تأخیر':' جرایم'}</summary>
   {included.map(record=><article key={record.id}>
    <strong>{record.title}</strong>
    <small>{dateFormat.format(new Date(record.date))} · <span className={payrollAmountTone(record.amount,'deduction')}>{format.format(Number(record.amount))} ریال</span></small>
    <p>{record.reason||'توضیحی ثبت نشده است.'}</p>
    {record.late_minutes!=null&&Number(record.amount)!==record.late_minutes*lateRate&&<small>* مبلغ ثبت‌شده برای {format.format(record.late_minutes)} دقیقه با نرخ واحد فوق متفاوت است.</small>}
   </article>)}
  </details>}
 </>;
}
