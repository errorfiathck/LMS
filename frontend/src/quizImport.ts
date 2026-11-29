export type ImportedQuestion = { question:string; options:string[]; answer_index:number };

export function parseQuizImport(text:string):{questions:ImportedQuestion[];pass_percent:number} {
    const data:unknown=JSON.parse(text);
    const object=data as {questions?:unknown;pass_percent?:unknown}|null;
    const rows=Array.isArray(data)?data:object?.questions;
    const threshold=Array.isArray(data)?data[0]?.pass_percent??75:object?.pass_percent??75;
    if(!Array.isArray(rows)||!rows.length||!Number.isInteger(threshold)||Number(threshold)<1||Number(threshold)>100||rows.some(q=>!q||typeof q.question!=='string'||!q.question.trim()||!Array.isArray(q.options)||q.options.length<2||q.options.some((o:unknown)=>typeof o!=='string'||!o.trim())||!Number.isInteger(q.answer_index)||q.answer_index<0||q.answer_index>=q.options.length)) {
        throw new Error('ساختار فایل معتبر نیست. از نمونه JSON استفاده کنید؛ شماره پاسخ صحیح از صفر شروع می‌شود.');
    }
    return {questions:rows.map(q=>({question:q.question,options:q.options,answer_index:q.answer_index})),pass_percent:Number(threshold)};
}
