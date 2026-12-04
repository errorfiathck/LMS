import React from 'react';
export function normalLinkClick(e:React.MouseEvent){return e.button===0&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey}
export function attendanceLink(view:string,area?:string){return '#admin/attendance?view='+view+(area?'&area='+area:'')}
export function attendanceView(){const value=new URLSearchParams(location.hash.split('?')[1]||'').get('view');return ['overview','roster','logs','settings','leave'].includes(value||'')?value as 'overview'|'roster'|'logs'|'settings'|'leave':'overview'}
