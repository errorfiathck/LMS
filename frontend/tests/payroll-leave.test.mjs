import assert from 'node:assert/strict';
import {test} from 'node:test';
import {leaveBonusRials,proratedLeaveMinutes} from './.compiled/payrollLeave.js';

test('the preview applies each hourly rate and rounds fractional rials half-up',()=>{
 for(const [rate,halfHour] of [[909397,454698.50],[930231,465115.50],[1020337,510168.50],[1068777,534388.50]]){
  assert.equal(leaveBonusRials(60,0,rate),rate);
  assert.equal(leaveBonusRials(30,0,rate),halfHour);
 }
 assert.equal(leaveBonusRials(1200,1500,909397),0);
 assert.equal(leaveBonusRials(1200,-1,909397),null);
 assert.equal(leaveBonusRials(1200,0,null),null);
});
test('rounded leave usage and prorated allowance still determine the eligible time',()=>{
 assert.equal(leaveBonusRials(1200,134,909397),16369146);
 assert.equal(leaveBonusRials(1200,135,909397),15914447.50);
 assert.equal(leaveBonusRials(1200,136,909397),15914447.50);
 assert.equal(proratedLeaveMinutes(1200,19),750);
 assert.equal(proratedLeaveMinutes(1200,0),0);
 assert.equal(proratedLeaveMinutes(1200,31),1200);
 assert.equal(leaveBonusRials(proratedLeaveMinutes(1200,19),60,909397),10458065.50);
});
