const LABEL = {
  TA_mean: "일평균기온(℃)", TA_max: "일최고기온(℃)", TA_min: "일최저기온(℃)",
  HM_mean: "평균습도(%)", WS_mean: "평균풍속(m/s)", PS_mean: "평균해면기압(hPa)",
};
const $ = id => document.getElementById(id);
const fmt = (v, d = 2) => (v == null ? "-" : Number(v).toFixed(d));
let chart = null;

async function api(path, params) {
  params = params || new URLSearchParams();
  if ($("stn").value) params.set("stn", $("stn").value);   // 고른 지점
  const r = await fetch(`${path}?${params}`);
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    throw new Error(typeof j.detail === "string" ? j.detail : `요청 오류 (${r.status})`);
  }
  return r.json();
}

function cell(text) {
  const c = document.createElement("td");
  c.textContent = text;
  return c;
}

function fillRows(tbody, rows, onClick) {
  tbody.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr");
    const c = cell("조건에 맞는 자료가 없습니다.");
    c.colSpan = 6;
    tr.append(c);
    tbody.append(tr);
    return;
  }
  for (const r of rows) {
    const tr = document.createElement("tr");
    tr.append(cell(r.date), cell(LABEL[r.element] || r.element), cell(fmt(r.value)),
              cell(fmt(r.median)), cell(fmt(r.z)), cell(r.category));
    if (onClick) { tr.className = "row"; tr.onclick = () => onClick(r.date); }
    tbody.append(tr);
  }
}

function dateParams() {
  const p = new URLSearchParams();
  if ($("start").value) p.set("start", $("start").value);
  if ($("end").value) p.set("end", $("end").value);
  return p;
}

async function loadSummary() {
  const s = await api("/api/summary");
  $("subtitle").textContent = `${s.name} (${s.stn}) 종관기상관측(ASOS) ${s.period.start || ""} ~ ${s.period.end || ""} · 같은 날짜 앞뒤 7일의 다른 해 분포와 비교한 일 단위 이상 탐지`;
  const n = name => (s.categories.find(c => c.category === name) || { n: 0 }).n;
  const items = [
    ["자료 기간", `${s.period.start} ~ ${s.period.end}`],
    ["기상 이상", n("기상 이상").toLocaleString()],
    ["관측 의심", n("관측 의심").toLocaleString()],
    ["센서 경보 일수", s.sensor_alert_days.toLocaleString()],
  ];
  $("cards").replaceChildren(...items.map(([label, value]) => {
    const d = document.createElement("div");
    d.className = "card";
    const b = document.createElement("b");
    b.textContent = value;
    const sp = document.createElement("span");
    sp.textContent = label;
    d.append(b, sp);
    return d;
  }));
}

async function loadAnomalies() {
  const p = dateParams();
  p.set("category", $("category").value);
  p.set("limit", $("limit").value || "30");
  if ($("element").value) p.set("element", $("element").value);
  fillRows($("rows"), await api("/api/anomalies", p), loadDay);
}

async function loadDay(date) {
  try {
    $("msg").textContent = "";
    fillRows($("dayRows"), await api(`/api/anomalies/${date}`));
    $("dayTitle").textContent = `${date} 요소별 점수`;
    $("dayTitle").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) { $("msg").textContent = e.message; }
}

