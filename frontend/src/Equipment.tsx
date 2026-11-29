import React from 'react';
import {createPortal} from 'react-dom';
import './equipment.css';
import './equipment-handover.css';
const PrivatePdf=React.lazy(()=>import('./PrivatePdf'));
type Person={id:number;name:string;phone:string;active:boolean};
type Doc={id:string;name:string;url:string;mime_type:string;size:number};
type Assignment={id:string;person:Person;assigned_at:string;date_jalali:string;ended_at:string|null;ended_date_jalali:string|null;status:string;archived:boolean;details:string;documents:Doc[]};
type HistoryEvent={id:string;title:string;details:string;date_jalali:string};
type Recipient=Person & {has_current:boolean};
type RecipientAssignment={assignment:Assignment;item_id:string;identifier:string;provider:string};
type Item={id:string;kind:'sim'|'phone';identifier:string;name:string;registered_owner:string;provider:string;removed_at:string|null;assigned:boolean;assignment:Assignment|null;history?:Assignment[];events?:HistoryEvent[];documents?:Doc[]};
type Page={filter_options?:Record<string,string[]>;results:Item[];count:number;offset:number;counts:{total:number;assigned:number;available:number}};
const root='/api/admin/personnel/inventory/';const fa=new Intl.NumberFormat('fa-IR');
const months=['فروردین','اردیبهشت','خرداد','تیر','مرداد','شهریور','مهر','آبان','آذر','دی','بهمن','اسفند'];
const formatter=new Intl.DateTimeFormat('en-US-u-ca-persian-nu-latn',{year:'numeric',month:'2-digit',day:'2-digit',timeZone:'Asia/Tehran'});
function parts(date:Date){const p=formatter.formatToParts(date);return ['year','month','day'].map(k=>Number(p.find(x=>x.type===k)?.value))}
function today(){return parts(new Date()).map((v,i)=>String(v).padStart(i?2:4,'0')).join('/')}
function monthStart(year:number,month:number){for(let day=18;day<=23;day++){const date=new Date(Date.UTC(year+621,2,day,12));const p=parts(date);if(p[0]===year&&p[1]===1&&p[2]===1){date.setUTCDate(date.getUTCDate()+(month<=6?(month-1)*31:186+(month-7)*30));return date}}return new Date(NaN)}
async function request<T>(url:string,method='GET',data?:unknown,signal?:AbortSignal):Promise<T>{
 const csrf=document.cookie.split('; ').find(x=>x.startsWith('csrftoken='))?.slice(10)||'';
 const r=await fetch(url,{method,credentials:'include',signal,headers:{'X-CSRFToken':csrf,...(data instanceof FormData?{}:{'Content-Type':'application/json'})},body:data===undefined?undefined:data instanceof FormData?data:JSON.stringify(data)});
 const result=await r.json().catch(()=>({}));if(!r.ok)throw new Error(typeof result.detail==='string'?result.detail:Object.values(result).flat().join('، ')||'عملیات انجام نشد. دوباره تلاش کنید.');return result;
}
function message(e:unknown){return e instanceof TypeError?'ارتباط با سرور برقرار نشد. دوباره تلاش کنید.':e instanceof Error?e.message:'عملیات انجام نشد.'}
function Phone({value}:{value:string}){return <bdi>{value.startsWith('+98')?'0'+value.slice(3):value}</bdi>}
function Badge({assigned}:{assigned:boolean}){return <span className={`eq-badge ${assigned?'assigned':'available'}`}><i/>{assigned?'واگذارشده':'آزاد / موجود'}</span>}
function Modal({title,children,onClose,busy=false,compact=false}:{title:string;children:React.ReactNode;onClose:()=>void;busy?:boolean;compact?:boolean}){
 const ref=React.useRef<HTMLDialogElement>(null);const id=React.useId();
 React.useEffect(()=>{const d=ref.current!;const previous=document.activeElement as HTMLElement|null;const overflow=document.body.style.overflow;document.body.style.overflow='hidden';d.showModal();return()=>{d.close();document.body.style.overflow=overflow;if(previous?.isConnected)previous.focus()}},[]);
 return createPortal(<dialog className={'eq eq-modal'+(compact?' eq-compact-modal':'')} ref={ref} aria-labelledby={id} onCancel={e=>{e.preventDefault();e.stopPropagation();if(!busy)onClose()}}><header><div><small>مدیریت تجهیزات و تعهدات</small><h2 id={id}>{title}</h2></div><button type="button" aria-label={`بستن ${title}`} disabled={busy} onClick={onClose}>×</button></header><div className="eq-modal-body">{children}</div></dialog>,document.body);
}
export function JalaliDate({value,onChange,disabled=false,label='تاریخ تحویل / بازگشت (شمسی)',required=true}:{value:string;onChange:(s:string)=>void;disabled?:boolean;label?:string;required?:boolean}){
 const [open,setOpen]=React.useState(false);const parsed=value.split('/').map(Number);const initial=parsed[0]>=1200&&parsed[0]<=1600&&parsed[1]>=1&&parsed[1]<=12?parsed:parts(new Date());const [view,setView]=React.useState([initial[0],initial[1]]);const id=React.useId();
 const start=monthStart(view[0],view[1]);const following=monthStart(view[1]===12?view[0]+1:view[0],view[1]===12?1:view[1]+1);const days=Math.round((following.getTime()-start.getTime())/86400000);const offset=(start.getUTCDay()+1)%7;
 const move=(delta:number)=>setView(([y,m])=>m+delta<1?[y-1,12]:m+delta>12?[y+1,1]:[y,m+delta]);
 return <div className="eq-date"><label htmlFor={id}>{label}</label><div className="eq-date-input"><input id={id} dir="ltr" value={value} required={required} placeholder="1405/08/18" disabled={disabled} onChange={e=>onChange(e.target.value)}/><button type="button" disabled={disabled} aria-expanded={open} aria-label="انتخاب تاریخ شمسی" onClick={()=>setOpen(v=>!v)}>▦</button><button type="button" disabled={disabled} onClick={()=>onChange(today())}>امروز</button></div>{open&&<div className="eq-calendar" role="group" aria-label="تقویم شمسی"><div className="eq-calendar-head"><button type="button" disabled={view[0]<=1200&&view[1]===1} aria-label="ماه قبل" onClick={()=>move(-1)}>→</button><b>{months[view[1]-1]} {new Intl.NumberFormat('fa-IR',{useGrouping:false}).format(view[0])}</b><button type="button" disabled={view[0]>=1600&&view[1]===12} aria-label="ماه بعد" onClick={()=>move(1)}>←</button></div><div className="eq-days">{['ش','ی','د','س','چ','پ','ج'].map((d,i)=><span key={i}>{d}</span>)}{Array.from({length:offset},(_,i)=><span key={'e'+i}/>)}{Array.from({length:days},(_,i)=>{const v=`${view[0]}/${String(view[1]).padStart(2,'0')}/${String(i+1).padStart(2,'0')}`;return <button type="button" key={v} aria-pressed={value===v} onClick={()=>{onChange(v);setOpen(false)}}>{fa.format(i+1)}</button>})}</div></div>}</div>
}
function Documents({docs,onPreview}:{docs:Doc[];onPreview:(d:Doc)=>void}){return docs.length?<ul className="eq-documents">{docs.map(d=><li key={d.id}><span className="eq-file-icon">{d.mime_type==='application/pdf'?'PDF':'تصویر'}</span><button type="button" onClick={()=>onPreview(d)}><b>{d.name}</b><small>{fa.format(Math.ceil(d.size/1000))} کیلوبایت · مشاهده سند ↗</small></button></li>)}</ul>:<p className="eq-muted">هنوز تعهدنامه‌ای ثبت نشده است.</p>}
export function EquipmentPage({level}:{level:'read'|'write'}){
 const [recipientView,setRecipientView]=React.useState(false);
 const defaults={provider:'',registered_owner:'',name:'',owner_state:'',recipient:'',documents:'',date_field:'created',date_from:'',date_to:'',ordering:'identifier'};const [filters,setFilters]=React.useState(defaults);const [filterDraft,setFilterDraft]=React.useState(defaults);const filterCount=Object.entries(filters).filter(([k,v])=>v&&v!==defaults[k as keyof typeof defaults]).length;

 const [removed,setRemoved]=React.useState(false);
 const writable=level==='write';const [kind,setKind]=React.useState<'sim'|'phone'>('sim');const [status,setStatus]=React.useState('all');const [search,setSearch]=React.useState('');const [offset,setOffset]=React.useState(0);const [page,setPage]=React.useState<Page|null>(null);const [loading,setLoading]=React.useState(true);const [error,setError]=React.useState('');const [notice,setNotice]=React.useState('');const [version,setVersion]=React.useState(0);const [selected,setSelected]=React.useState<string|null>(null);const [adding,setAdding]=React.useState(false);const [busy,setBusy]=React.useState(false);const csv=React.useRef<HTMLInputElement>(null);
 React.useEffect(()=>{if(recipientView)return;const c=new AbortController();setLoading(true);setError('');const timer=setTimeout(()=>{void request<Page>(root+`?kind=${kind}&status=${status}&search=${encodeURIComponent(search)}&offset=${offset}&removed=${removed?1:0}&${new URLSearchParams(filters)}`,'GET',undefined,c.signal).then(p=>{if(!c.signal.aborted)setPage(p)}).catch(e=>{if(!c.signal.aborted)setError(message(e))}).finally(()=>{if(!c.signal.aborted)setLoading(false)})},200);return()=>{clearTimeout(timer);c.abort()}},[kind,status,search,offset,version,recipientView,removed,filters]);
 const refresh=()=>setVersion(v=>v+1);
 const template=()=>{const text=(kind==='sim'?'phone_number,name,provider,registered_owner':'serial_number,name')+'\r\n';const url=URL.createObjectURL(new Blob(['\uFEFF'+text],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=kind+'-template.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 const importFile=async(file:File)=>{setBusy(true);setError('');setNotice('');try{const f=new FormData();f.append('kind',kind);f.append('file',file);const r=await request<{added:number;existing:number}>(root+'import/','POST',f);setNotice(`${fa.format(r.added)} مورد اضافه شد؛ ${fa.format(r.existing)} مورد از قبل موجود بود.`);setOffset(0);refresh()}catch(e){setError(message(e))}finally{setBusy(false)}};
 return <section className="eq" dir="rtl"><header className="eq-heading workspace-hero"><div><span className="eq-eyebrow">موجودی و مسئولیت تحویل</span><h1>سیم‌کارت‌ها و گوشی‌ها</h1><p>موجودی، مسئول تحویل و تعهدنامه‌ها؛ یک‌جا و با سابقه روشن.</p></div><span className="eq-access">{writable?'مشاهده و مدیریت':'فقط مشاهده'}</span></header><div className="eq-tabs workspace-segments" role="group" aria-label="نوع تجهیزات">{(['sim','phone'] as const).map(k=><button type="button" key={k} disabled={busy} aria-pressed={kind===k} onClick={()=>{setKind(k);setFilters(defaults);setFilterDraft(defaults);setRecipientView(false);setRemoved(false);setOffset(0);setStatus('all');setSearch('');setPage(null);setNotice('')}}><span aria-hidden="true">{k==='sim'?'▣':'▯'}</span>{k==='sim'?'مدیریت سیم‌کارت':'مدیریت گوشی'}</button>)}</div>
 {kind==='sim'&&<div className="eq-segment eq-sim-navigation" role="group" aria-label="نمای مدیریت سیم‌کارت"><button type="button" aria-pressed={!recipientView&&!removed} onClick={()=>{setRecipientView(false);setRemoved(false);setOffset(0);setStatus('all')}}>موجودی سیم‌کارت‌ها</button><button type="button" aria-pressed={recipientView} onClick={()=>setRecipientView(true)}>تحویل‌گیرندگان سیم‌کارت</button><button type="button" aria-pressed={!recipientView&&removed} onClick={()=>{setRecipientView(false);setRemoved(true);setOffset(0);setStatus('all')}}>سیم‌کارت‌های حذف‌شده</button></div>}
 {recipientView?<Recipients onSelect={setSelected} version={version} writable={writable} onChanged={refresh}/>:<>
 <div className="eq-stats workspace-metrics">{[['total','کل موجودی'],['assigned','واگذارشده'],['available','آزاد و آماده تحویل']].map(([key,label])=><div key={key}><small>{label}</small><strong>{page?fa.format(page.counts[key as keyof Page['counts']]):'—'}</strong><i className={key}/></div>)}</div>
 <section className="eq-panel workspace-surface"><div className="eq-toolbar"><label className="eq-search"><span>جست‌وجو</span><input value={search} onChange={e=>{setSearch(e.target.value);setOffset(0)}} placeholder={kind==='sim'?'شماره، مالک ثبتی، اپراتور یا مسئول تحویل…':'سریال، مدل یا مسئول تحویل…'}/></label><label>وضعیت تخصیص<select value={status} onChange={e=>{setStatus(e.target.value);setOffset(0)}}><option value="all">همه {kind==='sim'?'سیم‌کارت‌ها':'گوشی‌ها'}</option><option value="assigned">واگذارشده</option><option value="available">آزاد / موجود</option></select></label><div className="eq-actions"><button type="button" disabled={busy||loading} onClick={refresh} aria-label="به‌روزرسانی موجودی">↻</button>{writable&&!removed&&<><button type="button" disabled={busy} onClick={()=>csv.current?.click()}>{busy?'در حال وارد کردن…':'ورود لیست CSV'}</button><button type="button" className="eq-primary" disabled={busy} onClick={()=>setAdding(true)}>＋ ثبت {kind==='sim'?'سیم‌کارت':'گوشی'}</button></>}</div></div>{writable&&!removed&&<div className="eq-import-help"><span>ورود گروهی تا ۵۰۰ ردیف؛ فایل UTF-8 شامل {kind==='sim'?'phone_number':'serial_number'} و name {kind==='sim'&&'، provider و registered_owner'}</span><button type="button" onClick={template}>دریافت قالب CSV ↓</button><input ref={csv} type="file" hidden accept=".csv,text/csv" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void importFile(file)}}/></div>}
 <details className="eq-filter-panel"><summary><span className="eq-filter-heading"><i aria-hidden="true">⌕</i><span><b>فیلترهای بیشتر</b><small>فیلترهای دقیق برای یک فهرست مرتب‌تر</small></span></span><span>{filterCount?`${fa.format(filterCount)} فیلتر فعال`:'مالکیت، تحویل، اسناد و بازه زمانی'}</span></summary><form onSubmit={e=>{e.preventDefault();setFilters({...filterDraft});setOffset(0)}}><div className="eq-filter-grid">{(kind==='sim'?['provider','registered_owner']:['name']).map(key=><label key={key}>{({provider:'اپراتور',registered_owner:'مالک ثبتی',name:'نام / مدل گوشی'} as Record<string,string>)[key]}<select value={filterDraft[key as keyof typeof defaults]} onChange={e=>setFilterDraft(v=>({...v,[key]:e.target.value}))}><option value="">همه موارد</option>{Array.from(new Set([...(page?.filter_options?.[key]||[]),filters[key as keyof typeof defaults]].filter(Boolean))).map(value=><option key={value}>{value}</option>)}</select></label>)}{kind==='sim'&&<label>وضعیت ثبت مالک<select value={filterDraft.owner_state} onChange={e=>setFilterDraft(v=>({...v,owner_state:e.target.value}))}><option value="">همه</option><option value="known">مالک ثبت شده</option><option value="missing">فاقد مالک ثبتی</option></select></label>}<label>تحویل‌گیرنده فعلی<input value={filterDraft.recipient} maxLength={200} placeholder="نام یا شماره تماس" onChange={e=>setFilterDraft(v=>({...v,recipient:e.target.value}))}/></label><label>اسناد و تعهدنامه‌ها<select value={filterDraft.documents} onChange={e=>setFilterDraft(v=>({...v,documents:e.target.value}))}><option value="">همه</option><option value="yes">دارای سند در پرونده یا تاریخچه</option><option value="no">فاقد سند</option></select></label><label>مبنای بازه زمانی<select value={filterDraft.date_field} onChange={e=>setFilterDraft(v=>({...v,date_field:e.target.value}))}><option value="created">تاریخ ثبت در موجودی</option><option value="delivery">تاریخ تحویل فعلی</option></select></label><JalaliDate label="از تاریخ (شمسی)" required={false} value={filterDraft.date_from} onChange={date_from=>setFilterDraft(v=>({...v,date_from}))}/><JalaliDate label="تا تاریخ (شمسی)" required={false} value={filterDraft.date_to} onChange={date_to=>setFilterDraft(v=>({...v,date_to}))}/><label className="eq-filter-sort">مرتب‌سازی<select value={filterDraft.ordering} onChange={e=>setFilterDraft(v=>({...v,ordering:e.target.value}))}>{[['identifier','شماره / سریال صعودی'],['-identifier','شماره / سریال نزولی'],['-created_at','جدیدترین ثبت'],['created_at','قدیمی‌ترین ثبت'],['name','عنوان / مدل'],...(kind==='sim'?[['registered_owner','نام مالک ثبتی']]:[])].map(([value,label])=><option key={value} value={value}>{label}</option>)}</select></label></div><footer><small>تاریخ‌ها بر اساس ساعت تهران و شامل هر دو روز ابتدا و پایان هستند.</small><button type="button" onClick={()=>{setFilters(defaults);setFilterDraft(defaults);setStatus('all');setSearch('');setOffset(0)}}>پاک‌کردن همه فیلترها</button><button className="eq-primary" type="submit">اعمال فیلترها</button></footer></form></details>
 {error&&<div className="eq-error" role="alert">{error}<button type="button" onClick={refresh}>تلاش دوباره</button></div>}{notice&&<p className="eq-notice" role="status">{notice}</p>}
 {loading?<div className="eq-empty" role="status">در حال دریافت موجودی…</div>:!error&&(!page?.results.length?<div className="eq-empty"><span aria-hidden="true">{kind==='sim'?'▣':'▯'}</span><h2>{search||status!=='all'||filterCount>0?'موردی با این مشخصات پیدا نشد.':removed?'سیم‌کارت حذف‌شده‌ای وجود ندارد.':'هنوز موردی ثبت نشده است.'}</h2><p>{search||status!=='all'||filterCount>0?'عبارت جست‌وجو یا فیلتر را تغییر دهید.':removed?'':'برای شروع، یک مورد ثبت کنید یا لیست CSV را وارد کنید.'}</p></div>:<><div className="eq-table-wrap"><table><thead><tr><th>{kind==='sim'?'شماره سیم‌کارت':'شماره سریال'}</th><th>{kind==='sim'?'اپراتور':'نام / مدل گوشی'}</th>{kind==='sim'&&<th>مالک ثبتی</th>}<th>وضعیت</th><th>مسئول تحویل</th><th>تاریخ تحویل</th><th><span className="eq-sr">جزئیات</span></th></tr></thead><tbody>{page.results.map(item=><tr key={item.id}><td><button className="eq-identity" type="button" onClick={()=>setSelected(item.id)}>{kind==='sim'?<Phone value={item.identifier}/>:<bdi>{item.identifier}</bdi>}</button></td><td>{(kind==='sim'?item.provider:item.name)||'—'}{kind==='sim'&&item.name&&<small className="eq-table-label">{item.name}</small>}</td>{kind==='sim'&&<td><span className="eq-owner-name">{item.registered_owner||'ثبت نشده'}</span></td>}<td><Badge assigned={item.assigned}/></td><td>{item.assignment?.person.name||'تحویل داده نشده'}</td><td><bdi>{item.assignment?.date_jalali||'—'}</bdi></td><td><button type="button" className="eq-detail-link" aria-label={`جزئیات ${item.identifier}`} onClick={()=>setSelected(item.id)}>جزئیات ←</button></td></tr>)}</tbody></table></div><footer className="eq-pagination"><span>{fa.format(page.count)} مورد</span><div><button type="button" disabled={offset===0} onClick={()=>setOffset(n=>Math.max(0,n-40))}>صفحه قبل</button><span>{fa.format(Math.floor(offset/40)+1)}</span><button type="button" disabled={offset+40>=page.count} onClick={()=>setOffset(n=>n+40)}>صفحه بعد</button></div></footer></>)}
 </section></>}{adding&&<CreateItem kind={kind} onClose={()=>setAdding(false)} onCreated={item=>{setAdding(false);refresh();setSelected(item.id)}}/>}{selected&&<ItemDetails id={selected} writable={writable} onClose={()=>setSelected(null)} onChanged={refresh} onRemovalChanged={restored=>{setSelected(null);setOffset(0);setNotice(restored?'سیم‌کارت به موجودی بازگشت.':'سیم‌کارت از موجودی حذف شد.');refresh()}}/>}</section>
}
function PersonnelPicker({selected,onSelect,excludeId,includeTerminated=false,disabled=false}:{selected:Person|null;onSelect:(p:Person|null)=>void;excludeId?:number;includeTerminated?:boolean;disabled?:boolean}){
 const [search,setSearch]=React.useState(''),[results,setResults]=React.useState<Person[]>([]),[loading,setLoading]=React.useState(true),[error,setError]=React.useState('');
 const [revision,retry]=React.useReducer(n=>n+1,0);const id=React.useId();const searchRef=React.useRef<HTMLInputElement>(null);
 React.useEffect(()=>{
  const c=new AbortController();setLoading(true);setResults([]);setError('');
  const timer=setTimeout(()=>{void request<Person[]>(root+'people/?'+new URLSearchParams({search,...(includeTerminated?{include_terminated:'1'}:{})}),'GET',undefined,c.signal)
   .then(value=>{if(!c.signal.aborted)setResults(value.filter(p=>p.id!==excludeId))})
   .catch(e=>{if(!c.signal.aborted)setError(message(e))}).finally(()=>{if(!c.signal.aborted)setLoading(false)})},250);
  return()=>{clearTimeout(timer);c.abort()};
 },[search,excludeId,includeTerminated,revision]);
 return <section className="eq-person-picker" aria-label="انتخاب تحویل‌گیرنده">
  <div className="eq-picker-heading"><span className="eq-step-number">۱</span><div><h4>انتخاب تحویل‌گیرنده</h4><p>نام، نام خانوادگی یا شماره همراه را جست‌وجو کنید.</p></div></div>
  {selected?<div className="eq-person-selected" role="status"><span className="eq-person-avatar" aria-hidden="true">{selected.name.trim().slice(0,1)}</span><div><small>تحویل‌گیرنده انتخاب‌شده</small><b>{selected.name}</b><span><Phone value={selected.phone}/>{!selected.active&&' · پایان همکاری'}</span></div><button type="button" disabled={disabled} onClick={()=>{onSelect(null);setSearch('');requestAnimationFrame(()=>searchRef.current?.focus())}}>تغییر فرد</button></div>:<>
   <label className="eq-picker-search" htmlFor={id}>جست‌وجوی پرسنل<input ref={searchRef} id={id} type="search" autoComplete="off" maxLength={150} value={search} disabled={disabled} onChange={e=>{setSearch(e.target.value);setResults([]);setLoading(true)}} placeholder="برای مثال: نام و نام خانوادگی یا ۰۹۱۲…"/></label>
   <div className="eq-picker-status" aria-live="polite">{loading?'در حال جست‌وجوی پرسنل…':error?'دریافت فهرست انجام نشد.':results.length?fa.format(results.length)+' نفر · برای انتخاب روی نام بزنید':'فردی با این مشخصات پیدا نشد.'}</div>
   {error?<div className="eq-error" role="alert">{error}<button type="button" disabled={disabled} onClick={retry}>تلاش دوباره</button></div>:!loading&&<div className="eq-person-results" role="group" aria-label="نتایج انتخاب پرسنل">{results.map(p=><button type="button" key={p.id} disabled={disabled} className="eq-person-option" onClick={()=>onSelect(p)}><span className="eq-person-avatar" aria-hidden="true">{p.name.trim().slice(0,1)}</span><span><b>{p.name}</b><small><Phone value={p.phone}/>{!p.active&&' · پایان همکاری'}</small></span><span className="eq-person-pick">انتخاب ←</span></button>)}{!results.length&&<p className="eq-picker-empty">نام یا شماره را کوتاه‌تر وارد کنید و دوباره جست‌وجو کنید.</p>}</div>}
   {!loading&&results.length>=49&&<small className="eq-muted">برای محدودکردن نتایج، نام کامل یا شماره همراه را وارد کنید.</small>}
  </>}
 </section>
}
function CreateItem({kind,onClose,onCreated}:{kind:'sim'|'phone';onClose:()=>void;onCreated:(i:Item)=>void}){
 const [busy,setBusy]=React.useState(false);const [error,setError]=React.useState('');
 return <Modal compact title={`ثبت ${kind==='sim'?'سیم‌کارت':'گوشی'} جدید`} onClose={onClose} busy={busy}>
 <div className="eq-create-intro"><span className="eq-create-icon" aria-hidden="true">{kind==='sim'?'▣':'▯'}</span><div><h3>افزودن به موجودی شرکت</h3><p>ابتدا مشخصات را ثبت کنید؛ سپس تحویل‌گیرنده و تعهدنامه را اضافه کنید.</p></div></div>
 <form className="eq-form eq-create-form" onSubmit={e=>{e.preventDefault();if(busy)return;const f=new FormData(e.currentTarget);setBusy(true);setError('');void request<Item>(root,'POST',{kind,identifier:f.get('identifier'),name:f.get('name'),provider:f.get('provider'),registered_owner:f.get('registered_owner')}).then(onCreated).catch(e=>setError(message(e))).finally(()=>setBusy(false))}}>
 <fieldset disabled={busy}><label className="eq-identifier-field">{kind==='sim'?'شماره سیم‌کارت':'شماره سریال / IMEI'}<input name="identifier" required maxLength={kind==='sim'?20:200} dir="ltr" inputMode={kind==='sim'?'tel':'text'} autoComplete="off" placeholder={kind==='sim'?'0912 123 4567':'Serial number / IMEI'}/><small>{kind==='sim'?'شماره همراه ۱۱ رقمی، با صفر یا پیش‌شماره ۹۸+':'شماره سریال درج‌شده روی دستگاه را وارد کنید.'}</small></label>
 {kind==='sim'&&<><ProviderField required/><OwnerField/></>}<label>{kind==='sim'?'عنوان (اختیاری)':'نام / مدل گوشی (اختیاری)'}<input name="name" maxLength={200} placeholder={kind==='sim'?'برای مثال: خط فروش شعبه مرکزی':'برای مثال: Samsung A54'}/></label></fieldset>
 {error&&<div className="eq-error" role="alert">{error}</div>}<div className="eq-create-next"><span aria-hidden="true">۲</span><p><b>مرحله بعد: تحویل و مدارک</b><small>پس از ثبت، پرونده این مورد به‌صورت خودکار باز می‌شود.</small></p></div>
 <footer className="eq-form-footer"><button type="submit" className="eq-primary" disabled={busy}>{busy?'در حال ثبت…':'ثبت و ادامه به پرونده ←'}</button><button type="button" disabled={busy} onClick={onClose}>انصراف</button></footer></form></Modal>
}
function ItemDetails({id,writable,onClose,onChanged,onRemovalChanged}:{id:string;writable:boolean;onClose:()=>void;onChanged:()=>void;onRemovalChanged:(restored:boolean)=>void}){
 const [item,setItem]=React.useState<Item|null>(null);const [loading,setLoading]=React.useState(true);const [error,setError]=React.useState('');const [busy,setBusy]=React.useState(false);const [notice,setNotice]=React.useState('');const [preview,setPreview]=React.useState<Doc|null>(null);const [version,setVersion]=React.useState(0);const [recipient,setRecipient]=React.useState<Person|null>(null);const [date,setDate]=React.useState(today);const [returning,setReturning]=React.useState(false);const file=React.useRef<HTMLInputElement>(null);
 React.useEffect(()=>{const c=new AbortController();setLoading(true);setError('');void request<Item>(root+id+'/','GET',undefined,c.signal).then(i=>{if(!c.signal.aborted)setItem(i)}).catch(e=>{if(!c.signal.aborted)setError(message(e))}).finally(()=>{if(!c.signal.aborted)setLoading(false)});return()=>c.abort()},[id,version]);

 const change=(value:Item)=>{setItem(value);setNotice('اطلاعات با موفقیت ثبت شد.');onChanged()};
 const upload=async(upload:File,assignmentId?:string)=>{if(!item)return;setBusy(true);setError('');setNotice('');try{const f=new FormData();f.append('file',upload);f.append('current_assignment_id',item.assignment?.id||'');change(await request<Item>(root+id+(assignmentId?'/assignments/'+assignmentId:'')+'/documents/','POST',f))}catch(e){setError(message(e))}finally{setBusy(false)}};
 const submit=async(e:React.FormEvent<HTMLFormElement>)=>{e.preventDefault();if(!item||busy||(!returning&&!recipient))return;const form=e.currentTarget;const f=new FormData(form);setBusy(true);setError('');setNotice('');try{change(await request<Item>(root+id+'/assign/','POST',{user_id:returning?null:recipient!.id,current_assignment_id:item.assignment?.id||null,date_jalali:date,details:f.get('details')}));setRecipient(null);setReturning(false);form.reset()}catch(e){setError(message(e))}finally{setBusy(false)}};
 const [confirmRemoval,setConfirmRemoval]=React.useState(false);
 const [section,setSection]=React.useState<'overview'|'history'|'manage'>('overview');
 const changeRemoval=async(restored:boolean)=>{
  setBusy(true);setError('');
  try{
   await request<Item>(root+id+'/',restored?'PATCH':'DELETE',restored?{restore:true}:undefined);
   onRemovalChanged(restored);
  }catch(e){setError(message(e))}finally{setBusy(false)}
 };
 return <Modal title={item?(item.kind==='sim'?'جزئیات سیم‌کارت':'جزئیات گوشی'):'جزئیات تجهیزات'} onClose={onClose} busy={busy}>{error&&<div className="eq-error" role="alert">{error}<button type="button" disabled={busy} onClick={()=>setVersion(v=>v+1)}>به‌روزرسانی جزئیات</button></div>}{notice&&<p className="eq-notice" role="status">{notice}</p>}{loading?<p role="status">در حال دریافت جزئیات…</p>:item&&<>
 <div className="eq-item-hero"><span className="eq-item-icon" aria-hidden="true">{item.kind==='sim'?'▣':'▯'}</span><div><span>{item.provider||item.name|| (item.kind==='sim'?'سیم‌کارت شرکت':'گوشی شرکت')}</span><h3>{item.kind==='sim'?<Phone value={item.identifier}/>:<bdi>{item.identifier}</bdi>}</h3></div><Badge assigned={item.assigned}/></div>{section==='manage'&&item.kind==='sim'&&<div className="eq-owner-card"><span>مالک ثبتی سیم‌کارت</span><strong>{item.registered_owner||'هنوز ثبت نشده'}</strong><small>شخص یا شرکتی که سیم‌کارت به نام او ثبت شده است؛ مستقل از مسئول تحویل.</small></div>}
 <nav className="eq-detail-nav" aria-label="بخش‌های پرونده تجهیزات">{([['overview','نمای کلی و اسناد'],['history','درخت تاریخچه'],['manage','مدیریت و تحویل']] as const).map(([key,label])=><button type="button" key={key} aria-pressed={section===key} onClick={()=>setSection(key)}>{label}</button>)}</nav>
 <div className="eq-detail-summary"><div><small>مسئول فعلی</small><b>{item.assignment?.person.name||'آزاد و آماده تحویل'}</b></div><div><small>دفعات تحویل</small><b>{fa.format(item.history?.length||0)}</b></div><div><small>اسناد و تعهدنامه‌ها</small><b>{fa.format((item.documents?.length||0)+(item.history||[]).reduce((n,a)=>n+a.documents.length,0))}</b></div></div>
 {item.removed_at&&<p className="eq-notice">این سیم‌کارت از موجودی حذف شده است. سابقه و اسناد آن در دسترس هستند.</p>}
 {section==='overview'&&<div className="eq-detail-grid">{item.kind==='sim'&&<section className="eq-card"><h3>مالک ثبتی سیم‌کارت</h3><strong className="eq-owner-name">{item.registered_owner||'هنوز ثبت نشده'}</strong><p className="eq-muted">مالک قانونی خط نزد اپراتور؛ مستقل از تحویل‌گیرنده.</p></section>}<section className="eq-card"><h3>وضعیت فعلی تحویل</h3>{item.assignment?<dl><div><dt>تحویل‌گیرنده</dt><dd>{item.assignment.person.name}{!item.assignment.person.active&&' (پایان همکاری)'}</dd></div><div><dt>شماره تماس</dt><dd><Phone value={item.assignment.person.phone}/></dd></div><div><dt>تاریخ تحویل (شمسی)</dt><dd><bdi>{item.assignment.date_jalali}</bdi></dd></div>{item.assignment.details&&<div><dt>یادداشت تحویل</dt><dd className="eq-notes">{item.assignment.details}</dd></div>}</dl>:<div className="eq-available-note"><b>این مورد آزاد است.</b><p>در حال حاضر به هیچ‌یک از پرسنل اختصاص ندارد.</p></div>}</section>
 <section className="eq-card"><div className="eq-card-title"><h3>{item.assigned?'تعهدنامه تحویل‌گیرنده فعلی':'اسناد این مورد'}</h3>{writable&&<button type="button" disabled={busy} onClick={()=>file.current?.click()}>{busy?'در حال ذخیره…':'＋ بارگذاری سند'}</button>}</div><Documents docs={item.assignment?.documents||item.documents||[]} onPreview={setPreview}/><p className="eq-muted">تصویر PNG، JPG، WebP یا PDF؛ حداکثر ۱۰ مگابایت. اسناد هر تحویل در سابقه آن باقی می‌مانند.</p><input ref={file} hidden type="file" accept=".png,.jpg,.jpeg,.webp,.pdf" disabled={busy} onChange={e=>{const f=e.target.files?.[0];e.target.value='';if(f)void upload(f)}}/></section></div>}
 {section==='manage'&&writable&&!item.removed_at&&<section className="eq-card eq-handover"><div className="eq-handover-heading"><div><span>مدیریت مسئولیت و تحویل</span><h3>{item.assigned?'انتقال یا بازگشت به موجودی':'تحویل به پرسنل'}</h3><p>تحویل‌گیرنده را انتخاب کنید و تاریخ و توضیحات را ثبت کنید.</p></div></div>
 <form className="eq-form" onSubmit={e=>void submit(e)}><fieldset disabled={busy}>
 {item.assigned&&<div className="eq-handover-modes" role="group" aria-label="نوع عملیات تحویل"><button type="button" aria-pressed={!returning} onClick={()=>setReturning(false)}><b>تحویل به شخص دیگر</b><small>ثبت مسئول جدید و حفظ سابقه قبلی</small></button><button type="button" aria-pressed={returning} onClick={()=>setReturning(true)}><b>بازگشت به موجودی</b><small>آزادکردن برای تحویل در آینده</small></button></div>}
 {returning?<div className="eq-return-summary"><b>بازگشت از {item.assignment?.person.name}</b><p>پس از ثبت، این مورد آزاد می‌شود؛ تاریخچه و اسناد تحویل قبلی حفظ می‌شوند.</p></div>:<PersonnelPicker selected={recipient} onSelect={setRecipient} excludeId={item.assignment?.person.id} disabled={busy}/>}
 <section className="eq-handover-record"><div className="eq-picker-heading"><span className="eq-step-number">{returning?'۱':'۲'}</span><div><h4>تاریخ و جزئیات {returning?'بازگشت':'تحویل'}</h4><p>تاریخ بر اساس تقویم هجری شمسی ثبت می‌شود.</p></div></div><JalaliDate value={date} onChange={setDate} disabled={busy}/><label>یادداشت {returning?'بازگشت':'تحویل'} (اختیاری)<textarea name="details" maxLength={20000} rows={3} placeholder="شرایط تحویل یا توضیحات تکمیلی…"/></label></section>
 </fieldset><div className="eq-submit-line"><p>{returning?'وضعیت پس از ثبت: آزاد و آماده تحویل':recipient?`تحویل به ${recipient.name}`:'برای ادامه، تحویل‌گیرنده را انتخاب کنید.'}</p><button className="eq-primary" disabled={busy||(!returning&&!recipient)}>{busy?'در حال ثبت…':returning?'ثبت بازگشت به موجودی':'تأیید و ثبت تحویل ←'}</button></div></form></section>}

 {section==='manage'&&writable&&<details className="eq-card eq-edit-identity"><summary>{item.kind==='sim'?'ویرایش اپراتور و عنوان':'ویرایش نام یا مدل گوشی'}</summary><InventoryForm key={item.id} item={item} onSaved={change}/></details>}
 {section==='history'&&<EquipmentHistory item={item} writable={writable} busy={busy} onSaved={change} onPreview={setPreview} onUpload={upload}/>}

 {section==='manage'&&writable&&item.kind==='sim'&&<section className="eq-card eq-removal">
 <h3>مدیریت موجودی سیم‌کارت</h3>
 {item.removed_at?<button type="button" disabled={busy} onClick={()=>void changeRemoval(true)}>بازگرداندن به موجودی</button>:
 confirmRemoval?<><p>شماره <Phone value={item.identifier}/> از فهرست موجودی حذف می‌شود. تخصیص، تاریخچه و تعهدنامه‌ها حفظ می‌شوند.</p>
 <div className="eq-segment"><button className="eq-danger" type="button" disabled={busy} onClick={()=>void changeRemoval(false)}>{busy?'در حال حذف…':'تأیید حذف از موجودی'}</button><button type="button" disabled={busy} onClick={()=>setConfirmRemoval(false)}>انصراف</button></div></>:
 <button className="eq-danger" type="button" disabled={busy} onClick={()=>setConfirmRemoval(true)}>حذف از موجودی سیم‌کارت‌ها</button>}
 {confirmRemoval&&error&&<p className="eq-error" role="alert">{error}</p>}
 </section>}
 </>}{preview&&<DocumentPreview doc={preview} onClose={()=>setPreview(null)}/>}</Modal>
}

function EquipmentHistory({item,writable,busy,onSaved,onPreview,onUpload}:{item:Item;writable:boolean;busy:boolean;onSaved:(i:Item)=>void;onPreview:(d:Doc)=>void;onUpload:(f:File,id?:string)=>void}){
 const [search,setSearch]=React.useState(''),[filter,setFilter]=React.useState('all');
 const entries=[...(item.history||[]).map(record=>({date:record.date_jalali,id:record.id,record})),...(item.events||[]).map(event=>({date:event.date_jalali,id:event.id,event}))].sort((a,b)=>b.date.localeCompare(a.date));
 const visible=entries.filter(e=>(filter==='all'||(filter==='assignments')===('record' in e))&&('record' in e?e.record.person.name+' '+e.record.person.phone+' '+e.record.details:e.event.title+' '+e.event.details).toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));
 const years=[...new Set(visible.map(e=>e.date.split('/')[0]))];
 return <section className="eq-card eq-history-workspace"><div className="eq-card-title"><div><span className="eq-eyebrow">مسیر مسئولیت و نگهداری</span><h3>درخت تاریخچه {item.kind==='sim'?'سیم‌کارت':'گوشی'}</h3></div><span className="eq-badge">{fa.format(entries.length)} رکورد</span></div><p className="eq-muted">سال را باز کنید؛ سپس برای مشاهده اسناد، جزئیات یا ویرایش، روی هر سابقه بزنید.</p>
 <div className="eq-history-filter"><label>جست‌وجو در سوابق<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="نام، شماره تماس یا توضیحات…"/></label><label>نوع سابقه<select value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">همه سوابق</option><option value="assignments">تحویل و بازگشت</option><option value="events">رویدادها</option></select></label></div>
 {item.kind==='sim'&&writable&&<div className="eq-history-actions"><details><summary>＋ ثبت رویداد</summary><HistoryForm endpoint={root+item.id+'/history/'} onSaved={onSaved}/></details><details><summary>＋ ثبت تحویل گذشته</summary><HistoryForm endpoint={root+item.id+'/assignments/'} historical onSaved={onSaved}/></details></div>}
 <div className="eq-tree">{years.map(year=><details className="eq-tree-year" key={year} open><summary><span>سال {year}</span><small>{fa.format(visible.filter(e=>e.date.startsWith(year+'/')).length)} سابقه</small></summary><div className="eq-history eq-tree-branches">{visible.filter(e=>e.date.startsWith(year+'/')).map(entry=><div className="eq-tree-node" key={entry.id}>{'record' in entry?<AssignmentDetails record={entry.record} itemId={item.id} editable={writable&&item.kind==='sim'} busy={busy} onSaved={onSaved} onPreview={onPreview} onUpload={onUpload}/>:<details><summary><span><b>{entry.event.title}</b><small><bdi>{entry.date}</bdi></small></span><span>رویداد ⌄</span></summary><div><p className="eq-notes">{entry.event.details||'توضیحی ثبت نشده است.'}</p>{writable&&<details className="eq-event-edit"><summary>ویرایش رویداد</summary><HistoryForm endpoint={root+item.id+'/history/'+entry.id+'/'} event={entry.event} onSaved={onSaved}/></details>}</div></details>}</div>)}</div></details>)}</div>
 {!visible.length&&<div className="eq-empty"><h3>{entries.length?'سابقه‌ای مطابق جست‌وجو پیدا نشد':'هنوز سابقه‌ای ثبت نشده است'}</h3><p className="eq-muted">{entries.length?'عبارت جست‌وجو یا نوع سابقه را تغییر دهید.':'تحویل‌ها و رویدادهای ثبت‌شده در این قسمت نمایش داده می‌شوند.'}</p></div>}</section>
}

