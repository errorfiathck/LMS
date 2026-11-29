import React from 'react';
import {SolarDateField, solarToday} from './SolarDateField';
import './training-monitor.css';

type Totals = {
    interaction_seconds:number; page_seconds:number; break_seconds:number;total_interaction_seconds:number;total_page_seconds:number;
    note_taking_seconds?:number;
    break_allowance_seconds:number; remaining_seconds:number; warning:boolean;
    state:string; visible:boolean; server_now:string;
};
const format = new Intl.NumberFormat('fa-IR', {minimumIntegerDigits:2,useGrouping:false});
function clock(value:number) {
    const seconds = Math.max(0, Math.floor(value));
    return [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60].map(n=>format.format(n)).join(':');
}
function csrf() {
    return document.cookie.split('; ').find(row=>row.startsWith('csrftoken='))?.split('=').slice(1).join('=')??'';
}

const monitoringNotices = new Set<string>();
export function resetTrainingNotice() {
    monitoringNotices.clear();
    try { for(const key of Object.keys(sessionStorage)) if(key.startsWith('training-notice:'))sessionStorage.removeItem(key); } catch { /* memory fallback */ }
}
export function TrainingLoginWarning({incomplete,viewerKey='self'}:{incomplete?:boolean;viewerKey?:string}={}) {
    const [show,setShow] = React.useState(false);
    React.useEffect(()=>{
        let displayed=false;
        const controller=new AbortController();
        const display=(needed:boolean)=>{
            if(controller.signal.aborted)return;
            if(!needed){setShow(false);return;}
            if(displayed)return;
            const key='training-notice:'+viewerKey;
            let seen=monitoringNotices.has(key);
            try { seen=seen||sessionStorage.getItem(key)==='shown'; } catch { /* memory fallback */ }
            if(seen)return;
            monitoringNotices.add(key);
            try { sessionStorage.setItem(key,'shown'); } catch { /* memory fallback */ }
            displayed=true;
            setShow(true);
        };
        const load=()=>{
            if(incomplete!==undefined){display(incomplete);return;}
            void fetch('/api/scripts/monitoring/',{cache:'no-store',signal:controller.signal})
                .then(response=>response.ok?response.json():Promise.reject())
                .then(data=>display(Boolean(data.incomplete))).catch(()=>undefined);
        };
        load();
        window.addEventListener('training-progress-changed',load);
        return ()=>{controller.abort();window.removeEventListener('training-progress-changed',load);};
    },[incomplete,viewerKey]);
    return show?<aside className="tm-warning tm-login-warning" role="status" dir="rtl">
        <span className="tm-warning-icon" aria-hidden="true">!</span>
        <div><strong>توجه !!! تمام فعالیت‌های شما در این صفحه تحت نظارت است.</strong>
            <p>لطفاً از زمان خود به‌صورت بهینه استفاده کنید.</p>
            <button type="button" onClick={()=>setShow(false)}>متوجه شدم</button></div>
    </aside>:null;
}

