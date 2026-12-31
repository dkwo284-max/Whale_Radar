/* 투자 속보 · 트렌드 순위 · 간밤의 내 종목 · 투자 캘린더
 * 자료: 속보와 순위 = News_Summary 저장소 live 브랜치의 market-live.json (30분마다 덮어쓰는 파일 하나, AI 는 제목 옮기기만)
 *       간밤 등락·실적일 = data/movers.json · 금리 회의와 경제 발표 = 같은 주소의 FX Radar 공개 파일 (한 곳만 고치면 두 앱에 반영)
 * 내 종목은 이 기기에만 있고 어디에도 보내지 않는다. 파일을 못 받으면 이 파일의 카드만 숨는다.
 */
window.RadarLive = function (A) {
  "use strict";
  const { $, L, esc, store, icon } = A;
  const URL_LIVE = "https://raw.githubusercontent.com/dkwo284-max/News_Summary/live/market-live.json";
  const FXR = "/FX_Radar/notes/";
  let V = null, vReq = null, vAt = 0, M = null, mReq = null, C = null, cReq = null, timer = null, rot = 0;
  const st = { f: "all", src: "", topic: "", n: 30, open: new Set(), cf: "all", cn: 14, tOpen: false };
  const get = (u) => fetch(u, { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const ko = (i) => L(i.ko || i.t, i.en || i.t);
  const srcName = (i) => L(i.src, i.src_en || i.src);
  const https = (u) => (/^https:\/\//.test(u || "") ? u : "");
  function ago(iso) {
    const m = Math.max(0, (Date.now() - Date.parse(iso)) / 60000);
    if (m < 60) return L(`${Math.max(1, Math.round(m))}분 전`, `${Math.max(1, Math.round(m))} min ago`);
    if (m < 60 * 24) return L(`${Math.round(m / 60)}시간 전`, `${Math.round(m / 60)} h ago`);
    return L(`${Math.round(m / 1440)}일 전`, `${Math.round(m / 1440)} d ago`);
  }
  const hue = (s) => { let h = 7; for (const c of String(s)) h = (h * 33 + c.charCodeAt(0)) % 360; return h; };

  /* ---------- 받기 ---------- */
  function ensureLive(force) {
    if (vReq && !force) return vReq;
    if (force && Date.now() - vAt < 60000) return vReq;
    vAt = Date.now();
    vReq = get(URL_LIVE).then((d) => {
      if (d && Array.isArray(d.items)) V = d; else if (!V) V = false;
      if (!V) vReq = null;                       // 못 받았으면 다음에 열 때 다시
      draw();
      return V;
    });
    return vReq;
  }
  const ensureMovers = () => (mReq = mReq || get("data/movers.json").then((d) => { M = d && d.px ? d : false; draw(); return M; }));
  const ensureCal = () => (cReq = cReq || Promise.all([get(FXR + "econ.json"), get(FXR + "cb.json"), ensureMovers()]).then(([e, c]) => { C = { e: e || null, c: c || null }; draw(); return C; }));
  function draw() {
    const v = A.current();
    if (v === "overview") { trend("#trend"); night(); }
    if (v === "live") live();
    if (v === "calendar") cal();
  }
  // 화면을 보고 있을 때만 5분마다 새로 받는다
  setInterval(() => { if (!document.hidden && V !== null && Date.now() - vAt > 290000 && ["overview", "live"].includes(A.current())) ensureLive(true); }, 60000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && V && Date.now() - vAt > 290000) ensureLive(true); });

  /* ---------- 트렌드 순위: 한 줄로 돌아가고, 누르면 열 개가 펼쳐진다 ---------- */
  const move = (t) => t.d == null ? `<i class="lv-m" title="${L("어제 자료를 모으는 중", "yesterday's data is still building")}">–</i>`
    : t.d === "new" ? `<i class="lv-m new">NEW</i>`
    : t.d > 0 ? `<i class="lv-m up" title="${L(`${t.d}계단 오름`, `up ${t.d}`)}">▲${t.d}</i>` : t.d < 0 ? `<i class="lv-m dn" title="${L(`${-t.d}계단 내림`, `down ${-t.d}`)}">▼${-t.d}</i>` : `<i class="lv-m">–</i>`;
  function trend(sel) {
    const box = $(sel); if (!box) return;
    const T = (V && V.trends) || [];
    if (V === null) { box.hidden = false; if (!box.innerHTML) box.innerHTML = `<div class="lv-tr sk"></div>`; return; }
    box.hidden = !T.length; if (!T.length) return;
    const top = T.slice(0, 10), t = top[rot % top.length], max = Math.max(...top.map((x) => x.n));
    box.innerHTML = `<button type="button" class="lv-tr" data-lv="trend" aria-expanded="${st.tOpen}"><b>${L("오늘 트렌드", "Trending")}</b><span class="one"><em>${rot % top.length + 1}</em> <span>${esc(L(t.ko, t.en))}</span> ${move(t)}</span><span class="chev" aria-hidden="true">${st.tOpen ? "⌃" : "⌄"}</span></button>
      ${st.tOpen ? `<ol class="lv-tl">${top.map((x, i) => `<li><button type="button" data-lvtopic="${esc(x.k)}"><em>${i + 1}</em><span class="nm">${esc(L(x.ko, x.en))}</span><span class="bar" aria-hidden="true"><i style="width:${Math.round(x.n / max * 100)}%"></i></span><span class="n">${L(`${x.n}건`, x.n)}</span>${move(x)}</button></li>`).join("")}</ol>
      <p class="note">${L("최근 24시간 기사 제목에 많이 나온 순서예요. 화살표는 그 앞 24시간과 견준 순위 변화이고, 누르면 그 소식만 모아 봐요. 주가가 오른다는 뜻은 아니에요.", "Ranked by how many headlines mention it in the last 24 hours. Arrows compare with the 24 hours before. Tap to see only those headlines. It says nothing about prices going up.")}</p>` : ""}`;
  }
  timer = setInterval(() => {
    if (document.hidden || st.tOpen || !V || !(V.trends || []).length || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const v = A.current(); if (v !== "overview" && v !== "live") return;
    rot++; const box = $(v === "live" ? "#trend2" : "#trend"), one = box && box.querySelector(".one"); if (!one) return;
    const top = V.trends.slice(0, 10), t = top[rot % top.length];
    one.innerHTML = `<em>${rot % top.length + 1}</em> <span>${esc(L(t.ko, t.en))}</span> ${move(t)}`;
  }, 3500);

  /* ---------- 속보 목록 ---------- */
  const mine = () => A.mine();
  const isMine = (i) => { const t = mine(); return (i.tk || []).some((k) => t.includes(k)) || t.some((k) => k.length > 2 && new RegExp(`(^|[^A-Za-z])${k.replace(/[.\-]/g, "\\$&")}([^A-Za-z]|$)`).test(i.t)); };
  const FIL = [["all", "전체", "All"], ["mine", "내 종목", "My stocks"], ["stock", "주식", "Stocks"], ["fx", "환율·금리", "FX & rates"], ["world", "세계 정세", "World"]];
  const WORLD = new Set(["iran", "ukraine", "mideast", "taiwan", "tariff", "korea", "venez", "shutdown", "bankcris"]), FXT = new Set(["fed", "infl", "jobs", "usd", "bonds", "nz"]);
  const pass = (i, f) => f === "all" || (f === "mine" ? isMine(i) : f === "fx" ? i.cur.length > 0 || i.tp.some((t) => FXT.has(t)) : f === "world" ? i.tp.some((t) => WORLD.has(t)) : (i.tk || []).length > 0 || i.tp.some((t) => !WORLD.has(t) && !FXT.has(t)));
  function live() {
    trend("#trend2");
    const box = $("#live-body"); if (!box) return;
    if (V === null) { box.innerHTML = `<div class="sk card"></div>`; return; }
    if (!V) { box.innerHTML = `<div class="list"><div class="empty">${L("속보를 불러오지 못했어요. 잠시 뒤 이 탭을 다시 열어 주세요.", "The headlines could not be loaded. Please open this tab again in a moment.")}</div></div>`; return; }
    const now = Date.now(), all = V.items.filter((i) => !i.hide && now - Date.parse(i.at) < 48 * 36e5);
    const srcs = {}; all.forEach((i) => { srcs[i.src] = (srcs[i.src] || 0) + 1; });
    const tp = st.topic && [...(V.trends || []), ...(V.issues || [])].find((x) => x.k === st.topic);
    const rows = all.filter((i) => pass(i, st.f) && (!st.src || i.src === st.src || (i.more || []).some((m) => m.src === st.src)) && (!st.topic || i.tp.includes(st.topic)));
    const seen = Date.parse(store.get("radar.liveSeen") || "") || 0, late = (now - Date.parse(V.generated_at)) / 36e5;
    if (live.last === undefined) live.last = seen;
    const last = live.last, nNew = last ? all.filter((i) => Date.parse(i.at) > last).length : 0;
    let cut = false;
    const li = (i) => {
      const more = i.more || [], op = st.open.has(i.id), when = Date.parse(i.at);
      let sep = ""; if (last && !cut && when <= last && rows[0] !== i) { cut = true; sep = `<li class="lv-sep"><span>${L("여기부터 지난번에 본 소식", "Seen on your last visit")}</span></li>`; }
      return `${sep}<li class="lv-i${last && when > last ? " new" : ""}"><div class="lv-h"><span class="lv-s" style="--h:${hue(i.src)}">${esc(srcName(i))}</span><time datetime="${esc(i.at)}">${ago(i.at)}</time>${isMine(i) ? `<span class="lv-me">${L("내 종목", "Mine")}</span>` : ""}</div>
        <a class="lv-t" href="${esc(https(i.url))}" target="_blank" rel="noopener">${esc(ko(i))}</a>
        ${more.length || (i.tk || []).length ? `<div class="lv-f">${(i.tk || []).slice(0, 4).map((t) => A.has(t) ? `<button type="button" class="schip" data-ticker="${esc(t)}">${esc(t)}</button>` : `<span class="lv-tk">${esc(t)}</span>`).join("")}${more.length ? `<button type="button" class="lv-more" data-lvmore="${esc(i.id)}" aria-expanded="${op}">${L(`기사 ${more.length + 1}건`, `${more.length + 1} articles`)} ${op ? "⌃" : "⌄"}</button>` : ""}</div>` : ""}
        ${op ? `<ul class="lv-m2">${more.map((m) => `<li><span class="lv-s" style="--h:${hue(m.src)}">${esc(m.src)}</span> <a href="${esc(https(m.url))}" target="_blank" rel="noopener">${esc(m.t)}</a></li>`).join("")}</ul>` : ""}</li>`;
    };
    box.innerHTML = `<div class="lv-fil" role="group" aria-label="${L("종류", "Type")}">${FIL.map(([k, a, b]) => `<button type="button" data-lvf="${k}" aria-pressed="${st.f === k}">${L(a, b)}</button>`).join("")}</div>
      ${(V.issues || []).length ? `<div class="lv-iss"><b>${L("큰 사건", "Big stories")}</b>${V.issues.map((x) => `<button type="button" data-lvtopic="${esc(x.k)}" aria-pressed="${st.topic === x.k}">${esc(L(x.ko, x.en))} <small>${x.n}</small></button>`).join("")}</div>` : ""}
      <div class="lv-ctl"><p class="lv-st${late > 3 ? " late" : ""}">${L(`${ago(V.generated_at)} 확인`, `Checked ${ago(V.generated_at)}`)}${late > 3 ? L(" · 평소보다 늦어지고 있어요", " · later than usual") : ""}${nNew ? L(` · 지난번 뒤 새 소식 ${nNew}건`, ` · ${nNew} new since your last visit`) : ""}${tp || (st.topic && st.topic) ? ` · <button type="button" class="lv-clr" data-lvtopic="">${esc(tp ? L(tp.ko, tp.en) : st.topic)} ✕</button>` : ""}</p><select id="lv-src" aria-label="${L("출처 고르기", "Choose a source")}"><option value="">${L("모든 출처", "All sources")}</option>${Object.entries(srcs).sort((a, b) => b[1] - a[1]).slice(0, 25).map(([s, n]) => `<option value="${esc(s)}"${st.src === s ? " selected" : ""}>${esc(s)} ${n}</option>`).join("")}</select></div>
      ${rows.length ? `<ul class="lv-l">${rows.slice(0, st.n).map(li).join("")}</ul>` : `<div class="list"><div class="empty">${st.f === "mine" ? (mine().length ? L("최근 이틀 사이 내 종목이 제목에 나온 소식이 없어요.", "No headline named your stocks in the last two days.") : L("홈 화면에서 관심 종목을 넣으면 여기에 모아 드려요.", "Add stocks on the home screen and they will be collected here.")) : L("조건에 맞는 소식이 없어요.", "Nothing matches.")}</div></div>`}
      ${rows.length > st.n ? `<button type="button" class="more" data-lv="more">${L(`${Math.min(30, rows.length - st.n)}건 더 보기`, `Show ${Math.min(30, rows.length - st.n)} more`)}</button>` : ""}
      <p class="note">${L("낮에는 약 30분마다, 뉴질랜드 밤(23~7시)에는 더 드물게 확인해요. 실시간 시세 속보가 아니에요. 제목과 링크만 모으고, 영어 제목은 AI가 옮겼으니 중요한 판단 전에는 원문을 확인하세요.", "Checked about every 30 minutes by day and less often overnight in New Zealand. This is not a real-time feed. Only headlines and links are collected; read the original before acting on anything.")}</p>`;
    const newest = all[0] && all[0].at; if (newest && Date.parse(newest) > seen) store.set("radar.liveSeen", newest);
  }

  /* ---------- 간밤의 내 종목 ---------- */
  const sg = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`;
  const md = (iso) => L(`${+iso.slice(5, 7)}월 ${+iso.slice(8, 10)}일`, new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" }));
  function why(t) {
    const m = (M.news || {})[t]; if (m && m[0]) return { x: L(m[0].ko || m[0].t, m[0].t), u: m[0].u, s: m[0].s };
    const n = V && V.items && V.items.find((i) => !i.hide && (i.tk || []).includes(t) && Date.now() - Date.parse(i.at) < 36 * 36e5);
    return n ? { x: ko(n), u: n.url, s: srcName(n) } : null;
  }
  function night() {
    const box = $("#night"); if (!box) return;
    if (M === null) return;
    box.hidden = !M; if (!M) return;
    const my = mine(), have = my.filter((t) => M.px[t]), none = my.length - have.length, use = have.length ? have : A.popular().filter((t) => M.px[t]);
    const rows = use.map((t) => ({ t, p: M.px[t][0], c: M.px[t][1] })).sort((a, b) => Math.abs(b.c) - Math.abs(a.c)), show = rows.slice(0, st.nAll ? 30 : 5);
    const up = rows.filter((r) => r.c > 0.05).length, dn = rows.filter((r) => r.c < -0.05).length, max = Math.max(3, ...show.map((r) => Math.abs(r.c)));
    const old = (Date.now() - Date.parse(M.day + "T21:00:00Z")) / 864e5 > 4.5;
    box.innerHTML = `<h2>${have.length ? L("간밤의 내 종목", "My stocks overnight") : L("간밤에 많이 움직인 대가 보유 종목", "Guru holdings that moved most overnight")} <small>${L(`${md(M.day)} 미국장 마감`, `US close, ${md(M.day)}`)}</small></h2>
      <p class="sub">${have.length ? L(`${rows.length}개 중 오름 <b class="up">${up}</b> · 내림 <b class="dn">${dn}</b>${none ? ` · 시세 자료에 없는 것 ${none}개` : ""}`, `Of ${rows.length}: <b class="up">${up}</b> up · <b class="dn">${dn}</b> down${none ? ` · ${none} without price data` : ""}`) : L("아래 '종목·투자자 넣기와 빼기'에 종목을 넣으면 내 종목으로 바뀌어요.", "Add stocks below and this card switches to yours.")}${old ? L(" · 자료가 늦어지고 있어요", " · data is running late") : ""}</p>
      <ul class="nt-l">${show.map((r) => { const w = Math.abs(r.c) >= 2 ? why(r.t) : null, nm = (M.names || {})[r.t] || A.name(r.t); return `<li><div class="nt-r">${A.has(r.t) ? `<button type="button" class="nt-t" data-ticker="${esc(r.t)}">` : `<span class="nt-t">`}<b>${esc(r.t)}</b><small>${esc(nm)}</small>${A.has(r.t) ? "</button>" : "</span>"}
        <span class="nt-b" aria-hidden="true"><i class="${r.c < 0 ? "dn" : "up"}" style="${r.c < 0 ? "right" : "left"}:50%;width:${(Math.abs(r.c) / max * 50).toFixed(1)}%"></i></span><span class="nt-c ${r.c > 0 ? "up" : r.c < 0 ? "dn" : ""}">${sg(r.c)}</span></div>
        ${w ? `<a class="nt-w" href="${esc(https(w.u))}" target="_blank" rel="noopener">${esc(w.x)} <small>${esc(w.s || "")}</small></a>` : ""}</li>`; }).join("")}</ul>
      ${rows.length > 5 ? `<button type="button" class="more" data-lv="night">${st.nAll ? L("접기", "Show less") : L(`${Math.min(30, rows.length) - 5}개 더 보기`, `Show ${Math.min(30, rows.length) - 5} more`)}</button>` : ""}
      <p class="note">${L("기사는 같은 날 나온 소식이에요. 주가가 움직인 원인이라고 확인된 것은 아니에요.", "The headlines came out around the same time. They are not confirmed as the cause of the move.")}</p>`;
  }

  /* ---------- 투자 캘린더 ---------- */
  const FLAG = { us: "🇺🇸", kr: "🇰🇷", nz: "🇳🇿", au: "🇦🇺" }, CF = [["all", "전체", "All"], ["rate", "금리 회의", "Rates"], ["econ", "경제 발표", "Economy"], ["earn", "실적", "Earnings"], ["filing", "공시", "Filings"]];
  const localDay = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
  function events() {
    const ev = [], today = localDay(new Date()), my = mine();
    const add = (d, k, t, sub, o) => { if (d >= today) ev.push({ d, k, t, sub: sub || "", ...(o || {}) }); };
    const B = (C.c && C.c.banks) || {}, BN = { us: ["미국 연준 금리 결정", "Fed rate decision"], kr: ["한국은행 금리 결정", "Bank of Korea rate decision"], nz: ["뉴질랜드 중앙은행 금리 결정", "RBNZ rate decision"] };
    Object.keys(BN).forEach((b) => ((B[b] || {}).meetings || []).forEach((m) => add(m.date, "rate", `${FLAG[b]} ${L(...BN[b])}`, L(m.kind || "", ""), { hot: b === "us" })));   // 회의 날짜는 현지 기준
    ((C.e && C.e.events) || []).forEach((e) => (e.items || []).forEach((x) => { const t = new Date(x.at); if (isNaN(t)) return; add(localDay(t), "econ", `${FLAG[e.c] || ""} ${L(e.ko, e.en)}${x.ref ? ` <small>${esc(L(x.ref, x.ref_en || x.ref))}</small>` : ""}`, x.time === false ? "" : t.toLocaleTimeString(A.loc(), { hour: "numeric", minute: "2-digit" }), { hot: e.hot }); }));
    if (M && M.earn) {
      const by = {}; Object.entries(M.earn).forEach(([t, v]) => { const isMy = my.includes(t); if (isMy || A.popular().includes(t)) (by[v[0]] = by[v[0]] || []).push({ t, est: v.length > 1, my: isMy }); });
      Object.entries(by).forEach(([d, r]) => { r.sort((a, b) => b.my - a.my || A.held(b.t) - A.held(a.t)); add(d, "earn", L(`실적 발표 ${r.length}곳`, `${r.length} earnings report${r.length > 1 ? "s" : ""}`), "", { tk: r, hot: r.some((x) => x.my) }); });
    }
    const s = A.season(); if (s) { const f = s.days_left >= 0 ? s : s.next; if (f) add(f.deadline, "filing", L("13F 마감 · 대가들의 새 보유 종목 공개", "13F deadline · new guru holdings"), "", { hot: true }); }
    return ev.sort((a, b) => a.d.localeCompare(b.d) || (b.hot ? 1 : 0) - (a.hot ? 1 : 0));
  }
  function cal() {
    const box = $("#cal-body"); if (!box) return;
    if (!C) { box.innerHTML = `<div class="sk card"></div>`; return; }
    const all = events(), rows = all.filter((e) => st.cf === "all" || e.k === st.cf), days = [...new Set(rows.map((e) => e.d))], today = localDay(new Date());
    const left = (d) => { const n = Math.round((Date.parse(d) - Date.parse(today)) / 864e5); return n === 0 ? L("오늘", "Today") : n === 1 ? L("내일", "Tomorrow") : L(`${n}일 뒤`, `in ${n} days`); };
    const wd = (d) => new Date(d + "T12:00:00Z").toLocaleDateString(A.loc(), { weekday: "short", timeZone: "UTC" });
    box.innerHTML = `<div class="lv-fil" role="group" aria-label="${L("일정 종류", "Event type")}">${CF.map(([k, a, b]) => `<button type="button" data-calf="${k}" aria-pressed="${st.cf === k}">${L(a, b)}</button>`).join("")}</div>
      ${days.length ? `<ol class="cl-l">${days.slice(0, st.cn).map((d) => `<li class="${d === today ? "today" : ""}"><div class="cl-d"><b>${md(d)}</b><span>${wd(d)}</span><small>${left(d)}</small></div><ul>${rows.filter((e) => e.d === d).map((e) => `<li class="k-${e.k}${e.hot ? " hot" : ""}"><span class="tt">${e.k === "econ" ? e.t : esc(e.t)}</span>${e.sub ? `<small>${esc(e.sub)}</small>` : ""}${e.tk ? `<span class="cl-t">${e.tk.slice(0, 8).map((x) => A.has(x.t) ? `<button type="button" class="schip${x.my ? " my" : ""}" data-ticker="${esc(x.t)}">${esc(x.t)}${x.est ? "?" : ""}</button>` : `<span class="lv-tk">${esc(x.t)}${x.est ? "?" : ""}</span>`).join("")}${e.tk.length > 8 ? `<small>+${e.tk.length - 8}</small>` : ""}</span>` : ""}</li>`).join("")}</ul></li>`).join("")}</ol>` : `<div class="list"><div class="empty">${L("예정된 일정이 없어요.", "Nothing scheduled.")}</div></div>`}
      ${days.length > st.cn ? `<button type="button" class="more" data-lv="cal">${L("다음 일정 더 보기", "Show later events")}</button>` : ""}
      <p class="note">${L(`경제 발표 시각은 이 기기의 시간대, 금리 회의·실적·공시는 현지 날짜예요. 실적일은 야후 예상 일정이고 '?'는 아직 확정 전이라는 뜻이에요.${C.e && C.e.checked ? ` 경제 발표일은 각 통계청 공식 일정(${md(C.e.checked)} 확인)이에요.${C.e.missing ? ` ${esc(C.e.missing.ko)}는 공식 일정표를 읽지 못해 아직 없어요.` : ""}` : " 경제 발표 일정은 지금 불러오지 못했어요."}`, `Economic releases use this device's time zone; rate meetings, earnings and filings use local dates. Earnings dates are Yahoo estimates and “?” means not yet confirmed.${C.e && C.e.checked ? ` Release dates come from official statistics calendars (checked ${md(C.e.checked)}).${C.e.missing ? ` Not included yet: ${esc(C.e.missing.en)}.` : ""}` : " The economic calendar could not be loaded."}`)}</p>`;
  }

  /* ---------- 누르기 ---------- */
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("[data-lv],[data-lvf],[data-lvtopic],[data-lvmore],[data-calf]"); if (!b) return;
    const d = b.dataset;
    if (d.lv === "trend") { st.tOpen = !st.tOpen; trend(A.current() === "live" ? "#trend2" : "#trend"); }
    else if (d.lv === "more") { st.n += 30; live(); }
    else if (d.lv === "night") { st.nAll = !st.nAll; night(); }
    else if (d.lv === "cal") { st.cn += 14; cal(); }
    else if (d.lvf) { st.f = d.lvf; st.n = 30; live(); }
    else if (d.calf) { st.cf = d.calf; st.cn = 14; cal(); }
    else if (d.lvmore) { if (st.open.has(d.lvmore)) st.open.delete(d.lvmore); else st.open.add(d.lvmore); live(); }
    else if (d.lvtopic !== undefined) { st.topic = st.topic === d.lvtopic ? "" : d.lvtopic; st.f = "all"; st.src = ""; st.n = 30; st.tOpen = false; if (A.current() === "live") live(); else A.go("live"); }
  });
  document.addEventListener("change", (e) => { if (e.target.id === "lv-src") { st.src = e.target.value; st.n = 30; live(); } });

  return {
    home() { trend("#trend"); night(); ensureLive(); ensureMovers(); },
    live() { live(); ensureLive(Date.now() - vAt > 290000); },
    calendar() { cal(); ensureCal(); },
  };
};
