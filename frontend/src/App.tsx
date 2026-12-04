import {Payroll} from './Payroll';
import {StaffLearningSummary} from './StaffLearningSummary';
import {academyName, academyLogo} from './branding';
import {LeavePage} from './Leave';
import {Attendance} from './Attendance';
import {MemberPicker} from './Personnel';
import React from 'react';
import {OverviewData} from './Overview';
import {OverviewWorkspace} from './OverviewWorkspace';
const Penalties=React.lazy(()=>import('./Penalties'));
const EquipmentPage=React.lazy(()=>import('./Equipment').then(m=>({default:m.EquipmentPage})));
const AdminChangeNotifications=React.lazy(()=>import('./AdminNotifications').then(module=>({default:module.AdminNotifications}))); 
import {TelegramAccountSettings} from './TelegramAccountSettings';
import {PasswordSettings} from './PasswordSettings';
import {TrainingLoginWarning,resetTrainingNotice} from './TrainingMonitor';
import {ProfileEditor,ProfileReminder,Completion} from './Profile';
import { Player } from './Player';
import { Login } from './Login';
const SearchedPersonnelFile=React.lazy(()=>import('./Accounts').then(module=>({default:module.OverviewPersonnelFile})));
const AccountsPage=React.lazy(()=>import('./Accounts').then(module=>({default:module.AccountsPage}))); 
import {usePersonnelAccess} from './Personnel';
import { StaffScriptsPage, AdminScriptsPage, flushScriptActivity, resumeScriptActivity } from './Scripts';
import {StaffPanelUserPicker,StaffPanelPreview} from './StaffPanelPreview';
import './style.css';
import './login.css';
import './notifications.css';
import './admin.css';
import './academy-workspace.css';
import {Command, WorkspaceBreadcrumb, WorkspaceSidebar, WorkspaceTools} from './WorkspaceNavigation';
import {AdminDestination, StaffSection, adminDestinations, adminHash, adminSectionFromHash, availableDestinations, normalizeDiscovery, staffDestinations} from './workspaceNavigation';
import {overviewRoute} from './overviewNavigation';
function AppNavigation({subtitle, caption, children, footer}: React.PropsWithChildren<{
    subtitle?: string;
    caption: string;
    footer?: React.ReactNode;
}>) {
    const [open, setOpen] = React.useState(false);
    const [collapsed,setCollapsed]=React.useState(()=>{try{return localStorage.getItem('lms-sidebar-collapsed')==='true'}catch{return false}});
    const [desktop,setDesktop]=React.useState(()=>window.matchMedia('(min-width: 621px)').matches);
    React.useEffect(()=>{const media=window.matchMedia('(min-width: 621px)');const update=()=>setDesktop(media.matches);media.addEventListener('change',update);return()=>media.removeEventListener('change',update)},[]);
    const desktopToggle=()=>setCollapsed(value=>{const next=!value;try{localStorage.setItem('lms-sidebar-collapsed',String(next))}catch{/* usable without storage */}return next});

    const sidebar = React.useRef<HTMLElement>(null);
    const toggle = React.useRef<HTMLButtonElement>(null);
    const id = React.useId();

    React.useEffect(() => {
        if (!open) return;
        const outside = (event: PointerEvent) => {
            if (!sidebar.current?.contains(event.target as Node)) setOpen(false);
        };
        const escape = (event: KeyboardEvent) => {
            if (event.key !== 'Escape' || document.querySelector('dialog[open]')) return;
            setOpen(false);
            if (sidebar.current?.contains(document.activeElement)) toggle.current?.focus();
        };
        const desktop = window.matchMedia('(min-width: 621px)');
        const reset = () => setOpen(false);
        document.addEventListener('pointerdown', outside);
        document.addEventListener('keydown', escape);
        desktop.addEventListener('change', reset);
        return () => {
            document.removeEventListener('pointerdown', outside);
            document.removeEventListener('keydown', escape);
            desktop.removeEventListener('change', reset);
        };
    }, [open]);

    return <><button type="button" className="desktop-sidebar-handle" data-collapsed={collapsed} aria-expanded={!collapsed} aria-controls={id+'-sidebar'} aria-label={collapsed?'باز کردن نوار کناری':'بستن نوار کناری'} title={collapsed?'باز کردن نوار کناری':'بستن نوار کناری'} onClick={desktopToggle}><span aria-hidden="true">{collapsed?'☰':'›'}</span></button><aside id={id+'-sidebar'} inert={desktop&&collapsed} data-desktop-collapsed={collapsed} ref={sidebar} className={`sidebar app-navigation${footer ? " management-sidebar" : ""}`} aria-label={caption} data-expanded={open}>
        <div className="brand"><img className="brand-mark" src={academyLogo} alt="" width="40" height="40"/><div><b>{academyName}</b><small>{subtitle || caption}</small></div></div>
        <button ref={toggle} className="mobile-nav-toggle" type="button" aria-expanded={open} aria-controls={id}
            onClick={() => setOpen(value => !value)}>
            <span aria-hidden="true">{open ? '×' : '☰'}</span>{open ? 'بستن منو' : 'منو'}
        </button>
        <div id={id} className="app-navigation-content" onClick={event => {
            if (!open || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
            if (!(event.target as Element).closest('.nav-item, .profile, .management-signout')) return;
            setOpen(false);
            toggle.current?.focus();
        }}>
            {footer ? <>
                <div className="management-nav-scroll">{children}</div>
                {footer}
            </> : <>
                <div className="nav-caption">{caption}</div>
                {children}
            </>}
        </div>
    </aside></>;
}

function SidebarAccount({name,disabled,onProfile,onLogout}: {name:string;disabled:boolean;onProfile:()=>void;onLogout:()=>void}) {
    return <div className="management-account">
        <button type="button" className="nav-item management-profile" disabled={disabled} onClick={onProfile} aria-label={`ویرایش پروفایل ${name}`}>
            <span className="profile-avatar" aria-hidden="true">{name.trim().slice(0,1)}</span>
            <span className="management-account-text"><b dir="auto">{name}</b><small>ویرایش پروفایل</small></span>
        </button>
        <button type="button" className="management-signout" disabled={disabled} onClick={onLogout} aria-label="خروج از حساب" title="خروج از حساب">
            <span aria-hidden="true">↩</span>
        </button>
    </div>;
}

type Video = { id: string; title: string; duration_seconds: number; status: string; coverage_percent: number; unique_seconds: number };
type Lesson = { id: string; title: string; required: boolean; videos: Video[] };
type Course = { id: string; title: string; description: string; progress_percent: number; verified_seconds: number; deadline: string | null; lessons: Lesson[] };
type Summary = { course_count: number; verified_seconds: number; courses: Course[] };
type History = { id: string; video: string; started_at: string; ended_at: string | null; verified_seconds: number; status: string };
type Notice = { id: string; kind: string; title: string; body: string; created_at: string; read_at: string | null };
type DirectMessage = { id: string; title: string; body: string; audio_url: string | null; audio_mime_type: string; created_at: string; read_at: string | null };
type AdminSummary = OverviewData & { users:number; assignments:number; video_assignments:number; completed:number; incomplete:number; verified_seconds:number; sessions:number };
const digits = new Intl.NumberFormat('fa-IR');
const hours = (n: number) => { const h = Math.floor(n / 3600), m = Math.floor(n % 3600 / 60); return h ? digits.format(h) + ' ساعت ' + digits.format(m) + ' دقیقه' : digits.format(m) + ' دقیقه' };
const cookie = (name: string) => document.cookie.split('; ').find(x => x.startsWith(name + '='))?.split('=')[1] || '';
const AUTH_CHANGE_KEY = 'hamrah-auth-change';
function announceAuthChange() { try { localStorage.setItem(AUTH_CHANGE_KEY, String(Date.now())); } catch { /* session refresh still works on focus */ } }
function isAdminPermissionDenied(statusCode: number, data: unknown) {
    if (statusCode !== 403 || !data || typeof data !== 'object') return false;
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail !== 'string') return false;
    return detail.includes('شما اجازه انجام این دستور را ندارید') || detail.toLowerCase().includes('do not have permission');
}
function notifyAdminSessionInvalid() { window.dispatchEvent(new Event('hamrah-admin-session-invalid')); }
const themeKey = 'academy-theme';
function chosenTheme() {
    try {
        const value = localStorage.getItem(themeKey);
        if (value === 'light' || value === 'dark') return value;
    } catch { /* System preference is available without storage. */ }
    return null;
}
function ThemeControl({theme, onToggle}: {theme:'light'|'dark'; onToggle:()=>void}) {
    const label = theme === 'light' ? 'فعال‌کردن حالت تیره' : 'فعال‌کردن حالت روشن';
    return <button type="button" className="theme-toggle" onClick={onToggle} aria-label={label} title={label}>
        <span aria-hidden="true">{theme === 'light' ? '☾' : '☼'}</span>
    </button>;
}

