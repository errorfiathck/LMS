import {MemberScriptSettingsButton} from './MemberScriptSettings';
import React from 'react';
import {TrainingTimeReport} from './TrainingMonitor';
import {MemberAttempts} from './RankingAttempts';

type Resource = {
    id:string; parent_id:string|null; title:string; kind:string; state:string; exempt:boolean;
    started_at:string|null; completed_at:string|null; last_activity:string|null;
    last_closed_at:string|null; page_seconds:number; engaged_seconds:number;
};
type Detail = {
    script:string; outcome:string; assigned_at:string; ended_at:string|null;
    last_activity:string|null; resources:Resource[];
};
type View = 'materials'|'tests'|'time';
const dates = new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'medium',timeStyle:'medium'});
const numbers = new Intl.NumberFormat('fa-IR');
const states:Record<string,string> = {
    active:'باز',completed:'تکمیل‌شده',failed:'ناموفق',locked:'قفل',available:'آماده شروع',
    in_progress:'در حال انجام',stopped:'متوقف',skipped:'ردشده',passed:'قبول',not_started:'شروع‌نشده',
};
const kinds:Record<string,string> = {video:'ویدیو',audio:'صوت',text:'متن',document:'سند',image:'تصویر',test:'آزمون',group:'گروه',collection:'مجموعه منابع',pdf:'سند PDF',file:'فایل',quiz:'آزمون'};
const stamp = (date:string|null)=>date ? dates.format(new Date(date)) : '—';
function duration(seconds:number) {
    const total = Math.round(seconds);
    return [`${numbers.format(Math.floor(total/3600))} ساعت`,
        `${numbers.format(Math.floor(total/60)%60)} دقیقه`,`${numbers.format(total%60)} ثانیه`]
        .slice(total>=3600?0:total>=60?1:2).join(' و ');
}

export function MemberProgressDetail({scriptId,member,onClose,initialView='materials'}:{
    scriptId:string; member:{assignment_id:string;user_id:number;name:string}; onClose:()=>void; initialView?:View;
}) {
    const dialog = React.useRef<HTMLDialogElement>(null);
    const heading = React.useId();
    const [view,setView] = React.useState<View>(initialView);
    const [data,setData] = React.useState<Detail>();
    const [retry,setRetry] = React.useState(0);
    const [error,setError] = React.useState(false);
    React.useEffect(()=>{
        const element = dialog.current!;
        element.showModal();
        return ()=>element.close();
    },[]);
    React.useEffect(()=>{
        const controller = new AbortController();
        setError(false);
        fetch(`/api/admin/scripts/${scriptId}/progress/${member.assignment_id}/`,{signal:controller.signal,cache:'no-store'})
            .then(response=>{if(!response.ok)throw new Error();return response.json() as Promise<Detail>})
            .then(result=>{if(!controller.signal.aborted)setData(result)})
            .catch(()=>{if(!controller.signal.aborted)setError(true)});
        return ()=>controller.abort();
    },[scriptId,member.assignment_id,retry]);

    const totals = (data?.resources ?? []).reduce((total, resource) => ({
        interaction: total.interaction + (resource.kind==='collection'?0:resource.engaged_seconds),
        exam:total.exam+(['test','quiz'].includes(resource.kind)?resource.engaged_seconds:0),
        content:total.content+(['collection','test','quiz'].includes(resource.kind)?0:resource.engaged_seconds),
        page: total.page + (resource.kind==='collection'?0:resource.page_seconds),
    }), {interaction: 0, page: 0, content:0, exam:0});

    return <dialog className="ranking-attempts sm-member-detail" ref={dialog} dir="rtl" aria-labelledby={heading}
        onCancel={event=>{event.preventDefault();onClose()}}>
        <header>
            <div><h2 id={heading}>{member.name}</h2><p>{data?.script??'جزئیات پیشرفت عضو'}</p></div>
            <MemberScriptSettingsButton scriptId={scriptId} userId={member.user_id}/><button type="button" className="sm-button" onClick={onClose}>بستن</button>
        </header>
        <div className="ranking-attempts-body">
            {error ? <p role="alert">جزئیات دریافت نشد. <button className="sm-button" onClick={()=>setRetry(retry+1)}>تلاش دوباره</button></p>
            : !data ? <p role="status">در حال دریافت جزئیات…</p> : <>
                {view!=='time'&&<dl className="sm-member-facts">
                    <div><dt>وضعیت مسیر</dt><dd>{states[data.outcome]??data.outcome}</dd></div>
                    <div><dt>تاریخ تخصیص</dt><dd>{stamp(data.assigned_at)}</dd></div>
                    <div><dt>پایان مسیر</dt><dd>{stamp(data.ended_at)}</dd></div>
                    <div><dt>آخرین فعالیت</dt><dd>{stamp(data.last_activity)}</dd></div>
                    <div><dt>مجموع زمان تعامل</dt><dd>{duration(totals.interaction)}</dd></div>
                    <div><dt>مجموع زمان آزمون تأییدشده</dt><dd>{duration(totals.exam)}</dd></div><div><dt>مجموع زمان آموزش تأییدشده</dt><dd>{duration(totals.content)}</dd></div><div><dt>مجموع زمان حضور در صفحه</dt><dd>{duration(totals.page)}</dd></div>
                </dl>}
                <nav className="sm-detail-switch" aria-label="بخش جزئیات">
                    <button type="button" className="sm-button" aria-pressed={view==='materials'} onClick={()=>setView('materials')}>مراحل و منابع</button>
                    <button type="button" className="sm-button" aria-pressed={view==='tests'} onClick={()=>setView('tests')}>نتایج آزمون‌ها</button>
                    <button type="button" className="sm-button" aria-pressed={view==='time'} onClick={()=>setView('time')}>زمان فعالیت و استراحت</button>
                </nav>
                {view==='time'?<TrainingTimeReport scriptId={scriptId} assignmentId={member.assignment_id} resources={data.resources}/>:view==='materials' ? <ResourceTree resources={data.resources}/> : <MemberAttempts scriptId={scriptId} userId={member.user_id}/>}
            </>}
        </div>
    </dialog>;
}

