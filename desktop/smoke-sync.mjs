// Integration test: attaches only to the owned desktop WebView from smoke-sync.ps1.
// The browser runs in a fresh context. No traces, credential logging or screenshots.
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import assert from 'node:assert/strict';
const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE || 'playwright');
const host='http://127.0.0.1:18765', pw=process.env.TEST_PASSWORD;
assert(pw && /^\d+$/.test(process.env.DESKTOP_TEST_PORT));
const attach=await chromium.connectOverCDP(`http://127.0.0.1:${process.env.DESKTOP_TEST_PORT}`);
const dp=attach.contexts()[0].pages().find(p=> /^https?:\/\/tauri\.localhost\//.test(p.url()));
assert(dp,'Expected bundled Tauri origin');
const browser=await chromium.launch({channel:'msedge'}), web=await browser.newPage();
let id,csrf,desktopLogin=false; const title='桌面互通验证-'+randomUUID(), renamed=title+'-网页改名';
const native=(method,path,body=null)=>dp.evaluate(async({method,path,body})=>window.__TAURI__.core.invoke('api_request',{method,path,body}),{method,path,body});
async function signIn(p){await p.getByLabel('账号',{exact:true}).fill('admin');await p.getByLabel('密码',{exact:true}).fill(pw);await p.getByRole('button',{name:'登录',exact:true}).click();await p.getByRole('heading',{name:'工作台',exact:true}).waitFor()}
try {
  // Never overwrite a pre-existing user's native session.
  assert.equal((await native('GET','/api/session')).status,401);
  await signIn(dp); desktopLogin=true;
  assert.equal((await native('GET','/api/session')).body.username,'admin');
  await web.goto(host); await signIn(web); csrf=(await (await web.request.get(host+'/api/session')).json()).csrf_token;
  await dp.getByRole('link',{name:'任务',exact:true}).click();await dp.getByRole('button',{name:'记录任务',exact:true}).click();await dp.getByLabel('事项名称').fill(title);await dp.getByRole('button',{name:'保存任务',exact:true}).click();await dp.getByRole('heading',{name:title,exact:true}).waitFor();
  const own=(await (await web.request.get(host+'/api/tasks')).json()).items.find(t=>t.title===title);assert(own);id=own.id;
  await web.reload();await web.getByRole('link',{name:'任务',exact:true}).click();await web.getByText(title,{exact:true}).first().click();await web.getByRole('button',{name:'编辑',exact:true}).click();await web.getByLabel('事项名称').fill(renamed);await web.getByRole('button',{name:'保存任务',exact:true}).click();await web.getByRole('heading',{name:renamed,exact:true}).waitFor();
  await dp.reload();await dp.getByText(renamed,{exact:true}).first().waitFor(); const record=(await native('GET','/api/tasks/'+id)).body; assert.equal(record.title,renamed); console.log('PASS real desktop login/create -> separate Edge login/read/rename -> desktop reload/read version '+record.version);
  // Observe the real WebView IPC promise, without faking a response or sending a notification ourselves.
  const receipts=new Map();dp.on('response', async r=>{if(!r.url().endsWith('/notify_reminder'))return; try {const args=r.request().postDataJSON(); if(args?.id && args.body?.includes(title)) receipts.set(args.id,[args.id,(await r.headerValue('tauri-response'))??String(r.status())]);} catch {} });
  const due=await native('PATCH','/api/tasks/'+id,{version:record.version,due_at:new Date(Date.now()+7000).toISOString()});assert.equal(due.status,200);
  execFileSync('powershell.exe',['-NoProfile','-File', new URL('./hide-test-window.ps1',import.meta.url).pathname.replace(/^\/(\w:)/,'$1')],{stdio:'inherit'});
  let notice,receipt,inWindows=false;const deadline=Date.now()+140000;while(Date.now()<deadline){await new Promise(r=>setTimeout(r,1800));const items=(await (await web.request.get(host+'/api/notifications')).json()).items;notice=items.find(n=>n.task_id===id);if(notice){receipt=receipts.get(notice.id);inWindows=execFileSync('powershell.exe',['-NoProfile','-File',new URL('./test-toast-history.ps1',import.meta.url).pathname.replace(/^\/(\w:)/,'$1'),renamed],{encoding:'utf8'}).trim()==='matched';if(inWindows)break;}}
  console.log('Hidden desktop: server notice='+Boolean(notice)+', native notify reply='+String(receipt?.[1]??'not observed')+', exact title in Windows notification history='+inWindows+'; banner visibility not inferred.');assert(notice && receipt?.[1]==='ok' && inWindows);
} finally {
  if(csrf){if(!id){id=(await (await web.request.get(host+'/api/tasks')).json()).items.find(t=>t.title===title||t.title===renamed)?.id;}if(id){const rec=await(await web.request.get(host+'/api/tasks/'+id)).json();assert([title,renamed].includes(rec.title));const del=await web.request.delete(host+'/api/tasks/'+id+'?version='+rec.version,{headers:{'X-CSRF-Token':csrf}});assert(del.ok());console.log('PASS removed exactly the generated test task');} await web.request.delete(host+'/api/session',{headers:{'X-CSRF-Token':csrf}});}
  if(desktopLogin){const r=await native('DELETE','/api/session');assert.equal(r.status,200);assert.equal((await native('GET','/api/session')).status,401);}
  await browser.close();await attach.close();
}
