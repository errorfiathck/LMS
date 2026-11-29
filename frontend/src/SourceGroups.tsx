import React from 'react';
import {groupSources,sourceLabel,sourceCategory,type SourceAsset} from './librarySources';
const fa=new Intl.NumberFormat('fa-IR');
export function SourceOrigin({file}:{file:SourceAsset}) {
    return <span className="sm-source-origin"><span>{sourceLabel(file)}</span>{file.source==='download'&&file.source_folder&&<bdi className="sm-source-path" title={file.source_host||undefined}>{file.source_folder}</bdi>}</span>;
}
export function SourceGroups<T extends SourceAsset>({files,render,onSelectGroup}:{files:T[];onSelectGroup?:(files:T[])=>void;render:(file:T)=>React.ReactNode}) {
    return <div className="sm-source-groups">{groupSources(files).map(group=><details className="sm-source-group" key={group.key} open><summary><span aria-hidden="true">{group.key==='local'?'▤':'▱'}</span><span><b>{group.title}</b>{group.path&&<bdi>{group.path}</bdi>}{group.host&&<small>{group.host}</small>}</span><em>{fa.format(group.files.length)} فایل</em></summary>{onSelectGroup&&<button type="button" className="sm-button" onClick={()=>onSelectGroup(group.files)}>انتخاب همه فایل‌های این پوشه</button>}<ul>{group.files.map((file,index)=><li key={'id' in file?String(file.id):index}>{render(file)}</li>)}</ul></details>)}</div>;
}
export function SourceFilter<T extends SourceAsset>({files,value,onChange}:{files:T[];value:string;onChange:(value:string)=>void}) {
    React.useEffect(()=>{if(value&&!files.some(file=>sourceCategory(file).key===value))onChange('')},[files,value,onChange]);
    return <select aria-label="فیلتر پوشه و مبدأ منبع" value={value} onChange={e=>onChange(e.target.value)}><option value="">همه پوشه‌ها و مبدأها</option>{groupSources(files).map(group=><option key={group.key} value={group.key}>{group.path?`${group.path}${group.host?' · '+group.host:''}`:group.title} ({fa.format(group.files.length)})</option>)}</select>;
}
