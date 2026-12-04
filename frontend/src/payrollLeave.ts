export function roundedPayrollMinutes(minutes:number){return Math.floor((minutes+15)/30)*30}

export function proratedLeaveMinutes(monthlyMinutes:number,paidDays:number,monthDays=30){
 if(paidDays>=monthDays)return monthlyMinutes;
 const step=monthDays*30;
 return Math.min(monthlyMinutes,Math.floor((monthlyMinutes*paidDays+step/2)/step)*30);
}

/** Apply the hourly rate to the rounded unused minutes, then round to hundredths of a rial. */
export function leaveBonusRials(allowance:number,used:number,hourlyRate:number|null):number|null{
 if(![allowance,used].every(Number.isSafeInteger)||allowance<0||used<0||hourlyRate===null||!Number.isFinite(hourlyRate)||hourlyRate<0)return null;
 const rateHundredths=Math.round(hourlyRate*100);
 if(!Number.isSafeInteger(rateHundredths))return null;
 const unused=Math.max(0,allowance-roundedPayrollMinutes(used));
 return Number((BigInt(unused)*BigInt(rateHundredths)+30n)/60n)/100;
}
