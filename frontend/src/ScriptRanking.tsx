import {RegistrationDateFilter} from './RegistrationDateFilter';
import {RankingAttempts} from './RankingAttempts';
import React from 'react';

type Status = 'taking_test' | 'completed' | 'active' | 'failed';
type Ranking = {user_id:number;name:string;rank:number|null;average_score:number|null;best_score:number|null;graded_attempts:number;status:Status};
type Snapshot = {updated_at:string;results:Ranking[]};
const labels: Record<Status,string> = {taking_test:'در حال آزمون',completed:'تکمیل‌شده',active:'در حال آموزش',failed:'پایان بدون قبولی'};
const scoreFormat = new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const number = new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const time = new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',timeStyle:'medium'});

export function ScriptRanking({scriptId}:{scriptId:string}) {
    const [snapshot,setSnapshot] = React.useState<Snapshot>();
    const [error,setError] = React.useState(false);
    const [range,setRange] = React.useState({from:'',to:''});
    const dates = new URLSearchParams({date_from:range.from,date_to:range.to}).toString();
    const [status,setStatus] = React.useState('');
    const [query,setQuery] = React.useState('');
    const [member,setMember] = React.useState<Ranking>();
    const [refresh,setRefresh] = React.useState(0);

    React.useEffect(() => {
        const controller = new AbortController();
        let inFlight = false;
        const load = async () => {
            if (inFlight || document.hidden) return;
            inFlight = true;
            try {
                const response = await fetch(`/api/admin/scripts/${scriptId}/ranking/?${dates}`,{signal:controller.signal,cache:'no-store'});
                if (!response.ok) throw new Error('Ranking unavailable');
                const next:Snapshot = await response.json();
                if (!controller.signal.aborted) {setSnapshot(next);setError(false)}
            } catch {
                if (!controller.signal.aborted) setError(true);
            } finally {
                inFlight = false;
            }
        };
        void load();
        const timer = window.setInterval(load,5000);
        document.addEventListener('visibilitychange',load);
        return () => {controller.abort();window.clearInterval(timer);document.removeEventListener('visibilitychange',load)};
    },[scriptId,refresh,dates]);

    const rows = snapshot?.results.filter(row => (!status || row.status === status) && row.name.replace(/[يى]/g,'ی').replace(/ك/g,'ک').toLocaleLowerCase().includes(query.trim().replace(/[يى]/g,'ی').replace(/ك/g,'ک').toLocaleLowerCase())) ?? [];
    return <section className="sx-panel sm-ranking" dir="rtl">
        <div className="sx-panel-title"><div><h2>رتبه‌بندی اعضا</h2><p className="sx-caption">رتبه بر اساس میانگین درصد همه تلاش‌های نمره‌دار در آزمون‌های این اسکریپت است. امتیازهای برابر رتبه یکسان دارند.</p></div><button type="button" className="sm-button" onClick={()=>setRefresh(value=>value+1)}>به‌روزرسانی</button></div>
        <RegistrationDateFilter from={range.from} to={range.to} title="بازه تاریخ شروع آزمون" emptyLabel="همه تاریخ‌های آزمون" onApply={(from,to)=>{if(from===range.from&&to===range.to)return;setSnapshot(undefined);setError(false);setRange({from,to})}}/>
        <div className="sm-library-tools sm-ranking-tools">
            <label className="sm-search"><input type="search" aria-label="جست‌وجوی عضو" placeholder="جست‌وجوی عضو…" value={query} onChange={e=>setQuery(e.target.value)}/></label>
            <select aria-label="وضعیت عضو" value={status} onChange={e=>setStatus(e.target.value)}><option value="">همه وضعیت‌ها</option>{Object.entries(labels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
            {snapshot&&<small>آخرین به‌روزرسانی {time.format(new Date(snapshot.updated_at))}</small>}
        </div>
        {error&&<p className="notice" role="alert">{snapshot?'به‌روزرسانی انجام نشد. نتایج آخرین دریافت نمایش داده می‌شوند.':'دریافت رتبه‌بندی انجام نشد.'}</p>}
        {!snapshot&&!error&&<p role="status">در حال دریافت رتبه‌بندی…</p>}
        {snapshot&&<div className="sm-ranking-count">
            <strong>جدول رتبه‌بندی</strong><span>{number.format(rows.length)} از {number.format(snapshot.results.length)} عضو</span>
            {(query||status)&&<button type="button" className="sm-button" onClick={()=>{setQuery('');setStatus('')}}>پاک کردن فیلتر اعضا</button>}
        </div>}
        {snapshot&&(rows.length?<div className="sm-ranking-list"><table aria-label="رتبه‌بندی اعضا">
            <thead><tr>{['رتبه','عضو','میانگین امتیاز','بالاترین امتیاز','تلاش‌های نمره‌دار','وضعیت'].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
            <tbody>{rows.map(row=><tr key={row.user_id}>
                <td data-label="رتبه"><span className="sm-ranking-rank" data-rank={row.rank??undefined}>{row.rank===null?'—':number.format(row.rank)}</span></td>
                <td data-label="عضو"><button type="button" className="sm-button ranking-member-button" aria-haspopup="dialog" onClick={()=>setMember(row)}><strong>{row.name}</strong><span aria-hidden="true">‹</span></button></td>
                <td data-label="میانگین امتیاز">{row.average_score==null?<span className="sm-ranking-muted">در انتظار نمره</span>:<strong className="sm-ranking-score"><bdi>{scoreFormat.format(row.average_score)}٪</bdi></strong>}</td>
                <td data-label="بالاترین امتیاز">{row.best_score==null?<span className="sm-ranking-muted">—</span>:<bdi>{scoreFormat.format(row.best_score)}٪</bdi>}</td>
                <td data-label="تلاش‌های نمره‌دار">{number.format(row.graded_attempts)}</td>
                <td data-label="وضعیت"><span className="sm-ranking-status" data-status={row.status}>{labels[row.status]}</span></td>
            </tr>)}</tbody>
        </table></div>:<p className="sm-ranking-empty" role="status">{snapshot.results.length?'عضوی با این فیلترها پیدا نشد.':'عضوی در این بازه برای رتبه‌بندی وجود ندارد.'}</p>)}
        {member&&<RankingAttempts scriptId={scriptId} member={member} dates={dates} onClose={()=>setMember(undefined)}/>}
    </section>;
}
