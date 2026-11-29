import {MemberScriptSettingsButton} from './MemberScriptSettings';
import React from 'react';
import {MemberProgressDetail} from './MemberProgressDetail';
import './script-restart.css';
import type {Script} from './Scripts';

type Team = {id:number;name:string};
type Member = {
    id:string;user_id:number;name:string;username:string;outcome:string;active_quiz:boolean;admin_completed?:boolean;
    stage_id:string|null;completed_stages:number;total_stages:number;teams:Team[];
};
type History={id:string;member:string;created_at:string;stage:string;snapshot:{reason?:string;previous_outcome?:string;archived_state?:{progress:{resource_title:string;state:string;engaged_seconds:number;quiz_score:number|null}[]}}};
type Request = <T>(url:string,method?:string,data?:unknown)=>Promise<T>;
const status:Record<string,string> = {active:'در حال آموزش',completed:'تکمیل‌شده',failed:'پایان بدون قبولی'};
const numbers = new Intl.NumberFormat('fa-IR');
const pageSize = 25;
const emptyFilters = {query:'',outcome:'',team:'',stage:'',quiz:''};

function searchable(value:string) {
    return value.normalize('NFKC').toLowerCase().replace(/ي/g,'ی').replace(/ك/g,'ک')
        .replace(/[۰-۹٠-٩]/g,digit=>String(digit.charCodeAt(0) - (digit >= '۰' ? 0x06f0 : 0x0660))).trim();
}

