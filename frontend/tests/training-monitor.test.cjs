const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname,'.compiled/TrainingMonitor.js'),'utf8');
const scripts=fs.readFileSync(require('node:path').join(__dirname,'../src/Scripts.tsx'),'utf8');
assert.match(scripts,/function TrackedResourcePlayer[\s\S]*return <section className="sx-panel sx-player" data-training-resource=\{r.id\}/);
const effects=[];
const handlers=new Map();
const intervals=[];
const requests=[];
let now=1000000;
let media={tagName:'AUDIO',paused:false,readyState:4,error:null};
const document={
    cookie:'csrftoken=qa-only',visibilityState:'visible',hasFocus:()=>true,
    querySelector:()=>({dataset:{trainingResource:'child'},querySelector:()=>media,classList:{contains:()=>false}}),
    addEventListener:(key,fn)=>handlers.set(key,()=>fn({type:key,target:media})),
    removeEventListener:()=>{},
};
const React={
    useState:initial=>[typeof initial==='function'?initial():initial,()=>{}],
    useRef:current=>({current}),
    useEffect:fn=>effects.push(fn),
    createElement:()=>null,
};
const sandbox={
    exports:{},document,crypto:{randomUUID:()=> 'qa-session'},
    Date:class extends Date {static now(){return now;}},
    Intl,Promise,URLSearchParams,AbortController,
    require:name=> name==='react'?{__esModule:true,default:React}: {},
    fetch:async (url,options)=>{
        requests.push({url,payload:JSON.parse(options.body),keepalive:options.keepalive});
        return {ok:true,json:async()=>({state:'active'})};
    },
    window:{
        addEventListener:(key,fn)=>handlers.set(key,()=>fn({type:key,target:media})),removeEventListener:()=>{},
        setTimeout:()=>1,clearTimeout:()=>{},
        setInterval:fn=>{intervals.push(fn);return intervals.length;},clearInterval:()=>{},
    },
};
vm.runInNewContext(source,sandbox);
sandbox.exports.TrainingLiveTime({assignmentId:'assignment',resourceId:'root'});
const cleanup=effects[0]();
const drain=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
    await drain();
    assert.equal(requests[0].payload.resource_id,'child');
    assert.equal(requests[0].payload.state,'active');
    now+=10000;
    media={paused:true,readyState:0,error:null};
    intervals[0]();
    await drain();
    assert.equal(requests[1].payload.state,'buffering');
    media={paused:true,readyState:4,error:null};
    now+=1000;
    handlers.get('pause')();
    await drain();
    assert.equal(requests[2].payload.state,'paused');
    media={tagName:'AUDIO',paused:false,ended:false,readyState:2,error:null};
    handlers.get('play')();
    await drain();
    assert.equal(requests.at(-1).payload.state,'buffering');
    assert.equal(requests.at(-1).payload.media_event,'play');
    media=null;
    now+=65000;
    intervals[0]();
    await drain();
    assert.equal(requests[4].payload.state,'idle');
    document.visibilityState='hidden';
    now+=1000;
    handlers.get('visibilitychange')();
    await drain();
    assert.equal(requests[5].payload.visible,false);
    assert.equal(requests[5].payload.state,'away');
    media={tagName:'AUDIO',paused:false,ended:false,readyState:4,error:null};
    now+=1000;
    intervals[0]();
    await drain();
    assert.equal(requests.at(-1).payload.state,'background_audio');
    media.paused=true;
    now+=1000;
    handlers.get('pause')();
    await drain();
    assert.equal(requests.at(-1).payload.state,'audio_suspended');
    media.paused=false; media.readyState=1;
    now+=1000;
    handlers.get('waiting')();
    await drain();
    assert.equal(requests.at(-1).payload.state,'buffering');
    cleanup();
    await drain();
    assert.equal(requests.at(-1).payload.state,'audio_suspended');
    assert.equal(requests.at(-1).keepalive,true);
    assert.deepEqual(requests.map(r=>r.payload.sequence),[1,2,3,4,5,6,7,8,9,10]);
    console.log('Client sampling verified for media, loading, pause, idle, hidden tab and final flush.');
})().catch(error=>{console.error(error);process.exitCode=1;});