function DocumentPreview({doc,onClose}:{doc:Doc;onClose:()=>void}){return <Modal title={doc.name} onClose={onClose}><div className="eq-preview">{doc.mime_type==='application/pdf'?<React.Suspense fallback={<p role="status">در حال آماده‌سازی نمایشگر PDF…</p>}><PrivatePdf url={doc.url}/></React.Suspense>:<img alt={doc.name} src={doc.url}/>}<div><a href={doc.url} target="_blank" rel="noopener noreferrer">باز کردن در صفحه جدید ↗</a><a href={doc.url+'?download=1'}>دریافت فایل ↓</a></div></div></Modal>}

function ProviderField({value='',required=false}:{value?:string;required?:boolean}){
 const [provider,setProvider]=React.useState(value);const id=React.useId();
 return <div className="eq-provider-field"><label htmlFor={id}>اپراتور {required?'':'(اختیاری)'}</label><div className="eq-provider-options" role="group" aria-label="اپراتورهای پیشنهادی">{['همراه اول','ایرانسل','رایتل','شاتل موبایل'].map(name=><button type="button" key={name} aria-pressed={provider===name} onClick={()=>setProvider(name)}>{name}</button>)}</div><input id={id} name="provider" value={provider} onChange={e=>setProvider(e.target.value)} required={required} maxLength={100} placeholder="اپراتور را انتخاب کنید یا نام دیگری بنویسید"/></div>
}

