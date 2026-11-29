import React from 'react';
import {SolarDateField,solarToday} from './SolarDateField';
import {newYear,normalizeRegistrationDate} from './RegistrationDateFilter';
import './leaveRules.css';

type Person={id:number;name:string};
type Audience={mode:'all'|'criteria'|'selected';user_ids:number[];excluded_user_ids:number[];team_ids:number[];active:string;role:string;training:string;profile_status:string;login_status:string;device_code_status:string;registered_from:string;registered_to:string};
type Rule={id:number;title:string;start_date:string;end_date:string;start_time:string|null;end_time:string|null;weekdays:number[];action:'block'|'manual';audience:Audience;enabled:boolean;updated_at:string};
const blankAudience=():Audience=>({mode:'all',user_ids:[],excluded_user_ids:[],team_ids:[],active:'1',role:'',training:'',profile_status:'',login_status:'',device_code_status:'',registered_from:'',registered_to:''});
const weekdays=[[5,'شنبه'],[6,'یکشنبه'],[0,'دوشنبه'],[1,'سه‌شنبه'],[2,'چهارشنبه'],[3,'پنجشنبه'],[4,'جمعه']] as const;
const fa=new Intl.NumberFormat('fa-IR');
function solar(value:string){
    const parts=new Intl.DateTimeFormat('en-US-u-ca-persian',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(value+'T12:00:00Z'));
    return ['year','month','day'].map(key=>parts.find(part=>part.type===key)!.value).join('/');
}
function gregorian(value:string){
    const normalized=normalizeRegistrationDate(value);
    if(!normalized)throw Error('تاریخ شمسی را کامل وارد کنید.');
    const [y,m,d]=normalized.split('/').map(Number);
    return new Date(newYear(y)+((m<=6?(m-1)*31:186+(m-7)*30)+d-1)*86400000).toISOString().slice(0,10);
}
async function api(url:string,method='GET',body?:unknown){
    const response=await fetch(url,{method,credentials:'include',signal:AbortSignal.timeout(15000),headers:body?{'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(c=>c.startsWith('csrftoken='))?.slice(10)||''}:{},body:body?JSON.stringify(body):undefined});
    if(response.status===204)return null;
    const data=await response.json();
    if(!response.ok)throw Error(data.detail||Object.values(data).flat().join('، ')||'عملیات انجام نشد.');
    return data;
}
export function LeaveRules({canWrite}:{canWrite:boolean}){
    const id=React.useId(),root='/api/admin/attendance/leave/rules/';
    const [rows,setRows]=React.useState<Rule[]>([]),[teams,setTeams]=React.useState<Person[]>([]);
    const [showForm,setShowForm]=React.useState(false);
    const formRef=React.useRef<HTMLFormElement>(null);
    const initialized=React.useRef(false);
    const [editing,setEditing]=React.useState<Rule|null>(null);
    const [title,setTitle]=React.useState(''),[from,setFrom]=React.useState(solarToday),[to,setTo]=React.useState(solarToday);
    const [timed,setTimed]=React.useState(false),[start,setStart]=React.useState('10:00'),[end,setEnd]=React.useState('18:00');
    const [days,setDays]=React.useState<number[]>([]),[action,setAction]=React.useState<'block'|'manual'>('manual');
    const [audience,setAudience]=React.useState<Audience>(blankAudience);
    const [query,setQuery]=React.useState(''),[people,setPeople]=React.useState<Person[]>([]),[picker,setPicker]=React.useState<'user_ids'|'excluded_user_ids'>('excluded_user_ids');
    const [names,setNames]=React.useState<Record<number,string>>({});
    const [preview,setPreview]=React.useState<{count:number;results:Person[]}|null>(null);
    const [loading,setLoading]=React.useState(true),[busy,setBusy]=React.useState(false),[searching,setSearching]=React.useState(false);
    const [error,setError]=React.useState(''),[searchError,setSearchError]=React.useState(''),[notice,setNotice]=React.useState('');
    const [version,reload]=React.useReducer(n=>n+1,0);
    const lock=React.useRef(false);
    const requestKey=React.useRef('');
    React.useEffect(()=>{
        let alive=true;setLoading(true);
        api(root).then(data=>{if(alive){setRows(data.results);setTeams(data.teams);if(!initialized.current){setShowForm(canWrite&&!data.results.length);initialized.current=true;}setNames(old=>({...old,...Object.fromEntries((data.people||[]).map((person:Person)=>[person.id,person.name]))}));setError('')}}).catch(e=>{if(alive)setError(e.message)}).finally(()=>{if(alive)setLoading(false)});
        return ()=>{alive=false};
    },[version]);
    React.useEffect(()=>{
        let alive=true;setPeople([]);setSearchError('');
        if(!query.trim()){setSearching(false);return}
        setSearching(true);
        const timer=setTimeout(()=>void api('/api/admin/attendance/leave/people/?'+new URLSearchParams({search:query,active:'',page_size:'30'})).then(data=>{if(alive){setPeople(data.results);setNames(old=>({...old,...Object.fromEntries(data.results.map((person:Person)=>[person.id,person.name]))}))}}).catch(e=>{if(alive)setSearchError(e.message)}).finally(()=>{if(alive)setSearching(false)}),250);
        return ()=>{alive=false;clearTimeout(timer)};
    },[query]);
    function update<K extends keyof Audience>(key:K,value:Audience[K]){setAudience(old=>({...old,[key]:value}));setPreview(null)}
    function reset(){requestKey.current='';setShowForm(false);setEditing(null);setTitle('');setFrom(solarToday());setTo(solarToday());setTimed(false);setStart('10:00');setEnd('18:00');setDays([]);setAction('manual');setAudience(blankAudience());setPreview(null);setQuery('')}
    function edit(row:Rule){setShowForm(true);setEditing(row);setTitle(row.title);setFrom(solar(row.start_date));setTo(solar(row.end_date));setTimed(!!row.start_time);setStart(row.start_time||'10:00');setEnd(row.end_time||'18:00');setDays(row.weekdays);setAction(row.action);setAudience({...blankAudience(),...row.audience});setPreview(null);setQuery('');setNotice('')}
    React.useEffect(()=>{if(editing)formRef.current?.scrollIntoView({behavior:'smooth',block:'start'})},[editing]);
    async function perform(work:()=>Promise<void>){
        if(lock.current)return;
        lock.current=true;setBusy(true);setError('');setNotice('');
        try{await work()}catch(e){setError((e as Error).message)}
        finally{lock.current=false;setBusy(false)}
    }
    async function save(event:React.FormEvent){
        event.preventDefault();
        await perform(async()=>{
            if(!editing&&!requestKey.current)requestKey.current=crypto.randomUUID();
            await api(root,editing?'PUT':'POST',{...(editing?{id:editing.id,updated_at:editing.updated_at}:{request_key:requestKey.current}),title,start_date:gregorian(from),end_date:gregorian(to),start_time:timed?start:null,end_time:timed?end:null,weekdays:days,action,audience,enabled:editing?.enabled??true});
            reset();setNotice('قانون ذخیره شد. درخواست‌های مطابق این قانون بررسی می‌شوند.');reload();
        });
    }
    const flip=(values:number[],key:number)=>values.includes(key)?values.filter(v=>v!==key):[...values,key];
    const select=(key:'active'|'role'|'training'|'profile_status'|'login_status'|'device_code_status',label:string,options:[string,string][])=> <label>{label}<select value={audience[key]} onChange={e=>update(key,e.target.value)}>{options.map(([value,text])=><option value={value} key={value}>{text}</option>)}</select></label>;
    return <section className="leave-page lr-rules" dir="rtl" aria-labelledby={id}>
        <header className="leave-approval-header"><span className="leave-approval-icon" aria-hidden="true">◷</span><div><p>کنترل درخواست‌ها در بازه مشخص</p><h3 id={id}>قوانین زمان‌بندی مرخصی</h3></div></header>
        <div className="leave-body">
            <p className="lrr-description">قانون بر تاریخ و ساعتِ مرخصیِ درخواستی اعمال می‌شود. هم‌پوشانی با بازه ممنوع، درخواست را مسدود می‌کند. در برخورد چند قانون، ممنوعیت اولویت دارد.</p>
            {error&&<p role="alert" className="leave-alert">{error} <button type="button" disabled={busy} onClick={reload}>بارگذاری دوباره</button></p>}
            {notice&&<p role="status" className="leave-notice">{notice}</p>}
            {canWrite&&!showForm&&<button className="leave-primary lrr-new" type="button" disabled={loading||busy} onClick={()=>{reset();setShowForm(true)}}>＋ ایجاد قانون جدید</button>}
            {canWrite&&showForm&&<form ref={formRef} className="lrr-form" onSubmit={save}><fieldset disabled={busy||loading}>
                <div className="lrr-form-heading"><h4>{editing?'ویرایش قانون':'قانون جدید'}</h4><button type="button" onClick={reset}>بستن فرم</button></div>
                <label>عنوان قانون<input required maxLength={120} value={title} onChange={e=>setTitle(e.target.value)} placeholder="مثلاً محدودیت مرخصی تیم فروش"/></label>
                <div className="lrr-grid"><SolarDateField id={id+'from'} label="از تاریخ (شمسی)" value={from} onChange={setFrom} invalid={false} description={id+'dates'}/><SolarDateField id={id+'to'} label="تا تاریخ (شمسی)" value={to} onChange={setTo} invalid={false} description={id+'dates'}/></div>
                <p className="lrr-hint" id={id+'dates'}>هر دو تاریخ در بازه قرار دارند. برای یک روز، تاریخ شروع و پایان را یکسان انتخاب کنید.</p>
                <label className="lrr-check"><input type="checkbox" checked={timed} onChange={e=>setTimed(e.target.checked)}/>محدودکردن به ساعت‌های مشخص در هر روز</label>
                {timed&&<div className="lrr-grid"><label>از ساعت<input type="time" required value={start} onChange={e=>setStart(e.target.value)}/></label><label>تا ساعت<input type="time" required value={end} onChange={e=>setEnd(e.target.value)}/></label></div>}
                <div className="lrr-days" role="group" aria-label="روزهای هفته">{weekdays.map(([value,text])=><button type="button" key={value} aria-pressed={days.includes(value)} onClick={()=>setDays(flip(days,value))}>{text}</button>)}</div>
                <p className="lrr-hint">بدون انتخاب روز هفته، قانون در تمام روزهای بازه اعمال می‌شود. ساعت‌ها به وقت تهران هستند.</p>
                <label>نوع محدودیت<select value={action} onChange={e=>setAction(e.target.value as 'block'|'manual')}><option value="manual">نیاز به تأیید مدیر · بدون تأیید خودکار</option><option value="block">ممنوعیت ثبت درخواست مرخصی</option></select></label>
                <label>مخاطبان قانون<select value={audience.mode} onChange={e=>{update('mode',e.target.value as Audience['mode']);setPicker(e.target.value==='selected'?'user_ids':'excluded_user_ids');setQuery('')}}><option value="all">همه افراد</option><option value="criteria">افراد مطابق فیلترها</option><option value="selected">افراد انتخاب‌شده</option></select></label>
                {audience.mode!=='all'&&<>
                    <div className="lrr-grid">
                        {select('active','وضعیت همکاری',[['1','فعال'],['0','پایان همکاری'],['','همه افراد']])}
                        {select('role','نوع حساب',[['','همه حساب‌ها'],['staff','مدیران'],['employee','کارکنان']])}
                        {select('training','وضعیت آموزش',[['','همه افراد'],['unfinished','اسکریپت ناتمام'],['completed','آموزش تکمیل‌شده'],['none','بدون اسکریپت']])}
                        {select('device_code_status','اتصال دستگاه',[['','همه افراد'],['entered','متصل'],['missing','بدون اتصال']])}
                    </div>
                    <div><h4>تیم‌های مشمول</h4><div className="lrr-days">{teams.map(team=><button key={team.id} type="button" aria-pressed={audience.team_ids.includes(team.id)} onClick={()=>update('team_ids',flip(audience.team_ids,team.id))}>{team.name}</button>)}</div><p className="lrr-hint">بدون انتخاب تیم، همه تیم‌ها بررسی می‌شوند. انتخاب چند تیم به معنی عضویت فعلی در حداقل یکی از آن‌هاست.</p></div>
                    <details><summary>فیلترهای تکمیلی</summary><div className="lrr-grid">
                        {select('profile_status','تکمیل اطلاعات',[['','همه افراد'],['complete','کامل'],['incomplete','ناقص'],['overdue','مهلت تکمیل گذشته']])}
                        {select('login_status','ورود به سامانه',[['','همه افراد'],['never','هنوز وارد نشده'],['logged_in','وارد شده']])}
                        <SolarDateField id={id+'registeredFrom'} label="ثبت‌نام از تاریخ" value={audience.registered_from} onChange={value=>update('registered_from',value)} invalid={false} description={id+'audience'}/>
                        <SolarDateField id={id+'registeredTo'} label="ثبت‌نام تا تاریخ" value={audience.registered_to} onChange={value=>update('registered_to',value)} invalid={false} description={id+'audience'}/>
                    </div></details>
                </>}
                <p className="lrr-hint" id={id+'audience'}>فیلترها هم‌زمان اعمال می‌شوند و عضویت تیم و وضعیت فرد هنگام ثبت درخواست بررسی می‌شود.</p>
                <div className="lrr-picker">
                    <label>انتخاب فرد برای<select value={picker} onChange={e=>{setPicker(e.target.value as typeof picker);setQuery('')}}><option value="user_ids" disabled={audience.mode!=='selected'}>افراد مشمول (حالت انتخاب‌شده)</option><option value="excluded_user_ids">استثناها · افراد مستثنا از قانون</option></select></label>
                    <label>جست‌وجوی پرسنل<input type="search" value={query} maxLength={100} placeholder="نام یا شماره همراه…" onChange={e=>{if(audience.mode!=='selected'&&picker==='user_ids')setPicker('excluded_user_ids');setQuery(e.target.value)}}/></label>
                    {searching&&<p role="status">در حال جست‌وجو…</p>}{searchError&&<p role="alert">{searchError}</p>}
                    <div className="lrr-people">{people.map(person=><label className="lrr-check" key={person.id}><input type="checkbox" checked={audience[picker].includes(person.id)} onChange={()=>update(picker,flip(audience[picker],person.id))}/>{person.name}</label>)}</div>
                    <div className="lrr-chips">{(['user_ids','excluded_user_ids'] as const).map(key=>(key==='user_ids'&&audience.mode!=='selected'?[]:audience[key]).map(uid=><button type="button" key={key+uid} onClick={()=>update(key,audience[key].filter(value=>value!==uid))} aria-label={'حذف '+(names[uid]||uid)+' از '+(key==='user_ids'?'افراد مشمول':'استثناها')}>{names[uid]||('#'+uid)} <small>{key==='excluded_user_ids'?'استثنا':''}</small> ×</button>))}</div>
                    <div className="lrr-selection"><span>{audience.mode==='selected'?fa.format(audience.user_ids.length)+' فرد انتخاب‌شده · ':''}{fa.format(audience.excluded_user_ids.length)} استثنا</span><button type="button" onClick={()=>{update('user_ids',[]);update('excluded_user_ids',[])}}>پاک‌کردن انتخاب افراد</button></div>
                </div>
                <div className="lrr-preview"><button type="button" onClick={()=>void perform(async()=>{setPreview(await api(root,'POST',{preview:true,audience}))})}>بررسی افراد مشمول</button>{preview&&<div role="status"><strong>{fa.format(preview.count)} نفر مطابق انتخاب فعلی</strong><p>{preview.results.map(person=>person.name).join('، ')}{preview.count>50?' …':''}</p></div>}</div>
                <button className="leave-primary lrr-save">{busy?'در حال ذخیره…':editing?'ذخیره تغییرات':'ثبت قانون'}</button>
            </fieldset></form>}
            <div className="lrr-list-heading"><h4>قوانین ثبت‌شده</h4><span>{fa.format(rows.length)} قانون</span></div>
            {loading?<p role="status">در حال دریافت قوانین…</p>:!rows.length?<p className="leave-empty">قانون زمان‌بندی ثبت نشده است.</p>:<div className="lrr-list">{rows.map(row=><article key={row.id} data-enabled={row.enabled}>
                <header><h4>{row.title}</h4><span className={'lrr-status '+row.action}>{row.enabled?row.action==='block'?'ثبت ممنوع':'تأیید مدیر':'غیرفعال'}</span></header>
                <p>{solar(row.start_date)} تا {solar(row.end_date)} · {row.start_time?row.start_time+' تا '+row.end_time:'تمام روز'}</p>
                <small>{row.weekdays.length?weekdays.filter(([value])=>row.weekdays.includes(value)).map(([,text])=>text).join('، '):'تمام روزهای هفته'} · {row.audience.mode==='all'?'همه افراد':row.audience.mode==='selected'?'افراد انتخاب‌شده':'مطابق فیلترها'}</small>
                <details className="lrr-rule-details"><summary>مخاطبان و شرایط</summary>
                    {row.audience.mode!=='all'&&<><p>{row.audience.active==='1'?'افراد فعال':row.audience.active==='0'?'افراد پایان همکاری‌یافته':'همه وضعیت‌های همکاری'}{row.audience.role==='staff'?' · مدیران':row.audience.role==='employee'?' · کارکنان':''}</p>
                    {!!row.audience.team_ids?.length&&<p>تیم‌ها: {row.audience.team_ids.map(uid=>teams.find(team=>team.id===uid)?.name||('#'+uid)).join('، ')}</p>}
                    {row.audience.training&&<p>آموزش: {({unfinished:'اسکریپت ناتمام',completed:'تکمیل‌شده',none:'بدون اسکریپت'} as Record<string,string>)[row.audience.training]}</p>}
                    {row.audience.device_code_status&&<p>دستگاه: {row.audience.device_code_status==='entered'?'متصل':'بدون اتصال'}</p>}
                    {row.audience.profile_status&&<p>اطلاعات: {({complete:'کامل',incomplete:'ناقص',overdue:'مهلت تکمیل گذشته'} as Record<string,string>)[row.audience.profile_status]}</p>}
                    {row.audience.login_status&&<p>ورود: {row.audience.login_status==='never'?'هنوز وارد نشده':'وارد شده'}</p>}
                    {(row.audience.registered_from||row.audience.registered_to)&&<p>ثبت‌نام از {row.audience.registered_from||'ابتدا'} تا {row.audience.registered_to||'بدون محدودیت'}</p>}
                    {row.audience.mode==='selected'&&<p>افراد: {row.audience.user_ids.map(uid=>names[uid]||('#'+uid)).join('، ')}</p>}</>}
                    <p>استثناها: {row.audience.excluded_user_ids?.length?row.audience.excluded_user_ids.map(uid=>names[uid]||('#'+uid)).join('، '):'ندارد'}</p>
                </details>
                {canWrite&&<footer><button type="button" disabled={busy} onClick={()=>edit(row)}>ویرایش</button><button type="button" disabled={busy} onClick={()=>void perform(async()=>{await api(root,'PATCH',{id:row.id,updated_at:row.updated_at,enabled:!row.enabled});if(editing?.id===row.id)reset();reload();setNotice('وضعیت قانون تغییر کرد.');})}>{row.enabled?'غیرفعال‌کردن':'فعال‌کردن'}</button><button type="button" disabled={busy} onClick={()=>{if(window.confirm('قانون «'+row.title+'» بایگانی شود؟'))void perform(async()=>{await api(root,'DELETE',{id:row.id,updated_at:row.updated_at});if(editing?.id===row.id)reset();reload();setNotice('قانون بایگانی شد.');})}}>بایگانی</button></footer>}
            </article>)}</div>}
        </div>
    </section>;
}
