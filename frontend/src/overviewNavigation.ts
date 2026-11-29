export const overviewDestinations:Record<string,{scope:string;module:'teams'|'personnel'|'training'|'attendance'|'notifications'|'broadcasts';title:string}>={
 teams:{scope:'accounts',module:'teams',title:'مدیریت تیم‌ها'},
 staff:{scope:'accounts',module:'personnel',title:'پرسنل و پرونده‌ها'},
 personnel_files:{scope:'accounts',module:'personnel',title:'پرونده‌ها و تعهدات'},
 payroll_records:{scope:'accounts',module:'personnel',title:'حقوق و پرداخت‌ها'},
 asset_records:{scope:'accounts',module:'personnel',title:'اموال و دسترسی‌ها'},
 sales_records:{scope:'accounts',module:'personnel',title:'فروش و درآمد پرسنل'},
 attendance_records:{scope:'attendance',module:'attendance',title:'مدیریت حضور و مرخصی'},
 profile_requests:{scope:'accounts',module:'notifications',title:'بررسی درخواست‌های اصلاح'},
 sms_attention:{scope:'broadcasts',module:'broadcasts',title:'مدیریت پیام‌های گروهی'},
 ...Object.fromEntries(['users','assignments','scripts','completed','incomplete','unstarted','engagement','events','active_exams','exam_results','absences'].map(key=>[key,{scope:'training',module:'training' as const,title:'مدیریت اسکریپت‌ها و عملکرد اعضا'}])),
};
export function overviewRoute(hash:string){const match=/^#overview\/([a-z_]+)$/.exec(hash);return match&&Object.hasOwn(overviewDestinations,match[1])?match[1]:null}
export function overviewManagement(key:string,grants:Record<string,string>){if(key==='sms_attention'&&!grants.accounts)return null;const destination=overviewDestinations[key];return destination&&grants[destination.scope]?destination:null}
