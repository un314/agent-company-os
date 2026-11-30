// fill_all.js - fill every company of a bank-reconciliation RPA page over CDP, then verify.
//
// usage:
//   node fill_all.js plan.json
//   CDP_PORT=9223 node fill_all.js plan.json
//   node fill_all.js <dir-with-per-company-json>
//   CDP_FILE=plan.json node fill_all.js        (alternative to argv)
//
// plan: [{ "company": "...", "a1": n, ..., "a8": n, "code": "..." }, ...]
//   Accepts either a JSON array, a single object, or a directory of *.json (one per company).
//
// what it does, per company:
//   switch #selectCompany -> wait -> fill a1..a8 + #dzCode -> click 保存 ->
//   wait for .el-message == 操作成功
// then it loops again over every company and reads the inputs back, comparing to the plan.
//
// exit codes: 0 all saved and verified | 1 save/verify failure | 2 setup problem
//
// Requires Node >= 22 (global WebSocket). Browser must be started with
//   --remote-debugging-port=<PORT> --remote-allow-origins=*
const fs = require('fs');
const path = require('path');

const BASE = 'http://127.0.0.1:' + (process.env.CDP_PORT || '9223');
const URL_HINT = process.env.CDP_URL_HINT || 'rpaIndex';
const SWITCH_WAIT = Number(process.env.SWITCH_WAIT_MS || 2500);
const SAVE_TIMEOUT = Number(process.env.SAVE_TIMEOUT_MS || 12000);
const KEYS = ['a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7', 'a8'];

function log(...a) { console.log(...a); }

// ---------- plan loading ----------
function loadPlan(p) {
  const st = fs.statSync(p);
  let items = [];
  if (st.isDirectory()) {
    for (const f of fs.readdirSync(p).filter(f => f.toLowerCase().endsWith('.json'))) {
      const v = JSON.parse(fs.readFileSync(path.join(p, f), 'utf8'));
      items.push(Array.isArray(v) ? v : [v]);
      items = items.flat();
    }
  } else {
    const v = JSON.parse(fs.readFileSync(p, 'utf8'));
    items = Array.isArray(v) ? v : [v];
  }
  items = items.filter(o => o && o.company && KEYS.every(k => o[k] !== undefined && o[k] !== null && o[k] !== ''));
  return items;
}

// ---------- CDP ----------
async function findTarget() {
  for (let i = 0; i < 120; i++) {
    try {
      const list = await (await fetch(BASE + '/json/list')).json();
      const hits = list.filter(t => t.type === 'page' && (t.url || '').includes(URL_HINT));
      const t = hits[hits.length - 1];
      if (t) return t;
    } catch (e) { /* port not up yet */ }
    await new Promise(r => setTimeout(r, 1000));
  }
  return null;
}

async function connect(target) {
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.onopen = res;
    ws.onerror = () => rej(new Error('WebSocket failed (did you pass --remote-allow-origins=* ?)'));
  });
  let id = 0;
  const pending = new Map();
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { res, rej } = pending.get(m.id);
      pending.delete(m.id);
      m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
    }
  };
  const send = (method, params) => new Promise((res, rej) => {
    const mid = ++id;
    pending.set(mid, { res, rej });
    ws.send(JSON.stringify({ id: mid, method, params }));
  });
  const evalJs = async js => {
    const r = await send('Runtime.evaluate', { expression: js, returnByValue: true, awaitPromise: true, userGesture: true });
    if (r.exceptionDetails) throw new Error('page JS: ' + JSON.stringify(r.exceptionDetails.exception || r.exceptionDetails));
    return r.result.value;
  };
  return { ws, evalJs };
}

// ---------- page helpers (built as plain JS strings, evaluated in page) ----------
const js_setValue = `(function(sel, val){
  const el = document.querySelector(sel);
  if (!el) return 'MISSING ' + sel;
  const d = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
  d.set.call(el, String(val));
  el.dispatchEvent(new Event('input',  {bubbles: true}));
  el.dispatchEvent(new Event('change', {bubbles: true}));
  return 'OK ' + sel + '=' + el.value;
})`;

