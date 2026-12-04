import './performance-highlights.css';
import {MemberScriptSettingsButton} from './MemberScriptSettings';
import {MemberProgressDetail} from './MemberProgressDetail';
import {MemberBulkActions} from './MemberBulkActions';
import {usePersonnelAccess} from './Personnel';
import React from 'react';
import {MemberPagination, useMemberPageSize} from './MemberPagination';
import {RegistrationDateFilter} from './RegistrationDateFilter';
import './script-progress.css';

const labels = {
    all_passed: 'قبولی در همه آزمون‌ها',
    requirements_met: 'تکمیل با معافیت',
    in_progress: 'آزمون‌های در حال پیگیری',
    not_started: 'آزمون شروع نشده',
    no_tests: 'بدون آزمون',
};
type Status = keyof typeof labels;
type Member = {
    interaction_seconds:number;page_seconds:number;wasted_seconds:number;penalty_count:number;penalty_total:number;penalty_details:{reason:string;amount:number}[];stage_number:number;script_id?:string;script_title?:string;performance?:string;assignment_id:string; user_id:number; name:string; phone:string; active:boolean; status:Status;
    passed:number; exempted:number; total:number; next_test:string|null;
    current_stage:string;started_at:string|null;ended_at:string|null;active_days:number;average_page_seconds:number|null;average_engaged_seconds:number|null;average_score:number|null;highest_score:number|null;lowest_score:number|null;finished_attempts:number;failed_attempts:number;unanswered_questions:number;
    completed_stages:number; total_stages:number; outcome:string; assigned_at:string; last_activity:string|null;
};
type ProgressReport = {results:Member[]; count:number; summary:Record<Status,number>; page:number; exams:{id:string;title:string}[]; teams:{id:number;name:string}[]};
const number = new Intl.NumberFormat('fa-IR');
const date = new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'medium',timeStyle:'short'});
const stamp = (value:string|null)=>value?date.format(new Date(value)):'—';