export function TrainingLiveTime({assignmentId,resourceId}:{assignmentId:string;resourceId:string}) {
    const [data,setData] = React.useState<Totals>();
    const [error,setError] = React.useState('');
    const [tick,setTick] = React.useState(Date.now());
    const receivedAt = React.useRef(Date.now());
    const currentResource = React.useRef(resourceId);
    currentResource.current = resourceId;
    const refresh = React.useRef<()=>void>(()=>undefined);
    React.useEffect(()=>{
        let alive=true;
        let stopped=false;
        let busy=false;
        let sequence=0;
        let opened=false;
        let lastInput=Date.now();
        const session_id=crypto.randomUUID();
        let queue=Promise.resolve();
        const sample=(away=false,media_event?:string)=>{
            const player=document.querySelector<HTMLElement>('[data-training-resource]');
            const resource_id=player?.dataset.trainingResource||currentResource.current;
            const visible=!away&&document.visibilityState==='visible';
            const media=player?.querySelector('audio,video') as HTMLMediaElement|null;
            let state=visible?'active':'away';
            if(!visible&&media&&['AUDIO','VIDEO'].includes(media.tagName)) {
                state=away||media.paused||media.ended?'audio_suspended':media.error||media.readyState<3?'buffering':'background_audio';
            } else if(visible&&media) {
                state=media.error||media.readyState<2?'buffering':media.paused?'paused':media.readyState<3?'buffering':'active';
            } else if(visible&&!player?.classList.contains('tq-panel')&&Date.now()-lastInput>60000) state='idle';
            if(visible&&media&&media_event==='pause'&&!media.ended)state='paused';
            return {session_id,sequence:++sequence,resource_id,state,visible,claim:!opened,...(media_event?{media_event}:{})};
        };
        const send=(away=false,immediate=false,media_event?:string,transition=false)=>{
            if(stopped||!alive&&!away)return;
            if(!immediate&&!transition&&busy)return;
            if(!immediate)busy=true;
            const payload=sample(away,media_event);
            const perform=async()=>{
                // Bound every request: a stalled connection must not block all later pulses.
                const controller=new AbortController();
                const timeout=window.setTimeout(()=>controller.abort(),8000);
                try {
                    const response=await fetch(`/api/scripts/${assignmentId}/time/`,{
                        method:'POST',keepalive:away,cache:'no-store',signal:controller.signal,
                        headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},
                        body:JSON.stringify(payload),
                    });
                    if(!response.ok) {
                        if(response.status===409)stopped=true;
                        throw new Error(response.status===409?'ثبت زمان در این برگه فعال نیست؛ برگه آموزشی دیگر را ببندید و این صفحه را تازه کنید.':'ثبت زمان انجام نشد؛ اتصال اینترنت را بررسی کنید.');
                    }
                    const result=await response.json();
                    opened=true;
                    if(alive&&!result.stale){receivedAt.current=Date.now();setData(result);setError('');}
                }catch(failure){if(alive)setError(failure instanceof Error?failure.message:'ثبت زمان انجام نشد.');}
                finally{window.clearTimeout(timeout);busy=false;}
            };
            if(immediate){void perform();return;}
            queue=queue.then(perform,perform);
        };
        const input=()=>{
            const wasIdle=Date.now()-lastInput>60000;
            lastInput=Date.now();
            if(wasIdle)send();
        };
        const transition=(event:Event)=>{
            const mediaEvent=['play','pause','playing','waiting','ended'].includes(event.type);
            if(mediaEvent) {
                const player=document.querySelector<HTMLElement>('[data-training-resource]');
                if(event.target!==player?.querySelector('audio,video'))return;
            }
            // Capture and queue every transition: throttling can erase short pauses or resumes.
            send(false,false,mediaEvent?event.type:undefined,true);
        };
        let lastPlaybackPulse=0;
        const playbackPulse=(event:Event)=>{
            if(Date.now()-lastPlaybackPulse<5000)return;
            const media=document.querySelector('[data-training-resource] audio,[data-training-resource] video') as HTMLMediaElement|null;
            if(event.target!==media||!media||media.paused||media.ended||media.seeking)return;
            lastPlaybackPulse=Date.now();
            send();
        };
        const close=()=>send(true,true);
        const activityEvents=['pointerdown','keydown','scroll','touchstart'];
        activityEvents.forEach(name=>window.addEventListener(name,input,{passive:true}));
        const mediaEvents=['play','pause','playing','waiting','ended'];
        mediaEvents.forEach(name=>document.addEventListener(name,transition,true));
        document.addEventListener('timeupdate',playbackPulse,true);
        document.addEventListener('visibilitychange',transition);
        window.addEventListener('online',transition);
        window.addEventListener('focus',transition);
        window.addEventListener('blur',transition);
        window.addEventListener('pagehide',close);
        refresh.current=()=>send();
        send();
        const heartbeat=window.setInterval(()=>send(),5000);
        const ticker=window.setInterval(()=>setTick(Date.now()),1000);
        return ()=>{
            send(true,true);
            alive=false;
            window.clearInterval(heartbeat);window.clearInterval(ticker);
            activityEvents.forEach(name=>window.removeEventListener(name,input));
            mediaEvents.forEach(name=>document.removeEventListener(name,transition,true));
            document.removeEventListener('timeupdate',playbackPulse,true);
            document.removeEventListener('visibilitychange',transition);
            window.removeEventListener('online',transition);
            window.removeEventListener('focus',transition);window.removeEventListener('blur',transition);
            window.removeEventListener('pagehide',close);
        };
    },[assignmentId]);
    React.useEffect(()=>refresh.current(),[resourceId]);
    // Extrapolate briefly between authoritative samples, then wait for the connection.
    const delta=data&&!error?Math.min(10,Math.max(0,(tick-receivedAt.current)/1000)):0;
    return <div className="tm-live" dir="rtl" aria-label="زمان فعالیت آموزشی">
        <div className="tm-live-heading"><span className="tm-live-dot" aria-hidden="true"/><strong>زمان مسیر شما</strong><small>به‌وقت تهران</small></div>
        <div className="tm-clock-grid">
            <div><span>مجموع تعامل فعال</span><strong>{clock((data?.total_interaction_seconds??0)+(['active','background_audio'].includes(data?.state??'')?delta:0))}</strong></div>
            <div><span>مجموع حضور در صفحه</span><strong>{clock((data?.total_page_seconds??0)+(data?.visible||['active','background_audio'].includes(data?.state??'')?delta:0))}</strong></div>
            <div><span>استراحت امروز در ساعت کاری</span><strong>{clock(data?.break_seconds??0)}</strong></div>
            <div><span>استراحت باقی‌مانده امروز</span><strong>{data?clock(data.remaining_seconds):'—'}</strong></div>
        </div>
        {!!data?.note_taking_seconds&&<p className="tm-note-time">یادداشت‌برداری امروز: {humanTime(data.note_taking_seconds)} · از سهمیه استراحت کسر نمی‌شود.</p>}
        {data&&<progress value={Math.min(data.break_seconds,data.break_allowance_seconds)} max={Math.max(1,data.break_allowance_seconds)} aria-label="استراحت مصرف‌شده"/>}
        {error&&<p className="tm-sync-error" role="status">{error}</p>}
        {data?.warning&&<div className="tm-warning tm-break-warning" role="alert"><span className="tm-warning-icon" aria-hidden="true">!</span><div>
            <strong>هشدار جدی !!! زمان استراحت دیگری در اختیار ندارید.</strong>
            <p>در حال اتلاف وقت هستید؛ این زمان ثبت می‌شود و تکرار آن موجب جریمه خواهد شد.</p>
            <small>از سهمیه امروز ۷۵٪ یا بیشتر مصرف شده است؛ باقی‌مانده واقعی در بالا نمایش داده می‌شود.</small>
        </div></div>}
    </div>;
}

