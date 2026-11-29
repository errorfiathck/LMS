/** public_html is the hosting document root, represented by / in public URLs. */
export const DOWNLOAD_ROOT='public_html';
export function downloadRelativePath(input:string):string {
    const path=input.trim().replace(/^\/+/, '');
    return path===DOWNLOAD_ROOT?'':path.startsWith(DOWNLOAD_ROOT+'/')?path.slice(DOWNLOAD_ROOT.length+1):path;
}
export function downloadFolderPath(input:string):string {
    const path=downloadRelativePath(input).replace(/\/+$/, '');
    return path?path+'/':'';
}
export function downloadDisplayPath(path:string):string {
    return DOWNLOAD_ROOT+'/'+path;
}
