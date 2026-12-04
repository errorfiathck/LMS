import {PersonnelSuspension} from './PersonnelSuspension';
import {MemberScriptSettingsButton} from './MemberScriptSettings';
import {TrainingTimeReport} from './TrainingMonitor';
import {MemberPagination,useMemberPageSize} from './MemberPagination';
import {RegistrationDateEditor} from './RegistrationDateEditor';
import {RegistrationDateFilter,newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './activity-history.css';
import React from 'react';
import {MemberBulkActions} from './MemberBulkActions';
import {PersonalFields,ProfileEditor,cleanProfileForm} from './Profile';
import {createPortal} from 'react-dom';
import {numeric} from './Login';
import './accounts.css';
import {PersonnelToolbar, PersonnelProfile, usePersonnelAccess} from './Personnel';

type User={teams?:{id:number;name:string}[];team?:{id:number;name:string}|null;id:number;username:string;phone_number:string;first_name:string;last_name:string;is_staff:boolean;is_superuser:boolean;is_active:boolean;last_login:string|null;date_joined:string};
type Activity={daily_target?:{day:string;target_stage:number;completed:number;result:string;fine_tomans:number}|null;id:number;source:'learning'|'account';action:string;created_at:string;resource_title:string|null;script_title:string|null;active_seconds:number;position_seconds:number|null;assignment_key:string;resource_kind:string};
type Script={archived_at?:string|null;outcome?:string;ended_at?:string|null;result_snapshot?:{attempts?:{id:number;resource_id:string;created_at:string;score:number;pass_percent:number;passed:boolean;answers?:(number|null)[]}[]};assignment_id:string;title:string;published:boolean;assigned_at:string;rating:string;score:number;completed_percent:number;engaged_seconds:number;penalty?:{amount_tomans:number;created_at:string}|null;resources:{id:string;title:string;kind:string;state:string;engaged_seconds:number;page_seconds:number;quiz_score:number|null;failed_attempts?:number;completed_at:string|null}[]};
type Profile={suspension?:{at:string|null;estimated:boolean};quiz_attempts?:{id:string;script_title:string;resource_title:string;started_at:string;finished_at:string|null;reason:string;score:number|null;passed:boolean;correct:number;wrong:number;unanswered:number;failure_number:number;penalty_tomans:number}[];user:User;summary:{assigned:number;completed:number;engaged_seconds:number;page_seconds:number;score:number|null;rating:string|null;last_activity:string|null;activity_count:number};scripts:Script[];recent_activity:Activity[];permissions:{can_edit:boolean;can_delete:boolean;is_self:boolean}};
type Page<T>={count:number;next:string|null;previous:string|null;results:T[]};
const fa=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const fullName=(u:User)=>`${u.first_name} ${u.last_name}`.trim()||'عضو بدون نام';
const phone=(u:User)=>u.phone_number.startsWith('+98')?'0'+u.phone_number.slice(3):u.phone_number;
const initials=(u:User)=>[u.first_name,u.last_name].filter(Boolean).map(s=>s[0]).join('')||'#';
const role=(u:User)=>u.is_superuser?'مدیر ارشد':u.is_staff?'مدیر سامانه':'عضو تیم';
const date=(value:string|null,short=false)=>value?new Intl.DateTimeFormat('fa-IR',short?{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}:{year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(value)):'هنوز ثبت نشده';
const eventDate=(value:string)=>new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(new Date(value));
const seconds=(value:number)=>value>=3600?`${fa.format(Math.floor(value/3600))} ساعت و ${fa.format(Math.floor(value%3600/60))} دقیقه`:value>=60?`${fa.format(Math.floor(value/60))} دقیقه و ${fa.format(Math.floor(value%60))} ثانیه`:`${fa.format(Math.floor(value))} ثانیه`;
const ratings:Record<string,string>={excellent:'عالی',good:'خوب',bad:'ضعیف',very_bad:'بسیار ضعیف'};
const stateLabels:Record<string,string>={failed:'مردود؛ پایان آزمون',stopped:'متوقف‌شده',completed:'تکمیل‌شده',in_progress:'در حال انجام',available:'آماده شروع',locked:'قفل‌شده'};
const kindLabels:Record<string,string>={text:'متن',video:'ویدیو',audio:'صوت',document:'سند',image:'تصویر',test:'آزمون',collection:'مرحله چندمنبعی'};
const actions:Record<string,string>={daily_target_review:'بررسی هدف روزانه اسکریپت',note_taking:'یادداشت‌برداری (تشخیص الگو)',audio_pause_resumed:'ادامه صوت پس از توقف',frequent_pauses:'توقف‌های مکرر (سابقه)',break_warning:'هشدار سهمیه استراحت',password_login:'ورود با گذرواژه',password_changed:'تغییر گذرواژه',password_reset:'بازیابی گذرواژه',script_archived:'حذف اسکریپت با حفظ سوابق',quiz_archived:'توقف آزمون با حذف اسکریپت (بدون جریمه)',script_restored:'بازیابی اسکریپت',step_update_exempted:'معافیت از بازآزمون',quiz_interrupted:'توقف آزمون پس از قطع ارتباط',quiz_resumed:'ادامه آزمون پس از قطع ارتباط',quiz_absence:'پایان آزمون پس از اتمام مهلت بازگشت',quiz_away:'شروع مهلت بازگشت به آزمون',quiz_returned:'بازگشت به آزمون در مهلت مجاز',quiz_started:'شروع آزمون زمان‌دار',quiz_cheating:'ابطال آزمون به دلیل ترک صفحه / تقلب',quiz_timeout:'پایان خودکار زمان آزمون',script_restarted:'شروع دوباره آموزش پس از مردودی',team_membership_changed:'تغییر تیم',team_deleted:'حذف تیم',team_saved:'ذخیره تیم',admin_access_changed:'تغییر مجوز مدیریت',personnel_record_created:'ثبت سابقه پرسنلی',personnel_record_updated:'ویرایش سابقه پرسنلی',personnel_record_archived:'بایگانی سابقه پرسنلی',personnel_attachment_added:'افزودن سند پرسنلی',personnel_attachment_viewed:'مشاهده سند پرسنلی',personnel_asset_transferred:'انتقال دارایی یا دسترسی',open:'بازکردن مرحله',close:'بستن مرحله',heartbeat:'ثبت زمان تعامل',path_acknowledged:'تأیید راهنمای مسیر',penalty_applied:'ثبت جریمه آزمون',play:'شروع پخش',playing:'پخش فعال',pause:'توقف پخش',seek:'جابجایی در پخش',ended:'پایان پخش',waiting:'در انتظار بارگذاری',ratechange:'تغییر سرعت پخش',visibility_hidden:'خروج از صفحه فعال',visibility_visible:'بازگشت به صفحه',skip:'عبور از آموزش با تأیید کاربر',complete:'تکمیل مرحله',complete_denied:'زمان کافی برای تکمیل ثبت نشد',quiz_passed:'قبولی در آزمون',script_failed:'پایان مسیر پس از دو تلاش ناموفق',script_admin_complete:'ثبت تکمیل مسیر به‌دست مدیر',script_completed:'پایان موفق مسیر',quiz_failed:'تلاش ناموفق در آزمون',answer:'ذخیره پاسخ آزمون',download:'دریافت منبع',otp_login:'ورود به حساب',otp_sms_failed:'ناموفق بودن ارسال کد ورود',phone_account_created:'ساخت حساب کاربری',account_updated:'ویرایش اطلاعات حساب',account_deleted:'حذف حساب',script_assigned:'تخصیص مسیر آموزشی',library_file_imported:'افزودن فایل از سرور دانلود',library_file_uploaded:'بارگذاری فایل در کتابخانه',library_file_deleted:'حذف فایل از کتابخانه',script_created:'ساخت اسکریپت',script_updated:'ویرایش اسکریپت',script_deleted:'حذف اسکریپت',script_cloned:'ساخت نسخه جدید اسکریپت',script_resource_updated:'ویرایش مرحله',script_resource_deleted:'حذف مرحله',script_resource_created:'افزودن منبع آموزشی',script_resources_reordered:'تغییر ترتیب مراحل'};
const equipmentActivityLabels: Record<string, string> = {
    equipment_created: 'ثبت سیم‌کارت یا گوشی در موجودی',
    equipment_updated: 'ویرایش اطلاعات سیم‌کارت یا گوشی',
    equipment_assigned: 'ثبت تحویل سیم‌کارت یا گوشی',
    equipment_returned: 'بازگشت سیم‌کارت یا گوشی به موجودی',
    equipment_removed: 'حذف از موجودی سیم‌کارت‌ها و گوشی‌ها',
    equipment_restored: 'بازیابی در موجودی سیم‌کارت‌ها و گوشی‌ها',
    equipment_imported: 'ورود گروهی سیم‌کارت‌ها یا گوشی‌ها',
    equipment_undertaking_uploaded: 'بارگذاری تعهدنامه تحویل',
    equipment_undertaking_viewed: 'مشاهده تعهدنامه تحویل',
    equipment_history_added: 'افزودن رویداد به تاریخچه تجهیزات',
    equipment_history_updated: 'ویرایش رویداد تاریخچه تجهیزات',
    equipment_custody_corrected: 'اصلاح سابقه تحویل تجهیزات',
    equipment_custody_backfilled: 'ثبت سابقه قبلی تحویل تجهیزات',
};
class RequestError extends Error{constructor(message:string,public status:number){super(message)}}
async function api<T>(url:string,options:{method?:string;data?:unknown;signal?:AbortSignal}={}):Promise<T>{
    const method=options.method||'GET';const response=await fetch(url,{method,signal:options.signal,credentials:'include',headers:{...(method==='GET'?{}:{'X-CSRFToken':document.cookie.split('; ').find(s=>s.startsWith('csrftoken='))?.split('=')[1]||'',...(options.data instanceof FormData?{}:{'Content-Type':'application/json'})})},body:options.data===undefined?undefined:options.data instanceof FormData?options.data:JSON.stringify(options.data)});
    const data=response.status===204?null:await response.json().catch(()=>null);
    if(!response.ok){if(response.status===401||(response.status===403&&data?.code!=='scope_denied'))window.dispatchEvent(new Event('hamrah-admin-session-invalid'));throw new RequestError(data?.detail||Object.values(data||{}).flat().filter(v=>typeof v==='string').join(' ')||'دریافت اطلاعات انجام نشد. دوباره تلاش کنید.',response.status)}return data as T;
}
const errorMessage=(e:unknown)=>e instanceof TypeError?'ارتباط با سرور برقرار نشد. اتصال را بررسی و دوباره تلاش کنید.':e instanceof Error?e.message:'عملیات انجام نشد.';
function Icon({name,size=20}:{name:string;size?:number}){const paths:Record<string,React.ReactNode>={users:<><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.87"/><circle cx="9" cy="7" r="4"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></>,activity:<path d="M2 12h4l3-8 5 16 3-8h5"/>,book:<><path d="M12 5v16m0-16C8 2 4 3 2 4v16c3-2 7-1 10 1 3-2 7-3 10-1V4c-2-1-6-2-10 1Z"/></>,clock:<><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,shield:<><path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/></>,search:<><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></>,close:<path d="m6 6 12 12M6 18 18 6"/>,arrow:<path d="m14 6-6 6 6 6"/>,plus:<path d="M12 5v14M5 12h14"/>,check:<path d="m5 12 4 4L19 6"/>,refresh:<><path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 7a7 7 0 0 1 11.6-2L20 8M4 16l2.3 3A7 7 0 0 0 18 17"/></>,phone:<path d="M22 16.9v3a2 2 0 0 1-2.2 2A20 20 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a1 1 0 0 1 1 1l.5 3a1 1 0 0 1-.3 1L6.9 8.4a16 16 0 0 0 8.7 8.7l1.4-1.4a1 1 0 0 1 1-.3l3 .5a1 1 0 0 1 1 1Z"/>,settings:<><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2"/></>};return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]||paths.activity}</svg>}
function Avatar({user,large=false}:{user:User;large?:boolean}){return <span className={`ac-avatar ${large?'large':''} hue-${user.id%4}`} aria-hidden="true">{initials(user)}</span>}
function Status({user}:{user:User}){return <span className={`ac-status ${user.is_active?'active':'inactive'}`}><i/>{user.is_active?'فعال':'پایان همکاری'}</span>}
const scriptEvaluated=(script:Script)=>script.resources.some(r=>['in_progress','completed','failed','stopped'].includes(r.state)||r.engaged_seconds>0);
function Rating({rating,score}:{rating:string|null;score:number|null}){return <span className={`ac-rating ${rating||'pending'}`}>{rating?ratings[rating]:'بدون ارزیابی'}{score!==null&&<b>{fa.format(score)} / ۱۰۰</b>}</span>}
function Empty({icon='activity',title,children}:{icon?:string;title:string;children:React.ReactNode}){return <div className="ac-empty"><span><Icon name={icon} size={25}/></span><h3>{title}</h3><p>{children}</p></div>}
function ErrorBox({message,onRetry}:{message:string;onRetry?:()=>void}){return <div className="ac-error" role="alert"><p>{message}</p>{onRetry&&<button type="button" onClick={onRetry}>تلاش دوباره</button>}</div>}
function Modal({title,id,children,onClose,busy=false,pathWindow=false,memberProfile=false}:{title:string;id:string;children:React.ReactNode;onClose:()=>void;busy?:boolean;pathWindow?:boolean;memberProfile?:boolean}){
    const ref=React.useRef<HTMLDialogElement>(null);
    React.useEffect(()=>{const dialog=ref.current!;const previous=document.activeElement as HTMLElement|null;const overflow=document.body.style.overflow;if(!pathWindow)document.body.style.overflow='hidden';dialog.showModal();return()=>{dialog.close();if(!pathWindow)document.body.style.overflow=overflow;if(previous?.isConnected)previous.focus()}},[]);
    const trapFocus=(e:React.KeyboardEvent<HTMLDialogElement>)=>{
        if(e.key!=='Tab'||(e.target as HTMLElement).closest('dialog')!==e.currentTarget)return;
        const dialog=e.currentTarget;
        const elements=Array.from(dialog.querySelectorAll<HTMLElement>('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href],summary,[tabindex]')).filter(el=>el.tabIndex>=0&&el.getClientRects().length>0);
        const first=elements[0],last=elements[elements.length-1];
        if(!first){e.preventDefault();dialog.focus();return}
        if(e.shiftKey&&(document.activeElement===first||!dialog.contains(document.activeElement))){e.preventDefault();last.focus()}
        else if(!e.shiftKey&&(document.activeElement===last||!dialog.contains(document.activeElement))){e.preventDefault();first.focus()}
    };
    return createPortal(<dialog ref={ref} className={`ac-scope ac-dialog${pathWindow?' ac-path-window':''}${memberProfile?' ac-member-profile':''}`} aria-labelledby={id} onKeyDown={trapFocus} onCancel={e=>{e.preventDefault();e.stopPropagation();if(!busy)onClose()}} onClick={e=>{if(e.target===e.currentTarget&&!busy){const rect=e.currentTarget.getBoundingClientRect();if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)onClose()}}}><div className="ac-dialog-top"><span><i/> {pathWindow?'جزئیات مسیر یادگیری':'پرونده اعضای تیم'}</span><button type="button" className="ac-icon-button" aria-label={`بستن ${title}`} onClick={onClose} disabled={busy}><Icon name="close"/></button></div>{children}</dialog>,document.body);
}

export function AccountsPage({embedded=false,createRequested=false,onCreateOpened}:{
    embedded?:boolean;
    createRequested?:boolean;
    onCreateOpened?:()=>void;
}={}){

    const access=usePersonnelAccess();const canRegister=access?.grants.accounts==='write';const [team,setTeam]=React.useState('');const [teams,setTeams]=React.useState<{id:number;name:string;active:boolean;members:number}[]>([]);
    const [registeredFrom,setRegisteredFrom]=React.useState('');const [registeredTo,setRegisteredTo]=React.useState('');
    const [deviceCodeStatus,setDeviceCodeStatus]=React.useState('');
    const [profileStatus,setProfileStatus]=React.useState('');const [scriptStatus,setScriptStatus]=React.useState('');const [loginStatus,setLoginStatus]=React.useState('');const [query,setQuery]=React.useState('');const [search,setSearch]=React.useState('');const [roleFilter,setRoleFilter]=React.useState('');const [active,setActive]=React.useState('1');const [page,setPage]=React.useState(1);const [version,setVersion]=React.useState(0);const [data,setData]=React.useState<Page<User>|null>(null);const [summary,setSummary]=React.useState<{total:number;active:number;admins:number}|null>(null);const [loading,setLoading]=React.useState(true);const [error,setError]=React.useState('');const [selected,setSelected]=React.useState<User|null>(null);const [creating,setCreating]=React.useState(false);const [notice,setNotice]=React.useState('');
    const openCreate = () => { setCreating(true); setNotice(''); };
    React.useEffect(() => {
        if (!createRequested || !canRegister || selected) return;
        openCreate();
        onCreateOpened?.();
    }, [createRequested, canRegister, selected, onCreateOpened]);
    const [exporting,setExporting]=React.useState(false);const [exportError,setExportError]=React.useState('');const [loadedFilters,setLoadedFilters]=React.useState('');const exportRequest=React.useRef<AbortController|null>(null);
    const [pageSize,setPageSize]=useMemberPageSize();
    const [advancedOpen, setAdvancedOpen] = React.useState(false);
    const advancedCount = [profileStatus, scriptStatus, loginStatus, deviceCodeStatus,
        registeredFrom || registeredTo].filter(Boolean).length;
    const hasFilters = Boolean(query || roleFilter || active !== '1' || team || advancedCount);
    React.useEffect(()=>setPage(1),[pageSize]);
    const filterKey=new URLSearchParams({search,role:roleFilter,active,team,profile_status:profileStatus,script_status:scriptStatus,login_status:loginStatus,device_code_status:deviceCodeStatus,registered_from:registeredFrom,registered_to:registeredTo}).toString();
    const listKey=filterKey+`&page=${page}&page_size=${pageSize}`;
    const updating = loading || query !== search || (!error && loadedFilters !== listKey);
    const actionsDisabled = updating || Boolean(error) || !data?.count;
    const bulkFilterSummary=[deviceCodeStatus&&`کد دستگاه: ${deviceCodeStatus==='entered'?'وارد شده':'وارد نشده'}`,registeredFrom&&`ثبت‌نام از: ${registeredFrom}`,registeredTo&&`ثبت‌نام تا: ${registeredTo}`,search&&`جست‌وجو: ${search}`,team&&`تیم: ${team==='none'?'بدون تیم':teams.find(t=>String(t.id)===team)?.name||team}`,roleFilter&&`نقش: ${roleFilter==='admin'?'مدیران':'اعضای تیم'}`,active&&`حساب: ${active==='1'?'فعال':'پایان همکاری'}`,profileStatus&&`اطلاعات: ${{incomplete:'ناقص',complete:'کامل',overdue:'ناقص و مهلت گذشته'}[profileStatus]}`,scriptStatus&&`اسکریپت: ${scriptStatus==='assigned'?'دارای اسکریپت':'بدون اسکریپت'}`,loginStatus&&`ورود: ${loginStatus==='never'?'بدون سابقه':'دارای سابقه'}`].filter(Boolean).join(' · ')||'همه پرسنل (بدون فیلتر)';
    React.useEffect(()=>{exportRequest.current?.abort();setExportError('');return()=>exportRequest.current?.abort()},[filterKey]);
    const exportMembers=async(format:'csv'|'member_codes'='csv')=>{
        if(loading||exporting||loadedFilters!==listKey||query!==search)return;
        const controller=new AbortController();exportRequest.current=controller;setExporting(true);setExportError('');
        try{const response=await fetch('/api/admin/users/?'+filterKey+'&export='+format,{credentials:'include',signal:controller.signal});if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail||'دریافت خروجی انجام نشد. دوباره تلاش کنید.')}const blob=await response.blob();if(controller.signal.aborted)return;const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;const filename=response.headers.get('Content-Disposition')?.match(/filename="?([^";]+)"?/i)?.[1];link.download=filename||'personnel-members.csv';document.body.appendChild(link);link.click();link.remove();window.setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){if(!controller.signal.aborted)setExportError(e instanceof TypeError?'ارتباط با سرور برقرار نشد. دوباره تلاش کنید.':errorMessage(e))}finally{if(exportRequest.current===controller){exportRequest.current=null;setExporting(false)}}
    };
    React.useEffect(()=>{const timer=window.setTimeout(()=>{setSearch(query);setPage(1)},250);return()=>window.clearTimeout(timer)},[query]);
    React.useEffect(()=>{const controller=new AbortController();setLoading(true);setError('');const params=new URLSearchParams({page:String(page),page_size:String(pageSize),search,role:roleFilter,active,team,profile_status:profileStatus,script_status:scriptStatus,login_status:loginStatus,device_code_status:deviceCodeStatus,registered_from:registeredFrom,registered_to:registeredTo});Promise.all([api<Page<User>>(`/api/admin/users/?${params}`,{signal:controller.signal}),api<{total:number;active:number;admins:number}>('/api/admin/users/summary/',{signal:controller.signal}).catch(()=>null)]).then(([users,total])=>{if(controller.signal.aborted)return;setData(users);if(total)setSummary(total);setLoadedFilters(listKey)}).catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e))}).finally(()=>{if(!controller.signal.aborted)setLoading(false)});return()=>controller.abort()},[search,roleFilter,active,page,pageSize,version,team,profileStatus,scriptStatus,loginStatus,deviceCodeStatus,registeredFrom,registeredTo]);
    React.useEffect(()=>{if(team&&team!=='none'&&!teams.some(t=>String(t.id)===team)){setTeam('');setPage(1)}},[teams,team]);
    const refresh=()=>setVersion(v=>v+1);const reset=()=>{setQuery('');setSearch('');setRoleFilter('');setActive('1');setTeam('');setProfileStatus('');setScriptStatus('');setLoginStatus('');setDeviceCodeStatus('');setRegisteredFrom('');setRegisteredTo('');setPage(1)};
    return <div className="ac-scope ac-page ac-personnel-directory"><header className={embedded?"ac-heading ov-personnel-actions":"ac-heading workspace-hero"}>{!embedded&&<div><span className="ac-eyebrow">اعضا، دسترسی و عملکرد</span><h1>پرسنل</h1><p>برای بررسی جزئیات و فعالیت هر عضو، روی حساب او کلیک کنید.</p></div>}<button className="ac-button primary" disabled={!canRegister} title={access&&!canRegister?'برای ثبت پرسنل به مجوز ویرایش نیاز دارید.':undefined} onClick={openCreate}><Icon name="plus"/> ثبت پرسنل</button></header>{notice&&<div className="ac-success" role="status"><Icon name="check"/>{notice}</div>}
    <div className="ac-stats workspace-metrics"><div><span className="ac-stat-icon"><Icon name="users"/></span><span>کل حساب‌ها<strong>{summary?fa.format(summary.total):'—'}</strong></span><small>اعضای ثبت‌شده</small></div><div><span className="ac-stat-icon green"><Icon name="check"/></span><span>حساب‌های فعال<strong>{summary?fa.format(summary.active):'—'}</strong></span><small>دارای دسترسی به سامانه</small></div><div><span className="ac-stat-icon amber"><Icon name="shield"/></span><span>مدیران سامانه<strong>{summary?fa.format(summary.admins):'—'}</strong></span><small>مدیران و مدیران ارشد</small></div></div>
    <PersonnelToolbar onTeamsLoaded={setTeams} refreshToken={version} team={team} onTeamChange={value=>{setTeam(value);setPage(1)}} onRefresh={refresh}/><section className="ac-directory workspace-surface" aria-labelledby="ac-directory-title"><div className="ac-directory-title"><div><h2 id="ac-directory-title">فهرست اعضا</h2><span>{!updating&&!error&&data?`${fa.format(data.count)} حساب ${search||roleFilter||active!=='1'||team||profileStatus||scriptStatus||loginStatus||deviceCodeStatus||registeredFrom||registeredTo?'مطابق فیلترها':'در سازمان'}`:error?'فهرست در دسترس نیست':'در حال دریافت اطلاعات'}</span></div><div className="ac-directory-actions"><button type="button" className="ac-button ac-export" title="نام‌ها و کد عضویت سامانه برای همه نتایج فیلترشده؛ کد عضویت با کد دستگاه حضور متفاوت است" disabled={actionsDisabled||exporting} onClick={()=>void exportMembers('member_codes')}>{exporting?'در حال پردازش…':'CSV نام و کد عضویت'}</button><MemberBulkActions filterSummary={bulkFilterSummary} filters={filterKey} page={page} pageSize={pageSize} count={data?.count||0} disabled={actionsDisabled} grants={access?.grants} onDone={()=>{refresh();window.dispatchEvent(new Event('hamrah-account-updated'))}}/><button type="button" className="ac-button ac-export" title="نام، نام خانوادگی و شماره تماس همه نتایج فیلترشده، در تمام صفحات" disabled={actionsDisabled||exporting} onClick={()=>void exportMembers()}>{exporting?'در حال تهیه CSV…':'دریافت CSV فهرست'}</button><button className="ac-icon-button" aria-label="به‌روزرسانی فهرست حساب‌ها" disabled={loading} onClick={refresh}><Icon name="refresh"/></button></div></div>{exportError&&<p className="ac-error" role="alert">{exportError}</p>}<div className="ac-toolbar"><label className="ac-search"><Icon name="search"/><input aria-label="جست‌وجوی نام یا شماره تلفن" placeholder="جست‌وجوی نام یا شماره تلفن…" value={query} onChange={e=>setQuery(e.target.value.replace(/[۰-۹]/g,c=>String(c.charCodeAt(0)-1776)).replace(/[٠-٩]/g,c=>String(c.charCodeAt(0)-1632)))}/>{query&&<button type="button" aria-label="پاک‌کردن جست‌وجو" onClick={()=>setQuery('')}><Icon name="close" size={15}/></button>}</label><select aria-label="فیلتر تیم اعضا" value={team} onChange={e=>{setTeam(e.target.value);setPage(1)}}><option value="">همه تیم‌ها</option>{teams.map(t=><option key={t.id} value={t.id}>{t.name}{!t.active?' (بایگانی)':''}</option>)}<option value="none">بدون تیم</option></select><select aria-label="فیلتر نقش" value={roleFilter} onChange={e=>{setRoleFilter(e.target.value);setPage(1)}}><option value="">همه نقش‌ها</option><option value="learner">اعضای تیم</option><option value="admin">مدیران</option></select><select aria-label="فیلتر وضعیت" value={active} onChange={e=>{setActive(e.target.value);setPage(1)}}><option value="">همه وضعیت‌ها</option><option value="1">فعال</option><option value="0">پایان همکاری</option></select><button type="button" className="ac-button ac-more-filters" aria-expanded={advancedOpen} aria-controls="ac-advanced-filters" onClick={()=>setAdvancedOpen(open=>!open)}>
        فیلترهای بیشتر {advancedCount>0&&<b>{fa.format(advancedCount)}</b>}
    </button></div>
    {hasFilters&&<div className="ac-filter-summary"><span>{bulkFilterSummary}</span><button type="button" className="ac-text-button" onClick={reset}>پاک‌کردن فیلترها</button></div>}
    <div className="ac-advanced-filters" id="ac-advanced-filters" hidden={!advancedOpen}>
    <div className="ac-toolbar"><select aria-label="وضعیت تکمیل اطلاعات" value={profileStatus} onChange={e=>{setProfileStatus(e.target.value);setPage(1)}}><option value="">اطلاعات: همه افراد</option><option value="incomplete">اطلاعات ناقص</option><option value="complete">اطلاعات کامل</option><option value="overdue">اطلاعات ناقص و مهلت گذشته</option></select><select aria-label="وضعیت تخصیص اسکریپت" value={scriptStatus} onChange={e=>{setScriptStatus(e.target.value);setPage(1)}}><option value="">اسکریپت: همه افراد</option><option value="assigned">دارای اسکریپت</option><option value="unassigned">بدون اسکریپت</option></select><select aria-label="وضعیت کد پرسنلی دستگاه" value={deviceCodeStatus} onChange={e=>{setDeviceCodeStatus(e.target.value);setPage(1)}}><option value="">کد دستگاه: همه افراد</option><option value="entered">کد دستگاه: وارد شده</option><option value="missing">کد دستگاه: وارد نشده</option></select><select aria-label="سابقه ورود" value={loginStatus} onChange={e=>{setLoginStatus(e.target.value);setPage(1)}}><option value="">ورود: همه افراد</option><option value="never">هنوز وارد نشده‌اند</option><option value="logged_in">دارای سابقه ورود</option></select></div>
    <RegistrationDateFilter from={registeredFrom} to={registeredTo} onApply={(from,to)=>{setRegisteredFrom(from);setRegisteredTo(to);setPage(1)}}/></div>
    {error?<ErrorBox message={error} onRetry={refresh}/>:<div className="ac-list" aria-busy={updating}>{updating?<div className="ac-skeleton" role="status" aria-label="در حال بارگذاری حساب‌ها">{[1,2,3].map(i=><div key={i}><i/><span/></div>)}</div>:data?.results.length?<><div className="ac-list-labels" aria-hidden="true"><span>عضو و شماره تلفن</span><span>تیم و نقش</span><span>وضعیت حساب</span><span>آخرین ورود</span><span/></div>{data.results.map(u=><button className="ac-user-row" key={u.id} aria-label={`نمایش پرونده ${fullName(u)}`} onClick={()=>{setSelected(u);setNotice('')}}><span className="ac-user-identity"><Avatar user={u}/><span><b dir="auto">{fullName(u)}</b><small dir="ltr">{phone(u)}</small><small>ثبت‌نام: {new Intl.DateTimeFormat('fa-IR',{calendar:'persian',timeZone:'Asia/Tehran',dateStyle:'short'}).format(new Date(u.date_joined))}</small></span></span><span className="ac-role-cell"><span className="ac-role" title={u.teams?.map(t=>t.name).join('، ')}>{u.teams?.map(t=>t.name).join('، ')||u.team?.name||'بدون تیم'}</span><small>{u.is_staff&&<Icon name="shield" size={12}/>} {role(u)}</small></span><Status user={u}/><span className="ac-last-login"><small>آخرین ورود</small>{u.last_login?date(u.last_login,true):'هنوز وارد نشده'}</span><span className="ac-row-arrow"><Icon name="arrow" size={18}/></span></button>)}</>:<Empty icon="users" title={search||roleFilter||active!=='1'||team||profileStatus||scriptStatus||loginStatus||deviceCodeStatus||registeredFrom||registeredTo?'حسابی پیدا نشد':'عضو فعالی پیدا نشد'}>{search||roleFilter||active!=='1'||team||profileStatus||scriptStatus||loginStatus||deviceCodeStatus||registeredFrom||registeredTo?<><span>نام، شماره یا فیلترها را تغییر دهید.</span><button className="ac-text-button" onClick={reset}>پاک‌کردن فیلترها</button></>:'برای مشاهده حساب‌های پایان همکاری، فیلتر وضعیت را تغییر دهید.'}</Empty>}</div>}
    <MemberPagination size={pageSize} onSize={setPageSize} page={page} onPage={setPage} count={data?.count||0} disabled={updating||Boolean(error)} label="فهرست اعضا"/></section>
    {selected&&<ProfileModal key={selected.id} initial={selected} onClose={()=>setSelected(null)} onChange={()=>{refresh();window.dispatchEvent(new Event('hamrah-account-updated'))}} onDeleted={()=>{setSelected(null);setPage(1);refresh();setNotice('حساب و سوابق وابسته حذف شد.')}}/>}{creating&&<CreateModal onClose={()=>setCreating(false)} onCreated={user=>{setCreating(false);reset();refresh();setNotice('حساب جدید ساخته شد. عضو تیم می‌تواند با شماره تلفن و کد ورود وارد شود.');setSelected(user)}}/>}</div>;
}

