import React from 'react';
import type {Script} from './Scripts';

const fa = new Intl.NumberFormat('fa-IR');

export function StaffLearningSummary({onOpen}: {onOpen:(assignmentId?:string)=>void}) {
    const [scripts,setScripts] = React.useState<Script[]>();
    const [failed,setFailed] = React.useState(false);
    const [version,retry] = React.useReducer(value=>value+1,0);
    React.useEffect(()=>{
        const controller=new AbortController();
        setFailed(false);
        void fetch('/api/scripts/',{credentials:'include',signal:controller.signal,cache:'no-store'})
            .then(async response=>{
                if(!response.ok)throw Error();
                const data:Script[]=await response.json();
                if(!controller.signal.aborted)setScripts(data);
            }).catch(()=>{if(!controller.signal.aborted)setFailed(true)});
        return ()=>controller.abort();
    },[version]);
    const current=scripts?.find(script=>script.active_quiz_resource_id)
        ?? scripts?.find(script=>script.acknowledged_at&&!script.ended_at)
        ?? scripts?.find(script=>!script.ended_at);
    const done=current?.resources.filter(stage=>(stage.progress_state??stage.state)==='completed').length;
    return <section className="staff-learning-entry" aria-labelledby="staff-learning-entry-title">
        <div>
            <h2 id="staff-learning-entry-title">مسیرهای آموزشی من</h2>
            {current ? <><strong dir="auto">{current.title}</strong><p>{fa.format(done??0)} از {fa.format(current.resources.length)} مرحله تکمیل شده</p></>
                : failed ? <p role="status">مسیرها دریافت نشدند. <button type="button" className="secondary-button" onClick={retry}>تلاش دوباره</button></p>
                : !scripts ? <p role="status">در حال دریافت مسیرها…</p>
                : <p>{scripts.length ? 'سوابق و مراحل مسیرهای خود را مرور کنید.' : 'پس از تخصیص، مسیر آموزشی شما در این بخش نمایش داده می‌شود.'}</p>}
        </div>
        <button className="primary" type="button" onClick={()=>onOpen(current?.assignment_id)}>
            {current?.acknowledged_at?'ادامه یادگیری':current?'مشاهده مسیر':'اسکریپت‌های من'} <span aria-hidden="true">←</span>
        </button>
    </section>;
}
