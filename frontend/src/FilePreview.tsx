import React from 'react';
import {IranHlsMedia} from './IranHlsMedia';
import './file-preview.css';
export type PreviewKind='video'|'audio'|'image'|'pdf'|'text'|'other'|'iranhls';
export function FilePreview({name,url,kind='other',downloadUrl}:{name:string;url:string;kind?:PreviewKind|null;downloadUrl?:string}){
    const [open,setOpen]=React.useState(false);
    return <details className="fp-preview" open={open} onToggle={e=>setOpen(e.currentTarget.open)}><summary>پیش‌نمایش فایل <bdi>{name}</bdi></summary>{open&&<PreviewBody name={name} url={url} kind={kind||'other'} downloadUrl={downloadUrl||url}/>}</details>;
}
function PreviewBody({name,url,kind,downloadUrl}:{name:string;url:string;kind:PreviewKind;downloadUrl:string}){
    const [error,setError]=React.useState(false);
    return <div className="fp-body">{kind==='other'?<p className="fp-fallback">پیش‌نمایش این فرمت در مرورگر در دسترس نیست. فایل را دریافت کنید و با برنامه مناسب باز کنید.</p>:<>{error&&<p role="alert" className="fp-error">پیش‌نمایش این فایل در مرورگر باز نشد. اتصال را بررسی کنید یا فایل را دریافت و در برنامه مناسب باز کنید.</p>}{kind==='iranhls'&&<IranHlsMedia src={url} title={name}/>} {kind==='video'&&<video aria-label={`پیش‌نمایش ${name}`} src={url} controls playsInline preload="metadata" onError={()=>setError(true)}/>} {kind==='audio'&&<audio aria-label={`پیش‌نمایش ${name}`} src={url} controls preload="metadata" onError={()=>setError(true)}/>} {kind==='image'&&<img src={url} alt={`پیش‌نمایش ${name}`} onError={()=>setError(true)}/>} {(kind==='pdf'||kind==='text')&&<iframe title={`پیش‌نمایش ${name}`} src={url} loading="lazy" onError={()=>setError(true)}/>}</>}
        <div className="fp-footer"><a href={downloadUrl} target="_blank" rel="noreferrer">بازکردن / دریافت فایل ↗</a>{kind!=='other'&&<small>اگر پیش‌نمایش نمایش داده نشد، فایل را مستقیماً باز کنید. پخش بعضی قالب‌ها به پشتیبانی مرورگر نیاز دارد.</small>}</div>
    </div>;
}
