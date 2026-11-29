const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../src/Scripts.tsx'),'utf8');
const remember=source.split('\n').find(line=>line.includes('const remember=')).replace('const remember=(r:any)','const remember=(r)');
for(const payload of [[{id:'archive',resources:4,children:[{id:'child',content_revision:7}]}],{resources:[{id:'child',content_revision:7}]},[{resources:null,children:0},{id:'child',content_revision:7}]]){
 const contentRevisions=new Map();vm.runInNewContext(remember,{payload,contentRevisions});assert.equal(contentRevisions.get('child'),7);
}
console.log('Archive count, nested resources, and nullable metadata shape checks passed.');