type Report = {
    count:number;
    work_shift_start:string;work_shift_hours:number;
    includes_historical_samples:boolean; range_in_future:boolean; server_now:string;
    summary:{interaction_seconds:number;page_seconds:number;break_seconds:number;buffering_seconds:number;note_taking_seconds:number;unverified_seconds:number};
    tracking_started_at:string|null;
    days:{date:string;break_seconds:number;interaction_seconds:number;page_seconds:number;note_taking_seconds:number;unverified_seconds:number}[];
    notes:{id:number|string;action:string;at:string;stage:string;details:{pause_count?:number;start?:string;end?:string}}[];
    results:{id:number|string;start:string;end:string;resource:string;stage:string;state:string;seconds:number;break_seconds:number;source?:string}[];
};
const stamp=(value:string)=>new Intl.DateTimeFormat('fa-IR',{dateStyle:'short',timeStyle:'medium',timeZone:'Asia/Tehran'}).format(new Date(value));
const states:Record<string,string>={exam:'شرکت در آزمون',background_audio:'پخش رسانه در پس‌زمینه',audio_suspended:'توقف رسانه با صفحه خاموش / پنهان',active:'تعامل فعال',paused:'توقف پخش',idle:'بدون تعامل',away:'خروج از صفحه / قطع ارتباط',buffering:'انتظار فنی پخش',note_taking:'یادداشت‌برداری (تشخیص الگو)',disconnected:'ارتباط تأییدنشده'};

