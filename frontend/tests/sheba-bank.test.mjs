import{test}from'node:test';import assert from'node:assert/strict';import{shebaBank,normalizeSheba}from'./.compiled/shebaBank.js';
const banks={'018':'بانک تجارت','054':'بانک پارسیان'};
test('normalizes Persian, Arabic digits, bare digits, case and separators',()=>{
 const iban='IR160180000000147609313012';
 for(const input of[iban,iban.toLowerCase(),iban.slice(2),'IR16 0180-0000 0014 7609 3130 12',iban.replace(/\d/g,d=>'۰۱۲۳۴۵۶۷۸۹'[Number(d)]),iban.replace(/\d/g,d=>'٠١٢٣٤٥٦٧٨٩'[Number(d)])]){assert.equal(normalizeSheba(input),iban);assert.equal(shebaBank(input,banks).name,'بانک تجارت')}
});
test('rejects malformed and bad-checksum Shebas without guessing',()=>{
 for(const value of['IR170180000000147609313012','IR16','x','6037991234567890','DE160180000000147609313012'])assert.equal(shebaBank(value,banks).status,'invalid');
 assert.equal(shebaBank('',banks).status,'empty');assert.equal(shebaBank('IR160180000000147609313012',{}).status,'unknown');
});
