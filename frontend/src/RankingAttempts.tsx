import {MemberScriptSettingsButton} from './MemberScriptSettings';
import React from 'react';
import './rankingAttempts.css';

type QuestionStatus = 'correct' | 'wrong' | 'unanswered';
type Question = {number:number;text:string;status:QuestionStatus;answer:string|null;correct_answer:string|null};
type Attempt = {id:string;title:string;started_at:string;finished_at:string|null;status:'graded'|'active'|'ungraded';score:number|null;passed:boolean|null;pass_percent:number|null;counts:Record<QuestionStatus,number>;questions:Question[]};
type Page = {time_totals?:{exam_seconds?:number;content_seconds?:number;engaged_seconds:number;page_seconds:number};count:number;next:string|null;previous:string|null;results:Attempt[]};
const labels = {correct:'درست',wrong:'نادرست',unanswered:'بی‌پاسخ'};
const scoreFormat = new Intl.NumberFormat('fa-IR',{maximumSignificantDigits:21});
const number = new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
const date = new Intl.DateTimeFormat('fa-IR',{timeZone:'Asia/Tehran',dateStyle:'medium',timeStyle:'short'});

function timeDuration(value:number) {
    const seconds = Math.round(value);
    return `${number.format(Math.floor(seconds / 3600))} ساعت و ${number.format(Math.floor(seconds / 60) % 60)} دقیقه و ${number.format(seconds % 60)} ثانیه`;
}

export function RankingAttempts({scriptId,member,dates,onClose}:{scriptId:string;member:{user_id:number;name:string};dates:string;onClose:()=>void}) {
    const dialog = React.useRef<HTMLDialogElement>(null);
    const heading = React.useId();
    React.useEffect(() => {
        const element = dialog.current!;
        element.showModal();
        return () => element.close();
    },[]);
    return <dialog className="ranking-attempts" ref={dialog} dir="rtl" aria-labelledby={heading} onCancel={event=>{event.preventDefault();onClose()}}>
        <header><div><h2 id={heading}>{member.name}</h2><p>تلاش‌های آزمون در این اسکریپت</p></div><MemberScriptSettingsButton scriptId={scriptId} userId={member.user_id}/><button type="button" className="sm-button" onClick={onClose}>بستن</button></header>
        <div className="ranking-attempts-body"><MemberAttempts scriptId={scriptId} userId={member.user_id} dates={dates} showTimeTotals/></div>
    </dialog>;
}

export function MemberAttempts({scriptId,userId,dates='',showTimeTotals=false}:{scriptId:string;userId:number;dates?:string;showTimeTotals?:boolean}) {
    const [page,setPage] = React.useState(1);
    const [data,setData] = React.useState<Page>();
    const [error,setError] = React.useState(false);
    const [refresh,setRefresh] = React.useState(0);
    React.useEffect(() => {
        const controller = new AbortController();
        setData(undefined);
        setError(false);
        async function load() {
            try {
                const response = await fetch(`/api/admin/scripts/${scriptId}/ranking/members/${userId}/?page=${page}&${dates}`,{signal:controller.signal,cache:'no-store'});
                if (!response.ok) throw new Error();
                const result:Page = await response.json();
                if (!controller.signal.aborted) setData(result);
            } catch {
                if (!controller.signal.aborted) setError(true);
            }
        }
        void load();
        return () => controller.abort();
    },[scriptId,userId,page,refresh,dates]);
    return <div className="member-attempts">
            {error?<p role="alert">دریافت جزئیات انجام نشد. <button className="sm-button" onClick={()=>setRefresh(value=>value+1)}>تلاش دوباره</button></p>:!data?<p role="status">در حال دریافت تلاش‌ها…</p>:<>
                {showTimeTotals&&data.time_totals&&<>
                    <dl className="ranking-time-totals">
                        <div><dt>مجموع زمان تعامل</dt><dd>{timeDuration(data.time_totals.engaged_seconds)}</dd></div>
                        <div><dt>مجموع زمان آزمون تأییدشده</dt><dd>{timeDuration(data.time_totals.exam_seconds??0)}</dd></div><div><dt>مجموع زمان آموزش تأییدشده</dt><dd>{timeDuration(data.time_totals.content_seconds??0)}</dd></div><div><dt>مجموع زمان حضور در صفحه</dt><dd>{timeDuration(data.time_totals.page_seconds)}</dd></div>
                    </dl>
                    <p className="ranking-time-caption">زمان‌های ثبت‌شده برای کل این مسیر؛ بازه تاریخ، نتایج آزمون‌ها را فیلتر می‌کند.</p>
                </>}
                {data.results.length===0&&<p>هنوز تلاشی برای این عضو ثبت نشده است.</p>}
                {data.results.map(attempt=><AttemptCard key={attempt.id} attempt={attempt}/>)}
                {(data.previous||data.next)&&<nav aria-label="صفحه‌بندی تلاش‌ها">
                    <button className="sm-button" disabled={!data.previous} onClick={()=>setPage(value=>value-1)}>قبلی</button>
                    <span>صفحه {number.format(page)}</span>
                    <button className="sm-button" disabled={!data.next} onClick={()=>setPage(value=>value+1)}>بعدی</button>
                </nav>}
            </>}
    </div>;
}

function AttemptCard({attempt}:{attempt:Attempt}) {
    const [filter,setFilter] = React.useState<QuestionStatus|'all'>('all');
    const questions = attempt.questions.filter(question=>filter==='all'||question.status===filter);
    return <details className="ranking-attempt">
        <summary>
            <span><strong>{attempt.title}</strong><small>شروع {date.format(new Date(attempt.started_at))}</small><small>پایان {attempt.finished_at?date.format(new Date(attempt.finished_at)):"—"}</small></span>
            <span className="ranking-score">{attempt.score===null?(attempt.status==='active'?'در حال آزمون':'بدون نمره'):`${scoreFormat.format(attempt.score)}٪ · ${attempt.passed?'قبول':'مردود'}`}</span>
        </summary>
        {attempt.status==='graded'?<div className="ranking-attempt-review">
            <p>حد نصاب قبولی {number.format(attempt.pass_percent??0)}٪</p>
            <div className="ranking-question-filters" aria-label="فیلتر پرسش‌ها">
                <button className="sm-button" aria-pressed={filter==='all'} onClick={()=>setFilter('all')}>همه پرسش‌ها</button>
                {(Object.keys(labels) as QuestionStatus[]).map(key=><button key={key} className="sm-button" aria-pressed={filter===key} onClick={()=>setFilter(key)}>{labels[key]} · {number.format(attempt.counts[key])}</button>)}
            </div>
            {questions.length?<ol className="ranking-questions">{questions.map(question=><li key={question.number} value={question.number}>
                <strong>{question.text}</strong><span className="ranking-question-status" data-status={question.status}>{labels[question.status]}</span>
                <p>پاسخ عضو: {question.answer??'—'}</p><p>پاسخ درست: {question.correct_answer??'—'}</p>
            </li>)}</ol>:<p>پرسشی در این دسته وجود ندارد.</p>}
        </div>:<p className="ranking-attempt-review">{attempt.status==='active'?'جزئیات پاسخ‌ها پس از پایان آزمون نمایش داده می‌شود.':'نمره‌ای برای این تلاش ثبت نشده است.'}</p>}
    </details>;
}