async function loadHealth() {
  if (typeof Chart === "undefined") {
    throw new Error("그래프 라이브러리(kmacore/web/chart.umd.js)를 불러오지 못했습니다. 파일이 있는지 확인하세요.");
  }
  const p = dateParams();
  p.set("limit", "5000");
  const rows = await api("/api/sensor-health", p);
  if (chart) chart.destroy();
  chart = new Chart($("health"), {
    type: "line",
    data: {
      labels: rows.map(r => r.date),
      datasets: [
        { label: "7일 풍속 0 비율(%)", data: rows.map(r => r.zero_ratio_7d), borderColor: "#378ADD", borderWidth: 1.5, pointRadius: 0, yAxisID: "y" },
        { label: "센서 이상 징후", data: rows.map(r => (r.alert ? r.zero_ratio_7d : null)), borderColor: "#E24B4A", borderWidth: 3.5, pointRadius: 0, yAxisID: "y" },
        { label: "기준 8%", data: rows.map(() => 8), borderColor: "#888780", borderDash: [6, 4], borderWidth: 1, pointRadius: 0, yAxisID: "y" },
        { label: "7일 평균풍속(m/s)", data: rows.map(r => r.mean_ws_7d), borderColor: "#1D9E75", borderWidth: 1, pointRadius: 0, yAxisID: "y2" },
      ],
    },
    options: {
      animation: false,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { ticks: { maxTicksLimit: 12 } },
        y: { beginAtZero: true, title: { display: true, text: "풍속 0 비율(%)" } },
        y2: { beginAtZero: true, position: "right", grid: { drawOnChartArea: false }, title: { display: true, text: "평균풍속(m/s)" } },
      },
    },
  });
}

function zText(z) {
  const v = Math.round(z * 10) / 10;
  return v > 0 ? `+${v.toFixed(1)}` : v < 0 ? v.toFixed(1) : "0.0";
}

const RECENT_ORDER = ["TA_mean", "TA_max", "TA_min", "HM_mean", "WS_mean", "PS_mean"];

async function loadRecent() {
  const d = await api("/api/recent", new URLSearchParams({ days: $("recentDays").value }));
  const byDate = new Map();
  for (const r of d.rows) {
    if (!byDate.has(r.date)) byDate.set(r.date, {});
    byDate.get(r.date)[r.element] = r;
  }
  const tbody = $("recentRows");
  tbody.replaceChildren();
  let over = 0;
  for (const [date, els] of byDate) {
    const tr = document.createElement("tr");
    tr.className = "row";
    tr.onclick = () => loadDay(date);
    tr.append(cell(date));
    for (const el of RECENT_ORDER) {
      const r = els[el];
      const c = cell(r ? zText(r.z) : "-");
      if (!r) {
        c.className = "zna";
      } else {
        const a = Math.abs(r.z);
        if (r.category === "관측 의심") c.className = "zsus";
        else if (a >= 3) c.className = "z3";
        else if (a >= 2) c.className = "z2";
        if (a >= 3) over++;
        c.title = `${LABEL[el]} ${fmt(r.value)} · 평년 ${fmt(r.median)} · ${r.category}`;
      }
      tr.append(c);
    }
    tbody.append(tr);
  }
  $("recentNote").textContent =
    `비교 기간 ${d.start} ~ ${d.latest} · 기준 분포 ${d.baseline}년 · 기준을 넘은 칸 ${over}개`;
}

async function loadAll() {
  $("msg").textContent = "";
  for (const job of [loadRecent, loadAnomalies, loadHealth]) {
    try { await job(); } catch (e) { $("msg").textContent = e.message; }
  }
}

for (const [k, v] of Object.entries(LABEL)) {
  const o = document.createElement("option");
  o.value = k;
  o.textContent = v;
  $("element").append(o);
}
$("recentDays").onchange = () => loadRecent().catch(e => { $("msg").textContent = e.message; });
$("go").onclick = loadAll;

async function loadStations() {
  const r = await fetch("/api/stations");
  const list = r.ok ? await r.json() : [];
  $("stn").replaceChildren(...list.map(s => {
    const o = document.createElement("option");
    o.value = s.stn;
    o.textContent = `${s.name} (${s.stn})`;
    return o;
  }));
  $("stn").parentElement.hidden = list.length < 2;   // 지점이 하나면 고르는 칸을 숨김
}
$("stn").onchange = () => {
  $("dayRows").replaceChildren();
  loadSummary().catch(e => { $("msg").textContent = e.message; });
  loadAll();
};
loadStations().catch(() => {}).finally(() => {
  loadSummary().catch(e => { $("msg").textContent = e.message; });
  loadAll();
});