const js_switch = company => `(function(name){
  const s = document.getElementById('selectCompany');
  if (!s) return 'NO SELECT';
  const opt = [...s.options].find(o => o.value === name || o.textContent.trim() === name);
  if (!opt) return 'NO OPTION: ' + name + ' | have: ' + [...s.options].map(o => o.textContent.trim()).join(' / ');
  const d = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
  d.set.call(s, opt.value);
  s.dispatchEvent(new Event('input',  {bubbles: true}));
  s.dispatchEvent(new Event('change', {bubbles: true}));
  return 'SWITCHED ' + opt.value;
})(${JSON.stringify(company)})`;

const js_ready = `(function(){
  if (!document.getElementById('selectCompany')) return 'NO SELECT';
  const miss = ['a1','a2','a3','a4','a5','a6','a7','a8'].filter(k => !document.getElementById(''+k));
  if (miss.length) return 'MISSING ' + miss.join(',');
  return 'READY opt=' + [...document.getElementById('selectCompany').options].map(o => o.textContent.trim()).join(' / ');
})()`;

const js_clickSave = `(function(){
  const b = [...document.querySelectorAll('button')].find(x => x.textContent.replace(/\\s/g,'') === '保存');
  if (!b) return 'NO SAVE BUTTON';
  b.click();
  return 'CLICKED';
})()`;

const js_msg = `(function(){
  const els = [...document.querySelectorAll('.el-message, .el-message__content')];
  return els.map(e => (e.textContent || '').trim()).filter(Boolean).join(' | ');
})()`;

const js_read = `(function(){
  const out = { select: (document.getElementById('selectCompany') || {}).value || '' };
  ['a1','a2','a3','a4','a5','a6','a7','a8'].forEach(k => {
    const el = document.getElementById(''+k);
    out[k] = el ? el.value : null;
  });
  const dz = document.getElementById('dzCode');
  out.dzCode = dz ? dz.value : null;
  return out;
})()`;

// patch XHR once: submit field for the check code is a9 (NOT #dzCode, which is display-only).
// Only the first company gets a9 auto-filled by the platform; after a company switch a9 is ''.
// so we inject by company name (bankSimulationDto2.a0) right before the request leaves.
function js_patchXhr(map) {
  return `(function(map){
  const OS = XMLHttpRequest.prototype.send;
  window.__reconLog = window.__reconLog || [];
  if (OS.__reconPatched) { OS.__reconMap = map; return 'REPATCHED n=' + Object.keys(map).length; }
  function patched(body){
    try {
      if (typeof body === 'string' && body.indexOf('bankSimulationDto2') >= 0) {
        const o = JSON.parse(body);
        const dto = o.bankSimulationDto2 || {};
        const nm = dto.a0;
        if (map[nm]) dto.a9 = map[nm];
        window.__reconLog.push(Object.assign({}, dto));   // proof of what was actually submitted
        body = JSON.stringify(o);
      }
    } catch (e) {}
    return OS.apply(this, body === undefined ? arguments : [body]);
  }
  patched.__reconPatched = true; patched.__reconMap = map; patched.__orig = OS;
  XMLHttpRequest.prototype.send = patched;
  return 'PATCHED n=' + Object.keys(map).length;
})(${JSON.stringify(map)})`;
}

const js_lastSubmit = `(window.__reconLog && window.__reconLog.length ? window.__reconLog[window.__reconLog.length-1] : null)`;
const js_resetLog = `(window.__reconLog = [], 'RESET')`;

const sleep = ms => new Promise(r => setTimeout(r, ms));
const fmt = v => Number(v).toFixed(2);

async function waitMessage(ev, timeout) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    const m = (await ev(js_msg)) || '';
    if (m) return m;
    await sleep(250);
  }
  return '';
}

async function waitApplied(ev, plan, timeout) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    const st = await ev(js_ready);
    if (st === 'READY' || st.startsWith('READY')) {
      const cur = await ev(`(document.getElementById('selectCompany')||{}).value || ''`);
      if (cur === plan.company) return true;
    }
    await sleep(500);
  }
  return false;
}