function ProfileModal({initial,initialProfile,onClose,onChange,onDeleted}:{initial:User;initialProfile?:Profile;onClose:()=>void;onChange:()=>void;onDeleted:()=>void}){
    const [profile,setProfile]=React.useState<Profile|null>(initialProfile??null);const [error,setError]=React.useState('');const [refreshing,setRefreshing]=React.useState(false);const [tab,setTab]=React.useState('overview');const [version,setVersion]=React.useState(0);const [busy,setBusy]=React.useState(false);const [dirty,setDirty]=React.useState(false);const [notice,setNotice]=React.useState('');const [activityAssignment,setActivityAssignment]=React.useState('');const titleId=React.useId();const contentRef=React.useRef<HTMLDivElement>(null);
    const [pathView,setPathView]=React.useState<'all'|'completed'|'engagement'|'presence'>('all');
    const pathPageSeconds=(path:Script)=>path.resources.reduce((total,resource)=>total+(resource.page_seconds??0),0);
    const paths=profile?.scripts.filter(path=>pathView!=='completed'||(path.completed_percent===100&&path.outcome!=='failed'))??[];
    if(pathView==='engagement')paths.sort((a,b)=>b.engaged_seconds-a.engaged_seconds);
    if(pathView==='presence')paths.sort((a,b)=>pathPageSeconds(b)-pathPageSeconds(a));
    const [selectedPath,setSelectedPath]=React.useState<Script|null>(null);
    React.useLayoutEffect(()=>{contentRef.current?.scrollTo({top:0})},[tab]);
    React.useEffect(()=>{if(initialProfile&&version===0)return;const controller=new AbortController();setRefreshing(true);setError('');api<Profile>(`/api/admin/users/${initial.id}/profile/`,{signal:controller.signal}).then(value=>{if(!controller.signal.aborted)setProfile(value)}).catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e))}).finally(()=>{if(!controller.signal.aborted)setRefreshing(false)});return()=>controller.abort()},[initial.id,version]);
    React.useEffect(()=>{const refresh=()=>{if(!dirty&&!busy)setVersion(v=>v+1)};window.addEventListener('focus',refresh);return()=>window.removeEventListener('focus',refresh)},[dirty,busy]);
    const user=profile?.user||initial;const summary=profile?.summary;const tabs=[{id:'overview',name:'نمای کلی',icon:'users'},{id:'scripts',name:'مسیرهای یادگیری',icon:'book'},{id:'activity',name:'تاریخچه فعالیت',icon:'activity'},{id:'personnel',name:'پرونده پرسنلی و تیم',icon:'users'},{id:'settings',name:'اطلاعات و دسترسی',icon:'settings'}];
    const leave=()=>!dirty||window.confirm('تغییرات ذخیره نشده است. بدون ذخیره ادامه می‌دهید؟');const close=()=>{if(!busy&&leave())onClose()};const changeTab=(next:string)=>{if(next===tab)return true;if(leave()){setDirty(false);setSelectedPath(null);setPathView('all');setTab(next);setNotice('');return true}return false};
    const openPaths=(view:typeof pathView)=>{
        if(changeTab('scripts')){setPathView(view);contentRef.current?.focus()}
    };
    const openSection=(section:string)=>{
        if(changeTab(section)){if(section==='activity')setActivityAssignment('');contentRef.current?.focus()}
    };
    return <Modal title="پرونده عضو" memberProfile id={titleId} onClose={close} busy={busy}><header className="ac-profile-hero"><Avatar user={user} large/><div><div className="ac-profile-name"><h2 id={titleId} dir="auto">{fullName(user)}</h2><span className={`ac-role ${user.is_staff?'admin':''}`}>{role(user)}</span></div><div className="ac-profile-subline"><span dir="ltr">{phone(user)}</span><i/><Status user={user}/>{profile?.permissions.is_self&&<small>حساب شما</small>}</div></div>{summary&&<div className="ac-profile-rating"><small>ارزیابی مسیرهای آموزشی</small><Rating rating={summary?.rating||null} score={summary?.score??null}/></div>}</header>
    <div className="ac-tabs" role="tablist" aria-label="بخش‌های پرونده کاربر">{tabs.map((t,i)=><button role="tab" id={`${titleId}-${t.id}`} aria-controls={`${titleId}-panel`} aria-selected={tab===t.id} tabIndex={tab===t.id?0:-1} key={t.id} disabled={busy} onClick={()=>changeTab(t.id)} onKeyDown={e=>{const next=e.key==='ArrowLeft'?(i+1)%tabs.length:e.key==='ArrowRight'?(i+tabs.length-1)%tabs.length:e.key==='Home'?0:e.key==='End'?tabs.length-1:null;if(next!==null){e.preventDefault();if(changeTab(tabs[next].id))document.getElementById(`${titleId}-${tabs[next].id}`)?.focus()}}}><Icon name={t.icon} size={17}/>{t.name}{t.id==='scripts'&&summary&&<span>{fa.format(summary.assigned)}</span>}</button>)}</div>
    <div ref={contentRef} className="ac-modal-content" id={`${titleId}-panel`} role="tabpanel" aria-labelledby={`${titleId}-${tab}`} tabIndex={0}>{error&&<ErrorBox message={error} onRetry={()=>setVersion(v=>v+1)}/>} {notice&&<div className="ac-success" role="status"><Icon name="check"/>{notice}</div>}{!profile&&!error?<div className="ac-profile-loading" role="status"><span className="ac-spinner"/> در حال دریافت پرونده و سوابق…</div>:profile&&<>
    {tab==='overview'&&<><div className="ac-metrics"><Metric icon="book" label="مسیر تخصیص‌یافته" onClick={()=>openPaths('all')} value={fa.format(profile.summary.assigned)}/><Metric icon="check" label="مسیر تکمیل‌شده" onClick={()=>openPaths('completed')} value={fa.format(profile.summary.completed)} color="green"/><Metric icon="activity" label="زمان تعامل" onClick={()=>openPaths('engagement')} value={seconds(profile.summary.engaged_seconds)} color="purple"/><Metric icon="clock" label="حضور در صفحه" onClick={()=>openPaths('presence')} value={seconds(profile.summary.page_seconds)} color="amber"/></div><div className="ac-overview-grid"><section className="ac-box"><div className="ac-box-heading"><Icon name="settings"/><h3>اطلاعات حساب</h3><button className="ac-text-button" onClick={()=>openSection('settings')}>اطلاعات و دسترسی ←</button></div><dl className="ac-facts"><div><dt>نام و نام خانوادگی</dt><dd dir="auto">{fullName(user)}</dd></div><div><dt>شماره تلفن</dt><dd dir="ltr">{phone(user)}</dd></div><div><dt>روش ورود</dt><dd>پیامک یا گذرواژه شخصی</dd></div><div><dt>تاریخ و ساعت ایجاد حساب</dt><dd><time dateTime={user.date_joined}>{new Intl.DateTimeFormat('fa-IR',{calendar:'persian',timeZone:'Asia/Tehran',dateStyle:'long',timeStyle:'medium'}).format(new Date(user.date_joined))}</time></dd></div><div><dt>آخرین ورود</dt><dd>{date(user.last_login)}</dd></div><div><dt>آخرین فعالیت ثبت‌شده</dt><dd>{date(profile.summary.last_activity)}</dd></div></dl></section><section className="ac-box"><div className="ac-box-heading"><Icon name="activity"/><h3>آخرین فعالیت‌ها</h3><button className="ac-text-button" onClick={()=>openSection('activity')}>مشاهده همه ←</button></div>{profile.recent_activity.length?<ActivityList events={profile.recent_activity} compact/>:<Empty title="هنوز فعالیتی ثبت نشده است">پس از ورود یا شروع آموزش، رویدادهای این عضو اینجا نمایش داده می‌شوند.</Empty>}</section></div>{profile.scripts.length>0&&<section className="ac-box"><div className="ac-box-heading"><Icon name="book"/><h3>مسیرهای این عضو</h3><button className="ac-text-button" onClick={()=>changeTab('scripts')}>جزئیات مسیرها ←</button></div>{profile.scripts.slice(0,3).map(s=><button type="button" className="ac-script-summary" aria-haspopup="dialog" key={s.assignment_id} onClick={()=>setSelectedPath(s)}><div><b>{s.title}</b><small>{s.outcome==='failed'?'پایان‌یافته پس از دو تلاش ناموفق':s.completed_percent===100?'تکمیل‌شده':s.completed_percent?'در حال یادگیری':'آماده شروع'}</small></div><progress value={s.completed_percent} max="100" aria-label={`پیشرفت ${s.title}`}/><strong>{fa.format(s.completed_percent)}٪</strong><Icon name="arrow" size={16}/></button>)}</section>}</>}
    {tab==='scripts'&&(profile.scripts.length?<div className="ac-script-cards">
        <div className="ac-path-filter">
            <h3>مسیرهای یادگیری <small>{fa.format(paths.length)} از {fa.format(profile.scripts.length)}</small></h3>
            <label>نمایش مسیرها <select value={pathView} onChange={e=>setPathView(e.target.value as typeof pathView)}>
                <option value="all">همه مسیرها</option>
                <option value="completed">مسیرهای تکمیل‌شده</option>
                <option value="engagement">بیشترین زمان تعامل</option>
                <option value="presence">بیشترین حضور در صفحه</option>
            </select></label>
        </div>
        {!paths.length&&<Empty icon="book" title="هنوز مسیری تکمیل نشده است"><button className="ac-text-button" onClick={()=>setPathView('all')}>نمایش همه مسیرها</button></Empty>}
        {paths.map(path=><section className="ac-box ac-script-card" key={path.assignment_id}>
            <div className="ac-script-card-heading">
                <span className="ac-stat-icon"><Icon name="book"/></span>
                <div><h3><button className="ac-text-button ac-path-title"
                    aria-haspopup="dialog" onClick={()=>setSelectedPath(path)}>{path.title}</button></h3>
                    <small>تخصیص در {date(path.assigned_at,true)}{path.archived_at?' · اسکریپت حذف‌شده؛ نتایج محفوظ':!path.published&&' · فعلاً منتشر نشده'}</small>
                    <span className="ac-path-card-link">مشاهده نتایج و جزئیات <span aria-hidden="true">←</span></span>
                </div>
                <Rating rating={scriptEvaluated(path)?path.rating:null} score={scriptEvaluated(path)?path.score:null}/>
            </div>
            <div className="ac-script-progress">
                <progress value={path.completed_percent} max="100" aria-label={`پیشرفت ${path.title}`}/>
                <b>{fa.format(path.completed_percent)}٪ تکمیل</b><small>{seconds(path.engaged_seconds)} تعامل</small><small>{seconds(pathPageSeconds(path))} حضور در صفحه</small>
            </div>
        </section>)}
    </div>:<Empty icon="book" title="مسیر آموزشی تخصیص نیافته است">پس از تخصیص اسکریپت، پیشرفت و نتیجه آزمون‌های این عضو در این بخش نمایش داده می‌شود.</Empty>)}
    {tab==='activity'&&<ActivityPanel key={user.id} refreshToken={version} initialAssignment={activityAssignment} userId={user.id} scripts={profile.scripts}/>}
    {tab==='personnel'&&<PersonnelProfile userId={user.id} onChange={()=>{setVersion(v=>v+1);onChange()}} onDirty={setDirty} onBusy={setBusy}/>}
    {tab==='settings'&&<AccountSettings profile={profile} busy={busy} setBusy={setBusy} setDirty={setDirty} onSaved={()=>{setDirty(false);setVersion(v=>v+1);setNotice('اطلاعات حساب با موفقیت ذخیره شد.');onChange()}} onDeleted={onDeleted}/>}
    </>}</div><footer className="ac-modal-footer"><span><Icon name="shield" size={14}/> اطلاعات این پرونده فقط برای مدیران قابل مشاهده است.</span><button className="ac-text-button" disabled={refreshing||busy} onClick={()=>{if(leave()){setDirty(false);setVersion(v=>v+1)}}}><Icon name="refresh" size={15}/>{refreshing?'در حال دریافت…':'به‌روزرسانی پرونده'}</button></footer>{selectedPath&&<LearningPathDetail
        key={selectedPath.assignment_id} userId={user.id} memberName={fullName(user)}
        path={profile?.scripts.find(s=>s.assignment_id===selectedPath.assignment_id)||selectedPath}
        refreshToken={version} onBack={()=>setSelectedPath(null)}
        onActivity={()=>{setActivityAssignment(selectedPath.assignment_id);changeTab('activity')}}
    />}
    </Modal>;
}
type QuestionResult={number:number;question:string;status:'correct'|'wrong'|'unanswered';selected_answer:string|null;correct_answer:string|null};
type PathAttempt={
    id:string;resource_id:string|null;title:string|null;started_at?:string;finished_at:string|null;
    reason:string|null;score:number|null;pass_percent:number|null;passed:boolean;
    correct?:number;wrong?:number;unanswered?:number;penalty_tomans?:number;questions:QuestionResult[]|null;
};
type PathDetails={
    script_id:string;
    stages:(Script['resources'][number]&{parent_id:string|null;was_skipped:boolean;review_exempted:boolean;review_required:boolean})[];
    attempts:PathAttempt[];
    skips:{id:number;resource_id:string|null;title:string|null;kind:string|null;parent_title:string|null;created_at:string}[];
};
const pathDateFormat=new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'});
function PathTime({value}:{value?:string|null}){
    return value&&Number.isFinite(Date.parse(value))?<time dateTime={value}>{pathDateFormat.format(new Date(value))}</time>:<>ثبت نشده</>;
}
const questionLabels={correct:'درست',wrong:'اشتباه',unanswered:'بی‌پاسخ'};
const attemptReasons:Record<string,string>={script_archived:'توقف با حذف اسکریپت؛ بدون نمره یا جریمه',absence:'خروج از صفحه آزمون',cheating:'تخلف',timeout:'پایان زمان',submitted:'ثبت پاسخ‌ها',deferred:'موکول‌شده'};
const percentScore=(value:number|null)=>value==null?'—':`${fa.format(value)}٪`;
const attemptTime=(attempt:PathAttempt)=>attempt.finished_at||attempt.started_at||null;
const attemptGroup=(attempt:PathAttempt)=>attempt.resource_id||`archived:${attempt.title??attempt.id}`;
const attemptOutcome=(attempt:PathAttempt)=>!attempt.finished_at?'active':attempt.reason==='script_archived'?'archived':attempt.reason==='deferred'?'deferred':attempt.passed?'passed':'failed';
const attemptLabels:Record<string,string>={archived:'متوقف‌شده توسط مدیر',active:'در حال آزمون',deferred:'موکول‌شده',passed:'قبول',failed:'مردود'};

