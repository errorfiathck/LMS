import assert from 'node:assert/strict';
import {test} from 'node:test';
import {overviewRoute,overviewDestinations,overviewManagement} from './.compiled/overviewNavigation.js';
test('every current overview metric has an explicit full-module destination',()=>{
 const keys=['teams','staff','personnel_files','payroll_records','attendance_records','asset_records','sales_records','profile_requests','sms_attention','users','assignments','scripts','completed','incomplete','unstarted','engagement','events','active_exams','exam_results','absences'];
 for(const key of keys){assert.equal(overviewRoute('#overview/'+key),key);assert.ok(overviewDestinations[key]);assert.equal(overviewManagement(key,{}),null);assert.ok(overviewManagement(key,{accounts:'read',[overviewDestinations[key].scope]:'read'}));}
});
test('unrecognized hashes and prototype keys never resolve into management',()=>{
 for(const hash of ['#staff','#admin-leave','#overview','#overview/__proto__','#overview/teams/1','#overview/teams?edit=1','#overview/UNKNOWN'])assert.equal(overviewRoute(hash),null);
 assert.equal(overviewManagement('teams',{reports:'write'}),null);
 assert.equal(overviewManagement('staff',{training:'write'}),null);
});
