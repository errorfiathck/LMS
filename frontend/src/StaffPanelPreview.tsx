import {MemberStatusFilter} from './MemberStatusFilter';
import {MemberPagination,useMemberPageSize} from './MemberPagination';
import React from 'react';
import {TrainingLoginWarning} from './TrainingMonitor';
import {LeavePage} from './Leave';
import {ProfileEditor,ProfileReminder,type Completion} from './Profile';
import {ChangeDetails,type Change} from './ProfileChanges';
import {StaffScriptsPage,type Script} from './Scripts';

type PanelUser={id:number;username:string;first_name:string;last_name:string;is_active:boolean};
type Identity={id:number;username:string;name:string;is_active:boolean};
type Item={kind?:string;id:string;title:string;body:string;created_at:string;read_at:string|null;audio_url?:string|null};
type PanelData={incomplete?:boolean;completion?:Completion;changes?:Change[];user:Identity;results:Script[]|Item[];next:string|null};
async function get<T>(url:string,signal?:AbortSignal):Promise<T> {
    const response=await fetch(url,{credentials:'include',signal});
    const body=await response.json().catch(()=>({}));
    if(!response.ok){if(response.status===401)window.dispatchEvent(new Event('hamrah-admin-session-invalid'));throw new Error(body.detail||'دریافت اطلاعات انجام نشد. دوباره تلاش کنید.')}
    return body;
}
const label=(u:PanelUser)=>`${`${u.first_name} ${u.last_name}`.trim()||u.username} · ${u.username}${u.is_active?'':' · پایان همکاری'}`;

export function StaffPanelUserPicker({value,username,onChange,disabled}:{value:string;username:string;onChange:(value:string)=>Promise<void>;disabled:boolean}) {
    const [pageSize,setPageSize]=useMemberPageSize();const [page,setPage]=React.useState(1);const [count,setCount]=React.useState(0);
    const [status,setStatus]=React.useState('1');
    const [search,setSearch]=React.useState('');const [version,setVersion]=React.useState(0);
    const [users,setUsers]=React.useState<PanelUser[]>([]);
    const [loading,setLoading]=React.useState(true);const [error,setError]=React.useState('');
    const saved=React.useRef(new Map<string,PanelUser>());const request=React.useRef(0);
    React.useEffect(()=>{
        const controller=new AbortController();const current=++request.current;setLoading(true);setError('');
        const timer=window.setTimeout(()=>{void get<{results:PanelUser[];count:number}>(`/api/admin/users/?page_size=${pageSize}&page=${page}&active=${status}&search=${encodeURIComponent(search.trim())}`,controller.signal).then(data=>{
            if(current!==request.current)return;data.results.forEach(u=>saved.current.set(String(u.id),u));setUsers(data.results);setCount(data.count);
        }).catch(e=>{if(!controller.signal.aborted&&current===request.current){setUsers([]);setError(e instanceof Error?e.message:'دریافت کاربران انجام نشد.')}}).finally(()=>{if(!controller.signal.aborted&&current===request.current)setLoading(false)})},250);
        return()=>{controller.abort();window.clearTimeout(timer)};
    },[search,page,pageSize,status,version]);
    React.useEffect(()=>setPage(1),[search,pageSize,status]);
    const chosen=value?saved.current.get(value):undefined;
    const visible=users.filter(u=>u.username!==username);
    return <section className="staff-panel-selector" aria-label="انتخاب کاربر برای مشاهده پنل"><div className="staff-panel-selector-heading"><div><h2>نمایش پنل کاربر</h2><p>کاربر را با نام یا شماره پیدا کنید. نمایش حساب دیگر فقط برای مشاهده است.</p></div>{disabled&&<span role="status">در حال ذخیره فعالیت‌ها…</span>}</div><div className="staff-panel-selector-fields"><label>جست‌وجوی کاربر<input type="search" value={search} disabled={disabled} onChange={e=>setSearch(e.target.value)} placeholder="نام یا شماره تلفن…"/></label><MemberStatusFilter value={status} onChange={v=>{setStatus(v);setPage(1)}} disabled={disabled} label="وضعیت همکاری کاربران"/><label>کاربر انتخاب‌شده<select aria-label="کاربر انتخاب‌شده" value={value} disabled={disabled} onChange={e=>void onChange(e.target.value)}><option value="">حساب خودم ({username})</option>{value&&!visible.some(u=>String(u.id)===value)&&<option value={value}>{chosen?label(chosen):`کاربر ${value}`}</option>}{visible.map(u=><option value={u.id} key={u.id}>{label(u)}</option>)}</select></label></div>{loading&&<p role="status">در حال دریافت کاربران…</p>}{error&&<div role="alert">{error}<button type="button" onClick={()=>setVersion(v=>v+1)}>تلاش دوباره</button></div>}{!loading&&!error&&!visible.length&&<p>کاربری مطابق جست‌وجو پیدا نشد.</p>}<MemberPagination size={pageSize} onSize={setPageSize} page={page} onPage={setPage} count={count} disabled={loading||disabled} label="انتخاب پنل کاربر"/></section>;
}

