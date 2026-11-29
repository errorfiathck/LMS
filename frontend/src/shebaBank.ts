export function normalizeSheba(value:string):string{
 const digits=value.replace(/[۰-۹]/g,c=>String(c.charCodeAt(0)-1776)).replace(/[٠-٩]/g,c=>String(c.charCodeAt(0)-1632)).replace(/[\s-]+/g,'').toUpperCase();
 return /^\d{24}$/.test(digits)?'IR'+digits:digits;
}
export function shebaBank(value:string,banks:Record<string,string>){
 const iban=normalizeSheba(value);
 if(!iban)return {iban,name:'',code:'',status:'empty'};
 if(!/^IR\d{24}$/.test(iban)||Number(iban.slice(2,4))<2||Number(iban.slice(2,4))>98||BigInt(iban.slice(4)+'1827'+iban.slice(2,4))%97n!==1n)return {iban,name:'',code:'',status:'invalid'};
 const code=iban.slice(4,7);return {iban,code,name:banks[code]||'',status:banks[code]?'known':'unknown'};
}