function InventoryForm({item,onSaved}:{item:Item;onSaved:(item:Item)=>void}){
 const [busy,setBusy]=React.useState(false),[error,setError]=React.useState('');
 return <form className="eq-form eq-inline-form" onSubmit={async e=>{
  e.preventDefault();
  const form=new FormData(e.currentTarget);
  setBusy(true);setError('');
  try{onSaved(await request<Item>(root+item.id+'/','PATCH',Object.fromEntries(form)))}
  catch(e){setError(message(e))}finally{setBusy(false)}
 }}><fieldset disabled={busy}><div className="eq-detail-grid">{item.kind==='sim'&&<><ProviderField value={item.provider}/><OwnerField value={item.registered_owner}/></>}<label>{item.kind==='sim'?'عنوان':'نام یا مدل گوشی'}<input name="name" maxLength={200} defaultValue={item.name}/></label></div></fieldset>{error&&<p className="eq-error" role="alert">{error}</p>}<button className="eq-primary" disabled={busy}>ذخیره مشخصات</button></form>
}

function HistoryForm({endpoint,event,record,historical=false,onSaved}:{endpoint:string;event?:HistoryEvent;record?:Assignment;historical?:boolean;onSaved:(item:Item)=>void}){
 const [date,setDate]=React.useState(event?.date_jalali||record?.date_jalali||today());
 const [end,setEnd]=React.useState(record?.ended_date_jalali||(historical?today():''));
 const [error,setError]=React.useState(''),[notice,setNotice]=React.useState(''),[busy,setBusy]=React.useState(false);
 const [recipient,setRecipient]=React.useState<Person|null>(null);
 const isAssignment=historical||!!record;
 return <form className="eq-form eq-inline-form" onSubmit={async e=>{
  e.preventDefault();if(busy||(historical&&!recipient))return;
  const form=e.currentTarget;
  const data=new FormData(form);
  setBusy(true);setError('');setNotice('');
  try{
   const value=await request<Item>(endpoint,record||event?'PATCH':'POST',{
    title:data.get('title'),details:data.get('details'),date_jalali:date,ended_date_jalali:end,user_id:recipient?.id
   });
   if(!record&&!event){form.reset();setRecipient(null)}
   onSaved(value);setNotice('ذخیره شد.');
  }catch(e){setError(message(e))}finally{setBusy(false)}
 }}><fieldset disabled={busy}>
 {historical&&<PersonnelPicker selected={recipient} onSelect={setRecipient} includeTerminated disabled={busy}/>}
 {!isAssignment&&<label>عنوان رویداد<input name="title" required maxLength={200} defaultValue={event?.title} placeholder="برای مثال، تعویض سیم‌کارت"/></label>}
 <div className="eq-detail-grid"><JalaliDate value={date} onChange={setDate} label={isAssignment?'تاریخ تحویل (شمسی)':'تاریخ رویداد (شمسی)'}/>
 {(historical||record&&(record.status!=='active'||record.archived))&&<JalaliDate value={end} onChange={setEnd} required={historical||!!record?.ended_at} label="تاریخ بازگشت (شمسی)"/>}</div>
 <label>توضیحات<textarea name="details" rows={3} maxLength={20000} defaultValue={record?.details||event?.details}/></label></fieldset>
 {error&&<p className="eq-error" role="alert">{error}</p>}{notice&&<p className="eq-notice" role="status">{notice}</p>}
 <button className="eq-primary" disabled={busy||(historical&&!recipient)}>{busy?'در حال ذخیره…':'ذخیره سابقه'}</button></form>
}

