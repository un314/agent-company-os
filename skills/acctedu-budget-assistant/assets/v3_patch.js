/* 智慧云作业助手 v3 · 合并扩展
 * 在 v2.1 书签助手基础上增加：
 * 1) SpreadJS 画布表格读取/写入（iframe[id^=b-] / GC.Spread.Sheets）
 * 2) 18 类预算表识别与规则推导（与本地版同一套口径）
 * 3) 任务弹窗自动打开、读写回读、保存提交
 * 4) 独立悬浮入口，不影响原面板
 */
(function () {
  if (window.__V3__) return;
  var VERSION = '3.0.0';

  function norm(s) {
    return String(s == null ? '' : s).replace(/\s+/g, '').replace(/[：:（）()\-—_、，,]/g, '').toLowerCase();
  }
  function num(v) {
    if (v == null || v === '') return null;
    if (typeof v === 'number') return isFinite(v) ? v : null;
    var x = parseFloat(String(v).replace(/[,￥¥%]/g, ''));
    return isFinite(x) ? x : null;
  }
  function fmt(v) { return Math.abs(v - Math.round(v)) < 1e-7 ? String(Math.round(v)) : String(Math.round(v * 100) / 100); }
  function round2(v) { return Math.round(v * 100) / 100; }

  /* ---------- 账户数据 ---------- */
  function series(raw) {
    var a = new Array(12);
    for (var i = 0; i < 12; i++) a[i] = 0;
    if (raw == null) return a;
    if (typeof raw === 'number' || typeof raw === 'string') {
      var sv = num(raw);
      if (sv != null) { for (var q = 0; q < 12; q++) a[q] = sv; }
      return a;
    }
    if (Object.prototype.toString.call(raw) === '[object Array]') {
      for (var k = 0; k < 12 && k < raw.length; k++) a[k] = num(raw[k]) || 0;
      return a;
    }
    if (typeof raw === 'object') {
      for (var m = 0; m < 12; m++) a[m] = num(raw[(m + 1) + '月']) || 0;
    }
    return a;
  }
  function constSeries(v) { var a = new Array(12); for (var i = 0; i < 12; i++) a[i] = v || 0; return a; }
  function dictSeries(o) {
    var r = {};
    if (!o) return r;
    Object.keys(o).forEach(function (k) { r[k] = series(o[k]); });
    return r;
  }
  function parseAccount(o) {
    var a = {};
    a.name = o['账户名称'] || '账户';
    var tax = o['税率'] || {};
    a.vat = num(tax['增值税']); if (a.vat == null) a.vat = 0.13;
    a.city = num(tax['城建']); if (a.city == null) a.city = 0.07;
    a.edu = num(tax['教育']); if (a.edu == null) a.edu = 0.03;
    a.localEdu = num(tax['地方教育']); if (a.localEdu == null) a.localEdu = 0.02;
    a.incomeTax = num(tax['所得税']); if (a.incomeTax == null) a.incomeTax = 0.25;
    a.products = (o['产品'] || []).map(function (p) {
      var x = {};
      x.name = p['名称'] || '';
      x.price = num(p['单价']) || 0;
      x.unitLabor = num(p['单位人工']) || 0;
      x.unitVarMfg = num(p['单位变动制造费用']) || 0;
      x.norms = {};
      var nn = p['单位材料'] || {};
      Object.keys(nn).forEach(function (k) { x.norms[k] = num(nn[k]) || 0; });
      x.openingQty = num(p['期初存货']) || 0;
      x.openingValue = num(p['期初存货金额']) || 0;
      x.volumes = series(p['销量']);
      x.endQty = p['期末存货'] == null ? null : series(p['期末存货']);
      return x;
    });
    a.materials = (o['材料'] || []).map(function (m) {
      return {
        name: m['名称'] || '',
        price: num(m['单价']) || 0,
        openingQty: num(m['期初库存']) || 0,
        endQty: m['期末库存'] == null ? null : series(m['期末库存'])
      };
    });
    a.finishedRatio = num(o['产成品期末比例']); if (a.finishedRatio == null) a.finishedRatio = 0.1;
    a.materialRatio = num(o['材料期末比例']); if (a.materialRatio == null) a.materialRatio = 0.1;
    a.collectRatio = num(o['回款比例']); if (a.collectRatio == null) a.collectRatio = 0.7;
    a.arRatio = num(o['应收账款比例']); if (a.arRatio == null) a.arRatio = 0.3;
    a.payTerms = [0.6, 0.2, 0.2];
    if (o['付款比例'] && o['付款比例'].length === 3) a.payTerms = o['付款比例'].map(function (x) { return num(x) || 0; });
    a.fixedMfg = dictSeries(o['固定制造费用']);
    a.fixedSell = dictSeries(o['固定销售费用']);
    a.admin = dictSeries(o['管理费用']);
    a.sellRates = {};
    var sr = o['变动销售费用率'] || {};
    Object.keys(sr).forEach(function (k) { a.sellRates[k] = num(sr[k]) || 0; });
    a.headcount = dictSeries(o['人数']);
    var dep = o['折旧摊销'] || {};
    a.depMfg = num(dep['制造费用折旧']) || 0;
    a.depSell = num(dep['销售费用折旧']) || 0;
    a.depAdmin = num(dep['管理费用折旧']) || 0;
    a.amort = num(dep['无形资产摊销']) || 0;
    var op = o['期初余额'] || {};
    a.cash0 = num(op['现金']) || 0;
    a.ar0 = num(op['应收账款']) || 0;
    a.ap0 = num(op['应付账款']) || 0;
    a.tax0 = num(op['应交税费']) || 0;
    a.loan0 = num(op['短期借款']) || 0;
    a.fixed0 = num(op['固定资产原值']) || 0;
    a.accum0 = num(op['累计折旧']) || 0;
    a.intangible0 = num(op['无形资产']) || 0;
    a.retained0 = num(op['留存收益']) || 0;
    a.capital = num(op['实收资本']) || 0;
    a.otherInv = num(op['持有至到期投资']) || 0;
    var f = o['融资'] || {};
    a.loan = num(f['借款余额']) || 0;
    a.loanRate = num(f['年利率']) || 0;
    a.financing = dictSeries(o['筹资现金流']);
    a.investments = (o['投资'] || []).map(function (x) {
      return { name: x['项目'] || '', amount: num(x['金额']) || 0, month: (num(x['月份']) || 1) - 1 };
    });
    a.dividend = num(o['预分股利']) || 0;
    a.dividendMonth = (num(o['股利支付月份']) || 6) - 1;
    return a;
  }

  /* ---------- 预算模型（与本地版口径一致） ---------- */
  function compute(a) {
    var c = { a: a, PS: {}, MS: {}, revenue: constSeries(0), revenueTax: constSeries(0), collect: constSeries(0),
      matPay: constSeries(0), labor: constSeries(0), varMfg: constSeries(0), fixedMfg: constSeries(0), mfgCash: constSeries(0),
      varSell: constSeries(0), fixedSell: constSeries(0), sellCash: constSeries(0), adminTotal: constSeries(0), adminCash: constSeries(0),
      interest: constSeries(0), outputVat: constSeries(0), inputVat: constSeries(0), vatPay: constSeries(0), surcharge: constSeries(0),
      taxCash: constSeries(0), capex: constSeries(0), financeIn: constSeries(0), dividendCash: constSeries(0), incomeTaxCash: constSeries(0),
      cashBegin: constSeries(0), cashEnd: constSeries(0) };
    var m, k;
    a.products.forEach(function (p) {
      var ps = { name: p.name, price: p.price, unitLabor: p.unitLabor, unitVarMfg: p.unitVarMfg, norms: p.norms,
        qty: constSeries(0), rev: constSeries(0), revTax: constSeries(0), collect: constSeries(0),
        beginInv: constSeries(0), endInv: constSeries(0), prodQty: constSeries(0), salesCost: constSeries(0), endValue: constSeries(0) };
      var um = 0;
      a.materials.forEach(function (mt) { um += (p.norms[mt.name] || 0) * mt.price; });
      ps.unitMat = um; ps.unitCost = um + p.unitLabor + p.unitVarMfg;
      for (m = 0; m < 12; m++) {
        ps.qty[m] = p.volumes[m];
        ps.rev[m] = ps.qty[m] * ps.price;
        ps.revTax[m] = ps.rev[m] * (1 + a.vat);
        ps.collect[m] = ps.revTax[m] * a.collectRatio;
        if (m > 0) ps.collect[m] += ps.revTax[m - 1] * a.arRatio;
        c.revenue[m] += ps.rev[m]; c.revenueTax[m] += ps.revTax[m]; c.collect[m] += ps.collect[m];
      }
      c.PS[p.name] = ps;
    });
    c.collect[0] += a.ar0;
    a.products.forEach(function (p) {
      var ps = c.PS[p.name];
      for (m = 0; m < 12; m++) {
        if (p.endQty) ps.endInv[m] = p.endQty[m];
        else ps.endInv[m] = (m + 1 < 12 ? ps.qty[m + 1] : ps.qty[m]) * a.finishedRatio;
        ps.beginInv[m] = m === 0 ? p.openingQty : ps.endInv[m - 1];
        ps.prodQty[m] = ps.qty[m] + ps.endInv[m] - ps.beginInv[m];
        ps.salesCost[m] = ps.qty[m] * ps.unitCost;
        ps.endValue[m] = ps.endInv[m] * ps.unitCost;
      }
      var diff = p.openingValue - p.openingQty * ps.unitCost;
      if (Math.abs(diff) > 1e-6) {
        var tot = 0;
        for (m = 0; m < 12; m++) tot += ps.qty[m];
        if (tot > 0) for (m = 0; m < 12; m++) ps.salesCost[m] += diff * ps.qty[m] / tot;
      }
    });
    a.materials.forEach(function (mt) {
      var ms = { name: mt.name, price: mt.price, cons: constSeries(0), beginQty: constSeries(0), endQty: constSeries(0),
        purchase: constSeries(0), amount: constSeries(0), inputTax: constSeries(0), gross: constSeries(0), pay: constSeries(0), apEnd: constSeries(0) };
      for (m = 0; m < 12; m++) {
        var cons = 0;
        a.products.forEach(function (p) { cons += c.PS[p.name].prodQty[m] * (p.norms[mt.name] || 0); });
        ms.cons[m] = cons;
      }
      for (m = 0; m < 12; m++) {
        if (mt.endQty) ms.endQty[m] = mt.endQty[m];
        else ms.endQty[m] = (m + 1 < 12 ? ms.cons[m + 1] : ms.cons[m]) * a.materialRatio;
        ms.beginQty[m] = m === 0 ? mt.openingQty : ms.endQty[m - 1];
        ms.purchase[m] = ms.cons[m] + ms.endQty[m] - ms.beginQty[m];
        ms.amount[m] = ms.purchase[m] * mt.price;
        ms.inputTax[m] = ms.amount[m] * a.vat;
        ms.gross[m] = ms.amount[m] + ms.inputTax[m];
      }
      for (m = 0; m < 12; m++) {
        var pay = ms.gross[m] * a.payTerms[0];
        if (m >= 1) pay += ms.gross[m - 1] * a.payTerms[1];
        if (m >= 2) pay += ms.gross[m - 2] * a.payTerms[2];
        ms.pay[m] = pay;
        var ap = 0;
        for (k = 0; k <= m; k++) ap += ms.gross[k] - ms.pay[k];
        ms.apEnd[m] = ap;
        c.matPay[m] += pay;
      }
      c.MS[mt.name] = ms;
    });
    c.matPay[0] += a.ap0;
    a.products.forEach(function (p) {
      var ps = c.PS[p.name];
      for (m = 0; m < 12; m++) { c.labor[m] += ps.prodQty[m] * p.unitLabor; c.varMfg[m] += ps.prodQty[m] * p.unitVarMfg; }
    });
    for (m = 0; m < 12; m++) {
      var fm = 0; Object.keys(a.fixedMfg).forEach(function (k2) { fm += a.fixedMfg[k2][m]; });
      c.fixedMfg[m] = fm; c.mfgCash[m] = c.varMfg[m] + fm - a.depMfg;
      var vs = 0; Object.keys(a.sellRates).forEach(function (k2) { vs += c.revenue[m] * a.sellRates[k2]; }); c.varSell[m] = vs;
      var fs = 0; Object.keys(a.fixedSell).forEach(function (k2) { fs += a.fixedSell[k2][m]; }); c.fixedSell[m] = fs; c.sellCash[m] = vs + fs - a.depSell;
      var ad = 0; Object.keys(a.admin).forEach(function (k2) { ad += a.admin[k2][m]; }); c.adminTotal[m] = ad; c.adminCash[m] = ad - a.depAdmin - a.amort;
      c.interest[m] = a.loan * a.loanRate / 12;
    }
    for (m = 0; m < 12; m++) {
      c.outputVat[m] = c.revenue[m] * a.vat;
      var inp = 0; Object.keys(c.MS).forEach(function (k2) { inp += c.MS[k2].amount[m] * a.vat; });
      c.inputVat[m] = inp; c.vatPay[m] = c.outputVat[m] - inp;
      c.surcharge[m] = round2(c.vatPay[m] * a.city) + round2(c.vatPay[m] * a.edu) + round2(c.vatPay[m] * a.localEdu);
      c.taxCash[m] = m === 0 ? a.tax0 : c.vatPay[m - 1] + c.surcharge[m - 1];
    }
    a.investments.forEach(function (x) { if (x.month >= 0 && x.month < 12) c.capex[x.month] += x.amount; });
    Object.keys(a.financing).forEach(function (k2) {
      for (m = 0; m < 12; m++) c.financeIn[m] += (k2.indexOf('还款') >= 0 ? -1 : 1) * a.financing[k2][m];
    });
    c.totalRevenue = 0; c.totalSalesCost = 0; c.totalVarSell = 0; c.totalSurcharge = 0;
    c.totalFixedMfg = 0; c.totalFixedSell = 0; c.totalAdmin = 0; c.totalInterest = 0;
    for (m = 0; m < 12; m++) {
      c.totalRevenue += c.revenue[m];
      Object.keys(c.PS).forEach(function (k2) { c.totalSalesCost += c.PS[k2].salesCost[m]; });
      c.totalVarSell += c.varSell[m]; c.totalSurcharge += c.surcharge[m]; c.totalFixedMfg += c.fixedMfg[m];
      c.totalFixedSell += c.fixedSell[m]; c.totalAdmin += c.adminTotal[m]; c.totalInterest += c.interest[m];
    }
    c.contribution = c.totalRevenue - c.totalSalesCost - c.totalVarSell - c.totalSurcharge;
    c.operating = c.contribution - c.totalFixedMfg - c.totalFixedSell - c.totalAdmin - c.totalInterest;
    c.incomeTax = c.operating > 0 ? c.operating * a.incomeTax : 0;
    c.netProfit = c.operating - c.incomeTax;
    for (m = 0; m < 12; m++) c.dividendCash[m] = m === a.dividendMonth ? a.dividend : 0;
    c.incomeTaxCash[11] = c.incomeTax;
    for (m = 0; m < 12; m++) {
      c.cashBegin[m] = m === 0 ? a.cash0 : c.cashEnd[m - 1];
      c.cashEnd[m] = c.cashBegin[m] + c.collect[m] - c.matPay[m] - c.labor[m] - c.mfgCash[m] - c.sellCash[m] - c.adminCash[m]
        - c.taxCash[m] - c.interest[m] - c.incomeTaxCash[m] + c.financeIn[m] - c.capex[m] - c.dividendCash[m];
    }
    c.AR = c.revenueTax[11] * a.arRatio;
    c.RM = 0; Object.keys(c.MS).forEach(function (k2) { c.RM += c.MS[k2].endQty[11] * c.MS[k2].price; });
    c.FG = 0; Object.keys(c.PS).forEach(function (k2) { c.FG += c.PS[k2].endInv[11] * c.PS[k2].unitCost; });
    var capexTotal = 0; for (m = 0; m < 12; m++) capexTotal += c.capex[m];
    c.fixedOriginal = a.fixed0 + capexTotal;
    c.accumDep = a.accum0 + (a.depMfg + a.depSell + a.depAdmin) * 12;
    c.netFixed = c.fixedOriginal - c.accumDep;
    c.intangible = a.intangible0 - a.amort * 12;
    c.AP = 0; Object.keys(c.MS).forEach(function (k2) { c.AP += c.MS[k2].apEnd[11]; });
    c.taxPayable = c.vatPay[11] + c.surcharge[11];
    c.shortLoan = a.loan0; for (m = 0; m < 12; m++) c.shortLoan += c.financeIn[m];
    c.capital = a.capital;
    c.retained = a.retained0 + c.netProfit - a.dividend;
    c.assets = c.cashEnd[11] + c.AR + c.RM + c.FG + a.otherInv + c.netFixed + c.intangible;
    c.liabEquity = c.AP + c.taxPayable + c.shortLoan + c.capital + c.retained;
    c.balanceDiff = c.assets - c.liabEquity;
    return c;
  }

  /* ---------- SpreadJS 读取/写入 ---------- */
  function ssFrame() {
    var fs = Array.prototype.slice.call(document.querySelectorAll('iframe'));
    for (var i = 0; i < fs.length; i++) {
      var f = fs[i];
      if (!/^b-|^f-answer-/.test(f.id || '')) continue;
      try {
        if (f.contentWindow && f.contentWindow.GC && f.contentWindow.GC.Spread) return f;
      } catch (e) { }
    }
    return null;
  }
  function ssCtrl() {
    var f = ssFrame();
    if (!f) return null;
    var w = f.contentWindow, d = f.contentDocument;
    var GC = w.GC;
    if (!GC || !GC.Spread || !GC.Spread.Sheets) return null;
    var cands = Array.prototype.slice.call(d.querySelectorAll('[id]'));
    for (var i = 0; i < cands.length; i++) {
      try {
        var c = GC.Spread.Sheets.findControl(cands[i]);
        if (c && c.getSheetCount) return c;
      } catch (e) { }
    }
    try { return GC.Spread.Sheets.findControl(d.body); } catch (e) { return null; }
  }
  function readSS() {
    var ctrl = ssCtrl();
    if (!ctrl) return null;
    var sheets = [], n = ctrl.getSheetCount();
    for (var i = 0; i < n; i++) {
      var s = ctrl.getSheet(i);
      var R = s.getRowCount(), C = s.getColumnCount();
      var vals = [], txt = [], forms = [], locks = [];
      for (var r = 0; r < R; r++) {
        vals[r] = []; txt[r] = []; forms[r] = []; locks[r] = [];
        for (var c = 0; c < C; c++) {
          var v = null, f = '', lk = false;
          try { v = s.getValue(r, c); } catch (e) { }
          try { f = s.getFormula(r, c) || ''; } catch (e) { }
          try { var st = s.getStyle(r, c); lk = !!(st && st.locked); } catch (e) { }
          vals[r][c] = v; txt[r][c] = (v == null ? '' : String(v)); forms[r][c] = f; locks[r][c] = lk;
        }
      }
      var name = '';
      try { name = s.name(); } catch (e) { }
      sheets.push({ index: i, name: name || ('Sheet' + (i + 1)), rows: R, cols: C, vals: vals, txt: txt, forms: forms, locks: locks, sheet: s });
    }
    return { ctrl: ctrl, sheets: sheets };
  }
  function monthOf(t) {
    var s = norm(t);
    var m = s.match(/^(\d{1,2})月/);
    if (m) { var x = parseInt(m[1], 10); if (x >= 1 && x <= 12) return x; }
    return 0;
  }
  function detectMonths(sh) {
    var best = -1, bestN = 0, r, c;
    for (r = 0; r <= Math.min(10, sh.rows - 1); r++) {
      var n = 0;
      for (c = 0; c < sh.cols; c++) if (monthOf(sh.txt[r][c])) n++;
      if (n > bestN) { bestN = n; best = r; }
    }
    var mm = { base: new Array(12), qty: new Array(12), amt: new Array(12), dual: false, row: -1, fallback: false };
    for (var i = 0; i < 12; i++) { mm.base[i] = -1; mm.qty[i] = -1; mm.amt[i] = -1; }
    if (bestN >= 3 && best >= 0) {
      mm.row = best;
      for (c = 0; c < sh.cols; c++) {
        var m = monthOf(sh.txt[best][c]);
        if (m > 0 && mm.base[m - 1] < 0) mm.base[m - 1] = c;
      }
      var sub = best + 1;
      if (sub < sh.rows) {
        for (i = 0; i < 12; i++) {
          var bc = mm.base[i];
          if (bc < 0) continue;
          var t0 = norm(sh.txt[sub][bc]), t1 = norm(sh.txt[sub][bc + 1] || '');
          if ((t0.indexOf('数量') >= 0 || t0.indexOf('销量') >= 0 || t0.indexOf('产量') >= 0) &&
            (t1.indexOf('金额') >= 0 || t1.indexOf('收入') >= 0 || t1.indexOf('成本') >= 0)) {
            mm.dual = true; mm.qty[i] = bc; mm.amt[i] = bc + 1;
          }
        }
      }
    }
    if (bestN < 3 && sh.cols >= 16) {
      mm.fallback = true;
      for (i = 0; i < 12; i++) mm.base[i] = 4 + i;
    }
    return mm;
  }
  function label(sh, r) {
    for (var c = 0; c <= 4 && c < sh.cols; c++) {
      var t = sh.txt[r][c];
      if (t && t.trim()) return t;
    }
    return '';
  }
  function findRow(sh, keys, product, excludeTotals, start) {
    var from = start || 2;
    for (var r = from; r < sh.rows; r++) {
      var lb = label(sh, r);
      if (!lb) continue;
      var nl = norm(lb);
      if (excludeTotals && (nl.indexOf('合计') >= 0 || nl.indexOf('小计') >= 0 || nl.indexOf('总计') >= 0)) continue;
      var ok = false;
      for (var i = 0; i < keys.length; i++) if (nl.indexOf(norm(keys[i])) >= 0) { ok = true; break; }
      if (!ok) continue;
      if (product && nl.indexOf(norm(product)) < 0) continue;
      return r;
    }
    return -1;
  }
  function findRowFlex(sh, keys, product, ex) {
    var r = findRow(sh, keys, product, ex, 2);
    if (r < 0 && product) r = findRow(sh, keys, null, ex, 2);
    return r;
  }
  function headerCol(sh, text) {
    for (var r = 0; r <= Math.min(10, sh.rows - 1); r++)
      for (var c = 0; c < sh.cols; c++)
        if (sh.txt[r][c] && norm(sh.txt[r][c]).indexOf(norm(text)) >= 0) return c;
    return -1;
  }
  function setCell(sh, r, c, v, st, force, allowZero) {
    if (r < 0 || c < 0) return;
    if (sh.forms[r][c]) { st.skip++; return; }
    var cur = sh.vals[r][c];
    if (!force && cur != null && String(cur).trim() !== '') { st.skip++; return; }
    if (!allowZero && Math.abs(v) < 1e-9) { st.skip++; return; }
    try { sh.sheet.setValue(r, c, v); sh.vals[r][c] = v; sh.txt[r][c] = String(v); st.fill++; } catch (e) { st.err++; }
  }
  function writeSeries(sh, mm, keys, product, amt, vals, st, force) {
    var r = findRowFlex(sh, keys, product, true);
    if (r < 0) return;
    for (var m = 0; m < 12; m++) {
      var c = mm.dual ? (amt ? mm.amt[m] : mm.qty[m]) : mm.base[m];
      if (c >= 0) setCell(sh, r, c, vals[m], st, force, true);
    }
  }

  /* ---------- 表格类型识别 ---------- */
  var TYPES = [
    ['cash', '现金预算'], ['bs', '预计资产负债表'], ['pl', '预计利润表'], ['vat', '应交增值税'], ['vat', '增值税及附加'],
    ['mat_usage', '直接材料耗用量'], ['mat_budget', '直接材料预算'], ['labor', '直接人工预算'], ['mfg', '制造费用预算'],
    ['prod_cost', '产品成本预算'], ['sales_forecast', '销售预测'], ['sell_exp', '销售费用预算'], ['admin_exp', '管理费用预算'],
    ['finance_exp', '财务费用预算'], ['sales_budget', '销售预算'], ['production', '生产预算'], ['hr', '人力资源预算'],
    ['investment', '投资预算'], ['financing', '融资预算']
  ];
  function detectType(sh) {
    var head = sh.name || '';
    for (var r = 0; r <= Math.min(7, sh.rows - 1); r++)
      for (var c = 0; c < sh.cols; c++) if (sh.txt[r][c]) head += '|' + sh.txt[r][c];
    var nh = norm(head);
    for (var i = 0; i < TYPES.length; i++) if (nh.indexOf(norm(TYPES[i][1])) >= 0) return TYPES[i][0];
    return '';
  }

  /* ---------- 18 类表填写 ---------- */
  function sumProducts(ctx, key, m) {
    var s = 0;
    Object.keys(ctx.PS).forEach(function (k) {
      var p = ctx.PS[k];
      if (key === 'revenue') s += p.rev[m];
      else if (key === 'salescost') s += p.salesCost[m];
      else if (key === 'prodqty') s += p.prodQty[m];
      else if (key === 'qty') s += p.qty[m];
      else if (key === 'endinv') s += p.endInv[m];
      else if (key === 'begininv') s += p.beginInv[m];
      else if (key === 'endvalue') s += p.endValue[m];
    });
    return s;
  }
  function totalSeries(ctx, field) {
    var a = new Array(12);
    for (var m = 0; m < 12; m++) {
      switch (field) {
        case 'revenue': a[m] = ctx.revenue[m]; break;
        case 'collect': a[m] = ctx.collect[m]; break;
        case 'matpay': a[m] = ctx.matPay[m]; break;
        case 'labor': a[m] = ctx.labor[m]; break;
        case 'varmfg': a[m] = ctx.varMfg[m]; break;
        case 'fixedmfg': a[m] = ctx.fixedMfg[m]; break;
        case 'mfgcash': a[m] = ctx.mfgCash[m]; break;
        case 'varsell': a[m] = ctx.varSell[m]; break;
        case 'fixedsell': a[m] = ctx.fixedSell[m]; break;
        case 'sellcash': a[m] = ctx.sellCash[m]; break;
        case 'admintotal': a[m] = ctx.adminTotal[m]; break;
        case 'admincash': a[m] = ctx.adminCash[m]; break;
        case 'interest': a[m] = ctx.interest[m]; break;
        case 'outvat': a[m] = ctx.outputVat[m]; break;
        case 'invat': a[m] = ctx.inputVat[m]; break;
        case 'vatpay': a[m] = ctx.vatPay[m]; break;
        case 'surcharge': a[m] = ctx.surcharge[m]; break;
        case 'taxcash': a[m] = ctx.taxCash[m]; break;
        case 'capex': a[m] = ctx.capex[m]; break;
        case 'finance': a[m] = ctx.financeIn[m]; break;
        case 'dividend': a[m] = ctx.dividendCash[m]; break;
        case 'incometax': a[m] = ctx.incomeTaxCash[m]; break;
        case 'cashbegin': a[m] = ctx.cashBegin[m]; break;
        case 'cashend': a[m] = ctx.cashEnd[m]; break;
      }
    }
    return a;
  }
  function fillOne(sh, type, ctx, force, st) {
    var mm = detectMonths(sh), m;
    function S(keys, product, amt, vals) { writeSeries(sh, mm, keys, product, amt, vals, st, force); }
    function constS(v) { return constSeries(v); }
    Object.keys(ctx.PS).forEach(function (k) {
      var ps = ctx.PS[k], vals;
      switch (type) {
        case 'sales_forecast': S(['销售量', '销量', '预计销售量'], ps.name, false, ps.qty); break;
        case 'sales_budget':
          S(['销售量', '销量'], ps.name, false, ps.qty);
          S(['单价'], ps.name, false, constS(ps.price));
          S(['销售收入', '销售额'], ps.name, true, ps.rev);
          if (findRowFlex(sh, ['含税'], ps.name, true) >= 0) S(['含税'], ps.name, true, ps.revTax);
          S(['回款'], ps.name, true, ps.collect);
          break;
        case 'production':
          S(['销售量', '销量'], ps.name, false, ps.qty);
          S(['期末存货', '期末库存'], ps.name, false, ps.endInv);
          S(['期初存货', '期初库存'], ps.name, false, ps.beginInv);
          S(['生产量', '产量'], ps.name, false, ps.prodQty);
          break;
        case 'labor':
          S(['产量', '生产量'], ps.name, false, ps.prodQty);
          S(['单位人工', '单位工资', '工资率'], ps.name, false, constS(ps.unitLabor));
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitLabor;
          S(['人工成本', '直接人工'], ps.name, true, vals);
          break;
        case 'mfg':
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitVarMfg;
          S(['变动制造费用'], ps.name, true, vals);
          break;
        case 'prod_cost':
          S(['单位成本', '单位生产成本'], ps.name, false, constS(ps.unitCost));
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitCost;
          S(['生产成本', '生产总成本'], ps.name, true, vals);
          S(['销售成本'], ps.name, true, ps.salesCost);
          S(['期末存货', '期末库存'], ps.name, true, ps.endValue);
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitMat;
          S(['直接材料'], ps.name, true, vals);
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitLabor;
          S(['直接人工'], ps.name, true, vals);
          vals = constSeries(0); for (m = 0; m < 12; m++) vals[m] = ps.prodQty[m] * ps.unitVarMfg;
          S(['制造费用'], ps.name, true, vals);
          break;
      }
    });
    if (type === 'mat_usage' || type === 'mat_budget') {
      Object.keys(ctx.MS).forEach(function (k) {
        var ms = ctx.MS[k];
        if (type === 'mat_usage') { S(['耗用', '用量'], ms.name, false, ms.cons); return; }
        S(['领用', '耗用'], ms.name, false, ms.cons);
        S(['期末库存', '期末存货'], ms.name, false, ms.endQty);
        S(['期初库存', '期初存货'], ms.name, false, ms.beginQty);
        S(['采购量'], ms.name, false, ms.purchase);
        S(['单价'], ms.name, false, constS(ms.price));
        S(['采购金额', '采购额'], ms.name, true, ms.amount);
        S(['进项税'], ms.name, true, ms.inputTax);
        S(['含税', '价税合计'], ms.name, true, ms.gross);
        S(['本期付款', '支付货款'], ms.name, true, ms.pay);
        S(['期末应付'], ms.name, true, ms.apEnd);
      });
    }
    if (type === 'vat') {
      S(['销项税额'], null, true, totalSeries(ctx, 'outvat'));
      S(['进项税额'], null, true, totalSeries(ctx, 'invat'));
      S(['应交增值税'], null, true, totalSeries(ctx, 'vatpay'));
      S(['税金及附加', '附加'], null, true, totalSeries(ctx, 'surcharge'));
      S(['现金支出'], null, true, totalSeries(ctx, 'taxcash'));
    }
    if (type === 'hr') {
      Object.keys(ctx.a.headcount).forEach(function (k) { S([k], null, false, ctx.a.headcount[k]); });
    }
    if (type === 'sell_exp') {
      Object.keys(ctx.a.sellRates).forEach(function (k) {
        var v = constSeries(0); for (m = 0; m < 12; m++) v[m] = ctx.revenue[m] * ctx.a.sellRates[k];
        S([k], null, true, v);
      });
      Object.keys(ctx.a.fixedSell).forEach(function (k) { S([k], null, true, ctx.a.fixedSell[k]); });
      S(['折旧'], null, true, constS(ctx.a.depSell));
      S(['现金支出', '现金支付'], null, true, totalSeries(ctx, 'sellcash'));
    }
    if (type === 'admin_exp') {
      Object.keys(ctx.a.admin).forEach(function (k) { S([k], null, true, ctx.a.admin[k]); });
      if (ctx.a.depAdmin > 0) S(['折旧'], null, true, constS(ctx.a.depAdmin));
      if (ctx.a.amort > 0) S(['摊销'], null, true, constS(ctx.a.amort));
      S(['现金支出', '现金支付'], null, true, totalSeries(ctx, 'admincash'));
    }
    if (type === 'finance_exp') S(['利息'], null, true, totalSeries(ctx, 'interest'));
    if (type === 'investment') {
      ctx.a.investments.forEach(function (x) {
        var r = findRow(sh, [x.name], null, true, 2);
        if (r >= 0) {
          var c = mm.dual ? mm.amt[x.month] : mm.base[x.month];
          if (c >= 0) setCell(sh, r, c, x.amount, st, force, true);
        }
      });
      S(['合计', '投资总额'], null, true, totalSeries(ctx, 'capex'));
    }
    if (type === 'financing') {
      Object.keys(ctx.a.financing).forEach(function (k) { S([k], null, true, ctx.a.financing[k]); });
      S(['筹资', '融资净额'], null, true, totalSeries(ctx, 'finance'));
    }
    if (type === 'cash') {
      S(['期初现金'], null, true, totalSeries(ctx, 'cashbegin'));
      S(['经营现金收入', '销售回款'], null, true, totalSeries(ctx, 'collect'));
      S(['采购直接材料', '材料采购'], null, true, totalSeries(ctx, 'matpay'));
      S(['支付直接人工'], null, true, totalSeries(ctx, 'labor'));
      S(['支付制造费用'], null, true, totalSeries(ctx, 'mfgcash'));
      S(['支付销售费用'], null, true, totalSeries(ctx, 'sellcash'));
      S(['支付管理费用'], null, true, totalSeries(ctx, 'admincash'));
      S(['增值税'], null, true, totalSeries(ctx, 'taxcash'));
      S(['所得税'], null, true, totalSeries(ctx, 'incometax'));
      S(['股利'], null, true, totalSeries(ctx, 'dividend'));
      S(['购置固定资产'], null, true, totalSeries(ctx, 'capex'));
      S(['期末现金'], null, true, totalSeries(ctx, 'cashend'));
    }
    if (type === 'pl') {
      var pcols = {}; Object.keys(ctx.PS).forEach(function (k) { var c = headerCol(sh, k); if (c >= 0) pcols[k] = c; });
      var total = headerCol(sh, '合计'); if (total < 0) total = sh.cols - 1;
      var lines = [['销售收入', 'revenue'], ['变动生产成本', 'salescost'], ['变动销售', 'varsell'], ['税金及附加', 'surcharge'],
        ['贡献毛益', 'contribution'], ['固定制造', 'fixedmfg'], ['固定销售', 'fixedtotal'], ['管理费用', 'admin'],
        ['财务费用', 'interest'], ['营业利润', 'operating'], ['所得税', 'tax'], ['净利润', 'net']];
      lines.forEach(function (ln) {
        var r = findRow(sh, [ln[0]], null, true, 2);
        if (r < 0) return;
        if (Object.keys(pcols).length) {
          Object.keys(pcols).forEach(function (k) {
            var ps = ctx.PS[k], rev = 0, cost = 0;
            for (m = 0; m < 12; m++) { rev += ps.rev[m]; cost += ps.salesCost[m]; }
            var val = 0;
            if (ln[1] === 'revenue') val = rev;
            else if (ln[1] === 'salescost') val = cost;
            else if (ln[1] === 'contribution') val = rev - cost - rev * sumRates(ctx) - (ctx.totalRevenue ? ctx.totalSurcharge * rev / ctx.totalRevenue : 0);
            else return;
            setCell(sh, r, pcols[k], val, st, force, true);
          });
        }
        setCell(sh, r, total, plTotal(ctx, ln[1]), st, force, true);
      });
    }
    if (type === 'bs') {
      var col = headerCol(sh, '期末数'); if (col < 0) col = sh.cols - 1;
      var rows = [['现金', ctx.cashEnd[11]], ['应收账款', ctx.AR], ['原材料', ctx.RM], ['产成品', ctx.FG],
        ['持有至到期投资', ctx.a.otherInv], ['固定资产原值', ctx.fixedOriginal], ['累计折旧', ctx.accumDep],
        ['固定资产净值', ctx.netFixed], ['无形资产', ctx.intangible], ['应付账款', ctx.AP], ['应交税费', ctx.taxPayable],
        ['短期借款', ctx.shortLoan], ['实收资本', ctx.capital], ['留存收益', ctx.retained],
        ['资产合计', ctx.assets], ['负债和所有者权益', ctx.liabEquity]];
      rows.forEach(function (x) {
        var r = findRow(sh, [x[0]], null, false, 2);
        if (r >= 0) setCell(sh, r, col, x[1], st, force, true);
      });
    }
    return st;
  }
  function sumRates(ctx) { var s = 0; Object.keys(ctx.a.sellRates).forEach(function (k) { s += ctx.a.sellRates[k]; }); return s; }
  function plTotal(ctx, f) {
    switch (f) {
      case 'revenue': return ctx.totalRevenue;
      case 'salescost': return ctx.totalSalesCost;
      case 'varsell': return ctx.totalVarSell;
      case 'surcharge': return ctx.totalSurcharge;
      case 'contribution': return ctx.contribution;
      case 'fixedmfg': return ctx.totalFixedMfg;
      case 'fixedtotal': return ctx.totalFixedSell + ctx.totalAdmin;
      case 'admin': return ctx.totalAdmin;
      case 'interest': return ctx.totalInterest;
      case 'operating': return ctx.operating;
      case 'tax': return ctx.incomeTax;
      case 'net': return ctx.netProfit;
    }
    return 0;
  }

  /* ---------- 原始写入（单据/审批流等非 18 表场景） ---------- */
  function rawWrite(payload) {
    var ss = readSS();
    if (!ss) return { ok: false, msg: '未找到 SpreadJS 表格' };
    var writes = payload, sheetName = '';
    if (payload && !(Object.prototype.toString.call(payload) === '[object Array]')) {
      writes = payload.writes; sheetName = payload.sheet || '';
    }
    if (!writes || !writes.length) return { ok: false, msg: '写入内容为空' };
    var sh = ss.sheets[0];
    if (sheetName) {
      for (var i = 0; i < ss.sheets.length; i++)if (ss.sheets[i].name === sheetName) sh = ss.sheets[i];
    } else {
      try {
        var ai = ss.ctrl.getActiveSheetIndex ? ss.ctrl.getActiveSheetIndex() : 0;
        sh = ss.sheets[ai] || sh;
      } catch (e) { }
    }
    var n = 0, err = 0;
    writes.forEach(function (w) {
      try { sh.sheet.setValue(w[0], w[1], w[2]); n++; } catch (e) { err++; }
    });
    try { ss.ctrl.calculate(); } catch (e) { }
    return { ok: true, msg: '原始写入 ' + n + ' 格' + (err ? '，失败 ' + err : '') + '（' + sh.name + '）', sheet: sh.name };
  }

  /* ---------- 入口与 UI ---------- */
  function readTablesAll() {
    var ss = readSS();
    return ss;
  }
  function smartFill(force) {
    var ss = readSS();
    if (!ss) return { ok: false, msg: '未找到 SpreadJS 表格（请先打开题目并进入业务处理）' };
    var accountText = (window.__V3__.accountText || '').trim();
    if (!accountText) return { ok: false, msg: '请先在 V3 面板粘贴账户 JSON' };
    var acc;
    try { acc = parseAccount(JSON.parse(accountText)); } catch (e) { return { ok: false, msg: '账户 JSON 解析失败：' + e.message }; }
    var ctx = compute(acc);
    var st = { fill: 0, skip: 0, err: 0 }, done = [];
    ss.sheets.forEach(function (sh) {
      var type = detectType(sh);
      if (!type) return;
      fillOne(sh, type, ctx, force, st);
      done.push({ sheet: sh.name, type: type });
    });
    try { ss.ctrl.calculate(); } catch (e) { }
    return { ok: true, msg: '已填写 ' + st.fill + ' 格，跳过 ' + st.skip + ' 格' + (st.err ? '，失败 ' + st.err : ''), tables: done, ctx: ctx };
  }
  function setStatus(s) {
    var el = document.getElementById('v3-status');
    if (el) el.textContent = s;
  }
  function openPanel(show) {
    var b = document.getElementById('v3-box');
    if (b) b.style.display = show === false ? 'none' : 'block';
  }
  function hideLegacy() {
    var nodes = [];
    function collect(root) {
      try {
        var list = root.querySelectorAll('div,aside,section');
        for (var i = 0; i < list.length; i++) nodes.push(list[i]);
        var all = root.querySelectorAll('*');
        for (var j = 0; j < all.length; j++) if (all[j].shadowRoot) collect(all[j].shadowRoot);
      } catch (e) { }
    }
    collect(document);
    for (var n = 0; n < nodes.length; n++) {
      var el = nodes[n];
      var t = (el.textContent || '').replace(/\s+/g, '');
      if (t.indexOf('智慧云作业助手v') < 0) continue;
      if (t.indexOf('V3智能填写') >= 0) continue;
      var p = el, target = null;
      for (var k = 0; k < 12 && p; k++) {
        try {
          if (window.getComputedStyle(p).position === 'fixed') { target = p; break; }
        } catch (e) { }
        p = p.parentElement;
      }
      if (!target) target = el;
      target.style.display = 'none';
    }
  }
  function quickFill() {
    var ss = readSS();
    if (!ss) return { ok: false, msg: '未找到表格：请先打开题目并点「业务处理」' };
    var raw = document.getElementById('v3-raw');
    var acc = document.getElementById('v3-acc');
    var rawText = raw ? raw.value.trim() : '';
    var accText = acc ? acc.value.trim() : '';
    if (rawText) {
      try {
        var payload = JSON.parse(rawText);
        if (payload.steps && payload.steps.length) {
          autoRun(payload.steps);
          return { ok: true, msg: '已启动自动接管：' + payload.steps.length + ' 个步骤' };
        }
        return rawWrite(payload);
      } catch (e) { return { ok: false, msg: '原始写入 JSON 解析失败：' + e.message }; }
    }
    if (!accText) return { ok: false, msg: '请先在高级设置粘贴账户 JSON 或单据写入 JSON' };
    window.__V3__.accountText = accText;
    return smartFill(false);
  }
  function clickPlatformSubmit() {
    var texts = ['完成工作', '提交', '保存/提交', '保存'];
    var els = Array.prototype.slice.call(document.querySelectorAll('a,button,span'));
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var t = (el.textContent || '').replace(/\s+/g, '');
      if (!t) continue;
      var hit = false;
      for (var j = 0; j < texts.length; j++) if (t === texts[j]) { hit = true; break; }
      if (!hit) continue;
      var st = null;
      try { st = window.getComputedStyle(el); } catch (e) { }
      if (st && (st.display === 'none' || st.visibility === 'hidden')) continue;
      try { el.click(); return true; } catch (e) { }
    }
    return false;
  }
  function fullChain() {
    var rawEl = document.getElementById('v3-raw');
    var rawText = rawEl ? rawEl.value.trim() : '';
    if (rawText) {
      try {
        var p = JSON.parse(rawText);
        if (p.steps && p.steps.length) {
          openPanel(true);
          setStatus('已启动自动接管：' + p.steps.length + ' 个步骤');
          autoRun(p.steps);
          return;
        }
      } catch (e) { }
    }
    var r = quickFill();
    openPanel(true);
    setStatus(r.msg);
    if (!r.ok) return;
    setTimeout(function () {
      var done = clickPlatformSubmit();
      if (!done && window.__KYHELPER__ && window.__KYHELPER__.submit) {
        try { var s = window.__KYHELPER__.submit(); setStatus(r.msg + '\n' + ((s && s.msg) ? s.msg : '已调用保存/提交')); return; } catch (e) { }
      }
      setStatus(r.msg + (done ? '\n已点击保存/提交' : '\n未找到保存/提交按钮，请手动提交'));
    }, 600);
  }
  function activeName(ss) {
    try {
      var i = ss.ctrl.getActiveSheetIndex();
      if (ss.sheets[i]) return ss.sheets[i].name;
    } catch (e) { }
    return ss.sheets[0].name;
  }
  function autoRun(steps) {
    openPanel(true);
    var used = {}, stage = 0;
    function tick() {
      var ss = readSS();
      if (!ss) { setStatus('未找到表格：请先打开题目并点业务处理'); return; }
      var body = document.body.innerText || '';
      if (body.indexOf('重做') >= 0 && body.indexOf('提交') < 0) {
        setStatus('已完成（检测到重做/查看题目）');
        return;
      }
      var name = (activeName(ss) || '').trim();
      var idx = -1;
      for (var i = 0; i < steps.length; i++) {
        if (!used[i] && (steps[i].sheet || '').trim() === name) { idx = i; break; }
      }
      if (idx >= 0) {
        used[idx] = 1;
        var r = rawWrite({ sheet: name, writes: steps[idx].writes });
        setStatus('步骤 ' + (stage + 1) + '｜' + name + '｜' + r.msg);
      } else {
        setStatus('步骤 ' + (stage + 1) + '｜' + name + '｜无模板数据，直接提交');
      }
      var clicked = clickPlatformSubmit();
      if (!clicked) { setStatus('未找到提交/完成工作按钮，请手动提交'); return; }
      stage++;
      if (stage > steps.length + 3) { setStatus('步骤数超过模板，已停止，请检查'); return; }
      setTimeout(tick, 3200);
    }
    setTimeout(tick, 500);
  }
  function mount() {
    if (document.getElementById('v3-launch')) return;
    hideLegacy();
    try {
      var mo = new MutationObserver(hideLegacy);
      mo.observe(document.body, { childList: true, subtree: true });
      setTimeout(function () { mo.disconnect(); hideLegacy(); }, 6000);
    } catch (e) { }
    var tries = 0;
    var htimer = setInterval(function () {
      hideLegacy();
      tries++;
      if (tries > 16) clearInterval(htimer);
    }, 500);
    var btn = document.createElement('button');
    btn.id = 'v3-launch';
    btn.textContent = 'V3 智能填写';
    btn.title = '单击 打开/关闭 · 双击 一键填写 · 三击 填写并提交';
    btn.style.cssText = 'position:fixed;left:16px;bottom:16px;z-index:2147483647;background:#0b74d1;color:#fff;border:0;border-radius:20px;padding:10px 16px;font:13px "Microsoft YaHei";box-shadow:0 4px 14px rgba(0,0,0,.25);cursor:pointer';
    document.body.appendChild(btn);
    var box = document.createElement('div');
    box.id = 'v3-box';
    box.style.cssText = 'display:none;position:fixed;left:16px;bottom:62px;z-index:2147483647;width:320px;background:#fff;border:1px solid #d9e2ec;border-radius:10px;box-shadow:0 8px 28px rgba(0,0,0,.2);font:12px "Microsoft YaHei";padding:12px';
    box.innerHTML =
      '<div style="font-weight:700;color:#0b74d1;font-size:13px">V3 智能填写 <span style="float:right;cursor:pointer;font-weight:400" id="v3-close">×</span></div>' +
      '<div style="color:#8a94a6;margin:4px 0 8px">单击开/关 · 双击填写 · 三击填写并提交</div>' +
      '<div style="display:flex;gap:6px">' +
      '<button id="v3-fill" style="flex:1;background:#0b74d1;color:#fff;border:0;border-radius:6px;padding:8px 0;cursor:pointer">一键填写</button>' +
      '<button id="v3-chain" style="flex:1;background:#1f9d55;color:#fff;border:0;border-radius:6px;padding:8px 0;cursor:pointer">全链路</button>' +
      '<button id="v3-save" style="flex:1;border:1px solid #d9e2ec;background:#f7f9fc;border-radius:6px;padding:8px 0;cursor:pointer">保存/提交</button>' +
      '</div>' +
      '<div id="v3-status" style="margin-top:8px;color:#555;white-space:pre-wrap;max-height:96px;overflow:auto;line-height:1.5"></div>' +
      '<div style="margin-top:8px;border-top:1px solid #eef2f7;padding-top:6px">' +
      '<a href="javascript:void(0)" id="v3-more" style="color:#0b74d1;text-decoration:none">高级设置（账户 / 单据数据）▾</a>' +
      '<div id="v3-advanced" style="display:none;margin-top:6px">' +
      '<textarea id="v3-acc" style="width:100%;height:70px;box-sizing:border-box;border:1px solid #dcdfe6;border-radius:6px;font:11px Consolas;padding:6px;margin-bottom:4px" placeholder="账户 JSON（预算表用）"></textarea>' +
      '<textarea id="v3-raw" style="width:100%;height:46px;box-sizing:border-box;border:1px solid #dcdfe6;border-radius:6px;font:11px Consolas;padding:6px" placeholder="单据 JSON：{sheet, writes:[[行,列,值],…]}"></textarea>' +
      '<div style="display:flex;gap:6px;margin-top:6px">' +
      '<button id="v3-rawbtn" style="flex:1;border:1px solid #d9e2ec;background:#fff;border-radius:6px;padding:6px 0;cursor:pointer">原始写入</button>' +
      '<button id="v3-read" style="flex:1;border:1px solid #d9e2ec;background:#fff;border-radius:6px;padding:6px 0;cursor:pointer">读取表格</button>' +
      '</div></div></div>';
    document.body.appendChild(box);
    var clickCount = 0, clickTimer = null;
    btn.onclick = function () {
      clickCount++;
      if (clickTimer) clearTimeout(clickTimer);
      clickTimer = setTimeout(function () {
        var n = clickCount;
        clickCount = 0;
        if (n === 1) {
          var open = box.style.display !== 'block';
          openPanel(open);
        } else if (n === 2) {
          openPanel(true);
          var r = quickFill();
          setStatus(r.msg);
        } else {
          fullChain();
        }
      }, 320);
    };
    document.getElementById('v3-close').onclick = function () { openPanel(false); };
    document.getElementById('v3-more').onclick = function () {
      var a = document.getElementById('v3-advanced');
      a.style.display = a.style.display === 'none' ? 'block' : 'none';
    };
    document.getElementById('v3-fill').onclick = function () {
      var r = quickFill();
      setStatus(r.msg + (r.tables ? '\n' + r.tables.map(function (t) { return t.sheet + ' → ' + t.type; }).join('\n') : ''));
    };
    document.getElementById('v3-chain').onclick = fullChain;
    document.getElementById('v3-save').onclick = function () {
      var done = clickPlatformSubmit();
      if (!done && window.__KYHELPER__ && window.__KYHELPER__.submit) {
        try { var s = window.__KYHELPER__.submit(); setStatus((s && s.msg) ? s.msg : '已调用保存/提交'); return; } catch (e) { }
      }
      setStatus(done ? '已点击保存/提交' : '未找到保存/提交按钮，请手动提交');
    };
    document.getElementById('v3-read').onclick = function () {
      var ss = readSS();
      if (!ss) { setStatus('未找到表格：请打开题目→业务处理'); return; }
      setStatus(ss.sheets.map(function (sh) {
        return sh.name + '：' + sh.rows + '×' + sh.cols + '，' + (detectType(sh) || '未识别');
      }).join('\n'));
    };
    document.getElementById('v3-rawbtn').onclick = function () {
      var txt = document.getElementById('v3-raw').value.trim();
      if (!txt) { setStatus('请粘贴单据写入 JSON'); return; }
      try {
        var p = JSON.parse(txt);
        if (p.steps && p.steps.length) {
          setStatus('已启动自动接管：' + p.steps.length + ' 个步骤');
          autoRun(p.steps);
        } else {
          setStatus(rawWrite(p).msg);
        }
      } catch (e) { setStatus('原始写入失败：' + e.message); }
    };
  }
  window.__V3__ = {
    version: VERSION,
    readSS: readSS,
    smartFill: smartFill,
    parseAccount: parseAccount,
    compute: compute,
    fillOne: fillOne,
    rawWrite: rawWrite,
    detectType: detectType,
    readTables: readTablesAll,
    mount: mount,
    accountText: ''
  };
  if (document.body) mount(); else window.addEventListener('load', mount);
})();
