"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const fmt = (m) => {
  if (m == null) return "—";
  const r = Math.round(m);
  return r >= 60 ? `${Math.floor(r / 60)}h ${String(r % 60).padStart(2, "0")}m` : `${r}m`;
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const NS = "http://www.w3.org/2000/svg";
const tip = $("#tip");

function showTip(evt, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
  let x = evt.clientX + pad, y = evt.clientY + pad;
  if (x + w > innerWidth - 8) x = evt.clientX - w - pad;
  if (y + h > innerHeight - 8) y = evt.clientY - h - pad;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };

function el(tag, attrs = {}, parent) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}

/* ---------- line chart: expected travel time by departure slot ---------- */
function lineChart(w) {
  const slots = w.slots;
  const byExp = Object.fromEntries(w.candidates.map((c) => [c.slot, c]));
  const live = Object.fromEntries(w.live_today.map((l) => [l.slot, l.minutes]));
  const values = [...w.candidates.map((c) => c.expected), ...w.live_today.map((l) => l.minutes)];
  if (!values.length) return null;

  const W = 720, H = 260, m = { t: 16, r: 16, b: 28, l: 44 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const lo = Math.floor((Math.min(...values) - 5) / 15) * 15;
  const hi = Math.ceil((Math.max(...values) + 5) / 15) * 15;
  const x = (i) => m.l + (slots.length === 1 ? iw / 2 : (i / (slots.length - 1)) * iw);
  const y = (v) => m.t + ih - ((v - lo) / (hi - lo)) * ih;

  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Expected travel time by departure time, ${w.label}` });

  for (let v = lo; v <= hi; v += 15) {
    el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v), class: "gridline" }, svg);
    el("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, svg).textContent = fmt(v);
  }
  const every = Math.ceil(slots.length / 9);
  slots.forEach((s, i) => {
    if (i % every === 0 || i === slots.length - 1)
      el("text", { x: x(i), y: H - 8, "text-anchor": "middle" }, svg).textContent = s;
  });

  // "good enough" band
  if (w.good_slots.length) {
    const i0 = slots.indexOf(w.good_slots[0]), i1 = slots.indexOf(w.good_slots[w.good_slots.length - 1]);
    const half = slots.length > 1 ? iw / (slots.length - 1) / 2 : 10;
    el("rect", { x: x(i0) - half, y: m.t, width: x(i1) - x(i0) + half * 2, height: ih, rx: 4, fill: "var(--band)" }, svg);
  }

  const path = (pts) => pts.map((p, k) => `${k ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
  const expPts = slots.map((s, i) => (byExp[s] ? [x(i), y(byExp[s].expected)] : null)).filter(Boolean);
  el("path", { d: path(expPts), fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);

  const livePts = slots.map((s, i) => (live[s] != null ? [x(i), y(live[s])] : null)).filter(Boolean);
  if (livePts.length > 1)
    el("path", { d: path(livePts), fill: "none", stroke: "var(--series-2)", "stroke-width": 2, "stroke-dasharray": "1 5", "stroke-linecap": "round" }, svg);
  livePts.forEach(([px, py]) => el("circle", { cx: px, cy: py, r: 4, fill: "var(--series-2)", stroke: "var(--surface-1)", "stroke-width": 2 }, svg));

  if (w.best) {
    const i = slots.indexOf(w.best.slot);
    const bx = x(i), by = y(w.best.expected_min);
    el("circle", { cx: bx, cy: by, r: 6, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }, svg);
    const t = el("text", { x: bx, y: by - 12, "text-anchor": i > slots.length * 0.8 ? "end" : i < slots.length * 0.2 ? "start" : "middle" }, svg);
    t.textContent = `Best ${w.best.slot} · ${fmt(w.best.expected_min)}`;
    t.style.fill = "var(--text-primary)";
    t.style.fontWeight = "600";
  }

  // crosshair + tooltip
  const cross = el("line", { y1: m.t, y2: m.t + ih, stroke: "var(--text-muted)", "stroke-width": 1, visibility: "hidden" }, svg);
  const hit = el("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent" }, svg);
  hit.addEventListener("mousemove", (evt) => {
    const r = svg.getBoundingClientRect();
    const px = ((evt.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(slots.length - 1, Math.round(((px - m.l) / iw) * (slots.length - 1))));
    const s = slots[i], c = byExp[s];
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    const rows = [];
    if (c) {
      rows.push(["Expected", fmt(c.expected)], ["Arrive ~", c.arrival]);
      if (c.forecast != null) rows.push(["Provider forecast", fmt(c.forecast)]);
      if (c.hist_n) rows.push([`Your ${w.weekday} median (${c.hist_n})`, fmt(c.hist_median)]);
      rows.push(["Bad-day estimate", fmt(c.pessimistic)]);
      if (!c.ok) rows.push(["", `misses ${w.arrive_by} deadline`]);
    }
    if (live[s] != null) rows.push(["Measured today", fmt(live[s])]);
    if (!rows.length) rows.push(["", "no data"]);
    showTip(evt, `<b>Leave ${s}</b>` + rows.map(([k, v]) => `<div class="row"><span>${esc(k)}</span><span>${esc(v)}</span></div>`).join(""));
  });
  hit.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  return svg;
}

/* ---------- heatmap: median minutes by weekday x slot ---------- */
function heatmap(w) {
  const days = Object.keys(w.heatmap);
  if (!days.length) return null;
  const all = days.flatMap((d) => Object.values(w.heatmap[d]).map((v) => v.median));
  const lo = Math.min(...all), hi = Math.max(...all);
  const step = (v) => Math.min(6, Math.floor(((v - lo) / Math.max(1, hi - lo)) * 7));
  const wrap = document.createElement("div");
  wrap.className = "heat";
  const t = document.createElement("table");
  t.innerHTML = `<thead><tr><th></th>${w.slots.map((s, i) => `<th>${i % 2 === 0 ? s : ""}</th>`).join("")}</tr></thead>`;
  const tb = document.createElement("tbody");
  for (const d of days) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<th>${d}</th>`;
    for (const s of w.slots) {
      const v = w.heatmap[d][s];
      const td = document.createElement("td");
      if (!v) { td.className = "empty"; tr.appendChild(td); continue; }
      const k = step(v.median);
      td.style.background = `var(--seq-${k})`;
      td.style.color = k >= 3 ? "#fff" : "#0b0b0b";
      td.textContent = Math.round(v.median);
      td.addEventListener("mousemove", (evt) => showTip(evt,
        `<b>${d} · leave ${s}</b><div class="row"><span>Median</span><span>${fmt(v.median)}</span></div>` +
        `<div class="row"><span>Bad day (p90)</span><span>${fmt(v.p90)}</span></div>` +
        `<div class="row"><span>Samples</span><span>${v.n}</span></div>`));
      td.addEventListener("mouseleave", hideTip);
      tr.appendChild(td);
    }
    tb.appendChild(tr);
  }
  t.appendChild(tb);
  wrap.appendChild(t);
  const scale = document.createElement("div");
  scale.className = "scale";
  scale.innerHTML = `<span>${fmt(lo)}</span>${[0, 1, 2, 3, 4, 5, 6].map((k) => `<i style="background:var(--seq-${k})"></i>`).join("")}<span>${fmt(hi)}</span><span>· median travel time, minutes in cells</span>`;
  wrap.appendChild(scale);
  return wrap;
}

/* ---------- flexible departure: best time in [from, from + within] ---------- */
const toMin = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
const toHHMM = (m) => `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(Math.round(m) % 60).padStart(2, "0")}`;
const istNow = () => new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date());
const istToday = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());

// Expected trip minutes at any minute of the day, interpolated between 15-min slots.
function expectedAt(w, minute) {
  const pts = w.candidates.map((c) => [toMin(c.slot), c.expected]);
  if (!pts.length || minute < pts[0][0] || minute > pts[pts.length - 1][0]) return null;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[i], [x1, y1] = pts[i + 1];
    if (minute >= x0 && minute <= x1) return y0 + ((minute - x0) / (x1 - x0)) * (y1 - y0);
  }
  return pts[pts.length - 1][1];
}

function flexAnswer(w, flex, from, within) {
  const start = toMin(from), opts = [];
  for (let t = start; t <= start + within; t += flex.step) {
    const e = expectedAt(w, t);
    if (e != null) opts.push({ t, e });
  }
  if (!opts.length) return `<div class="flexbox">Outside this window (${w.earliest}–${w.latest}) — no estimate for ${from}–${toHHMM(start + within)}.</div>`;
  const first = opts[0], best = opts.reduce((a, b) => (b.e < a.e ? b : a));
  const wait = first.e - best.e >= flex.min_saving;
  const pick = wait ? best : first;
  const lead = pick.t === start ? `Leave at ${from} — right away` : `Leave at ${toHHMM(pick.t)}`;
  const why = wait
    ? `Waiting ${pick.t - start} min saves ${Math.round(first.e - best.e)} min vs leaving at ${from}.`
    : best.t !== first.t && first.e - best.e >= 1
      ? `Waiting until ${toHHMM(best.t)} saves only ${Math.round(first.e - best.e)} min — not worth it.`
      : `Traffic only gets worse over the next ${within} min.`;
  return `<div class="flexbox"><b>${lead}</b> → ~${fmt(pick.e)}, arrive ~${toHHMM(pick.t + pick.e)}<span class="sub">${why} Estimated from today's curve; for a live check run the <code>leave</code> workflow.</span></div>`;
}

function windowCard(w) {
  const card = document.createElement("section");
  card.className = "card";
  const route = `${esc(w.from)} → ${esc(w.to)}`;
  card.innerHTML = `<div class="card-head"><h2>${esc(w.label)}</h2><span class="sub">${route} · ${w.weekday} ${w.day} · window ${w.earliest}–${w.latest}${w.arrive_by ? ` · arrive by ${w.arrive_by}` : ""}</span></div>`;

  if (!w.best) {
    card.insertAdjacentHTML("beforeend", `<p class="empty-state">${esc(w.note || "No data yet.")} The scheduled job fills this in once it runs.</p>`);
    return card;
  }
  card.insertAdjacentHTML("beforeend", `<div class="flex-slot" data-window="${esc(w.id)}"></div>`);
  const good = w.good_slots.length > 1 ? `${w.good_slots[0]}–${w.good_slots[w.good_slots.length - 1]}` : w.best.slot;
  card.insertAdjacentHTML("beforeend", `
    <div class="hero">
      <div class="stat primary"><div class="label">Best time to leave</div><div class="value">${w.best.slot}</div><div class="detail">arrive ~${w.best.arrival}</div></div>
      <div class="stat"><div class="label">Expected trip</div><div class="value">${fmt(w.best.expected_min)}</div><div class="detail">bad day ~${fmt(w.best.pessimistic_min)}</div></div>
      <div class="stat"><div class="label">Time saved vs worst</div><div class="value good-ink">${Math.round(w.saving_min)} min</div><div class="detail">worst: leave ${w.worst.slot} (${fmt(w.worst.expected_min)})</div></div>
      <div class="stat"><div class="label">Also fine</div><div class="value">${good}</div><div class="detail">within 5 min of best</div></div>
    </div>
    ${w.note ? `<p class="note">${esc(w.note)}</p>` : ""}`);

  const grid = document.createElement("div");
  grid.className = "grid2";
  const chartBox = document.createElement("div");
  chartBox.innerHTML = `<h3>Travel time by departure time</h3>
    <div class="legend"><span><i class="sw" style="background:var(--series-1)"></i>Expected</span>
    <span><i class="sw dot" style="background:var(--series-2)"></i>Measured today</span>
    <span><i class="sw band"></i>Within 5 min of best</span></div>`;
  const chart = lineChart(w);
  if (chart) chartBox.appendChild(chart);
  grid.appendChild(chartBox);

  const hm = heatmap(w);
  if (hm) {
    const box = document.createElement("div");
    box.innerHTML = w.heatmap_source === "measured"
      ? `<h3>Your history: median trip by weekday and departure</h3>`
      : `<h3>Typical week (traffic provider's forecast): trip by weekday and departure</h3>`;
    box.appendChild(hm);
    grid.appendChild(box);
  }
  card.appendChild(grid);

  const rows = w.candidates.map((c) => `<tr><td>${c.slot}</td><td>${fmt(c.expected)}</td><td>${c.arrival}</td><td>${fmt(c.forecast)}</td><td>${c.hist_n ? `${fmt(c.hist_median)} (${c.hist_n})` : "—"}</td><td>${fmt(c.pessimistic)}</td></tr>`).join("");
  const recent = w.recent_days.slice().reverse().map((d) => `<tr><td>${d.weekday} ${d.date}</td><td>${d.best_slot} · ${fmt(d.best_min)}</td><td>${d.worst_slot} · ${fmt(d.worst_min)}</td><td>${Math.round(d.worst_min - d.best_min)} min</td><td>${d.samples}</td></tr>`).join("");
  card.insertAdjacentHTML("beforeend", `
    <details><summary>Table: every departure slot today</summary>
      <table class="plain"><thead><tr><th>Leave</th><th>Expected</th><th>Arrive</th><th>Forecast</th><th>History median (n)</th><th>Bad day</th></tr></thead><tbody>${rows}</tbody></table></details>
    ${recent ? `<details><summary>Recent days: best vs worst measured departure</summary>
      <table class="plain"><thead><tr><th>Day</th><th>Best</th><th>Worst</th><th>Spread</th><th>Samples</th></tr></thead><tbody>${recent}</tbody></table></details>` : ""}`);
  return card;
}

async function main() {
  let data;
  try {
    data = await (await fetch("data.json", { cache: "no-store" })).json();
  } catch {
    $("#meta").textContent = "No data yet — the first scheduled run will create it.";
    return;
  }
  const w0 = data.windows[0];
  $("#route").textContent = w0 ? `${w0.from} → ${w0.to}` : data.route;
  $("#meta").textContent = `Updated ${data.generated_local} IST · ${data.observation_count} measurements · provider: ${data.provider}` +
    (data.swapped ? " · swapped (B → A)" : "") + " · to swap direction set swap in config.toml";
  $("#demo").hidden = !data.demo;
  const app = $("#app");
  data.windows.forEach((w) => app.appendChild(windowCard(w)));

  const within = $("#within"), from = $("#from");
  within.value = String(data.flex.within);
  from.value = istNow();
  const update = () => {
    for (const w of data.windows) {
      const slot = $(`.flex-slot[data-window="${w.id}"]`);
      if (!slot) continue;
      const note = w.day === istToday() ? "" : `<p class="note">Using the ${w.weekday} ${w.day} curve — there's no forecast for today yet.</p>`;
      slot.innerHTML = flexAnswer(w, data.flex, from.value || istNow(), Number(within.value)) + note;
    }
  };
  within.addEventListener("change", update);
  from.addEventListener("input", update);
  update();
}
main();
