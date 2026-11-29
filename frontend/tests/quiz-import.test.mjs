import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseQuizImport } from './.compiled/quizImport.js';
const question={question:'Choose',options:['A','B'],answer_index:0};
test('downloadable template imports with its threshold and answer key',()=>{
    const template=readFileSync(new URL('../public/quiz-template.json',import.meta.url),'utf8');
    const imported=parseQuizImport(template);
    assert.equal(imported.pass_percent,75);
    assert.equal(imported.questions[0].answer_index,0);
});
test('supports existing question arrays and defaults threshold to 75',()=>{
    assert.deepEqual(parseQuizImport(JSON.stringify([question])),{questions:[question],pass_percent:75});
});
test('rejects malformed files, empty quizzes, invalid answers, options and thresholds',()=>{
    for(const value of [null,{},[],{questions:[]},...[true,-1,2,'0',null].map(answer_index=>({questions:[{...question,answer_index}]})),...[0,101,80.5,'80',true].map(pass_percent=>({questions:[question],pass_percent})),{questions:[{...question,options:['A',' ']}]},{questions:[{...question,question:' '}]}]){
        assert.throws(()=>parseQuizImport(JSON.stringify(value)));
    }
    assert.throws(()=>parseQuizImport('{broken'));
});