function AssignmentDetails({record,itemId,editable,busy,onSaved,onPreview,onUpload}:{record:Assignment;itemId:string;editable:boolean;busy:boolean;onSaved:(item:Item)=>void;onPreview:(doc:Doc)=>void;onUpload:(file:File,assignmentId:string)=>void}){
 const [editing,setEditing]=React.useState(false);
 const file=React.useRef<HTMLInputElement>(null);
 return <details><summary><span><b>{record.person.name}</b><small><bdi>{record.date_jalali}</bdi> تا <bdi>{record.ended_date_jalali||(record.status==='active'&&!record.archived?'اکنون':'نامشخص')}</bdi></small></span><span>{record.archived?'بایگانی':record.status==='active'?'تحویل فعلی':'بازگشته / منتقل‌شده'} ⌄</span></summary><div>
 {record.details&&<p className="eq-notes">{record.details}</p>}
 <Documents docs={record.documents} onPreview={onPreview}/>
 {editable&&<><div className="eq-segment"><button type="button" aria-expanded={editing} disabled={busy} onClick={()=>setEditing(value=>!value)}>{editing?'بستن فرم ویرایش':'ویرایش سابقه تحویل'}</button><button type="button" disabled={busy} onClick={()=>file.current?.click()}>＋ بارگذاری تعهدنامه</button></div><input ref={file} hidden type="file" accept=".png,.jpg,.jpeg,.webp,.pdf" onChange={e=>{const upload=e.target.files?.[0];e.target.value='';if(upload)onUpload(upload,record.id)}}/>{editing&&<HistoryForm endpoint={root+itemId+'/assignments/'+record.id+'/'} record={record} onSaved={onSaved}/>}</>}
 </div></details>
}