const questionOrder = ['wrong','unanswered','correct'] as const;
type QuestionFilter = 'all' | QuestionResult['status'];

function AttemptReview({attempt,number}:{attempt:PathAttempt;number:number}){
    const [filter,setFilter]=React.useState<QuestionFilter>('all');
    const status=attemptOutcome(attempt);
    const questionGroups={
        wrong:attempt.questions?.filter(question=>question.status==='wrong')??[],
        unanswered:attempt.questions?.filter(question=>question.status==='unanswered')??[],
        correct:attempt.questions?.filter(question=>question.status==='correct')??[],
    };
    return <details className="ac-stage-details ac-attempt">
        <summary>
            <span><b>تلاش {fa.format(number)}</b><small><PathTime value={attemptTime(attempt)}/></small></span>
            <span className={`ac-attempt-outcome ${status}`}>{attemptLabels[status]}</span>
            <strong className="ac-attempt-score">{percentScore(attempt.score)}</strong>
        </summary>
        <div className="ac-attempt-body">
            <dl className="ac-path-metrics">
                <div><dt>شروع آزمون</dt><dd><PathTime value={attempt.started_at}/></dd></div>
                <div><dt>پایان آزمون</dt><dd>{status==='active'?'هنوز پایان نیافته':<PathTime value={attempt.finished_at}/>}</dd></div>
            </dl>
            <p className="ac-muted">حدنصاب: {percentScore(attempt.pass_percent)}
                {attempt.reason&&attemptReasons[attempt.reason]&&` · ${attemptReasons[attempt.reason]}`}
                {!!attempt.penalty_tomans&&` · جریمه: ${fa.format(attempt.penalty_tomans)} تومان`}
            </p>
            {attempt.questions?<>
                <div className="ac-path-pills" role="group" aria-label="دسته‌بندی پاسخ‌ها">
                    <button type="button" aria-pressed={filter==='all'} onClick={()=>setFilter('all')}>همه پاسخ‌ها <b>{fa.format(attempt.questions.length)}</b></button>
                    {questionOrder.map(status=><button key={status} type="button" aria-pressed={filter===status} onClick={()=>setFilter(status)}>
                        {questionLabels[status]} <b>{fa.format(questionGroups[status].length)}</b>
                    </button>)}
                </div>
                {(filter==='all'?questionOrder:[filter]).map(status=>{
                    const questions=questionGroups[status];
                    if(!questions.length&&filter==='all')return null;
                    return <div className={`ac-question-group ${status}`} key={status}>
                        <h5>{questionLabels[status]} <span>{fa.format(questions.length)}</span></h5>
                        {questions.length?<ol className="ac-question-list">{questions.map(question=><li key={question.number}>
                            <strong>{fa.format(question.number)}. {question.question}</strong>
                            <dl><div><dt>پاسخ عضو</dt><dd>{question.selected_answer??(question.status==='unanswered'?'بی‌پاسخ':'—')}</dd></div>
                                <div><dt>پاسخ صحیح</dt><dd>{question.correct_answer??'—'}</dd></div></dl>
                        </li>)}</ol>:<p className="ac-muted">پرسشی در این دسته وجود ندارد.</p>}
                    </div>;
                })}
            </>:<>
                {attempt.finished_at&&attempt.correct!==undefined&&<p>
                    {fa.format(attempt.correct)} درست · {fa.format(attempt.wrong??0)} اشتباه · {fa.format(attempt.unanswered??0)} بی‌پاسخ
                </p>}
                <p className="ac-muted">{attempt.finished_at?'نسخه پرسش‌ها و پاسخ‌های این تلاش در سوابق موجود نیست.':'جزئیات پاسخ‌ها پس از پایان آزمون در دسترس است.'}</p>
            </>}
        </div>
    </details>;
}

