"use strict";
const D = window.QATAR, W = window.WORDS, F = D.facts;
const $ = id => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const MAROON = "#8a1538", INK = "#16181d", SOFT = "#5b626d", GREY = "#9aa1ab", RULE = "#e3e6ea";
const isRent = k => k.startsWith("rent");
const RECENT = (+F.to.slice(2, 4) - 1) * 100 + +F.to.slice(5, 7);      // year-month, 12 months before the last sale
const slug = p => p.en.toLowerCase().replace(/[^a-z0-9]+/g, "-");

let lang = "en", T = W.en;
let S = { kind: "land", place: null, size: 600, price: 2500000, beds: 2, furn: 0 };

/* ---------- helpers */
const fill = (s, o) => s.replace(/\{(\w+)\}/g, (_, k) => o[k] ?? "");
const num = n => Math.round(n).toLocaleString("en-US");
const money = v => v >= 999500 ? fill(T.m, { x: (v / 1e6).toFixed(v < 1e7 ? 2 : 1) }) : num(v >= 1e5 ? Math.round(v / 1000) * 1000 : v >= 2e4 ? Math.round(v / 100) * 100 : Math.round(v / 10) * 10);
const nameOf = i => D.places[i][lang];
const monthYear = (y, m, style = "short") => new Intl.DateTimeFormat(lang === "ar" ? "ar-QA-u-nu-latn-ca-gregory" : "en-GB", { month: style, year: "numeric" }).format(new Date(Date.UTC(y, m - 1, 15)));
const pct = x => (x * 100).toFixed(x < .0995 ? 1 : 0) + "%";
function el(tag, attrs, parent, text) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text != null) e.textContent = text;
  if (parent) parent.appendChild(e);
  return e;
}
function tip(html, ev) {
  const t = $("tip");
  if (!html) { t.hidden = true; return; }
  t.innerHTML = html; t.hidden = false;
  const r = t.getBoundingClientRect();
  t.style.left = Math.max(8, Math.min(innerWidth - r.width - 8, ev.clientX - r.width / 2)) + "px";
  t.style.top = (ev.clientY - r.height - 16 < 8 ? ev.clientY + 22 : ev.clientY - r.height - 16) + "px";
}
async function copy(text, button, done, back) {
  try { await navigator.clipboard.writeText(text); }
  catch { const a = document.createElement("textarea"); a.value = text; document.body.append(a); a.select(); document.execCommand("copy"); a.remove(); }
  button.textContent = done; setTimeout(() => { button.textContent = back; }, 2000);
}

/* ---------- the estimate */
function estimate(s) {
  const k = D.kinds[s.kind], p = k.p[s.place];
  if (!isRent(s.kind)) {                         // [size up to, low, middle, high, ...]: exactly the model's steps
    const e = p.e; let i = 0;
    while (i < e.length - 4 && e[i] < s.size) i += 4;
    return { lo: e[i + 1] * s.size, mid: e[i + 2] * s.size, hi: e[i + 3] * s.size };
  }
  const sizes = k.beds[s.beds].sizes, e = p.b[s.beds], off = s.furn * sizes.length * 3;
  const x = Math.log(Math.max(sizes[0], Math.min(sizes[sizes.length - 1], s.size)));
  let i = 0;
  while (i < sizes.length - 2 && Math.log(sizes[i + 1]) < x) i++;
  const w = (x - Math.log(sizes[i])) / (Math.log(sizes[i + 1]) - Math.log(sizes[i]));
  const [lo, mid, hi] = [0, 1, 2].map(j => e[off + i * 3 + j] * (1 - w) + e[off + i * 3 + 3 + j] * w);
  return { lo, mid, hi };
}
const limits = s => { const z = isRent(s.kind) ? D.kinds[s.kind].beds[s.beds].sizes : D.kinds[s.kind].lim; return [z[0], z[z.length - 1]]; };
const busiest = kind => Object.entries(D.kinds[kind].p).sort((a, b) => b[1].n - a[1].n).map(x => +x[0]);