function Recipients({onSelect,version,writable,onChanged}:{onSelect:(id:string)=>void;version:number;writable:boolean;onChanged:()=>void}){
 const [search,setSearch]=React.useState(''),[status,setStatus]=React.useState('all'),[offset,setOffset]=React.useState(0);
 const [page,setPage]=React.useState<{results:Recipient[];count:number}|null>(null);
 const [error,setError]=React.useState(''),[selected,setSelected]=React.useState<number|null>(null),[reload,setReload]=React.useState(0);
 React.useEffect(()=>{
  const c=new AbortController();
  setPage(null);setError('');
  const timer=setTimeout(()=>void request<{results:Recipient[];count:number}>(root+'recipients/?'+new URLSearchParams({search,status,offset:String(offset)}),'GET',undefined,c.signal)
   .then(setPage).catch(e=>{if(!c.signal.aborted)setError(message(e))}),200);
  return()=>{clearTimeout(timer);c.abort()};
 },[search,status,offset,version,reload]);
 return <section className="eq-panel workspace-surface"><div className="eq-toolbar"><label className="eq-search">جست‌وجوی تحویل‌گیرنده<input value={search} onChange={e=>{setOffset(0);setSearch(e.target.value)}} placeholder="نام، شماره تماس یا شماره سیم‌کارت"/></label><label>وضعیت تحویل<select value={status} onChange={e=>{setOffset(0);setStatus(e.target.value)}}><option value="all">همه تحویل‌گیرندگان</option><option value="assigned">دارای سیم‌کارت فعلی</option><option value="former">فقط تحویل‌های گذشته</option></select></label></div>
 {error?<p className="eq-error" role="alert">{error}<button onClick={()=>setReload(v=>v+1)}>تلاش دوباره</button></p>:!page?<p className="eq-empty" role="status">در حال دریافت تحویل‌گیرندگان…</p>:!page.results.length?<p className="eq-empty">تحویل‌گیرنده‌ای یافت نشد.</p>:<><ul className="eq-recipient-list">{page.results.map(person=><li key={person.id}><button type="button" onClick={()=>setSelected(person.id)}><span><b>{person.name}</b><small><Phone value={person.phone}/>{!person.active&&' · پایان همکاری'}</small></span><span className="eq-badge">{person.has_current?'تحویل فعلی':'فقط سابقه تحویل'} ←</span></button></li>)}</ul><footer className="eq-pagination"><span>{fa.format(page.count)} نفر</span><div><button disabled={!offset} onClick={()=>setOffset(offset-40)}>صفحه قبل</button><button disabled={offset+40>=page.count} onClick={()=>setOffset(offset+40)}>صفحه بعد</button></div></footer></>}
 {selected!==null&&<RecipientDetails id={selected} version={version} onClose={()=>setSelected(null)} onSelect={onSelect} writable={writable} onChanged={onChanged}/>}</section>
}

