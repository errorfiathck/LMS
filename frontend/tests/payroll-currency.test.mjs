import assert from 'node:assert/strict';
import {test} from 'node:test';
import {payrollInputValue} from './.compiled/payrollCurrency.js';
test('Rial payroll payloads are never divided or multiplied on save',()=>{
 for(const [key,value]of Object.entries({base_salary:223225500,additional_penalty:2500000,leave_day_bonus:5510000,ai_sales:1500000000,trading_sales:500000000,extra_bonus:70000000})){
  const saved=payrollInputValue(key,String(value));assert.equal(saved,value);assert.equal(payrollInputValue(key,String(saved)),value);
 }
 assert.equal(payrollInputValue('notes','یادداشت'),'یادداشت');
});
test('leave override preserves zero, minutes, reason and automatic null',()=>{
 assert.equal(payrollInputValue('leave_taken_override_minutes',''),null);
 assert.equal(payrollInputValue('leave_taken_override_minutes','0'),0);
 assert.equal(payrollInputValue('leave_taken_override_minutes','240'),240);
 assert.equal(payrollInputValue('leave_override_reason','اصلاح ماهانه'),'اصلاح ماهانه');
});
