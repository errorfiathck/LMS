export type MediaBookmark={position:number;savedAt:number;revision:number};
const prefix='lms-script-media-v1:';
export function mediaBookmarkKey(assignment:string,resource:string){return prefix+assignment+':'+resource}
export function parseMediaBookmark(raw:string|null,revision:number,now=Date.now()):MediaBookmark|null {
    try{const value=JSON.parse(raw||'null');if(!value||value.revision!==revision||!Number.isFinite(value.position)||value.position<0||value.position>10_000_000||!Number.isFinite(value.savedAt)||now-value.savedAt>30*86400000)return null;return value}catch{return null}
}
export function resumeMediaPosition(serverPosition:number,serverSavedAt:string|null|undefined,local:MediaBookmark|null):number {
    const savedAt=serverSavedAt?Date.parse(serverSavedAt):0;
    return local&&local.savedAt>(Number.isFinite(savedAt)?savedAt:0)?local.position:Math.max(0,Number.isFinite(serverPosition)?serverPosition:0);
}
export function clampMediaPosition(position:number,duration:number):number {
    return Number.isFinite(duration)&&duration>0?Math.max(0,Math.min(Number.isFinite(position)?position:0,Math.max(0,duration-.1))):0;
}
export function readMediaBookmark(key:string,revision:number,now=Date.now()):MediaBookmark|null {
    try{return parseMediaBookmark(localStorage.getItem(key),revision,now)}catch{return null}
}
export function writeMediaBookmark(key:string,value:MediaBookmark){
    if(!Number.isFinite(value.position)||value.position<0||!Number.isFinite(value.savedAt))return;
    try{localStorage.setItem(key,JSON.stringify(value))}catch{/* Server checkpoints remain available when browser storage is unavailable. */}
}