function RecipientDetails({id,version,onClose,onSelect,writable,onChanged}:{id:number;version:number;onClose:()=>void;onSelect:(id:string)=>void;writable:boolean;onChanged:()=>void}){
 const [data,setData]=React.useState<{person:Person;assignments:RecipientAssignment[]}|null>(null),[error,setError]=React.useState(''),[preview,setPreview]=React.useState<Doc|null>(null);
 const [busy,setBusy]=React.useState(false),[uploadError,setUploadError]=React.useState('');
 const upload=async(itemId:string,file:File,assignmentId:string)=>{
  setBusy(true);setUploadError('');
  const form=new FormData();form.append('file',file);
  try{await request<Item>(root+itemId+'/assignments/'+assignmentId+'/documents/','POST',form);onChanged()}
  catch(e){setUploadError(message(e))}finally{setBusy(false)}
 };
 React.useEffect(()=>{
  const c=new AbortController();setError('');
  void request<NonNullable<typeof data>>(root+'recipients/'+id+'/','GET',undefined,c.signal).then(setData)
   .catch(e=>{if(!c.signal.aborted)setError(message(e))});
  return()=>c.abort();
 },[id,version]);
 return <Modal title={data?.person.name||'پرونده تحویل‌گیرنده'} onClose={onClose} busy={busy}>
 {uploadError&&<p className="eq-error" role="alert">{uploadError}</p>}
 {error?<p className="eq-error" role="alert">{error}</p>:!data?<p role="status">در حال دریافت پرونده…</p>:<>
 <div className="eq-item-hero"><div><span>پرونده تحویل سیم‌کارت</span><h3><Phone value={data.person.phone}/></h3></div><span className="eq-badge">{data.person.active?'پرسنل فعال':'پایان همکاری'}</span></div>
 {data.assignments.map(({assignment,item_id,identifier,provider})=><section className="eq-card eq-history" key={assignment.id}>
 <div className="eq-card-title"><h3><Phone value={identifier}/> {provider&&<>· {provider}</>}</h3><button type="button" onClick={()=>onSelect(item_id)}>جزئیات سیم‌کارت ←</button></div>
 <AssignmentDetails record={assignment} itemId={item_id} editable={writable} busy={busy} onSaved={onChanged} onPreview={setPreview} onUpload={(file,id)=>void upload(item_id,file,id)}/>
 </section>)}</>}
 {preview&&<DocumentPreview doc={preview} onClose={()=>setPreview(null)}/>}</Modal>
}

function OwnerField({value=""}:{value?:string}){return <label>مالک ثبتی سیم‌کارت<input name="registered_owner" defaultValue={value} maxLength={200} placeholder="نام کامل شخص یا نام شرکت"/><small>نام دارنده قانونی خط؛ مستقل از شخص تحویل‌گیرنده.</small></label>}
