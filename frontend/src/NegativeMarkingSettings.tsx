import React from 'react';
import type{ScriptPolicy}from'./scriptPolicy';
const fa=new Intl.NumberFormat('fa-IR',{maximumFractionDigits:2});
export function NegativeMarkingSettings({policy}:{policy?:ScriptPolicy}){
 const [enabled,setEnabled]=React.useState(policy?.negative_marking??true),[errors,setErrors]=React.useState(policy?.negative_errors??3),[deduction,setDeduction]=React.useState(policy?.negative_deduction??1);
 const example=Math.max(0,(6*errors-3*(enabled?deduction:0))/(10*errors)*100);
 return <section className="nm-settings" aria-label="نمره منفی آزمون‌ها"><header><div><h4>نمره منفی آزمون‌ها</h4><p>روش محاسبه نمره را برای آزمون‌های این اسکریپت تنظیم کنید.</p></div><label className="nm-toggle"><input type="checkbox" name="negative_marking" checked={enabled} onChange={e=>{setEnabled(e.target.checked);if(!e.target.checked){if(errors<1||errors>100)setErrors(3);if(deduction<1||deduction>100)setDeduction(1)}}}/><span>{enabled?'فعال':'بدون نمره منفی'}</span></label></header>
 <input type="hidden" name="negative_errors" value={errors}/><input type="hidden" name="negative_deduction" value={deduction}/>
 <div className="nm-ratio"><label>تعداد پاسخ اشتباه<input aria-label="تعداد پاسخ اشتباه برای کسر امتیاز" type="number" min="1" max="100" step="1" required disabled={!enabled} value={errors} onChange={e=>setErrors(Number(e.target.value))}/><small>به‌ازای این تعداد اشتباه</small></label><span aria-hidden="true">←</span><label>امتیاز پاسخ صحیح کسرشده<input aria-label="تعداد امتیاز صحیح کسرشده" type="number" min="1" max="100" step="1" required disabled={!enabled} value={deduction} onChange={e=>setDeduction(Number(e.target.value))}/><small>این مقدار از امتیاز صحیح کسر می‌شود</small></label></div>
 <div className="nm-preview" role="status"><strong>{enabled?`هر ${fa.format(errors)} اشتباه ← کسر امتیاز ${fa.format(deduction)} پاسخ صحیح`:'پاسخ اشتباه جریمه ندارد'}</strong><p>مثال ۱۰ پرسش: ۶ صحیح، ۳ اشتباه و ۱ بی‌پاسخ = {errors>0?fa.format(example):'—'}٪</p><small>کسر امتیاز به‌صورت نسبتی محاسبه می‌شود. پرسش بی‌پاسخ جریمه ندارد و نمره از صفر کمتر نمی‌شود.</small></div><p className="sx-caption">این قانون در شروع هر آزمون ذخیره می‌شود؛ تغییر تنظیمات، نمره تلاش‌های قبلی یا قانون آزمون فعال را تغییر نمی‌دهد. تنظیمات فردی بر پیش‌فرض اسکریپت اولویت دارند.</p>
 </section>;
}
