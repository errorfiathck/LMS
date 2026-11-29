import React from 'react';
import {Overview,OverviewData} from './Overview';
import {overviewManagement} from './overviewNavigation';
import {OverviewPersonnelManagement,MemberPicker} from './Personnel';
import {AdminScriptsPage} from './Scripts';
import {Attendance} from './Attendance';
import './overview-workspace.css';
const Accounts=React.lazy(()=>import('./Accounts').then(m=>({default:m.AccountsPage})));
const PersonnelFile=React.lazy(()=>import('./Accounts').then(m=>({default:m.OverviewPersonnelFile})));
const Notifications=React.lazy(()=>import('./AdminNotifications').then(m=>({default:m.AdminNotifications})));
const fa=new Intl.NumberFormat('fa-IR');
function AttendanceWorkspace({grants}:{grants:Record<string,string>}){const [selected,setSelected]=React.useState<number[]>([]);return <Attendance administrative canWrite={grants.attendance==='write'} userId={selected[0]} personnelPicker={grants.accounts?<MemberPicker selected={selected} onSelect={setSelected}/>:undefined}/>}
export function OverviewWorkspace({route,data,loading,onRefresh,grants}:{route:string|null;data:OverviewData|null;loading:boolean;onRefresh:()=>void;grants:Record<string,string>}){
 const previous=React.useRef(route);const scroll=React.useRef(0);
 React.useLayoutEffect(()=>{
   if(!previous.current&&route)scroll.current=window.scrollY;
   if(previous.current&&!route)window.scrollTo({top:scroll.current});
   previous.current=route;
 },[route]);
 return <><div hidden={!!route}><Overview data={data} loading={loading} onRefresh={onRefresh}/></div>{route&&<OverviewDetailPage key={route} sectionKey={route} data={data} loading={loading} onRefresh={onRefresh} grants={grants}/>}</>;
}
function OverviewDetailPage({sectionKey,data,loading,onRefresh,grants}:{sectionKey:string;data:OverviewData|null;loading:boolean;onRefresh:()=>void;grants:Record<string,string>}){
 const section=data?.sections.find(s=>s.key===sectionKey);const management=overviewManagement(sectionKey,grants);
 const [scriptId,setScriptId]=React.useState('');
 const [mode,setMode]=React.useState<'report'|'manage'>(management&&['teams','staff','scripts'].includes(sectionKey)?'manage':'report');const [visited,setVisited]=React.useState(mode==='manage');const [person,setPerson]=React.useState<number|null>(null);const heading=React.useRef<HTMLHeadingElement>(null);
 React.useEffect(()=>{if(section){heading.current?.focus({preventScroll:true});window.scrollTo({top:0})}},[section?.key]);
 const openMember=grants.accounts?(id:number)=>setPerson(id):undefined;
 const renderManagement=()=>{switch(management?.module){case 'teams':case 'broadcasts':return <OverviewPersonnelManagement mode={management.module} onOpenMember={openMember} onChanged={onRefresh}/>;case 'personnel':return <Accounts embedded/>;case 'training':return <AdminScriptsPage key={scriptId} initialScriptId={scriptId} canCreate={grants.training==='write'}/>;case 'attendance':return <AttendanceWorkspace grants={grants}/>;case 'notifications':return <Notifications grants={grants} initialOpen initialType="corrections"/>;default:return null}};
 return <section className="ov-page" dir="rtl">
 <nav className="ov-page-breadcrumb" aria-label="مسیر صفحه"><a href="#overview">نمای کلی</a><span aria-hidden="true">/</span><span>{section?.title||'جزئیات بخش'}</span></nav>
 {!data?<p role="status">{loading?'در حال دریافت اطلاعات…':'اطلاعات دریافت نشد.'}<button type="button" onClick={onRefresh}>تلاش دوباره</button></p>:!section?<div className="ov-page-denied" role="alert">این بخش در دسترس حساب شما نیست.<a href="#overview">بازگشت به نمای کلی</a></div>:<>
 <header className="ov-page-hero workspace-hero">
   <div className="ov-page-identity">
     <span className="ov-page-symbol" aria-hidden="true">{sectionKey==='teams'?'▦':section.group==='پرسنل'?'♙':section.group==='آزمون'?'◎':section.group==='ارتباطات'?'✉':'▤'}</span>
     <div><span className="ov-page-group">{section.group}</span><h1 ref={heading} tabIndex={-1}>{section.title}</h1></div>
   </div>
   <div className="ov-page-count"><strong>{section.unit==='seconds'?fa.format(Math.floor(section.value/60)):fa.format(section.value)}</strong><small>{section.unit==='seconds'?'دقیقه تعامل':'تعداد کل'}</small></div>
 </header>
 <nav className="ov-page-tabs workspace-segments" aria-label="نمای جزئیات و مدیریت">
   <button type="button" aria-pressed={mode==='report'} onClick={()=>setMode('report')}>گزارش و جزئیات</button>
   {management&&<button type="button" aria-pressed={mode==='manage'} onClick={()=>{setVisited(true);setMode('manage')}}>{management.title}</button>}
   <button type="button" className="ov-page-refresh" disabled={loading} onClick={onRefresh}>{loading?'در حال دریافت…':'↻ به‌روزرسانی گزارش'}</button>
 </nav>
 <div hidden={mode!=='report'} className="ov-page-panel"><Overview key={sectionKey} detailKey={sectionKey} data={data} loading={loading} onRefresh={onRefresh} onOpenMember={openMember} onOpenScript={grants.training?(id)=>{setScriptId(id);setVisited(true);setMode('manage')}:undefined}/></div>
 {(visited&&(management?.module!=='notifications'||mode==='manage'))&&<div hidden={mode!=='manage'} className="ov-page-panel"><React.Suspense fallback={<p role="status">در حال دریافت ابزارهای مدیریت…</p>}>{renderManagement()}</React.Suspense></div>}
 {person!==null&&openMember&&<React.Suspense fallback={<p role="status">در حال دریافت پرونده…</p>}><PersonnelFile userId={person} onClose={()=>setPerson(null)} onChanged={onRefresh}/></React.Suspense>}
 </>}
 </section>
}
