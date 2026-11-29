const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const effects=[],updates=[],listeners=new Map();
const storage={getItem:key=>storage[key]??null,setItem:(key,v)=>storage[key]=v,removeItem:key=>delete storage[key]};
const React={useState:()=>[false,value=>updates.push(value)],useEffect:fn=>effects.push(fn),createElement:()=>null};
const sandbox={exports:{},AbortController,sessionStorage:storage,window:{addEventListener:(name,fn)=>listeners.set(name,fn),removeEventListener:()=>{}},require:name=>name==='react'?{__esModule:true,default:React}:{}};
vm.runInNewContext(fs.readFileSync(__dirname+'/.compiled/TrainingMonitor.js','utf8'),sandbox);
function mount(viewerKey='user-a'){sandbox.exports.TrainingLoginWarning({incomplete:true,viewerKey});return effects.shift()();}
const cleanup=mount();
assert.deepEqual(updates,[true]);
for(let i=0;i<20;i++)listeners.get('training-progress-changed')();
assert.deepEqual(updates,[true]);
cleanup();mount();assert.deepEqual(updates,[true]);
mount('user-b');assert.deepEqual(updates,[true,true]);
sandbox.exports.resetTrainingNotice();mount();assert.deepEqual(updates,[true,true,true]);
console.log('Notice regression checks passed: events, remounts, viewer isolation and new login.');