function LearningPathDetail({userId,memberName,path,refreshToken,onBack,onActivity}:{
    userId:number;memberName:string;path:Script;refreshToken:number;onBack:()=>void;onActivity:()=>void;
}){
    const headingId=React.useId();
    const [section,setSection]=React.useState<'tests'|'stages'|'skips'|'time'>('tests');
    const [data,setData]=React.useState<PathDetails|null>(null);
    const [error,setError]=React.useState('');
    const [retry,setRetry]=React.useState(0);
    const [test,setTest]=React.useState('');
    const [outcome,setOutcome]=React.useState('');
    const [stageFilter,setStageFilter]=React.useState('');
    const [query,setQuery]=React.useState('');
    const search=query.trim().toLocaleLowerCase('fa-IR');
    const matchesTitle=(title?:string|null)=>!search||Boolean(title?.toLocaleLowerCase('fa-IR').includes(search));
    React.useEffect(()=>{
        const controller=new AbortController();
        setError('');
        setData(null);
        api<PathDetails>(`/api/admin/users/${userId}/learning-paths/${path.assignment_id}/`,{signal:controller.signal})
            .then(result=>{if(!controller.signal.aborted)setData(result)})
            .catch(error=>{if(!controller.signal.aborted)setError(errorMessage(error))});
        return()=>controller.abort();
    },[userId,path.assignment_id,refreshToken,retry]);
    const titles=new Map(data?.stages.map(stage=>[stage.id,stage.title]));
    const titleOf=(attempt:PathAttempt)=>attempt.title||(attempt.resource_id&&titles.get(attempt.resource_id))||'آزمون بدون عنوان';
    const tests=new Map(data?.stages.filter(stage=>stage.kind==='test').map(stage=>[stage.id,stage.title]));
    const attemptsByTest=new Map<string,PathAttempt[]>();
    const attempts=[...(data?.attempts??[])].sort((a,b)=>Date.parse(attemptTime(a)||'')-Date.parse(attemptTime(b)||''));
    for(const attempt of attempts){
        const key=attemptGroup(attempt);
        if(!tests.has(key))tests.set(key,titleOf(attempt));
        const group=attemptsByTest.get(key)??[];
        group.push(attempt);
        attemptsByTest.set(key,group);
    }
    const stages=data?.stages??[];
    // Sum the stored counters once per resource, independently of the visible filters.
    const totalExamSeconds=(data?.stages??path.resources).filter(r=>['test','quiz'].includes(r.kind)).reduce((total,r)=>total+(r.engaged_seconds??0),0);
    const totalContentSeconds=(data?.stages??path.resources).filter(r=>!['collection','test','quiz'].includes(r.kind)).reduce((total,r)=>total+(r.engaged_seconds??0),0);
    const totalPageSeconds = (data?.stages ?? path.resources).reduce((total, resource) => total + (resource.page_seconds ?? 0), 0);
    const completedAt=new Map(path.resources.map(resource=>[resource.id,resource.completed_at]));
    const stageChildren=new Map<string|null,PathDetails['stages']>();
    for(const stage of stages){
        const parent=stage.parent_id&&titles.has(stage.parent_id)?stage.parent_id:null;
        const siblings=stageChildren.get(parent)??[];
        siblings.push(stage);
        stageChildren.set(parent,siblings);
    }
    function stagePageSeconds(stage: PathDetails['stages'][number]): number {
        return (stage.page_seconds ?? 0) + (stageChildren.get(stage.id) ?? [])
            .reduce((total, child) => total + stagePageSeconds(child), 0);
    }
    function renderStage(stage:PathDetails['stages'][number],ancestorMatches=false):React.ReactNode{
        const titleMatches=ancestorMatches||matchesTitle(stage.title);
        const children=(stageChildren.get(stage.id)??[]).map(child=>renderStage(child,titleMatches)).filter(Boolean);
        const matches=titleMatches&&(!stageFilter||(stageFilter==='skipped'?stage.was_skipped:stage.kind==='test'));
        if(!matches&&!children.length)return null;
        return <li key={stage.id}><details className="ac-path-node" open={stageFilter||search?true:undefined}>
            <summary><span><strong dir="auto">{stage.title}</strong><small>{kindLabels[stage.kind]||stage.kind} · زمان حضور: {seconds(stagePageSeconds(stage))}</small></span>
                <span className={`ac-path-chip ${stage.state}`}>{stage.review_exempted?'معاف از بازآزمون':stage.review_required?'نیازمند بازبینی':stateLabels[stage.state]||stage.state}</span></summary>
            <div className="ac-path-node-body">
                <dl className="ac-path-metrics">
                    <div><dt>تعامل</dt><dd>{seconds(stage.engaged_seconds)}</dd></div>
                    <div><dt>زمان حضور در صفحه</dt><dd>{seconds(stagePageSeconds(stage))}</dd></div>
                    {completedAt.get(stage.id)&&<div><dt>زمان تکمیل</dt><dd><PathTime value={completedAt.get(stage.id)}/></dd></div>}
                    {stage.kind==='test'&&<div><dt>نمره آزمون</dt><dd>{percentScore(stage.quiz_score)}</dd></div>}
                    {stage.was_skipped&&<div><dt>سابقه عبور</dt><dd>این را بلدم</dd></div>}
                </dl>
                {children.length>0&&<ol>{children}</ol>}
            </div>
        </details></li>;
    }
    const visibleStages=section==='stages'?(stageChildren.get(null)??[]).map(stage=>renderStage(stage)).filter(Boolean):[];
    const visibleTests=Array.from(tests,([id,title])=>{
        const all=attemptsByTest.get(id)??[];
        const visible=all.map((attempt,index)=>({attempt,number:index+1})).filter(({attempt})=>!outcome||attemptOutcome(attempt)===outcome).reverse();
        return {id,title,all,visible};
    }).filter(({id,title,visible})=>(!test||id===test)&&matchesTitle(title)&&(!outcome||visible.length));
    const visibleSkips=(data?.skips??[]).filter(skip=>matchesTitle(skip.title)||matchesTitle(skip.parent_title));
    const content=React.useRef<HTMLDivElement>(null);
    return <Modal title={path.title} id={headingId} onClose={onBack} pathWindow>
        <header className="ac-path-detail-header">
            <div className="ac-path-identity"><span className="ac-path-emblem"><Icon name="book" size={26}/></span>
                <div><p>{memberName}</p><h2 id={headingId} dir="auto">{path.title}</h2></div>
            </div>
            {data&&<MemberScriptSettingsButton scriptId={data.script_id} userId={userId}/>}
            <div className="ac-path-meta">
                <div><small>پیشرفت مسیر</small><strong>{fa.format(path.completed_percent)}٪</strong><progress aria-label="تکمیل مسیر" max={100} value={path.completed_percent}/></div>
                <div><small><Icon name="clock" size={15}/> زمان تعامل</small><strong>{seconds(path.engaged_seconds)}</strong></div>
                <div><small><Icon name="clock" size={15}/> مجموع زمان آزمون تأییدشده</small><strong>{seconds(totalExamSeconds)}</strong></div><div><small><Icon name="book" size={15}/> مجموع زمان آموزش تأییدشده</small><strong>{seconds(totalContentSeconds)}</strong></div><div><small><Icon name="clock" size={15}/> مجموع زمان حضور در صفحه</small><strong>{seconds(totalPageSeconds)}</strong></div>
                {!!path.penalty&&<div><small>مجموع جریمه</small><strong>{fa.format(path.penalty.amount_tomans)} تومان</strong></div>}
                {path.outcome==='failed'&&<div><small>وضعیت مسیر</small><strong>ناموفق</strong></div>}
            </div>
        </header>
        <nav className="ac-path-sections" aria-label="بخش‌های جزئیات مسیر">
            {([['tests','آزمون‌ها','shield',tests.size],['stages','مراحل و منابع','book',data?.stages.length],['skips','این را بلدم','check',data?.skips.length],['time','فعالیت و استراحت','clock',undefined]] as const).map(([key,label,icon,count])=>
                <button key={key} type="button" aria-pressed={section===key} onClick={()=>{if(section===key)return;setSection(key);setQuery('');if(content.current)content.current.scrollTop=0}}><Icon name={icon} size={16}/><span>{label}</span>{data&&count!==undefined&&<b>{fa.format(count)}</b>}</button>
            )}
        </nav>
        <div className="ac-modal-content ac-path-detail" ref={content}>
        {error&&<ErrorBox message={error} onRetry={()=>setRetry(v=>v+1)}/>}
        {!data&&!error&&<div className="ac-profile-loading" role="status"><span className="ac-spinner"/> در حال دریافت جزئیات مسیر…</div>}
        {data&&section==='time'&&<TrainingTimeReport userId={userId} scriptId={data.script_id} assignmentId={path.assignment_id} resources={data.stages}/>}
        {data&&section!=='time'&&<>
            <div className="ac-path-section-title">
                <h3>{section==='tests'?'نتایج آزمون‌ها':section==='stages'?'مراحل و منابع':'تاریخچه «این را بلدم»'}</h3>
                <p>{section==='tests'?'هر تلاش را باز کنید تا زمان‌بندی، نمره و پاسخ‌های عضو را ببینید.':section==='stages'?'برای دیدن زمان تعامل، وضعیت و منابع هر مرحله، آن را باز کنید.':'منابعی که عضو با گزینه «این را بلدم» از آن‌ها عبور کرده است.'}</p>
            </div>
            <div className="ac-path-filters">
                <label className="ac-path-filter">جستجو<input type="search" value={query} onChange={e=>setQuery(e.target.value)} placeholder={section==='tests'?'نام آزمون':section==='stages'?'نام مرحله یا منبع':'نام منبع یا مرحله'}/></label>
                {section==='tests'&&<>
                    <label className="ac-path-filter">آزمون<select value={test} onChange={e=>setTest(e.target.value)}>
                        <option value="">همه آزمون‌ها</option>{Array.from(tests,([id,title])=><option key={id} value={id}>{title}</option>)}
                    </select></label>
                    <label className="ac-path-filter">نتیجه<select value={outcome} onChange={e=>setOutcome(e.target.value)}>
                        <option value="">همه نتایج</option>{Object.entries(attemptLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}
                    </select></label>
                </>}
                {section==='stages'&&<label className="ac-path-filter">نوع مرحله<select value={stageFilter} onChange={e=>setStageFilter(e.target.value)}>
                    <option value="">همه مراحل</option><option value="skipped">ردشده با «این را بلدم»</option><option value="test">فقط آزمون‌ها</option>
                </select></label>}
            </div>
            {section==='tests'&&<section className="ac-path-results" aria-label="نتایج آزمون‌ها">
                {visibleTests.map(({id,title,all,visible})=><section className="ac-box ac-test-group" key={id}>
                    <h4><Icon name="shield" size={19}/><bdi>{title}</bdi><span>{fa.format(all.length)} تلاش</span></h4>
                    {visible.length?visible.map(({attempt,number})=><AttemptReview key={attempt.id} attempt={attempt} number={number}/>):
                        <p className="ac-muted">هنوز تلاشی برای این آزمون ثبت نشده است.</p>}
                </section>)}
                {!visibleTests.length&&<Empty icon="shield" title={tests.size?'آزمونی پیدا نشد':'آزمونی ثبت نشده است'}>{tests.size?'جستجو یا فیلترها را تغییر دهید.':'آزمون‌های این مسیر در این بخش نمایش داده می‌شوند.'}</Empty>}
            </section>}
            {section==='stages'&&(visibleStages.length?<ol key={`${stageFilter}:${Boolean(search)}`} className="ac-path-tree">{visibleStages}</ol>:<Empty icon="book" title="مرحله‌ای برای نمایش وجود ندارد">{stages.length?'جستجو یا فیلتر را تغییر دهید.':'هنوز مرحله‌ای برای این مسیر ثبت نشده است.'}</Empty>)}
            {section==='skips'&&(visibleSkips.length?<ol className="ac-path-history">{visibleSkips.map(skip=><li key={skip.id}>
                <span className="ac-path-history-icon"><Icon name="check" size={17}/></span>
                <div><strong dir="auto">{skip.title||'منبع حذف‌شده'}</strong><small>{[skip.parent_title,skip.kind&&kindLabels[skip.kind]].filter(Boolean).join(' · ')}</small></div>
                <PathTime value={skip.created_at}/>
            </li>)}</ol>:<Empty icon="check" title="سابقه‌ای برای نمایش وجود ندارد">{search?'جستجو را تغییر دهید.':'عبوری با «این را بلدم» برای این مسیر ثبت نشده است.'}</Empty>)}
        </>}
        </div>
        <footer className="ac-modal-footer">
            <button type="button" className="ac-text-button" onClick={onBack}><Icon name="arrow" size={16}/> بازگشت به مسیرها</button>
            <button type="button" className="ac-text-button" onClick={onActivity}><Icon name="activity" size={16}/> تاریخچه فعالیت</button>
        </footer>
    </Modal>;
}
function Metric({icon,label,value,color='',onClick}:{icon:string;label:string;value:string;color?:string;onClick:()=>void}){
    return <button type="button" className="ac-metric" onClick={onClick}>
        <span className={`ac-stat-icon ${color}`}><Icon name={icon}/></span>
        <span className="ac-metric-arrow"><Icon name="arrow" size={16}/></span>
        <small>{label}</small><strong>{value}</strong>
    </button>;
}
function ActivityList({events,compact=false}:{events:Activity[];compact?:boolean}){return <ol className={`ac-timeline ${compact?'compact':''}`}>{events.map(e=><li key={`${e.source}-${e.id}`}><span className={`ac-event-icon ${e.action==='quiz_passed'||e.action==='complete'?'success':e.action==='quiz_failed'||e.action==='script_failed'?'failed':''}`}><Icon name={e.source==='account'?'shield':e.action==='quiz_passed'||e.action==='complete'?'check':'activity'} size={15}/></span><div><div className="ac-event-title"><b>{equipmentActivityLabels[e.action] || actions[e.action] || 'رویداد سامانه'}</b><time dateTime={e.created_at} title={date(e.created_at)}>{eventDate(e.created_at)}</time></div>{e.daily_target&&<p>روز {e.daily_target.day} · هدف: مرحله {fa.format(e.daily_target.target_stage)} · تکمیل {fa.format(e.daily_target.completed)} مرحله · {({met:'هدف محقق شد',missed:'هدف محقق نشد',leave:'معافیت مرخصی',holiday:'تعطیل',inaccessible:'هدف خارج از دسترسی'} as Record<string,string>)[e.daily_target.result]||e.daily_target.result} · جریمه {fa.format(e.daily_target.fine_tomans)} تومان</p>}{e.script_title&&<p>{e.script_title}{e.resource_title&&<> <span> / </span> {e.resource_title}</>}</p>}{!compact&&e.source==='learning'&&<div className="ac-event-meta">{(e.active_seconds>0||e.action==='heartbeat')&&<span>تعامل {seconds(e.active_seconds)}</span>}{['video','audio'].includes(e.resource_kind)&&e.position_seconds!==null&&<span>موقعیت پخش {seconds(e.position_seconds)}</span>}</div>}</div></li>)}</ol>}
function activityDate(raw:string){const value=normalizeRegistrationDate(raw);if(!value)return '';const [y,m,d]=value.split('/').map(Number);return new Date(newYear(y)+((m<=6?(m-1)*31:186+(m-7)*30)+d-1)*86400000).toISOString().slice(0,10)}
function ActivityPanel({userId,scripts,initialAssignment,refreshToken=0}:{userId:number;scripts:Script[];initialAssignment:string;refreshToken?:number}){
    const [category,setCategory]=React.useState('all');const [assignment,setAssignment]=React.useState(initialAssignment);const [heartbeats,setHeartbeats]=React.useState(false);const [page,setPage]=React.useState(1);const [data,setData]=React.useState<Page<Activity>|null>(null);const [error,setError]=React.useState('');const [loading,setLoading]=React.useState(true);const [version,setVersion]=React.useState(0);const panelRef=React.useRef<HTMLDivElement>(null);
    const [from,setFrom]=React.useState(''),[to,setTo]=React.useState('');
    const filtered=!!(from||to||category!=='all'||assignment||heartbeats);
    React.useEffect(()=>{const controller=new AbortController();setLoading(true);setError('');setData(null);const params=new URLSearchParams({category,assignment,heartbeats:heartbeats?'1':'0',page:String(page)});if(from)params.set('start',activityDate(from));if(to)params.set('end',activityDate(to));api<Page<Activity>>(`/api/admin/users/${userId}/activity/?${params}`,{signal:controller.signal}).then(result=>{if(!controller.signal.aborted)setData(result)}).catch(e=>{if(!controller.signal.aborted){if(e instanceof RequestError&&e.status===404&&page>1)setPage(1);else setError(errorMessage(e))}}).finally(()=>{if(!controller.signal.aborted)setLoading(false)});return()=>controller.abort()},[userId,category,assignment,heartbeats,page,version,refreshToken,from,to]);
    const groups=new Map<string,Activity[]>();for(const event of data?.results||[]){const key=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(event.created_at));groups.set(key,[...(groups.get(key)||[]),event])}
    const reset=()=>{setFrom('');setTo('');setCategory('all');setAssignment('');setHeartbeats(false);setPage(1)};
    return <div ref={panelRef} className="ac-activity-panel ac-history">
    <header className="ah-heading"><span className="ah-icon"><Icon name="activity" size={24}/></span><div><span>گزارش رویدادهای عضو</span><h3>تاریخچه فعالیت</h3><p>ورود، آموزش و آزمون؛ به‌ترتیب جدیدترین رویداد و بر اساس زمان تهران.</p></div><button className="ac-icon-button" type="button" aria-label="به‌روزرسانی فعالیت‌ها" disabled={loading} onClick={()=>setVersion(v=>v+1)}><Icon name="refresh"/></button></header>
    <RegistrationDateFilter from={from} to={to} title="بازه زمانی فعالیت‌ها" emptyLabel="نمایش تاریخچه بدون محدودیت تاریخ" onApply={(a,b)=>{setFrom(a);setTo(b);setPage(1)}}/>
    <section className="ah-filters" aria-label="فیلترهای تاریخچه فعالیت"><label>نوع رویداد<select aria-label="نوع رویداد" value={category} onChange={e=>{setCategory(e.target.value);setPage(1)}}><option value="all">همه فعالیت‌ها</option><option value="learning">فعالیت آموزشی</option><option value="assessment">آزمون‌ها و پاسخ‌ها</option><option value="account">حساب و ورود</option></select></label><label>مسیر یادگیری<select aria-label="مسیر یادگیری" value={assignment} onChange={e=>{setAssignment(e.target.value);setPage(1)}}><option value="">همه مسیرها</option>{scripts.map(s=><option key={s.assignment_id} value={s.assignment_id}>{s.title}</option>)}</select></label><label className="ah-heartbeats"><input type="checkbox" checked={heartbeats} onChange={e=>{setHeartbeats(e.target.checked);setPage(1)}}/><span>نمایش ثبت‌های ثانیه‌ای<small>شامل رویدادهای ثبت زمان تعامل</small></span></label>{filtered&&<button type="button" className="ac-button ah-reset" onClick={reset}>پاک‌کردن همه فیلترها ×</button>}</section>
    <div className="ah-result-summary" role="status" aria-live="polite"><span><b>{loading?'…':error?'—':fa.format(data?.count||0)}</b> رویداد مطابق فیلترها</span><small>{from||to?`${from||'از ابتدا'} تا ${to||'آخرین فعالیت'}`:'تمام تاریخچه'} · جدیدترین به قدیمی‌ترین</small></div>
    {error?<ErrorBox message={error} onRetry={()=>setVersion(v=>v+1)}/>:loading?<div className="ac-profile-loading" role="status"><span className="ac-spinner"/> در حال دریافت فعالیت‌ها…</div>:data?.results.length?<div className="ah-groups">{[...groups.entries()].map(([key,events])=><section className="ah-day" key={key}><h4><Icon name="clock" size={16}/>{new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',weekday:'long',year:'numeric',month:'long',day:'numeric'}).format(new Date(events[0].created_at))}<span>{fa.format(events.length)} رویداد در این صفحه</span></h4><ActivityList events={events}/></section>)}</div>:<Empty title="رویدادی در این بازه پیدا نشد">{filtered?<><span>بازه زمانی یا فیلترها را تغییر دهید.</span><button type="button" className="ac-button" onClick={reset}>نمایش تمام تاریخچه</button></>:'پس از اولین ورود یا شروع آموزش، تاریخچه فعالیت این عضو اینجا ثبت می‌شود.'}</Empty>}
    {!!data?.count&&!loading&&!error&&<nav className="ac-feed-pagination ah-pagination" aria-label="صفحه‌بندی فعالیت‌ها"><button disabled={!data.previous} onClick={()=>{setPage(p=>p-1);panelRef.current?.scrollIntoView({block:'start',behavior:'smooth'})}}>قبلی</button><span>صفحه {fa.format(page)} از {fa.format(Math.ceil(data.count/20))}</span><button disabled={!data.next} onClick={()=>{setPage(p=>p+1);panelRef.current?.scrollIntoView({block:'start',behavior:'smooth'})}}>بعدی</button></nav>}
    </div>;
}

function AccountSettings({profile,busy,setBusy,setDirty,onSaved,onDeleted}:{profile:Profile;busy:boolean;setBusy:(value:boolean)=>void;setDirty:(value:boolean)=>void;onSaved:()=>void;onDeleted:()=>void}){
    const [error,setError]=React.useState('');const [deleting,setDeleting]=React.useState(false);const [baseDirty,setBaseDirty]=React.useState(false);const [personalDirty,setPersonalDirty]=React.useState(false);const u=profile.user;const permissions=profile.permissions;
    const save=async(e:React.FormEvent<HTMLFormElement>)=>{e.preventDefault();const data=new FormData(e.currentTarget);setError('');setBusy(true);try{const values={phone_number:data.get('phone_number'),first_name:data.get('first_name'),last_name:data.get('last_name'),is_active:permissions.is_self?u.is_active:data.get('is_active')==='on',is_staff:u.is_staff};await api(`/api/admin/users/${u.id}/`,{method:'PATCH',data:values});setBaseDirty(false);onSaved()}catch(e){setError(errorMessage(e))}finally{setBusy(false)}};
    return <div className="ac-settings"><div className="ac-section-intro"><div><h3>اطلاعات و دسترسی حساب</h3><p>اطلاعات ثبت‌شده و نقش این عضو را مدیریت کنید.</p></div><span className="ac-auth-label"><Icon name="shield" size={14}/> ورود پیامکی و گذرواژه</span></div>{error&&<ErrorBox message={error}/>}<PersonnelSuspension userId={u.id}/><form className="ac-form" key={`${u.username}-${u.first_name}-${u.last_name}-${u.is_active}-${u.is_staff}`} onSubmit={save} onChange={()=>{setBaseDirty(true);setDirty(true)}}><fieldset disabled={busy||personalDirty||!permissions.can_edit}><div className="ac-two-fields"><label>نام<input name="first_name" autoComplete="given-name" maxLength={150} defaultValue={u.first_name}/></label><label>نام خانوادگی<input name="last_name" autoComplete="family-name" maxLength={150} defaultValue={u.last_name}/></label></div><label>شماره تلفن<input name="phone_number" type="tel" inputMode="numeric" pattern="[0-9]{8,15}" maxLength={15} defaultValue={numeric(phone(u))} onInput={e=>{e.currentTarget.value=numeric(e.currentTarget.value)}} required dir="ltr"/><small>فقط ارقام وارد کنید. این شماره برای ورود عضو استفاده می‌شود.</small></label><div className="ac-access-options"><label className="ac-checkbox"><input name="is_active" type="checkbox" defaultChecked={u.is_active} disabled={permissions.is_self}/><span><b>همکاری فعال است</b><small>با برداشتن تیک، وضعیت «پایان همکاری» ثبت و امکان ورود قطع می‌شود؛ سوابق حفظ می‌شوند.</small></span></label><label className="ac-checkbox"><input name="is_staff" type="checkbox" defaultChecked={u.is_staff} disabled={true}/><span><b>دسترسی مدیریت سامانه</b><small>تغییر این نقش توسط مدیر ارشد در پرونده پرسنلی انجام می‌شود.</small></span></label></div>{permissions.is_self&&<p className="ac-note">برای حفظ دسترسی، وضعیت فعال و نقش مدیریتی حساب فعلی شما از این بخش قابل تغییر نیست.</p>}</fieldset>{!permissions.can_edit?<p className="ac-note">ویرایش اطلاعات مدیر ارشد فقط با حساب مدیر ارشد امکان‌پذیر است.</p>:<div className="ac-form-footer"><span>تغییرات پس از ذخیره اعمال می‌شوند.</span><button className="ac-button primary" disabled={busy||personalDirty} type="submit">{busy?'در حال ذخیره…':'ذخیره تغییرات'}<Icon name="check" size={17}/></button></div>}</form>{personalDirty&&<p className="ac-note">ابتدا تغییرات مشخصات فردی را ذخیره کنید؛ سپس اطلاعات حساب را ویرایش کنید.</p>}{baseDirty&&<p className="ac-note">ابتدا تغییرات اطلاعات حساب را ذخیره کنید؛ سپس مشخصات فردی را ویرایش کنید.</p>}{!u.is_active&&<section className="ac-box" role="status"><div className="ac-box-heading"><Icon name="clock"/><h3>تاریخ تعلیق / پایان همکاری</h3></div>{profile.suspension?.at?<><p><time dateTime={profile.suspension.at}>{date(profile.suspension.at)}</time></p>{profile.suspension.estimated&&<small className="ac-note">بر اساس آخرین سابقه قدیمی تغییر وضعیت؛ تاریخ دقیق تعلیق در نسخه قبلی ثبت نشده است.</small>}</>:<p className="ac-note">تاریخ تعلیق در سوابق موجود ثبت نشده است.</p>}</section>}<AdminPasswordEditor userId={u.id} disabled={busy||personalDirty||baseDirty||!permissions.can_edit}/><RegistrationDateEditor userId={u.id} onSaved={onSaved}/><ProfileEditor userId={u.id} readOnly={!permissions.can_edit||baseDirty} onBusy={setBusy} onDirty={value=>{setPersonalDirty(value);setDirty(value||baseDirty)}} onSaved={()=>{setPersonalDirty(false);onSaved()}}/><section className="ac-danger-zone"><div><h4>حذف حساب</h4><p>{permissions.can_delete?'با حذف حساب، دسترسی و سوابق آموزشی وابسته نیز حذف می‌شوند.':'حساب فعلی، مدیر ارشد و حساب دارای سوابق پرسنلی از این بخش حذف نمی‌شوند؛ می‌توانید وضعیت عضو را به «پایان همکاری» تغییر دهید.'}</p></div>{permissions.can_delete&&!deleting&&<button className="ac-button danger" disabled={busy} onClick={()=>setDeleting(true)}>حذف حساب</button>}{deleting&&<div className="ac-delete-confirm"><p>حساب «{fullName(u)}» و سوابق آن برای همیشه حذف شوند؟</p><button className="ac-button" disabled={busy} onClick={()=>setDeleting(false)}>انصراف</button><button className="ac-button danger" disabled={busy} onClick={async()=>{setBusy(true);setError('');try{await api(`/api/admin/users/${u.id}/`,{method:'DELETE'});onDeleted()}catch(e){setError(errorMessage(e))}finally{setBusy(false)}}}>{busy?'در حال حذف…':'حذف دائمی حساب'}</button></div>}</section></div>;
}
function CreateModal({onClose,onCreated}:{onClose:()=>void;onCreated:(user:User)=>void}){
    const [busy,setBusy]=React.useState(false);const [error,setError]=React.useState('');const [dirty,setDirty]=React.useState(false);const id=React.useId();const close=()=>{if(!busy&&(!dirty||window.confirm('اطلاعات واردشده ذخیره نشده است. از ساخت حساب خارج می‌شوید؟')))onClose()};
    return <Modal title="ساخت حساب" id={id} onClose={close} busy={busy}><header className="ac-create-header"><span className="ac-stat-icon"><Icon name="users" size={25}/></span><div><h2 id={id}>ثبت پرسنل جدید</h2><p>عضو جدید تیم را با شماره تلفن به سامانه اضافه کنید.</p></div></header><div className="ac-modal-content">{error&&<ErrorBox message={error}/>}<form className="ac-form" onChange={()=>setDirty(true)} onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');const values=new FormData(e.currentTarget);try{const user=await api<User>('/api/admin/users/',{method:'POST',data:cleanProfileForm(values)});onCreated(user)}catch(e){setError(errorMessage(e))}finally{setBusy(false)}}}><fieldset disabled={busy}><div className="ac-two-fields"><label>نام<input name="first_name" required maxLength={150} autoComplete="given-name"/></label><label>نام خانوادگی<input name="last_name" maxLength={150} autoComplete="family-name"/></label></div><label>شماره تلفن<input type="tel" name="phone_number" inputMode="numeric" pattern="[0-9]{8,15}" maxLength={15} required dir="ltr" placeholder="09123456789" onInput={e=>{e.currentTarget.value=numeric(e.currentTarget.value)}}/><small>شماره تلفن باید یکتا باشد و فقط شامل ارقام باشد.</small></label><label>نقش در سامانه<select name="role" defaultValue="learner"><option value="learner">عضو تیم</option><option value="admin" disabled>مدیر سامانه (از پرونده پرسنلی توسط مدیر ارشد)</option></select></label><PersonalFields optional/><p className="ac-note"><Icon name="shield" size={17}/> این عضو می‌تواند با کد پیامک وارد شود و از پروفایل خود گذرواژه بسازد.</p></fieldset><div className="ac-form-footer"><button type="button" className="ac-button" disabled={busy} onClick={close}>انصراف</button><button className="ac-button primary" disabled={busy} type="submit">{busy?'در حال ساخت…':'ساخت حساب و مشاهده پرونده'}<Icon name="arrow" size={17}/></button></div></form></div></Modal>;
}

export function OverviewPersonnelFile({userId,onClose,onChanged}:{userId:number;onClose:()=>void;onChanged:()=>void}){
    const [profile,setProfile]=React.useState<Profile|null>(null);
    const [error,setError]=React.useState('');
    const [revision,retry]=React.useReducer(n=>n+1,0);
    React.useEffect(()=>{
        const controller=new AbortController();
        setError('');
        setProfile(null);
        api<Profile>(`/api/admin/users/${userId}/profile/`,{signal:controller.signal})
            .then(value=>{if(!controller.signal.aborted)setProfile(value)})
            .catch(e=>{if(!controller.signal.aborted)setError(errorMessage(e))});
        return()=>controller.abort();
    },[userId,revision]);
    return profile?.user.id===userId
        ? <ProfileModal key={userId} initial={profile.user} initialProfile={profile} onClose={onClose}
            onChange={onChanged} onDeleted={()=>{onChanged();onClose()}}/>
        : <div className="ov-file-loading" role={error?'alert':'status'}>
            {error||'در حال باز کردن پرونده کامل عضو…'}
            {error&&<button type="button" onClick={retry}>تلاش دوباره</button>}
            <button type="button" onClick={onClose}>بستن</button>
        </div>;
}

function AdminPasswordEditor({userId,disabled}:{userId:number;disabled:boolean}){
 const [password,P]=React.useState(''),[confirm,C]=React.useState(''),[show,S]=React.useState(false),[busy,B]=React.useState(false),[error,E]=React.useState(''),[saved,M]=React.useState(false);
 return <section className="ac-section-intro" style={{display:'block'}}><h3>تنظیم گذرواژه ورود</h3><p>گذرواژه جدید جایگزین گذرواژه قبلی می‌شود. ورود پیامکی همچنان در دسترس است.</p><form className="ac-form" onSubmit={async e=>{e.preventDefault();E('');M(false);if(password!==confirm){E('تکرار گذرواژه یکسان نیست.');return}B(true);try{await api(`/api/admin/users/${userId}/reset-password/`,{method:'POST',data:{new_password:password}});P('');C('');M(true)}catch(e){E(errorMessage(e))}finally{B(false)}}}><fieldset disabled={disabled||busy}><div className="ac-two-fields"><label>گذرواژه جدید<input type={show?'text':'password'} autoComplete="new-password" dir="ltr" required maxLength={1024} value={password} onChange={e=>{P(e.target.value);M(false)}}/></label><label>تکرار گذرواژه جدید<input type={show?'text':'password'} autoComplete="new-password" dir="ltr" required maxLength={1024} value={confirm} onChange={e=>C(e.target.value)}/></label></div><label className="ac-checkbox"><input type="checkbox" checked={show} onChange={e=>S(e.target.checked)}/>نمایش گذرواژه</label><small>از گذرواژه‌ای طولانی و غیرقابل حدس استفاده کنید؛ گذرواژه‌های ضعیف پذیرفته نمی‌شوند.</small><div className="ac-form-footer"><button className="ac-button primary" type="submit">{busy?'در حال ذخیره…':'ذخیره گذرواژه جدید'}</button></div></fieldset>{error&&<ErrorBox message={error}/ >}{saved&&<p role="status">گذرواژه با موفقیت تغییر کرد.</p>}</form></section>
}
