import React from 'react';
import './attendanceSuspensions.css';

type Person = {id:number; name:string; phone:string; active:boolean};
type Suspension = {id:number; user_id:number; name:string; phone:string; start_date:string; note:string};

async function request(url:string, method='GET', body?:unknown) {
    const response = await fetch(url, {
        method, credentials:'include', signal:AbortSignal.timeout(15000),
        headers:body ? {'Content-Type':'application/json','X-CSRFToken':document.cookie.split('; ').find(c=>c.startsWith('csrftoken='))?.slice(10)||''} : {},
        body:body ? JSON.stringify(body) : undefined,
    });
    if(response.status===204) return null;
    const data=await response.json();
    if(!response.ok) throw Error(data.detail||Object.values(data).flat().join('، ')||'عملیات انجام نشد.');
    return data;
}

export function AttendanceSuspensions({canWrite}:{canWrite:boolean}) {
    const [rows,setRows]=React.useState<Suspension[]>([]);
    const [people,setPeople]=React.useState<Person[]>([]);
    const [search,setSearch]=React.useState('');
    const [selected,setSelected]=React.useState<Person|null>(null);
    const [note,setNote]=React.useState('');
    const [loading,setLoading]=React.useState(true);
    const [busy,setBusy]=React.useState(false);
    const [error,setError]=React.useState('');
    const [searchError,setSearchError]=React.useState('');
    const [searching,setSearching]=React.useState(false);
    const [notice,setNotice]=React.useState('');
    const [revision,reload]=React.useReducer(n=>n+1,0);
    const lock=React.useRef(false);
    const url='/api/admin/attendance/leave/suspensions/';
    React.useEffect(()=>{
        let alive=true;
        setLoading(true);
        request(url).then(data=>{if(alive){setRows(data.results);setError('')}})
            .catch(e=>{if(alive)setError(e.message)})
            .finally(()=>{if(alive)setLoading(false)});
        return ()=>{alive=false};
    },[revision]);
    React.useEffect(()=>{
        let alive=true;
        setPeople([]);setSearchError('');
        if(!search.trim()) {setSearching(false);return}
        setSearching(true);
        const timer=setTimeout(()=>{
            request('/api/admin/attendance/leave/people/?'+new URLSearchParams({search,active:'1',page_size:'12'}))
                .then(data=>{if(alive)setPeople(data.results)})
                .catch(e=>{if(alive)setSearchError(e.message)})
                .finally(()=>{if(alive)setSearching(false)});
        },250);
        return ()=>{alive=false;clearTimeout(timer)};
    },[search]);
    async function change(userId:number, resume=false) {
        if(lock.current) return;
        lock.current=true;setBusy(true);setError('');setNotice('');
        try {
            await request(url,resume?'DELETE':'POST',{user_id:userId,note});
            setNotice(resume?'تعلیق پایان یافت. قوانین حضور از فردا اعمال می‌شوند.':'تعلیق از امروز ثبت شد. در روزهای تعلیق، جریمه خودکار حضور ثبت نمی‌شود.');
            setSelected(null);setSearch('');setNote('');reload();
        } catch(e) {setError((e as Error).message)}
        finally {lock.current=false;setBusy(false)}
    }
    return <section className="leave-page suspension-settings" dir="rtl" aria-label="تعلیق و مرخصی بدون حقوق">
        <header className="leave-approval-header"><span className="leave-approval-icon" aria-hidden="true">Ⅱ</span><div><p>وضعیت حضور پرسنل</p><h3>تعلیق · مرخصی بدون حقوق</h3></div></header>
        <div className="leave-body">
            <p className="suspension-description">افراد این فهرست همچنان همکار سازمان هستند و در روزهای تعلیق از جریمه‌های خودکار غیبت، تأخیر و بازگشت از مرخصی معاف‌اند. تعلیق از امروز شروع می‌شود؛ روز پایان تعلیق هم معاف است.</p>
            {error&&<p className="leave-alert" role="alert">{error} <button type="button" onClick={reload}>بارگذاری دوباره</button></p>}
            {notice&&<p className="leave-notice" role="status">{notice}</p>}
            {canWrite&&<form className="suspension-form" onSubmit={e=>{e.preventDefault();if(selected)void change(selected.id)}}>
                <fieldset disabled={busy||loading}>
                    <label>انتخاب پرسنل<input type="search" value={search} maxLength={100} placeholder="نام یا شماره همراه…" onChange={e=>{setSearch(e.target.value);setSelected(null)}}/></label>
                    {searchError&&<p className="leave-alert" role="alert">{searchError}</p>}
                    {searching&&<p role="status">در حال جست‌وجوی پرسنل…</p>}
                    {search.trim()&&!searching&&!searchError&&!people.length&&!selected&&<p role="status">فرد فعالی با این نام یا شماره پیدا نشد.</p>}
                    {!!people.length&&!selected&&<div className="suspension-search">{people.map(person=><button type="button" key={person.id} disabled={rows.some(row=>row.user_id===person.id)} onClick={()=>setSelected(person)}><strong>{person.name}</strong><bdi>{person.phone}</bdi>{rows.some(row=>row.user_id===person.id)&&<small>در تعلیق</small>}</button>)}</div>}
                    {selected&&<p className="suspension-selected">فرد انتخاب‌شده <strong>{selected.name}</strong></p>}
                    <label>توضیح تعلیق <small>اختیاری</small><textarea rows={2} value={note} maxLength={500} onChange={e=>setNote(e.target.value)}/></label>
                    <button className="leave-primary" disabled={!selected||busy||loading}>{busy?'در حال ذخیره…':'ثبت تعلیق از امروز'}</button>
                </fieldset>
            </form>}
            <div className="suspension-heading"><h4>افراد در تعلیق</h4><span>{new Intl.NumberFormat('fa-IR').format(rows.length)} نفر</span></div>
            {loading?<p role="status">در حال دریافت اطلاعات…</p>:!rows.length?<p className="leave-empty">فردی در وضعیت تعلیق نیست.</p>:<div className="suspension-list">{rows.map(row=><article key={row.id}>
                <div><h4>{row.name}</h4><small>از {new Date(row.start_date+'T12:00:00Z').toLocaleDateString('fa-IR',{timeZone:'Asia/Tehran'})}</small>{row.note&&<p>{row.note}</p>}</div>
                {canWrite&&<button disabled={busy} type="button" onClick={()=>{if(window.confirm('تعلیق '+row.name+' پایان یابد؟ معافیت امروز محفوظ است و قوانین حضور از فردا اعمال می‌شوند.'))void change(row.user_id,true)}}>پایان تعلیق</button>}
            </article>)}</div>}
        </div>
    </section>;
}
