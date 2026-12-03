import fs from 'node:fs';
import process from 'node:process';
import { chromium } from 'playwright';
import { buildCvExport } from '../src/lib/cvExport.js';
import { buildLetterExport } from '../src/lib/letterExport.js';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const { cv, style, letter } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
let browser;
try { browser = await chromium.launch({ headless: true }); }
catch (error) {
  const executablePath = [process.env.CV_PDF_BROWSER_EXECUTABLE, process.env.CHROME_PATH, process.env.EDGE_PATH,
    'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/usr/bin/chromium', '/usr/bin/google-chrome'].find(p => p && fs.existsSync(p));
  if (!executablePath) throw error;
  browser = await chromium.launch({ executablePath, headless: true });
}
try {
  const page = await browser.newPage();
  await page.route('**/*', route => route.abort());
  await page.setContent(letter !== undefined ? buildLetterExport(letter) : buildCvExport(cv, style), { waitUntil: 'load' });
  await page.pdf({ path: process.argv[2], format: 'A4', printBackground: true, preferCSSPageSize: true });
} finally { await browser.close(); }
