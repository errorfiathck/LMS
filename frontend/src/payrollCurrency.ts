// Payroll API requests explicitly use Rials. Never rescale a saved value in the UI.
export function payrollInputValue(key:string,value:FormDataEntryValue){
 if(key==='rewards')return JSON.parse(String(value));
 if(key==='working_days_override'||key==='leave_taken_override_minutes')return value===''?null:Number(value);
 return ['notes','penalty_reason','leave_override_reason'].includes(key)?value:Number(value);
}
