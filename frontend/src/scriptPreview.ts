/** Isolated preview state and grading; no persistence or activity calls. */
export function gradePreviewQuiz(questions:{answer_index?:number;pass_percent?:number}[],answers:(number|null)[],policy?:{negative_marking?:boolean;negative_errors?:number;negative_deduction?:number}) {
    if(!questions.length||questions.some(q=>!Number.isInteger(q.answer_index)))throw new Error('پاسخ صحیح آزمون برای پیش‌نمایش موجود نیست.');
    const correct=questions.reduce((n,q,i)=>n+(answers[i]===q.answer_index?1:0),0);
    const wrong=questions.reduce((n,q,i)=>n+(answers[i]!==null&&answers[i]!==undefined&&answers[i]!==q.answer_index?1:0),0);
    const configured=questions[0]?.pass_percent;const mark=Number.isInteger(configured)&&configured!>=1&&configured!<=100?configured!:75;
    const errors=policy?.negative_errors??3;const deduction=policy?.negative_marking===false?0:policy?.negative_deduction??1;
    const units=Math.max(0,errors*correct-deduction*wrong);const total=errors*questions.length;
    return {score:Math.round(10000*units/total)/100,passed:units*100>=mark*total,correct,wrong,unanswered:questions.length-correct-wrong};
}
export function resetPreviewTree<T extends {children?:T[];state:string;quiz_answers:(number|null)[];quiz_score:number|null;failed_attempts:number;engaged_seconds:number;page_seconds:number;position_seconds:number;completed_at:string|null}>(resource:T):T {
    return {...resource,state:'available',quiz_answers:[],quiz_score:null,failed_attempts:0,engaged_seconds:0,page_seconds:0,position_seconds:0,completed_at:null,...(resource.children?{children:resource.children.map(r=>resetPreviewTree(r))}:{})};
}

/** Next preview stage/child, or explicit end; never wrap back to the start. */
export function previewNextIndex(index:number,total:number):number|null {
    return Number.isInteger(index)&&Number.isInteger(total)&&index>=0&&index+1<total?index+1:null;
}
