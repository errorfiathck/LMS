export const personnelCategories=[
    {id:'team',label:'تیم',description:'تیم فعلی و تاریخچه جابه‌جایی‌ها',icon:'♙',kinds:[]},
    {id:'payroll',label:'حقوق و پرداخت‌ها',description:'حقوق، پرداخت ماهانه، فیش و رسید',icon:'▤',kinds:['salary','payment','payslip','receipt']},
    {id:'documents',label:'قراردادها و ضمانت‌ها',description:'قرارداد استخدام، توافق‌ها و ضمانت‌ها',icon:'▧',kinds:['contract','agreement','promissory','check']},
    {id:'assets',label:'تجهیزات و دسترسی‌ها',description:'میز، صندلی، گوشی، سیم‌کارت و دسترسی‌ها',icon:'◇',kinds:['desk','chair','phone','sim','instagram']},
    {id:'attendance',label:'حضور و مرخصی',description:'ورود و خروج، مرخصی و تأخیر',icon:'◷',kinds:['attendance','leave','tardiness']},
    {id:'penalties',label:'جرایم',description:'جرایم پرسنلی و ثبت‌های خودکار آزمون',icon:'!',kinds:['penalty']},
    {id:'sales',label:'فروش و درآمد',description:'فروش فردی و اطلاعات واردشده از سامانه فروش',icon:'↗',kinds:['sale']},
    {id:'access',label:'دسترسی مدیریت',description:'نقش مدیریتی و محدوده مجوزها',icon:'⚿',kinds:[]},
];
export function personnelScope(kind:string):string {
    return ['salary','payment','payslip','receipt'].includes(kind)?'payroll':['desk','chair','phone','sim','instagram'].includes(kind)?'assets':['attendance','leave','tardiness'].includes(kind)?'attendance':kind==='sale'?'sales':'personnel';
}
export function visiblePersonnelCategories(grants:Record<string,string>,superuser:boolean) {
    return personnelCategories.filter(category=>category.id==='team'?!!grants.accounts:category.id==='access'?superuser:category.kinds.some(kind=>!!grants[personnelScope(kind)]));
}
