import {academyName, academyLogo} from './branding';
import React from 'react';

export const numeric = (value: string) => value.replace(/[۰-۹]/g, c => String(c.charCodeAt(0) - 1776)).replace(/[٠-٩]/g, c => String(c.charCodeAt(0) - 1632)).replace(/[^0-9]/g, '');
type Challenge = { challenge_id: string; expires_at: string; resend_after: number; mode: 'development' | 'sms'; code_length: number | null };
const token = () => document.cookie.split('; ').find(v => v.startsWith('csrftoken='))?.split('=')[1] || '';
export async function post<T>(url: string, body: unknown): Promise<T> {
    const response = await fetch(url, { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token() }, body: JSON.stringify(body) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { const error = new Error(data.detail || Object.values(data).flat().filter(v => typeof v === 'string').join(' ') || 'ورود انجام نشد. دوباره تلاش کنید.') as Error & { restart?: boolean; retry?: number }; error.restart = data.restart_required; error.retry = data.retry_after; throw error }
    return data;
}
export function Login({ onSuccess }: { onSuccess: () => Promise<void> }) {
    const [method,setMethod]=React.useState<'sms'|'password'|'recovery'>('sms');
    const [verified,setVerified]=React.useState(false);
    const [notice,setNotice]=React.useState('');
    const [password,setPassword]=React.useState('');
    const [confirmation,setConfirmation]=React.useState('');
    const [visible,setVisible]=React.useState(false);
    const [phone, setPhone] = React.useState(''); const [code, setCode] = React.useState(''); const [challenge, setChallenge] = React.useState<Challenge | null>(null); const [busy, setBusy] = React.useState(false); const [error, setError] = React.useState(''); const [resendAt, setResendAt] = React.useState(0); const [resendPhone, setResendPhone] = React.useState(''); const [now, setNow] = React.useState(Date.now()); const [expired, setExpired] = React.useState(false); const phoneRef = React.useRef<HTMLInputElement>(null); const codeRef = React.useRef<HTMLInputElement>(null); const [serverConfirmed, setServerConfirmed] = React.useState(false);
    React.useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer) }, []);
    React.useEffect(() => { if (challenge) codeRef.current?.focus(); else phoneRef.current?.focus() }, [challenge]);
    const choose=(next:typeof method)=>{
        setMethod(next);setVerified(false);setChallenge(null);setExpired(false);setServerConfirmed(false);
        setCode('');setPassword('');setConfirmation('');setVisible(false);setNotice('');setError('');
    };
    const recovery=method==='recovery';
    const root=recovery?'/api/auth/password/recovery/':'/api/auth/otp/';
    const csrf=async()=>{if(!(await fetch('/api/auth/csrf/',{credentials:'include'})).ok)throw new Error('دریافت توکن امنیتی انجام نشد.')};
    const left = phone === resendPhone ? Math.max(0, Math.ceil((resendAt - now) / 1000)) : 0; const remaining = challenge ? Math.max(0, Math.ceil((new Date(challenge.expires_at).getTime() - now) / 1000)) : 0;
    const request = async () => { setBusy(true); setError(''); setExpired(false); try { await csrf(); const data = await post<Challenge>(root+'request/', { phone_number: phone }); setChallenge(data); setCode(''); setServerConfirmed(false); setNow(Date.now()); setResendPhone(phone); setResendAt(Date.now() + data.resend_after * 1000) } catch (e) { const err = e as Error & { retry?: number; restart?:boolean }; if(err.restart){setChallenge(null);setCode('');setServerConfirmed(false)} setError(e instanceof TypeError ? 'ارتباط با سرور برقرار نشد. اتصال را بررسی کنید.' : err.message); if (err.retry) { setResendPhone(phone); setResendAt(Date.now() + err.retry * 1000) } } finally { setBusy(false) } };
    const verify = async () => { if (!challenge) return; setBusy(true); setError(''); try { if (!serverConfirmed) { const data=await post<{expires_at?:string}>(root+'verify/', { challenge_id: challenge.challenge_id, code });
        if(recovery){setChallenge({...challenge,expires_at:data.expires_at??challenge.expires_at});setVerified(true);setCode('');return}
        setServerConfirmed(true) } await onSuccess() } catch (e) { const err = e as Error & { restart?: boolean }; setError(e instanceof TypeError ? 'ارتباط با سرور برقرار نشد. دوباره تلاش کنید.' : err.message); if (err.restart) setExpired(true) } finally { setBusy(false) } };
    const savePassword=async()=>{
        if(recovery&&password!==confirmation){setError('تکرار گذرواژه با گذرواژه جدید یکسان نیست.');return}
        setBusy(true);setError('');
        try{
            await csrf();
            if(recovery){
                await post(root+'reset/',{challenge_id:challenge?.challenge_id,new_password:password});
                choose('password');setNotice('گذرواژه جدید ثبت شد. اکنون وارد حساب شوید.');
            }else{
                await post('/api/auth/login/',{username:phone,password});
                setPassword('');await onSuccess();
            }
        }catch(e){
            const err=e as Error & {restart?:boolean};
            if(err.restart){setVerified(false);setExpired(true);setPassword('');setConfirmation('')}
            setError(e instanceof TypeError?'ارتباط با سرور برقرار نشد. دوباره تلاش کنید.':err.message);
        }finally{setBusy(false)}
    };
    return <main className="otp-login" dir="rtl"><section className="otp-story" aria-label={academyName}><a className="otp-brand" href="/"><img src={academyLogo} alt="" width="45" height="45"/><b>{academyName}<small>یادگیری سازمانی</small></b></a><div className="otp-story-copy"><span className="otp-eyebrow">از اولین قدم، تا تسلط بر نقش</span><h1>رشد فردی،<br /><em>پیشرفت تیمی.</em></h1><p>مسیر یادگیری شما اینجاست؛ آموزش‌های هدفمند، گام‌های روشن و فرصت‌هایی برای بهتر شدن.</p><div className="otp-roadmap" aria-hidden="true"><div><i>۱</i><span><b>مسیر روشن</b><small>آموزش متناسب با نقش شما</small></span><strong>✓</strong></div><div><i>۲</i><span><b>یادگیری گام‌به‌گام</b><small>هر مرحله، یک مهارت تازه</small></span><strong>↗</strong></div><div><i>۳</i><span><b>پیشرفت قابل مشاهده</b><small>نتیجه تلاش‌های شما</small></span><strong>✦</strong></div></div></div><footer>یادگیری پیوسته، پیشرفت پایدار</footer></section>
        <section className="otp-access"><div className="otp-access-top"><span>فضای اختصاصی اعضای تیم</span><span className="otp-online">سامانه فعال است</span></div><div className={`otp-card ${challenge ? 'otp-code-card' : ''}`}><div className="otp-lock" aria-hidden="true">{challenge ? '✦' : '↗'}</div><div className="otp-step">{recovery?'بازیابی گذرواژه':`ورود به ${academyName}`}</div><h2>{verified?'گذرواژه جدید بسازید':challenge?'کد پیامک را وارد کنید':recovery?'بازیابی گذرواژه':'خوش آمدید'}</h2><p className="otp-intro">{verified?'شماره تلفن تأیید شد.':challenge ? <>برای ادامه، کد پیامک شماره <bdi>{phone}</bdi> را وارد کنید.</> : 'با شماره تلفن ثبت‌شده خود وارد شوید و مسیر رشدتان را ادامه دهید.'}</p>
            {!recovery&&<div className="otp-methods" role="group" aria-label="روش ورود">
                <button type="button" disabled={busy} aria-pressed={method==='sms'} onClick={()=>choose('sms')}>ورود پیامکی</button>
                <button type="button" disabled={busy} aria-pressed={method==='password'} onClick={()=>choose('password')}>ورود با گذرواژه</button>
            </div>}
            {notice&&<p className="otp-confirmation" role="status">{notice}</p>}
            <form onSubmit={e => { e.preventDefault(); if (!busy) void (verified||method==='password'?savePassword():challenge?verify():request()) }} noValidate={false}>
                {verified ? null : !challenge ? <label htmlFor="otp-phone">شماره تلفن<input ref={phoneRef} id="otp-phone" name="phone_number" type="tel" inputMode="numeric" autoComplete={method==='password'?'username':'tel-national'} dir="ltr" pattern="[0-9]{8,15}" minLength={8} maxLength={15} value={phone} onChange={e => { setPhone(numeric(e.target.value)); setError('') }} placeholder="09xxxxxxxxx" required disabled={busy} aria-describedby="otp-phone-help" /><small id="otp-phone-help">شماره را فقط با ارقام وارد کنید؛ مانند 09123456789.</small></label> : <><div className="otp-phone-review"><span dir="ltr">{phone}</span><button type="button" disabled={busy} onClick={() => { setChallenge(null); setCode(''); setError(''); setExpired(false); setServerConfirmed(false) }}>ویرایش شماره</button></div><label htmlFor="otp-code">کد ورود<input ref={codeRef} id="otp-code" name="code" type="text" inputMode="numeric" autoComplete="one-time-code" dir="ltr" pattern={challenge.mode === 'sms' ? '[0-9]{6}' : '[0-9]{1,12}'} maxLength={challenge.mode === 'sms' ? 6 : 12} minLength={challenge.mode === 'sms' ? 6 : 1} value={code} onChange={e => { setCode(numeric(e.target.value)); setError('') }} placeholder={challenge.mode === 'sms' ? '— — — — — —' : 'کد عددی'} required disabled={busy || expired || remaining === 0} aria-describedby="otp-code-help" /></label><div id="otp-code-help" className="otp-timing">{expired || remaining === 0 ? 'اعتبار درخواست تمام شده است. دوباره کد دریافت کنید.' : `اعتبار کد: ${new Intl.NumberFormat('fa-IR').format(remaining)} ثانیه`}</div>{challenge.mode === 'development' && <div className="otp-dev-note"><b>حالت آزمایشی فعال است</b><p>هنوز پیامکی ارسال نمی‌شود. برای ورود، هر عدد دلخواه را در کادر کد وارد کنید.</p></div>}</>}
                {(verified||method==='password')&&<>
                    <label>{verified?'گذرواژه جدید':'گذرواژه'}
                        <input type={visible?'text':'password'} name="password" autoComplete={verified?'new-password':'current-password'} dir="ltr" value={password} onChange={e=>setPassword(e.target.value)} minLength={verified?12:undefined} maxLength={1024} disabled={busy} required/>
                    </label>
                    {verified&&<label>تکرار گذرواژه جدید<input type={visible?'text':'password'} autoComplete="new-password" dir="ltr" value={confirmation} onChange={e=>setConfirmation(e.target.value)} maxLength={1024} disabled={busy} required/><small>حداقل ۱۲ نویسه وارد کنید.</small></label>}
                    <label className="otp-reveal"><input type="checkbox" checked={visible} onChange={e=>setVisible(e.target.checked)}/> نمایش گذرواژه</label>
                </>}
                {error && <div className="otp-error" role="alert">{error}</div>}<button className="otp-submit" type="submit" disabled={busy || (!challenge&&(phone.length<8||(method!=='password'&&left>0))) || (!!challenge&&(expired||remaining===0||(!verified&&!code)))}>{busy ? 'در حال بررسی…' : verified?'ذخیره گذرواژه':method==='password'?'ورود به حساب کاربری':challenge?(recovery?'تأیید شماره تلفن':'ورود به حساب کاربری'):'دریافت کد پیامک'}<span aria-hidden="true">←</span></button>
                {challenge&&!verified && <button type="button" className="otp-resend" disabled={busy || left > 0} onClick={() => void request()}>{left > 0 ? `درخواست مجدد تا ${new Intl.NumberFormat('fa-IR').format(left)} ثانیه دیگر` : 'دریافت دوباره کد ورود'}</button>}{!challenge && method!=='password' && left > 0 && <p className="otp-timing">برای درخواست دوباره {new Intl.NumberFormat('fa-IR').format(left)} ثانیه صبر کنید.</p>}
            </form>
            {verified&&remaining===0&&<button className="otp-resend" type="button" onClick={()=>choose('recovery')}>دریافت کد جدید</button>}
            {method!=='recovery'&&!challenge&&<button className="otp-resend" type="button" disabled={busy} onClick={()=>choose('recovery')}>گذرواژه را فراموش کرده‌ام</button>}
            {recovery&&<button className="otp-resend" type="button" disabled={busy} onClick={()=>choose('password')}>بازگشت به ورود</button>}
            <div className="otp-support"><span aria-hidden="true">ⓘ</span><p>ورود فقط برای اعضای ثبت‌شده امکان‌پذیر است.<br />برای دریافت دسترسی، با مدیر تیم خود در ارتباط باشید.</p></div></div><footer className="otp-access-footer">{academyName} · فضای یادگیری سازمان شما</footer></section></main>;
}
