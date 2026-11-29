export type TextPart={text:string;url?:string};
export function safeEducationalUrl(value:string):string|null{try{const u=new URL(value);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:null}catch{return null}}
export function educationalLinks(text:string):TextPart[]{
 const result:TextPart[]=[];const regex=/\[([^\]\n]+)\]\((https?:\/\/[^\s<>]+?)\)|https?:\/\/[^\s<>]+/gi;let end=0;
 for(const match of text.matchAll(regex)){const start=match.index!;if(start>end)result.push({text:text.slice(end,start)});let raw=match[2]||match[0];let suffix='';if(!match[2]){while(/[.,،؛!?؟]$/.test(raw)||raw.endsWith(')')&&(raw.match(/\(/g)||[]).length<(raw.match(/\)/g)||[]).length){suffix=raw.slice(-1)+suffix;raw=raw.slice(0,-1)}}const url=safeEducationalUrl(raw);result.push(url?{text:match[1]||raw,url}:{text:match[0].slice(0,match[0].length-suffix.length)});if(suffix)result.push({text:suffix});end=start+match[0].length}
 if(end<text.length)result.push({text:text.slice(end)});return result;
}
