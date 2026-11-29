import React from 'react';
import {post} from './Login';

export function PasswordSettings(){
    const [hasPassword,setHasPassword]=React.useState<boolean|null>(null);
    const [revision,retry]=React.useReducer(n=>n+1,0);
    const [busy,setBusy]=React.useState(false);
    const [visible,setVisible]=React.useState(false);
    const [error,setError]=React.useState('');
    const [message,setMessage]=React.useState('');
    React.useEffect(()=>{
        const controller=new AbortController();
        setError('');
        fetch('/api/profile/password/',{credentials:'include',signal:controller.signal})
            .then(async response=>{
                const result=await response.json();
                if(!response.ok)throw new Error(result.detail||'دریافت وضعیت گذرواژه انجام نشد.');
                setHasPassword(result.has_password);
            }).catch(e=>{if(!controller.signal.aborted)setError(e.message)});
        return ()=>controller.abort();
    },[revision]);

    const save=async(event:React.FormEvent<HTMLFormElement>)=>{
        event.preventDefault();
        const form=event.currentTarget;
        const data=new FormData(form);
        setError('');setMessage('');
        if(data.get('new_password')!==data.get('confirmation')){
            setError('تکرار گذرواژه با گذرواژه جدید یکسان نیست.');
            return;
        }
        setBusy(true);
        try{
            await post('/api/profile/password/',{new_password:data.get('new_password'),
                ...(hasPassword?{current_password:data.get('current_password')}:{})});
            form.reset();
            setVisible(false);
            setHasPassword(true);setMessage('گذرواژه با موفقیت ذخیره شد. از ورود بعدی می‌توانید با شماره تلفن و این گذرواژه وارد شوید.');
        }catch(e){setError(e instanceof TypeError?'ارتباط با سرور برقرار نشد.':(e as Error).message)}
        finally{setBusy(false)}
    };
    const type=visible?'text':'password';
    return <section className="pf-card pf-password" dir="rtl" aria-labelledby="pf-password-title">
        <header className="pf-heading"><div><h2 id="pf-password-title">{hasPassword?'تغییر گذرواژه حساب':'تنظیم گذرواژه حساب'}</h2><p>برای ورود با شماره تلفن و گذرواژه، گذرواژه شخصی خود را تنظیم کنید. ورود پیامکی نیز همچنان در دسترس است.</p></div></header>
        {error&&<p className="pf-error" role="alert">{error}</p>}
        {message&&<p className="pf-success" role="status">{message}</p>}
        {hasPassword===null?(error?<button type="button" onClick={retry}>تلاش دوباره</button>:<p role="status">در حال بررسی گذرواژه…</p>):
        <form onSubmit={save}>
            <fieldset className="pf-form-fields" disabled={busy}>
                <div className="pf-grid">
                    {hasPassword&&<label>گذرواژه فعلی<input type={type} name="current_password" dir="ltr" autoComplete="current-password" maxLength={1024} required/></label>}
                    <label>گذرواژه جدید<input type={type} name="new_password" dir="ltr" autoComplete="new-password" minLength={12} maxLength={1024} required/></label>
                    <label>تکرار گذرواژه جدید<input type={type} name="confirmation" dir="ltr" autoComplete="new-password" minLength={12} maxLength={1024} required/></label>
                </div>
                <label className="otp-reveal"><input type="checkbox" checked={visible} onChange={e=>setVisible(e.target.checked)}/> نمایش گذرواژه</label>
            </fieldset>
            <footer className="pf-actions"><small>حداقل ۱۲ نویسه وارد کنید.</small><button type="submit" disabled={busy}>{busy?'در حال ذخیره…':'ذخیره گذرواژه'}</button></footer>
        </form>}
    </section>;
}
