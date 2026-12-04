import {attendanceTableDescriptions} from './attendanceTableDescriptions';
import React from 'react';
import {createPortal} from 'react-dom';
export function AttendanceCardPreview({label,value,kind,children}:{label:string;value:string;kind:string;children:React.ReactNode;onSelect:()=>void}){
 const [full,setFull]=React.useState(false);const id=React.useId();
 return <><button type="button" data-kind={kind} aria-haspopup="dialog" aria-expanded={full} aria-controls={full?id:undefined} onClick={()=>setFull(true)}><span>{label}</span><strong>{value}</strong><small>مشاهده جدول ↗</small></button>{full&&<CardTableDialog dialogId={id} label={label} description={attendanceTableDescriptions[kind]} onClose={()=>setFull(false)}>{children}</CardTableDialog>}</>;
}

function CardTableDialog({dialogId,label,description,onClose,children}:{dialogId:string;label:string;description?:string;onClose:()=>void;children:React.ReactNode}){
 const dialog=React.useRef<HTMLDialogElement>(null);const id=React.useId();React.useEffect(()=>{dialog.current?.showModal()},[]);
 return createPortal(<dialog id={dialogId} ref={dialog} className="ao-period-dialog" dir="rtl" aria-labelledby={id} onCancel={onClose} onClick={e=>{const target=(e.target as HTMLElement).closest("[data-personnel-link]");if(target){onClose();return}if(e.target===e.currentTarget){const r=e.currentTarget.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)onClose()}}}><header><h2 id={id}>{label}</h2><button onClick={onClose} aria-label="بستن جدول">×</button></header>{description&&<p className="ao-table-description">{description}</p>}{children}</dialog>,document.body);
}
