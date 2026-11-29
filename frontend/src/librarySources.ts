export type SourceAsset={name:string;source?:'local'|'download';source_folder?:string|null;source_folder_name?:string|null;source_path?:string|null;source_host?:string|null};
export function sourceLabel(file:SourceAsset):string {
    if(file.source_host==='iranhls.com')return `ایرانHLS · ${file.source_folder||'دوره آموزشی'}`;
    return file.source==='download'?(file.source_folder?`از پوشه «${file.source_folder_name||file.source_folder}» در سرور دانلود`:'از سرور دانلود؛ پوشه نامشخص'):file.source_folder?`از پوشه «${file.source_folder}» در کتابخانه`:'بارگذاری مستقیم در کتابخانه';
}
export function sourceCategory(file:SourceAsset):{key:string;title:string;path:string;host:string} {
    if(file.source!=='download')return {key:file.source_folder?'local:'+file.source_folder:'local',title:file.source_folder||'بارگذاری مستقیم',path:file.source_folder||'',host:''};
    const path=file.source_folder||'';const host=file.source_host||'';
    return {key:JSON.stringify(['download',host,path]),title:host==='iranhls.com'?`ایرانHLS · ${path}`:path?`سرور دانلود · ${file.source_folder_name||path}`:'سرور دانلود · پوشه نامشخص',path,host};
}
export function groupSources<T extends SourceAsset>(files:T[]) {
    const groups=new Map<string,ReturnType<typeof sourceCategory>&{files:T[]}>();
    for(const file of files){const category=sourceCategory(file);if(!groups.has(category.key))groups.set(category.key,{...category,files:[]});groups.get(category.key)!.files.push(file)}
    const compare=new Intl.Collator('fa',{numeric:true,sensitivity:'base'}).compare;
    return [...groups.values()].sort((a,b)=>a.key==='local'?-1:b.key==='local'?1:compare(a.host,b.host)||compare(a.path,b.path)).map(group=>({...group,files:[...group.files].sort((a,b)=>compare(a.name,b.name))}));
}
export function matchesSource(file:SourceAsset,query:string):boolean {
    const search=query.trim().toLocaleLowerCase();
    return [file.name,file.source_folder||'',file.source_host||'',sourceLabel(file)].some(value=>value.toLocaleLowerCase().includes(search));
}