export function TrainingTimeReport({scriptId,assignmentId,resources,userId,self=false}:{self?:boolean;scriptId:string;assignmentId:string;userId?:number;resources:{id:string;title:string;parent_id:string|null}[]}) {
    const [filters,setFilters]=React.useState({start:solarToday(),end:solarToday(),from_time:'00:00',to_time:'23:59',resource:'',state:''});
    const [applied,setApplied]=React.useState(filters);
    const [data,setData]=React.useState<Report>();
    const [error,setError]=React.useState('');
    const [page,setPage]=React.useState(1);
    const [version,setVersion]=React.useState(0);
    const loadedKey=React.useRef('');
    const fieldId=React.useId();
    const [filtersOpen,setFiltersOpen]=React.useState(false);
    const [section,setSection]=React.useState<'timeline'|'daily'|'notes'>('timeline');
    React.useEffect(()=>{
        const controller=new AbortController();
        const key=JSON.stringify([scriptId,assignmentId,userId,applied,page]);
        if(loadedKey.current!==key){setData(undefined);loadedKey.current=key;}
        setError('');
        const params=new URLSearchParams({...applied,to_time:applied.to_time+':59',page:String(page)});
        if(!applied.resource)params.delete('resource');
        const url=self?`/api/scripts/${assignmentId}/activity-report/`:userId?`/api/admin/users/${userId}/learning-paths/${assignmentId}/time/`:`/api/admin/scripts/${scriptId}/progress/${assignmentId}/time/`;
        fetch(`${url}?${params}`,{cache:'no-store',signal:controller.signal})
            .then(async response=>{const result=await response.json();if(!response.ok)throw new Error('دریافت گزارش انجام نشد. بازه تاریخ و ساعت را بررسی کنید.');return result;})
            .then(result=>{if(!controller.signal.aborted)setData(result);})
            .catch(failure=>{if(!controller.signal.aborted)setError(failure.message);});
        return ()=>controller.abort();
    },[scriptId,assignmentId,userId,self,applied,page,version]);
    React.useEffect(()=>{
        const timer=window.setInterval(()=>{if(document.visibilityState==='visible')setVersion(v=>v+1);},15000);
        return ()=>window.clearInterval(timer);
    },[]);
    const preset=(days:number,onlyYesterday=false)=>{
        const date=(offset:number)=>{
            const parts=new Intl.DateTimeFormat('en-US-u-ca-persian',{timeZone:'Asia/Tehran',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date(Date.now()-offset*86400000));
            return ['year','month','day'].map(k=>parts.find(p=>p.type===k)!.value).join('/');
        };
        const next={start:date(days),end:onlyYesterday?date(1):solarToday(),from_time:'00:00',to_time:'23:59',resource:'',state:''};
        setFilters(next);setApplied(next);setPage(1);setFiltersOpen(false);
    };
    const activeFilters=Boolean(applied.resource||applied.state||applied.from_time!=='00:00'||applied.to_time!=='23:59');
    const statCards=[
        {key:'interaction_seconds',title:'تعامل فعال',hint:'آموزش و حضور تأییدشده در آزمون',icon:'play',tone:'green'},
        {key:'page_seconds',title:'حضور در صفحه',hint:'حضور ثبت‌شده، شامل پخش فعال پس‌زمینه',icon:'eye',tone:'blue'},
        {key:'break_seconds',title:'استراحت و اتلاف وقت',hint:'فقط در ساعت کاری',icon:'pause',tone:'gold'},
        {key:'buffering_seconds',title:'انتظار فنی',hint:'جدا از سهمیه استراحت',icon:'signal',tone:'neutral'},
    ] as const;
    return <section className="tm-report" dir="rtl" aria-label="گزارش فعالیت و استراحت">
        <div className="tm-report-heading">
            <div className="tm-report-title"><span className="tm-section-icon"><TimeIcon name="clock"/></span><div><small>گزارش زمان مسیر</small><h3>فعالیت و استراحت</h3></div></div>
            <div className="tm-report-tools"><span className="tm-live-status"><i/>به‌روزرسانی خودکار</span><button className="sm-button" type="button" aria-label="به‌روزرسانی گزارش زمان" onClick={()=>setVersion(v=>v+1)}><TimeIcon name="refresh"/><span>به‌روزرسانی</span></button></div>
        </div>
        <div className="tm-range-bar">
            <div><small>بازه گزارش · ساعت تهران</small><strong dir="ltr">{applied.start} <span>←</span> {applied.end}</strong></div>
            <div className="tm-presets" aria-label="بازه‌های سریع گزارش زمان"><button type="button" onClick={()=>preset(0)}>امروز</button><button type="button" onClick={()=>preset(1,true)}>دیروز</button><button type="button" onClick={()=>preset(6)}>۷ روز اخیر</button></div>
            <button type="button" className="sm-button tm-filter-toggle" aria-expanded={filtersOpen} aria-controls={fieldId+'-filters'} onClick={()=>setFiltersOpen(!filtersOpen)}><TimeIcon name="filter"/>فیلترها{activeFilters&&<span className="tm-filter-dot"/>}<span aria-hidden="true">{filtersOpen?'−':'+'}</span></button>
        </div>
        <div className="tm-report-stats" aria-label="خلاصه زمان در بازه انتخاب‌شده">
            {statCards.map(card=><div key={card.key} data-tone={card.tone}><div className="tm-stat-label"><span>{card.title}</span><i><TimeIcon name={card.icon}/></i></div><strong>{data?humanTime(data.summary[card.key]):'—'}</strong><small>{card.hint}</small></div>)}
        </div>
        {data&&<div className="tm-report-secondary"><div data-kind="notes"><TimeIcon name="note"/><span>یادداشت‌برداری<strong>{humanTime(data.summary.note_taking_seconds??0)}</strong></span><small>خارج از سهمیه استراحت</small></div><div><TimeIcon name="signal"/><span>ارتباط تأییدنشده<strong>{humanTime(data.summary.unverified_seconds??0)}</strong></span><small>در اتلاف وقت محاسبه نمی‌شود</small></div></div>}
        <form id={fieldId+'-filters'} className="tm-filter-grid" hidden={!filtersOpen} onSubmit={event=>{event.preventDefault();setApplied({...filters});setPage(1);}}>
            <SolarDateField id={fieldId+'-from'} label="از تاریخ" value={filters.start} onChange={v=>setFilters({...filters,start:v})} invalid={false} description={fieldId+'-help'}/>
            <SolarDateField id={fieldId+'-to'} label="تا تاریخ" value={filters.end} onChange={v=>setFilters({...filters,end:v})} invalid={false} description={fieldId+'-help'}/>
            <label>از ساعت<input type="time" required value={filters.from_time} onChange={e=>setFilters({...filters,from_time:e.target.value})}/></label>
            <label>تا ساعت<input type="time" required value={filters.to_time} onChange={e=>setFilters({...filters,to_time:e.target.value})}/></label>
            <label>مرحله<select value={filters.resource} onChange={e=>setFilters({...filters,resource:e.target.value})}><option value="">همه مراحل</option>{resources.map(r=><option key={r.id} value={r.id}>{r.parent_id?'↳ ':''}{r.title}</option>)}</select></label>
            <label>نوع فعالیت<select value={filters.state} onChange={e=>setFilters({...filters,state:e.target.value})}><option value="">همه فعالیت‌ها</option>{Object.entries(states).map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label>
            <div className="tm-filter-actions"><button className="sm-button accent">اعمال فیلتر</button><button type="button" className="sm-button" onClick={()=>preset(0)}>پاک‌کردن فیلترها</button></div>
        </form>
        <div id={fieldId+'-help'} className="tm-report-explainer"><TimeIcon name="info"/><span>استراحت در شیفت {data?.work_shift_start??'—'}، به‌مدت {data?new Intl.NumberFormat('fa-IR').format(data.work_shift_hours):'—'} ساعت محاسبه می‌شود. یادداشت‌برداری، انتظار فنی و قطع ارتباط تأییدنشده از سهمیه کسر نمی‌شوند.</span></div>
        {data?.range_in_future&&<p className="tm-warning" role="status">این بازه هنوز آغاز نشده است. برای دیدن فعالیت‌های امروز، «امروز» را انتخاب کنید.</p>}
        {error&&<p role="alert" className="tm-warning">{error}</p>}
        {!data&&!error?<div className="tm-report-empty" role="status"><TimeIcon name="refresh"/><strong>در حال دریافت گزارش…</strong></div>:data&&<>
            <div className="tm-report-nav" role="group" aria-label="نمایش جزئیات زمان">
                <button type="button" aria-pressed={section==='timeline'} onClick={()=>setSection('timeline')}><TimeIcon name="clock"/>ریز فعالیت‌ها<span>{new Intl.NumberFormat('fa-IR').format(data.count)}</span></button>
                <button type="button" aria-pressed={section==='daily'} onClick={()=>setSection('daily')}><TimeIcon name="calendar"/>خلاصه روزانه<span>{new Intl.NumberFormat('fa-IR').format(data.days.length)}</span></button>
                <button type="button" aria-pressed={section==='notes'} onClick={()=>setSection('notes')}><TimeIcon name="note"/>یادداشت‌ها<span>{new Intl.NumberFormat('fa-IR').format(data.notes.length)}</span></button>
            </div>
            {section==='notes'&&<div className="tm-notes">{data.notes.length?data.notes.map(note=><article key={note.id} data-kind={note.action}><strong>{note.action==='note_taking'?'یادداشت‌برداری (تشخیص الگو)':note.action==='frequent_pauses'?'توقف‌های مکرر (سابقه)':'هشدار سهمیه استراحت'}</strong><time>{stamp(note.at)}</time><p>{note.stage}</p>{note.details.pause_count&&<p>{format.format(note.details.pause_count)} توقف در بازه ثبت‌شده</p>}{note.details.start&&note.details.end&&<small>{stamp(note.details.start)} تا {stamp(note.details.end)}</small>}</article>):<div className="tm-report-empty"><TimeIcon name="note"/><strong>یادداشت هشداری ثبت نشده است</strong><p>یادداشت‌های مربوط به بازه انتخاب‌شده اینجا نمایش داده می‌شوند.</p></div>}</div>}
            {section==='daily'&&<div className="tm-day-list">{data.days.length?data.days.map(day=><article key={day.date}><strong><TimeIcon name="calendar"/>{day.date}</strong><dl><div><dt>تعامل</dt><dd>{humanTime(day.interaction_seconds)}</dd></div><div><dt>حضور</dt><dd>{humanTime(day.page_seconds)}</dd></div><div><dt>استراحت</dt><dd>{humanTime(day.break_seconds)}</dd></div><div><dt>یادداشت‌برداری</dt><dd>{humanTime(day.note_taking_seconds??0)}</dd></div><div><dt>ارتباط تأییدنشده</dt><dd>{humanTime(day.unverified_seconds??0)}</dd></div></dl></article>):<div className="tm-report-empty"><TimeIcon name="calendar"/><strong>زمانی در این بازه ثبت نشده است</strong><p>بازه دیگری را انتخاب کنید.</p></div>}</div>}
            {section==='timeline'&&<>
                <div className="tm-timeline">{data.results.map(row=><article key={row.id} data-state={row.state}><span className="tm-timeline-point" aria-hidden="true"/><div><div className="tm-event-heading"><strong>{states[row.state]??'فعالیت ثبت‌شده'}</strong>{row.source==='recorded_heartbeat'&&<small>سوابق فعالیت</small>}</div><p>{row.stage&&row.stage+' / '}{row.resource}</p><time>{stamp(row.start)} ← {stamp(row.end)}</time></div><div><b>{humanTime(row.seconds)}</b>{row.break_seconds>0&&<small>استراحت کاری {humanTime(row.break_seconds)}</small>}</div></article>)}</div>
                {!data.results.length&&<div className="tm-report-empty"><TimeIcon name="clock"/><strong>فعالیتی در این بازه پیدا نشد</strong><p>تاریخ، ساعت یا فیلتر مرحله را تغییر دهید؛ فعالیت‌های ثبت‌شده در اینجا نمایش داده می‌شوند.</p><button type="button" className="sm-button" onClick={()=>preset(0)}>مشاهده امروز</button></div>}
                {data.count>30&&<nav className="tm-report-pages" aria-label="صفحه‌بندی گزارش زمان"><button type="button" className="sm-button" disabled={page===1} onClick={()=>setPage(page-1)}>قبلی</button><span>صفحه {format.format(page)} از {format.format(Math.ceil(data.count/30))}</span><button type="button" className="sm-button" disabled={page*30>=data.count} onClick={()=>setPage(page+1)}>بعدی</button></nav>}
            </>}
            {data.includes_historical_samples&&<p className="tm-report-footnote">بخشی از این گزارش از زمان‌های ذخیره‌شده در سوابق فعالیت بازیابی شده است.</p>}
        </>}
    </section>;
}

function humanTime(value:number){
    const total=Math.max(0,Math.floor(value));
    const parts=[Math.floor(total/3600),Math.floor(total/60)%60,total%60];
    const units=['ساعت','دقیقه','ثانیه'];
    return parts.map((n,i)=>n?new Intl.NumberFormat('fa-IR').format(n)+' '+units[i]:'').filter(Boolean).join(' و ')||'۰ ثانیه';
}
function TimeIcon({name}:{name:string}){
    const paths:Record<string,string>={clock:'M12 8v4l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',play:'m9 5 11 7-11 7Z',pause:'M8 5v14M16 5v14',eye:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7m13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0',signal:'M4 16v4m5-8v8m6-12v12m5-16v16',refresh:'M20 7v5h-5M4 17v-5h5M5 8a8 8 0 0 1 13-3l2 3M4 16l2 3a8 8 0 0 0 13-3',filter:'M4 6h16M7 12h10M10 18h4',info:'M12 11v6m0-10v1M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',calendar:'M8 3v4m8-4v4M3 10h18M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2',note:'M8 8h8M8 12h8M8 16h4M5 3h14v18H5Z'};
    return <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]??paths.clock}/></svg>;
}