export function ScriptRestart({script,request}:{script:Script;request:Request}) {
    const url = `/api/admin/scripts/${script.id}/restart/`;
    const [resultsMember,setResultsMember]=React.useState<Member>();
    const [history,setHistory]=React.useState<History[]>([]);
    const [completionHistory,setCompletionHistory]=React.useState<History[]>([]);
    const [operation,setOperation]=React.useState<'restart'|'complete'>('restart');
    const completing=operation==='complete';
    const eligible=(row:Member)=>!row.active_quiz&&(!completing||row.outcome!=='completed');
    const [mode,setMode]=React.useState<'beginning'|'stage'>('beginning');
    const [members,setMembers] = React.useState<Member[]>();
    const [selected,setSelected] = React.useState<Set<string>>(new Set());
    const [filters,setFilters] = React.useState(emptyFilters);
    const [page,setPage] = React.useState(0);
    const [stage,setStage] = React.useState(script.resources[0]?.id ?? '');
    const [reason,setReason] = React.useState('');
    const [confirmed,setConfirmed] = React.useState(false);
    const [busy,setBusy] = React.useState(false);
    const [loading,setLoading] = React.useState(true);
    const [error,setError] = React.useState('');
    const [notice,setNotice] = React.useState('');
    const [refresh,setRefresh] = React.useState(0);

    React.useEffect(() => {
        let current = true;
        setLoading(true);
        request<{assignments:Member[];history:History[];completion_history?:History[]}>(url).then(data=>{
            if (!current) return;
            setMembers(data.assignments);
            setHistory(data.history ?? []);
            setCompletionHistory(data.completion_history ?? []);
            const eligibleIds = new Set(data.assignments.filter(eligible).map(row=>row.id));
            setSelected(old=>new Set([...old].filter(id=>eligibleIds.has(id))));
            setConfirmed(false);
        }).catch(reason=>{
            if(current)setError(reason.message);
        }).finally(()=>{
            if(current)setLoading(false);
        });
        return ()=>{current=false};
    },[url,request,refresh,completing]);

    const stageNames = new Map(script.resources.map(resource=>[resource.id,resource.title]));
    const teams = [...new Map(members?.flatMap(row=>row.teams.map(team=>[team.id,team] as const))).values()];
    const query = searchable(filters.query);
    const matching = (members??[]).filter(row=>
        (!query || searchable(`${row.name} ${row.username}`).includes(query)) &&
        (!filters.outcome || row.outcome===filters.outcome) &&
        (!filters.team || (filters.team==='none' ? !row.teams.length : row.teams.some(team=>String(team.id)===filters.team))) &&
        (!filters.stage || (filters.stage==='none' ? !row.stage_id : row.stage_id===filters.stage)) &&
        (!filters.quiz || row.active_quiz===(filters.quiz==='active'))
    );
    const currentPage = Math.min(page,Math.max(0,Math.ceil(matching.length/pageSize)-1));
    const visible = matching.slice(currentPage*pageSize,(currentPage+1)*pageSize);
    const index = script.resources.findIndex(resource=>resource.id===stage);
    const chosen = (members??[]).filter(row=>selected.has(row.id) && eligible(row));
    const hidden = chosen.filter(row=>!matching.includes(row)).length;
    const terminal = chosen.filter(row=>row.outcome!=='active').length;

    function changeOperation(next:typeof operation) {
        if(next===operation)return;
        setOperation(next);
        setSelected(new Set());
        setConfirmed(false);
        setReason('');
        setError('');
        setNotice('');
    }

    function select(ids:string[], checked:boolean) {
        setSelected(previous=>{
            const next = new Set(previous);
            for (const id of ids) {
                if (checked) next.add(id);
                else next.delete(id);
            }
            return next;
        });
        setConfirmed(false);
    }

    function changeFilter(key:keyof typeof emptyFilters,value:string) {
        setFilters(previous=>({...previous,[key]:value}));
        setPage(0);
        setConfirmed(false);
    }

    async function apply(event:React.FormEvent) {
        event.preventDefault();
        if (!confirmed || !chosen.length || (!completing&&index<0) || !script.resources.length || busy || loading) return;
        setBusy(true);
        setError('');
        setNotice('');
        try {
            const result = await request<{updated:number;unchanged?:number}>(url,'POST',{
                operation, ...(!completing?{stage_id:stage}:{}), assignment_ids:chosen.map(row=>row.id), reason, confirm:true,
            });
            setNotice(completing
                ? `پیشرفت اسکریپت برای ${numbers.format(result.updated)} عضو روی ۱۰۰٪ ثبت شد.${result.unchanged?` ${numbers.format(result.unchanged)} عضو قبلاً تکمیل شده بودند.`:''}`
                : `نقطه شروع برای ${numbers.format(result.updated)} عضو تنظیم شد.`);
            setSelected(new Set());
            setConfirmed(false);
            setReason('');
            setRefresh(value=>value+1);
        } catch (failure) {
            setError(failure instanceof Error?failure.message:'تغییر پیشرفت انجام نشد.');
            setConfirmed(false);
            setRefresh(value=>value+1);
        } finally {
            setBusy(false);
        }
    }

    return <section className="sx-panel rc-panel" dir="rtl">
        <div className="sx-panel-title rc-heading"><div><span className="rc-kicker">مدیریت مسیر یادگیری</span><h2>کنترل پیشرفت اعضا</h2><p className="sx-caption">برای یک عضو یا چند نفر، نقطه شروع را تغییر دهید یا پایان مسیر را ثبت کنید.</p></div>
            <button type="button" className="sm-button" disabled={loading||busy} onClick={()=>{setError('');setRefresh(value=>value+1)}}>به‌روزرسانی اعضا</button>
        </div>
        <div className="rc-stats"><div><strong>{numbers.format(members?.length??0)}</strong><span>عضو مسیر</span></div><div><strong>{numbers.format(members?.filter(row=>row.outcome==='completed').length??0)}</strong><span>مسیر تکمیل‌شده</span></div><div><strong>{numbers.format(chosen.length)}</strong><span>عضو انتخاب‌شده</span></div></div>
        <div className="rc-modes rc-operations" role="group" aria-label="نوع تغییر پیشرفت">
            <button type="button" disabled={busy} aria-pressed={!completing} onClick={()=>changeOperation('restart')}>
                <span className="rc-operation-icon" aria-hidden="true">↻</span><strong>شروع دوباره مسیر</strong><span>از ابتدا یا مرحله‌ای که شما انتخاب می‌کنید.</span>
            </button>
            <button type="button" disabled={busy} aria-pressed={completing} onClick={()=>changeOperation('complete')}>
                <span className="rc-operation-icon" aria-hidden="true">✓</span><strong>ثبت پیشرفت ۱۰۰٪</strong><span>پایان مسیر برای اعضای انتخابی، با حفظ سابقه آزمون‌ها.</span>
            </button>
        </div>
        {error&&<p role="alert" className="notice">{error}</p>}
        {notice&&<p role="status" className="success-notice">{notice}</p>}
        {loading&&<p role="status">در حال دریافت اعضا…</p>}
        {members&&!members.length&&<p>این اسکریپت هنوز به عضوی اختصاص داده نشده است.</p>}
        {!!members?.length&&<form className="sx-form" onSubmit={apply}>
            <fieldset className="sm-resource-fields" disabled={busy||loading}>
                <h3 className="rc-section-title">انتخاب اعضا</h3><div className="sm-library-tools rc-filters">
                    <label className="sm-search"><input aria-label="جست‌وجوی عضو" placeholder="نام یا شماره تلفن…" value={filters.query} onChange={event=>changeFilter('query',event.target.value)}/></label>
                    <select aria-label="وضعیت پیشرفت" value={filters.outcome} onChange={event=>changeFilter('outcome',event.target.value)}><option value="">همه وضعیت‌ها</option>{Object.entries(status).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
                    <select aria-label="تیم" value={filters.team} onChange={event=>changeFilter('team',event.target.value)}><option value="">همه تیم‌ها</option><option value="none">بدون تیم</option>{teams.map(team=><option key={team.id} value={team.id}>{team.name}</option>)}</select>
                    <select aria-label="مرحله فعلی" value={filters.stage} onChange={event=>changeFilter('stage',event.target.value)}><option value="">همه مراحل فعلی</option><option value="none">بدون مرحله فعال</option>{script.resources.map(resource=><option key={resource.id} value={resource.id}>{resource.title}</option>)}</select>
                    <select aria-label="وضعیت آزمون" value={filters.quiz} onChange={event=>changeFilter('quiz',event.target.value)}><option value="">همه وضعیت‌های آزمون</option><option value="active">آزمون باز</option><option value="idle">بدون آزمون باز</option></select>
                    <button type="button" className="sm-button" onClick={()=>{setFilters(emptyFilters);setPage(0);setConfirmed(false)}}>پاک‌کردن فیلترها</button>
                </div>
                <div className="sm-library-tools">
                    <small>{numbers.format(matching.length)} نتیجه · {numbers.format(chosen.length)} انتخاب‌شده {hidden>0&&`· ${numbers.format(hidden)} خارج از فیلتر فعلی`}</small>
                    <button type="button" className="sm-button" disabled={!matching.some(eligible)} onClick={()=>select(matching.filter(eligible).map(row=>row.id),true)}>انتخاب نتایج قابل اعمال</button>
                    <button type="button" className="sm-button" disabled={!chosen.length} onClick={()=>{setSelected(new Set());setConfirmed(false)}}>لغو همه انتخاب‌ها</button>
                </div>
                {matching.length===0?<p>عضوی مطابق فیلترها پیدا نشد.</p>:<div className="sx-table-scroll"><table className="rc-roster">
                    <thead><tr><th scope="col">انتخاب</th><th scope="col">عضو</th><th scope="col">تیم</th><th scope="col">وضعیت</th><th scope="col">مرحله فعلی</th><th scope="col">مراحل تکمیل‌شده</th><th scope="col">سوابق</th></tr></thead>
                    <tbody>{visible.map(row=><tr key={row.id}>
                        <td><input type="checkbox" aria-label={`انتخاب ${row.name}`} disabled={!eligible(row)} checked={selected.has(row.id)} onChange={event=>select([row.id],event.target.checked)}/></td>
                        <td data-label="عضو"><strong>{row.name}</strong><MemberScriptSettingsButton scriptId={script.id} userId={row.user_id}/><small className="rc-phone" dir="ltr">{row.username}</small></td><td data-label="تیم">{row.teams.map(team=>team.name).join('، ')||'—'}</td>
                        <td data-label="وضعیت"><span className="rc-badge" data-state={row.active_quiz?'blocked':row.outcome}>{row.active_quiz?'آزمون باز':row.admin_completed?'۱۰۰٪ · تکمیل به‌دست مدیر':status[row.outcome]??row.outcome}</span></td>
                        <td data-label="مرحله فعلی">{row.stage_id?stageNames.get(row.stage_id)??'—':'—'}</td>
                        <td data-label="مراحل تکمیل‌شده">{numbers.format(row.completed_stages)} / {numbers.format(row.total_stages)}</td>
                        <td data-label="سوابق"><button type="button" className="sm-button" aria-haspopup="dialog"
                            aria-label={`مشاهده نتایج ${row.name}`} onClick={()=>setResultsMember(row)}>مشاهده نتایج</button></td>
                    </tr>)}</tbody>
                </table></div>}
                {matching.length>pageSize&&<nav className="sm-library-tools" aria-label="صفحه‌بندی اعضا">
                    <button type="button" className="sm-button" disabled={!currentPage} onClick={()=>setPage(currentPage-1)}>قبلی</button>
                    <span>صفحه {numbers.format(currentPage+1)} از {numbers.format(Math.ceil(matching.length/pageSize))}</span>
                    <button type="button" className="sm-button" disabled={(currentPage+1)*pageSize>=matching.length} onClick={()=>setPage(currentPage+1)}>بعدی</button>
                </nav>}
                {!completing&&<div className="rc-destination"><h3>مسیر از کجا شروع شود؟</h3><div className="rc-modes" role="group" aria-label="روش شروع دوباره">
                    <button type="button" aria-pressed={mode==='beginning'} onClick={()=>{setMode('beginning');setStage(script.resources[0]?.id??'');setConfirmed(false)}}><strong>↻ شروع دوباره از ابتدا</strong><span>همه مراحل برای یک دور تازه آماده می‌شوند.</span></button>
                    <button type="button" aria-pressed={mode==='stage'} onClick={()=>{setMode('stage');setConfirmed(false)}}><strong>↳ شروع از مرحله دلخواه</strong><span>مرحله شروع را متناسب با نیاز عضو انتخاب کنید.</span></button>
                </div>{mode==='stage'&&<label>مرحله شروع<select value={stage} onChange={event=>{setStage(event.target.value);setConfirmed(false)}}>
                    {script.resources.map((resource,i)=><option key={resource.id} value={resource.id}>{numbers.format(i+1)} · {resource.title}</option>)}
                </select></label>}</div>}
                <label>دلیل تغییر برای گزارش مدیریت (اختیاری)<textarea maxLength={500} rows={2} value={reason} onChange={event=>{setReason(event.target.value);setConfirmed(false)}}/></label>
                {completing&&<div className="rc-completion-note" role="note"><span className="rc-operation-icon" aria-hidden="true">✓</span><div><strong>پایان مسیر به‌دست مدیر</strong><p>مراحل باقی‌مانده برای اعضای انتخابی تکمیل می‌شوند. نمره‌ها، پاسخ‌ها و سوابق آزمون حفظ می‌شوند. آزمون‌های قبول‌نشده همچنان برای دریافت گواهی لازم‌اند. اعضایی که آزمون باز دارند یا مسیرشان قبلاً تکمیل شده، قابل انتخاب نیستند.</p></div></div>}
                {!completing&&index>=0&&<p className="notice">دور تازه از «{stageNames.get(stage)}» برای {numbers.format(chosen.length)} عضو آغاز می‌شود. پیشرفت فعلی پیش از تغییر در سوابق شروع دوباره ذخیره می‌شود. {terminal>0&&`${numbers.format(terminal)} پرونده پایان‌یافته دوباره فعال می‌شود. `}{index>0?'مراحل ناتمام قبلی بدون نمره رد می‌شوند. ':''}سوابق تلاش‌ها حفظ می‌شود و اعضا پیام دریافت می‌کنند.</p>}
                {chosen.length>0&&<details><summary>مشاهده اعضای انتخاب‌شده ({numbers.format(chosen.length)})</summary><ul>{chosen.map(row=><li key={row.id}>{row.name} <button type="button" className="sm-button" aria-label={`حذف ${row.name} از انتخاب`} onClick={()=>select([row.id],false)}>حذف</button></li>)}</ul></details>}
                <label><span><input type="checkbox" disabled={!chosen.length} checked={confirmed} onChange={event=>setConfirmed(event.target.checked)}/> {completing?'تکمیل مسیر':'تغییر پیشرفت'} برای {numbers.format(chosen.length)} عضو را تأیید می‌کنم.</span></label>
            </fieldset>
            <div className="rc-submit"><button className="sm-button accent" disabled={!confirmed||!chosen.length||(!completing&&index<0)||!script.resources.length||busy||loading}>{busy?'در حال ثبت…':completing?'✓ ثبت پیشرفت ۱۰۰٪':mode==='beginning'?'شروع دوباره از ابتدا':'اعمال مرحله شروع'}</button></div>
        </form>}
        {completing?<details className="rc-history"><summary>سوابق تکمیل به‌دست مدیر <span>{numbers.format(completionHistory.length)} مورد اخیر</span></summary>
            {!completionHistory.length?<p>هنوز تکمیلی به‌دست مدیر ثبت نشده است.</p>:completionHistory.map(item=><article key={item.id}><header><strong>{item.member}</strong><time dateTime={item.created_at}>{new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Tehran'}).format(new Date(item.created_at))}</time></header><p>وضعیت پیشین: {status[item.snapshot.previous_outcome??'']??'—'}</p>{item.snapshot.reason&&<p dir="auto">{item.snapshot.reason}</p>}</article>)}
        </details>:<details className="rc-history"><summary>سوابق شروع دوباره <span>{numbers.format(history.length)} مورد اخیر</span></summary>
            {!history.length?<p>هنوز شروع دوباره‌ای ثبت نشده است.</p>:history.map(item=><article key={item.id}><header><strong>{item.member}</strong><time>{new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeStyle:'short',timeZone:'Asia/Tehran'}).format(new Date(item.created_at))}</time></header><p>شروع از {item.stage} · وضعیت پیشین {status[item.snapshot.previous_outcome??'']??'—'}</p>{item.snapshot.reason&&<p>{item.snapshot.reason}</p>}
                {item.snapshot.archived_state?<details><summary>مشاهده پیشرفت پیش از تغییر</summary><div className="sx-table-scroll"><table><thead><tr><th>مرحله</th><th>وضعیت پیشین</th><th>زمان فعالیت (ثانیه)</th><th>نمره آزمون</th></tr></thead><tbody>{item.snapshot.archived_state.progress.map((row,i)=><tr key={i}><td>{row.resource_title}</td><td>{{completed:'تکمیل‌شده',in_progress:'در حال انجام',available:'آماده شروع',locked:'قفل‌شده'}[row.state]??row.state}</td><td>{numbers.format(row.engaged_seconds)}</td><td>{row.quiz_score===null?'—':numbers.format(row.quiz_score)+'٪'}</td></tr>)}</tbody></table></div></details>:<p>این سابقه پیش از فعال‌شدن بایگانی کامل ثبت شده است.</p>}
            </article>)}
        </details>}
        {resultsMember&&<MemberProgressDetail scriptId={script.id} initialView="tests"
            member={{assignment_id:resultsMember.id,user_id:resultsMember.user_id,name:resultsMember.name}}
            onClose={()=>setResultsMember(undefined)}/>}
    </section>;
}