export function ScriptProgress({scriptId,recent=false}:{scriptId:string;recent?:boolean}){
    const access=usePersonnelAccess();
    const [memberDetail,setMemberDetail]=React.useState<Member>();
    const [active,setActive]=React.useState('');
    const [outcome,setOutcome]=React.useState('');
    const [team,setTeam]=React.useState('');
    const [nextExam,setNextExam]=React.useState('');
    const [options,setOptions]=React.useState<Pick<ProgressReport,'teams'|'exams'>>();
    const [search,setSearch] = React.useState('');
    const [query,setQuery] = React.useState('');
    const [status,setStatus] = React.useState('');
    const [registrationEnabled,setRegistrationEnabled]=React.useState(false);
    const [[registeredFrom,registeredTo],setRegisteredDates]=React.useState<[string,string]>(['','']);
    const [dateField,setDateField] = React.useState(recent?'assigned':'activity');
    const [[start,end],setDates] = React.useState<[string,string]>(()=>{if(!recent)return ['',''];const f=new Intl.DateTimeFormat('en-US-u-ca-persian-nu-latn',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'});const d=(n:number)=>{const p=f.formatToParts(new Date(n));return ['year','month','day'].map(k=>p.find(v=>v.type===k)?.value).join('/')};return [d(Date.now()-10*86400000),d(Date.now())]});
    const [page,setPage] = React.useState(1);
    const [size,setSize] = useMemberPageSize();
    const [refresh,setRefresh] = React.useState(0);
    const [loaded,setLoaded] = React.useState<{key:string; report:ProgressReport}>();
    const [error,setError] = React.useState('');
    const [exporting,setExporting] = React.useState(false);
    const [exportError,setExportError] = React.useState('');
    const exportRequest = React.useRef<AbortController|null>(null);
    const endpoint = scriptId==='all'?'/api/admin/scripts/overview/progress/':`/api/admin/scripts/${scriptId}/progress/`;
    const params = new URLSearchParams({search:query,status,date_field:dateField,start,end,active,outcome});
    if(registrationEnabled){if(registeredFrom)params.set('registered_from',registeredFrom);if(registeredTo)params.set('registered_to',registeredTo);}
    if(team)params.set('team',team);
    if(nextExam)params.set('next_exam',nextExam);
    const filters=params.toString();
    const key = `${filters}&page=${page}&page_size=${size}`;

    React.useEffect(()=>{
        const timer=window.setTimeout(()=>{setPage(1);setQuery(search.trim())},250);
        return ()=>window.clearTimeout(timer);
    },[search]);
    React.useEffect(()=>{
        const controller=new AbortController();
        setLoaded(undefined);
        setError('');
        fetch(endpoint+'?'+key,{credentials:'include',signal:controller.signal})
            .then(async response=>{
                if(!response.ok){
                    const body=await response.json().catch(()=>({}));
                    throw new Error(typeof body.non_field_errors?.[0]==='string'?body.non_field_errors[0]:'دریافت گزارش پیشرفت انجام نشد.');
                }
                return response.json() as Promise<ProgressReport>;
            })
            .then(report=>{if(!controller.signal.aborted){setLoaded({key,report});setOptions({teams:report.teams,exams:report.exams})}})
            .catch(error=>{if(!controller.signal.aborted)setError(error instanceof Error?error.message:'دریافت گزارش انجام نشد.')});
        return ()=>controller.abort();
    },[endpoint,key,refresh]);
    React.useEffect(()=>{
        setExportError('');
        return ()=>exportRequest.current?.abort();
    },[endpoint,filters,search]);

    const report = loaded?.key===key?loaded.report:undefined;
    const filterSummary=[
        registrationEnabled&&(registeredFrom||registeredTo)&&`ثبت‌نام: ${registeredFrom||'از ابتدا'} تا ${registeredTo||'بدون محدودیت پایان'}`,
        query&&`جست‌وجو: ${query}`,status&&labels[status as Status],
        active&&(active==='1'?'فعال':'پایان همکاری'),
        outcome&&({active:'مسیر باز',completed:'مسیر تکمیل‌شده',failed:'مسیر ناموفق'}[outcome]),
        team&&options?.teams.find(item=>String(item.id)===team)?.name,
        nextExam&&options?.exams.find(item=>item.id===nextExam)?.title,
        (start||end)&&`${{activity:'فعالیت مسیر',exam:'پایان تلاش آزمون',assigned:'تخصیص'}[dateField]}: ${start||'از ابتدا'} تا ${end||'بدون محدودیت پایان'}`,
    ].filter(Boolean).join(' · ')||'همه اعضای دارای این اسکریپت';
    async function download(){
        if(!report?.count||exportRequest.current||search.trim()!==query)return;
        const controller=new AbortController();
        exportRequest.current=controller;
        setExporting(true);
        setExportError('');
        try{
            const response=await fetch(endpoint+'?'+filters+'&export=csv',{credentials:'include',signal:controller.signal});
            if(!response.ok)throw new Error('دریافت فایل CSV انجام نشد.');
            const blob=await response.blob();
            if(controller.signal.aborted)return;
            const url=URL.createObjectURL(blob);
            const link=document.createElement('a');
            link.href=url;
            link.download='script-progress.csv';
            document.body.appendChild(link);
            link.click();
            link.remove();
            window.setTimeout(()=>URL.revokeObjectURL(url),1000);
        }catch(error){
            if(!controller.signal.aborted)setExportError(error instanceof Error?error.message:'دریافت فایل انجام نشد.');
        }finally{
            if(exportRequest.current===controller){exportRequest.current=null;setExporting(false)}
        }
    }

    return <section className="sx-panel sm-progress" aria-labelledby="sm-progress-title">
        <header className="sx-panel-title">
            <div><h2 id="sm-progress-title">پیشرفت اعضا</h2><p className="sx-caption">وضعیت فعلی هر عضو و آزمون بعدی او در این اسکریپت</p></div>
            <div className="sm-actions">
                {scriptId!=='all'&&<MemberBulkActions scriptId={scriptId} filters={filters} page={report?.page??1} pageSize={size}
                    count={report?.count??0} disabled={!report||search.trim()!==query}
                    grants={access?.grants} onDone={()=>{}} filterSummary={filterSummary}/>}
            <button type="button" className="sm-button accent" disabled={!report?.count||exporting||search.trim()!==query} onClick={()=>void download()}>
                {exporting?'در حال دریافت…':'دریافت CSV نتایج فیلترشده'}
            </button>
            </div>
        </header>
        <details className="so-progress-filters"><summary>فیلترهای بیشتر <span>جست‌وجو، وضعیت، تیم و تاریخ</span></summary>
        <div className="sm-progress-filters">
            <label className="sx-search">جست‌وجوی عضو<input type="search" placeholder="نام یا شماره تلفن" value={search} onChange={event=>setSearch(event.target.value)}/></label>
            <label className="sx-search">وضعیت آزمون‌ها<select value={status} onChange={event=>{setStatus(event.target.value);setPage(1)}}>
                <option value="">همه وضعیت‌ها</option>
                {Object.entries(labels).map(([value,label])=><option key={value} value={value}>{label}</option>)}
            </select></label>
            <label className="sx-search">مبنای فیلتر تاریخ<select value={dateField} onChange={event=>{setDateField(event.target.value);setPage(1)}}>
                <option value="activity">فعالیت ثبت‌شده در مسیر</option><option value="exam">پایان تلاش آزمون</option><option value="assigned">تاریخ تخصیص</option>
            </select></label>
            <label className="sx-search">تیم<select value={team} onChange={event=>{setTeam(event.target.value);setPage(1)}}>
                <option value="">همه تیم‌ها</option>{options?.teams.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
            </select></label>
            <label className="sx-search">وضعیت همکاری<select value={active} onChange={event=>{setActive(event.target.value);setPage(1)}}>
                <option value="">همه اعضا</option><option value="1">فعال</option><option value="0">پایان همکاری</option>
            </select></label>
            <label className="sx-search">وضعیت مسیر<select value={outcome} onChange={event=>{setOutcome(event.target.value);setPage(1)}}>
                <option value="">همه مسیرها</option><option value="active">باز</option><option value="completed">تکمیل‌شده</option><option value="failed">ناموفق</option>
            </select></label>
            <label className="sx-search">آزمون باقی‌مانده بعدی<select value={nextExam} onChange={event=>{setNextExam(event.target.value);setPage(1)}}>
                <option value="">همه آزمون‌ها</option>{options?.exams.map(item=><option key={item.id} value={item.id}>{item.title}</option>)}
            </select></label>
        </div>
        <section className="sp-registration" data-active={registrationEnabled}>
            <label className="sp-registration-toggle"><input type="checkbox" checked={registrationEnabled} onChange={e=>{setRegistrationEnabled(e.target.checked);setPage(1)}} aria-controls="sp-registration-range"/><span><strong>فیلتر بر اساس تاریخ ثبت‌نام پرسنل</strong><small>همان تاریخ ایجاد حساب در فهرست اعضا؛ مستقل از تاریخ تخصیص و فعالیت مسیر</small></span><b>{registrationEnabled?'فعال':'غیرفعال'}</b></label>
            {registrationEnabled&&<div id="sp-registration-range"><RegistrationDateFilter from={registeredFrom} to={registeredTo} title="بازه ثبت‌نام پرسنل" onApply={(from,to)=>{setRegisteredDates([from,to]);setPage(1)}}/></div>}
        </section>
        <RegistrationDateFilter from={start} to={end} title="بازه زمانی گزارش" emptyLabel="بدون محدودیت زمانی"
            onApply={(from,to)=>{setDates([from,to]);setPage(1)}}/>
        <p className="sx-caption">بازه زمانی اعضای مشمول گزارش را مشخص می‌کند. پیشرفت نمایش‌داده‌شده، وضعیت فعلی آن‌هاست.</p>
        </details>
        {exportError&&<p className="notice" role="alert">{exportError}</p>}
        {error?<div className="notice" role="alert">{error} <button type="button" className="sm-button" onClick={()=>setRefresh(value=>value+1)}>تلاش دوباره</button></div>:
            !report?<p role="status">در حال دریافت گزارش پیشرفت…</p>:<>
            <div className="sm-progress-summary" aria-label="خلاصه وضعیت آزمون‌ها">
                {(Object.keys(labels) as Status[]).map(value=><button key={value} type="button" className="sm-button" aria-pressed={status===value}
                    onClick={()=>{setStatus(status===value?'':value);setPage(1)}}><strong>{number.format(report.summary[value]??0)}</strong><span>{labels[value]}</span></button>)}
            </div>
            <div className="sm-list-heading">
                <h3>اعضای اسکریپت</h3>
                <span>{number.format(report.count)} عضو در نتایج</span>
            </div>
            {report.results.length?<div className="sm-list-scroll"><table className="sm-member-table" aria-label="پیشرفت اعضای اسکریپت">
                <caption>راهنما: سبز · تکمیل یا میانگین نمره حداقل ۷۵٪؛ قرمز · میانگین کمتر از ۷۵٪ یا مسیر ناموفق؛ زرد · بدون شروع آموزش. این رنگ‌ها صرفاً گزارش هستند.</caption><thead><tr>{['عضو','وضعیت دقیق آزمون‌ها','آزمون بعدی','مرحله فعلی و پیشرفت','تعامل / حضور / اتلاف وقت','جرایم','شروع و پایان مسیر','میانگین روزانه حضور و تعامل','نمرات آزمون‌ها','آخرین فعالیت'].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
                <tbody>{report.results.map(member=><tr key={member.assignment_id} data-performance={member.performance}>
                    <td data-label="عضو">
                        <button type="button" className="sm-member-link" aria-haspopup="dialog" onClick={()=>setMemberDetail(member)}>
                            <span className="sm-member-initial" aria-hidden="true">{member.name.trim().slice(0,1)||'؟'}</span>
                            <span><strong>{member.name}</strong><small><bdi>{member.phone}</bdi>{!member.active&&' · پایان همکاری'}</small></span>
                            <span className="sm-member-arrow" aria-hidden="true">‹</span>
                        </button>
                        <span className="learning-performance-badge" data-performance={member.performance}>{({good:'عملکرد خوب',poor:'نیازمند بهبود',not_started:'اسکریپت شروع نشده',neutral:'در حال ارزیابی'} as Record<string,string>)[member.performance||'neutral']}</span><MemberScriptSettingsButton scriptId={member.script_id||scriptId} userId={member.user_id}/>
                    </td>
                    <td data-label="آزمون‌ها">
                        <span className="sm-list-status" data-status={member.status}>{labels[member.status]}</span>
                        {member.total>0&&<small>{number.format(member.passed)} از {number.format(member.total)} قبول{member.exempted>0&&<> · {number.format(member.exempted)} معاف</>}</small>}
                    </td>
                    <td data-label="آزمون بعدی">{member.next_test||<span className="sm-list-muted">—</span>}</td>
                    <td data-label="پیشرفت مراحل">
                        {member.script_title&&<small>{member.script_title}</small>}<strong>{number.format(member.stage_number)} · {member.current_stage}</strong><small>{number.format(member.completed_stages)} از {number.format(member.total_stages)}</small>
                        {member.total_stages>0&&<progress className="sm-list-meter" aria-label={`پیشرفت مراحل ${member.name}`} value={Math.min(member.completed_stages,member.total_stages)} max={member.total_stages}/>}
                    </td>
                    <td data-label="زمان‌ها"><strong>{number.format(Math.round(member.interaction_seconds/60))} دقیقه تعامل</strong><small>{number.format(Math.round(member.page_seconds/60))} دقیقه حضور</small><small>{number.format(Math.round(member.wasted_seconds/60))} دقیقه اتلاف وقت</small></td><td data-label="جرایم"><strong>{number.format(member.penalty_count)} مورد</strong><details title={member.penalty_details.map(p=>p.reason+': '+number.format(p.amount)+' تومان').join('\n')}><summary>{number.format(member.penalty_total)} تومان</summary>{member.penalty_details.map((p,i)=><p key={i}>{p.reason} · {number.format(p.amount)} تومان</p>)}</details></td><td data-label="شروع و پایان">{stamp(member.started_at)}<small>پایان · {stamp(member.ended_at)}</small></td>
                    <td data-label="میانگین روزانه"><strong>{member.average_page_seconds==null?'—':number.format(Math.round(member.average_page_seconds/60))+' دقیقه حضور'}</strong><small>{member.average_engaged_seconds==null?'—':number.format(Math.round(member.average_engaged_seconds/60))+' دقیقه تعامل'}</small><small>{number.format(member.active_days)} روز مشارکت · زمان تأییدشده</small></td>
                    <td data-label="نمرات"><strong>{member.average_score==null?'—':number.format(member.average_score)+'٪ میانگین'}</strong><small>بیشترین {member.highest_score==null?'—':number.format(member.highest_score)+'٪'} · کمترین {member.lowest_score==null?'—':number.format(member.lowest_score)+'٪'}</small><small>{number.format(member.finished_attempts)} تلاش · {number.format(member.failed_attempts)} مردودی · {number.format(member.unanswered_questions)} بی‌پاسخ</small></td>
                    <td data-label="فعالیت"><small>آخرین فعالیت</small>{stamp(member.last_activity)}<small>تخصیص · {stamp(member.assigned_at)}</small></td>
                </tr>)}</tbody>
            </table></div>:<p className="sm-list-empty" role="status">عضوی با این فیلترها پیدا نشد.</p>}
            <MemberPagination size={size} onSize={setSize} page={report.page} onPage={setPage} count={report.count} label="پیشرفت اعضا"/>
        </>}
        {memberDetail&&<MemberProgressDetail key={memberDetail.assignment_id} scriptId={memberDetail.script_id||scriptId} member={memberDetail} onClose={()=>setMemberDetail(undefined)}/>}
    </section>;
}
