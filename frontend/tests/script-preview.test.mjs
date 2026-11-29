import {test} from 'node:test';
import assert from 'node:assert/strict';
import {gradePreviewQuiz,resetPreviewTree,previewNextIndex} from './.compiled/scriptPreview.js';
test('preview follows configured threshold and one-third negative marking',()=>{
    const questions=Array.from({length:4},()=>({answer_index:1,pass_percent:75}));
    assert.deepEqual(gradePreviewQuiz(questions,[1,1,1,null]),{score:75,passed:true,correct:3,wrong:0,unanswered:1});
    assert.deepEqual(gradePreviewQuiz(questions,[1,1,1,0]),{score:66.67,passed:false,correct:3,wrong:1,unanswered:0});
    assert.deepEqual(gradePreviewQuiz(questions,[0,0,0,0]),{score:0,passed:false,correct:0,wrong:4,unanswered:0});
    assert.equal(gradePreviewQuiz(questions.map(q=>({...q,pass_percent:100})),[1,1,1,null]).passed,false);
    assert.throws(()=>gradePreviewQuiz([{}],[0]));assert.throws(()=>gradePreviewQuiz([],[]));
});
test('preview reset opens nested stages and discards progress without changing the source',()=>{
    const row={id:'stage',state:'failed',quiz_answers:[0],quiz_score:0,failed_attempts:2,engaged_seconds:40,page_seconds:50,position_seconds:30,completed_at:'saved'};
    const original={...row,children:[{...row,id:'child',state:'locked'}]};
    const frozen=JSON.stringify(original);const reset=resetPreviewTree(original);
    assert.equal(reset.state,'available');assert.equal(reset.children[0].state,'available');
    assert.deepEqual(reset.quiz_answers,[]);assert.equal(reset.failed_attempts,0);assert.equal(reset.quiz_score,null);assert.equal(reset.completed_at,null);
    reset.children[0].quiz_answers.push(1);assert.equal(JSON.stringify(original),frozen);
});

test('preview advances through stages and collection children and stops at the end',()=>{
 assert.equal(previewNextIndex(0,3),1);assert.equal(previewNextIndex(1,3),2);assert.equal(previewNextIndex(2,3),null);
 assert.equal(previewNextIndex(0,1),null);assert.equal(previewNextIndex(0,0),null);assert.equal(previewNextIndex(-1,2),null);
});

test('preview follows configurable negative marking',()=>{
 const questions=Array.from({length:4},()=>({answer_index:1,pass_percent:75}));
 assert.equal(gradePreviewQuiz(questions,[1,1,1,0],{negative_marking:false}).score,75);
 assert.equal(gradePreviewQuiz(questions,[1,1,1,0],{negative_errors:2,negative_deduction:1}).score,62.5);
 assert.equal(gradePreviewQuiz(questions,[1,1,1,null],{negative_errors:1,negative_deduction:10}).score,75);
});
