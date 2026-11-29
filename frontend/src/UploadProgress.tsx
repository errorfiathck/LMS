import './upload-progress.css';
export type UploadItem={name:string;size:number;loaded:number;status:'waiting'|'uploading'|'processing'|'done'|'failed'};
const fa=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:1});
function size(bytes:number){return bytes>=1024**3?fa.format(bytes/1024**3)+' گیگابایت':bytes>=1024**2?fa.format(bytes/1024**2)+' مگابایت':fa.format(bytes/1024)+' کیلوبایت'}
const labels={waiting:'در صف',uploading:'در حال ارسال',processing:'در حال ذخیره روی سرور',done:'ذخیره شد',failed:'ارسال ناموفق'};
export function UploadProgress({items}:{items:UploadItem[]}){
    if(!items.length)return null;
    const total=items.reduce((sum,row)=>sum+row.size,0);
    const loaded=items.reduce((sum,row)=>sum+row.loaded,0);
    const complete=items.filter(row=>row.status==='done').length;
    const active=items.find(row=>row.status==='uploading'||row.status==='processing');
    const failed=items.some(row=>row.status==='failed');
    const percent=total?Math.min(100,loaded/total*100):complete===items.length?100:0;
    return <section className="up-panel" aria-label="پیشرفت بارگذاری فایل‌ها">
        <header><div><span className="up-icon" aria-hidden="true">{complete===items.length?'✓':'↑'}</span><div><h3>{complete===items.length?'بارگذاری کامل شد':failed?'بارگذاری نیاز به بررسی دارد':'بارگذاری فایل‌ها'}</h3><p>{fa.format(complete)} از {fa.format(items.length)} فایل ذخیره شده</p></div></div><strong>{fa.format(percent)}<small>٪</small></strong></header>
        <progress max={100} value={percent} aria-label="پیشرفت کل ارسال"/>
        <div className="up-summary"><span>{size(loaded)} از {size(total)}</span><span role="status">{active?labels[active.status]:failed?'فایل ناموفق را دوباره انتخاب کنید.':'همه فایل‌ها روی سرور ذخیره شدند.'}</span></div>
        <ul>{items.map((row,index)=><li key={index} data-status={row.status}>
            <span className="up-file-icon" aria-hidden="true">{row.status==='done'?'✓':row.status==='failed'?'!':'▤'}</span>
            <div><b dir="auto">{row.name}</b><small>{labels[row.status]} · {size(row.loaded)} / {size(row.size)}</small><progress max={row.size||1} value={row.loaded} aria-label={'پیشرفت ارسال '+row.name}/></div>
            <span>{row.status==='done'?'✓':row.status==='processing'?'…':fa.format(row.size?Math.min(100,row.loaded/row.size*100):0)+'٪'}</span>
        </li>)}</ul>
    </section>;
}
