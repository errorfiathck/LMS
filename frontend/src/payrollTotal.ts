/** Sum saved Rial amounts as integer hundredths, without floating point drift. */
export function payrollTotal(amounts:readonly (string|number)[]):string|null {
 let sum=0n;
 for(const value of amounts){
  const match=String(value).match(/^(-?)(\d+)(?:\.(\d{1,2}))?$/);
  if(!match)return null;
  sum+=(match[1]?-1n:1n)*(BigInt(match[2])*100n+BigInt((match[3]||'').padEnd(2,'0')));
 }
 const absolute=sum<0n?-sum:sum;
 const whole=new Intl.NumberFormat('fa-IR').format(absolute/100n);
 const fraction=Number(absolute%100n);
 return (sum<0n?'−':'')+whole+(fraction?'٫'+String(fraction).padStart(2,'0').replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[Number(d)]):'');
}
