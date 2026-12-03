// Run against a loopback Vite preview; no backend, credentials or saved user data.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.YOUXU_TEST_URL || 'http://127.0.0.1:18767';
assert.equal(new URL(origin).hostname, '127.0.0.1');
const browser = await chromium.launch({channel: process.env.BROWSER_CHANNEL || 'msedge'});
try {
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname;
    const json = path.endsWith('/session') ? {username:'layout',csrf_token:'fixture'} : path.endsWith('/preferences') ? {timezone:'Asia/Shanghai',weekdays:[1],windows:[],repeat_minutes:null,repeat_limit:0} : {items:[]};
    return route.fulfill({json});
  });
  await page.goto(origin);
  const nav = page.getByRole('navigation',{name:'主导航'});
  const split = page.getByRole('separator',{orientation:'vertical'});
  const width = async el => Math.round((await el.boundingBox()).width);
  await nav.waitFor(); assert.equal(await split.count(), 2, 'nav and work panel splitters');
  const prefs = new Map();
  for (const [name,selector] of [['工作台','.today'],['任务','.tasks .detail'],['日程','.calendar .detail'],['设置','.settings-nav']]) {
    await nav.getByRole('link',{name,exact:true}).click(); const pane = page.locator(selector); await pane.waitFor();
    const handle = split.nth(1), before = await width(pane), box = await handle.boundingBox();
    const x = box.x + box.width/2, y = box.y + box.height/2;
    await page.mouse.move(x,y); await page.mouse.down(); await page.mouse.move(x+40,y); await page.mouse.up();
    const after = await width(pane); assert.equal(after-before,name==='设置'?40:-40,name+' drag direction');
    await handle.press('ArrowLeft'); assert.ok((await width(pane))!==after);
    const desired = await width(pane); prefs.set(name,desired);
    await page.reload(); await pane.waitFor(); assert.equal(await width(pane),desired,name+' persistence');
  }
  await nav.getByRole('link',{name:'工作台'}).click(); assert.equal(await width(page.locator('.today')),prefs.get('工作台'));
  const dragNav = async x => {
    const box = await split.first().boundingBox(), y = box.y + box.height/2;
    await page.mouse.move(box.x + box.width/2,y); await page.mouse.down();
    await page.mouse.move(x,y,{steps:8}); await page.mouse.up();
  };
  await dragNav(66); assert.ok(await width(nav) <= 68,'drag to icon rail');
  for (const name of ['工作台','任务','日程','设置']) {
    const link = nav.getByRole('link',{name,exact:true});
    assert.equal(await link.getAttribute('title'),name); assert.equal(await link.getAttribute('aria-label'),name);
    assert.ok(await link.locator('svg').isVisible()); assert.equal(await link.innerText(),'');
  }
  await page.reload(); await nav.waitFor(); assert.equal(await nav.getByRole('link').first().innerText(),'');
  await dragNav(220); assert.equal(await nav.getByRole('link').first().innerText(),'工作台');
  await split.first().press('End'); assert.equal(await width(nav),Number(await split.first().getAttribute('aria-valuemax')));
  await split.first().press('Home'); assert.equal(await width(nav),Number(await split.first().getAttribute('aria-valuemin')));
  await page.getByRole('button',{name:'隐藏主导航'}).click(); assert.equal(await nav.count(),0);
  await page.reload(); const restore = page.getByRole('button',{name:'显示主导航'}); await restore.waitFor(); assert.equal(await split.count(),1);
  for (const w of [390,720]) {
    await page.setViewportSize({width:w,height:844}); await nav.waitFor(); assert.equal(await split.count(),0);
    for (const name of ['任务','日程','设置','工作台']) {
      await nav.getByRole('link',{name,exact:true}).click(); assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),name+' mobile overflow');
    }
  }
  await page.setViewportSize({width:721,height:900}); await restore.click(); await nav.waitFor();
  await split.first().press('End'); await split.nth(1).press('End');
  assert.ok((await width(page.locator('.chat-pane')))>=320); assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]); console.log('PASS: four routes, pointer + keyboard, limits, persistent sizes and hide/restore, 390/720/721px');
} finally { await browser.close(); }
