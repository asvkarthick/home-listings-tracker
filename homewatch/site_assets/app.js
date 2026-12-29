/* HomeWatch static site - vanilla JS, no dependencies. */
(function () {
  "use strict";
  var D = window.HW, $ = function (id) { return document.getElementById(id); };
  if (!D) { $("asof").textContent = "No data yet. Run the nightly workflow once to publish listings."; return; }

  var NAME = {all: "All areas"}, PAGE = 60, TODAY = D.today;
  D.areas.forEach(function (a) { NAME[a.key] = a.name; });
  var FN = ["Value", "Price cuts", "Time on market", "HOA cost"];
  var FTXT = ["Asking price against what a home this size usually asks in the same area",
              "How far the price has come down, with recent cuts counting more",
              "Longer on the market usually means more room to negotiate",
              "Monthly HOA fee relative to price; skipped when no fee is reported"];
  var DEF = {area: "all", tab: "all", q: "", pmin: "", pmax: "", drop: "", cut: "", bd: "", ba: "", sf: "", ty: "", lt: "", dom: "", hoa: "", sch: "", peak: "", sort: "", asc: "", ovm: "zhvi", rg: "5Y"};
  var S = Object.assign({}, DEF), shown = PAGE, hiddenAreas = {}, lastFocus = null;
  var TABSORT = {all: ["sc", false], drops: ["cd", false], "new": ["ld", false], deals: ["sc", false]};

  /* ---------- helpers ---------- */
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return "&#" + c.charCodeAt(0) + ";"; }); }
  function usd(v) { return v == null ? "–" : (v < 0 ? "-$" : "$") + Math.abs(Math.round(v)).toLocaleString("en-US"); }
  function usdk(v) { return v >= 1e6 ? "$" + (v / 1e6).toFixed(2) + "M" : "$" + Math.round(v / 1e3) + "K"; }
  function pct(v, d) { return v == null ? "–" : (v * 100).toFixed(d == null ? 1 : d) + "%"; }
  function num(v) { return v == null ? "–" : v.toLocaleString("en-US"); }
  function t(iso) { return Date.parse((iso.length === 7 ? iso + "-01" : iso) + "T00:00:00Z"); }
  function ago(iso) { return Math.round((t(TODAY) - t(iso)) / 864e5); }
  function fmtD(iso, y) { return new Date(t(iso)).toLocaleDateString("en-US", iso.length === 7 ? {month: "short", year: "numeric", timeZone: "UTC"} : {month: "short", day: "numeric", year: y ? "numeric" : undefined, timeZone: "UTC"}); }
  function when(h, d) { return (d === h.ax ? '<span title="Approximate date">~' : "<span>") + fmtD(d) + "</span>"; }
  function med(a) { if (!a.length) return null; a = a.slice().sort(function (x, y) { return x - y; }); var m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; }
  function gcol(g) { return g == null ? "var(--nr)" : "var(--s" + ({A: 5, B: 4, C: 3, D: 2, F: 1})[g[0]] + ")"; }
  var SCOL = {"Top deal": "var(--s5)", "Good deal": "var(--s4)", "Average": "var(--s3)", "Below average": "var(--s2)", "Weak": "var(--s1)", "Not scored": "var(--nr)"};
  function plural(n, w) { return num(n) + " " + w + (n === 1 ? "" : "s"); }

  /* ---------- state in the URL, so a filtered view can be bookmarked ---------- */
  function readHash() {
    S = Object.assign({}, DEF);
    new URLSearchParams(location.hash.slice(1)).forEach(function (v, k) { if (k in DEF) S[k] = v; });
    if (!NAME[S.area]) S.area = "all";
    if (!document.querySelector('#tabs [data-tab="' + CSS.escape(S.tab) + '"]')) S.tab = "all";
    if (!OV[S.ovm]) S.ovm = "zhvi";
    if (!RANGES[S.rg]) S.rg = "5Y";
  }
  function writeHash() {
    var p = new URLSearchParams();
    Object.keys(DEF).forEach(function (k) { if (S[k] !== DEF[k]) p.set(k, S[k]); });
    history.replaceState(null, "", "#" + p.toString());
  }

  /* ---------- line chart: one y axis, crosshair, tooltip ---------- */
  function lineChart(box, series, o) {
    box.innerHTML = "";
    series = series.filter(function (s) { return s.pts.length; });
    var n = Math.max.apply(null, series.map(function (s) { return s.pts.length; }).concat(0));
    if (n < 2) { box.innerHTML = '<p class="empty">' + esc(o.empty || "This line starts after two nightly updates.") + "</p>"; return; }
    var W = Math.max(280, box.clientWidth), H = o.h || 220, L = 52, R = 14, T = 12, B = 24;
    var xs = [], ys = [];
    series.forEach(function (s) { s.pts.forEach(function (p) { xs.push(t(p[0])); ys.push(p[1]); }); });
    var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
    if (o.zero) y0 = 0;
    var raw = (y1 - y0 || Math.abs(y1) * .1 || 1) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var st = [1, 2, 2.5, 5, 10].map(function (k) { return k * mag; }).filter(function (k) { return k >= raw; })[0];
    if (o.int) st = Math.max(1, Math.ceil(st));
    y0 = Math.floor(y0 / st) * st; y1 = Math.ceil(y1 / st) * st; if (y1 === y0) y1 += st;
    var X = function (v) { return L + (v - x0) / (x1 - x0 || 1) * (W - L - R); }, Y = function (v) { return T + (y1 - v) / (y1 - y0) * (H - T - B); };
    var g = "";
    for (var k = 0, m = Math.round((y1 - y0) / st); k <= m; k++) {
      var yv = y0 + k * st;
      g += '<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(yv) + '" y2="' + Y(yv) + '"/><text x="' + (L - 7) + '" y="' + (Y(yv) + 4) + '" text-anchor="end">' + o.axis(yv, st) + "</text>";
    }
    var nt = Math.max(2, Math.min(6, Math.floor((W - L) / 95))), long = x1 - x0 > 500 * 864e5, seen = {};
    for (k = 0; k < nt; k++) {
      var xv = x0 + (x1 - x0) * k / (nt - 1), d = new Date(xv);
      var lab = long ? d.toLocaleDateString("en-US", {month: "short", year: "numeric", timeZone: "UTC"}) : d.toLocaleDateString("en-US", {month: "short", day: "numeric", timeZone: "UTC"});
      if (seen[lab]) continue; seen[lab] = 1;
      g += '<text x="' + X(xv) + '" y="' + (H - 6) + '" text-anchor="' + (k === 0 ? "start" : k === nt - 1 ? "end" : "middle") + '">' + lab + "</text>";
    }
    series.forEach(function (s) {
      var dd = s.pts.map(function (p, i) {
        var px = X(t(p[0])).toFixed(1), py = Y(p[1]).toFixed(1);
        return i === 0 ? "M" + px + " " + py : o.step ? "H" + px + "V" + py : "L" + px + " " + py;
      }).join("");
      if (!s.dots) g += '<path d="' + dd + '" fill="none" stroke="' + s.color + '" stroke-width="2" stroke-linejoin="round"/>';
      if (s.dots) s.pts.forEach(function (p) { g += '<circle cx="' + X(t(p[0])) + '" cy="' + Y(p[1]) + '" r="5" fill="' + s.color + '" stroke="#fff" stroke-width="2"/>'; });
    });
    box.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" height="' + H + '" role="img" aria-label="' + esc(o.label) + '">' + g + '<g class="hv"></g></svg><div class="tip" hidden></div>';
    var svg = box.firstChild, hv = svg.querySelector(".hv"), tip = box.lastChild;
    var days = Array.from(new Set(xs)).sort(function (a, b) { return a - b; });
    function move(e) {
      var r = svg.getBoundingClientRect(), mx = (e.clientX - r.left) * W / r.width;
      var tx = days.reduce(function (b, v) { return Math.abs(X(v) - mx) < Math.abs(X(b) - mx) ? v : b; }, days[0]);
      var h = '<line x1="' + X(tx) + '" x2="' + X(tx) + '" y1="' + T + '" y2="' + (H - B) + '" stroke="#7b8794"/>', body = "", iso = null;
      series.map(function (s) { return {s: s, p: s.pts.filter(function (q) { return t(q[0]) === tx; })[0]}; })
        .filter(function (z) { return z.p; }).sort(function (a, b) { return b.p[1] - a.p[1]; })
        .forEach(function (z) {
          iso = z.p[0];
          h += '<circle cx="' + X(tx) + '" cy="' + Y(z.p[1]) + '" r="4.5" fill="' + z.s.color + '" stroke="#fff" stroke-width="2"/>';
          body += '<div><i class="sw" style="background:' + z.s.color + '"></i>' + esc(z.s.name) + "<b>" + o.val(z.p[1]) + "</b></div>" + (z.p[2] ? "<div>" + esc(z.p[2]) + "</div>" : "");
        });
      hv.innerHTML = h; tip.innerHTML = "<strong>" + fmtD(iso, true) + "</strong>" + body; tip.hidden = false;
      var left = X(tx) * r.width / W;
      tip.style.left = (left > r.width / 2 ? Math.max(0, left - tip.offsetWidth - 12) : left + 12) + "px"; tip.style.top = "10px";
    }
    svg.onpointermove = move; svg.onpointerdown = move;
    svg.onpointerleave = function () { hv.innerHTML = ""; tip.hidden = true; };
  }

  /* ---------- trends ---------- */
  function kAxis(v, st) { return v >= 1e6 ? "$" + +(v / 1e6).toFixed(st < 1e5 ? 2 : 1) + "M" : "$" + Math.round(v / 1e3) + "K"; }
  var OV = {
    zhvi: {name: "Typical home value", axis: kAxis, val: usd, src: "Zillow Home Value Index, monthly, smoothed and seasonally adjusted."},
    median_price: {name: "Median asking price", axis: kAxis, val: usd, src: "Median asking price of the homes for sale on each update."},
    active: {name: "Homes for sale", axis: function (v) { return num(v); }, val: num, zero: 1, "int": 1, src: "Active listings on each update."},
    cut_share_30d: {name: "Share with a price cut in 30 days", axis: function (v) { return +(v * 100).toFixed(1) + "%"; }, val: pct, zero: 1, src: "Active homes whose price dropped in the previous 30 days."}
  };
  var RANGES = {"1M": 31, "3M": 92, "1Y": 366, "5Y": 1827, Max: 1e6};
  function histPts(area, col) {
    var i = D.histCols.indexOf(col) + 1;
    return (D.hist[area] || []).filter(function (r) { return r[i] != null; }).map(function (r) { return [r[0], r[i]]; });
  }
  function zhviPts(area) {
    var z = D.zhvi.series;
    if (area !== "all") return z[area] || [];
    var ks = Object.keys(z), sum = {};
    ks.forEach(function (k) { z[k].forEach(function (p) { (sum[p[0]] = sum[p[0]] || []).push(p[1]); }); });
    return Object.keys(sum).sort().filter(function (m) { return sum[m].length === ks.length; })   /* only months every area has */
      .map(function (m) { return [m, sum[m].reduce(function (a, b) { return a + b; }) / ks.length]; });
  }
  function pts(area, m) { return m === "zhvi" ? zhviPts(area) : histPts(area, m); }
  function clip(p, rg) { if (!p.length) return p; var end = t(p[p.length - 1][0]); return p.filter(function (q) { return end - t(q[0]) <= RANGES[rg] * 864e5; }); }
  function color(a) { return "var(--a-" + a + ")"; }

  function areaPeak(a) {             /* highest point of the Zillow series, which starts in 2015 */
    var z = zhviPts(a); if (z.length < 2) return null;
    var top = z.reduce(function (b, p) { return p[1] > b[1] ? p : b; }), last = z[z.length - 1];
    return {date: top[0], price: top[1], drop: 1 - last[1] / top[1]};
  }
  function mktPeak(a) {
    var k = areaPeak(a); if (!k) return "";
    return " The typical " + esc(NAME[a]) + " home is " + (k.drop > .0005 ? pct(k.drop) + " below its " + fmtD(k.date) + " peak." : "at its peak.");
  }

  function overview() {
    var m = OV[S.ovm], area = S.area, borrowed = false;
    if (S.ovm === "zhvi" && !zhviPts(area).length && area === "river-islands") { area = "lathrop"; borrowed = true; }
    var all = pts(area, S.ovm), p = clip(all, S.rg);
    $("ovt").textContent = m.name + ": " + NAME[area];
    var h = "";
    if (p.length > 1) {
      var a = p[0], b = p[p.length - 1], share = S.ovm === "cut_share_30d", ch = share ? (b[1] - a[1]) * 100 : (b[1] / a[1] - 1) * 100;
      h = "<b>" + m.val(b[1]) + "</b>" + (ch >= 0 ? "▲ " : "▼ ") + Math.abs(ch).toFixed(1) + (share ? " points" : "%") + " since " + fmtD(a[0], true);
    }
    var k = S.ovm === "zhvi" && areaPeak(area);
    if (k && h) h += '<div class="pk">' + (k.drop > .0005 ? "<b>▼ " + pct(k.drop) + "</b> from its peak of " + usd(k.price) + " in " + fmtD(k.date) : "At its highest value since 2015") + "</div>";
    $("ovh").innerHTML = h;
    $("ovr").innerHTML = Object.keys(RANGES).filter(function (r) { return S.ovm !== "zhvi" || RANGES[r] > 300; }).map(function (r) { return '<button data-r="' + r + '" class="' + (r === S.rg ? "on" : "") + '" aria-pressed="' + (r === S.rg) + '">' + r + "</button>"; }).join("");
    lineChart($("ovp"), [{name: NAME[area], color: "var(--accent)", pts: p}], Object.assign({h: 230, label: m.name + " trend, " + NAME[area],
      empty: S.ovm === "zhvi" ? "No Zillow home value series is available here yet." : null}, m));
    $("ovs").textContent = m.src + (S.ovm === "zhvi" && area === "all" ? " Simple average of the areas Zillow covers." : "") +
      (borrowed ? " Zillow has no separate series for River Islands, so this is the City of Lathrop." : "");
  }

  function trends() {
    var ks = D.areas.map(function (a) { return a.key; });
    $("legend").innerHTML = ks.map(function (k) { return '<button data-a="' + k + '" aria-pressed="' + !hiddenAreas[k] + '"><i class="sw" style="background:' + color(k) + '"></i>' + esc(NAME[k]) + "</button>"; }).join("");
    $("tgrid").innerHTML = Object.keys(OV).map(function (m) { return '<div class="card"><h2>' + OV[m].name + '</h2><div class="plot" data-m="' + m + '"></div><p class="src">' + OV[m].src + (m === "zhvi" ? " River Islands is included in Lathrop." : "") + "</p></div>"; }).join("");
    $("tgrid").querySelectorAll(".plot").forEach(function (el) {
      var m = el.dataset.m;
      lineChart(el, ks.filter(function (k) { return !hiddenAreas[k]; }).map(function (k) { return {name: NAME[k], color: color(k), pts: m === "zhvi" ? clip(pts(k, m), "5Y") : pts(k, m)}; }), Object.assign({label: OV[m].name + " by area"}, OV[m]));
    });
    var head = ["Area", "Homes for sale", "Median price", "Median $/sq ft", "Median days listed", "New in 7 days", "Cut in 30 days", "Typical value", "1-year change", "From peak", "Updated"];
    $("cmp").innerHTML = "<thead><tr>" + head.map(function (h, i) { return '<th class="' + (i ? "num" : "") + '">' + h + "</th>"; }).join("") + "</tr></thead><tbody>" + D.areas.map(function (a) {
      var s = summary(D.homes.filter(function (h) { return h.a === a.key; })), z = zhviPts(a.key), l = z[z.length - 1], y = l && z[z.length - 13], k = areaPeak(a.key);
      var c = [num(s.n), usd(s.price), usd(s.ppsf), num(s.dom == null ? null : Math.round(s.dom)), num(s.fresh), s.n ? pct(s.cuts / s.n, 0) : "–", l ? usd(l[1]) : "–", y ? (l[1] >= y[1] ? "+" : "") + pct(l[1] / y[1] - 1) : "–", k ? (k.drop > .0005 ? "▼ " + pct(k.drop) + " (" + fmtD(k.date) + ")" : "At peak") : "–", a.asof ? fmtD(a.asof) : "not yet"];
      return "<tr><td><b>" + esc(a.name) + "</b></td>" + c.map(function (v) { return '<td class="num">' + v + "</td>"; }).join("") + "</tr>";
    }).join("") + "</tbody>";
  }

  /* ---------- tiles ---------- */
  function summary(hs) {
    return {n: hs.length, price: med(hs.map(function (h) { return h.p; })), ppsf: med(hs.filter(function (h) { return h.sf; }).map(function (h) { return h.p / h.sf; })),
            dom: med(hs.map(function (h) { return ago(h.ld); })), fresh: hs.filter(function (h) { return ago(h.ld) <= 7; }).length,
            cuts: hs.filter(function (h) { return h.cd && ago(h.cd) <= 30; }).length};
  }
  function inArea() { return D.homes.filter(function (h) { return S.area === "all" || h.a === S.area; }); }
  function tiles() {
    var s = summary(inArea());
    var T = [["Homes for sale", num(s.n), ""], ["Median asking price", s.price == null ? "–" : usdk(s.price), ""],
             ["Median $/sq ft", usd(s.ppsf), ""], ["Median days listed", num(s.dom == null ? null : Math.round(s.dom)), ""],
             ["New this week", num(s.fresh), "Show them", "new"], ["Price cut in 30 days", num(s.cuts), s.n ? pct(s.cuts / s.n, 0) + " of homes" : "", "drops"]];
    $("tiles").innerHTML = T.map(function (x) { var tag = x[3] ? "button" : "div"; return "<" + tag + ' class="tile"' + (x[3] ? ' data-go="' + x[3] + '"' : "") + '><div class="k">' + x[0] + '</div><div class="v">' + x[1] + '</div><div class="d">' + x[2] + "</div></" + tag + ">"; }).join("");
  }

  /* ---------- table ---------- */
  var COLS = [["ad", "Home"], ["p", "Price", "num"], ["cut", "Cut", "num", "Drop from the highest asking price of the current listing"], ["pd", "From peak", "num hide-sm", "Drop from the highest price recorded for this home in the last 10 years, listed or sold"], ["cd", "Last cut", "num hide-sm"],
              ["ppsf", "$/sq ft", "num hide-sm"], ["bd", "Bd / ba", "num hide-sm"], ["sf", "Sq ft", "num hide-sm"], ["ld", "Days", "num hide-sm", "Days since listed"],
              ["sr", "Schools", "num hide-sm", "Average rating of one elementary, middle and high school"], ["sc", "Score", "num", "1 to 5, compared with the other homes here"], ["g0", "Val", "gc hide-sm", FN[0]], ["g1", "Cut", "gc hide-sm", FN[1]], ["g2", "Time", "gc hide-sm", FN[2]], ["g3", "HOA", "gc hide-sm", FN[3]]];
  function key(h, k) {
    if (k === "ppsf") return h.sf ? h.p / h.sf : null;
    if (k[0] === "g" && k.length === 2) return h.fp[+k[1]];
    if (k === "cut") return h.cut || null;
    return h[k];
  }
  function filtered() {
    var q = S.q.trim().toLowerCase(), dom = +S.dom;
    return inArea().filter(function (h) {
      var d = ago(h.ld);
      if (S.tab === "drops" && !(h.cd && ago(h.cd) <= 90)) return false;
      if (S.tab === "new" && d > 7) return false;
      if (S.tab === "deals" && !(h.sc >= 4)) return false;
      if (q && (h.ad + " " + h.un + " " + h.c + " " + h.z + " " + h.mls).toLowerCase().indexOf(q) < 0) return false;
      if (S.pmin && h.p < +S.pmin || S.pmax && h.p > +S.pmax) return false;
      if (S.drop && !(h.cd && ago(h.cd) <= +S.drop)) return false;
      if (S.cut && !(h.cut >= +S.cut)) return false;
      if (S.bd && !(h.bd >= +S.bd) || S.ba && !(h.ba >= +S.ba) || S.sf && !(h.sf >= +S.sf)) return false;
      if (S.ty && h.ty !== S.ty) return false;
      if (S.lt && (h.lt === "New Construction") !== (S.lt === "new")) return false;
      if (S.dom && (dom < 0 ? d >= -dom : d < dom)) return false;
      if (S.hoa && (h.hoa || 0) > +S.hoa) return false;
      if (S.peak && !(h.pd >= +S.peak)) return false;
      if (S.sch && !(h.sr >= +S.sch)) return false;
      return true;
    });
  }
  function sorted(rows) {
    var ds = TABSORT[S.tab] || TABSORT.all, k = S.sort || ds[0], asc = S.sort ? S.asc === "1" : ds[1];
    if (k === "ld" && S.sort) asc = !asc;             /* column shows days, data holds the listing date */
    return rows.sort(function (a, b) {
      var x = key(a, k), y = key(b, k);
      if (x == null || y == null) return (x == null) - (y == null) || (a.id < b.id ? -1 : 1);
      var c = typeof x === "string" ? x.localeCompare(y, "en", {numeric: true}) : x - y;
      return (asc ? c : -c) || (a.id < b.id ? -1 : 1);
    });
  }
  function g(x) { return '<span class="g" style="background:' + gcol(x) + '">' + (x == null ? "–" : x) + "</span>"; }
  function table() {
    var rows = sorted(filtered()), ds = TABSORT[S.tab] || TABSORT.all, cur = S.sort || ds[0], asc = S.sort ? S.asc === "1" : cur === "ld" ? true : ds[1];
    $("thead").innerHTML = COLS.map(function (c) { return '<th class="' + (c[2] || "") + (cur === c[0] ? " sorted" + (asc ? " asc" : "") : "") + '" aria-sort="' + (cur === c[0] ? (asc ? "ascending" : "descending") : "none") + '"' + (c[3] ? ' title="' + esc(c[3]) + '"' : "") + '><button data-k="' + c[0] + '">' + c[1] + "</button></th>"; }).join("");
    $("count").textContent = plural(rows.length, "home");
    $("tbody").innerHTML = rows.slice(0, shown).map(function (h) {
      return '<tr data-id="' + esc(h.id) + '"><td><button class="ad">' + esc(h.ad + (h.un ? ", " + h.un : "")) + "</button>" + (h.lt === "New Construction" ? '<span class="tag">New build</span>' : h.lt && h.lt !== "Standard" ? '<span class="tag">' + esc(h.lt) + "</span>" : "") +
        "<small>" + esc(NAME[h.a] + " " + h.z) + (h.bd ? " · " + h.bd + " bd" : "") + (h.ba ? " · " + h.ba + " ba" : "") + "</small></td>" +
        '<td class="num"><b>' + usd(h.p) + "</b></td>" +
        '<td class="num">' + (h.cut > 0 ? '<span class="good">▼ ' + pct(h.cut) + "</span>" : "–") + "</td>" +
        '<td class="num hide-sm">' + (h.pd == null ? '<span title="Price history not collected yet">–</span>' : h.pd > 0 ? '<span class="good" title="Peak ' + usd(h.pk[0]) + ", " + fmtD(h.pk[1], true) + '">▼ ' + pct(h.pd) + "</span>" : "At peak") + "</td>" +
        '<td class="num hide-sm">' + (h.cd ? when(h, h.cd) : "–") + '</td><td class="num hide-sm">' + (h.sf ? usd(h.p / h.sf) : "–") + "</td>" +
        '<td class="num hide-sm">' + (h.bd == null ? "–" : h.bd) + " / " + (h.ba == null ? "–" : h.ba) + '</td><td class="num hide-sm">' + num(h.sf) + '</td><td class="num hide-sm">' + ago(h.ld) + "</td>" +
        '<td class="num hide-sm">' + (h.sr == null ? "–" : h.sr.toFixed(1)) + "</td>" +
        '<td class="num"><span class="badge" style="background:' + SCOL[h.sg] + '" title="' + h.sg + '">' + (h.sc == null ? "n/a" : h.sc.toFixed(2)) + "</span></td>" +
        h.g.map(function (x) { return '<td class="gc hide-sm">' + g(x) + "</td>"; }).join("") + "</tr>";
    }).join("") || '<tr><td colspan="15" class="empty">No homes match these filters. Widen the price range or press Reset.</td></tr>';
    $("more").hidden = rows.length <= shown;
  }

  /* ---------- details ---------- */
  var LV = {E: "Elementary", M: "Middle", H: "High"};
  function events(h) {          /* recorded history, plus changes this site saw after collecting it */
    var ev = (h.ev || []).slice(), last = ev.length ? ev[ev.length - 1][0] : "";
    h.px.forEach(function (p, i) { if (p[0] > last) ev.push([p[0], h.ev && ev.length ? "Price changed" : i ? "Price changed" : "Listed", p[1]]); });
    return ev;
  }
  function historyRows(ev, h) {
    return ev.map(function (e, i) {
      var c = i ? e[2] / ev[i - 1][2] - 1 : null;
      return "<tr><td>" + (e[0] === h.ax ? "About " : "") + fmtD(e[0], true) + "</td><td>" + esc(e[1]) + '</td><td class="num">' + usd(e[2]) + '</td><td class="num">' +
        (!c ? "" : (c < 0 ? "▼ " : "▲ ") + pct(Math.abs(c))) + "</td></tr>";
    }).reverse().join("");
  }
  function schoolsHtml(h) {
    if (!h.s) return '<p class="sub">Not collected yet for this home.</p>';
    if (!h.s.length) return '<p class="sub">No schools were listed for this home.</p>';
    var any = h.s.some(function (x) { return x[2]; });
    return "<table><tr><th>School</th><th>Level</th><th class=\"num\">Rating</th><th class=\"num\">Miles</th></tr>" + h.s.map(function (x) {
      var s = D.schools[x[0]];
      return "<tr><td><b>" + esc(s[0]) + "</b>" + (x[2] ? '<span class="tag">Assigned</span>' : "") + (s[3] && s[3] !== "public" ? "<small>" + esc(s[3][0].toUpperCase() + s[3].slice(1)) + "</small>" : "") + "</td><td>" +
        (s[2].split("").map(function (c) { return LV[c]; }).join(", ") || "–") + '</td><td class="num"><b>' + (s[1] == null ? "Not rated" : s[1] + "/10") + '</b></td><td class="num">' + (x[1] == null ? "–" : x[1].toFixed(1)) + "</td></tr>";
    }).join("") + '</table><p class="src">' + (any ? "Assigned schools are the ones Realtor.com links to this address. " : "These are nearby schools, not necessarily the assigned ones. ") +
      "Confirm the attendance zone with the school district. Ratings are GreatSchools scores out of 10, as shown on Realtor.com, and lean heavily on test results.</p>";
  }
  function openHome(id) {
    var h = D.homes.filter(function (x) { return x.id === id; })[0]; if (!h) return;
    var ev = events(h), za = h.a === "river-islands" && !zhviPts(h.a).length ? "lathrop" : h.a;
    var full = h.ad + (h.un ? " " + h.un : "") + ", " + h.c + ", CA " + h.z, e = encodeURIComponent;
    var diff = h.ex ? h.p / h.ex - 1 : null;
    var F = [["Beds / baths", (h.bd == null ? "–" : h.bd) + " / " + (h.ba == null ? "–" : h.ba)], ["Size", h.sf ? num(h.sf) + " sq ft" : "–"], ["Price per sq ft", h.sf ? usd(h.p / h.sf) : "–"],
             ["Lot", h.lot ? num(h.lot) + " sq ft" : "–"], ["Built", h.yr || "–"], ["Type", h.ty || "–"], ["HOA", h.hoa ? usd(h.hoa) + "/mo" : "None reported"], ["Listed", fmtD(h.ld, true)]].concat(h.mls ? [["MLS number", h.mls]] : []);
    $("detail").innerHTML = "<h2>" + esc(h.ad + (h.un ? ", " + h.un : "")) + '</h2><div class="sub">' + esc(h.c + ", CA " + h.z) + (h.a === "river-islands" ? " · River Islands" : "") + "</div>" +
      '<div class="dhead"><span class="big">' + usd(h.p) + "</span>" + (h.cut > 0 ? '<span class="good">▼ ' + usd(h.hi - h.p) + " (" + pct(h.cut) + ") below this listing's highest price</span>" : "") + "</div>" +
      (h.pd == null ? "" : '<p class="sub">' + (h.pd > 0 ? "<b>" + pct(h.pd) + " below its 10-year peak</b> of " + usd(h.pk[0]) + " (" + esc(h.pk[2].toLowerCase()) + ", " + fmtD(h.pk[1], true) + ")." : "Now at its highest recorded price in 10 years.") + mktPeak(za) + "</p>") +
      '<div class="lk">' + (h.u ? [["View on Realtor.com", h.u]] : []).concat([["Search Zillow", "https://www.zillow.com/homes/" + e(full) + "_rb/"], ["Search Redfin", "https://www.google.com/search?q=" + e(full + " site:redfin.com")], ["Open map", "https://www.google.com/maps/search/?api=1&query=" + e(full)]]).map(function (l) { return '<a target="_blank" rel="noopener noreferrer" href="' + esc(l[1]) + '">' + l[0] + "</a>"; }).join("") + "</div>" +
      '<div class="facts">' + F.map(function (f) { return "<div><span>" + f[0] + "</span>" + esc(f[1]) + "</div>"; }).join("") + "</div>" +
      "<h3>Deal score</h3>" + (h.sc == null ? '<p class="sub">Not scored because the listing has no square footage.</p>' :
        '<div class="dhead" style="margin:4px 0"><span class="badge" style="background:' + SCOL[h.sg] + ';font-size:14px">' + h.sc.toFixed(2) + " · " + h.sg + "</span></div>" +
        '<p class="sub">Homes this size in ' + esc(NAME[h.a]) + " ask about " + usd(h.ex) + ". This one asks " + (Math.abs(diff) < .005 ? "about the same" : pct(Math.abs(diff)) + (diff < 0 ? " less" : " more")) + ".</p>") +
      "<table>" + FN.map(function (n, i) { return "<tr><td><b>" + n + "</b><small>" + FTXT[i] + "</small></td><td>" + g(h.g[i]) + '</td><td><span class="pbar" title="Percentile ' + (h.fp[i] == null ? "n/a" : h.fp[i]) + '"><i style="width:' + (h.fp[i] || 0) + '%"></i></span></td></tr>'; }).join("") + "</table>" +
      "<h3>Schools" + (h.sr == null ? "" : " (average " + h.sr.toFixed(1) + "/10)") + "</h3>" + schoolsHtml(h) +
      '<h3>Price history, last 10 years</h3><div class="legend" style="margin:4px 0"><span><i class="sw" style="background:var(--accent);height:10px;width:10px;border-radius:5px"></i> This home</span><span><i class="sw" style="background:#8a97a3"></i> Typical home in ' + esc(NAME[za]) + '</span></div><div class="plot" id="pxp"></div><table>' + historyRows(ev, h) + "</table>" +
      '<p class="src">' + (h.ev ? "Sales and listings recorded on Realtor.com, collected " + fmtD(h.dd, true) + ". Sales missing from public records can\'t be shown." : "Earlier sales haven\'t been collected yet for this home.") + ' The grey line is the Zillow Home Value Index for the whole area, not an estimate for this home.' + (h.of ? " Listed by " + esc(h.of) + "." : "") + " Last checked " + fmtD(h.ls, true) + ".</p>";
    lastFocus = document.activeElement;
    $("drawer").inert = false; $("drawer").classList.add("open"); $("shade").classList.add("open"); $("drawer").scrollTop = 0;
    var from = t(TODAY) - 3652 * 864e5, keep = function (p) { return t(p[0]) >= from; };
    lineChart($("pxp"), [{name: "Typical in " + NAME[za], color: "#8a97a3", pts: zhviPts(za).filter(keep)},
      {name: "This home", color: "var(--accent)", dots: 1, pts: ev.filter(keep).map(function (e) { return [e[0], e[2], e[1]]; })}],
      {h: 210, axis: kAxis, val: usd, label: "Recorded prices of this home and the typical home value in the area over 10 years", empty: "Only one price is known so far."});
    $("close").focus();
  }
  function closeHome() { $("drawer").classList.remove("open"); $("shade").classList.remove("open"); $("drawer").inert = true; if (lastFocus && lastFocus.isConnected) lastFocus.focus(); }

  /* ---------- wiring ---------- */
  var FILT = ["q", "pmin", "pmax", "drop", "cut", "bd", "ba", "sf", "ty", "lt", "dom", "hoa", "sch", "peak"];
  function render() {
    writeHash();
    $("title").textContent = S.area === "all" ? "Homes for sale" : "Homes for sale in " + NAME[S.area];
    $("areas").innerHTML = [{key: "all", name: "All areas"}].concat(D.areas).map(function (a) { var n = a.key === "all" ? D.homes.length : D.homes.filter(function (h) { return h.a === a.key; }).length; return '<button data-a="' + a.key + '" class="' + (S.area === a.key ? "on" : "") + '" aria-pressed="' + (S.area === a.key) + '">' + esc(a.name) + " <small>" + num(n) + "</small></button>"; }).join("");
    var a = D.areas.filter(function (x) { return x.key === S.area; })[0], stale = D.areas.map(function (x) { return x.asof; }).filter(Boolean).sort();
    $("asof").textContent = a ? "Listings updated " + (a.asof ? fmtD(a.asof, true) : "never") : "Listings updated " + (stale[0] === stale[stale.length - 1] ? fmtD(TODAY, true) : "between " + fmtD(stale[0]) + " and " + fmtD(TODAY, true) + ", depending on the area");
    var hs = inArea(), nd = hs.filter(function (h) { return h.s; }).length;
    $("cov").textContent = nd < hs.length ? "Schools and 10-year prices collected for " + num(nd) + " of " + plural(hs.length, "home") + ". More are added every night." : "";
    $("anote").textContent = a ? a.note : "";
    document.querySelectorAll("#tabs button").forEach(function (b) { b.classList.toggle("on", b.dataset.tab === S.tab); b.setAttribute("role", "tab"); b.setAttribute("aria-selected", b.dataset.tab === S.tab); });
    FILT.forEach(function (k) { if ($(k).value !== S[k]) $(k).value = S[k]; });
    $("ovm").value = S.ovm;
    tiles(); overview();
    $("listview").hidden = S.tab === "trends"; $("trendview").hidden = S.tab !== "trends";
    if (S.tab === "trends") trends(); else table();
  }
  var steps = []; for (var v = 200000; v < 1000000; v += 50000) steps.push(v); for (; v <= 2000000; v += 250000) steps.push(v); steps.push(2500000, 3000000);
  function opts(l) { return '<option value="">' + l + "</option>" + steps.map(function (s) { return '<option value="' + s + '">' + usd(s) + "</option>"; }).join(""); }
  $("pmin").innerHTML = opts("No min price"); $("pmax").innerHTML = opts("No max price");
  Array.from(new Set(D.homes.map(function (h) { return h.ty; }))).filter(Boolean).sort().forEach(function (x) { $("ty").add(new Option(x, x)); });
  FILT.forEach(function (k) { $(k).addEventListener(k === "q" ? "input" : "change", function () {
    S[k] = this.value; shown = PAGE;
    if (S.pmin && S.pmax && +S.pmin > +S.pmax) { var x = S.pmin; S.pmin = S.pmax; S.pmax = x; $("pmin").value = S.pmin; $("pmax").value = S.pmax; }
    writeHash(); table();
  }); });
  $("reset").onclick = function () { FILT.forEach(function (k) { S[k] = ""; }); shown = PAGE; render(); };
  $("areas").onclick = function (e) { var b = e.target.closest("button"); if (b) { S.area = b.dataset.a; shown = PAGE; render(); } };
  function go(tab) { S.tab = tab; S.sort = S.asc = ""; shown = PAGE; render(); }
  $("tabs").onclick = function (e) { var b = e.target.closest("button"); if (b) go(b.dataset.tab); };
  $("tiles").onclick = function (e) { var b = e.target.closest("[data-go]"); if (b) { go(b.dataset.go); $("tabs").scrollIntoView({block: "nearest"}); } };
  $("thead").onclick = function (e) {
    var b = e.target.closest("button"); if (!b) return;
    var k = b.dataset.k, was = b.parentNode.classList.contains("sorted"), isAsc = b.parentNode.classList.contains("asc");
    S.sort = k; S.asc = (was ? !isAsc : k === "ad") ? "1" : ""; writeHash(); table();
    $("thead").querySelector('[data-k="' + k + '"]').focus();
  };
  $("tbody").onclick = function (e) { var r = e.target.closest("tr[data-id]"); if (r) { var b = r.querySelector(".ad"); b.focus({preventScroll: true}); openHome(r.dataset.id); } };
  $("more").onclick = function () { shown += PAGE; table(); };
  $("ovm").onchange = function () { S.ovm = this.value; S.rg = S.ovm === "zhvi" ? "5Y" : "Max"; writeHash(); overview(); };
  $("ovr").onclick = function (e) { var b = e.target.closest("button"); if (b) { S.rg = b.dataset.r; writeHash(); overview(); } };
  $("legend").onclick = function (e) { var b = e.target.closest("button"); if (b) { hiddenAreas[b.dataset.a] = !hiddenAreas[b.dataset.a]; trends(); } };
  $("close").onclick = $("shade").onclick = closeHome;
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && $("drawer").classList.contains("open")) closeHome(); });
  window.addEventListener("hashchange", function () { readHash(); render(); });
  var rz, lw = innerWidth; window.addEventListener("resize", function () { if (innerWidth === lw) return; lw = innerWidth; clearTimeout(rz); rz = setTimeout(function () { overview(); if (S.tab === "trends") trends(); }, 150); });
  $("demo").hidden = !D.demo;
  $("src").textContent = D.source;
  $("built").textContent = "HomeWatch " + D.version + ". Page built " + D.built + ".";
  readHash(); render();
})();
