import React from 'react';

type Props = {
    src:string;
    title?:string;
    onLoadedMetadata?:()=>void;
    onDurationChange?:()=>void;
    onTimeUpdate?:()=>void;
    onPlay?:()=>void;
    onPlaying?:()=>void;
    onPause?:()=>void;
    onEnded?:()=>void;
    onWaiting?:()=>void;
    onSeeking?:()=>void;
    onSeeked?:()=>void;
    onRateChange?:()=>void;
};

/** Adapts the provider's published player API to the existing progress tracker. */
export const IranHlsMedia = React.forwardRef<HTMLMediaElement,Props>(function IranHlsMedia(props, ref) {
    const frame = React.useRef<HTMLIFrameElement>(null);
    const current = React.useRef(props);
    current.current = props;
    const state = React.useRef({position:0,duration:0,paused:true,ended:false,ready:false,rate:1,seeking:false,readyState:0});
    const [version,setVersion]=React.useState(0);
    const [ready,setReady] = React.useState(false);
    const [error,setError] = React.useState(false);
    const send = (action:string,position?:number)=>frame.current?.contentWindow?.postMessage({iranhls:true,action,position},'*');
    React.useImperativeHandle(ref,()=>({
        get currentTime(){return state.current.position},
        set currentTime(value:number){state.current.position=value;send('seek',value)},
        get duration(){return state.current.duration},
        get paused(){return state.current.paused},
        get ended(){return state.current.ended},
        get readyState(){return state.current.readyState},
        get seeking(){return state.current.seeking},
        get playbackRate(){return state.current.rate},
        set playbackRate(value:number){if(value===1)send('rate',1)},
        error:null,
        pause:()=>send('pause'),play:()=>{send('play');return Promise.resolve()},
    }) as HTMLMediaElement,[]);
    React.useEffect(()=>{
        const timer=window.setTimeout(()=>{if(!state.current.ready)setError(true)},30000);
        const receive=(event:MessageEvent)=>{
            if(event.source!==frame.current?.contentWindow||event.data?.iranhls!==true)return;
            const {position,duration,event:kind}=event.data;
            if(kind==='error'){setError(true);state.current.paused=true;current.current.onPause?.();return}
            if(!Number.isFinite(position)||!Number.isFinite(duration)||position<0||duration<=0)return;
            state.current.position=Math.min(position,duration);
            state.current.duration=duration;
            state.current.rate=Number(event.data.rate)||1;
            state.current.seeking=event.data.seeking===true;
            state.current.readyState=Number(event.data.readyState)||0;
            if(kind==='ready'){
                state.current.ready=true;setReady(true);setError(false);clearTimeout(timer);
                current.current.onLoadedMetadata?.();current.current.onDurationChange?.();
            }else if(kind==='play'){
                state.current.paused=false;state.current.ended=false;
                current.current.onPlay?.();current.current.onPlaying?.();
            }else if(kind==='pause'){
                state.current.paused=true;current.current.onPause?.();
            }else if(kind==='ended'){
                state.current.paused=true;state.current.ended=true;current.current.onEnded?.();
            }else if(kind==='timeupdate')current.current.onTimeUpdate?.();
            else if(kind==='waiting')current.current.onWaiting?.();
            else if(kind==='playing')current.current.onPlaying?.();
            else if(kind==='seeking')current.current.onSeeking?.();
            else if(kind==='seeked')current.current.onSeeked?.();
            else if(kind==='ratechange')current.current.onRateChange?.();
        };
        window.addEventListener('message',receive);
        return()=>{clearTimeout(timer);window.removeEventListener('message',receive)};
    },[props.src,version]);
    return <div className="ih-player">
        {!ready&&!error&&<p role="status">در حال آماده‌سازی پخش ایرانHLS…</p>}
        {error&&<p role="alert">پخش‌کننده ایرانHLS پاسخ نداده است. <button type="button" onClick={()=>{setError(false);setReady(false);state.current.ready=false;setVersion(value=>value+1)}}>تلاش دوباره</button></p>}
        <iframe key={version} ref={frame} src={props.src} title={props.title||'پخش ویدیوی ایرانHLS'}
            sandbox="allow-scripts allow-forms allow-popups" allow="autoplay; fullscreen; picture-in-picture" allowFullScreen
            style={{width:'100%',aspectRatio:'16 / 9',border:0,borderRadius:12,background:'#111'}}/>
    </div>;
});