(async () => {
  const planPath = process.argv[2] || process.env.CDP_FILE;
  if (!planPath) { log('usage: node fill_all.js plan.json'); process.exit(2); }
  const plan = loadPlan(planPath);
  if (!plan.length) { log('plan is empty'); process.exit(2); }

  const bad = plan.filter(p => Number(p.a4) !== Number(p.a8));
  if (bad.length) {
    log('ABORT: not balanced -> ' + bad.map(p => p.company + ' a4=' + p.a4 + ' a8=' + p.a8).join(', '));
    process.exit(2);
  }

  const target = await findTarget();
  if (!target) { log('NO TARGET: port ' + BASE + ' has no page containing "' + URL_HINT + '"'); process.exit(2); }
  const { ws, evalJs } = await connect(target);

  // wait for the app
  let ready = '';
  for (let i = 0; i < 120; i++) {
    ready = await evalJs(js_ready).catch(() => '');
    if (ready.startsWith('READY')) break;
    await sleep(1000);
  }
  log('PAGE ' + ready);
  if (!ready.startsWith('READY')) { log('page never became ready'); ws.close(); process.exit(2); }

  const opts = ready.replace(/^READY opt=/, '').split(' / ').map(s => s.trim());
  const missing = plan.map(p => p.company).filter(c => !opts.includes(c));
  if (missing.length) {
    log('ABORT: companies not on page -> ' + missing.join(', ') + ' | page has: ' + opts.join(' / '));
    ws.close(); process.exit(2);
  }

  const codeMap = {};
  plan.forEach(p => { codeMap[p.company] = p.code; });
  log('XHR ' + await evalJs(js_patchXhr(codeMap)));

  let fail = 0;
  for (const p of plan) {
    log('--- fill ' + p.company);
    log('  ' + await evalJs(js_switch(p.company)));
    if (!await waitApplied(evalJs, p, 15000)) { log('  FAIL switch not applied'); fail++; continue; }
    await sleep(SWITCH_WAIT);
    log('  XHR ' + await evalJs(js_patchXhr(codeMap)));   // re-patch: Vue may have reloaded state
    for (const k of KEYS) log('  ' + await evalJs(`${js_setValue}('#${k}', '${fmt(p[k])}')`));
    if (p.code) log('  ' + await evalJs(`${js_setValue}('#dzCode', '${p.code}')`));
    await evalJs(js_resetLog);
    log('  ' + await evalJs(js_clickSave));
    const msg = await waitMessage(evalJs, SAVE_TIMEOUT);
    log('  MSG ' + (msg || '(none)'));
    if (!msg.includes('操作成功')) { fail++; log('  FAIL save not confirmed'); continue; }
    // hard check on the payload that actually left the page (a9 is the real submit field)
    const sub = await evalJs(js_lastSubmit);
    if (!sub) { fail++; log('  FAIL no request seen (XHR patch lost?)'); continue; }
    const d = [];
    if (sub.a0 !== p.company) d.push('a0=' + sub.a0);
    if (p.code && sub.a9 !== p.code) d.push('a9=' + (sub.a9 || '(empty)'));
    for (const k of KEYS) if (Math.abs(Number(sub[k]) - Number(p[k])) > 0.005) d.push(`${k}: sent=${sub[k]} want=${fmt(p[k])}`);
    if (d.length) { fail++; log('  FAIL payload -> ' + d.join('; ')); }
    else log('  OK submitted a9=' + sub.a9);
  }

  log('--- read back (informational; some builds do not reload saved values on switch)');
  for (const p of plan) {
    await evalJs(js_switch(p.company));
    await waitApplied(evalJs, p, 15000);
    await sleep(SWITCH_WAIT);
    const got = await evalJs(js_read);
    const diffs = [];
    for (const k of KEYS) {
      if (Math.abs(Number(got[k]) - Number(p[k])) > 0.005) diffs.push(`${k}: ${got[k]}`);
    }
    if (p.code && got.dzCode !== p.code) diffs.push('dzCode=' + got.dzCode);
    log('  ' + (diffs.length ? 'READBACK differ ' : 'READBACK match ') + p.company + ' ' + (diffs.length ? diffs.join('; ') : ''));
  }

  ws.close();
  log(fail ? `RESULT FAIL (${fail})` : 'RESULT ALL OK');
  process.exit(fail ? 1 : 0);
})().catch(e => { log('ERROR ' + (e && e.stack || e)); process.exit(1); });