export function StaffPanelPreview({userId,page,onProfile}:{userId:string;page:'scripts'|'notifications'|'messages'|'profile'|'leave';onProfile?:()=>void}) {
    const [data,setData]=React.useState<PanelData|null>(null);const [error,setError]=React.useState('');const [loading,setLoading]=React.useState(true);const [more,setMore]=React.useState(false);const [version,setVersion]=React.useState(0);
    const epoch=React.useRef(0);
    React.useEffect(()=>{
        const controller=new AbortController();const current=++epoch.current;setLoading(true);setData(null);setError('');setMore(false);
        void get<PanelData>(`/api/admin/users/${encodeURIComponent(userId)}/staff-panel/?section=${page}`,controller.signal).then(result=>{if(current===epoch.current)setData(result)}).catch(e=>{if(!controller.signal.aborted&&current===epoch.current)setError(e instanceof Error?e.message:'دریافت پنل انجام نشد.')}).finally(()=>{if(!controller.signal.aborted&&current===epoch.current)setLoading(false)});
        return()=>{controller.abort();epoch.current++};
    },[userId,page,version]);
    return <div className="staff-panel-preview"><div className="staff-panel-preview-banner" role="status"><div><strong>{data?`در حال مشاهده پنل ${data.user.name}`:'نمایش پنل کاربر انتخاب‌شده'}</strong><p>{data&&<bdi>{data.user.username} · </bdi>}نمایش فقط‌خواندنی است؛ فعالیت، پاسخ‌ها، اعلان‌ها و نتایج کاربر تغییر نمی‌کنند.{data&&!data.user.is_active&&' همکاری این فرد پایان یافته است.'}</p></div><button type="button" disabled={loading} onClick={()=>setVersion(v=>v+1)}>به‌روزرسانی نمایش</button></div>{loading?<p role="status">در حال دریافت پنل کاربر…</p>:error?<div className="notice" role="alert">{error}<button type="button" onClick={()=>setVersion(v=>v+1)}>تلاش دوباره</button></div>:data&&<><TrainingLoginWarning viewerKey={`preview:${userId}`} incomplete={data.incomplete??false}/>{data.completion&&<ProfileReminder status={data.completion} onOpen={()=>onProfile?.()}/>} {page==='profile'?<><ProfileEditor key={version} readOnly previewEndpoint={`/api/admin/users/${userId}/staff-panel/?section=profile`}/>{data.changes?.map(item=><details className="pc-history" key={item.id}><summary>درخواست اصلاح · {new Date(item.created_at).toLocaleDateString('fa-IR')}</summary><ChangeDetails item={item}/></details>)}</>:page==='leave'?<LeavePage previewUserId={userId}/>:page==='scripts'?<StaffScriptsPage key={`${userId}-${version}`} previewScripts={data.results as Script[]} onPreviewRefresh={()=>setVersion(v=>v+1)}/>:<section><h1>{page==='notifications'?'اعلان‌های کاربر':'پیام‌های کاربر'}</h1><div className="notifications-list">{(data.results as Item[]).map(item=><article className={`notification-item ${item.kind==='fine_recorded'?'fine-notification ':''}${item.read_at?'read':'unread'}`} key={item.id}><div className="direct-message-content"><b>{item.title}</b><p className="message-body">{item.body}</p>{item.audio_url&&<audio controls preload="none" src={item.audio_url}/>}<small>{new Date(item.created_at).toLocaleString('fa-IR')} · {item.read_at?'خوانده‌شده':'خوانده‌نشده'}</small></div></article>)}{!data.results.length&&<p className="empty-state">موردی برای نمایش وجود ندارد.</p>}</div>{data.next&&<button disabled={more} type="button" onClick={async()=>{
        const current=epoch.current;setMore(true);try{const result=await get<PanelData>(data.next!);if(current===epoch.current)setData(old=>old?{...old,results:[...(old.results as Item[]),...(result.results as Item[])],next:result.next}:old)}catch(e){if(current===epoch.current)setError(e instanceof Error?e.message:'دریافت اطلاعات انجام نشد.')}finally{if(current===epoch.current)setMore(false)}
    }}>نمایش بیشتر</button>}</section>}</>}</div>;
}