function ResourceTree({resources}:{resources:Resource[]}) {
    const ids = new Set(resources.map(resource=>resource.id));
    const children = new Map<string|null,Resource[]>();
    for (const resource of resources) {
        const parent = resource.parent_id && ids.has(resource.parent_id) ? resource.parent_id : null;
        const siblings = children.get(parent) ?? [];
        siblings.push(resource);
        children.set(parent,siblings);
    }

    function render(resource:Resource) {
        const nested = children.get(resource.id) ?? [];
        const state = resource.exempt ? 'exempt' : resource.state;
        return <li key={resource.id}>
            <details className="sm-tree-node">
                <summary>
                    <span className="sm-tree-chevron" aria-hidden="true">‹</span>
                    <span className="sm-tree-label">
                        <strong dir="auto">{resource.title}</strong>
                        <small>{kinds[resource.kind]??'منبع آموزشی'}{nested.length>0&&<> · {numbers.format(nested.length)} زیرمجموعه</>}</small>
                    </span>
                    <span className="sm-tree-state" data-state={state}>{resource.exempt?'معاف':states[state]??'نامشخص'}</span>
                </summary>
                <div className="sm-tree-content">
                    <dl className="sm-detail-facts">
                        <div><dt>شروع</dt><dd>{stamp(resource.started_at)}</dd></div>
                        <div><dt>تکمیل</dt><dd>{stamp(resource.completed_at)}</dd></div>
                        <div><dt>آخرین خروج از منبع</dt><dd>{stamp(resource.last_closed_at)}</dd></div>
                        <div><dt>آخرین فعالیت ثبت‌شده</dt><dd>{stamp(resource.last_activity)}</dd></div>
                        <div><dt>زمان حضور در صفحه</dt><dd>{duration(resource.page_seconds)}</dd></div>
                        <div><dt>{['video','audio'].includes(resource.kind)?'زمان پخش تأییدشده':'زمان تعامل'}</dt><dd>{duration(resource.engaged_seconds)}</dd></div>
                    </dl>
                    {nested.length>0&&<ol aria-label="منابع این مرحله">{nested.map(render)}</ol>}
                </div>
            </details>
        </li>;
    }
    const roots = children.get(null) ?? [];
    return roots.length ? <ol className="sm-progress-tree" aria-label="درخت مراحل و منابع">{roots.map(render)}</ol>
        : <p>منبعی برای این اسکریپت ثبت نشده است.</p>;
}