export default function App() {
    const [user, setUser] = React.useState(''); const [isStaff, setIsStaff] = React.useState(false); const [summary, setSummary] = React.useState<Summary>({ course_count: 0, verified_seconds: 0, courses: [] }); const [error, setError] = React.useState(''); const [selected, setSelected] = React.useState<Course | null>(null); const [selectedVideo, setSelectedVideo] = React.useState<Video | null>(null); const [page, setPage] = React.useState<StaffSection>(()=>staffDestinations.find(d=>window.location.hash==='#staff/'+d.id)?.id||'home'); const [history, setHistory] = React.useState<History[]>([]); const [notifications, setNotifications] = React.useState<Notice[]>([]); const [messages, setMessages] = React.useState<DirectMessage[]>([]); const [loading, setLoading] = React.useState(true); const [theme,setTheme] = React.useState<'light'|'dark'>(()=>chosenTheme() || (window.matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'));
    const [notificationsLoading,setNotificationsLoading]=React.useState(false);const [notificationsNext,setNotificationsNext]=React.useState<string|null>(null);
    const profileDirty=React.useRef(false);
    const leaveProfile=()=>!profileDirty.current||window.confirm('تغییرات پروفایل ذخیره نشده است. بدون ذخیره خارج می‌شوید؟');
    const [profileCompletion,setProfileCompletion]=React.useState<Completion|null>(null);
    const adminReturnHash=React.useRef('');
    const openProfile=async()=>{await flushScriptActivity();setPreviewUserId('');setSelected(null);setSelectedVideo(null);setPage('profile');if(isStaff){if(panelRef.current==='admin')adminReturnHash.current=window.location.hash;panelRef.current='staff';setPanel('staff');window.history.replaceState(null,'',window.location.pathname+window.location.search+'#staff')}};
    const [previewUserId,setPreviewUserId]=React.useState('');
    const [previewPickerOpen,setPreviewPickerOpen]=React.useState(false);
    const [canPreview,setCanPreview]=React.useState(false);
    const [choosingUser,setChoosingUser]=React.useState(false);
    const previewLock=React.useRef(false);
    const [displayName,setDisplayName]=React.useState('');
    const pendingTelegramLink=React.useRef(window.location.hash==='#telegram-link');
    const pendingNotificationLink=React.useRef(window.location.hash==='#notifications');
    const [panel,setPanel]=React.useState<'admin'|'staff'>(()=>(['#staff','#notifications'].includes(window.location.hash)||window.location.hash.startsWith('#staff/'))?'staff':'admin');
    const [switchingPanel,setSwitchingPanel]=React.useState(false);
    const panelRef=React.useRef(panel);panelRef.current=panel;
    const switchLock=React.useRef(false);
    const identityRef=React.useRef<{id:number;username:string;isStaff:boolean}|null>(null);
    const authRequest=React.useRef(0);
    const [authError,setAuthError]=React.useState(false);
    React.useLayoutEffect(()=>{document.documentElement.dataset.theme=theme},[theme]);
    React.useEffect(()=>{
        const preference=window.matchMedia('(prefers-color-scheme: dark)');
        const sync=()=>setTheme(chosenTheme() || (preference.matches?'dark':'light'));
        preference.addEventListener('change',sync);
        sync();
        return ()=>preference.removeEventListener('change',sync);
    },[]);
    const resetWorkspace = () => { setStaffScriptRequest(undefined); setPreviewUserId(''); setSelected(null);setSelectedVideo(null);setPage('home');setSummary({course_count:0,verified_seconds:0,courses:[]});setHistory([]);setNotifications([]);setNotificationsNext(null);setNotificationsLoading(false);setMessages([]); };
    const resetPanel = (preserveLink=false) => { adminReturnHash.current=''; const adminLink=preserveLink&&adminSectionFromHash(window.location.hash)?window.location.hash:'';panelRef.current='admin';setPanel('admin');window.history.replaceState(null,'',window.location.pathname+window.location.search+(adminLink|| (pendingNotificationLink.current?'#notifications':''))); };
    const refresh = async (silent=false) => {
        const background=silent||identityRef.current!==null;
        const request=++authRequest.current;if(!background)setLoading(true);setError('');setAuthError(false);
        const controller=new AbortController();
        const timeout=window.setTimeout(()=>controller.abort(),12000);
        try {
            const who=await fetch('/api/auth/me/',{credentials:'include',signal:controller.signal,cache:'no-store'});
            if(request!==authRequest.current)return;
            if(who.status===401||who.status===403){identityRef.current=null;setUser('');setIsStaff(false);setDisplayName('');resetWorkspace();resetPanel(true);return}
            if(!who.ok)throw new Error();
            const identity=await who.json();
            if(!identity?.id||typeof identity.username!=='string')throw new Error();
            if(request!==authRequest.current)return;
            const previous=identityRef.current;
            if(previous&&(previous.id!==identity.id||previous.isStaff!==identity.is_staff)){resetWorkspace();resetPanel(true)}
            identityRef.current={id:identity.id,username:identity.username,isStaff:identity.is_staff};
            setCanPreview(!identity.admin_grants||!!(identity.admin_grants.accounts&&identity.admin_grants.training));
            if(identity.admin_grants&&!(identity.admin_grants.accounts&&identity.admin_grants.training))setPreviewUserId('');
            setProfileCompletion(identity.profile_completion||null);
            setUser(identity.username);setDisplayName(identity.full_name||identity.username);setIsStaff(identity.is_staff);
        } catch {
            if(request===authRequest.current&&!background){setAuthError(true);setError('ارتباط با سرور برای بررسی حساب برقرار نشد. دوباره تلاش کنید.')}
        } finally {
            window.clearTimeout(timeout);
            if(request===authRequest.current)setLoading(false);
        }
    };
    const switchPanel = async (next:'admin'|'staff',fromHistory=false) => {
        if(!identityRef.current?.isStaff||next===panelRef.current)return;
        const restore=()=>window.history.replaceState(null,'',window.location.pathname+window.location.search+(panelRef.current==='staff'?'#staff':adminReturnHash.current));
        if(!leaveProfile()){restore();return;}
        profileDirty.current=false;
        if(switchLock.current||previewLock.current){restore();return}
        if(document.querySelector('dialog[open]')){restore();setError('برای جابه‌جایی پنل، ابتدا پنجره باز را ببندید.');return}
        switchLock.current=true;setSwitchingPanel(true);setError('');
        try {
            if(panelRef.current==='staff')await flushScriptActivity();
            if(next==='staff'&&!fromHistory)adminReturnHash.current=window.location.hash;
            setStaffScriptRequest(undefined);setSelected(null);setSelectedVideo(null);setPage(staffDestinations.find(d=>window.location.hash==='#staff/'+d.id)?.id||'home');
            panelRef.current=next;setPanel(next);
            if(!fromHistory)window.history.pushState(null,'',window.location.pathname+window.location.search+(next==='staff'?'#staff':adminReturnHash.current));
            window.scrollTo({top:0});
        } catch {resumeScriptActivity();restore();setError('ذخیره فعالیت‌ها انجام نشد. اتصال را بررسی و دوباره تلاش کنید.')}
        finally {switchLock.current=false;setSwitchingPanel(false)}
    };
    React.useEffect(()=>{
        const navigate=()=>{const linked=staffDestinations.find(d=>window.location.hash==='#staff/'+d.id);if(linked)setPage(linked.id);void switchPanel((['#staff','#notifications'].includes(window.location.hash)||window.location.hash.startsWith('#staff/'))?'staff':'admin',true)};
        window.addEventListener('popstate',navigate);window.addEventListener('hashchange',navigate);
        return()=>{window.removeEventListener('popstate',navigate);window.removeEventListener('hashchange',navigate)};
    },[]);
    React.useEffect(() => { void refresh(); const changed=(event:Event)=>{if(event instanceof StorageEvent&&event.key&&event.key!==AUTH_CHANGE_KEY)return;void refresh(true);}; const invalid=()=>{ setLoading(false);setAuthError(false);authRequest.current++;identityRef.current=null;resetWorkspace();resetPanel(true);setUser(''); setIsStaff(false); setSelected(null); setSelectedVideo(null); setPage('home'); setError('نشست مدیریتی معتبر نیست. لطفاً دوباره با حساب مدیر وارد شوید.'); }; window.addEventListener('storage', changed); window.addEventListener('focus', changed); window.addEventListener('hamrah-account-updated', changed); window.addEventListener('hamrah-admin-session-invalid', invalid); return ()=>{ window.removeEventListener('storage', changed); window.removeEventListener('focus', changed); window.removeEventListener('hamrah-account-updated', changed); window.removeEventListener('hamrah-admin-session-invalid', invalid); }; }, []);
    const logout = async () => { if(!leaveProfile())return;profileDirty.current=false;authRequest.current++;try { await flushScriptActivity(); const response=await fetch('/api/auth/logout/', { method: 'POST', credentials: 'include', headers: { 'X-CSRFToken': cookie('csrftoken') } }); if(!response.ok) throw new Error(); announceAuthChange();identityRef.current=null;resetWorkspace();resetPanel();setDisplayName('');setUser(''); setIsStaff(false); setSelected(null); setSelectedVideo(null); setPage('home') } catch { resumeScriptActivity(); setError('خروج از حساب انجام نشد. اتصال را بررسی کنید و دوباره تلاش کنید.') } finally {setLoading(false)} };
    const choosePanelUser=async (value:string)=>{
        if(!identityRef.current?.isStaff||previewLock.current||switchLock.current||value===previewUserId)return;
        if(!leaveProfile())return;profileDirty.current=false;
        previewLock.current=true;setChoosingUser(true);setError('');
        try{const identity=identityRef.current;await flushScriptActivity();if(identityRef.current!==identity)return;setPreviewUserId(value);setPage('home');setSelected(null);setSelectedVideo(null);setNotifications([]);setMessages([])}
        catch{resumeScriptActivity();setError('ذخیره فعالیت‌ها انجام نشد. دوباره تلاش کنید.')}
        finally{previewLock.current=false;setChoosingUser(false)}
    };
    React.useEffect(()=>{if(user&&pendingTelegramLink.current){pendingTelegramLink.current=false;void openProfile().catch(()=>setError('بازکردن پروفایل انجام نشد. از منوی ویرایش پروفایل استفاده کنید.'))}},[user]);
    const [historyLoading,setHistoryLoading] = React.useState(false);
    const [messagesLoading,setMessagesLoading] = React.useState(false);
    const openHistory = async () => { setSelected(null); setSelectedVideo(null); setError(''); setPage('history'); setHistoryLoading(true); try { const r=await fetch('/api/watch/history/', { credentials: 'include' }); if(!r.ok) throw new Error(); setHistory(await r.json()) } catch { setError('تاریخچه یادگیری دریافت نشد. اتصال را بررسی و دوباره تلاش کنید.') } finally {setHistoryLoading(false)} };
    const openNotifications = async () => {if(isStaff&&previewUserId){setPage('notifications');return} setSelected(null); setSelectedVideo(null); setError(''); setPage('notifications');setNotificationsLoading(true); try { const r=await fetch('/api/notifications/', { credentials: 'include' }); if(!r.ok) throw new Error(); const data=await r.json(); setNotifications(data.results || data);setNotificationsNext(data.next||null) } catch { setError('اعلان‌ها دریافت نشدند. اتصال را بررسی و دوباره تلاش کنید.') } finally{setNotificationsLoading(false)} };
    React.useEffect(()=>{
        if(!user)return;const controller=new AbortController();
        const openLinkedNotifications=()=>{
            if(window.location.hash!=='#notifications'&&!pendingNotificationLink.current)return;
            pendingNotificationLink.current=false;setNotificationsLoading(true);setPreviewUserId('');setSelected(null);setSelectedVideo(null);setPage('notifications');
            if(isStaff){panelRef.current='staff';setPanel('staff')}
            void fetch('/api/notifications/',{credentials:'include',signal:controller.signal}).then(async response=>{if(!response.ok)throw new Error();const data=await response.json();if(!controller.signal.aborted){setNotifications(data.results||data);setNotificationsNext(data.next||null)}}).catch(()=>{if(!controller.signal.aborted)setError('اعلان‌ها دریافت نشدند. دوباره تلاش کنید.')}).finally(()=>{if(!controller.signal.aborted)setNotificationsLoading(false)});
        };
        openLinkedNotifications();window.addEventListener('hashchange',openLinkedNotifications);return()=>{controller.abort();window.removeEventListener('hashchange',openLinkedNotifications)};
    },[user,isStaff]);
    const moreNotifications=async()=>{if(!notificationsNext||notificationsLoading)return;setNotificationsLoading(true);setError('');try{const next=new URL(notificationsNext,window.location.origin);if(next.pathname!=='/api/notifications/')throw new Error();const response=await fetch(next.pathname+next.search,{credentials:'include'});if(!response.ok)throw new Error();const data=await response.json();setNotifications(old=>[...old,...data.results.filter((n:Notice)=>!old.some(row=>row.id===n.id))]);setNotificationsNext(data.next||null)}catch{setError('دریافت اعلان‌های بیشتر انجام نشد. دوباره تلاش کنید.')}finally{setNotificationsLoading(false)}};
    const openMessages = async () => {if(isStaff&&previewUserId){setPage('messages');return} setSelected(null); setSelectedVideo(null); setError(''); setPage('messages'); setMessagesLoading(true); try { const r=await fetch('/api/messages/', { credentials: 'include' }); if(!r.ok) throw new Error(); const data=await r.json(); setMessages(data.results || data) } catch { setError('پیام‌ها دریافت نشدند. اتصال را بررسی و دوباره تلاش کنید.') } finally {setMessagesLoading(false)} };
    const markMessageRead = async (id: string) => { try { const r=await fetch('/api/messages/' + id + '/read/', { method: 'POST', credentials: 'include', headers: { 'X-CSRFToken': cookie('csrftoken') } }); if(!r.ok) throw new Error(); const updated=await r.json(); setMessages(items=>items.map(item=>item.id===id?updated:item)) } catch { setError('وضعیت پیام به‌روز نشد. دوباره تلاش کنید.') } };
    const markRead = async (id: string) => { try { const r=await fetch('/api/notifications/' + id + '/read/', { method: 'POST', credentials: 'include', headers: { 'X-CSRFToken': cookie('csrftoken') } }); if(!r.ok) throw new Error(); const updated=await r.json(); setNotifications(items=>items.map(item=>item.id===id?updated:item)) } catch { setError('وضعیت اعلان به‌روز نشد. دوباره تلاش کنید.') } };
    const [staffScriptRequest, setStaffScriptRequest] = React.useState<string>();
    const [summaryState, setSummaryState] = React.useState<'loading' | 'ready' | 'error'>('loading');
    const [summaryVersion, setSummaryVersion] = React.useState(0);
    const showStaffWorkspace = !!user && (!isStaff || panel === 'staff') && !previewUserId;
    React.useEffect(() => {
        if (!showStaffWorkspace) return;
        const controller = new AbortController();
        setSummaryState('loading');
        void fetch('/api/student/summary/', {credentials:'include', signal:controller.signal}).then(async response => {
            if (!response.ok) throw new Error();
            const next: Summary = await response.json();
            if (!controller.signal.aborted) { setSummary(next); setSummaryState('ready'); }
        }).catch(() => { if (!controller.signal.aborted) setSummaryState('error'); });
        return () => controller.abort();
    }, [showStaffWorkspace, user, summaryVersion]);
    const navigateStaff = async (id: StaffSection, assignmentId?: string) => {
        if (id === page && !selected) {
            if (id === 'scripts' && assignmentId) setStaffScriptRequest(assignmentId);
            return false;
        }
        if (page === 'profile' && !leaveProfile()) return false;
        if (page === 'scripts' && !previewUserId && id !== 'profile') {
            try { await flushScriptActivity(); }
            catch { resumeScriptActivity(); setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.'); return false; }
        }
        profileDirty.current = false;
        setStaffScriptRequest(assignmentId);
        setError(''); setSelected(null); setSelectedVideo(null);
        if (id === 'profile' && !previewUserId) {
            try { await openProfile(); }
            catch { resumeScriptActivity(); setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.'); return false; }
        } else if (id === 'notifications') await openNotifications();
        else if (id === 'messages') await openMessages();
        else if (id === 'history') await openHistory();
        else setPage(id);
        return true;
    };
    const staffItems = previewUserId ? staffDestinations.filter(item => item.id !== 'history' && item.id !== 'home') : staffDestinations;
    const visibleStaffPage = previewUserId && page === 'home' ? 'scripts' : page;
    const staffNavigate = (id: string, assignmentId?:string) => {
        const item = staffItems.find(candidate => candidate.id === id);
        if (item) void navigateStaff(item.id, assignmentId).then(changed => {
            if (!changed) return;
            window.scrollTo({top:0});
            document.getElementById('staff-content')?.focus({preventScroll:true});
        });
    };
    const openCourse = (course: Course) => {
        if (page === 'profile' && !leaveProfile()) return;
        const select = () => {
            profileDirty.current = false; setError(''); setPage('home'); setSelected(course); setSelectedVideo(null);
        };
        if (page === 'scripts') void flushScriptActivity().then(select).catch(() => {
            resumeScriptActivity(); setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.');
        });
        else select();
    };
    const staffCourses: Command[] = summaryState === 'ready' && !previewUserId ? summary.courses.map(course => ({
        id:'course:'+course.id, label:course.title, description:'دوره آموزشی', keywords:course.description, run:() => openCourse(course),
    })) : [];
    const staffRecords = React.useCallback(async (signal: AbortSignal): Promise<Command[]> => {
        const response = await fetch('/api/scripts/', {credentials:'include', signal, cache:'no-store'});
        if (!response.ok) throw new Error();
        const scripts: {assignment_id:string; title:string; description:string}[] = await response.json();
        return scripts.map(script => ({
            id:'assignment:'+script.assignment_id, label:script.title, description:'مسیر آموزشی اختصاص‌یافته', keywords:script.description,
            run:() => void navigateStaff('scripts', script.assignment_id),
        }));
    }, [page, selected, previewUserId]);
    if(!user&&loading)return <main className="auth-check" role="status">در حال بررسی حساب و دسترسی‌ها…</main>;
    if(!user&&authError)return <main className="auth-check" dir="rtl">
        <div>
            <p role="alert">ارتباط با سرور برای بررسی حساب برقرار نشد.</p>
            <button type="button" className="refresh-button" onClick={()=>void refresh()}>تلاش دوباره</button>
        </div>
    </main>;
    if (!user) return <Login onSuccess={async()=>{resetTrainingNotice();announceAuthChange();await refresh()}}/>;
    // Preserve the admin section and drafts while the staff panel is visible.
    const toggleTheme = () => {
        const next = theme === 'light' ? 'dark' : 'light';
        setTheme(next);
        try { localStorage.setItem(themeKey, next); } catch { /* Keep the choice for this session. */ }
    };
    const adminPanel=isStaff?<div key={user} hidden={panel!=='admin'}><AdminPanel active={panel==='admin'} username={user} displayName={displayName} onLogout={logout} theme={theme} onToggleTheme={toggleTheme} onOpenStaff={()=>switchPanel('staff')} onOpenProfile={()=>openProfile().catch(()=>setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.'))} switchingPanel={switchingPanel} navigationError={error} profileReminder={<><ProfileReminder status={profileCompletion} onOpen={()=>void openProfile().catch(()=>setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.'))}/></>} /></div>:null;
    if(isStaff&&panel==='admin')return <>{adminPanel}</>;
    const activeCourses = summary.courses.filter(c => c.progress_percent < 100).length;
    const staffCurrent = staffItems.find(item => item.id === visibleStaffPage);
    return <>{adminPanel}<main className="app-shell staff-workspace">
        <a className="workspace-skip" href="#staff-content" onClick={event => { event.preventDefault(); document.getElementById('staff-content')?.focus({preventScroll:true}); }}>رفتن به محتوا</a>
        <AppNavigation caption="پنل کارکنان" footer={
            <div className="management-footer">
                {isStaff && <button type="button" className="nav-item panel-access" disabled={switchingPanel} onClick={()=>void switchPanel('admin')}>
                    <span className="nav-icon" aria-hidden="true">↩</span>بازگشت به پنل مدیریت
                </button>}
                <SidebarAccount name={displayName||user} disabled={switchingPanel} onProfile={()=>staffNavigate('profile')} onLogout={logout}/>
            </div>
        }>
            <WorkspaceSidebar items={staffItems} current={visibleStaffPage} onNavigate={staffNavigate} linkFor={id=>'#staff/'+id}/>
        </AppNavigation>
        <section className="main-area"><header className="topbar workspace-topbar">
            <WorkspaceBreadcrumb root="فضای آموزشی" current={staffCurrent?.label || 'نمای کلی'} detail={selectedVideo?.title || selected?.title} onRoot={!previewUserId && (page !== 'home' || selected) ? () => staffNavigate('home') : undefined}/>
            <WorkspaceTools items={staffItems} current={visibleStaffPage} onNavigate={staffNavigate}
                preferenceKey={'staff:'+user} localRecords={staffCourses} searchRecords={previewUserId ? undefined : staffRecords}
                actions={previewUserId ? [] : [{id:'request-leave', label:'ثبت درخواست مرخصی',description:'فرم درخواست مرخصی',run:() => staffNavigate('leave')}]}/>
            <div className="top-actions">
                {isStaff && <a className="panel-return" href="#" aria-disabled={switchingPanel} onClick={event=>{
                    if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
                    event.preventDefault();
                    if(!switchingPanel)void switchPanel('admin');
                }}><span aria-hidden="true">↩</span> پنل مدیریت</a>}
                <button type="button" className="workspace-staff-bell" aria-current={page==='notifications'?'page':undefined}
                    onClick={()=>staffNavigate('notifications')}><span className="workspace-bell-icon" aria-hidden="true"></span> اعلان‌ها</button>
                <ThemeControl theme={theme} onToggle={toggleTheme}/>
            </div></header><div className="page-content academy-content" id="staff-content" tabIndex={-1}>{error && <div className="notice">{error}</div>}
            {!previewUserId && page === 'home' && !selected && summaryState === 'loading' && <p role="status">در حال دریافت دوره‌ها…</p>}
            {!previewUserId && page === 'home' && !selected && summaryState === 'error' && <p role="alert">دوره‌ها دریافت نشدند. از دکمه به‌روزرسانی دوباره تلاش کنید.</p>}
            {!previewUserId&&<TrainingLoginWarning key={user} viewerKey={user}/>}
            {!previewUserId&&<ProfileReminder status={profileCompletion} onOpen={()=>void openProfile().catch(()=>setError('ذخیره فعالیت انجام نشد. دوباره تلاش کنید.'))}/>}
            {isStaff&&canPreview&&<details className="staff-panel-preview-tools" open={previewPickerOpen}
                onToggle={event=>setPreviewPickerOpen(event.currentTarget.open)}>
                <summary>پیش‌نمایش پنل کاربر</summary>
                {(previewPickerOpen||previewUserId)&&<StaffPanelUserPicker value={previewUserId} username={user} onChange={choosePanelUser} disabled={choosingUser||switchingPanel}/>}
            </details>}
            {isStaff&&previewUserId?<StaffPanelPreview key={`${previewUserId}-${page}`} userId={previewUserId} page={page==='home'?'scripts':(['profile','leave','notifications','messages'].includes(page)?page:'scripts') as 'scripts'|'profile'|'leave'|'notifications'|'messages'} onProfile={()=>setPage('profile')}/>:page==='leave'?<LeavePage/>:page==='profile'?<><PasswordSettings/><TelegramAccountSettings/><ProfileEditor onDirty={value=>{profileDirty.current=value}} onSaved={()=>void refresh()}/></>:page === 'scripts' ? <StaffScriptsPage key={user} viewerKey={user} requestedAssignment={staffScriptRequest} onAssignmentHandled={()=>setStaffScriptRequest(undefined)} /> : selected ? <><button className="back-link" onClick={() => { setSelected(null); setSelectedVideo(null) }}>← بازگشت به دوره‌ها</button><div className="course-hero workspace-hero"><div><span className="eyebrow">مسیر یادگیری</span><h1>{selected.title}</h1><p>{selected.description || 'محتوای این دوره را با برنامه خود پیش ببرید.'}</p></div><div className="hero-progress"><strong>{digits.format(selected.progress_percent)}٪</strong><span>پیشرفت دوره</span><div className="progress-track" role="progressbar" aria-label="پیشرفت دوره" aria-valuemin={0} aria-valuemax={100} aria-valuenow={selected.progress_percent}><i style={{ width: selected.progress_percent + '%' }} /></div></div></div><div className="learning-layout"><div className="lesson-list"><div className="block-heading"><div><h2>سرفصل‌های دوره</h2><p>{digits.format(selected.lessons.length)} درس در این مسیر</p></div></div>{selected.lessons.map((lesson, index) => <article className="lesson-row" key={lesson.id}><div className="lesson-number">{digits.format(index + 1)}</div><div className="lesson-main"><b>{lesson.title}</b><small>{lesson.required ? 'درس الزامی' : 'درس اختیاری'} · {digits.format(lesson.videos.length)} ویدیو</small>{lesson.videos.map(video => <button className={'video-row ' + (selectedVideo?.id === video.id ? 'chosen' : '')} key={video.id} disabled={video.status !== 'ready'} onClick={() => setSelectedVideo(video)}><span className="play-symbol">▶</span><span>{video.title}<small>{hours(video.duration_seconds)}</small></span><span className="video-coverage">{digits.format(video.coverage_percent)}٪</span></button>)}</div></article>)}</div><div className="player-panel">{selectedVideo ? <><div className="player-heading"><span className="eyebrow">در حال تماشا</span><h3>{selectedVideo.title}</h3></div><Player key={selectedVideo.id} videoId={selectedVideo.id} /><p className="player-note">پیشرفت شما به‌صورت خودکار ذخیره می‌شود. برای ثبت مشاهده، ویدیو را در حالت عادی پخش کنید.</p></> : <div className="player-empty"><span>▶</span><b>یک ویدیو انتخاب کنید</b><small>برای شروع یادگیری، یکی از ویدیوهای سرفصل را انتخاب کنید.</small></div>}</div></div></>
                : page === 'messages' ? <><div className="welcome workspace-hero"><div><span className="eyebrow">ارتباط مستقیم</span><h1>پیام‌های من</h1><p>متن‌ها و فایل‌های صوتی ارسال‌شده از سوی مدیر سامانه</p></div><button className="refresh-button" onClick={openMessages}>↻ <span>به‌روزرسانی</span></button></div><div className="notifications-list">{messagesLoading && <p role="status">در حال دریافت پیام‌ها…</p>}{messages.map(item => <article className={'notification-item direct-message-item '+(item.read_at?'read':'unread')} key={item.id}><span className="notification-mark">{item.audio_url?'♫':'✉'}</span><div className="direct-message-content"><b>{item.title || 'پیام مدیر سامانه'}</b>{item.body && <p className="message-body">{item.body}</p>}{item.audio_url && <audio controls preload="none" src={item.audio_url}>مرورگر شما پخش صوت را پشتیبانی نمی‌کند.</audio>}<small>{new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeStyle:'short'}).format(new Date(item.created_at))}</small></div>{!item.read_at&&<button className="mark-read" onClick={()=>markMessageRead(item.id)}>خوانده شد</button>}</article>)}{!messagesLoading && !messages.length&&<div className="empty-state empty-large">هنوز پیامی برای شما ارسال نشده است.</div>}</div></>
                : page === 'notifications' ? <><div className="welcome workspace-hero"><div><span className="eyebrow">اعلان‌های حساب کاربری</span><h1>اعلان‌ها</h1><p>جزئیات جریمه‌ها، پیام‌های مدیریتی و به‌روزرسانی‌های آموزشی</p></div><button className="refresh-button" onClick={openNotifications}>↻ <span>به‌روزرسانی</span></button></div><div className="notifications-list">{notifications.map(item => <article className={'notification-item '+(item.kind==='fine_recorded'?'fine-notification ':'')+(item.read_at?'read':'unread')} key={item.id}><span className="notification-mark">{item.kind==='fine_recorded'?'!':item.kind==='course_completed'?'✓':'✦'}</span><div><b>{item.title}</b><p>{item.body}</p><small>{new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeStyle:'short'}).format(new Date(item.created_at))}</small></div>{!item.read_at&&<button className="mark-read" onClick={()=>markRead(item.id)}>خوانده شد</button>}</article>)}{notificationsLoading&&<p role="status">در حال دریافت اعلان‌ها…</p>}{!notificationsLoading&&!notifications.length&&<div className="empty-state empty-large">اعلانی برای نمایش وجود ندارد.</div>}{notificationsNext&&<button type="button" className="secondary-button" disabled={notificationsLoading} onClick={()=>void moreNotifications()}>اعلان‌های بیشتر</button>}</div></>
                : page === 'history' ? <><div className="welcome workspace-hero"><div><span className="eyebrow">گزارش شخصی</span><h1>تاریخچه یادگیری</h1><p>نشست‌های مشاهده و زمان تأییدشده شما</p></div><button className="refresh-button" onClick={openHistory} disabled={historyLoading}>به‌روزرسانی</button></div><div className="history-card"><div className="table-head"><span>ویدیو</span><span>شروع نشست</span><span>مدت تأییدشده</span><span>وضعیت</span></div>{historyLoading && <p role="status">در حال دریافت تاریخچه…</p>}{history.map(item => <div className="table-row" key={item.id}><b>{item.video}</b><span>{new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(item.started_at))}</span><span>{hours(item.verified_seconds)}</span><span className="status-pill">{item.status === 'active' ? 'در حال پخش' : item.status === 'finished' ? 'پایان‌یافته' : 'لغوشده'}</span></div>)}{!historyLoading && !history.length && <div className="empty-state">هنوز نشست مشاهده‌ای ثبت نشده است.</div>}</div></>
                    : <><div className="welcome workspace-hero"><div><span className="eyebrow">{new Intl.DateTimeFormat('fa-IR', { month: 'long', year: 'numeric' }).format(new Date())}</span><h1>سلام، {displayName || user}</h1><p>آموزش خود را ادامه دهید یا به ابزارهای حساب کاربری بروید.</p></div><button className="refresh-button" onClick={()=>setSummaryVersion(version=>version+1)}>↻ <span>به‌روزرسانی</span></button></div>
                    <StaffLearningSummary onOpen={assignmentId=>staffNavigate('scripts',assignmentId)}/>
                    <section className="admin-shortcuts workspace-shortcuts staff-quick-actions" aria-label="کارهای رایج">
                        <button type="button" onClick={()=>staffNavigate('leave')}>درخواست مرخصی</button>
                        <button type="button" onClick={()=>staffNavigate('history')}>تاریخچه یادگیری</button>
                    </section>{summaryState==='ready' && summary.course_count>0 && <div className="stats-grid workspace-metrics"><article className="stat-card stat-featured"><span className="stat-icon">▣</span><small>دوره‌های من</small><strong>{digits.format(summary.course_count)}</strong><span className="stat-foot">{digits.format(activeCourses)} دوره در حال یادگیری</span><i className="stat-decoration" aria-hidden="true">▣</i></article><article className="stat-card"><span className="stat-icon green">◷</span><small>زمان آموزش تأییدشده</small><strong>{hours(summary.verified_seconds)}</strong><span className="stat-foot">بر پایه مشاهده معتبر</span></article><article className="stat-card"><span className="stat-icon amber">✧</span><small>میانگین پیشرفت</small><strong>{digits.format(summary.courses.length ? Math.round(summary.courses.reduce((a, c) => a + c.progress_percent, 0) / summary.courses.length) : 0)}٪</strong><span className="stat-foot">در تمام دوره‌های تخصیص‌یافته</span></article></div>}{(summaryState!=='ready' || summary.course_count>0) && <div className="section-heading"><div><span className="eyebrow">ادامه مسیر شما</span><h2>دوره‌های من</h2></div><span className="course-total">{digits.format(summary.course_count)} دوره</span></div>}{summaryState === 'loading' ? <div className="skeleton-grid" aria-hidden="true"><div /><div /><div /></div> : summary.courses.length ? <div className="course-grid">{summary.courses.map((course, index) => <button className="course-card" key={course.id} onClick={() => openCourse(course)}><div className={'course-art art-' + (index % 4)}><span className="art-label">دوره آموزشی</span><span className="art-letter" aria-hidden="true">{course.title.slice(0, 1)}</span><span className="art-orbit" /></div><div className="course-card-body"><div className="course-card-meta"><span className="tag">{course.progress_percent >= 100 ? 'تکمیل‌شده' : course.progress_percent ? 'در حال یادگیری' : 'شروع‌نشده'}</span>{course.deadline && <span className="deadline">مهلت: {new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium' }).format(new Date(course.deadline))}</span>}</div><h3>{course.title}</h3><p>{course.description || 'برای مشاهده سرفصل‌ها و ویدیوها وارد دوره شوید.'}</p><div className="course-progress-label"><span>پیشرفت دوره</span><b>{digits.format(course.progress_percent)}٪</b></div><div className="progress-track" role="progressbar" aria-label="پیشرفت دوره" aria-valuemin={0} aria-valuemax={100} aria-valuenow={course.progress_percent}><i style={{ width: course.progress_percent + '%' }} /></div><div className="course-card-bottom"><span>{digits.format(course.lessons.length)} درس</span><span className="course-link">مشاهده دوره <b>←</b></span></div></div></button>)}</div> : null}</>}
            <footer className="footer"><span>{academyName}</span> · یادگیری پیوسته، پیشرفت پایدار</footer></div></section></main></>
}

type AdminUserRow = { id: number; username: string; phone_number: string; first_name: string; last_name: string; is_active: boolean; is_staff: boolean; is_superuser: boolean };
type AdminLessonRow = { id: string; course: string; title: string; description: string; ordering: number; required: boolean; course_title: string };
type AdminCourseRow = { id: string; title: string; description: string; is_published: boolean; min_coverage_percent: number; created_at: string };
type AdminVideoContentRow = { id: string; lesson: string; lesson_title: string; course_title: string; title: string; duration_seconds: number; status: string; normal_speed_only: boolean; file_size: number };
type CourseEnrollmentRow = { id: string; user: number; phone_number: string; user_name: string; course: string; course_title: string; assigned_at: string; deadline: string | null };
type AdminDirectMessage = { id: string; phone_number: string; title: string; body: string; audio_url: string | null; created_at: string };
type AdminSection = 'penalties' | 'payroll' | 'my-leave' | 'leave' | 'attendance' | 'inventory' | 'overview' | 'accounts' | 'scripts' | 'assignments' | 'messages' | 'courses';


function apiError(data: unknown, fallback: string) {
    if (data && typeof data === 'object') {
        const detail = (data as { detail?: unknown }).detail;
        if (typeof detail === 'string') return detail;
        const messages = Object.values(data).flatMap(value => Array.isArray(value) ? value : [value]).filter(value => typeof value === 'string');
        if (messages.length) return messages.join(' ');
    }
    return fallback;
}

async function adminMutation(url: string, method: string, body?: BodyInit) {
    const headers: Record<string, string> = { 'X-CSRFToken': cookie('csrftoken') };
    if (body && !(body instanceof FormData)) headers['Content-Type'] = 'application/json';
    const response = await fetch(url, { method, credentials: 'include', headers, body });
    const result = response.status === 204 ? {} : await response.json().catch(() => ({}));
    if (!response.ok) { if (isAdminPermissionDenied(response.status, result)) notifyAdminSessionInvalid(); throw new Error(apiError(result, 'عملیات انجام نشد.')); }
    return result;
}

function AttendanceAdmin({canWrite,canPick}:{canWrite:boolean;canPick:boolean}) {
    const [selected,setSelected] = React.useState<number[]>([]);
    return <Attendance administrative canWrite={canWrite} userId={selected[0]}
        personnelPicker={canPick ? <MemberPicker selected={selected} onSelect={setSelected}/> : undefined}/>;
}

function AdminPanel({ active, username, displayName, onLogout, theme, onToggleTheme, onOpenStaff, onOpenProfile, switchingPanel, navigationError, profileReminder }: { active:boolean; username: string; displayName:string; onLogout: () => Promise<void>; theme: 'light' | 'dark'; onToggleTheme: () => void; onOpenStaff:()=>Promise<void>; onOpenProfile:()=>Promise<void>; switchingPanel:boolean; navigationError:string; profileReminder:React.ReactNode }) {
    const access=usePersonnelAccess();
    const can=(scope:string)=>!!access?.grants[scope];
    const items = availableDestinations(adminDestinations, access?.grants);
    const [section, setSectionState] = React.useState<AdminSection>(()=>adminSectionFromHash(window.location.hash) || 'overview');
    const [detailRoute, setDetailRoute] = React.useState(()=>overviewRoute(window.location.hash));
    const [scriptIntent, setScriptIntent] = React.useState<{id?:string; create?:boolean} | undefined>();
    const [createMemberRequested, setCreateMemberRequested] = React.useState(false);
    const [searchedPerson, setSearchedPerson] = React.useState<number|null>(null);
    const [deniedRoute, setDeniedRoute] = React.useState(false);
    const setSection = (next: AdminDestination) => {
        setDeniedRoute(false);
        setSearchedPerson(null);
        setCreateMemberRequested(false);
        setDetailRoute(null);
        setSectionState(next);
        if (window.location.hash !== adminHash(next)) {
            window.history.pushState(null, '', adminHash(next));
            window.scrollTo({top:0});
        }
    };
    React.useEffect(() => {
        if (!active || !access) return;
        const allowed = availableDestinations(adminDestinations, access.grants);
        const linked = () => {
            const hash = window.location.hash;
            if (hash === '#staff' || hash === '#notifications' || hash.startsWith('#staff/')) return;
            const next = adminSectionFromHash(hash);
            setDeniedRoute(Boolean(next && !allowed.some(item => item.id === next)));
            const fallback = allowed.find(item => item.id !== 'my-leave')?.id || 'my-leave';
            setSectionState(next && allowed.some(item => item.id === next) ? next : fallback);
            setDetailRoute(overviewRoute(hash));
        };
        linked();
        window.addEventListener('hashchange', linked);
        window.addEventListener('popstate', linked);
        return () => { window.removeEventListener('hashchange', linked); window.removeEventListener('popstate', linked); };
    }, [access, active]);
    const [data, setData] = React.useState<AdminSummary | null>(null);
    const [error, setError] = React.useState('');
    const [notice, setNotice] = React.useState('');
    const [loading, setLoading] = React.useState(true);
    const [saving, setSaving] = React.useState(false);
    const [messageMembers,setMessageMembers]=React.useState<number[]>([]);
    const [, setUsers] = React.useState<AdminUserRow[]>([]);
    const [managementLessons, setManagementLessons] = React.useState<AdminLessonRow[]>([]);
    const [courses, setCourses] = React.useState<AdminCourseRow[]>([]);
    const [libraryVideos, setLibraryVideos] = React.useState<AdminVideoContentRow[]>([]);
    const [courseAssignments, setCourseAssignments] = React.useState<CourseEnrollmentRow[]>([]);
    const [courseAssignmentsNext, setCourseAssignmentsNext] = React.useState<string | null>(null);
    const [assignmentUserId, setAssignmentUserId] = React.useState('');
    const [sentMessages, setSentMessages] = React.useState<AdminDirectMessage[]>([]);
    const [selectedCourseId, setSelectedCourseId] = React.useState('');
    const [selectedLessonId, setSelectedLessonId] = React.useState('');
    const [editingLessonId, setEditingLessonId] = React.useState('');
    const [editingVideoId, setEditingVideoId] = React.useState('');

    const loadDashboard = async () => {
        setLoading(true); setError('');
        try {
            const response = await fetch('/api/admin/dashboard/', { credentials: 'include' });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) { if (isAdminPermissionDenied(response.status, result)) notifyAdminSessionInvalid(); throw new Error(apiError(result, 'دریافت گزارش مدیریتی ناموفق بود.')); }
            setData(result);
        } catch (e) { setError(e instanceof Error ? e.message : 'دریافت گزارش مدیریتی ناموفق بود.'); }
        finally { setLoading(false); }
    };

    const loadManagementData = async () => {
        setError('');
        try {
            const [usersResponse, assignmentsResponse, messagesResponse, coursesResponse, lessonManageResponse, libraryVideoResponse, scriptsResponse, performanceResponse] = await Promise.all([
                (can('accounts')?fetch('/api/admin/users/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('training')?fetch('/api/admin/enrollments/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('messaging')?fetch('/api/admin/direct-messages/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('training')?fetch('/api/admin/courses/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('training')?fetch('/api/admin/lessons-manage/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('training')?fetch('/api/admin/library-videos/?page_size=100', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('training')?fetch('/api/admin/scripts/', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
                (can('reports')?fetch('/api/admin/script-performance/', { credentials: 'include' }):Promise.resolve(new Response(JSON.stringify({results:[]})))),
            ]);
            const [usersData, assignmentsData, messagesData, coursesData, lessonManageData, libraryVideoData, scriptsData, performanceData] = await Promise.all([
                usersResponse.json(), assignmentsResponse.json(), messagesResponse.json(), coursesResponse.json(), lessonManageResponse.json(), libraryVideoResponse.json(),
                scriptsResponse.json(), performanceResponse.json(),
            ]);
            const responses = [usersResponse, assignmentsResponse, messagesResponse, coursesResponse, lessonManageResponse, libraryVideoResponse, scriptsResponse, performanceResponse];
            if (responses.some(response => !response.ok)) { const failedIndex = responses.findIndex(response => !response.ok); if (isAdminPermissionDenied(responses[failedIndex].status, [usersData, assignmentsData, messagesData, coursesData, lessonManageData, libraryVideoData, scriptsData, performanceData][failedIndex])) notifyAdminSessionInvalid(); throw new Error('بارگذاری اطلاعات مدیریت ناموفق بود.'); }
            setUsers(usersData.results || usersData);
            setCourseAssignments(assignmentsData.results || assignmentsData);
            setCourseAssignmentsNext(assignmentsData.next || null);
            setManagementLessons(lessonManageData.results || lessonManageData);
            setSentMessages(messagesData.results || messagesData);
            setCourses(coursesData.results || coursesData);
            setSelectedCourseId(current => current || (coursesData.results || coursesData)[0]?.id || '');
            setLibraryVideos(libraryVideoData.results || libraryVideoData);
        } catch (e) { setError(e instanceof Error ? e.message : 'بارگذاری اطلاعات مدیریت ناموفق بود.'); }
    };

    const canReport = can('reports');
    React.useEffect(() => {
        if (canReport) void loadDashboard();
        else if (access) { setLoading(false); setData(null); }
    }, [canReport, Boolean(access)]);

    const assignCourse = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const form = event.currentTarget;
        const values = new FormData(form);
        const localDeadline = String(values.get('deadline') || '');
        const selectedUser = String(values.get('user') || '');
        const selectedCourse = String(values.get('course') || '');
        if (courseAssignments.some(item => String(item.user) === selectedUser && item.course === selectedCourse)) {
            setError('این دوره قبلاً به این فراگیر اختصاص داده شده است.'); return;
        }
        const payload = { user: Number(selectedUser), course: selectedCourse, deadline: localDeadline ? new Date(localDeadline).toISOString() : null };
        setSaving(true); setError(''); setNotice('');
        try {
            await adminMutation('/api/admin/enrollments/', 'POST', JSON.stringify(payload));
            setNotice('دوره با موفقیت به فراگیر اختصاص داده شد.');
            form.reset(); setAssignmentUserId(''); await loadManagementData();
        } catch (e) { setError(e instanceof Error ? e.message : 'تخصیص دوره انجام نشد.'); }
        finally { setSaving(false); }
    };

    const sendDirectMessage = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const form = event.currentTarget;
        const payload = new FormData(form);
        setSaving(true); setError(''); setNotice('');
        try {
            const response = await fetch('/api/admin/direct-messages/', {
                method: 'POST', credentials: 'include',
                headers: { 'X-CSRFToken': cookie('csrftoken') }, body: payload,
            });
            const result = await response.json().catch(() => ({}));
            if (!response.ok) { if (isAdminPermissionDenied(response.status, result)) notifyAdminSessionInvalid(); throw new Error(apiError(result, 'ارسال پیام انجام نشد.')); }
            setNotice('پیام با موفقیت برای کاربر ارسال شد.'); form.reset(); await loadManagementData();
        } catch (e) { setError(e instanceof Error ? e.message : 'ارسال پیام انجام نشد.'); }
        finally { setSaving(false); }
    };

    const removeCourseAssignment = async (assignment: CourseEnrollmentRow) => {
        setSaving(true); setError(''); setNotice('');
        try {
            await adminMutation(`/api/admin/enrollments/${assignment.id}/`, 'DELETE');
            setNotice('تخصیص دوره برای این فراگیر لغو شد.'); await loadManagementData();
        } catch (e) { setError(e instanceof Error ? e.message : 'لغو تخصیص دوره انجام نشد.'); }
        finally { setSaving(false); }
    };

    const selectedCourse = courses.find(item => item.id === selectedCourseId) || null;
    const courseLessons = managementLessons.filter(item => item.course === selectedCourseId);
    const selectedLesson = courseLessons.find(item => item.id === selectedLessonId) || null;
    const lessonVideos = libraryVideos.filter(item => item.lesson === selectedLessonId);

    const saveCourse = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault(); const values = new FormData(event.currentTarget);
        const payload = JSON.stringify({ title: values.get('title'), description: values.get('description'), is_published: values.get('is_published') === 'on', min_coverage_percent: Number(values.get('min_coverage_percent')) });
        setSaving(true); setError(''); setNotice('');
        try {
            const result = await adminMutation(selectedCourse ? `/api/admin/courses/${selectedCourse.id}/` : '/api/admin/courses/', selectedCourse ? 'PATCH' : 'POST', payload) as AdminCourseRow;
            setSelectedCourseId(result.id); setNotice(selectedCourse ? 'دوره به‌روزرسانی شد.' : 'دوره ساخته شد.'); await loadManagementData(); await loadDashboard();
        } catch (e) { setError(e instanceof Error ? e.message : 'ذخیره دوره انجام نشد.'); }
        finally { setSaving(false); }
    };

    const deleteCourse = async (course: AdminCourseRow) => {
        if (!window.confirm(`دوره «${course.title}» و تمام درس‌ها، ویدیوها، تخصیص‌ها و سوابق وابسته حذف شوند؟`)) return;
        setSaving(true); setError('');
        try { await adminMutation(`/api/admin/courses/${course.id}/`, 'DELETE'); if (selectedCourseId === course.id) { setSelectedCourseId(''); setSelectedLessonId(''); } setNotice('دوره و محتوای وابسته حذف شد.'); await loadManagementData(); await loadDashboard(); }
        catch (e) { setError(e instanceof Error ? e.message : 'حذف دوره انجام نشد.'); }
        finally { setSaving(false); }
    };

    const saveLesson = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault(); if (!selectedCourse) return; const values = new FormData(event.currentTarget);
        setSaving(true); setError('');
        try {
            const payload = JSON.stringify({ course: selectedCourse.id, title: values.get('title'), description: values.get('description'), ordering: Number(values.get('ordering') || 0), required: values.get('required') === 'on' });
            const url = editingLessonId ? `/api/admin/lessons-manage/${editingLessonId}/` : '/api/admin/lessons-manage/';
            const result = await adminMutation(url, editingLessonId ? 'PATCH' : 'POST', payload) as AdminLessonRow;
            setEditingLessonId(''); setSelectedLessonId(result.id); setNotice(editingLessonId ? 'درس به‌روزرسانی شد.' : 'درس ساخته شد.'); await loadManagementData();
        } catch (e) { setError(e instanceof Error ? e.message : 'ذخیره درس انجام نشد.'); }
        finally { setSaving(false); }
    };

    const deleteLesson = async (lesson: AdminLessonRow) => {
        if (!window.confirm(`درس «${lesson.title}» و ویدیوها و سوابق وابسته حذف شوند؟`)) return;
        setSaving(true); setError('');
        try { await adminMutation(`/api/admin/lessons-manage/${lesson.id}/`, 'DELETE'); if (selectedLessonId === lesson.id) setSelectedLessonId(''); setNotice('درس و محتوای وابسته حذف شد.'); await loadManagementData(); }
        catch (e) { setError(e instanceof Error ? e.message : 'حذف درس انجام نشد.'); }
        finally { setSaving(false); }
    };

    const createLibraryVideo = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault(); if (!selectedLesson) return; const payload = new FormData(event.currentTarget); payload.set('lesson', selectedLesson.id);
        setSaving(true); setError('');
        try { const result = await adminMutation('/api/admin/library-videos/', 'POST', payload) as AdminVideoContentRow; setNotice('ویدیو در کتابخانه ذخیره شد.'); setSelectedLessonId(result.lesson); await loadManagementData(); }
        catch (e) { setError(e instanceof Error ? e.message : 'بارگذاری ویدیو انجام نشد.'); }
        finally { setSaving(false); }
    };

    const saveLibraryVideo = async (event: React.FormEvent<HTMLFormElement>, video: AdminVideoContentRow) => {
        event.preventDefault(); const values = new FormData(event.currentTarget); setSaving(true); setError('');
        try { await adminMutation(`/api/admin/library-videos/${video.id}/`, 'PATCH', JSON.stringify({ title: values.get('title'), duration_seconds: Number(values.get('duration_seconds')), status: values.get('status'), normal_speed_only: values.get('normal_speed_only') === 'on' })); setEditingVideoId(''); setNotice('ویدیو به‌روزرسانی شد.'); await loadManagementData(); }
        catch (e) { setError(e instanceof Error ? e.message : 'ویرایش ویدیو انجام نشد.'); }
        finally { setSaving(false); }
    };

    const deleteLibraryVideo = async (video: AdminVideoContentRow) => {
        if (!window.confirm(`ویدیوی «${video.title}» و تخصیص‌ها و سوابق وابسته حذف شوند؟`)) return;
        setSaving(true); setError('');
        try { await adminMutation(`/api/admin/library-videos/${video.id}/`, 'DELETE'); setNotice('ویدیو حذف شد.'); await loadManagementData(); }
        catch (e) { setError(e instanceof Error ? e.message : 'حذف ویدیو انجام نشد.'); }
        finally { setSaving(false); }
    };

    const loadMoreCourseAssignments = async () => {
        if (!courseAssignmentsNext) return;
        try {
            const response = await fetch(courseAssignmentsNext, { credentials: 'include' });
            const data = await response.json();
            if (!response.ok) throw new Error(apiError(data, 'دریافت تخصیص‌های بیشتر ناموفق بود.'));
            setCourseAssignments(current => [...current, ...(data.results || data)]);
            setCourseAssignmentsNext(data.next || null);
        } catch (e) { setError(e instanceof Error ? e.message : 'دریافت تخصیص‌های بیشتر ناموفق بود.'); }
    };

    const pageTitle = items.find(item => item.id === section)?.label || 'مرکز مدیریت';
    const openAdmin = (id: string) => {
        const item = items.find(item => item.id === id);
        if (!item) return;
        setScriptIntent(undefined);
        setSection(item.id);
        document.getElementById('admin-content')?.focus({preventScroll:true});
    };
    const runScriptIntent = (intent: {id?:string; create?:boolean}) => {
        setScriptIntent(intent);
        setSection('scripts');
    };
    const createMember = () => {
        setSection('accounts');
        setCreateMemberRequested(true);
    };
    const canReadScripts = can('training');
    const canReadPeople = can('accounts');
    const searchAdminRecords = React.useCallback(async (signal: AbortSignal, query: string): Promise<Command[]> => {
        const commands: Promise<Command[]>[] = [];
        if (canReadScripts) commands.push(fetch('/api/admin/scripts/', {credentials:'include', signal, cache:'no-store'}).then(async response => {
            if (!response.ok) throw new Error();
            const scripts: {id:string; title:string; description:string}[] = await response.json();
            return scripts.map(script => ({
                id:'script:'+script.id, label:script.title, description:'اسکریپت آموزشی',keywords:script.description,
                run:() => runScriptIntent({id:script.id}),
            }));
        }));
        if (canReadPeople) {
            const params = new URLSearchParams({search:normalizeDiscovery(query), page_size:'8'});
            commands.push(fetch('/api/admin/users/?'+params, {credentials:'include', signal, cache:'no-store'}).then(async response => {
                if (!response.ok) throw new Error();
                const people: {results:AdminUserRow[]} = await response.json();
                return people.results.map(person => ({
                    id:'person:'+person.id, label:[person.first_name,person.last_name].filter(Boolean).join(' ') || person.username,
                    description:'پرونده پرسنلی', matched:true,
                    run:() => {setSection('accounts');setSearchedPerson(person.id);},
                }));
            }));
        }
        return (await Promise.all(commands)).flat();
    }, [canReadScripts, canReadPeople]);
    const adminActions: Command[] = [
        {id:'open-staff',label:'پنل کارکنان',run:()=>void onOpenStaff()},
        {id:'own-profile',label:'ویرایش پروفایل',keywords:'تلگرام گذرواژه',run:()=>void onOpenProfile()},
        ...(access?.grants.accounts === 'write' ? [{id:'create-member',label:'ثبت پرسنل',description:'باز کردن فرم ایجاد حساب عضو',keywords:'عضو جدید',run:createMember}] : []),
        ...(access?.grants.training === 'write' ? [{id:'create-script',label:'ساخت اسکریپت',description:'ساخت پیش‌نویس مسیر آموزشی',run:()=>runScriptIntent({create:true})}] : []),
    ];

    return <main className="app-shell">
        <a className="workspace-skip" href="#admin-content" onClick={event => { event.preventDefault(); document.getElementById('admin-content')?.focus({preventScroll:true}); }}>رفتن به محتوا</a>
        <AppNavigation caption="مرکز مدیریت" footer={
            <div className="management-footer">
                <a className="nav-item panel-access" href="#staff" aria-disabled={switchingPanel} onClick={event=>{
                    if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
                    event.preventDefault();
                    if(!switchingPanel)void onOpenStaff();
                }}>
                    <span className="nav-icon" aria-hidden="true">↗</span>
                    <span>{switchingPanel?'در حال جابه‌جایی…':'پنل کارکنان'}</span>
                </a>
                <SidebarAccount name={displayName||username} disabled={switchingPanel} onProfile={()=>void onOpenProfile()} onLogout={onLogout}/>
            </div>
        }>
            <WorkspaceSidebar items={items} current={section} onNavigate={openAdmin} linkFor={id=>adminHash(id as AdminDestination)}/>
        </AppNavigation>
        <section className="main-area">
            <header className="topbar workspace-topbar">
                <WorkspaceBreadcrumb root="مرکز مدیریت" current={pageTitle} detail={data?.sections.find(item => item.key === detailRoute)?.title}
                    onRoot={canReport && (section !== 'overview' || detailRoute) ? () => openAdmin('overview') : undefined}/>
                <WorkspaceTools items={items} current={section} onNavigate={openAdmin} actions={adminActions}
                    searchRecords={canReadScripts || canReadPeople ? searchAdminRecords : undefined} dynamicSearch={canReadPeople} active={active} preferenceKey={'admin:'+username}/>
                <div className="top-actions">
                    <React.Suspense fallback={null}><AdminChangeNotifications grants={active ? access?.grants : undefined}/></React.Suspense>
                    <ThemeControl theme={theme} onToggle={onToggleTheme}/>
                </div></header>
            <div className="page-content academy-content" id="admin-content" tabIndex={-1}>
                {!access && <p role="status">در حال دریافت دسترسی‌های مدیریتی…</p>}
                {deniedRoute && <p role="alert">بخش درخواستی برای این حساب در دسترس نیست.</p>}
                {profileReminder}
                {navigationError&&<div className="notice" role="alert">{navigationError}</div>}
                {error && <div className="notice" role="alert">{error}</div>}
                {notice && <div className="success-notice" role="status">{notice}</div>}
                {section === 'overview' && can('reports') && <>
                    <OverviewWorkspace route={detailRoute} data={data} loading={loading} onRefresh={()=>void loadDashboard()} grants={access?.grants||{}}/>
                    <div className="admin-shortcuts"><button hidden={!can('accounts')} onClick={()=>setSection('accounts')}>پرسنل و پرونده اعضا ←</button><button hidden={access?.grants.accounts!=='write'} onClick={createMember}>ثبت پرسنل</button><button hidden={!can('training')} onClick={()=>openAdmin('scripts')}>مدیریت آموزش و تخصیص اسکریپت ←</button><button hidden={access?.grants.training!=='write'} onClick={()=>runScriptIntent({create:true})}>ساخت اسکریپت</button><button hidden={!can('inventory')} onClick={()=>setSection('inventory')}>سیم‌کارت و تجهیزات ←</button></div>
                </>}
                {access&&!Object.keys(access.grants).length&&<p className="notice">دسترسی مدیریتی برای شما تعیین نشده است. مدیر ارشد می‌تواند حوزه‌های لازم را فعال کند.</p>}
                
                {section === 'my-leave' && <LeavePage/>}
                {section === 'payroll' && can('payroll') && <Payroll/>}
                {section === 'leave' && can('attendance') && <LeavePage admin canWrite={access?.grants.attendance==='write'}/>}
                {section === 'attendance' && can('attendance') && <AttendanceAdmin canWrite={access?.grants.attendance==='write'} canPick={can('accounts')}/>}
                {section === 'penalties' && can('personnel') && can('accounts') && <React.Suspense fallback={<p>در حال دریافت…</p>}><Penalties writable={access?.grants.personnel==='write'}/></React.Suspense>}
                {section === 'inventory' && access?.grants.inventory && <React.Suspense fallback={<div role="status">در حال دریافت موجودی…</div>}><EquipmentPage level={access.grants.inventory}/></React.Suspense>}
                {section === 'accounts' && can('accounts') && <React.Suspense fallback={<div role="status">در حال دریافت پرونده اعضا…</div>}><AccountsPage createRequested={createMemberRequested} onCreateOpened={()=>setCreateMemberRequested(false)}/></React.Suspense>}
                {section === 'accounts' && canReadPeople && searchedPerson !== null && <React.Suspense fallback={<p role="status">در حال باز کردن پرونده…</p>}>
                    <SearchedPersonnelFile userId={searchedPerson} onClose={()=>setSearchedPerson(null)}
                        onChanged={()=>{window.dispatchEvent(new Event('hamrah-account-updated'));if(canReport)void loadDashboard();}}/>
                </React.Suspense>}
                {section === 'scripts' && can('training') && <AdminScriptsPage intent={scriptIntent} onIntentHandled={()=>setScriptIntent(undefined)} canCreate={access?.grants.training === 'write'}/>}
                {section === 'assignments' && <>
                    <div className="welcome admin-welcome"><div><span className="eyebrow">دسترسی به مسیر یادگیری</span><h1>تخصیص دوره</h1><p>با اختصاص یک دوره، فراگیر به تمام درس‌ها و ویدیوهای آن دوره دسترسی خواهد داشت.</p></div><span className="admin-count">{digits.format(courseAssignments.length)} تخصیص دوره</span></div>
                    <div className="admin-management-grid assignment-grid">
                        <form className="admin-form-card" onSubmit={assignCourse}>
                            <div className="form-card-heading"><span className="form-card-icon">▣</span><div><h2>اختصاص دوره</h2><p>یک دوره را به حساب فراگیر اضافه کنید.</p></div></div>
                            <MemberPicker activeOnly name="user" disabled={saving} selected={assignmentUserId?[Number(assignmentUserId)]:[]} onSelect={ids=>setAssignmentUserId(ids[0]?String(ids[0]):'')}/>
                            <label>دوره<select name="course" required defaultValue=""><option value="" disabled>انتخاب دوره</option>{courses.filter(item => item.is_published).map(course => { const alreadyAssigned = !!assignmentUserId && courseAssignments.some(item => item.course === course.id && String(item.user) === assignmentUserId); return <option key={course.id} value={course.id} disabled={alreadyAssigned}>{course.title}{alreadyAssigned ? ' · قبلاً اختصاص‌یافته' : ''}</option> })}</select></label>
                            <label>مهلت (اختیاری)<input type="datetime-local" name="deadline" /></label>
                            {!courses.some(item => item.is_published) && <div className="inline-hint">برای تخصیص، ابتدا یک دوره را در بخش مدیریت دوره‌ها منتشر کنید.</div>}
                            <button className="primary admin-submit" disabled={saving || !assignmentUserId || !courses.some(item => item.is_published)}>{saving ? 'در حال ذخیره…' : 'اختصاص دوره به فراگیر'}</button>
                        </form>
                        <section className="admin-list-card"><div className="form-card-heading"><span className="form-card-icon">▤</span><div><h2>دوره‌های اختصاص‌یافته</h2><p>دسترسی دوره برای هر فراگیر را مشاهده یا لغو کنید.</p></div></div><div className="video-grant-list">{courseAssignments.map(item => <article className="video-grant-row" key={item.id}><div className="grant-icon">▣</div><div className="grant-info"><b>{item.course_title}</b><small>{item.user_name}</small><span dir="ltr">{item.phone_number}</span><small>اختصاص: {new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium' }).format(new Date(item.assigned_at))}</small>{item.deadline && <small>مهلت: {new Intl.DateTimeFormat('fa-IR', { dateStyle: 'medium' }).format(new Date(item.deadline))}</small>}</div><button className="remove-grant" disabled={saving} onClick={() => void removeCourseAssignment(item)}>لغو دسترسی</button></article>)}{!courseAssignments.length && <div className="empty-state">هنوز دوره‌ای به فراگیران اختصاص داده نشده است.</div>}{courseAssignmentsNext && <button className="secondary-button load-more-button" onClick={() => void loadMoreCourseAssignments()}>تخصیص‌های بیشتر</button>}</div></section>
                    </div>
                </>}
                {section === 'messages' && <>
                    <div className="welcome admin-welcome"><div><span className="eyebrow">ارتباط شخصی</span><h1>ارسال متن یا فایل صوتی</h1><p>پیام و فایل پیوست‌شده فقط برای کاربر انتخاب‌شده قابل مشاهده است.</p></div><span className="admin-count">{digits.format(sentMessages.length)} پیام اخیر</span></div>
                    <div className="admin-management-grid assignment-grid">
                        <form className="admin-form-card" onSubmit={sendDirectMessage}>
                            <div className="form-card-heading"><span className="form-card-icon">✉</span><div><h2>پیام جدید</h2><p>حداقل متن یا یک فایل صوتی انتخاب کنید.</p></div></div>
                            <MemberPicker activeOnly name="user" disabled={saving} selected={messageMembers} onSelect={setMessageMembers}/>
                            <label>عنوان (اختیاری)<input name="title" maxLength={200} placeholder="پیام مدیر سامانه" /></label>
                            <label>متن پیام<textarea name="body" rows={5} maxLength={10000} placeholder="متن را برای کاربر بنویسید…" /></label>
                            <label className="upload-field-label">فایل صوتی (اختیاری)<input name="audio_file" type="file" accept="audio/*,.mp3,.wav,.ogg,.m4a,.aac,.webm" /><small>MP3، WAV، OGG، M4A، AAC یا WebM، حداکثر ۱۰۰ مگابایت</small></label>
                            <button className="primary admin-submit" disabled={saving || !messageMembers.length}>{saving ? 'در حال ارسال…' : 'ارسال پیام خصوصی'}</button>
                        </form>
                        <section className="admin-list-card"><div className="form-card-heading"><span className="form-card-icon">▤</span><div><h2>ارسال‌های اخیر</h2><p>متن یا فایل صوتی پیام‌های ارسال‌شده به کاربران</p></div></div><div className="video-grant-list">{sentMessages.map(item => <article className="video-grant-row message-admin-row" key={item.id}><div className="grant-icon">{item.audio_url?'♫':'✉'}</div><div className="grant-info"><b>{item.title || 'پیام بدون عنوان'}</b><small dir="ltr">{item.phone_number}</small>{item.body && <span className="admin-message-preview">{item.body}</span>}{item.audio_url && <small>فایل صوتی پیوست شده</small>}<small>{new Intl.DateTimeFormat('fa-IR',{dateStyle:'medium',timeStyle:'short'}).format(new Date(item.created_at))}</small></div></article>)}{!sentMessages.length && <div className="empty-state">هنوز پیامی ارسال نشده است.</div>}</div></section>
                    </div>
                </>}
                {section === 'courses' && <>
                    <div className="welcome admin-welcome"><div><span className="eyebrow">کتابخانه آموزشی</span><h1>مدیریت دوره‌ها و محتوا</h1><p>دوره‌ها، درس‌ها و فایل‌های ویدیویی را از یک فضای کاری مدیریت کنید.</p></div><span className="admin-count">{digits.format(courses.length)} دوره</span></div>
                    <div className="admin-management-grid">
                        <form className="admin-form-card" key={selectedCourse?.id || 'new-course'} onSubmit={event => void saveCourse(event)}>
                            <div className="form-card-heading"><span className="form-card-icon">▣</span><div><h2>{selectedCourse ? 'ویرایش دوره' : 'ساخت دوره'}</h2><p>انتشار دوره، محتوای آن را برای کاربران مجاز قابل نمایش می‌کند.</p></div></div>
                            <label>عنوان دوره<input name="title" defaultValue={selectedCourse?.title || ''} maxLength={200} required /></label>
                            <label>توضیحات<textarea name="description" rows={4} defaultValue={selectedCourse?.description || ''} /></label>
                            <label>حداقل درصد مشاهده<input name="min_coverage_percent" type="number" min="1" max="100" defaultValue={selectedCourse?.min_coverage_percent || 80} required /></label>
                            <label className="checkbox-label"><input name="is_published" type="checkbox" defaultChecked={selectedCourse?.is_published || false} /> دوره منتشر شود</label>
                            <button className="primary admin-submit" disabled={saving}>{saving ? 'در حال ذخیره…' : selectedCourse ? 'ذخیره تغییرات دوره' : 'ساخت دوره'}</button>
                            {selectedCourse && <button className="secondary-button course-cancel" type="button" onClick={() => setSelectedCourseId('')}>ساخت دوره تازه</button>}
                        </form>
                        <section className="admin-list-card"><div className="form-card-heading"><span className="form-card-icon">▤</span><div><h2>دوره‌ها</h2><p>برای مدیریت درس‌ها، دوره را انتخاب کنید.</p></div></div><div className="video-grant-list">{courses.map(course => <article className={`course-admin-row ${selectedCourseId === course.id ? 'selected' : ''}`} key={course.id}><button className="course-select-button" onClick={() => { setSelectedCourseId(course.id); setSelectedLessonId(''); setEditingLessonId(''); }}><b>{course.title}</b><small>{course.is_published ? 'منتشرشده' : 'پیش‌نویس'} · حدنصاب {digits.format(course.min_coverage_percent)}٪</small><span>{course.description || 'بدون توضیحات'}</span></button><button type="button" className="danger-text-button" disabled={saving} onClick={() => void deleteCourse(course)}>حذف</button></article>)}{!courses.length && <div className="empty-state">هنوز دوره‌ای ساخته نشده است.</div>}</div></section>
                    </div>
                    {selectedCourse && <section className="content-management-card"><div className="section-heading"><div><span className="eyebrow">محتوای دوره</span><h2>{selectedCourse.title}</h2></div><span className={`role-badge ${selectedCourse.is_published ? 'role-admin' : ''}`}>{selectedCourse.is_published ? 'منتشرشده' : 'پیش‌نویس'}</span></div>
                        <div className="admin-management-grid content-subgrid">
                            <div className="admin-list-card"><div className="form-card-heading"><span className="form-card-icon">☷</span><div><h2>درس‌ها</h2><p>ترتیب و الزامی‌بودن هر درس را تنظیم کنید.</p></div></div>
                                <form className="inline-content-form" key={`${selectedCourse.id}-${editingLessonId || 'new'}`} onSubmit={event => void saveLesson(event)}><h3>{editingLessonId ? 'ویرایش درس' : 'افزودن درس'}</h3><label>عنوان درس<input name="title" defaultValue={selectedLesson?.title || ''} required /></label><label>توضیحات<textarea name="description" rows={2} defaultValue={selectedLesson?.description || ''} /></label><div className="name-fields"><label>ترتیب<input name="ordering" type="number" min="0" defaultValue={selectedLesson?.ordering ?? courseLessons.length} /></label><label className="checkbox-label"><input name="required" type="checkbox" defaultChecked={selectedLesson?.required ?? true} /> الزامی</label></div><button className="secondary-button" disabled={saving}>{editingLessonId ? 'ذخیره درس' : 'افزودن درس'}</button>{editingLessonId && <button type="button" className="text-button" onClick={() => setEditingLessonId('')}>لغو ویرایش</button>}</form>
                                <div className="content-item-list">{courseLessons.map((lesson, index) => <article className={`content-item-row ${selectedLessonId === lesson.id ? 'selected' : ''}`} key={lesson.id}><button className="content-item-main" onClick={() => { setSelectedLessonId(lesson.id); setEditingLessonId(''); }}><span className="lesson-number">{digits.format(index + 1)}</span><span><b>{lesson.title}</b><small>{lesson.required ? 'درس الزامی' : 'درس اختیاری'} · ترتیب {digits.format(lesson.ordering)}</small></span></button><div className="content-item-actions"><button type="button" onClick={() => { setSelectedLessonId(lesson.id); setEditingLessonId(lesson.id); }}>ویرایش</button><button type="button" className="danger-text-button" disabled={saving} onClick={() => void deleteLesson(lesson)}>حذف</button></div></article>)}{!courseLessons.length && <div className="empty-state">برای این دوره درسی ثبت نشده است.</div>}</div>
                            </div>
                            <div className="admin-list-card"><div className="form-card-heading"><span className="form-card-icon">▶</span><div><h2>ویدیوهای درس</h2><p>{selectedLesson ? selectedLesson.title : 'ابتدا یک درس را انتخاب کنید.'}</p></div></div>
                                {selectedLesson && <><form className="inline-content-form" onSubmit={event => void createLibraryVideo(event)}><h3>بارگذاری ویدیوی جدید</h3><label>عنوان<input name="title" required maxLength={200} /></label><div className="name-fields"><label>مدت (ثانیه)<input name="duration_seconds" type="number" min="1" required /></label><label>فایل MP4/WebM<input name="uploaded_file" type="file" accept="video/mp4,video/webm,.mp4,.webm" required /></label></div><small className="form-help">فایل حداکثر ۱ گیگابایت و مستقیم در فضای خصوصی ذخیره می‌شود.</small><button className="secondary-button" disabled={saving}>{saving ? 'در حال بارگذاری…' : 'افزودن به کتابخانه'}</button></form>
                                    <div className="content-item-list">{lessonVideos.map(video => <article className="content-video-row" key={video.id}><div><b>{video.title}</b><small>{digits.format(video.duration_seconds)} ثانیه · {video.status === 'ready' ? 'آماده' : video.status === 'failed' ? 'ناموفق' : 'در حال پردازش'} · {Math.round(video.file_size / 1024 / 1024)} مگابایت</small></div><div className="content-item-actions"><button type="button" onClick={() => setEditingVideoId(editingVideoId === video.id ? '' : video.id)}>ویرایش</button><button type="button" className="danger-text-button" disabled={saving} onClick={() => void deleteLibraryVideo(video)}>حذف</button></div>{editingVideoId === video.id && <form className="inline-content-form video-edit-form" onSubmit={event => void saveLibraryVideo(event, video)}><label>عنوان<input name="title" defaultValue={video.title} required /></label><div className="name-fields"><label>مدت (ثانیه)<input name="duration_seconds" type="number" min="1" defaultValue={video.duration_seconds} required /></label><label>وضعیت<select name="status" defaultValue={video.status}><option value="ready">آماده</option><option value="processing">در حال پردازش</option><option value="failed">ناموفق</option></select></label></div><label className="checkbox-label"><input name="normal_speed_only" type="checkbox" defaultChecked={video.normal_speed_only} /> فقط سرعت عادی</label><button className="secondary-button" disabled={saving}>ذخیره ویدیو</button></form>}</article>)}{!lessonVideos.length && <div className="empty-state">هنوز ویدیویی در این درس نیست.</div>}</div></>}
                            </div>
                        </div>
                    </section>}
                </>}
                <div className="admin-utility-links"><a hidden={!access?.superuser} href="/django-admin/auth/user/">مدیریت کامل کاربران</a><a hidden={!access?.superuser} href="/django-admin/learning/video/">کتابخانه ویدیوها</a><a hidden={!can('reports')} href="/api/admin/reports/enrollments.csv">گزارش CSV</a></div>
                <footer className="footer"><span>{academyName}</span> · مدیریت آموزش سازمانی</footer>
            </div>
        </section>
    </main>;
}