function settle(changed) {                       // keep the choices possible after a change
  const k = D.kinds[S.kind];
  if (changed === "kind") S.price = null;       // a sale price means nothing as a rent
  if (!k.p[S.place]) S.place = busiest(S.kind)[0];
  if (isRent(S.kind)) {
    const beds = Object.keys(k.p[S.place].b).map(Number);
    if (!beds.includes(+S.beds)) { S.beds = beds.reduce((a, b) => Math.abs(b - S.beds) < Math.abs(a - S.beds) ? b : a); changed = "beds"; }
    if (changed === "kind" || changed === "beds") S.size = k.beds[S.beds].a;
  } else if (changed === "kind") S.size = k.p[S.place].a;
  const [a, b] = limits(S);
  S.size = Math.max(a, Math.min(b, S.size));
}

/* ---------- the fields */
function field(name, label) {
  const f = document.createElement("label"), t = document.createElement("span");
  f.className = "field " + name; t.textContent = label; f.append(t);
  return f;
}
function list(name, label, options, value) {
  const f = field(name, label), s = document.createElement("select"), v = document.createElement("strong");
  f.classList.add("list"); s.dataset.f = name;
  for (const o of options) {
    if (o.group) { const g = document.createElement("optgroup"); g.label = o.group; o.items.forEach(i => g.append(new Option(i[1], i[0]))); s.append(g); }
    else s.append(new Option(o[1], o[0]));
  }
  s.value = value; v.textContent = s.selectedOptions[0].text; v.setAttribute("aria-hidden", "true");
  s.onchange = () => { S[name] = name === "kind" ? s.value : +s.value; settle(name); fields(name); draw(); };
  f.append(v, s);
  return f;
}
function entry(name, label, value, unit) {
  const f = field(name, label), e = document.createElement("span"), i = document.createElement("input"), u = document.createElement("i");
  e.className = "entry"; u.textContent = unit; f.lastChild.after(e);
  i.type = "text"; i.inputMode = "numeric"; i.dataset.f = name; i.dir = value ? "ltr" : "auto"; i.autocomplete = "off";
  if (name === "price") i.placeholder = T.any;
  i.value = value ? num(value) : "";
  const read = () => {
    const west = i.value.replace(/[٠-٩]/g, d => "٠١٢٣٤٥٦٧٨٩".indexOf(d)).split(/[.٫]/)[0];
    return +west.replace(/\D/g, "").slice(0, 11) || null;
  };
  i.oninput = () => {
    const v = read(); i.value = v ? num(v) : ""; i.dir = v ? "ltr" : "auto";
    if (name === "price") S.price = v;
    else if (v) { const [a, b] = limits(S); if (v >= a && v <= b) S.size = v; }
    draw();
  };
  if (name === "size") i.onchange = () => { S.size = read() || S.size; settle(); i.value = num(S.size); draw(); };
  i.onfocus = () => i.select();
  if (name === "price" && lang === "en") e.append(u, i); else e.append(i, u);
  return f;
}
function fields(focus) {
  const box = $("fields"), rent = isRent(S.kind), kd = D.kinds[S.kind], L = T.labels;
  $("tabs").textContent = "";
  for (const [r, text] of [[false, T.buyTab], [true, T.rentTab]]) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = text; b.setAttribute("aria-pressed", r === rent);
    b.onclick = () => { if (r === rent) return; S.kind = r ? (S.kind === "home" ? "rentvilla" : "rentflat") : (S.kind === "rentvilla" ? "home" : "flat"); settle("kind"); fields(); draw(); };
    $("tabs").append(b);
  }
  const all = Object.keys(kd.p).map(Number).sort((a, b) => nameOf(a).localeCompare(nameOf(b), lang, { numeric: true })), name = i => [i, nameOf(i)];
  box.textContent = ""; box.className = "fields" + (rent ? " rent" : "");
  box.append(list("kind", L.kind, Object.keys(D.kinds).filter(k => isRent(k) === rent).map(k => [k, T.types[k]]), S.kind),
    list("place", L.place, [{ group: rent ? T.busiestRent : T.busiest, items: busiest(S.kind).slice(0, 8).map(name) }, { group: T.all, items: all.map(name) }], S.place));
  if (rent) box.append(list("beds", L.beds, Object.keys(kd.p[S.place].b).map(b => [b, T.beds(b)]), S.beds), list("furn", L.furn, Object.entries(T.furn), S.furn));
  box.append(entry("size", S.kind === "land" || S.kind === "home" ? L.plot : L.size, S.size, T.sqm), entry("price", rent ? L.rent : L.price, S.price, T.cur));
  if (focus) box.querySelector(`[data-f="${focus}"]`)?.focus({ preventScroll: true });
}

