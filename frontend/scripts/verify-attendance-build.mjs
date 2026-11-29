import { readFile, readdir } from 'node:fs/promises';
import vm from 'node:vm';
import { resolve } from 'node:path';

const dist = resolve(process.argv[2] ?? 'dist');
const html = await readFile(resolve(dist, 'index.html'), 'utf8');
const entry = html.match(/<script\b[^>]*\bsrc="\/(assets\/index-[\w-]+\.js)"/)?.[1];
if (!entry) throw new Error('The frontend HTML does not reference a built JavaScript entry.');

if (!vm.SourceTextModule) throw new Error('Run this check with node --experimental-vm-modules.');
const assets = resolve(dist, 'assets');
for (const file of await readdir(assets)) {
    if (!file.endsWith('.js')) continue;
    const source = await readFile(resolve(assets, file), 'utf8');
    try {
        new vm.SourceTextModule(source, { identifier: file });
    } catch (error) {
        throw new Error(`Invalid JavaScript in ${file}. ${error.message}`, { cause: error });
    }
}

const bundle = await readFile(resolve(dist, entry), 'utf8');
for (const feature of ['حضور و غیاب', 'مدیریت حضور و غیاب', '/api/admin/attendance/', 'policy/']) {
    if (!bundle.includes(feature)) {
        throw new Error(`Attendance is missing from the frontend entry (${feature}). Rebuild from the current workspace before deploying.`);
    }
}
console.log(`Attendance navigation and panel verified in ${entry}.`);
