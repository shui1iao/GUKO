#!/usr/bin/env node
const fs = require('fs');
const path = require('path');
const { isIPv4 } = require('node:net');

function arg(name, fallback = '') {
  const i = process.argv.indexOf(`--${name}`);
  if (i >= 0 && process.argv[i + 1]) return process.argv[i + 1];
  return fallback;
}

// Runs inside the page, so it must stay self-contained. Before hiding: the card
// is visible, has a real score and shows the queried IP as an exact token (not
// 203.0.113.7 inside 203.0.113.70). After hiding: same score, positive evidence
// of masking, and no card shows the IP. A vanished or empty card is not masked.
function cardState({ip, hidden, remember, guard}) {
  const shown = () => [...document.querySelectorAll('.iptable-container')]
    .some(item => item.innerText.replace(/\s/g, '').includes(ip));
  const card = document.querySelector('.iptable-container');
  if (!card || !card.checkVisibility({visibilityProperty: true, opacityProperty: true})) return false;
  const text = card.innerText;
  const score = card.querySelector('.colormap-indicator-value')?.innerText?.trim() || '';
  if (!/IPPure\s*系数/i.test(text) || /loading\.\.\.|加载中|查询中/i.test(text) ||
      !/^(?:100(?:\.0+)?|\d{1,2}(?:\.\d+)?)\s*[%％]/.test(score)) return false;
  if (!hidden) {
    const addresses = text.match(/(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d./])/g) || [];
    if (!addresses.includes(ip)) return false;
    if (remember) window.__gukoCard = {score, exposed: false};
    return true;
  }
  const state = window.__gukoCard;
  if (!state || state.exposed || score !== state.score || shown()) return false;
  const toggled = document.querySelector(
    'button.screenshot-btn svg.lucide-eye-off, button.screenshot-btn svg.lucide-eye-closed');
  const masked = (text.match(/(?:[\d*•●xX]+\.){3}[\d*•●xX]+/g) || []).some(item => /[*•●xX]/.test(item));
  if (!toggled && !masked) return false;
  if (guard) {
    // The camera may legitimately touch the DOM, but the IP reappearing at any
    // point during the export makes the image untrusted, even if it goes again.
    new MutationObserver(() => {if (shown()) state.exposed = true;})
      .observe(document.body, {subtree: true, childList: true, characterData: true});
  }
  return true;
}

async function exportCard(page, ip, outdir) {
  await page.waitForFunction(cardState, {ip}, {timeout: 20000});
  // Linux headless Chrome doesn't have PingFang/SF Pro. After Playwright deps are installed,
  // fallback font metrics can make the IPPure score badge wrap (e.g. "40%\n中性").
  // Keep the official camera export path, but stabilize fonts/nowrap inside the exported card.
  await page.addStyleTag({ content: `
    .iptable-container, .iptable-container * {
      font-family: "Noto Sans CJK SC", "Noto Sans SC", "Microsoft YaHei", "PingFang SC", Arial, sans-serif !important;
    }
    .iptable-container .font-mono {
      font-family: "DejaVu Sans Mono", "Noto Sans Mono CJK SC", monospace !important;
    }
    .iptable-container .colormap-indicator-value {
      white-space: nowrap !important;
      min-width: max-content !important;
    }
  ` });

  // Wait for web fonts/layout to settle so the export captures the stabilized layout.
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });

  const buttons = page.locator('button.screenshot-btn');
  const hide = buttons.filter({has: page.locator('svg.lucide-eye')}).first();
  const camera = buttons.filter({has: page.locator('svg.lucide-camera')}).first();
  if (!await hide.count() || !await camera.count() ||
      !await page.evaluate(cardState, {ip, remember: true})) throw new Error('IPPure card is not ready');
  await hide.click({timeout: 10000});
  await page.waitForFunction(cardState, {ip, hidden: true}, {timeout: 5000});
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  if (!await page.evaluate(cardState, {ip, hidden: true, guard: true})) throw new Error('IPPure mask not confirmed');
  const [download] = await Promise.all([
    page.waitForEvent('download', {timeout: 30000}),
    camera.click({timeout: 10000}),
  ]);
  if (await download.failure() || !await page.evaluate(cardState, {ip, hidden: true})) {
    throw new Error('IPPure export was not verified');
  }
  // Never use a suggested filename containing the queried IP. The caller also
  // verifies and fully decodes the PNG before archiving or delivering it.
  const out = path.join(outdir, 'ippure.png');
  await download.saveAs(out);
  return out;
}

async function main() {
  const ip = arg('ip') || process.argv[2];
  if (!isIPv4(ip)) throw new Error('Usage: download_ippure.js --ip <IPv4> [--outdir <dir>]');
  const { chromium } = require('playwright');
  const outdir = arg('outdir', '/data/tmp/ippure-downloads');
  fs.mkdirSync(outdir, { recursive: true });

  const candidates = [
    process.env.CHROMIUM_PATH,
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
  ].filter(Boolean);
  const launchOptions = { headless: true, args: ['--no-sandbox'] };
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      launchOptions.executablePath = candidate;
      break;
    }
  }
  const browser = await chromium.launch(launchOptions);
  try {
  const context = await browser.newContext({
    acceptDownloads: true,
    viewport: { width: 1440, height: 1200 },
    deviceScaleFactor: 1,
    locale: 'zh-CN',
    userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
  });

  const page = await context.newPage();
  await page.route('**/*', route => {
    const url = route.request().url();
    if (
      // IPPure first probes the visitor's own IPv6 before rendering the queried card.
      // On a host with an IPv6 route but no working IPv6 egress this request hangs and
      // the card never appears; the visitor IPv6 is irrelevant to the queried IP.
      url.startsWith('https://ipv6.icanhazip.com/') ||
      url.includes('/cdn-cgi/rum') ||
      url.includes('/cdn-cgi/speculation') ||
      url.includes('cloudflareinsights.com') ||
      url.includes('/api/ads') ||
      url.includes('marker-icon.png') ||
      url.includes('marker-shadow.png')
    ) return route.abort().catch(() => {});
    return route.continue().catch(() => {});
  });

  const url = `https://ippure.com/?ip=${encodeURIComponent(ip)}`;
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 });
  await page.waitForSelector('.iptable-container', { state: 'visible', timeout: 45000 });
  await page.waitForSelector('button.screenshot-btn svg.lucide-camera', { state: 'visible', timeout: 45000 });

  const out = await exportCard(page, ip, outdir);
  console.log(`IPPURE_VERIFIED=${ip}`);
  console.log(out);
  } finally {
    await browser.close().catch(() => {});
  }
}

module.exports = {cardState, exportCard};
if (require.main === module) main().catch(() => {
  // Avoid exposing the queried IP or page contents in errors returned to chats.
  console.error('IPPure card, mask or download verification failed');
  process.exitCode = 1;
});
