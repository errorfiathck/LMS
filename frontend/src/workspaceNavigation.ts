export type Destination = {
    id: string;
    label: string;
    group: string;
    icon: string;
    help: string;
    scope?: string;
    keywords?: string;
};

export const staffDestinations = [
    {id:'home',label:'نمای کلی',group:'یادگیری',icon:'⌂',help:'پیشرفت دوره‌ها را ببینید و یکی از دوره‌های اختصاص‌یافته را باز کنید.'},
    {id:'scripts',label:'اسکریپت‌های من',group:'یادگیری',icon:'☷',help:'مسیر رشد خود را باز کنید و مرحله بعدی را از فهرست مراحل انتخاب کنید.',keywords:'آموزش آزمون ویدیو مسیر رشد'},
    {id:'history',label:'تاریخچه یادگیری',group:'یادگیری',icon:'◷',help:'نشست‌های مشاهده و زمان تأییدشده هر نشست را بررسی کنید.'},
    {id:'notifications',label:'اعلان‌ها',group:'ارتباطات',icon:'♧',help:'تغییرات و یادآوری‌های مربوط به حساب خود را ببینید.'},
    {id:'messages',label:'پیام‌های من',group:'ارتباطات',icon:'✉',help:'پیام‌های دریافتی و فایل‌های صوتی همراه آن‌ها را باز کنید.'},
    {id:'profile',label:'ویرایش پروفایل',group:'حساب و مرخصی',icon:'♙',help:'اطلاعات و مدارک خود را تکمیل کنید و تغییرات را ذخیره کنید.',keywords:'تنظیمات گذرواژه تلگرام مشخصات'},
    {id:'leave',label:'درخواست مرخصی',group:'حساب و مرخصی',icon:'◷',help:'درخواست خود را ثبت کنید و نتیجه بررسی را در همین بخش پیگیری کنید.'},
] as const satisfies readonly Destination[];

export const adminDestinations = [
    {id:'overview',label:'نمای کلی',group:'گزارش‌ها',icon:'▦',scope:'reports',help:'برای مشاهده جزئیات، یکی از شاخص‌های سازمان را باز کنید.'},
    {id:'accounts',label:'پرسنل و پرونده‌ها',group:'عملیات پرسنلی',icon:'♙',scope:'accounts',help:'عضو را با نام یا شماره پیدا کنید. برای مشاهده پرونده، ردیف عضو را باز کنید.',keywords:'حساب عضو تیم حقوق'},
    {id:'payroll',label:'حقوق و دستمزد',group:'عملیات پرسنلی',icon:'◇',scope:'payroll',help:'کاربرگ ماهانه حقوق، فروش، جرایم و پاداش پرسنل.',keywords:'حقوق پاداش فروش شبا'},
    {id:'penalties',label:'جرایم',group:'عملیات پرسنلی',icon:'⚑',scope:'personnel',help:'ثبت جریمه با برچسب برای افراد، تیم یا گروه فیلترشده.'},
    {id:'inventory',label:'سیم‌کارت و گوشی',group:'عملیات پرسنلی',icon:'▣',scope:'inventory',help:'موجودی و سابقه تحویل تجهیزات را از فهرست بررسی کنید.',keywords:'اموال تجهیزات'},
    {id:'attendance',label:'حضور و غیاب',group:'عملیات پرسنلی',icon:'◷',scope:'attendance',help:'سوابق حضور را برای تاریخ یا فرد مورد نظر بررسی کنید.'},
    {id:'leave',label:'درخواست‌های مرخصی',group:'عملیات پرسنلی',icon:'✉',scope:'attendance',help:'درخواست را باز کنید و اطلاعات آن را پیش از تصمیم‌گیری بررسی کنید.'},
    {id:'scripts',label:'اسکریپت‌ها و مسیر رشد',group:'آموزش',icon:'☷',scope:'training',help:'برای ویرایش مراحل یا بررسی تخصیص و پیشرفت، اسکریپت را باز کنید.',keywords:'آزمون رتبه بندی منابع تنظیمات'},
    {id:'my-leave',label:'مرخصی من',group:'حساب',icon:'◷',help:'مرخصی خود را ثبت کنید یا نتیجه درخواست‌های قبلی را ببینید.'},
] as const satisfies readonly Destination[];

export type StaffSection = typeof staffDestinations[number]['id'];
export type AdminDestination = typeof adminDestinations[number]['id'];

export function availableDestinations<T extends Destination>(destinations: readonly T[], grants: Record<string, string> = {}) {
    return destinations.filter(item => !item.scope || Boolean(grants[item.scope]));
}

export function adminHash(section: AdminDestination) {
    if (section === 'overview') return '#overview';
    if (section === 'leave') return '#admin-leave';
    return '#admin/' + section;
}

export function adminSectionFromHash(hash: string) {
    hash=hash.split('?')[0];
    if (hash.startsWith('#overview/')) return 'overview';
    return adminDestinations.find(item => adminHash(item.id) === hash)?.id;
}

export function normalizeDiscovery(value: string) {
    return value.normalize('NFKC').toLocaleLowerCase('fa')
        .replace(/ي|ى/g, 'ی').replace(/ك/g, 'ک').replace(/[\u064b-\u065f\u0670]/g, '')
        .replace(/[۰-۹٠-٩]/g, digit => String(digit.charCodeAt(0) & 15))
        .replace(/[\u200c\s]+/g, ' ').trim();
}

export function matchesDiscovery(query: string, ...fields: (string | undefined)[]) {
    const text = normalizeDiscovery(fields.filter(Boolean).join(' '));
    return normalizeDiscovery(query).split(' ').every(word => text.includes(word));
}
