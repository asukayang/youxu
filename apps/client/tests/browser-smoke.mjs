// Run against a disposable local account. No tracing, screenshots or credential logging.
import { createRequire } from "node:module";
import assert from "node:assert/strict";
const require = createRequire(import.meta.url),
  { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "msedge",
});
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } }),
  errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const title = `前端验证-${crypto.randomUUID().slice(0, 8)}`,
  origin = process.env.YOUXU_TEST_URL || "http://127.0.0.1:18765";
if (new URL(origin).hostname !== "127.0.0.1")
  throw Error("Only loopback targets allowed");
let id, csrf;
try {
  await page.goto(origin);
  await page
    .getByLabel("账号", { exact: true })
    .fill(process.env.TEST_USERNAME || "admin");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.TEST_PASSWORD);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("heading", { name: "工作台", exact: true }).waitFor();
  console.log("PASS login");
  if(process.env.CAPTURE_VISUAL){await page.setViewportSize({width:1536,height:1024});await page.waitForLoadState('networkidle');await page.screenshot({path:'tests/visual/work.png',mask:[page.locator('.message,.proposal,.slot-row,.notice')]})}
  csrf = (await (await page.request.get(origin + "/api/session")).json())
    .csrf_token;
  await page.getByRole("link", { name: "任务", exact: true }).click();
  await page.getByRole("button", { name: "记录任务", exact: true }).click();
  await page.getByLabel("事项名称").fill(title);
  const res = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      new URL(r.url()).pathname === "/api/tasks",
  );
  await page.getByRole("button", { name: "保存任务", exact: true }).click();
  const created = await (await res).json();
  id = created.id;
  assert.ok(id);
  assert.equal(created.remaining_minutes, null);
  await page.getByRole("heading", { name: title, exact: true }).waitFor();
  console.log("PASS title-only creation and detail");
  if(process.env.CAPTURE_VISUAL){await page.mouse.move(0,0);await page.screenshot({path:'tests/visual/tasks.png',mask:[page.locator('.task-row').filter({hasNotText:title})]});assert.ok(await page.evaluate(()=>document.body.scrollWidth===innerWidth))}
  await page.getByRole("button", { name: "编辑", exact: true }).click();
  await page.getByLabel("事项名称").fill(title + "-已修改");
  await page.getByRole("button", { name: "保存任务", exact: true }).click();
  await page
    .getByRole("heading", { name: title + "-已修改", exact: true })
    .waitFor();
  await page.reload();
  await page
    .getByRole("button", { name: new RegExp(title + "-已修改") })
    .click();
  await page
    .getByRole("heading", { name: title + "-已修改", exact: true })
    .waitFor();
  console.log("PASS rename and server readback");
  await page.getByRole("link", { name: "日程", exact: true }).click();
  await page.locator(".fc-timegrid").first().waitFor();
  await page.getByRole("button", { name: "日", exact: true }).click();
  await page.locator(".timeline").waitFor();
  console.log("PASS week and day calendar");
  await page.getByRole("link", { name: "设置", exact: true }).click();
  await page.getByRole("button", { name: "保存偏好" }).waitFor();
  await page.getByRole("button", { name: "模型连接", exact: true }).click();
  await page.getByRole("button", { name: "测试连接" }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("link", { name: "工作台", exact: true }).click();
  await page.getByRole("button", { name: "今日安排" }).click();
  assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  console.log("PASS settings, mobile schedule, no page errors");
} finally {
  if (id && csrf) {
    const url = origin + "/api/tasks/" + id,
      t = await (await page.request.get(url)).json();
    if (t.title?.startsWith(title)) {
      const r = await page.request.delete(url + "?version=" + t.version, {
        headers: { "X-CSRF-Token": csrf, Origin: origin },
      });
      assert.ok(r.ok(), "cleanup failed");
    }
  }
  await browser.close();
}
