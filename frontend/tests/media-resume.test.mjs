import {test} from 'node:test';import assert from 'node:assert/strict';
import {parseMediaBookmark,resumeMediaPosition,clampMediaPosition,mediaBookmarkKey,readMediaBookmark,writeMediaBookmark} from './.compiled/mediaResume.js';
test('newer local positions survive missed close requests; newer server positions win across devices',()=>{
    const time=Date.parse('2026-11-05T10:00:00Z');const cached={position:24,savedAt:time+500,revision:2};
    assert.equal(resumeMediaPosition(23,new Date(time).toISOString(),cached),24);
    assert.equal(resumeMediaPosition(30,new Date(time+1000).toISOString(),cached),30);
    assert.equal(resumeMediaPosition(23,null,null),23);
    assert.equal(clampMediaPosition(999,50),49.9);assert.equal(clampMediaPosition(-10,50),0);assert.equal(clampMediaPosition(12,NaN),0);
});
test('cache is scoped per assignment/resource and rejects old training cycles and invalid data',()=>{
    const now=Date.now();const data={position:45,savedAt:now,revision:1};
    assert.deepEqual(parseMediaBookmark(JSON.stringify(data),1,now),data);
    assert.equal(parseMediaBookmark(JSON.stringify(data),2,now),null);
    assert.equal(parseMediaBookmark(JSON.stringify({...data,savedAt:now-31*86400000}),1,now),null);
    for(const raw of ['bad','null','{}',JSON.stringify({...data,position:-1}),JSON.stringify({...data,position:1e8})])assert.equal(parseMediaBookmark(raw,1,now),null);
    assert.notEqual(mediaBookmarkKey('one','r'),mediaBookmarkKey('two','r'));assert.notEqual(mediaBookmarkKey('one','r'),mediaBookmarkKey('one','s'));
});

test('blocked or full browser storage falls back without interrupting playback',()=>{
    const before=globalThis.localStorage;
    try{Object.defineProperty(globalThis,'localStorage',{configurable:true,value:{getItem(){throw new Error('blocked')},setItem(){throw new Error('quota')}}});assert.equal(readMediaBookmark('key',0),null);assert.doesNotThrow(()=>writeMediaBookmark('key',{position:10,savedAt:Date.now(),revision:0}))}
    finally{if(before===undefined)delete globalThis.localStorage;else Object.defineProperty(globalThis,'localStorage',{configurable:true,value:before})}
});
