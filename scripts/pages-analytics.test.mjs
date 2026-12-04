// Consent behaviour of the public-site analytics script, against a minimal fake browser.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('./pages-analytics.js', import.meta.url), 'utf8');
const key = 'oslab-analytics:v1';
const disable = 'ga-disable-G-F7CFZGY87C';

function open({ choice, blocked = false, jar = new Set() } = {}) {
  const store = new Map(choice ? [[key, choice]] : []);
  const listeners = {};
  const head = [];
  const body = [];
  const cookieWrites = [];
  const element = (tag) => ({
    tag, children: [], textContent: '', events: {},
    setAttribute(name, value) { this[name] = value; },
    addEventListener(name, run) { this.events[name] = run; },
    append(...nodes) { this.children.push(...nodes); },
    remove() { const at = head.indexOf(this); if (at >= 0) head.splice(at, 1); },
    querySelector() { return this.children.find((node) => node.tag === 'button'); },
    focus() {},
  });
  const window = {};
  const navigator = { onLine: true };
  runInNewContext(source, {
    window, navigator, URL, Date,
    location: { origin: 'https://keyvanarasteh.github.io', hostname: 'keyvanarasteh.github.io', pathname: '/os-lab/', search: '', hash: '' },
    localStorage: {
      getItem: (k) => { if (blocked === 'all') throw new Error('blocked'); return store.get(k) ?? null; },
      setItem: (k, v) => { if (blocked) throw new Error('blocked'); store.set(k, v); },
      removeItem: (k) => { if (blocked === 'locked') throw new Error('blocked'); store.delete(k); },
    },
    document: {
      currentScript: { src: 'https://keyvanarasteh.github.io/os-lab/pages-analytics.js' },
      readyState: 'complete', title: 'OS Lab', documentElement: { lang: 'en' },
      createElement: element,
      head: { append: (node) => head.push(node) },
      body: { append: (...nodes) => body.push(...nodes) },
      get cookie() { return ['oslab_ga=1', 'oslab_ga_X=2', 'other=3', ...jar].join('; '); },
      set cookie(value) {
        cookieWrites.push(value);
        const [pair] = value.split(';');
        if (!pair.startsWith('oslab_declined=')) return;
        if (value.includes('Max-Age=0')) jar.delete('oslab_declined=1');
        else jar.add(pair);
      },
    },
    addEventListener: (name, run) => { listeners[name] = run; },
  });
  const [box] = body;
  const tags = () => head.filter((node) => node.tag === 'script');
  return {
    window, navigator, store, box, tags, cookieWrites,
    views: () => (window.dataLayer ?? []).filter((c) => c[0] === 'event' && c[1] === 'page_view').length,
    status: () => box.children.find((node) => node.role === 'status').textContent,
    click: (label) => box.children.find((node) => node.textContent === label).events.click(),
    emit: (name, event = {}) => listeners[name](event),
    loaded: () => tags()[0].onload(),
    failed: () => tags()[0].onerror(),
    otherTab(value) { store.set(key, value); listeners.storage({ key }); },
  };
}

test('nothing loads before a choice or after declining', () => {
  const page = open();
  assert.equal(page.box.hidden, false);
  assert.equal(page.tags().length, 0);
  page.click('Decline');
  assert.equal(page.tags().length, 0);
  assert.equal(page.window.dataLayer, undefined);
});

test('withdrawing disables a loaded tag and clears only its cookies', () => {
  const page = open({ choice: 'granted' });
  page.loaded();
  assert.equal(page.views(), 1);
  page.click('Decline');
  assert.equal(page.window[disable], true);
  assert.equal(page.tags().length, 0);
  for (const name of ['oslab_ga', 'oslab_ga_X']) {
    const expiry = `${name}=; Max-Age=0; Path=/os-lab/; SameSite=Lax`;
    assert.ok(page.cookieWrites.includes(expiry));
    assert.ok(page.cookieWrites.includes(`${expiry}; Domain=keyvanarasteh.github.io`));
  }
  assert.ok(!page.cookieWrites.some((w) => w.startsWith('other=')));
});

test('allowing again re-enables the tag without counting twice', () => {
  const page = open({ choice: 'granted' });
  page.loaded();
  assert.equal(page.views(), 1);
  page.click('Decline');
  page.click('Allow analytics');
  assert.equal(page.window[disable], false);
  assert.equal(page.views(), 1);
});

test('open tabs follow a choice saved elsewhere', () => {
  const page = open();
  page.otherTab('granted');
  assert.equal(page.box.hidden, true);
  page.loaded();
  assert.equal(page.views(), 1);
  page.otherTab('denied');
  assert.equal(page.window[disable], true);
});

test('a return through history counts again only while allowed', () => {
  const page = open({ choice: 'granted' });
  page.loaded();
  page.emit('pageshow', { persisted: true });
  assert.equal(page.views(), 2);
  page.store.set(key, 'denied');
  page.emit('pageshow', { persisted: true });
  assert.equal(page.views(), 2);
});

test('a failed load is retried and a reconnect re-enables the tag', () => {
  const page = open({ choice: 'granted' });
  page.failed();
  assert.equal(page.tags().length, 0);
  page.emit('online');
  page.loaded();
  page.emit('offline');
  assert.equal(page.window[disable], true);
  page.emit('online');
  assert.equal(page.window[disable], false);
  assert.equal(page.views(), 1);
});

test('a page opened offline is not replayed', () => {
  const page = open();
  page.navigator.onLine = false;
  page.click('Allow analytics');
  page.navigator.onLine = true;
  page.emit('online');
  assert.equal(page.tags().length, 0);
});

test('a decline that cannot be saved still overrides an old grant', () => {
  const page = open({ choice: 'granted', blocked: 'locked' });
  page.loaded();
  page.click('Decline');
  page.emit('pageshow', { persisted: true });
  page.emit('online');
  assert.equal(page.window[disable], true);
  assert.equal(page.views(), 1);
  assert.equal(page.box.hidden, true);
});

test('an unsaved decline holds on later pages and against delayed events', () => {
  const jar = new Set();
  const first = open({ choice: 'granted', blocked: 'locked', jar });
  first.click('Decline');
  first.emit('storage', { key });
  assert.equal(first.window[disable], true);
  const later = open({ choice: 'granted', blocked: 'locked', jar });
  assert.equal(later.tags().length, 0);
  assert.equal(later.box.hidden, true);
  const writable = open({ jar });
  writable.click('Allow analytics');
  assert.equal(jar.size, 0);
  assert.equal(writable.tags().length, 1);
});

test('an unsaved decline does not bring the prompt back', () => {
  const page = open({ choice: 'granted', blocked: 'write' });
  page.click('Decline');
  page.emit('pageshow', { persisted: true });
  assert.equal(page.box.hidden, true);
});

test('blocked storage keeps analytics off and says why', () => {
  const unwritable = open({ blocked: 'write' });
  unwritable.click('Allow analytics');
  assert.equal(unwritable.box.hidden, false);
  assert.match(unwritable.status(), /could not save/);
  assert.equal(unwritable.tags().length, 0);
  unwritable.click('Decline');
  assert.equal(unwritable.box.hidden, true);

  const unreadable = open({ blocked: 'all' });
  assert.equal(unreadable.box.hidden, false);
  assert.match(unreadable.status(), /could not save/);
  assert.equal(unreadable.tags().length, 0);
});
