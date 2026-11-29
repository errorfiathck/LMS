import {test} from 'node:test';
import assert from 'node:assert/strict';
import {groupSources,sourceLabel,sourceCategory,matchesSource} from './.compiled/librarySources.js';
test('duplicate filenames remain separated by full folder and original host',()=>{
    const remote=(id,folder,host='dl.example.com')=>({id,name:'lesson.pdf',source:'download',source_folder:folder,source_folder_name:folder.split('/').at(-1),source_host:host});
    const rows=[remote('one','public_html/10k'),remote('two','public_html/sales/10k'),remote('three','public_html/10k','old.example.com'),{id:'local',name:'lesson.pdf',source:'local'}];
    const before=JSON.stringify(rows);const groups=groupSources(rows);
    assert.equal(groups.length,4);assert.equal(groups[0].key,'local');
    assert.equal(new Set(groups.map(g=>g.key)).size,4);assert.equal(JSON.stringify(rows),before);
    assert.equal(sourceLabel(rows[0]),'از پوشه «10k» در سرور دانلود');
    assert.notEqual(sourceCategory(rows[0]).key,sourceCategory(rows[1]).key);
    assert.equal(sourceLabel(rows[3]),'بارگذاری مستقیم در کتابخانه');
});
test('search finds names, full folder paths and hosts without losing root or unknown provenance',()=>{
    const root={name:'intro.pdf',source:'download',source_folder:'public_html',source_folder_name:'public_html',source_host:'dl.example.com'};
    assert.ok(matchesSource(root,' PUBLIC_HTML '));assert.ok(matchesSource(root,'INTRO'));assert.ok(matchesSource(root,'example.com'));
    assert.equal(matchesSource(root,'10k'),false);
    assert.match(sourceLabel({name:'older.pdf',source:'download'}),/نامشخص/);
    assert.notEqual(sourceCategory(root).key,sourceCategory({name:'old',source:'download'}).key);
    assert.ok(matchesSource({name:'درس.pdf',source:'local'},'بارگذاری مستقیم'));
});
