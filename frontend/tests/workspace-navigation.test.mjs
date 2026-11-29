import assert from 'node:assert/strict';
import {test} from 'node:test';
import {adminDestinations, adminHash, adminSectionFromHash, availableDestinations, matchesDiscovery} from './.compiled/workspaceNavigation.js';

test('administrative links round-trip and retain established links', () => {
    for (const item of adminDestinations) {
        assert.equal(adminSectionFromHash(adminHash(item.id)), item.id);
    }
    assert.equal(adminSectionFromHash('#admin-leave'), 'leave');
    assert.equal(adminSectionFromHash('#overview/staff'), 'overview');
    assert.equal(adminSectionFromHash('#notifications'), undefined);
    assert.equal(adminSectionFromHash('#admin/unknown'), undefined);
});

test('administrative discovery is limited to available scopes', () => {
    assert.deepEqual(availableDestinations(adminDestinations).map(item => item.id), ['my-leave']);
    assert.deepEqual(availableDestinations(adminDestinations, {training:'read', attendance:'write'}).map(item => item.id),
        ['attendance','leave','scripts','my-leave']);
});

test('reports permission exposes the overview without retired panel sections', () => {
    const links = availableDestinations(adminDestinations, {reports:'read'});
    assert.deepEqual(links.map(item => item.id), ['overview','my-leave']);
    for (const id of ['audit','sessions','reminders']) {
        assert.equal(adminSectionFromHash('#admin/' + id), undefined);
    }
});

test('search matches Persian and Arabic spellings, digits, and word boundaries', () => {
    assert(matchesDiscovery('تيمي ۱۲', 'آموزش کار تیمی', 'مرحله ١٢'));
    assert(matchesDiscovery('كارت ثبت نام', 'کارت ثبت‌نام'));
    assert(matchesDiscovery('فروش نمونه', 'آموزش فروش نمونه'));
    assert(!matchesDiscovery('فروش پیشرفته', 'آموزش فروش نمونه'));
});
