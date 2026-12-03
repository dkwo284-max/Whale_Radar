/* 한국어 ↔ English 전환 (기본 한국어). AI·서버 요청 없음.
 * - 화면 문구: window.I18N_DICT(한국어 → 영어 사전)로 화면의 한국어 글자를 바꿔 끼운다(통째 일치 → 긴 조각부터).
 * - 날짜·숫자: '11월 29일' → 'Nov 29', '3건' → '3', '1,234원' → 'KRW 1,234' 같은 규칙.
 * - 데이터: 같은 사이트에서 받은 JSON 에 'xxx_en' 필드가 있으면 ENG 모드에서 'xxx'·'xxx_ko' 대신 쓴다(AI가 함께 만든 영어판).
 * - 바꾼 뒤 새로 그려지는 화면도 MutationObserver 로 따라가며 바꾼다. 한국어로 돌아갈 때는 새로고침.
 * 설정: window.I18N_CFG = { key: 'localStorage 키', title: '영어 탭 제목' } (이 파일보다 먼저)
 */
(function () {
  "use strict";
  var CFG = window.I18N_CFG || {};
  var KEY = CFG.key || "app:lang";
  var lang = "ko";
  try { var q = new URLSearchParams(location.search).get("lang"); var v = q || localStorage.getItem(KEY); if (v === "en" || v === "ko") lang = v; if (q) localStorage.setItem(KEY, q); } catch (e) { /* 저장소 못 씀 */ }
  var EN = lang === "en";
  var H = /[가-힣]/;
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var WD = { 일: "Sun", 월: "Mon", 화: "Tue", 수: "Wed", 목: "Thu", 금: "Fri", 토: "Sat" };
  var plural = function (n, one, many) { return (String(n).replace(/,/g, "") === "1" ? one : many); };

  /* 사전 (키가 길수록 먼저). 숫자로 시작하는 짧은 조각은 통째 일치에만 */
  var DICT = {};
  function addDict(d) { if (d) for (var k in d) if (Object.prototype.hasOwnProperty.call(d, k) && d[k] != null && d[k] !== "") DICT[k.trim()] = d[k]; }
  addDict(window.I18N_DICT);
  var RE = null, PATS = [];
  function build() {
    // '{n}' 이 든 키: 숫자가 바뀌는 문장 통째 번역 (예: '추적 {n}명 중 최근 공시' → 'Latest filings from {n} tracked')
    PATS = Object.keys(DICT).filter(function (k) { return k.indexOf("{n}") >= 0; }).sort(function (a, b) { return b.length - a.length; }).map(function (k) {
      var src = k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\\\{n\\\}/g, "([-+−]?[\\d][\\d,.]*%?|[-+−]?\\$?[\\d][\\d,.]*[kKMB]?)");
      return [new RegExp("^" + src + "$"), DICT[k]];
    });
    var EX = window.I18N_EXACT || {};   // 짧은 이름 등: 문장 속 조각으로는 바꾸지 않음(예: '버리' ↔ '레버리지')
    var keys = Object.keys(DICT).filter(function (k) { return k.length >= 2 && !EX[k] && k.indexOf("{n}") < 0 && !(/^[\d.]/.test(k) && k.length <= 8); }).sort(function (a, b) { return b.length - a.length; });
    var esc = function (s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); };
    RE = keys.length ? new RegExp(keys.map(esc).join("|"), "g") : null;
  }

  /* 날짜·숫자·단위 규칙 (사전 조각보다 먼저) */
  var RULES = [
    [/(\d)톤/g, "$1 t"], [/(\d)분기(?![가-힣])/g, function (m, d) { return "Q" + d; }], [/([A-Za-z0-9)가-힣]) 외(?=\s|$)/g, "$1 etc."],
    [/(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일/g, function (m, y, mo, d) { return MON[+mo - 1] + " " + (+d) + ", " + y; }],
    [/(\d{4})년\s*(\d{1,2})월/g, function (m, y, mo) { return MON[+mo - 1] + " " + y; }],
    [/(\d{1,2})월\s*(\d{1,2})일/g, function (m, mo, d) { return MON[+mo - 1] + " " + (+d); }],
    [/\(([일월화수목금토])\)/g, function (m, w) { return "(" + WD[w] + ")"; }],
    [/(\d,?\s+)([일월화수목금토])(?=$|[\s·,)])/g, function (m, a, w) { return a + WD[w]; }],   // '2026 월 ·' 처럼 날짜 바로 뒤의 요일 한 글자만
    [/([일월화수목금토])요일/g, function (m, w) { return { 일: "Sunday", 월: "Monday", 화: "Tuesday", 수: "Wednesday", 목: "Thursday", 금: "Friday", 토: "Saturday" }[w]; }],
    [/(\d{4})년/g, "$1"],
    [/(\d{1,2})월(?![가-힣])/g, function (m, mo) { return +mo >= 1 && +mo <= 12 ? MON[+mo - 1] : m; }],
    [/오전\s*(\d{1,2})시(?:\s*(\d{1,2})분)?/g, function (m, h, mi) { return h + (mi ? ":" + ("0" + mi).slice(-2) : "") + " am"; }],
    [/오후\s*(\d{1,2})시(?:\s*(\d{1,2})분)?/g, function (m, h, mi) { return h + (mi ? ":" + ("0" + mi).slice(-2) : "") + " pm"; }],
    [/약\s*([\d,.]+)억\s*원/g, function (m, x) { return "about KRW " + fmtK(parseFloat(x.replace(/,/g, "")) * 1e8); }],
    [/([\d,.]+)억\s*원/g, function (m, x) { return "KRW " + fmtK(parseFloat(x.replace(/,/g, "")) * 1e8); }],
    [/약\s*([\d,.]+)만\s*원/g, function (m, x) { return "about KRW " + fmtK(parseFloat(x.replace(/,/g, "")) * 1e4); }],
    [/([\d,.]+)만\s*원/g, function (m, x) { return "KRW " + fmtK(parseFloat(x.replace(/,/g, "")) * 1e4); }],
    [/([\d,.]+)\s*원/g, function (m, x) { return "KRW " + x; }],
    [/([\d,.]+)\s*억/g, function (m, x) { return fmtK(parseFloat(x.replace(/,/g, "")) * 1e8); }],
    [/([\d,.]+)\s*만(?=[^가-힣]|$)/g, function (m, x) { return fmtK(parseFloat(x.replace(/,/g, "")) * 1e4); }],
  ];
  var UNITS = [
    [/(\d[\d,.]*)\s*개월/g, function (m, n) { return n + " " + plural(n, "month", "months"); }],
    [/(\d[\d,.]*)\s*주(?![가-힣])/g, function (m, n) { return n + " " + plural(n, "week", "weeks"); }],
    [/(\d[\d,.]*)\s*일(?![가-힣])/g, function (m, n) { return n + " " + plural(n, "day", "days"); }],
    [/(\d[\d,.]*)\s*년(?![가-힣])/g, function (m, n) { return n + " " + plural(n, "year", "years"); }],
    [/(\d[\d,.]*)\s*시간/g, function (m, n) { return n + " h"; }],
    [/(\d[\d,.]*)\s*분(?![가-힣])/g, function (m, n) { return n + " min"; }],
    [/(\d[\d,.]*)\s*초(?![가-힣])/g, function (m, n) { return n + " s"; }],
    [/(\d[\d,.]*)\s*건/g, function (m, n) { return n; }],
    [/(\d[\d,.]*)\s*개(?![가-힣])/g, function (m, n) { return n; }],
    [/(\d[\d,.]*)\s*명/g, function (m, n) { return n + " " + plural(n, "person", "people"); }],
    [/(\d[\d,.]*)\s*곳/g, function (m, n) { return n + " " + plural(n, "place", "places"); }],
    [/(\d[\d,.]*)\s*회/g, function (m, n) { return n + "×"; }],
    [/(\d[\d,.]*)\s*번째/g, function (m, n) { return "#" + n; }],
    [/(\d[\d,.]*)\s*번(?![가-힣])/g, function (m, n) { return n + "×"; }],
    [/(\d[\d,.]*)\s*위(?![가-힣])/g, function (m, n) { return "#" + n; }],
    [/(\d[\d,.]*)\s*점(?![가-힣])/g, function (m, n) { return n + " pts"; }],
    [/(\d[\d,.]*)\s*배(?![가-힣])/g, function (m, n) { return n + "×"; }],
    [/(\d[\d,.]*)\s*도(?![가-힣])/g, function (m, n) { return n + "°"; }],
    [/(\d[\d,.]*)\s*세(?![가-힣])/g, function (m, n) { return "age " + n; }],
    [/(\d[\d,.]*)\s*단계/g, function (m, n) { return "step " + n; }],
    [/(\d[\d,.]*)\s*종목/g, function (m, n) { return n + " " + plural(n, "stock", "stocks"); }],
    [/(\d[\d,.]*)\s*퍼센트/g, "$1%"],
  ];
  function fmtK(v) { return v >= 1e9 ? (+(v / 1e9).toFixed(1)) + "B" : v >= 1e6 ? (+(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)) + "M" : v >= 1e3 ? (+(v / 1e3).toFixed(v >= 1e4 ? 0 : 1)) + "k" : String(Math.round(v)); }
  var AN = /[A-Za-z0-9%)$\]]/;
  var SEPS = [/(\s·\s)/, /(\s—\s|\s\|\s)/, /(:\s)/, /(,\s)/, /(\s\()/];
  function hc(x) { return x.replace(/[^가-힣]/g, "").length; }
  function whole(k) {   // 문장 전체(정확·공백 정리·숫자 패턴)로만 찾기
    if (DICT[k] != null) return DICT[k];
    var kn = k.replace(/\s+/g, " ");
    if (DICT[kn] != null) return DICT[kn];
    for (var pi = 0; pi < PATS.length; pi++) { var mm = PATS[pi][0].exec(kn); if (mm) return fill(PATS[pi][1], mm); }
    var pm = /^([(\[“"‘]*)([\s\S]*?)([)\]”"’.,!?]*)$/.exec(kn);   // 괄호·문장부호를 떼고 다시
    if (pm && (pm[1] || pm[3]) && pm[2] && pm[2] !== kn) { var w = whole(pm[2]); if (w != null) return pm[1] + w + pm[3]; }
    return null;
  }
  function fill(tpl, mm) { var ix = 1; return tpl.replace(/\{n(\d?)\}/g, function (a, d) { return d ? mm[+d] : mm[ix++]; }); }
  function tr(s, lv) {
    if (!EN || !s || !H.test(s)) return s;
    var k = s.trim();
    lv = lv || 0;
    // 여러 조각을 ' · ', ': ' 등으로 이어 붙인 문장은 큰 구분자부터 조각마다 번역
    if (k.length < 200 && whole(k) == null) {
      for (var si = lv; si < SEPS.length; si++) {
        if (!SEPS[si].test(k)) continue;
        var parts = k.split(SEPS[si]);
        var j2 = parts.map(function (x, ii) { return ii % 2 ? x : (H.test(x) ? tr(x, si + 1) : x); }).join("");
        if (H.test(j2) && hc(k) > 10) break;   // 일부만 번역되면 반쯤 섞지 않음(아래에서 원문 유지)
        return s.replace(k, function () { return j2; });
      }
    }
    if (DICT[k] != null) return s.replace(k, function () { return DICT[k]; });
    var kn = k.replace(/\s+/g, " ");
    if (DICT[kn] != null) return s.replace(k, function () { return DICT[kn]; });
    var wh = whole(k); if (wh != null) return s.replace(k, function () { return wh; });
    var t = s, i;
    for (i = 0; i < RULES.length; i++) t = t.replace(RULES[i][0], RULES[i][1]);
    if (!H.test(t)) return t;
    var k2 = t.trim(); if (DICT[k2] != null) return t.replace(k2, function () { return DICT[k2]; });
    if (RE) t = t.replace(RE, function (m, off, str) {
      var v = DICT[m], pc = str[off - 1], nc = str[off + m.length];
      if (v && pc && AN.test(pc) && /^[A-Za-z(]/.test(v)) v = " " + v;
      if (v && nc && /[A-Za-z0-9(]/.test(nc) && /[A-Za-z.,)]$/.test(v)) v = v + " ";
      return v;
    });
    if (H.test(t)) for (i = 0; i < UNITS.length; i++) t = t.replace(UNITS[i][0], UNITS[i][1]);
    // 영어로 바뀐 낱말 바로 뒤에 남은 조사만 지움 ('제도'의 '도'처럼 한국어 낱말 끝은 건드리지 않음)
    if (H.test(t)) t = t.replace(/([A-Za-z0-9%)\]])(?:은|는|이|가|을|를|의|에|에서|으로|로|와|과|도|만|이에요|예요)(?=[\s.,!?)]|$)/g, "$1");
    // 사전에 없는 긴 글(옛 AI 기사 등)은 반쯤 섞인 글 대신 원문 그대로
    if (H.test(t) && hc(k) > 10) return s;
    return t;
  }

  /* 화면 바꾸기 */
  var ATTRS = ["aria-label", "title", "placeholder", "alt", "data-tip"];
  function skip(n) { var e = n.nodeType === 1 ? n : n.parentNode; return !e || !e.closest || e.closest("[data-noi18n],script,style,textarea,code"); }
  function doText(n) { var v = n.nodeValue; if (!v || !H.test(v) || skip(n)) return; var nt = tr(v); if (nt !== v) n.nodeValue = nt; }
  function doEl(el) {
    if (skip(el)) return;
    for (var i = 0; i < ATTRS.length; i++) { var a = ATTRS[i], v = el.getAttribute(a); if (v && H.test(v)) { var t = tr(v); if (t !== v) el.setAttribute(a, t); } }
    if ((el.tagName === "INPUT" && (el.type === "button" || el.type === "submit")) && H.test(el.value)) el.value = tr(el.value);
  }
  function walk(root) {
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1) return;
    doEl(root);
    var tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT), n;
    while ((n = tw.nextNode())) { if (n.nodeType === 3) doText(n); else doEl(n); }
  }
  var busy = false;
  var mo = typeof MutationObserver !== "undefined" ? new MutationObserver(function (list) {
    if (busy) return; busy = true;
    try { for (var i = 0; i < list.length; i++) { var m = list[i];
      if (m.type === "characterData") doText(m.target);
      else if (m.type === "attributes") doEl(m.target);
      else for (var j = 0; j < m.addedNodes.length; j++) walk(m.addedNodes[j]); } } finally { busy = false; }
  }) : null;

  /* 데이터: 같은 사이트 JSON 의 xxx_en → xxx / xxx_ko */
  function localize(o, depth) {
    if (!o || typeof o !== "object" || depth > 12) return o;
    if (Array.isArray(o)) { for (var i = 0; i < o.length; i++) localize(o[i], depth + 1); return o; }
    var ks = Object.keys(o);
    for (var j = 0; j < ks.length; j++) {
      var k = ks[j], v = o[k];
      if (k === "original_title" && typeof v === "string" && v && !H.test(v) && !("title_en" in o) && "title_ko" in o) o.title_ko = v;   // 영어 원문 제목
      if (/_ko$/.test(k) && !((k.slice(0, -3) + "_en") in o)) {   // name/name_ko, title/title_ko: 원문이 영어면 원문을 씀(중국어 등은 그대로)
        var orig = o[k.slice(0, -3)];
        if (typeof orig === "string" && orig && !H.test(orig) && !/[\u3040-\u30ff\u4e00-\u9fff]/.test(orig) && /[A-Za-z]/.test(orig)) o[k] = orig;
      }
      if (/_en$/.test(k) && v === "" && typeof o[k.slice(0, -3)] === "string" && H.test(o[k.slice(0, -3)])) o[k.slice(0, -3)] = "";   // 빈 영어판 = 영어 화면에서 숨김
      else if (/_en$/.test(k) && v != null && v !== "" && !(Array.isArray(v) && !v.length)) {
        var base = k.slice(0, -3);
        if (base in o) o[base] = v;
        if ((base + "_ko") in o) o[base + "_ko"] = v;
        if (/_ko$/.test(base) === false && !(base in o) && !((base + "_ko") in o)) o[base] = v;
      } else if (v && typeof v === "object") localize(v, depth + 1);
    }
    // 영어판이 아직 없는 옛 AI 요약: 원문 제목이 영어면 한국어 요약 줄은 감춤(제목이 곧 내용)
    if (Array.isArray(o.summary) && !("summary_en" in o) && typeof o.title === "string" && !H.test(o.title) && o.summary.some(function (x) { return typeof x === "string" && H.test(x); })) o.summary = [];
    if (typeof o.note === "string" && H.test(o.note) && !("note_en" in o) && "ticker" in o) o.note = "";
    if (typeof o.title_ko === "string" && !H.test(o.title_ko) && typeof o.summary_ko === "string" && H.test(o.summary_ko) && !("summary_en" in o)) o.summary_ko = "";
    return o;
  }
  if (EN && typeof Response !== "undefined") {
    var oj = Response.prototype.json;
    Response.prototype.json = function () {
      var url = this.url || "";
      return oj.call(this).then(function (d) {
        try { if (!url || new URL(url, location.href).origin === location.origin) localize(d, 0); } catch (e) { /* 무시 */ }
        return d;
      });
    };
  }

  /* 캔버스 글자(차트) */
  if (EN && typeof CanvasRenderingContext2D !== "undefined") {
    var C2 = CanvasRenderingContext2D.prototype, of = C2.fillText, os = C2.strokeText, om = C2.measureText;
    C2.fillText = function (t) { var a = [].slice.call(arguments); a[0] = tr(String(t)); return of.apply(this, a); };
    C2.strokeText = function (t) { var a = [].slice.call(arguments); a[0] = tr(String(t)); return os.apply(this, a); };
    C2.measureText = function (t) { return om.call(this, tr(String(t))); };
  }

  /* KO / ENG 버튼: [data-i18n-slot] 안에 넣고, 없으면 오른쪽 위에 띄움 */
  function button() {
    var b = document.createElement("button");
    b.type = "button"; b.className = "i18n-btn"; b.setAttribute("data-noi18n", "");
    b.textContent = EN ? "한국어" : "ENG";
    b.setAttribute("aria-label", EN ? "한국어로 보기" : "View in English");
    b.setAttribute("lang", EN ? "ko" : "en");
    b.onclick = function () { set(EN ? "ko" : "en"); };
    return b;
  }
  function set(l) {
    try { localStorage.setItem(KEY, l); } catch (e) { /* 무시 */ }
    var u = new URL(location.href); u.searchParams.delete("lang"); location.replace(u.toString());
  }
  function mount() {
    var slots = document.querySelectorAll("[data-i18n-slot]");
    if (slots.length) slots.forEach(function (s) { if (!s.querySelector(".i18n-btn")) s.appendChild(button()); });
    else if (!document.querySelector(".i18n-btn.float")) { var b = button(); b.classList.add("float"); document.body.appendChild(b); }
  }
  var css = ".i18n-btn{font:inherit;font-size:13px!important;font-weight:700;letter-spacing:.02em;border:1px solid currentColor;border-radius:999px!important;padding:0 12px!important;width:auto!important;min-width:52px;height:36px!important;display:inline-flex;align-items:center;justify-content:center;white-space:nowrap;flex:none;background:transparent;color:inherit;opacity:.85;cursor:pointer;line-height:1!important;box-sizing:border-box}.i18n-btn:hover{opacity:1}html[lang=en] th,html[lang=en] td{overflow-wrap:anywhere}.i18n-btn.float{position:fixed;top:calc(8px + env(safe-area-inset-top,0px));right:calc(8px + env(safe-area-inset-right,0px));z-index:9999;background:var(--surface,#fff);color:var(--text,#111)}";

  function start() {
    var st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);
    mount();
    if (!EN) return;
    build();
    document.documentElement.lang = "en";
    if (CFG.title) document.title = CFG.title;
    walk(document.body);
    if (mo) mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }
  window.I18N = { lang: lang, en: EN, t: tr, set: set, add: function (d) { addDict(d); if (EN) { build(); walk(document.body); } }, localize: localize, mount: mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
