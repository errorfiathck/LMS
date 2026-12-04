import {payrollAmountTone} from './payrollAmountTone';
import {roundedPayrollMinutes} from './payrollLeave';
type Values={work_shortfall_minutes:number;work_shortfall_billed_minutes?:number;used_leave_billed_minutes?:number;work_shortfall_deduction:number|string;insurance_deduction:number|string;penalties:number|string;marital_allowance_adjustment?:number|string};
const money=(n:number|string)=>new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2}).format(Number(n));
export function PayrollDeductions({values:d}:{values:Values}){
 const rows:[string,number][]=[['کسر کار · '+money((d.work_shortfall_billed_minutes??d.work_shortfall_minutes)/60)+' ساعت',Number(d.work_shortfall_deduction)],['حق بیمه',Number(d.insurance_deduction)],['جرایم',Number(d.penalties)]];
 if(Number(d.marital_allowance_adjustment||0)>0)rows.push(['عدم تعلق حق تأهل',Number(d.marital_allowance_adjustment)]);
 const total=rows.reduce((sum,[,value])=>sum+value,0);
 return <section className="pay-table-deductions" aria-label="ریز کسورات حقوق"><small>کسورات آخرین ذخیره · ریال</small><dl>{rows.map(([label,value])=><div key={label}><dt>{label}</dt><dd className={payrollAmountTone(value,'deduction')}>{money(value)}</dd></div>)}<div className="pay-deductions-total"><dt>جمع کسورات</dt><dd dir="ltr" className={payrollAmountTone(total,'deduction')}>{money(total)}</dd></div></dl></section>
}
export function shortfallEstimate(minutes:number, hourlyRate=907500){return roundedPayrollMinutes(minutes)*hourlyRate/60}
