export const payrollColumns = [
 'نام و پرونده مالی','حق بیمه','جرایم · علت و مبلغ','مرخصی مجاز / غیرمجاز','تأخیر',
 'روزهای کارکرد','حجم فروش','پاداش‌ها','حقوق نهایی','شماره شبا · کپی','بانک',
 'فیش حقوقی · چاپ / PDF','رسید پرداخت و عملیات',
] as const;
export type PayrollColumns = {labels: Record<number,string>; hidden:number[]};
export const defaultPayrollColumns:PayrollColumns = {labels:{},hidden:[]};
const storageKey='payroll.columns.v1';
export function loadPayrollColumns():PayrollColumns{
 try{
  const saved=JSON.parse(localStorage.getItem(storageKey)??'null');
  if(!saved)return defaultPayrollColumns;
  return {
   labels:Object.fromEntries(payrollColumns.map((_,i)=>[i,typeof saved.labels?.[i]==='string'?saved.labels[i].trim().slice(0,70):''])),
   hidden:Array.isArray(saved.hidden)?saved.hidden.filter((i:unknown)=>Number.isInteger(i)&&Number(i)>0&&Number(i)<payrollColumns.length):[],
  };
 }catch{return defaultPayrollColumns}
}
export function savePayrollColumns(columns:PayrollColumns){localStorage.setItem(storageKey,JSON.stringify(columns))}
