const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const test=require('node:test');
const React={useState:x=>[x,()=>{}],useEffect:()=>{},useMemo:fn=>fn(),useRef:x=>({current:x}),createElement:(type,props,...children)=>({type,props:props||{},children})};
const sandbox={exports:{},require:n=>n==='react'?{__esModule:true,default:React}:{}};
vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'.compiled/TelegramStep.js'),'utf8'),sandbox);
function find(tree,predicate){if(!tree||typeof tree!=='object')return null;if(predicate(tree))return tree;for(const child of tree.children||[]){for(const n of Array.isArray(child)?child:[child]){const result=find(n,predicate);if(result)return result}}return null}
test('existing empty configuration can be enabled without crashing the editor',()=>{
 let value={};const change=v=>value=v;
 const editor=sandbox.exports.TelegramEditor({value,onChange:change});
 const toggle=find(editor,n=>n.type==='input'&&n.props.type==='checkbox');
 toggle.props.onChange({target:{checked:true}});
 assert.doesNotThrow(()=>sandbox.exports.TelegramEditor({value,onChange:change}));
 assert.equal(value.enabled,true);assert.ok(Array.isArray(value.targets));
});
test('partial and malformed old settings render safely',()=>{
 for(const value of [undefined,null,{}, {enabled:true},{enabled:true,targets:null},{enabled:true,targets:'broken'}]){
  assert.doesNotThrow(()=>sandbox.exports.TelegramEditor({value,onChange:()=>{}}));
  assert.doesNotThrow(()=>sandbox.exports.TelegramStep({config:value,assignmentId:'a',resourceId:'r',preview:true}));
 }
});
