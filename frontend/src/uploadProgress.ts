export type TransferProgress = {loaded:number;total:number;processing:boolean};

export function uploadWithProgress<T>(url:string,data:FormData,onProgress:(progress:TransferProgress)=>void):Promise<T> {
    return new Promise((resolve,reject)=>{
        const xhr=new XMLHttpRequest();
        xhr.open('POST',url);
        xhr.withCredentials=true;
        xhr.setRequestHeader('X-CSRFToken',document.cookie.split('; ').find(value=>value.startsWith('csrftoken='))?.slice(10)||'');
        xhr.upload.onprogress=event=>{
            if(event.lengthComputable)onProgress({loaded:event.loaded,total:event.total,processing:false});
        };
        xhr.upload.onload=()=>onProgress({loaded:1,total:1,processing:true});
        xhr.onerror=()=>reject(new Error('ارتباط هنگام بارگذاری قطع شد. فایل‌های باقی‌مانده را دوباره انتخاب کنید.'));
        xhr.onabort=()=>reject(new Error('بارگذاری متوقف شد.'));
        xhr.onload=()=>{
            let body:any;
            try{body=JSON.parse(xhr.responseText)}catch{reject(new Error('پاسخ سرور معتبر نیست. وضعیت کتابخانه را بررسی کنید.'));return}
            if(xhr.status>=200&&xhr.status<300){resolve(body);return}
            const detail=typeof body?.detail==='string'?body.detail:Object.values(body||{}).flat().filter(value=>typeof value==='string').join(' · ');
            reject(new Error(detail||'ذخیره فایل انجام نشد.'));
        };
        xhr.send(data);
    });
}
