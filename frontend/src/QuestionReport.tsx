import React from 'react';
import './question-report.css';

const number = new Intl.NumberFormat('fa-IR');
const limit = 2000;

type Props = {
    index: number;
    question: string;
    onClose: () => void;
    onSubmit: (description: string) => Promise<void>;
};

export function QuestionReport({index, question, onClose, onSubmit}: Props) {
    const dialog = React.useRef<HTMLDialogElement>(null);
    const submitting = React.useRef(false);
    const [description, setDescription] = React.useState('');
    const [busy, setBusy] = React.useState(false);
    const [error, setError] = React.useState('');

    React.useEffect(() => {
        const element = dialog.current;
        const trigger = document.activeElement as HTMLElement | null;
        element?.showModal();
        return () => {
            element?.close();
            if (trigger?.isConnected) trigger.focus({preventScroll: true});
        };
    }, []);

    async function submit(event: React.FormEvent) {
        event.preventDefault();
        if (submitting.current || !description.trim()) return;
        submitting.current = true;
        setBusy(true);
        setError('');
        try {
            await onSubmit(description.trim());
        } catch (error) {
            setError(error instanceof Error ? error.message : 'ارسال گزارش انجام نشد. دوباره تلاش کنید.');
            setBusy(false);
            submitting.current = false;
        }
    }

    return <dialog ref={dialog} className="qr-dialog" dir="rtl" aria-labelledby="qr-heading" onCancel={event => {
        event.preventDefault();
        if (!submitting.current) onClose();
    }}>
        <header><div><span>پرسش {number.format(index + 1)}</span><h2 id="qr-heading">گزارش پرسش</h2></div>
            <button type="button" className="secondary-button" onClick={onClose} disabled={busy} aria-label="بستن گزارش">×</button>
        </header>
        <p className="qr-question">{question}</p>
        <form onSubmit={submit}>
            <label htmlFor="qr-description">توضیح مشکل</label>
            <textarea id="qr-description" autoFocus required maxLength={limit} rows={4} readOnly={busy}
                placeholder="برای مثال، متن پرسش مبهم است یا گزینه‌ای اشتباه نوشته شده است."
                value={description} onChange={event => setDescription(event.target.value)}/>
            <div className="qr-meta"><span>زمان آزمون هنگام ثبت گزارش ادامه دارد.</span>
                <span>{number.format(description.length)} از {number.format(limit)}</span></div>
            {error && <p role="alert" className="tq-error">{error}</p>}
            <footer><button type="submit" className="primary" disabled={busy || !description.trim()}>{busy ? 'در حال ارسال…' : 'ارسال گزارش'}</button>
                <button type="button" className="secondary-button" disabled={busy} onClick={onClose}>انصراف</button></footer>
        </form>
    </dialog>;
}
