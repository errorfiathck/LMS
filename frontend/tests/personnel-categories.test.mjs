import {test} from 'node:test';import assert from 'node:assert/strict';
import {personnelCategories,visiblePersonnelCategories,personnelScope} from './.compiled/personnelCategories.js';
test('every record kind belongs to one category with the correct permission scope',()=>{
    const kinds=personnelCategories.flatMap(c=>c.kinds);
    assert.deepEqual(kinds.sort(), [
        'agreement', 'attendance', 'chair', 'check', 'contract', 'desk',
        'instagram', 'leave', 'payment', 'payslip', 'penalty', 'phone',
        'promissory', 'receipt', 'salary', 'sale', 'sim', 'tardiness',
    ]);
    assert.equal(personnelScope('salary'),'payroll');assert.equal(personnelScope('instagram'),'assets');assert.equal(personnelScope('leave'),'attendance');assert.equal(personnelScope('penalty'),'personnel');assert.equal(personnelScope('sale'),'sales');
});
test('navigation hides forbidden categories and reserves admin access for superusers',()=>{
    assert.deepEqual(visiblePersonnelCategories({},false),[]);
    assert.deepEqual(visiblePersonnelCategories({accounts:'read',payroll:'read'},false).map(c=>c.id),['team','payroll']);
    assert.deepEqual(visiblePersonnelCategories({personnel:'write'},false).map(c=>c.id),['documents','penalties']);
    assert.deepEqual(visiblePersonnelCategories({accounts:'write'},true).map(c=>c.id),['team','access']);
});
