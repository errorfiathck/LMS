import React from 'react';
import {DailyStageSettings} from './DailyStageSettings';
import {NegativeMarkingSettings} from './NegativeMarkingSettings';
import type {Script} from './Scripts';
import {defaultScriptPolicy} from './scriptPolicy';
import {ScriptExamTiming} from './ScriptExamTiming';
import {ScriptVisibility} from './ScriptVisibility';
import './scriptSettings.css';
const sections=[
 {id:'general',title:'مشخصات و انتشار',hint:'نام، توضیحات و وضعیت نمایش',icon:'▤'},
 {id:'timing',title:'زمان آزمون‌ها',hint:'زمان کلی و اختصاصی آزمون‌ها',icon:'◷'},
 {id:'rules',title:'پیشروی و آزمون',hint:'عبور از آموزش و ادامه آزمون',icon:'⇢'},
 {id:'daily',title:'هدف روزانه',hint:'مرحله مقصد و کنترل پایان روز',icon:'☀'},
 {id:'penalties',title:'استراحت و جرایم',hint:'سهمیه‌ها، حدنصاب و مبالغ',icon:'◇'},
 {id:'visibility',title:'دسترسی اعضا',hint:'محدوده مراحل قابل مشاهده',icon:'♙'},
] as const;
type Section=typeof sections[number]['id'];
export function ScriptSettings({script,busy,dirty,onDirty,onSubmit}:{script:Script;busy:boolean;dirty:boolean;onDirty:()=>void;onSubmit:(event:React.FormEvent<HTMLFormElement>)=>void}){
 const [section,setSection]=React.useState<Section>('general');
 const active=sections.find(s=>s.id===section)!;
 const submit=(event:React.FormEvent<HTMLFormElement>)=>{
  const invalid=Array.from(event.currentTarget.elements).find((el):el is HTMLInputElement|HTMLSelectElement|HTMLTextAreaElement=>(el instanceof HTMLInputElement||el instanceof HTMLSelectElement||el instanceof HTMLTextAreaElement)&&el.willValidate&&!el.validity.valid);
  if(invalid){event.preventDefault();const target=invalid.closest<HTMLElement>('[data-settings-section]')?.dataset.settingsSection as Section|undefined;if(target)setSection(target);requestAnimationFrame(()=>{invalid.focus();invalid.reportValidity()});return}
  onSubmit(event);
 };
 return <section className="sx-panel sm-settings ssc-root" dir="rtl">
 <header className="ssc-heading"><div><span className="ssc-eyebrow">مرکز تنظیمات مسیر</span><h2>تنظیمات اسکریپت</h2><p>هر بخش را جداگانه بررسی کنید و تغییرات را با یک بار ذخیره اعمال کنید.</p></div><span className="ssc-safety">✓ پیشرفت اعضا محفوظ است</span></header>
 <div className="ssc-layout"><nav className="ssc-navigation" aria-label="بخش‌های تنظیمات اسکریپت">{sections.map(s=><button type="button" key={s.id} aria-current={section===s.id?'page':undefined} disabled={busy} onClick={()=>setSection(s.id)}><span className="ssc-nav-icon" aria-hidden="true">{s.icon}</span><span><strong>{s.title}</strong><small>{s.hint}</small></span><b aria-hidden="true">‹</b></button>)}<p className="ssc-navigation-note">تغییرات هنگام جابه‌جایی بین این بخش‌ها حفظ می‌شوند.</p></nav>
 <div className="ssc-content"><div className="ssc-section-heading"><span aria-hidden="true">{active.icon}</span><div><h3>{active.title}</h3><p>{active.hint}</p></div>{dirty&&<small className="ssc-unsaved">ذخیره نشده</small>}</div>
        <form className="sx-form" key={JSON.stringify([script.id,script.title,script.description,script.is_published,script.learning_policy])} onChange={onDirty} noValidate onSubmit={submit}>
            <fieldset data-settings-section="general" hidden={section!=='general'} disabled={busy}><legend>مشخصات و انتشار</legend>
                <label>نام اسکریپت<input name="title" defaultValue={script.title} maxLength={200} required/></label>
                <label>هدف و توضیحات<textarea name="description" rows={3} defaultValue={script.description}/></label>
                <label className="sx-check"><input name="published" type="checkbox" defaultChecked={script.is_published}/>انتشار برای اعضای تخصیص‌یافته</label>
            </fieldset>
            <div data-settings-section="timing" hidden={section!=='timing'}><ScriptExamTiming script={script} disabled={busy} onChange={onDirty}/></div>
            <fieldset data-settings-section="rules" hidden={section!=='rules'} disabled={busy}><legend>قوانین پیشروی و آزمون</legend>
                <label className="sx-check"><input name="include_new_stages" type="checkbox" defaultChecked={script.learning_policy?.include_new_stages??false}/><span><strong>نمایش مراحل جدید برای اعضای قبلی</strong><small>اعضای قبلی نیز مرحله‌های تازه را دریافت کنند؛ پیشرفت فعلی حفظ می‌شود.</small></span></label>
                <label className="sx-check"><input name="allow_skip" type="checkbox" defaultChecked={(script.learning_policy??defaultScriptPolicy).allow_skip}/><span>اجازه عبور از درس با «این را بلدم»</span></label>
                <label className="sx-check"><input name="allow_defer" type="checkbox" defaultChecked={(script.learning_policy??defaultScriptPolicy).allow_defer}/><span>اجازه ادامه مسیر پس از مردودی و بازگشت به آزمون در فرصتی دیگر</span></label>
                <label className="sx-check"><input name="allow_exam_resume" type="checkbox" defaultChecked={(script.learning_policy??defaultScriptPolicy).allow_exam_resume}/><span><strong>ادامه آزمون پس از قطع ارتباط</strong><br/><small>پس از بیش از پنج دقیقه قطعی یا بسته‌بودن برگه، آزمون متوقف می‌شود. عضو می‌تواند همان تلاش را با پرسش، پاسخ‌ها و زمان باقی‌مانده ذخیره‌شده ادامه دهد.</small></span></label>
                <NegativeMarkingSettings policy={script.learning_policy}/><p className="sx-caption">برای دریافت گواهی، قبولی در همه آزمون‌ها همچنان الزامی است.</p>
            </fieldset>
            <div data-settings-section="daily" hidden={section!=='daily'}><DailyStageSettings script={script} disabled={busy}/></div>
            <fieldset data-settings-section="penalties" hidden={section!=='penalties'} disabled={busy}><legend>استراحت و جریمه‌ها</legend>
                <label>سهمیه استراحت روزانه در ساعات کاری (دقیقه)<input name="break_minutes" type="number" min={0} max={480} required defaultValue={script.learning_policy?.break_minutes??120}/><small>روزِ تهران؛ هشدار پس از مصرف ۷۵٪ سهمیه. زمان توقف، عدم تعامل و خروج ثبت می‌شود.</small></label>
                <label>جریمه از چندمین مردودی در هر آزمون؟<input name="failure_threshold" type="number" min={1} max={100} required defaultValue={(script.learning_policy??defaultScriptPolicy).failure_threshold}/></label>
                <label>مبلغ جریمه هر مردودی مشمول (تومان)<input name="failure_fine" type="number" min={0} max={1000000000} required defaultValue={(script.learning_policy??defaultScriptPolicy).failure_fine}/></label>
                <label>مبلغ جریمه تکرار خروج طولانی از آزمون (تومان)<input name="absence_fine" type="number" min={0} max={1000000000} required defaultValue={(script.learning_policy??defaultScriptPolicy).absence_fine}/></label>
                <p className="sx-caption">مبلغ صفر یعنی بدون جریمه. تغییر مبلغ و حدنصاب جریمه هنگام ثبت نتایج بعدی اعمال می‌شود.</p>
            </fieldset>
            <div className="sm-form-footer ssc-save"><span role="status"><i data-dirty={dirty}/>{dirty?'تغییرات ذخیره نشده':'تنظیمات ذخیره‌شده'}<small>ذخیره، تغییرات همه بخش‌ها را اعمال می‌کند.</small></span><button className="sm-button accent" disabled={busy||!dirty}>{busy?'در حال ذخیره…':'ذخیره تغییرات'}</button></div>
        </form>
<div hidden={section!=='visibility'} className="ssc-visibility"><p className="ssc-access-note">محدوده دسترسی اعضا در همین بخش، با دکمه تأیید اختصاصی ثبت می‌شود.</p><ScriptVisibility key={script.id} script={script}/></div>
</div></div></section>;
}
