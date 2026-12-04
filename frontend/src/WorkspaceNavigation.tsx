import {academyName} from './branding';
import React from 'react';
import {Destination, matchesDiscovery} from './workspaceNavigation';
import './workspace-navigation.css';

export type Command = {id: string; label: string; description?: string; keywords?: string; matched?: boolean; run: () => void};

export function WorkspaceSidebar({items, current, onNavigate, linkFor}: {
    linkFor?: (id:string)=>string;
    items: readonly Destination[];
    current: string;
    onNavigate: (id: string) => void;
}) {
    const groupId = React.useId();
    const groups = [...new Set(items.map(item => item.group))];
    const [closed, setClosed] = React.useState<string[]>([]);
    const allClosed=groups.length>0&&groups.every(group=>closed.includes(group));
    const currentGroup = items.find(item => item.id === current)?.group;
    React.useEffect(() => {
        setClosed(previous => previous.filter(group => group !== currentGroup));
    }, [current, currentGroup]);
    return <nav aria-label="ناوبری اصلی" className="workspace-navigation">
        <button type="button" className="workspace-toggle-groups" aria-expanded={!allClosed} aria-controls={groups.map((_,index)=>groupId+index).join(" ")} onClick={()=>setClosed(allClosed?[]:groups)}><span aria-hidden="true">{allClosed?'⊞':'⊟'}</span>{allClosed?'باز کردن همه بخش‌ها':'بستن همه بخش‌ها'}</button>
        {groups.map((group, index) => <div key={group} className="workspace-nav-group">
            <button className="workspace-nav-heading" type="button" aria-expanded={!closed.includes(group)} aria-controls={groupId + index}
                onClick={() => setClosed(previous => previous.includes(group) ? previous.filter(key => key !== group) : [...previous, group])}>
                {group}<span className="workspace-nav-chevron" aria-hidden="true"></span>
            </button>
            <ul id={groupId + index} hidden={closed.includes(group)}>
                {items.filter(item => item.group === group).map(item => <li key={item.id}>
                    {linkFor?<a href={linkFor(item.id)} className={item.id===current?'nav-item active':'nav-item'} aria-current={item.id===current?'page':undefined} onClick={event=>{if(event.button===0&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey){event.preventDefault();onNavigate(item.id)}}}><span className="nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span></a>:<button type="button" className={item.id===current?'nav-item active':'nav-item'} aria-current={item.id===current?'page':undefined} onClick={()=>onNavigate(item.id)}><span className="nav-icon" aria-hidden="true">{item.icon}</span><span>{item.label}</span></button>}
                </li>)}
            </ul>
        </div>)}
    </nav>;
}

export function WorkspaceBreadcrumb({root, current, detail, onRoot}: {
    root: string; current: string; detail?: string; onRoot?: () => void;
}) {
    return <nav className="breadcrumb workspace-breadcrumb" aria-label="مسیر صفحه">
        <div className="workspace-path">
            {onRoot ? <button type="button" onClick={onRoot}>{root}</button> : <span>{root}</span>}
            {detail && <><span className="workspace-path-divider" aria-hidden="true">‹</span><span>{current}</span></>}
        </div>
        <b dir="auto" aria-current="page">{detail || current}</b>
    </nav>;
}

export type RecordSearch = (signal: AbortSignal, query: string) => Promise<Command[]>;
type Mode = 'search' | 'help' | 'tour';
const noCommands: readonly Command[] = [];

export function WorkspaceTools({items, current, onNavigate, actions = noCommands, localRecords = noCommands, searchRecords, dynamicSearch = false, active = true, preferenceKey}: {
    items: readonly Destination[];
    current: string;
    onNavigate: (id: string) => void;
    actions?: readonly Command[];
    localRecords?: readonly Command[];
    searchRecords?: RecordSearch;
    dynamicSearch?: boolean;
    active?: boolean;
    preferenceKey: string;
}) {
    const [mode, setMode] = React.useState<Mode>('search');
    const [query, setQuery] = React.useState('');
    const [recordResponse, setRecordResponse] = React.useState<{query:string; entries:Command[]} | null>(null);
    const [recordState, setRecordState] = React.useState<'idle' | 'loading' | 'error'>('idle');
    const [retry, setRetry] = React.useState(0);
    const [recent, setRecent] = React.useState<string[]>([]);
    const [step, setStep] = React.useState(0);
    const stepHeading = React.useRef<HTMLHeadingElement>(null);
    const [showIntro, setShowIntro] = React.useState(false);
    const dialog = React.useRef<HTMLDialogElement>(null);
    const input = React.useRef<HTMLInputElement>(null);
    const results = React.useRef<HTMLUListElement>(null);
    const helpTitle = React.useRef<HTMLHeadingElement>(null);
    const origin = React.useRef<HTMLElement | null>(null);
    const title = React.useId();
    const preference = 'hamrah-workspace-intro:' + preferenceKey;
    const currentItem = items.find(item => item.id === current);
    React.useEffect(() => {
        if (current) setRecent(previous => [current, ...previous.filter(id => id !== current)].slice(0, 5));
    }, [current]);
    React.useEffect(() => {
        try { setShowIntro(!localStorage.getItem(preference)); }
        catch { setShowIntro(true); }
    }, [preference]);

    function dismissIntro() {
        try { localStorage.setItem(preference, 'dismissed'); } catch { /* current session still hides the prompt */ }
        setShowIntro(false);
    }

    const [opened, setOpened] = React.useState(false);
    const open = React.useCallback((next: Mode) => {
        const element = dialog.current;
        if (!element || document.querySelector('dialog[open]')) return;
        origin.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setQuery('');
        setStep(0);
        setMode(next);
        element.showModal();
        setOpened(true);
    }, []);

    React.useEffect(() => {
        if (!active) return;
        function shortcut(event: KeyboardEvent) {
            if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k'
                && !event.repeat && !document.querySelector('dialog[open]')) {
                event.preventDefault();
                open('search');
            }
        }
        window.addEventListener('keydown', shortcut);
        return () => window.removeEventListener('keydown', shortcut);
    }, [active, open]);

    React.useEffect(() => {
        if (!active && dialog.current?.open) dialog.current.close();
    }, [active]);
    React.useEffect(() => {
        if (dialog.current?.open) {
            (mode === 'tour' ? helpTitle.current : input.current)?.focus();
        }
    }, [mode, opened]);

    React.useEffect(() => {
        if (opened && mode === 'tour') stepHeading.current?.focus();
    }, [opened, mode, step]);

    const shouldSearchRecords = opened && active && mode === 'search' && query.trim().length >= 2;
    const recordQuery = dynamicSearch ? query.trim() : '';
    React.useEffect(() => {
        setRecordResponse(null);
        setRecordState('idle');
        if (!shouldSearchRecords || !searchRecords) return;
        const controller = new AbortController();
        setRecordState('loading');
        const timeout = window.setTimeout(() => {
            void searchRecords(controller.signal, recordQuery).then(data => {
                if (!controller.signal.aborted) {
                    setRecordResponse({query:recordQuery, entries:data});
                    setRecordState('idle');
                }
            }).catch(() => {
                if (!controller.signal.aborted) setRecordState('error');
            });
        }, 250);
        return () => { window.clearTimeout(timeout); controller.abort(); };
    }, [shouldSearchRecords, searchRecords, recordQuery, retry]);

    const destinations = items.map(item => ({
        id: item.id, label: item.label, description: item.help, keywords: item.keywords, run: () => onNavigate(item.id),
    }));
    const recents = recent.filter(id => id !== current).flatMap(id => destinations.filter(item => item.id === id));
    const records = recordResponse?.query === recordQuery ? recordResponse.entries : [];
    const commands = query.trim()
        ? [...actions, ...destinations, ...localRecords, ...records].filter(item => ('matched' in item && item.matched) || matchesDiscovery(query, item.label, item.description, item.keywords)).slice(0, 24)
        : [...actions, ...recents, ...destinations.filter(item => !recents.includes(item))];
    const help = query.trim()
        ? destinations.filter(item => matchesDiscovery(query, item.label, item.description, item.keywords))
        : destinations.filter(item => item.id === current).concat(destinations.filter(item => item.id !== current));
    const tour = [
        ['بخش‌های فضای کاری', 'از منوی اصلی وارد بخش‌ها شوید. عنوان هر گروه، فهرست آن را باز یا جمع می‌کند.'],
        ['جست‌وجو و اقدام سریع', 'با دکمه جست‌وجو یا میانبر Ctrl+K / ⌘K، نام یک بخش، عملیات یا رکورد را جست‌وجو کنید.'],
        ['راهنمای هر بخش', 'راهنما ابتدا توضیح بخش فعلی را نشان می‌دهد. برای پیدا کردن راهنمای بخش‌های دیگر، موضوع را جست‌وجو کنید.'],
    ];
    const run = (command: Command) => {
        dialog.current?.close();
        command.run();
    };

    return <>
        <div className="workspace-tools">
            <button type="button" className="workspace-search-trigger" onClick={() => open('search')} aria-haspopup="dialog" aria-keyshortcuts="Control+k Meta+k">
                <span className="workspace-search-icon" aria-hidden="true"></span><span>جست‌وجو</span><kbd>Ctrl K</kbd>
            </button>
            <button type="button" className="workspace-help-trigger" onClick={() => open('help')} aria-haspopup="dialog"><span aria-hidden="true">؟</span> راهنما</button>
        </div>
        {showIntro && active && currentItem && <div className="workspace-intro">
            <span>برای آشنایی با منو، جست‌وجو و راهنما، تور کوتاه {academyName} را شروع کنید.</span>
            <button type="button" onClick={() => open('tour')}>شروع تور</button>
            <button type="button" onClick={dismissIntro}>رد کردن</button>
        </div>}
        <dialog className="workspace-dialog" ref={dialog} aria-labelledby={title} onClose={() => {
            if (dialog.current?.open) return;
            setOpened(false);
            if (!document.querySelector('dialog[open]') &&
                (document.activeElement === document.body || dialog.current?.contains(document.activeElement))) origin.current?.focus();
        }} onKeyDown={event => {
            if (event.key === 'Escape') {
                event.preventDefault();
                dialog.current?.close();
                return;
            }
            if (mode !== 'search' || !['ArrowDown', 'ArrowUp'].includes(event.key)) return;
            const buttons = [...(results.current?.querySelectorAll('button') ?? [])];
            if (!buttons.length) return;
            event.preventDefault();
            const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
            const next = event.key === 'ArrowDown' ? index + 1 : index < 0 ? buttons.length - 1 : index - 1;
            if (next === -1) input.current?.focus();
            else buttons[next % buttons.length]?.focus();
        }}>
            <header>
                <h2 id={title} ref={helpTitle} tabIndex={-1}>{mode === 'tour' ? `آشنایی با ${academyName}` : mode === 'help' ? `راهنمای ${academyName}` : 'جست‌وجو و اقدامات سریع'}</h2>
                <button type="button" aria-label="بستن" onClick={() => dialog.current?.close()}>×</button>
            </header>
            {mode === 'tour' ? <div className="workspace-tour">
                <p>مرحله {new Intl.NumberFormat('fa').format(step + 1)} از {new Intl.NumberFormat('fa').format(tour.length)}</p>
                <h3 ref={stepHeading} tabIndex={-1}>{tour[step][0]}</h3><p>{tour[step][1]}</p>
                <div className="workspace-dialog-actions">
                    {step > 0 && <button type="button" onClick={() => setStep(step - 1)}>مرحله قبل</button>}
                    {step + 1 < tour.length ? <button type="button" onClick={() => setStep(step + 1)}>مرحله بعد</button>
                        : <button type="button" onClick={() => { dismissIntro(); dialog.current?.close(); }}>پایان تور</button>}
                    <button type="button" onClick={() => { dismissIntro(); dialog.current?.close(); }}>رد کردن تور</button>
                </div>
            </div> : <>
                <form onSubmit={event => { event.preventDefault(); if (mode === 'search' && query.trim() && commands.length) run(commands[0]); }}>
                    <label htmlFor={title + '-query'}>{mode === 'help' ? 'جست‌وجوی موضوع راهنما' : 'نام بخش، عملیات یا رکورد'}</label>
                    <div className="workspace-query">
                        <span className="workspace-search-icon" aria-hidden="true"></span>
                        <input ref={input} id={title + '-query'} type="search" value={query} autoComplete="off"
                            onChange={event => setQuery(event.target.value)} />
                    </div>
                </form>
                {mode === 'search' ? <>
                    {!query.trim() && recents.length > 0 && <p className="workspace-result-note">اقدامات سریع و بخش‌های اخیر در ابتدای فهرست</p>}
                    {recordState === 'loading' && <p role="status">در حال دریافت رکوردها…</p>}
                    {recordState === 'error' && <p role="status">دریافت رکوردها انجام نشد. <button type="button" onClick={() => setRetry(value => value + 1)}>تلاش دوباره</button></p>}
                    {!commands.length && recordState !== 'loading' && <p role="status">نتیجه‌ای پیدا نشد. عبارت کوتاه‌تری وارد کنید.</p>}
                    <ul ref={results} className="workspace-results">{commands.map(command => <li key={command.id}>
                        <button type="button" onClick={() => run(command)}><strong>{command.label}</strong>
                            {command.description && <small>{command.description}</small>}
                            <span className="workspace-result-arrow" aria-hidden="true">‹</span></button>
                    </li>)}</ul>
                </> : <>
                    <ul className="workspace-results workspace-help">{help.map(item => <li key={item.id}><strong>{item.label}</strong><p>{item.description}</p></li>)}</ul>
                    {!help.length && <p role="status">راهنمایی برای این عبارت پیدا نشد.</p>}
                    <div className="workspace-dialog-actions">
                        <button type="button" onClick={() => { setMode('tour'); setStep(0); }}>مشاهده تور</button>
                        {showIntro && <button type="button" onClick={dismissIntro}>پنهان کردن پیشنهاد تور</button>}
                    </div>
                </>}
            </>}
        </dialog>
    </>;
}