/* ---------- the answer */
function draw() {
  const e = estimate(S), rent = isRent(S.kind), n = D.kinds[S.kind].p[S.place].n;
  const gap = rent ? 0 : recentGap(S.kind, S.place, S.size, e.mid), far = Math.abs(gap) > .12;
  const side = k => S.price > e.hi * k ? "above" : S.price < e.lo * k ? "below" : "inside";
  // Where recent open sales disagree with the estimate, answer only if both say the same
  const v = !S.price ? null : far && side(1) !== side(1 + gap) ? "unsure" : side(1);
  const range = { lo: money(e.lo), hi: money(e.hi), mid: money(e.mid) };
  $("verdict").className = "verdict " + (v || "");
  $("verdict").textContent = v ? fill(T[v], { d: money(v === "above" ? S.price - e.hi : e.lo - S.price) }) : fill(rent ? T.aroundRent : T.around, range);
  const rows = [[T.usual, fill(T.span, range)], [rent ? T.typicalRent : T.typical, fill(T.sum, { x: range.mid })]];
  if (S.price) { const d = Math.round((S.price / e.mid - 1) * 100); rows.push([T.versus, `<bdi dir="ltr">${d > 0 ? "+" : d < 0 ? "−" : ""}${num(Math.abs(d))}%</bdi>`]); }
  $("stats").innerHTML = rows.map(r => `<div><dt>${r[0]}</dt><dd>${r[1]}</dd></div>`).join("");
  $("note").textContent = [!rent && n < 10 ? fill(T.few, { n }) : "", far ? fill(gap > 0 ? T.gapUp : T.gapDown, { g: Math.round(Math.abs(gap) * 100) }) : ""].join(" ").trim();
  strip(e, v);
  elsewhere(e);
  history.replaceState(null, "", "#" + new URLSearchParams({ k: S.kind, in: slug(D.places[S.place]), m2: Math.round(S.size), ...(S.price ? { qar: S.price } : {}), ...(rent ? { beds: S.beds, f: S.furn } : {}), ...(lang === "ar" ? { lang } : {}) }));
}
function recentGap(kind, place, size, mid) {      // how far recent open sales sit from the estimate
  const late = (D.kinds[kind].p[place].s || []).filter(d => d[0] >= RECENT && d[1] >= size * .75 && d[1] <= size * 1.33).map(d => d[2] / d[1] * size).sort((a, b) => a - b);
  return late.length >= 8 ? late[Math.floor((late.length - 1) / 2)] / mid - 1 : 0;
}
function strip(e, v) {
  const all = D.kinds[S.kind].p[S.place].s || [];
  let near = all.filter(d => d[1] >= S.size / 2 && d[1] <= S.size * 2);
  if (near.length < 8) near = all;
  const pts = near.map(d => ({ d, x: d[2] / d[1] * S.size })).sort((a, b) => a.x - b.x || b.d[0] - a.d[0]);
  const svg = $("strip"), w = svg.clientWidth || 640, top = 34, room = pts.length ? 132 : 40;
  const q = f => pts[Math.floor(f * (pts.length - 1))].x;
  let lo = Math.min(e.lo, pts.length ? q(.03) : e.lo), hi = Math.max(e.hi, pts.length ? q(.97) : e.hi);
  if (S.price) { lo = Math.min(lo, Math.max(S.price, e.lo * .4)); hi = Math.max(hi, Math.min(S.price, e.hi * 1.8)); }
  const pad = (hi - lo) * .07; lo = Math.max(0, lo - pad); hi += pad;
  const X = x => (x - lo) / (hi - lo) * w;
  // The largest dots that still fit the height
  let r = 5, cols;
  for (; ; r -= .3) {
    cols = {};
    for (const p of pts) { p.row = 0; if (p.x < lo || p.x > hi) continue; const c = Math.round(X(p.x) / (r * 2 + 1)); p.cx = c * (r * 2 + 1); p.row = cols[c] = (cols[c] || 0) + 1; }
    if (r <= 2.6 || Math.max(1, ...Object.values(cols)) * (r * 2 + 1) <= room) break;
  }
  const step = Math.min(r * 2 + 1, room / Math.max(1, ...Object.values(cols)));     // a very tall stack is squeezed
  const base = top + room + 4, h = base + 26, tone = { above: MAROON, inside: "#17734a", below: "#1d5b9e" }[v] || INK;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`); svg.style.height = h + "px"; svg.setAttribute("aria-label", T.stripLabel);
  svg.textContent = "";
  el("rect", { x: X(e.lo), y: top, width: X(e.hi) - X(e.lo), height: base - top, fill: "#eceff2" }, svg);
  el("line", { x1: 0, x2: w, y1: base, y2: base, stroke: "#c3c9d1" }, svg);
  for (const p of pts) {
    if (!p.row) continue;
    const c = el("circle", { cx: p.cx, cy: base - r - 1 - (p.row - 1) * step, r, fill: p.d[0] >= RECENT ? "#4d5561" : "#aab2bc" }, svg);
    c.onpointermove = ev => tip(fill(T.dotTip, { price: (lang === "en" ? "QAR " : "") + num(p.d[2]), size: num(p.d[1]), date: monthYear(2000 + Math.floor(p.d[0] / 100), p.d[0] % 100) }), ev);
    c.onpointerleave = () => tip();
  }
  const label = (x, y, text, o = {}) => {
    const t = el("text", { x, y, "text-anchor": "middle", "font-size": 13, fill: SOFT, direction: lang === "ar" ? "rtl" : "ltr", ...o }, svg, text), half = t.getBBox().width / 2 + 9;
    const at = Math.max(half, Math.min(w - half, x)); t.setAttribute("x", at);
    return [t, at - half, half * 2];
  };
  label(X(e.lo), base + 20, money(e.lo)); label(X(e.hi), base + 20, money(e.hi));
  {                                              // the visitor's price, or the typical one until there is a price
    const x = Math.max(6, Math.min(w - 6, X(S.price || e.mid)));
    el("line", { x1: x, x2: x, y1: 22, y2: base, stroke: tone, "stroke-width": 2 }, svg);
    el("circle", { cx: x, cy: base, r: 5, fill: tone, stroke: "#fff", "stroke-width": 2 }, svg);
    const [t, left, wide] = label(x, 16, S.price ? T.yours : isRent(S.kind) ? T.typicalRent : T.typical, { fill: "#fff", "font-weight": 500 });
    svg.insertBefore(el("rect", { x: left, y: 0, width: wide, height: 24, rx: 5, fill: tone }), t);
  }
  $("stripnote").textContent = fill(isRent(S.kind) ? T.dotsRent : !pts.length ? T.dotsNone : T.dotsBuy, { odds: T.odds[S.kind], size: num(S.size), since: S.kind === "flat" ? monthYear(2025, 8, "long") : monthYear(2023, 12, "long") });
}

/* ---------- the same money elsewhere */
function buys(kind, place, money_) {             // the size whose middle estimate is this much money
  const e = D.kinds[kind].p[place].e, [a] = D.kinds[kind].lim;
  let from = a;
  for (let i = 0; i < e.length; i += 4) {
    const size = money_ / e[i + 2];
    if (size <= e[i]) return i === 0 && size < a ? null : Math.max(from, size);
    from = e[i];
  }
  return null;
}
function elsewhere(e) {
  const rent = isRent(S.kind), kd = D.kinds[S.kind], money_ = S.price || e.mid, box = $("elseList");
  const go = i => { S.place = i; if (!rent) { const m2 = found.find(f => f.i === i).v; S.price = Math.round(money_); S.size = Math.round(m2); } settle(); fields(); draw(); $("check").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); };
  const value = i => {
    if (!rent) return buys(S.kind, i, money_);
    return kd.p[i].b[S.beds] ? estimate({ ...S, place: i }).mid : null;
  };
  let found = busiest(S.kind).filter(i => i !== S.place && kd.p[i].n >= (rent ? 40 : S.kind === "flat" ? 15 : 25)).map(i => ({ i, v: value(i) })).filter(f => f.v && (rent || Math.abs(recentGap(S.kind, f.i, f.v, money_)) <= .12));
  found.sort((a, b) => b.v - a.v);
  const want = innerWidth < 560 ? 5 : 6;         // an even spread, from the most to the least
  if (found.length > want - 1) found = Array.from({ length: want - 1 }, (_, j) => found[Math.round(j * (found.length - 1) / (want - 2))]);
  const mine = value(S.place);
  if (mine) found.push({ i: S.place, v: mine });
  found.sort((a, b) => b.v - a.v);
  $("else").hidden = found.length < 3;
  if (found.length < 3) return;
  $("elseH").textContent = rent ? T.elseHRent : fill(T.elseH, { x: money(money_) });
  $("elseP").textContent = rent ? fill(T.elsePRent, { what: [T.beds(S.beds), T.furn[S.furn], num(S.size) + (lang === "ar" ? " م²" : " m²")].join(lang === "ar" ? "، " : ", ") }) : T.elseP[S.kind];
  box.className = rent ? "rents" : "plots"; box.textContent = "";
  const max = found[0].v, space = (box.clientWidth || 1100) - 20 * (found.length - 1), sides = found.map(f => Math.sqrt(f.v));
  const scale = box.clientWidth < 812 ? (box.clientWidth - 40) / 3 / sides[0] : Math.min(190, space * sides[0] / sides.reduce((x, y) => x + Math.max(y, sides[0] * .42), 0)) / sides[0];
  found.forEach((f, j) => {
    const b = document.createElement("button"); b.type = "button"; b.onclick = () => go(f.i);
    const here = f.i === S.place;
    if (rent) {
      b.className = here ? "here" : "";
      b.innerHTML = `<span>${nameOf(f.i)}</span><div><i style="width:${f.v / max * 72}%"></i><strong>${qar(f.v)}</strong></div>`;
    } else {
      b.className = "plot" + (here ? " here" : "");
      const px = Math.round(sides[j] * scale);
      b.innerHTML = `<i style="width:${px}px;height:${px}px"></i><strong>${num(f.v)} ${lang === "ar" ? "م²" : "m²"}</strong><span>${nameOf(f.i)}</span>`;
    }
    box.append(b);
  });
}

/* ---------- tested on real sales */
let bag = [], shown;
const qar = v => fill(T.sum, { x: money(v) });
function another() {                             // every sale comes up once before any repeats
  if (!bag.length) bag = D.game.map((_, i) => i).sort(() => Math.random() - .5);
  shown = D.game[bag.pop()];
}
function test() {
  const [kind, k, date, size, price, model] = shown, [y, m] = date.split("-").map(Number), off = Math.abs(model / price - 1);
  $("sale").innerHTML = `<p class="count">${fill(T.soldOn, { date: monthYear(y, m, "long") })}</p><h3>${fill(T["g" + kind[0].toUpperCase() + kind.slice(1)], { size: num(size), place: nameOf(k) })}</h3>
    <dl class="pair"><div><dt>${T.model}</dt><dd>${qar(model)}</dd></div><div class="real"><dt>${T.actual}</dt><dd>${qar(price)}</dd></div></dl>
    <svg id="gap" role="img" aria-label="${T.testLabel}"></svg>
    <p>${off < .0005 ? T.exact : fill(model > price ? T.high : T.low, { p: pct(off) })}</p>
    <button class="go" id="more" type="button">${T.more}</button>`;
  const svg = $("gap"), w = svg.clientWidth || 600, lo = Math.min(price, model) * .5, hi = Math.max(price, model) * 1.25, X = v => (v - lo) / (hi - lo) * w;
  svg.setAttribute("viewBox", `0 0 ${w} 24`);
  el("line", { x1: 0, x2: w, y1: 12, y2: 12, stroke: RULE, "stroke-width": 6, "stroke-linecap": "round" }, svg);
  el("line", { x1: X(price), x2: X(model), y1: 12, y2: 12, stroke: GREY, "stroke-width": 6 }, svg);
  el("circle", { cx: X(model), cy: 12, r: 8, fill: "#4d5561", stroke: "#fff", "stroke-width": 2 }, svg);
  el("circle", { cx: X(price), cy: 12, r: 8, fill: MAROON, stroke: "#fff", "stroke-width": 2 }, svg);
  $("more").onclick = () => { another(); test(); $("more").focus({ preventScroll: true }); };
}

/* ---------- the finding */
function lines() {
  const svg = $("lines"), w = svg.clientWidth || 640, h = svg.clientHeight || 350, d = F.index, end = lang === "ar" ? 118 : 116;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`); svg.setAttribute("aria-label", T.linesLabel); svg.textContent = "";
  const X = i => 34 + i / (d.length - 1) * (w - 34 - end), Y = v => h - 30 - (v - 92) / (126 - 92) * (h - 44);
  for (const v of [100, 110, 120]) {
    el("line", { x1: 34, x2: w - end, y1: Y(v), y2: Y(v), stroke: v === 100 ? GREY : RULE }, svg);
    el("text", { x: 26, y: Y(v) + 4, "text-anchor": "end", "font-size": 13, fill: SOFT }, svg, v);
  }
  d.forEach((r, i) => r[0].endsWith("Q1") && (w > 460 || +r[0].slice(0, 4) % 2 === 0) && el("text", { x: X(i), y: h - 6, "text-anchor": "middle", "font-size": 13, fill: SOFT }, svg, r[0].slice(0, 4)));
  el("path", { d: "M" + d.map((r, i) => `${X(i)} ${Y(r[2])}`).join("L") + "L" + d.map((r, i) => `${X(i)} ${Y(r[3])}`).reverse().join("L") + "Z", fill: MAROON, opacity: .12 }, svg);
  for (const [j, c, name] of [[4, GREY, T.naive], [1, MAROON, T.idx]]) {
    el("path", { d: "M" + d.map((r, i) => `${X(i)} ${Y(r[j])}`).join("L"), fill: "none", stroke: c, "stroke-width": 3, "stroke-linejoin": "round" }, svg);
    const last = d[d.length - 1][j], x = X(d.length - 1);
    el("circle", { cx: x, cy: Y(last), r: 5, fill: c, stroke: "#fff", "stroke-width": 2 }, svg);
    el("text", { x: x + 12, y: Y(last) - 3, "font-size": 22, "font-weight": 500, fill: c === GREY ? SOFT : MAROON }, svg, "+" + Math.round(last - 100) + "%");
    el("text", { x: x + 12, y: Y(last) + 15, "font-size": 13, fill: SOFT }, svg, name);
  }
  const hair = el("line", { y1: 8, y2: h - 26, stroke: INK, "stroke-width": 1, visibility: "hidden" }, svg);
  const pad = el("rect", { x: 0, y: 0, width: w, height: h, fill: "transparent" }, svg);
  pad.onpointermove = ev => {
    const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(d.length - 1, Math.round((ev.clientX - r.left - 34) / (w - 34 - end) * (d.length - 1)))), q = d[i], n = +q[0][5];
    hair.setAttribute("x1", X(i)); hair.setAttribute("x2", X(i)); hair.setAttribute("visibility", "visible");
    tip(`<b>${monthYear(+q[0].slice(0, 4), n * 3 - 2)} – ${monthYear(+q[0].slice(0, 4), n * 3)}</b><br>${T.naive}: ${q[4].toFixed(1)}<br>${T.idx}: ${q[1].toFixed(1)}`, ev);
  };
  pad.onpointerleave = () => { tip(); hair.setAttribute("visibility", "hidden"); };
}
function mix() {
  $("mix").innerHTML = ["2020", "2026"].map(y => {
    const l = F.land[y], h = F.homes[y];
    return `<p>${fill(T.hundred, { y })}</p><div><i style="width:${l}%;background:#d5dae0">${fill(T.landShare, { n: l })}</i><i style="width:${h}%;background:${MAROON};color:#fff">${fill(T.homeShare, { n: h })}</i><i style="flex:1;padding:0;background:#eef0f3"></i></div>`;
  }).join("");
}

