'use strict';
// Offline: a synthetic card in local Chromium. Never opens ippure.com.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {exportCard} = require('../tools/download_ippure.js');
const {chromium} = require('playwright');

const IP = '203.0.113.7';
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ippure-tests-'));
let browser;
test.before(async () => {
  browser = await chromium.launch({
    executablePath: process.env.CHECKPLACE_CHROMIUM || '/usr/bin/chromium',
    args: ['--no-sandbox', '--disable-dev-shm-usage'],
  });
});
test.after(async () => {
  if (browser) await browser.close();
  fs.rmSync(dir, {recursive: true, force: true});
});

async function run(name, {ip = IP, score = '40% 中性', hide, camera = ''}) {
  const context = await browser.newContext({acceptDownloads: true});
  // Shorten the production waits so the refusal cases finish quickly.
  const page = await context.newPage();
  const wait = page.waitForFunction.bind(page);
  page.waitForFunction = (fn, arg, options) => wait(fn, arg, {...options, timeout: 1000});
  let requests = 0;
  await context.route('**/*', route => {requests++; return route.abort();});
  const outdir = path.join(dir, name);
  fs.mkdirSync(outdir);
  try {
    await page.setContent(`<div class="iptable-container"><p id="ip">${ip}</p><p>IPPure系数</p>
      <span class="colormap-indicator-value">${score}</span></div>
      <button class="screenshot-btn" id="hide"><svg class="lucide lucide-eye" width="20" height="20"></svg></button>
      <button class="screenshot-btn" id="camera"><svg class="lucide lucide-camera" width="20" height="20"></svg></button>`);
    await page.evaluate(({hide, camera}) => {
      const ip = document.querySelector('#ip');
      const icon = document.querySelector('#hide svg');
      document.querySelector('#hide').onclick = () => new Function('ip', 'icon', hide)(ip, icon);
      document.querySelector('#camera').onclick = async () => {
        await new Function('ip', `return (async () => {${camera}})()`)(ip);
        const canvas = document.createElement('canvas'); canvas.width = canvas.height = 20;
        const link = document.createElement('a');
        link.href = canvas.toDataURL('image/png'); link.download = 'IPPure-203.0.113.7.png';
        document.body.appendChild(link); link.click();
      };
    }, {hide, camera});
    const out = await exportCard(page, IP, outdir);
    assert.equal(requests, 0);
    return {out, outdir};
  } catch (error) {
    assert.deepEqual(fs.readdirSync(outdir), [], 'a refused export must leave no image');
    throw error;
  } finally {await context.close();}
}

test('masked card is exported without the IP in its filename', async () => {
  for (const [name, hide] of [
    ['masked', "ip.textContent = '203.0.*.*'"],
    ['icon', "ip.textContent = '已隐藏'; icon.setAttribute('class', 'lucide lucide-eye-off')"],
  ]) {
    const {out, outdir} = await run(name, {hide});
    assert.deepEqual(fs.readdirSync(outdir), ['ippure.png']);
    assert.equal(fs.readFileSync(out).subarray(1, 4).toString(), 'PNG');
  }
});
test('nothing is exported when hiding is not confirmed', async () => {
  await assert.rejects(run('noop', {hide: ''}));
  await assert.rejects(run('icon-only', {hide: "icon.setAttribute('class', 'lucide lucide-eye-off')"}));
  await assert.rejects(run('emptied', {hide: "ip.closest('.iptable-container').textContent = ''"}));
  await assert.rejects(run('vanished', {hide: "ip.textContent = ''"}));
});
test('wrong target or unfinished score is refused before hiding', async () => {
  const hide = "ip.textContent = '203.0.*.*'";
  await assert.rejects(run('longer-ip', {ip: '203.0.113.70', hide}));
  await assert.rejects(run('no-score', {score: '--', hide}));
  await assert.rejects(run('loading', {score: 'Loading...', hide}));
});
test('IP reappearing during the export is refused even if hidden again', async () => {
  await assert.rejects(run('flash', {hide: "ip.textContent = '203.0.*.*'",
    camera: `ip.textContent = '${IP}'; await new Promise(r => setTimeout(r, 50)); ip.textContent = '203.0.*.*';`}), /not verified/);
});
