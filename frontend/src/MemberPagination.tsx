import React from 'react';
import './member-pagination.css';
export const memberPageSizes=[12,30,50,100,500];
const key='hamrah-member-page-size';
export function useMemberPageSize(){
 const [size,setSize]=React.useState(()=>{try{const n=Number(localStorage.getItem(key));return memberPageSizes.includes(n)?n:12}catch{return 12}});
 const change=(n:number)=>{if(!memberPageSizes.includes(n))return;setSize(n);try{localStorage.setItem(key,String(n))}catch{}};
 return [size,change] as const;
}
export function MemberPagination({size,onSize,page,onPage,count,disabled=false,label='اعضا'}:{size:number;onSize:(n:number)=>void;page:number;onPage:(n:number)=>void;count:number;disabled?:boolean;label?:string}){
 const pages=Math.max(1,Math.ceil(count/size));const fa=new Intl.NumberFormat('fa-IR');
 return <nav className="member-pagination" aria-label={`صفحه‌بندی ${label}`}><label>تعداد اعضا در هر صفحه<select aria-label={`تعداد اعضا در هر صفحه — ${label}`} value={size} disabled={disabled} onChange={e=>{onPage(1);onSize(Number(e.target.value))}}>{memberPageSizes.map(n=><option key={n} value={n}>{fa.format(n)}</option>)}</select></label><span className="mp-range" role="status">{count?`${fa.format((page-1)*size+1)} تا ${fa.format(Math.min(page*size,count))} از ${fa.format(count)} نفر`:'۰ نفر'}</span><div><button type="button" disabled={disabled||page<=1} onClick={()=>onPage(page-1)}>قبلی</button><span>صفحه {fa.format(page)} از {fa.format(pages)}</span><button type="button" disabled={disabled||page>=pages} onClick={()=>onPage(page+1)}>بعدی</button></div></nav>
}