/* ---------- language and start */
function speak(l) {
  lang = l; T = W[l];
  document.documentElement.lang = l; document.documentElement.dir = l === "ar" ? "rtl" : "ltr";
  const last = F.index[F.index.length - 1];
  const facts = { naive: Math.round(last[4] - 100), idx: Math.round(last[1] - 100), lo: last[2].toFixed(1), hi: last[3].toFixed(1), l0: F.land[2020], l1: F.land[2026],
    s: num(F.tested.sales), f: num(F.tested.flat), r: num(F.tested.rent), sales: num(F.sales), flats: num(F.flats), listings: num(F.listings), hs: F.held.sales, hf: F.held.flat, hr: F.held.rent, gn: num(D.game.length), ge: F.game_model_err };
  document.querySelectorAll("[data-t]").forEach(e => { e.textContent = fill(T[e.dataset.t], facts); });
  for (const id of ["method", "limits"]) $(id).innerHTML = T[id].map(s => `<li>${fill(s, facts)}</li>`).join("");
  $("miss").innerHTML = ["rent", "land", "flat", "home"].map(k => `<div><dt>${T.miss[k]}</dt><dd>${F.err[k].toFixed(1)}%</dd></div>`).join("");
  $("lang").textContent = T.other; $("lang").lang = l === "en" ? "ar" : "en"; $("dash").alt = T.dashAlt;
  document.title = T.name;
  fields(); draw(); lines(); mix(); test();
}
function fromLink() {
  const p = new URLSearchParams(location.hash.slice(1)), k = p.get("k");
  if (k && D.kinds[k]) {
    const i = D.places.findIndex(x => slug(x) === p.get("in"));
    S = { kind: k, place: i, size: +p.get("m2") || 0, price: +p.get("qar") || null, beds: +(p.get("beds") ?? 2), furn: p.get("f") === "1" ? 1 : 0 };
    if (!S.size) { const q = S.price; settle("kind"); S.price = q; }
  } else S.place = D.places.findIndex(x => x.en === "Umm Slal Ali");
  settle();
  return p.get("lang") === "ar" ? "ar" : "en";
}
$("lang").onclick = () => speak(lang === "en" ? "ar" : "en");
$("share").onclick = ev => copy(location.href, ev.target, T.copied, T.share);
let wide = innerWidth;
addEventListener("resize", () => { if (innerWidth !== wide) { wide = innerWidth; fields(); draw(); lines(); test(); } });
const first = fromLink();
T = W[first]; lang = first;
another(); speak(first);
document.fonts?.ready.then(() => { draw(); lines(); });
