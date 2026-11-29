import React from 'react';

type Transfer = 'loading' | 'ready' | 'retrying' | 'unavailable';

export function useMediaBuffer(source: string | null, enabled: boolean, media: React.RefObject<HTMLMediaElement | null>) {
    const [transfer, setTransfer] = React.useState<Transfer>('loading');
    const [playbackInterrupted, setPlaybackInterrupted] = React.useState(false);
    const [offline, setOffline] = React.useState(() => !navigator.onLine);
    const localUrl = React.useRef('');
    const wantsPlayback = React.useRef(false);
    const lastPosition = React.useRef(0);
    const stallTimer = React.useRef<number | undefined>(undefined);
    const automaticReloadUsed = React.useRef(false);
    const downloadedFailed = React.useRef(false);
    const pending = React.useRef<{position: number; playing: boolean; rate: number} | null>(null);

    React.useEffect(() => {
        if (!source || !enabled) return;
        const controller = new AbortController();
        let timer: number | undefined;
        let inFlight = false;
        let delay = 2000;
        let received = 0;
        let expected = 0;
        let chunks: Blob[] = [];
        const url = new URL(source, location.href);
        if (url.origin === location.origin) url.searchParams.set('buffer', '1');

        const download = async () => {
            if (inFlight || localUrl.current || controller.signal.aborted || !navigator.onLine) return;
            inFlight = true;
            try {
                const response = await fetch(url, {
                    cache: 'no-store', signal: controller.signal,
                    headers: received ? {Range: `bytes=${received}-`} : undefined,
                });
                if (response.status !== 200 && response.status !== 206) {
                    void response.body?.cancel().catch(() => undefined);
                    if (response.status === 416 && received) {
                        received = expected = 0;
                        chunks = [];
                        throw new Error('Media range is no longer available');
                    }
                    if (response.status < 500 && response.status !== 429) {
                        setTransfer('unavailable');
                        return;
                    }
                    throw new Error('Media transfer failed');
                }
                const mime = response.headers.get('Content-Type')?.split(';')[0] ?? '';
                if (!/^(audio\/|video\/|application\/(octet-stream|mp4)$)/i.test(mime)) {
                    void response.body?.cancel().catch(() => undefined);
                    setTransfer('unavailable');
                    return;
                }
                if (response.status === 206) {
                    const range = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(response.headers.get('Content-Range') ?? '');
                    if (!range || Number(range[1]) !== received || expected && Number(range[3]) !== expected) {
                        await response.body?.cancel();
                        received = expected = 0;
                        chunks = [];
                        throw new Error('Unexpected media range');
                    }
                    expected = Number(range[3]);
                } else {
                    received = 0;
                    chunks = [];
                    expected = Number(response.headers.get('Content-Length')) || 0;
                }
                const reader = response.body?.getReader();
                if (!reader) throw new Error('Empty media transfer');
                for (;;) {
                    const {done, value} = await reader.read();
                    if (done) break;
                    chunks.push(new Blob([value]));
                    received += value.byteLength;
                }
                if (!received || expected && received !== expected) throw new Error('Incomplete media transfer');
                const blob = new Blob(chunks, {type: mime});
                chunks = [];
                if (controller.signal.aborted) return;
                localUrl.current = URL.createObjectURL(blob);
                setTransfer('ready');
                const element = media.current;
                if (element && (element.error || (wantsPlayback.current && element.readyState < 3))) {
                    useDownloaded();
                }
            } catch {
                if (controller.signal.aborted) return;
                setTransfer('retrying');
                timer = window.setTimeout(download, delay);
                delay = Math.min(delay * 2, 30000);
            } finally {
                inFlight = false;
            }
        };
        const online = () => {
            setOffline(false);
            window.clearTimeout(timer);
            void download();
            const element = media.current;
            if (element?.error && !useDownloaded()) reloadStream();
        };
        const disconnect = () => {
            setOffline(true);
            if (wantsPlayback.current && useDownloaded()) watchStall();
        };
        window.addEventListener('online', online);
        window.addEventListener('offline', disconnect);
        setOffline(!navigator.onLine);
        setTransfer('loading');
        void download();
        return () => {
            controller.abort();
            window.clearTimeout(timer);
            window.removeEventListener('online', online);
            window.removeEventListener('offline', disconnect);
            if (localUrl.current) URL.revokeObjectURL(localUrl.current);
            localUrl.current = '';
            pending.current = null;
            clearStall();
            automaticReloadUsed.current = false;
            downloadedFailed.current = false;
            wantsPlayback.current = false;
            lastPosition.current = 0;
        };
    }, [source, enabled, media]);

    function load(url: string) {
        const element = media.current;
        if (!element) return false;
        pending.current ??= {
            position: element.error && !element.currentTime ? lastPosition.current : element.currentTime,
            playing: wantsPlayback.current && !element.ended,
            rate: element.playbackRate,
        };
        element.src = url;
        element.load();
        return true;
    }

    function useDownloaded() {
        return Boolean(localUrl.current && !downloadedFailed.current && media.current?.src !== localUrl.current && load(localUrl.current));
    }

    function reloadStream() {
        return Boolean(source && load(source));
    }

    function restore() {
        const element = media.current;
        const checkpoint = pending.current;
        if (!element || !checkpoint) return false;
        pending.current = null;
        try {
            if (checkpoint.position > 0) {
                const end = Number.isFinite(element.duration) ? Math.max(0, element.duration - 0.1) : checkpoint.position;
                element.currentTime = Math.min(checkpoint.position, end);
            }
            element.playbackRate = checkpoint.rate;
        } catch {
            setPlaybackInterrupted(true);
        }
        if (checkpoint.playing) play(element);
        clearStall();
        watchStall();
        return true;
    }

    function rememberPosition() {
        const element = media.current;
        if (!element || pending.current || element.error || element.seeking) return;
        if (element.currentTime !== lastPosition.current) {
            lastPosition.current = element.currentTime;
            clearStall();
            automaticReloadUsed.current = false;
            setPlaybackInterrupted(false);
        }
        watchStall();
    }

    function playbackIntent(playing: boolean) {
        if (pending.current || media.current?.error || (!playing && !media.current?.readyState)) return;
        wantsPlayback.current = playing;
        if (playing) watchStall();
        else clearStall();
    }

    function clearStall() {
        window.clearTimeout(stallTimer.current);
        stallTimer.current = undefined;
    }

    function play(element: HTMLMediaElement) {
        void element.play().catch((error: DOMException) => {
            if (error.name !== 'AbortError' && media.current === element) setPlaybackInterrupted(true);
        });
    }

    function watchStall() {
        const element = media.current;
        if (!element || stallTimer.current !== undefined || !wantsPlayback.current || element.ended) return;
        const position = element.currentTime;
        stallTimer.current = window.setTimeout(() => {
            stallTimer.current = undefined;
            if (media.current !== element || !wantsPlayback.current || element.ended ||
                (!pending.current && element.currentTime !== position && !element.seeking)) return;
            if (useDownloaded()) {
                watchStall();
            } else if (navigator.onLine && !automaticReloadUsed.current && element.src !== localUrl.current && reloadStream()) {
                automaticReloadUsed.current = true;
                watchStall();
            } else {
                setPlaybackInterrupted(true);
            }
        }, 8000);
    }

    function mediaError() {
        if (media.current?.src === localUrl.current) downloadedFailed.current = true;
        if (!useDownloaded()) setPlaybackInterrupted(true);
        watchStall();
    }

    function retryPlayback() {
        const element = media.current;
        if (!element) return;
        setPlaybackInterrupted(false);
        clearStall();
        wantsPlayback.current = true;
        if (pending.current) pending.current.playing = true;
        // Calling play from the button preserves the browser's playback permission.
        if (!useDownloaded() && navigator.onLine) reloadStream();
        play(element);
        watchStall();
    }

    return {transfer, offline, playbackInterrupted, watchStall, mediaError, retryPlayback,
        restore, rememberPosition, playbackIntent, isRestoring: () => pending.current !== null};
}
