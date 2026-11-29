import {test} from 'node:test';
import assert from 'node:assert/strict';
import {downloadRelativePath,downloadFolderPath,downloadDisplayPath} from './.compiled/downloadPaths.js';
test('hosting root and nested paths map to public URL paths without duplicating public_html',()=>{
    for(const input of ['public_html','public_html/','/public_html/','  public_html/  ','/',''])assert.equal(downloadFolderPath(input),'');
    assert.equal(downloadDisplayPath(''),'public_html/');
    for(const input of ['public_html/2020/','/public_html/2020','2020/'])assert.equal(downloadFolderPath(input),'2020/');
    assert.equal(downloadDisplayPath('2020/'),'public_html/2020/');
    assert.equal(downloadRelativePath('public_html/2020/درس اول.mp4'),'2020/درس اول.mp4');
    assert.equal(downloadRelativePath('2020/lesson.mp4'),'2020/lesson.mp4');
    assert.equal(downloadRelativePath('public_html_archive/file.pdf'),'public_html_archive/file.pdf');
});
test('unsafe input is preserved for authoritative server rejection',()=>{
    assert.equal(downloadRelativePath('public_html/../private'),'../private');
    assert.equal(downloadRelativePath('https://evil.invalid/file.pdf'),'https://evil.invalid/file.pdf');
    assert.equal(downloadRelativePath('public_html/%252e%252e/private'),'%252e%252e/private');
});
