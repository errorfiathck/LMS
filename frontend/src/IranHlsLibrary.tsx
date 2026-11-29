import React from 'react';
import {IranHlsMedia} from './IranHlsMedia';
import './iran-hls-library.css';

type Request=<T>(url:string,method?:string,data?:unknown)=>Promise<T>;
type Folder={id:string;name:string;parent:string|null};
type Video={id:string;name:string;duration_seconds:number;ready:boolean;in_library:boolean};
const fa=new Intl.NumberFormat('fa-IR');
const root='/api/admin/iranhls/';
export function IranHlsLibrary({request,onImported}:{request:Request;onImported:()=>Promise<void>}) {
    const [connected,setConnected]=React.useState<boolean|null>(null);
    const [canConnect,setCanConnect]=React.useState(false);
    const [challenge,setChallenge]=React.useState<{challenge:string;image:string}|null>(null);
    const [folders,setFolders]=React.useState<Folder[]>([]);
    const [videos,setVideos]=React.useState<Video[]>([]);
    const [nodes,setNodes]=React.useState<Record<string,{folders:Folder[];videos:Video[]}>>({});
    const [expanded,setExpanded]=React.useState<Set<string>>(new Set());
    const [nodeLoading,setNodeLoading]=React.useState<Set<string>>(new Set());
    const [nodeErrors,setNodeErrors]=React.useState<Record<string,string>>({});
    const pending=React.useRef(new Set<string>());
    const [query,setQuery]=React.useState('');
    const [busy,setBusy]=React.useState(false);
    const [error,setError]=React.useState('');
    const [notice,setNotice]=React.useState('');
    const [preview,setPreview]=React.useState<{url:string;name:string}|null>(null);
    const lock=React.useRef(false);
    const epoch=React.useRef(0);
    async function load() {
        const generation=++epoch.current;
        setBusy(true);setError('');setPreview(null);
        try{
            const data=await request<{folders:Folder[];videos:Video[]}>(root+'browse/?folder='+'');
            if(generation!==epoch.current)return;
            setFolders(data.folders);setVideos(data.videos);setNodeLoading(new Set());pending.current.clear();setNodes({});setExpanded(new Set());setNodeErrors({});setQuery('');
        }catch(error){if(generation===epoch.current)setError(error instanceof Error?error.message:'دریافت پوشه‌ها انجام نشد.')}
        finally{if(generation===epoch.current)setBusy(false)}
    }
    React.useEffect(()=>{
        let alive=true;
        void request<{connected:boolean;can_connect:boolean}>(root+'connection/').then(data=>{
            if(!alive)return;setConnected(data.connected);setCanConnect(data.can_connect);
            if(data.connected)void load();
        }).catch(error=>{if(alive)setError(error.message)});
        return()=>{alive=false;epoch.current++};
    },[]);
    async function getChallenge(){
        if(lock.current)return;lock.current=true;setBusy(true);setError('');
        try{setChallenge(await request(root+'connection/','POST',{action:'challenge'}))}
        catch(error){setError(error instanceof Error?error.message:'دریافت تصویر امنیتی انجام نشد.')}
        finally{setBusy(false);lock.current=false}
    }
    async function connect(event:React.FormEvent<HTMLFormElement>){
        event.preventDefault();if(lock.current||!challenge)return;
        const form=event.currentTarget;const fields=new FormData(form);
        lock.current=true;setBusy(true);setError('');
        try{
            await request(root+'connection/','POST',{...Object.fromEntries(fields),challenge:challenge.challenge});
            form.reset();setChallenge(null);setConnected(true);await load();
        }catch(error){setError(error instanceof Error?error.message:'اتصال انجام نشد. تصویر تازه دریافت کنید.')}
        finally{setBusy(false);lock.current=false}
    }
    async function add(video:Video){
        if(lock.current)return;lock.current=true;setBusy(true);setError('');
        try{
            const result=await request<{url:string}>(root+'import/','POST',{id:video.id});
            const mark=(rows:Video[])=>rows.map(row=>row.id===video.id?{...row,in_library:true}:row);
            setVideos(mark);
            setNodes(old=>Object.fromEntries(Object.entries(old).map(([key,node])=>[key,{...node,videos:mark(node.videos)}])));
            setNotice(`«${video.name}» به کتابخانه اضافه شد و در مراحل اسکریپت قابل انتخاب است.`);
            setPreview({url:result.url,name:video.name});await onImported();
        }catch(error){setError(error instanceof Error?error.message:'افزودن ویدیو انجام نشد.')}
        finally{setBusy(false);lock.current=false}
    }
    async function toggle(folder:Folder,retry=false) {
        if(pending.current.has(folder.id))return;
        if(expanded.has(folder.id)&&!retry){setExpanded(old=>{const next=new Set(old);next.delete(folder.id);return next});return}
        setExpanded(old=>new Set(old).add(folder.id));
        if(nodes[folder.id]&&!retry)return;
        const generation=epoch.current;
        pending.current.add(folder.id);
        setNodeLoading(old=>new Set(old).add(folder.id));
        setNodeErrors(old=>({...old,[folder.id]:''}));
        try{
            const data=await request<{folders:Folder[];videos:Video[]}>(root+'browse/?folder='+folder.id);
            if(generation===epoch.current)setNodes(old=>({...old,[folder.id]:data}));
        }catch(error){if(generation===epoch.current)setNodeErrors(old=>({...old,[folder.id]:error instanceof Error?error.message:'دریافت پوشه انجام نشد.'}))}
        finally{pending.current.delete(folder.id);setNodeLoading(old=>{const next=new Set(old);next.delete(folder.id);return next})}
    }
    const search=query.trim().normalize('NFKC').toLocaleLowerCase().replace(/ي/g,'ی').replace(/ك/g,'ک');
    const matches=(name:string)=>name.normalize('NFKC').toLocaleLowerCase().replace(/ي/g,'ی').replace(/ك/g,'ک').includes(search);
    function renderVideo(video:Video) {
        if(search&&!matches(video.name))return null;
        return <li className="ih-video" key={video.id}><span className="ih-video-icon" aria-hidden="true">▷</span>
            <div className="ih-video-info"><strong dir="auto">{video.name}</strong><small>{fa.format(Math.floor(video.duration_seconds/60))} دقیقه <i>·</i> {video.ready?'آماده پخش':'در حال آماده‌سازی'}</small></div>
            <button type="button" className="sm-button ih-add" disabled={busy||!canConnect||video.in_library||!video.ready} onClick={()=>void add(video)}>{video.in_library?'✓ در کتابخانه':'＋ افزودن'}</button>
        </li>;
    }
    function renderFolder(folder:Folder,ancestors:string[]=[]) {
        if(ancestors.includes(folder.id))return null;
        const node=nodes[folder.id];
        const isOpen=expanded.has(folder.id);
        const descendantsMatch=(row:Folder,seen=new Set<string>()):boolean=>{
            if(seen.has(row.id))return false;
            seen.add(row.id);
            return matches(row.name)||!!nodes[row.id]?.videos.some(video=>matches(video.name))||!!nodes[row.id]?.folders.some(child=>descendantsMatch(child,seen));
        };
        if(search&&node&&!descendantsMatch(folder))return null;
        return <li className="ih-branch" key={folder.id}>
            <button type="button" className="ih-folder" aria-expanded={isOpen} aria-controls={'ih-folder-'+folder.id} onClick={()=>void toggle(folder)} disabled={busy||nodeLoading.has(folder.id)}>
                <span className="ih-chevron" aria-hidden="true">{isOpen?'⌄':'‹'}</span><span className="ih-folder-icon" aria-hidden="true">▱</span>
                <span className="ih-folder-name" dir="auto">{folder.name}</span>
                <span className="ih-folder-count">{nodeLoading.has(folder.id)?'در حال دریافت…':node?fa.format(node.folders.length)+' پوشه · '+fa.format(node.videos.length)+' ویدیو':'بازکردن پوشه'}</span>
            </button>
            {isOpen&&<div id={'ih-folder-'+folder.id} className="ih-children">
                {nodeLoading.has(folder.id)&&<p className="ih-empty" role="status">در حال دریافت محتوای پوشه…</p>}
                {nodeErrors[folder.id]&&<p className="ih-empty" role="alert">{nodeErrors[folder.id]} <button type="button" className="sm-button" onClick={()=>void toggle(folder,true)}>تلاش دوباره</button></p>}
                {node&&<ul>{node.folders.map(child=>renderFolder(child,[...ancestors,folder.id]))}{node.videos.map(renderVideo)}</ul>}
                {node&&!node.folders.length&&!node.videos.length&&<p className="ih-empty">این پوشه هنوز محتوایی ندارد.</p>}
            </div>}
        </li>;
    }
    return <section className="ih-library" dir="rtl" aria-label="کتابخانه ایرانHLS">
        <header className="ih-heading"><div><span className="dl-kicker">IranHLS</span><h3>دوره‌ها و ویدیوهای ایرانHLS</h3><p>پوشه‌ها را باز کنید و ویدیوهای مورد نیاز را به کتابخانه اسکریپت‌ها اضافه کنید.</p></div>
            <div className="ih-heading-actions">{connected&&<button type="button" className="sm-button" disabled={busy} onClick={()=>void load()}>به‌روزرسانی</button>}{canConnect&&<button type="button" className="sm-button" disabled={busy} onClick={()=>void getChallenge()}>{connected?'اتصال دوباره حساب':'اتصال حساب ایرانHLS'}</button>}</div></header>
        {error&&<p role="alert" className="notice">{error}</p>}{notice&&<p role="status" className="success-notice">{notice}</p>}
        {challenge&&<form className="sx-form" onSubmit={event=>void connect(event)}><fieldset disabled={busy} className="sm-resource-fields">
            <label>شماره همراه ایرانHLS<input name="username" autoComplete="username" required inputMode="tel" dir="ltr" maxLength={11}/></label>
            <label>رمز ایرانHLS<input name="password" type="password" autoComplete="off" required maxLength={200}/></label>
            <img src={challenge.image} alt="تصویر امنیتی ورود ایرانHLS" style={{maxWidth:250}}/>
            <label>متن تصویر<input name="captcha" required autoComplete="off" dir="ltr" maxLength={30}/></label>
            <div><button type="submit" className="sm-button accent">ورود و اتصال</button><button type="button" className="sm-button" onClick={()=>void getChallenge()}>تصویر تازه</button><button type="button" className="sm-button" onClick={()=>setChallenge(null)}>بستن</button></div>
        </fieldset></form>}
        {connected===null&&!error&&<p role="status">در حال بررسی اتصال ایرانHLS…</p>}{connected===false&&!challenge&&<p>برای نمایش پوشه‌ها، حساب ایرانHLS را متصل کنید.</p>}{busy&&<p role="status">در حال دریافت اطلاعات ایرانHLS…</p>}
        {connected&&<div className="ih-browser">
            <div className="ih-toolbar"><label className="ih-search"><span aria-hidden="true">⌕</span><input type="search" value={query} onChange={event=>setQuery(event.target.value)} aria-label="جستجو در پوشه ایرانHLS" placeholder="جستجو در پوشه‌ها و ویدیوهای بازشده…"/></label>
                <button type="button" className="sm-button" disabled={!expanded.size} onClick={()=>setExpanded(new Set())}>بستن همه پوشه‌ها</button>
            </div>
            <div className="ih-tree-heading"><strong>دوره‌های من</strong><span>{fa.format(folders.length)} دوره</span></div>
            {search&&<p className="ih-search-hint">جستجو در محتوای دریافت‌شده انجام می‌شود؛ برای جستجوی محتوا، پوشه را باز کنید.</p>}
            <ul className="ih-tree" aria-label="درخت دوره‌ها و ویدیوهای ایرانHLS">{folders.map(folder=>renderFolder(folder))}{videos.map(renderVideo)}</ul>
            {!busy&&!folders.length&&!videos.length&&<p className="ih-empty">هنوز دوره‌ای برای این حساب ثبت نشده است.</p>}
        </div>}
        {preview&&<details open><summary>پیش‌نمایش {preview.name}</summary><IranHlsMedia src={preview.url} title={preview.name}/></details>}
    </section>;
}
