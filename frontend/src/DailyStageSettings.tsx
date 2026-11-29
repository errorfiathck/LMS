import React from 'react';
import type {Script} from './Scripts';
import {defaultScriptPolicy} from './scriptPolicy';
const fa=new Intl.NumberFormat('fa-IR');
export function DailyStageSettings({script,disabled=false}:{script:Script;disabled?:boolean}){
 const policy={...defaultScriptPolicy,...script.learning_policy};
 const [enabled,E]=React.useState(policy.daily_target_enabled),[stage,S]=React.useState(policy.daily_target_stage),[fine,F]=React.useState(policy.daily_target_fine);
 const roots=script.resources;
 return <fieldset className="daily-target" disabled={disabled}><legend>هدف ثابت پایان روز</legend>
 <div className="daily-target-banner"><span aria-hidden="true">☀</span><div><h3>یک مقصد روشن برای پایان روز</h3><p>تا ساعت ۲۴:۰۰ به وقت تهران، تمام مراحل تا مقصد انتخابی باید تکمیل شوند.</p></div><b>{enabled?'فعال':'غیرفعال'}</b></div>
 <label className="sx-check"><input type="checkbox" name="daily_target_enabled" checked={enabled} onChange={e=>E(e.target.checked)}/><span><strong>فعال‌سازی بررسی روزانه</strong><small>تا رسیدن به هدف، هر روز ناموفق حداکثر یک جریمه دارد.</small></span></label>
 <label><input type="checkbox" name="daily_target_incremental" defaultChecked={Boolean(policy.daily_target_incremental)}/> الزام تعداد مراحل جدید در هر روز (خاموش: شماره مرحله ثابت)</label><div className="daily-target-grid"><label>تعداد مراحل روزانه / شماره مرحله ثابت<input name="daily_target_stage" type="number" min={1} max={10000} required value={stage} onChange={e=>S(Number(e.target.value))}/><small>{roots[stage-1]?.title||'مرحله مقصد در مسیر فعلی وجود ندارد؛ جریمه تا رفع این وضعیت ثبت نمی‌شود.'}</small></label><label>جریمه هر روز ناموفق (تومان)<input name="daily_target_fine" type="number" min={0} max={1000000000} required value={fine} onChange={e=>F(Number(e.target.value))}/><small>مبلغ صفر: فقط ثبت گزارش، بدون جریمه.</small></label></div>
 <div className="daily-target-summary" role="status"><strong>{enabled?`هدف: تکمیل تا مرحله ${fa.format(stage)} · جریمه روزانه ${fa.format(fine)} تومان`:'قانون روزانه غیرفعال است.'}</strong><p>هدف ثابت است؛ با رسیدن به آن، جریمه‌های روزهای بعد متوقف می‌شوند. تغییر تنظیمات از نخستین روز کامل بعد از ذخیره اعمال می‌شود؛ جریمه گذشته ساخته نمی‌شود.</p></div>
 <label className="sx-check"><input name="daily_target_skip_holidays" type="checkbox" defaultChecked={policy.daily_target_skip_holidays}/><span>معافیت جمعه‌ها و تعطیلات سازمان</span></label>
 <label className="sx-check"><input name="daily_target_skip_leave" type="checkbox" defaultChecked={policy.daily_target_skip_leave}/><span>معافیت روز دارای مرخصی تأییدشده (حتی مرخصی ساعتی)</span></label>
 <p className="sx-caption">مراحل اصلی شمرده می‌شوند؛ منابع داخل یک مرحله جداگانه شمرده نمی‌شوند. عبور مجاز از درس، تکمیل محسوب می‌شود. مرحله خارج از دسترسی عضو جریمه ندارد. تنظیمات فردی از پرونده همان عضو، بر این تنظیمات اولویت دارند. نتیجه هر روز در تاریخچه فعالیت عضو ثبت می‌شود.</p>
 </fieldset>;
}
