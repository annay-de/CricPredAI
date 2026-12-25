import { html, render, useState, useEffect, useMemo } from './preact-htm.js';
import { Crest, PRESETS, ICONS, COLOURS as CREST_COLOURS, SHIELDS, PATTERNS, BORDERS, mountSprite, fallbackSpec } from './crest.js';

// ---------------------------------------------------------------- helpers

const SITE = 'https://annay-de.github.io/';
// '' when the auction runs on its own, '/auction' inside the main site
const BASE = document.documentElement.dataset.base || '';
const HOME = BASE ? `${BASE}` : '/';
// inside the main site, the nav also links back to the Lab
// The site's navigation; inside the main site it links to every page.
const SITE_PAGES = [['Lab', '/'], ['Results', '/results'], ['Matchups', '/matchups'], ['Model', '/model'], ['Auction', BASE || '/']];
function SiteNav() {
  return html`<nav class="nav">
    <a class="brand" href=${BASE ? '/' : HOME}><span class="mark"></span>CricpredAI</a>
    ${BASE ? html`<span class="sitelinks">${SITE_PAGES.map(([t, h]) => html`<a class=${t === 'Auction' ? 'on' : ''} href=${h}>${t}</a>`)}</span>` : html`<span class="grow"></span>`}
    <a class="site" href=${SITE} target="_blank" rel="noopener">annay-de.github.io ↗</a>
  </nav>`;
}
const ROLE = { batter: 'Batter', wicketkeeper: 'Wicketkeeper', 'all-rounder': 'All-rounder', pace: 'Pace', spin: 'Spin' };
const KIND = { right_pace: 'right-arm pace', left_pace: 'left-arm pace', off_spin: 'off spin', wrist_spin: 'wrist spin', left_spin: 'left-arm spin', unknown: '' };
const DEFAULT_RULE = 'Not submitted when the window closes: your saved default plays; no default, the automatic pick.';
const STAGE = { league: 'League', qualifier1: 'Qualifier 1', eliminator: 'Eliminator', qualifier2: 'Qualifier 2', final: 'Final' };

function token() {
  let t = null;
  try { t = localStorage.getItem('cpa_token'); } catch (e) {}
  if (!t || t.length < 16) {
    t = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
    try { localStorage.setItem('cpa_token', t); } catch (e) {}
  }
  return t;
}
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (e) {} },
};
// Full names (Sunil Narine for SP Narine), filled when the room's pool loads.
const NAMES = {};
const nm = n => (n && NAMES[n]) || n;
const money = l => l == null ? '–' : l >= 100 ? `₹${(l / 100).toFixed(l % 100 ? (l % 10 ? 2 : 1) : 0)} cr` : `₹${l} L`;
const initials = n => n.replace(/[^A-Za-z ]/g, '').split(' ').filter(Boolean).map(w => w[0]).join('').slice(0, 3).toUpperCase();
const sr = (r, b) => b ? (100 * r / b).toFixed(1) : '–';
const econ = (r, b) => b ? (6 * r / b).toFixed(2) : '–';
const avg = (r, o) => o ? (r / o).toFixed(1) : '–';
const pct = v => `${Math.round(100 * v)}%`;

function Emblem({ f, lg, size }) {
  if (!f) return null;
  const px = size || (lg ? 64 : 36);
  const spec = f.crest || (f.ipl && IPL_SPECS[f.ipl] ? iplCrest(f.ipl) : fallbackSpec(f));
  return html`<span class="crest-wrap" style=${`width:${px}px;height:${px * 126 / 134}px`}><${Crest} spec=${spec} size=${px} title=${f.name} /></span>`;
}

const CATS = [['all', 'All'], ['ipl', 'IPL sides'], ['lion tiger cat panther lynx sabre', 'Big cats'], ['wolf fox bear bull bison boar stag elephant horse gorilla ape', 'Wild'],
  ['bird eagle hawk falcon crow raven owl rooster phoenix', 'Birds'], ['sea shark dolphin octopus wave anchor trident', 'Sea'],
  ['dragon griffin pegasus unicorn hydra wings', 'Mythic'], ['crown king royal sword knight spear axe helmet warrior fist titan', 'Royal and arms'],
  ['sun fire flame lightning thunder storm tornado star chakra lotus torch feather', 'Elements'], ['cricket bat trophy', 'Cricket']];
const ICON_CATS = [...new Set(ICONS.map(i => i.cat))];
const SPEC_KEYS = { s: SHIELDS, p: PATTERNS, b: BORDERS };

function Swatches({ value, onPick }) {
  return html`<div class="swatches small-sw">${CREST_COLOURS.map(([n, c]) => html`<button title=${n} class=${`swatch ${value === c ? 'on' : ''}`} style=${`background:${c}`} onClick=${() => onPick(c)}></button>`)}</div>`;
}

function LogoPicker({ crest, name, onChange }) {
  const ALL_PRESETS = [...TEAM_PRESETS, ...PRESETS];
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState('Presets');
  const [cat, setCat] = useState('all');
  const [q, setQ] = useState('');
  const [iconCat, setIconCat] = useState(ICON_CATS[0]);
  const spec = crest || PRESETS[0].spec;
  const preset = ALL_PRESETS.find(p => JSON.stringify(p.spec) === JSON.stringify(spec));
  const shown = useMemo(() => ALL_PRESETS.filter(p => (cat === 'all' || cat.split(' ').some(t => p.tags.includes(t)))
    && (!q || `${p.name} ${p.tags}`.toLowerCase().includes(q.toLowerCase()))), [cat, q]);
  const set = (k, v) => onChange({ ...spec, [k]: v });
  const setColour = (i, v) => { const c = [...spec.c]; c[i] = v; onChange({ ...spec, c }); };
  const random = () => {
    const pick = o => { const k = Object.keys(o); return k[Math.floor(Math.random() * k.length)]; };
    const col = () => CREST_COLOURS[Math.floor(Math.random() * CREST_COLOURS.length)][1];
    onChange({ s: pick(SHIELDS), p: pick(PATTERNS), c: [col(), col(), col()], e: ICONS[Math.floor(Math.random() * ICONS.length)].id, ec: col(), o: 'none', oc: '#f2b705', b: pick(BORDERS) });
  };
  return html`<div class="logo-picker">
    <button class="logo-current" onClick=${() => setOpen(!open)} aria-expanded=${open}>
      <${Crest} spec=${spec} size=${76} title=${name} />
      <span class="grow" style="text-align:left"><span class="cap">Logo</span><br />${preset ? preset.name : 'Your own design'}</span>
      <span class="mut">Change</span>
    </button>
    ${open && html`<div class="modal" onClick=${e => e.target.classList.contains('modal') && setOpen(false)}><div class="card logo-panel">
      <div class="row between" style="margin-bottom:10px"><div class="row"><${Crest} spec=${spec} size=${44} /><h2 style="margin:0">Team logo</h2></div>
        <button class="btn small primary" onClick=${() => setOpen(false)}>Done</button></div>
      <div class="tabs">${['Presets', 'Make your own'].map(t => html`<button class=${`tab ${t === tab ? 'on' : ''}`} onClick=${() => setTab(t)}>${t}</button>`)}
        <span class="grow"></span><button class="btn small" onClick=${random}>Surprise me</button></div>
      ${tab === 'Presets' ? html`
        <div class="row" style="margin:10px 0">
          <input style="max-width:220px" placeholder="Search: lion, storm, gold…" value=${q} onInput=${e => setQ(e.target.value)} />
          <div class="row">${CATS.map(([k, label]) => html`<button class=${`chip ${cat === k ? 'on' : ''}`} onClick=${() => setCat(k)}>${label}</button>`)}</div>
        </div>
        <div class="preset-grid">${shown.map(p => html`<button class=${`preset ${preset && preset.id === p.id ? 'on' : ''}`} onClick=${() => onChange(p.spec)} title=${p.name}>
          <${Crest} spec=${p.spec} size=${68} title=${p.name} /><span>${p.name}</span></button>`)}</div>
        ${shown.length === 0 && html`<p class="mut">No crest matches that.</p>`}
        <p class="cap">${ALL_PRESETS.length} presets. Pick one, then fine-tune it under Make your own.</p>`
      : html`<div class="builder">
        <div class="builder-preview"><${Crest} spec=${spec} size=${180} /></div>
        <div class="stack builder-controls">
          ${Object.entries(SPEC_KEYS).map(([k, opts]) => html`<div><label>${{ s: 'Shape', p: 'Pattern', b: 'Keyline' }[k]}</label>
            <div class="row">${Object.entries(opts).map(([id, v]) => html`<button class=${`chip ${spec[k] === id ? 'on' : ''}`} onClick=${() => set(k, id)}>
              ${k === 's' ? html`<svg viewBox="0 0 120 132" width="16" height="18"><path d=${v[1]} fill="currentColor" /></svg> ${v[0]}` : v}</button>`)}</div></div>`)}
          <div><label>Emblem</label>
            <div class="row" style="margin-bottom:6px">${ICON_CATS.map(c => html`<button class=${`chip ${iconCat === c ? 'on' : ''}`} onClick=${() => setIconCat(c)}>${c}</button>`)}</div>
            <div class="icon-grid">${ICONS.filter(i => i.cat === iconCat).map(i => html`<button class=${`icon-btn ${spec.e === i.id ? 'on' : ''}`} title=${i.label} onClick=${() => set('e', i.id)}>
              <svg viewBox="0 0 512 512" width="30" height="30"><use href=${`#gi-${i.id}`} fill="currentColor" /></svg></button>`)}</div></div>
          ${[['Field', 0], ['Second colour', 1], ['Trim', 2]].map(([label, i]) => html`<div><label>${label}</label><${Swatches} value=${spec.c[i]} onPick=${v => setColour(i, v)} /></div>`)}
          <div><label>Emblem colour</label><${Swatches} value=${spec.ec} onPick=${v => set('ec', v)} /></div>
        </div></div>`}
    </div></div>`}
  </div>`;
}

// Crests for the ten IPL sides: each team's colours and motif, drawn in our
// own flat style. Not the official logos, which belong to the franchises.
const T = (s, p, c, e, ec, b = 'thin') => ({ s, p, c, e, ec, o: 'none', oc: '#f2b705', b });
const IPL_SPECS = {
  'Chennai Super Kings': T('roundel', 'solid', ['#F9CD05', '#0A4595', '#0A4595'], 'lion', '#0A4595'),
  'Mumbai Indians': T('heater', 'solid', ['#004BA0', '#D1AB3E', '#D1AB3E'], 'chakram', '#D1AB3E'),
  'Royal Challengers Bengaluru': T('heater', 'split', ['#2B2A29', '#D11D26', '#C9A34E'], 'lion', '#C9A34E', 'double'),
  'Kolkata Knight Riders': T('heater', 'solid', ['#3A225D', '#B3A123', '#B3A123'], 'spartan-helmet', '#D4BE3A'),
  'Sunrisers Hyderabad': T('roundel', 'ring', ['#FF822A', '#1A1A1A', '#1A1A1A'], 'eagle-head', '#1A1A1A'),
  'Rajasthan Royals': T('heater', 'fade', ['#EA1A85', '#254AA5', '#F6C744'], 'imperial-crown', '#F6C744'),
  'Delhi Capitals': T('roundel', 'solid', ['#17479E', '#EF1B23', '#EF1B23'], 'tiger-head', '#F6F4EF'),
  'Punjab Kings': T('heater', 'solid', ['#DD1F2D', '#D7D7D7', '#D7D7D7'], 'lion', '#D7D7D7'),
  'Gujarat Titans': T('diamond', 'solid', ['#1B2133', '#DBBE6E', '#DBBE6E'], 'polar-star', '#DBBE6E'),
  'Lucknow Super Giants': T('pentagon', 'band', ['#0057E2', '#F28B00', '#F6F4EF'], 'steelwing-emblem', '#F6F4EF'),
};
const iplCrest = n => (IPL_SPECS[n] ? { ...IPL_SPECS[n], c: [...IPL_SPECS[n].c] } : PRESETS[0].spec);
const TEAM_PRESETS = Object.entries(IPL_SPECS).map(([n, spec], i) => ({ id: `t${i + 1}`, name: n, tags: 'ipl team', spec }));

// ---------------------------------------------------------------- connection

let socket = null, refs = 0, waiting = {}, listeners = new Set(), serverOffset = 0;
function connect(code, onState, onFatal) {
  let closed = false, retry = 0;
  function open() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}${BASE}/ws/${code}`);
    socket = ws;
    ws.onopen = () => {
      retry = 0;
      ws.send(JSON.stringify({ token: token(), name: store.get('cpa_name', ''), password: sessionStorage.getItem(`pw_${code}`) || '' }));
    };
    ws.onmessage = ev => {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'state') { serverOffset = msg.now - Date.now() / 1000; msg.receivedAt = Date.now(); onState(msg); }
      else if (msg.type === 'fatal') { closed = true; onFatal(msg.message); }
      else if (msg.ref && waiting[msg.ref]) { waiting[msg.ref](msg); delete waiting[msg.ref]; }
      else if (msg.type === 'error') toast(msg.message, true);
    };
    ws.onclose = () => { if (!closed) setTimeout(open, Math.min(8000, 500 * 2 ** retry++)); };
  }
  open();
  return () => { closed = true; socket && socket.close(); };
}
function send(type, data = {}) {
  return new Promise(resolve => {
    if (!socket || socket.readyState !== 1) { toast('Reconnecting…', true); return resolve(false); }
    const ref = `r${++refs}`;
    waiting[ref] = msg => { if (msg.type === 'error') toast(msg.message, true); resolve(msg.type === 'ok'); };
    socket.send(JSON.stringify({ type, ref, ...data }));
  });
}
let toastTimer = null;
function toast(text, err = false) { listeners.forEach(fn => fn({ text, err })); clearTimeout(toastTimer); toastTimer = setTimeout(() => listeners.forEach(fn => fn(null)), 3200); }
function Toast() {
  const [t, setT] = useState(null);
  useEffect(() => { listeners.add(setT); return () => listeners.delete(setT); }, []);
  return t ? html`<div class=${`toast ${t.err ? 'err' : ''}`}>${t.text}</div>` : null;
}
function useTick(ms = 200) {
  const [, set] = useState(0);
  useEffect(() => { const id = setInterval(() => set(x => x + 1), ms); return () => clearInterval(id); }, [ms]);
}

// ---------------------------------------------------------------- home

const MODES = [
  { id: 'mega', pool: 'next', type: 'mega', title: html`Mega <em>auction</em>`, text: 'Every side starts empty. Everyone from the last three IPL seasons.', foot: '₹120 cr purse · right-to-match cards' },
  { id: 'mini2027', pool: 'mini2027', type: 'mini', title: html`Mini auction <em>2027</em>`, text: 'The official 2027 list in the official order. Teams keep their real retained players and purses.', foot: '296 players · real purses · overseas fee cap' },
  { id: 'legends', pool: 'legends', type: 'mega', title: html`<em>Legends</em>`, text: 'Every IPL player since 2008, each at his peak.', foot: '₹120 cr purse · all eras' },
];

// The identity someone picked on the home page, applied once they are in the room.
function pendingIdentity(t, name, short, crest) {
  if (!t) return null;
  return { name: name.trim(), short: short.trim(), colours: [crest.c[0], crest.c[1]], crest, home: t.home, ipl: t.own ? null : t.name };
}


function TeamGrid({ identities, value, onPick, claimed = {}, onOwn, own }) {
  return html`<div class="teamgrid">${identities.map(t => {
    const who = claimed[t.name];
    // a claimed side shows the name and logo its owner gave it
    const f = who && who.f;
    const crest = (f && f.crest) || iplCrest(t.name);
    const label = f ? f.name : t.name;
    return html`<button class=${`teamtile ${value === t.name ? 'on' : ''}`} disabled=${!!who && !who.ai && value !== t.name} title=${t.name} onClick=${() => onPick(t, who)}>
      <${Crest} spec=${crest} size=${40} />
      <span class="tname">${label}</span>
      ${who ? html`<span class=${`who ${who.ai ? 'ai' : ''}`}>${who.ai ? 'AI' : who.name}</span>` : null}
    </button>`;
  })}
  ${onOwn && html`<button class=${`teamtile own ${own ? 'on' : ''}`} onClick=${onOwn}><span class="plus">+</span><span>Make your own</span></button>`}
  </div>`;
}

function Home() {
  const [name, setName] = useState(store.get('cpa_name', ''));
  const [step, setStep] = useState(store.get('cpa_name', '') ? 1 : 0);
  const [team, setTeam] = useState(null);
  const [teamName, setTeamName] = useState('');
  const [short, setShort] = useState('');
  const [crest, setCrest] = useState(PRESETS[0].spec);
  const [mode, setMode] = useState('mega');
  const [visibility, setVisibility] = useState('private');
  const [identities, setIdentities] = useState([]);
  const [open, setOpen] = useState({ rooms: [], waiting: 0 });
  const [code, setCode] = useState('');
  const [mine, setMine] = useState([]);
  useEffect(() => {
    fetch(`${BASE}/api/my-rooms?token=${token()}`).then(r => r.json()).then(setMine).catch(() => {});
    fetch(`${BASE}/api/identities`).then(r => r.json()).then(setIdentities).catch(() => {});
    const load = () => !document.hidden && fetch(`${BASE}/api/open-rooms`).then(r => r.json()).then(setOpen).catch(() => {});
    load();
    const id = setInterval(load, 8000);
    return () => clearInterval(id);
  }, []);
  const chosen = MODES.find(m => m.id === mode);
  const remember = code => {
    store.set('cpa_name', name.trim());
    if (team && teamName.trim()) sessionStorage.setItem(`cpa_pick_${code}`, JSON.stringify(pendingIdentity(team, teamName, short, crest)));
  };
  async function create() {
    if (!name.trim()) { setStep(0); return toast('Add your name first', true); }
    const r = await fetch(`${BASE}/api/rooms`, { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ name: `${name.trim()}'s room`, player: name.trim(), token: token(), pool: chosen.pool, auction_type: chosen.type, public: visibility === 'public' }) });
    const data = await r.json();
    if (!r.ok) return toast(data.detail || 'Could not create the room', true);
    remember(data.code);
    location.href = `${BASE}/r/${data.code}`;
  }
  function go(c) {
    if (!name.trim()) { setStep(0); return toast('Add your name first', true); }
    c = (c || '').trim().toUpperCase();
    if (c.length !== 6) return toast('Codes have six letters', true);
    remember(c);
    location.href = `${BASE}/r/${c}`;
  }
  const pickTeam = t => { setTeam(t); setTeamName(t.name); setShort(t.short); setCrest(iplCrest(t.name)); };
  const pickOwn = () => { setTeam({ own: true }); setTeamName(''); setShort(''); setCrest(PRESETS[0].spec); if (mode === 'mini2027') setMode('mega'); };
  const own = !!(team && team.own);
  const waiting = open.rooms.filter(r => r.phase === 'lobby' && r.pool === chosen.pool && (chosen.pool === 'mini2027' || r.auction_type === chosen.type));
  return html`<main>
    <div class="hero">
      <div class="eyebrow">Auction · up to ten sides</div>
      <h1>Run your own <em>auction</em></h1>
      <p class="mut">Bid with friends under IPL rules, pick your eleven before every match without the others seeing it, then play the season ball by ball on the CricpredAI engine.</p>
    </div>
    <div class="card wizard stack">
      <div class="steps">${[0, 1, 2, 3].map(k => html`<i class=${k <= step ? 'on' : ''}></i>`)}</div>
      ${step === 0 && html`<div class="stack">
        <h2>Your <em>name</em></h2>
        <input value=${name} maxlength="24" placeholder="How others will see you" onInput=${e => setName(e.target.value)} onKeyDown=${e => e.key === 'Enter' && name.trim() && setStep(1)} />
        <div class="row"><button class="btn primary" disabled=${!name.trim()} onClick=${() => setStep(1)}>Next</button></div>
      </div>`}
      ${step === 1 && html`<div class="stack">
        <div class="row between"><h2 style="margin:0">Pick your <em>team</em></h2><button class="link" onClick=${() => setStep(0)}>${name} · change</button></div>
        <${TeamGrid} identities=${identities} value=${team && team.name} onPick=${pickTeam} onOwn=${pickOwn} own=${own} />
        ${team && html`<div class="teamform">
          <div class="fields">
            <div class="field"><label>Team name</label><input value=${teamName} maxlength="32" placeholder="Call your side anything" onInput=${e => setTeamName(e.target.value)} /></div>
            <div class="field"><label>Short name</label><input value=${short} maxlength="4" placeholder=${teamName.trim().slice(0, 3).toUpperCase() || 'ABC'} onInput=${e => setShort(e.target.value.toUpperCase())} /></div>
          </div>
          <${LogoPicker} crest=${crest} name=${teamName} onChange=${setCrest} />
        </div>`}
        <p class="cap">${own ? 'A side of your own starts with no right-to-match cards and cannot play the 2027 mini auction.'
          : team ? `Whatever you call it, you play as ${team.short}: its right-to-match cards in a mega auction, its retained players in the 2027 mini auction.`
          : 'Pick an IPL side or make your own. You can also choose in the room.'}</p>
        <div class="row"><button class="btn primary" disabled=${team && !teamName.trim()} onClick=${() => setStep(2)}>${team ? `Next: play as ${teamName.trim() || '…'}` : 'Next: choose in the room'}</button></div>
      </div>`}
      ${step === 2 && html`<div class="stack">
        <div class="row between"><h2 style="margin:0">Pick the <em>auction</em></h2><button class="link" onClick=${() => setStep(1)}>Back</button></div>
        <div class="modes">${MODES.map(m => { const off = own && m.id === 'mini2027'; return html`<button class=${`mode ${mode === m.id ? 'on' : ''}`} disabled=${off} onClick=${() => { setMode(m.id); setStep(3); }}>
          <div class="t">${m.title}</div><div class="d">${m.text}</div><div class="f">${off ? 'Needs one of the ten IPL sides' : m.foot}</div></button>`; })}</div>
      </div>`}
      ${step === 3 && html`<div class="stack">
        <div class="row between"><h2 style="margin:0">Who can <em>join</em>?</h2><button class="link" onClick=${() => setStep(2)}>Back</button></div>
        <div class="modes" style="grid-template-columns:repeat(2,minmax(0,1fr))">
          <button class=${`mode ${visibility === 'private' ? 'on' : ''}`} onClick=${() => setVisibility('private')}><div class="t">Private</div><div class="d">Only people with your link or code.</div></button>
          <button class=${`mode ${visibility === 'public' ? 'on' : ''}`} onClick=${() => setVisibility('public')}><div class="t">Public</div><div class="d">Listed below for anyone to join.</div></button>
        </div>
        <div class="row">
          <button class="btn primary" onClick=${create}>Start my own room</button>
          ${waiting.length ? html`<button class="btn blue" onClick=${() => go(waiting[0].code)}>Join a waiting room (${waiting.length})</button>` : null}
        </div>
        <p class="cap">${chosen.foot}. Empty places can go to AI managers before you start.</p>
      </div>`}
    </div>

    <div class="grid g2" style="margin-top:18px">
      <div class="card stack">
        <div class="row between"><h2 style="margin:0">Open <em>rooms</em></h2><span class="tag ${open.rooms.length ? 'good' : ''}"><span class=${`dot ${open.rooms.length ? 'on' : ''}`}></span>${open.rooms.length} open</span></div>
        ${open.rooms.length ? html`<div class="rooms">${open.rooms.slice(0, 8).map(r => html`<div class="roomrow">
          <div style="min-width:0"><div>${r.name}</div><div class="cap">${r.pool === 'legends' ? 'Legends' : r.pool === 'mini2027' ? 'Mini 2027' : r.auction_type === 'mini' ? 'Mini' : 'Mega'} · ${r.phase === 'lobby' ? `${r.franchises}/${r.max} sides` : `bidding, ${r.places ? `${r.places} place${r.places === 1 ? '' : 's'} free` : `${r.free_ai} AI side${r.free_ai === 1 ? '' : 's'} free`}`} · ${r.online} online</div></div>
          <span class="mono cap">${r.code}</span>
          <button class="btn small white" onClick=${() => go(r.code)}>${r.phase === 'lobby' ? 'Join' : 'Take a side'}</button></div>`)}</div>`
          : html`<p class="mut">No public rooms right now. Start one and pick Public.</p>`}
      </div>
      <div class="card stack">
        <h2>Join with a <em>code</em></h2>
        <div class="row" style="flex-wrap:nowrap"><input value=${code} maxlength="6" placeholder="ABC123" style="text-transform:uppercase" onInput=${e => setCode(e.target.value)} onKeyDown=${e => e.key === 'Enter' && go(code)} />
          <button class="btn blue" onClick=${() => go(code)}>Join</button></div>
        ${mine.length ? html`<h3 style="margin-top:14px">Your rooms</h3><div class="tablewrap"><table><tr><th>Room</th><th>Code</th><th>Stage</th><th>Champion</th></tr>
          ${mine.map(r => html`<tr class="click" onClick=${() => location.href = `${BASE}/r/${r.code}`}><td>${r.name}</td><td class="mono">${r.code}</td><td>${r.phase}</td><td>${r.champion || ''}</td></tr>`)}</table></div>` : null}
      </div>
    </div>

    <div class="grid g3" style="margin-top:18px">
      <div class="card solid"><h3>Live <em>bidding</em></h3><p class="mut small">IPL purse, squad sizes, overseas limits and bid steps. Sets in order, unsold players, an accelerated round and right-to-match cards. Space bar to bid.</p></div>
      <div class="card"><h3>Hidden <em>lineups</em></h3><p class="mut small">Before every match each side picks an eleven nobody else sees. When the window closes, both lock and the match is played.</p></div>
      <div class="card light"><h3>A real <em>season</em></h3><p class="small mut">Fixtures, playoffs, a champion and awards, every ball simulated by the same engine as the Lab. AI managers fill empty places.</p></div>
    </div>
  </main>`;
}

// ---------------------------------------------------------------- room shell

function RoomApp({ code }) {
  const [state, setState] = useState(null);
  const [pool, setPool] = useState(null);
  const [fatal, setFatal] = useState(null);
  const [tab, setTab] = useState(null);
  const [match, setMatch] = useState(null);
  useEffect(() => connect(code, setState, msg => {
    if (msg === 'wrong password') {
      const pw = prompt('This room has a password');
      if (pw != null) { sessionStorage.setItem(`pw_${code}`, pw); location.reload(); return; }
    }
    setFatal(msg);
  }), [code]);
  useEffect(() => {
    if (!state || state.you.franchise) return;
    if (!(state.room.phase === 'lobby' && !state.you.spectator) && !(state.room.phase === 'auction' && state.room.places > 0)) return;
    const key = `cpa_pick_${code}`, raw = sessionStorage.getItem(key);
    if (!raw) return;
    sessionStorage.removeItem(key);
    const pick = JSON.parse(raw);
    const held = pick.ipl && state.franchises.find(f => f.ipl === pick.ipl);
    if (held) {
      if (held.ai && !held.owner) send('takeover', { franchise: held.id }).then(ok => ok && send('franchise', { identity: { ...pick, home: held.home } }));
      else toast(`${pick.ipl} is taken; pick another side`, true);
      return;
    }
    const taken = new Set(state.franchises.map(f => f.home));
    if (!state.grounds.includes(pick.home) || (taken.has(pick.home) && !state.room.settings.share_grounds)) pick.home = state.grounds.find(g => !taken.has(g)) || state.grounds[0];
    send('franchise', { identity: pick });
  }, [state && state.room.phase, state && state.you.franchise]);
  const poolKey = state ? state.room.settings.pool : null;
  useEffect(() => {
    if (!poolKey) return;
    fetch(`${BASE}/api/rooms/${code}/pool`).then(r => r.json()).then(d => { d.byName = Object.fromEntries(d.players.map(p => [p.name, p])); d.players.forEach(p => { NAMES[p.name] = p.full_name || p.name; }); setPool(d); });
  }, [poolKey]);
  if (fatal) return html`<main><div class="card"><h2>${fatal}</h2><a href=${HOME}>Back to the start</a></div></main>`;
  if (!state || !pool) return html`<main><div class="empty">Connecting…</div></main>`;
  const phase = state.room.phase;
  const tabs = phase === 'lobby' ? ['Lobby'] : phase === 'auction' ? ['Auction', 'Squads', 'Rules'] : ['Season', 'Squads', 'Auction', 'Records', 'Rules'];
  const current = tabs.includes(tab) ? tab : tabs[0];
  const ctx = { state, pool, code, openMatch: setMatch };
  return html`
    <${SiteNav} />
    <div class="roombar">
      <a class="btn small" href=${HOME}>← Rooms</a>
      <span>${state.room.name}</span><span class="code">${state.room.code}</span>
      ${state.room.closed ? html`<span class="tag red">Closed</span>` : state.room.settings.listed ? html`<span class="tag good">Public</span>` : html`<span class="tag">Private</span>`}
      <span class="grow"></span>
      ${state.you.host && !state.room.closed && html`<button class="btn small" onClick=${() => { if (confirm('Close this room for everyone? Bidding and matches stop, and it leaves the public list. Results stay here.')) send('close_room'); }}>Close room</button>`}
      <div class="tabs">${tabs.map(t => html`<button class=${`tab ${t === current ? 'on' : ''}`} onClick=${() => setTab(t)}>${t}</button>`)}</div>
    </div>
    <main>
      ${state.room.closed && html`<div class="card solid" style="margin-bottom:18px"><h3 style="margin:0">This room is <em>closed</em></h3>
        <p class="cap" style="margin:4px 0 0">The host closed it. Squads, results and records stay readable; nothing more will be played.</p></div>`}
      ${!state.room.closed && html`<${Takeover} state=${state} />`}
      ${current === 'Lobby' && html`<${Lobby} ...${ctx} />`}
      ${current === 'Auction' && html`<${Auction} ...${ctx} />`}
      ${current === 'Squads' && html`<${Squads} ...${ctx} />`}
      ${current === 'Season' && html`<${Season} ...${ctx} />`}
      ${current === 'Records' && html`<${Records} ...${ctx} />`}
      ${current === 'Rules' && html`<${Settings} state=${state} />`}
    </main>
    ${match && html`<${MatchModal} code=${code} id=${match} state=${state} onClose=${() => setMatch(null)} />`}
    <${Moment} state=${state} />
    <${Toast} />`;
}

const fby = (state, id) => state.franchises.find(f => f.id === id);

// One short burst in the team's colours; the canvas is removed when it ends.
function confetti(colours) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const c = document.createElement('canvas');
  c.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:70';
  c.width = innerWidth; c.height = innerHeight;
  document.body.appendChild(c);
  const ctx = c.getContext('2d');
  const parts = Array.from({ length: 130 }, () => ({
    x: innerWidth / 2 + (Math.random() - 0.5) * 120, y: innerHeight * 0.42, vx: (Math.random() - 0.5) * 16, vy: -Math.random() * 14 - 4,
    r: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.4, w: 6 + Math.random() * 6, h: 3 + Math.random() * 4,
    col: colours[Math.floor(Math.random() * colours.length)],
  }));
  const start = performance.now();
  (function frame(t) {
    const age = t - start;
    ctx.clearRect(0, 0, c.width, c.height);
    for (const p of parts) {
      p.vy += 0.38; p.vx *= 0.99; p.x += p.vx; p.y += p.vy; p.r += p.vr;
      ctx.save(); ctx.globalAlpha = Math.max(0, 1 - age / 1700); ctx.translate(p.x, p.y); ctx.rotate(p.r);
      ctx.fillStyle = p.col; ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h); ctx.restore();
    }
    if (age < 1700) requestAnimationFrame(frame); else c.remove();
  })(start);
}

function Moment({ state }) {
  const [shown, setShown] = useState(null);
  const last = [...(state.activity || [])].reverse().find(e => e.kind === 'sold' || e.kind === 'unsold');
  useEffect(() => {
    if (!last || state.room.phase !== 'auction') return;
    const fresh = (Date.now() / 1000 + serverOffset) - last.at < 4;
    if (!fresh || (shown && shown.seq >= last.seq)) return;
    setShown(last);
    if (last.kind === 'sold') {
      const f = fby(state, last.franchise);
      confetti([...(f?.crest?.c || f?.colours || ['#f2b705', '#ff8a00']), '#ffd76a']);
    }
    const t = setTimeout(() => setShown(s => (s && s.seq === last.seq ? { ...s, done: true } : s)), 900);
    return () => clearTimeout(t);
  }, [last && last.seq]);
  if (!shown || shown.done) return null;
  const up = state.auction.lot;
  if (up && up.number !== shown.number) return null;
  const f = shown.kind === 'sold' ? fby(state, shown.franchise) : null;
  return html`<div class="moment" key=${shown.seq}><div class=${`moment-card ${shown.kind}`}>
    <div class="stamp">${shown.kind === 'sold' ? 'Sold' : 'Unsold'}</div>
    <div class="who">${nm(shown.player)}</div>
    ${f && html`<div class="row"><${Emblem} f=${f} size=${56} /><div><div>${f.name}</div><div class="bigbid" style="font-size:30px">${money(shown.price)}</div></div></div>`}
    ${shown.rtm && html`<div class="cap">With a right-to-match card</div>`}
  </div></div>`;
}

function Champion({ state, f }) {
  useEffect(() => {
    const key = `champ_${state.room.code}`;
    try { if (sessionStorage.getItem(key)) return; sessionStorage.setItem(key, '1'); } catch (e) {}
    setTimeout(() => confetti([...(f.crest?.c || f.colours), '#ffd76a', '#f2b705']), 300);
  }, []);
  return html`<div class="card champion" style="margin-bottom:16px">
    <div class="rays"></div>
    <svg class="trophy" viewBox="0 0 512 512"><defs><linearGradient id="trophy-gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff3c4" /><stop offset="0.5" stop-color="#f2b705" /><stop offset="1" stop-color="#8a5a00" /></linearGradient></defs>
      <use href="#gi-trophy-cup" fill="url(#trophy-gold)" /></svg>
    <div class="cap" style="margin-top:6px">Champions</div>
    <div class="row" style="justify-content:center;margin-top:6px"><${Emblem} f=${f} size=${72} /><h2>${f.name}</h2></div>
  </div>`;
}
const fname = (state, id) => (fby(state, id) || {}).name || id;

// ---------------------------------------------------------------- lobby

function FranchiseForm({ state }) {
  const mine = fby(state, state.you.franchise);
  const [form, setForm] = useState(() => mine ? { ...mine, crest: mine.crest || (mine.ipl && IPL_SPECS[mine.ipl] ? iplCrest(mine.ipl) : fallbackSpec(mine)) } : { name: '', short: '', colours: [PRESETS[0].spec.c[0], PRESETS[0].spec.c[1]], crest: PRESETS[0].spec, home: state.grounds[0] });
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
  const taken = new Set(state.franchises.filter(f => f.id !== state.you.franchise).map(f => f.home));
  const takenIpl = new Set(state.franchises.filter(f => f.id !== state.you.franchise).map(f => f.ipl));
  const pickIpl = t => setForm(f => { const crest = iplCrest(t.name); return { ...f, name: t.name, short: t.short, colours: [crest.c[0], crest.c[1]], crest, home: t.home || f.home, ipl: t.name }; });
  return html`<div class="stack">
    <div class="field"><label>Play as an IPL team, or make your own below</label><div class="row">
      ${state.identities.map(t => html`<button class=${`btn small ${form.ipl === t.name ? 'blue' : ''}`} disabled=${takenIpl.has(t.name)} onClick=${() => pickIpl(t)}>${t.short}</button>`)}
      <button class=${`btn small ${!form.ipl ? 'blue' : ''}`} onClick=${() => set('ipl', null)}>Custom</button></div>
      <div class="cap">An IPL team holds right-to-match cards for its own former players in a mega auction.</div></div>
    <div class="fields">
      <div class="field"><label>Name</label><input value=${form.name} maxlength="32" onInput=${e => set('name', e.target.value)} /></div>
      <div class="field"><label>Short name</label><input value=${form.short} maxlength="4" onInput=${e => set('short', e.target.value.toUpperCase())} /></div>
    </div>
    <div class="field"><label>Home ground</label>
      <select value=${form.home} onChange=${e => set('home', e.target.value)}>
        ${state.grounds.map(g => html`<option value=${g} disabled=${taken.has(g) && !state.room.settings.share_grounds}>${g}${taken.has(g) ? ' (taken)' : ''}</option>`)}
      </select></div>
    <${LogoPicker} crest=${form.crest} name=${form.name} onChange=${c => setForm(f => ({ ...f, crest: c, colours: [c.c[0], c.c[1]] }))} />
    <div class="row">
      <button class="btn primary" onClick=${() => send('franchise', { identity: { ...form, short: form.short || initials(form.name) } })}>${mine ? 'Save' : 'Create'}</button>
      ${mine && html`<label class="check"><input type="checkbox" checked=${state.members.find(m => m.id === state.you.id)?.ready} onChange=${e => send('ready', { ready: e.target.checked })} /> Ready</label>`}
    </div>
  </div>`;
}

const SETTING_FIELDS = [
  ['pool', 'Player pool', 'select', [['next', 'Next season'], ['mini2027', '2027 mini auction (official list)'], ['legends', 'Legends']]],
  ['auction_type', 'Auction rules', 'select', [['mega', 'Mega: right-to-match cards'], ['mini', 'Mini: overseas pay capped at ₹18 cr']]],
  ['rtm_cards', 'Right-to-match cards', 'int'],
  ['purse', 'Purse (crore)', 'crore'], ['squad_min', 'Smallest squad', 'int'], ['squad_max', 'Largest squad', 'int'],
  ['overseas_max', 'Overseas in squad', 'int'], ['overseas_xi', 'Overseas in XI', 'int'],
  ['timer', 'Seconds per player', 'select', [[5, '5'], [10, '10'], [15, '15'], [20, '20'], [25, '25']]], ['timer_bid', 'Seconds after a bid', 'int'], ['timer_fast', 'Seconds, accelerated round', 'int'],
  ['max_franchises', 'Most franchises', 'int'], ['main_list', 'Players in main list (0 = automatic)', 'int'], ['nominations', 'Accelerated picks each', 'int'],
  ['ai_level', 'AI managers', 'select', [['casual', 'Casual'], ['standard', 'Standard'], ['sharp', 'Sharp']]],
  ['format', 'League', 'select', [['single', 'Play each side once'], ['double', 'Home and away']]],
  ['playoffs', 'Playoffs', 'select', [['four', 'Top four'], ['two', 'Top two final'], ['none', 'League only']]],
  ['match_mode', 'Matches', 'select', [['instant', 'Instant'], ['live', 'Watch live, over by over'], ['managed', 'Managed, decisions between overs']]],
  ['lineup_window_first', 'Seconds for lineups, first match', 'int'], ['lineup_window', 'Seconds for lineups, later matches', 'int'],
  ['impact_player', 'Impact Player', 'bool'], ['spectators', 'Spectators', 'bool'], ['share_grounds', 'Shared home grounds', 'bool'],
  ['helpers', 'Helpers', 'bool'], ['listed', 'Listed publicly', 'bool'],
];

function Settings({ state }) {
  const s = state.room.settings;
  const lobby = state.room.phase === 'lobby';
  const live = new Set(state.auction.live_settings || []);
  const can = k => state.you.host && !state.room.closed && (lobby || live.has(k));
  const change = (k, v) => send('settings', { changes: { [k]: v } });
  const shown = lobby ? SETTING_FIELDS : [...SETTING_FIELDS.filter(([k]) => live.has(k)), ...SETTING_FIELDS.filter(([k]) => !live.has(k))];
  return html`<div class="card stack">
    <h2>Rules ${!state.you.host && html`<span class="tag">set by the host</span>`}</h2>
    ${!lobby && html`<p class="cap" style="margin:0">${state.you.host ? 'Changes apply straight away, from the next player or match. Purse, squad sizes and the player pool are fixed once bidding starts.' : 'The host can change timers and match settings as the room goes on.'}</p>`}
    <div class="fields">
      ${shown.map(([k, label, kind, opts]) => kind === 'bool'
        ? html`<label class="check field"><input type="checkbox" disabled=${!can(k)} checked=${s[k]} onChange=${e => change(k, e.target.checked)} /> ${label}</label>`
        : html`<div class="field"><label>${label}</label>
          ${kind === 'select'
            ? html`<select disabled=${!can(k)} value=${s[k]} onChange=${e => change(k, typeof s[k] === 'number' ? +e.target.value : e.target.value)}>${opts.map(([v, t]) => html`<option value=${v}>${t}</option>`)}</select>`
            : html`<input disabled=${!can(k)} type="number" value=${kind === 'crore' ? s[k] / 100 : s[k]} onChange=${e => change(k, kind === 'crore' ? Math.round(+e.target.value * 100) : +e.target.value)} />`}
        </div>`)}
      ${can('password') && html`<div class="field"><label>Password</label><input type="text" placeholder=${s.password ? 'Set' : 'None'} onChange=${e => change('password', e.target.value)} /></div>`}
    </div>
  </div>`;
}

// Someone without a side can join a running auction: with a new side while
// places are free, or by running a free AI franchise.
function Takeover({ state }) {
  const [own, setOwn] = useState(null);
  const free = state.franchises.filter(f => f.ai && !f.owner);
  const places = state.room.phase === 'auction' ? state.room.places || 0 : 0;
  if (state.you.franchise || !['lobby', 'auction'].includes(state.room.phase)) return null;
  if (state.room.phase === 'lobby' && !state.you.spectator) return null;
  if (!free.length && !places) return null;
  const official = state.room.settings.pool === 'mini2027';
  const taken = new Set(state.franchises.map(f => f.ipl).filter(Boolean));
  const homeFor = h => { const used = new Set(state.franchises.map(f => f.home)); return state.grounds.includes(h) && (!used.has(h) || state.room.settings.share_grounds) ? h : (state.grounds.find(g => !used.has(g)) || state.grounds[0]); };
  const joinAs = identity => send('franchise', { identity: { ...identity, home: homeFor(identity.home) } });
  return html`<div class="card solid stack" style="margin-bottom:18px">
    <div><h3 style="margin:0">Join the <em>auction</em></h3><p class="cap" style="margin:4px 0 0">Bidding has started. ${places ? `${places} place${places === 1 ? ' is' : 's are'} free: bring your own side with a full purse for the players still to come.` : ''} ${free.length ? 'Or run an AI side from here on, with its squad and purse as they stand.' : ''}</p></div>
    ${places > 0 && html`<${TeamGrid} identities=${state.identities.filter(t => !taken.has(t.name))} value=${null}
      onPick=${t => joinAs(pendingIdentity(t, t.name, t.short, iplCrest(t.name)))}
      onOwn=${official ? null : () => setOwn({ name: '', short: '', crest: PRESETS[0].spec })} own=${!!own} />`}
    ${own && html`<div class="teamform">
      <div class="fields">
        <div class="field"><label>Team name</label><input value=${own.name} maxlength="32" placeholder="Call your side anything" onInput=${e => setOwn({ ...own, name: e.target.value })} /></div>
        <div class="field"><label>Short name</label><input value=${own.short} maxlength="4" onInput=${e => setOwn({ ...own, short: e.target.value.toUpperCase() })} /></div>
      </div>
      <${LogoPicker} crest=${own.crest} name=${own.name} onChange=${crest => setOwn({ ...own, crest })} />
    </div>
    <div class="row"><button class="btn primary" disabled=${!own.name.trim()} onClick=${() => joinAs(pendingIdentity({ own: true }, own.name, own.short || initials(own.name), own.crest))}>Join as ${own.name.trim() || '…'}</button></div>`}
    ${free.length > 0 && html`<div class="row">${free.map(f => html`<button class="btn small white" onClick=${() => send('takeover', { franchise: f.id })}><${Emblem} f=${f} /> Run ${f.short}</button>`)}</div>`}
  </div>`;
}

function Lobby({ state }) {
  const host = state.you.host;
  const sides = state.franchises.length;
  const link = `${location.origin}${BASE}/r/${state.room.code}`;
  const mine = fby(state, state.you.franchise);
  const claimed = {};
  state.franchises.forEach(f => { if (f.ipl) claimed[f.ipl] = { ai: f.ai && !f.owner, id: f.id, f, name: (state.members.find(m => m.id === f.owner) || {}).name || '' }; });
  const pick = (t, who) => {
    if (state.you.spectator) return toast('You are watching this room', true);
    if (who && who.ai) { if (mine) return toast('You already run a franchise', true); return send('takeover', { franchise: who.id }); }
    const identity = pendingIdentity(t, t.name, t.short, iplCrest(t.name));
    const taken = new Set(state.franchises.filter(f => f.id !== state.you.franchise).map(f => f.home));
    if (!state.grounds.includes(identity.home) || (taken.has(identity.home) && !state.room.settings.share_grounds)) identity.home = state.grounds.find(g => !taken.has(g)) || state.grounds[0];
    send('franchise', { identity });
  };
  const share = async () => {
    if (navigator.share) { try { await navigator.share({ title: 'Join my auction', text: `Room ${state.room.code}`, url: link }); return; } catch { /* closed */ } }
    navigator.clipboard?.writeText(link); toast('Invite link copied');
  };
  const free = state.room.settings.max_franchises - state.franchises.length;
  return html`
    <div class="row between" style="margin-bottom:18px">
      <div><div class="eyebrow">${state.room.settings.pool === 'mini2027' ? 'The official 2027 list · each side starts with its retained players and purse' : `${state.room.pool_label} pool · ${state.room.settings.auction_type === 'mini' ? 'Mini' : 'Mega'} auction`}</div>
        <h1>The <em>lobby</em></h1><p class="mut">${sides} of ${state.room.settings.max_franchises} sides. The host starts the auction when ready; places left open can be filled by people who join later.</p></div>
      ${host && html`<div class="row">
        ${free > 0 && html`<button class="btn" onClick=${() => send('fill_ai')}>Fill ${free} place${free === 1 ? '' : 's'} with AI</button>`}
        ${free > 0 && sides > 0 && html`<button class="btn" onClick=${async () => { if (await send('fill_ai')) send('start_auction'); }}>Fill with AI and start</button>`}
        <button class="btn primary" disabled=${!sides} title=${sides ? '' : 'Pick your side first'} onClick=${() => send('start_auction')}>${free > 0 ? 'Start without AI' : 'Start auction'}</button>
      </div>`}
    </div>
    ${host && sides === 1 && html`<div class="card light" style="margin-bottom:18px"><p class="small" style="margin:0"><b>The room is empty apart from you.</b> You can start anyway: anyone with the code or link can join with their own side at any time while bidding is on, and you can add AI sides later. The season needs at least two sides.</p></div>`}
    <div class="grid g2">
      <div class="card stack">
        <h2>Invite <em>friends</em></h2>
        <p class="mut small">${free > 0 ? `${free} place${free === 1 ? '' : 's'} free.` : 'The room is full.'} Share the link or the code <span class="mono" style="color:var(--gold)">${state.room.code}</span>.</p>
        <div class="share"><input readonly value=${link} onFocus=${e => e.target.select()} />
          <button class="btn small" onClick=${() => { navigator.clipboard?.writeText(link); toast('Invite link copied'); }}>Copy</button></div>
        <div class="row"><a class="btn small wa" target="_blank" rel="noopener" href=${`https://wa.me/?text=${encodeURIComponent(`Join my CricpredAI auction: ${link}`)}`}>WhatsApp</a>
          <button class="btn small" onClick=${share}>Share…</button>
          ${host && html`<label class="check small"><input type="checkbox" checked=${state.room.settings.listed} onChange=${e => send('settings', { changes: { listed: e.target.checked } })} /> List publicly</label>`}</div>
        <h3 style="margin-top:10px">People</h3>
        ${state.members.map(m => html`<div class="row between small">
          <span><span class=${`dot ${m.connected ? 'on' : ''}`}></span> ${m.name}${m.id === state.room.host ? ' · host' : ''}${m.spectator ? ' · watching' : ''}${m.ready ? ' · ready' : ''}</span>
          ${host && m.id !== state.you.id && html`<span class="row"><button class="link" onClick=${() => send('transfer_host', { member: m.id })}>Make host</button><button class="link" onClick=${() => send('kick', { member: m.id })}>Remove</button></span>`}
        </div>`)}
        ${host && html`<label class="check small"><input type="checkbox" checked=${state.room.locked} onChange=${e => send('lock', { locked: e.target.checked })} /> Lock the room</label>`}
      </div>
      <div class="card stack">
        <div class="row between"><h2 style="margin:0">Pick a <em>side</em></h2>${host && html`<button class="btn small" onClick=${() => send('add_ai')}>Add one AI side</button>`}</div>
        <${TeamGrid} identities=${state.identities} value=${mine && mine.ipl} onPick=${pick} claimed=${claimed} />
        ${state.franchises.filter(f => !f.ipl).length ? html`<div class="strip">${state.franchises.filter(f => !f.ipl).map(f => html`<div class="fcard"><${Emblem} f=${f} />
          <div class="meta grow"><div class="name">${f.name}</div><div class="cap">${f.home}</div></div></div>`)}</div>` : null}
        ${host && html`<div class="strip">${state.franchises.map(f => html`<div class="fcard"><${Emblem} f=${f} /><div class="meta grow"><div class="name">${f.name}</div>
          <div class="cap">${f.short} · ${f.ai ? `AI, ${f.level}` : (state.members.find(m => m.id === f.owner) || {}).name}</div></div>
          <button class="icon" title="Remove" onClick=${() => send('remove_franchise', { franchise: f.id })}>×</button></div>`)}</div>`}
      </div>
    </div>
    ${!state.you.spectator && html`<details class="card" style="margin-top:18px" open=${!mine}><summary style="cursor:pointer"><h2 style="display:inline">${mine ? html`Your <em>franchise</em>` : html`Or make your <em>own</em>`}</h2></summary>
      <div style="margin-top:14px"><${FranchiseForm} state=${state} key=${state.you.franchise || 'new'} /></div></details>`}
    <div style="margin-top:18px"><${Settings} state=${state} /></div>`;
}

// ---------------------------------------------------------------- player card

function PlayerFacts({ p }) {
  if (!p) return null;
  if (p.new) return html`<div class="stack"><div class="row small mut"><span class="tag">${ROLE[p.role]}</span>
      <span class=${`tag ${p.overseas ? 'blue' : ''}`}>${p.country || ''}</span>${p.set ? html`<span class="tag">${p.set}</span>` : null}</div>
    <p class="mut small">No T20 record in our data. In matches he plays as a typical player of the league in his role.</p></div>`;
  const r = p.records || {};
  const bat = r.bat, bowl = r.bowl, last = r.latest || {};
  return html`<div class="stack">
    <div class="row small mut">
      <span class="tag">${ROLE[p.role]}</span>
      ${p.overseas ? html`<span class="tag blue">Overseas · ${p.country}</span>` : p.overseas === false ? html`<span class="tag">${p.country}</span>` : html`<span class="tag">Country not recorded</span>`}
      ${p.age && html`<span class="tag">Age ${Math.floor(p.age)}</span>`}
      <span class="tag">${p.hand === 'left' ? 'Left-hand bat' : p.hand === 'right' ? 'Right-hand bat' : 'Batting hand unknown'}</span>
      ${KIND[p.bowling] && html`<span class="tag">${KIND[p.bowling]}</span>`}
    </div>
    <div class="stats">
      <div class="stat"><span class="v">${r.matches || 0}</span><span class="k">IPL matches</span></div>
      ${bat ? html`
        <div class="stat"><span class="v">${bat.runs}</span><span class="k">runs</span></div>
        <div class="stat"><span class="v">${sr(bat.runs, bat.balls)}</span><span class="k">strike rate</span></div>
        <div class="stat"><span class="v">${avg(bat.runs, bat.outs)}</span><span class="k">average</span></div>` : html`<div class="stat"><span class="v">–</span><span class="k">no batting</span></div>`}
      ${bowl ? html`
        <div class="stat"><span class="v">${bowl.wickets}</span><span class="k">wickets</span></div>
        <div class="stat"><span class="v">${econ(bowl.runs, bowl.balls)}</span><span class="k">economy</span></div>` : null}
    </div>
    <div class="cap">
      ${r.seasons ? `IPL ${r.seasons[0]}${r.seasons[1] !== r.seasons[0] ? `–${r.seasons[1]}` : ''}` : ''}${r.teams?.length ? ` · ${r.teams.join(', ')}` : ''}
      ${last.bat || last.bowl ? html` · ${last.season}: ${last.bat ? `${last.bat.runs} runs at ${sr(last.bat.runs, last.bat.balls)}` : ''}${last.bat && last.bowl ? ', ' : ''}${last.bowl ? `${last.bowl.wickets} wickets at ${econ(last.bowl.runs, last.bowl.balls)}` : ''}` : ''}
      ${bat && bat.balls < 100 ? ' · fewer than 100 balls faced' : ''}
    </div>
  </div>`;
}

function PhaseTable({ p }) {
  const r = p.records || {};
  const phases = ['powerplay', 'middle', 'death'];
  return html`<table class="small"><tr><th>Phase</th><th class="n">Bat SR</th><th class="n">Balls</th><th class="n">Econ</th><th class="n">Overs</th></tr>
    ${phases.map(ph => { const b = r.bat_phase?.[ph], w = r.bowl_phase?.[ph]; return html`<tr><td>${ph}</td>
      <td class="n">${b ? sr(b.runs, b.balls) : '–'}</td><td class="n">${b ? b.balls : '–'}</td>
      <td class="n">${w ? econ(w.runs, w.balls) : '–'}</td><td class="n">${w ? (w.balls / 6).toFixed(0) : '–'}</td></tr>`; })}</table>`;
}

// ---------------------------------------------------------------- auction

// sounds: short tones from the browser, off unless switched on
let audio = null;
function tone(freq, ms = 90, gain = 0.05) {
  if (store.get('cpa_sound', 'off') !== 'on') return;
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; g.gain.value = gain; o.connect(g); g.connect(audio.destination);
    o.start(); o.stop(audio.currentTime + ms / 1000);
  } catch (e) {}
}

function activityText(e, state) {
  const F = id => fby(state, id)?.name || id;
  switch (e.kind) {
    case 'join': return `${e.who || e.name} joined`;
    case 'franchise': return `${e.who} is ${e.identity?.name}`;
    case 'add_ai': return `${e.name} joined as an AI manager`;
    case 'auction_start': return 'The auction has started';
    case 'room_closed': return 'The host closed the room';
    case 'takeover': return `${e.who} took over ${e.name}`;
    case 'lot': return `${nm(e.player)} is up, base ${money(e.base)}`;
    case 'bid': return `${F(e.franchise)} bid ${money(e.amount)} for ${nm(e.player)}`;
    case 'sold': return `${nm(e.player)} sold to ${F(e.franchise)} for ${money(e.price)}${e.rtm ? ' with a right-to-match card' : ''}${e.fee < e.price ? `; the player is paid ${money(e.fee)}, the rest goes to the welfare fund` : ''}`;
    case 'unsold': return `${nm(e.player)} unsold`;
    case 'skip': return `${nm(e.player)} skipped`;
    case 'skip_set': return `Skipped the rest of ${e.set} (${e.players} players)`;
    case 'skip_vote': return `${e.who} asked to skip the rest of ${e.set}`;
    case 'skip_vote_failed': return e.reason === 'no' ? `${e.who} voted to keep ${e.set}` : e.reason === 'time' ? `The vote to skip ${e.set} ran out of time` : `The vote to skip ${e.set} was cancelled`;
    case 'pause': return 'Paused';
    case 'resume': return 'Resumed';
    case 'rtm_offer': return `${F(e.holder)} can match ${money(e.price)} for ${nm(e.player)} with a right-to-match card`;
    case 'rtm_use': return `${F(e.holder)} used a right-to-match card on ${nm(e.player)}`;
    case 'rtm_raise': return `${F(e.buyer)} made a final raise to ${money(e.price)}`;
    case 'rtm_decline': return `${F(e.holder)} let ${nm(e.player)} go${e.timeout ? ' (time ran out)' : ''}`;
    case 'main_round_done': return 'Main round over';
    case 'accelerated_start': return `Accelerated round: ${e.players} players`;
    case 'fill': return `${nm(e.player)} to ${F(e.franchise)} at base ${money(e.price)}`;
    case 'auction_end': return 'The auction is over';
    case 'fixtures': return `Fixtures out: ${e.count} matches`;
    case 'lineup_window': return `Lineups open for match ${e.match}: ${e.seconds} s`;
    case 'window_change': return `The host ${e.seconds > 0 ? 'added' : 'took off'} ${Math.abs(e.seconds)} s`;
    case 'window_close': return 'The host closed the lineup window';
    case 'match_start': return `Lineups locked for match ${e.match}`;
    case 'result': return `${e.summary}: ${e.winner === 'Tie' ? 'no result' : `${F(e.winner)} won ${e.margin}`}`;
    case 'season_end': return `${F(e.champion)} are champions`;
    case 'host': return `New host`;
    case 'kick': return 'Someone was removed';
    case 'chat': return null;
    default: return e.kind;
  }
}

function Activity({ state }) {
  const [text, setText] = useState('');
  const items = [...(state.activity || [])].reverse();
  const say = () => { if (text.trim()) { send('chat', { text }); setText(''); } };
  return html`<div class="stack">
    ${!state.you.spectator || true ? html`<div class="row"><input placeholder="Say something" maxlength="200" value=${text} onInput=${e => setText(e.target.value)} onKeyDown=${e => e.key === 'Enter' && say()} /><button class="btn small" onClick=${say}>Send</button></div>` : null}
    <div class="list small" style="max-height:420px">
      ${items.map(e => e.kind === 'chat'
        ? html`<div style="padding:3px 0"><span class="mut">${e.who}:</span> ${e.text}</div>`
        : html`<div style="padding:3px 0" class=${e.kind === 'sold' ? '' : 'mut'}>${activityText(e, state)}</div>`)}
    </div></div>`;
}

function RtmPanel({ state, me }) {
  const r = state.auction.rtm;
  const [raise, setRaise] = useState(null);
  if (!r) return null;
  const left = r.ends_in != null ? Math.max(0, r.ends_in - (Date.now() - state.receivedAt) / 1000) : null;
  const holder = fby(state, r.holder), buyer = fby(state, r.buyer);
  const steps = [];
  let x = r.price;
  for (let i = 0; i < 60; i++) { x = x < 100 ? x + 5 : x < 200 ? x + 10 : x < 500 ? x + 20 : x + 25; if (me && x > (me.purse || 0)) break; steps.push(x); }
  const act = (action, amount) => send('rtm', { action, amount });
  return html`<div class="card" style="border-color:var(--yel)">
    <div class="row between"><h3 style="margin:0">Right to match</h3><span class="mono">${left != null ? `${Math.ceil(left)}s` : 'paused'}</span></div>
    ${r.stage === 'offer' && html`<p>${buyer?.name} won ${nm(r.player)} for ${money(r.price)}. It was the player's last IPL team, ${holder?.name}, who can match.</p>
      ${me?.id === r.holder && html`<div class="row"><button class="btn primary" onClick=${() => act('use')}>Use a card (${holder.rtm_left} left)</button><button class="btn" onClick=${() => act('decline')}>Let the player go</button></div>`}`}
    ${r.stage === 'raise' && html`<p>${holder?.name} matched ${money(r.price)}. ${buyer?.name} get one final raise.</p>
      ${me?.id === r.buyer && html`<div class="row"><select style="max-width:180px" onChange=${e => setRaise(+e.target.value)}><option value="">Pick a raise</option>${steps.map(v => html`<option value=${v}>${money(v)}</option>`)}</select>
        <button class="btn primary" disabled=${!raise} onClick=${() => act('raise', raise)}>Raise</button><button class="btn" onClick=${() => act('pass')}>Pass</button></div>`}`}
    ${r.stage === 'match' && html`<p>${buyer?.name} raised to ${money(r.price)}. ${holder?.name} can match it or let the player go.</p>
      ${me?.id === r.holder && html`<div class="row"><button class="btn primary" onClick=${() => act('match')}>Match ${money(r.price)}</button><button class="btn" onClick=${() => act('decline')}>Let the player go</button></div>`}`}
  </div>`;
}

function Auction({ state, pool }) {
  useTick(200);
  const a = state.auction, s = state.room.settings;
  const lot = a.lot;
  const me = fby(state, state.you.franchise);
  const host = state.you.host;
  const p = lot ? pool.byName[lot.name] : null;
  const elapsed = (Date.now() - state.receivedAt) / 1000;
  const left = lot && lot.ends_in != null ? Math.max(0, lot.ends_in - elapsed) : lot?.remaining;
  const full = lot && lot.bids ? s.timer_bid : a.round === 'accelerated' ? s.timer_fast : s.timer;
  const leader = lot && fby(state, lot.leader);
  const [tab, setTab] = useState('Activity');
  const [showSets, setShowSets] = useState(false);
  const watch = new Set(state.you.watchlist || []);
  const toggleWatch = name => { const w = new Set(watch); w.has(name) ? w.delete(name) : w.add(name); send('watch', { players: [...w] }); };
  let reason = '';
  if (!me) reason = 'Watching';
  else if (!lot) reason = 'Next player coming up';
  else if (a.rtm) reason = 'Right to match';
  else if (a.status !== 'running') reason = 'Paused';
  else if (lot.leader === me.id) reason = 'Your bid leads';
  else if (me.size >= s.squad_max) reason = 'Squad full';
  else if (p?.overseas && me.overseas >= s.overseas_max) reason = 'No overseas places';
  else if (lot.next_bid > me.max_bid) reason = 'Not enough purse';
  const bid = () => send('bid', { amount: lot.next_bid, lot: lot.number, client_id: `${state.you.id}-${lot.number}-${lot.next_bid}` });
  useEffect(() => {
    const onKey = e => { if (e.code === 'Space' && !reason && !['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) { e.preventDefault(); bid(); } };
    window.addEventListener('keydown', onKey); return () => window.removeEventListener('keydown', onKey);
  });
  const lastKind = (state.activity || []).length ? state.activity[state.activity.length - 1] : null;
  useEffect(() => { if (!lastKind) return; if (lastKind.kind === 'bid') tone(660); if (lastKind.kind === 'sold') { tone(523, 120); setTimeout(() => tone(784, 160), 130); } if (lastKind.kind === 'unsold') tone(220, 160); }, [lastKind && lastKind.seq]);
  const lastSale = [...(state.activity || [])].reverse().find(e => e.kind === 'sold' || e.kind === 'unsold');
  const statusText = { running: 'Live', paused: 'Paused', main_done: 'Main round over', done: 'Bidding over', closed: 'Closed', idle: 'Not started' }[a.status];
  const step = lot && lot.bid ? lot.next_bid - lot.bid : null;
  const vote = a.skip_vote;
  const lastResult = [...(state.activity || [])].reverse().find(e => e.kind === 'sold' || e.kind === 'unsold');
  return html`
    ${vote && html`<div class="card solid row between" style="margin-bottom:12px">
      <div><h3 style="margin:0">Skip the rest of <em>${vote.set}</em>?</h3>
        <p class="cap" style="margin:4px 0 0">${vote.left} player${vote.left === 1 ? '' : 's'} left in this set; skipped players return in the accelerated round. Everyone running a side must agree: ${vote.yes} of ${vote.voters} so far · ${Math.ceil(vote.ends_in)}s left.</p></div>
      <div class="row">
        ${vote.can_vote && !vote.voted && html`<button class="btn small primary" onClick=${() => send('vote_skip', { yes: true })}>Yes, skip</button><button class="btn small" onClick=${() => send('vote_skip', { yes: false })}>No</button>`}
        ${vote.voted && html`<span class="tag good">You agreed</span>`}
        ${host && html`<button class="btn small" onClick=${() => send('cancel_skip_vote')}>Cancel vote</button>`}
      </div></div>`}
    <div class="row between" style="margin-bottom:12px">
      <div class="row"><h1 style="margin:0">Live <em>auction</em></h1><span class=${`tag ${a.status === 'running' ? 'red' : ''}`}>${statusText}</span>
        <span class="tag">${s.auction_type === 'mini' ? 'Mini auction rules' : 'Mega auction rules'}</span>
        <button class="btn small" onClick=${() => setShowSets(true)}>All sets</button>
        <span class="cap">${a.round === 'accelerated' ? 'Accelerated round · ' : lot ? `${lot.set} · ` : ''}${a.queue_left} left · ${Object.keys(a.sold).length} sold · ${a.unsold.length} unsold</span>
        ${lastResult && html`<span class="cap">Last: ${nm(lastResult.player)} ${lastResult.kind === 'sold' ? `to ${fby(state, lastResult.franchise)?.short || ''} for ${money(lastResult.price)}` : 'unsold'}</span>`}</div>
      ${host && state.room.phase === 'auction' && !state.room.closed && html`<div class="row">
        ${a.status === 'running' && html`<button class="btn small" onClick=${() => send('pause')}>Pause</button>`}
        ${a.status === 'paused' && html`<button class="btn small" onClick=${() => send('resume')}>Resume</button>`}
        ${lot && !lot.leader && html`<button class="btn small" onClick=${() => send('skip')}>Skip player</button>`}
        ${a.current_set && !a.skip_vote && (a.status === 'running' || a.status === 'paused') && html`<button class="btn small" onClick=${() => send('skip_set')}>Skip the rest of ${a.current_set}</button>`}
        ${(a.status === 'main_done' || a.status === 'done') && html`<button class="btn small" onClick=${() => send('accelerated')}>Accelerated round</button>
          <button class="btn small" onClick=${() => send('fill_squads')}>Fill short squads at base price</button>`}
        ${a.status !== 'running' && html`<button class="btn small primary" onClick=${() => send('end_auction')}>End auction</button>`}
      </div>`}
    </div>
    <div class="grid g-auction">
      <div class="stack">
        <div class="card stage" style="padding:0">
          ${lot && html`<div class=${`timer ${left < 4 ? 'low' : ''}`}><i style=${`width:${a.rtm ? 100 : Math.min(100, 100 * (left || 0) / full)}%`}></i></div>`}
          <div style="padding:18px">
          ${p ? html`
            <div class="row between lotin" key=${lot.number} style="align-items:flex-start">
              <div class="row" style="align-items:flex-start;gap:14px;min-width:0">
                <div style="min-width:0">
                  <div class="row small"><span class="tag">${ROLE[p.role]}</span><span class=${`tag ${p.overseas ? 'blue' : ''}`}>${p.country || 'country not recorded'}</span>
                    ${s.helpers && me && html`<button class=${`star ${watch.has(p.name) ? 'on' : ''}`} onClick=${() => toggleWatch(p.name)} title="Watchlist">★</button>`}</div>
                  <h2 class="lot-name" style="margin-top:6px">${nm(p.name)}</h2>
                  <div class="cap">${lot.set} · lot ${lot.number} · base ${money(lot.base)}</div>
                </div>
              </div>
              <div class="row" style="align-items:stretch;gap:10px">
                <div style="text-align:right"><div class="cap">${lot.bid ? 'Bid' : 'Base'}</div><div class="bigbid pulse" key=${`${lot.number}-${lot.bids}`} style="font-size:34px">${money(lot.bid || lot.base)}</div>
                  ${leader ? html`<span class="row" style="justify-content:flex-end;margin-top:4px"><${Emblem} f=${leader} /><span class="small">${leader.short}</span></span>` : html`<span class="cap">no bids</span>`}</div>
                <div class=${`secs ${!a.rtm && left != null && left < 4 ? 'low' : ''}`}><div class="mono">${a.rtm ? '–' : left != null ? Math.ceil(left) : '–'}</div><div class="cap">sec</div></div>
              </div>
            </div>
            ${me && html`<div class="row" style="margin-top:14px;flex-wrap:nowrap">
              <span class="cap" style="white-space:nowrap">Purse <span class="mono">${money(me.purse)}</span></span>
              <button class=${`btn primary bid ${lot.leader === me.id ? 'lead' : ''}`} disabled=${!!reason} onClick=${bid}>${lot.leader === me.id ? `Your bid leads · ${money(lot.bid)}` : reason || (lot.bid ? `Bid ${money(lot.next_bid)} (+${money(step)})` : `Bid ${money(lot.next_bid)}`)}</button>
            </div>`}
            ${a.upcoming?.length > 0 && html`<div class="upnext"><span class="cap">Up next</span>${a.upcoming.slice(0, 5).map(n => html`<span class="upchip">${nm(n)} <span class="cap">${ROLE[pool.byName[n]?.role]} · ${money(pool.byName[n]?.base)}</span></span>`)}</div>`}
          ` : a.status === 'main_done' ? html`<${Nominations} state=${state} pool=${pool} />`
            : html`<div>${lastSale ? html`<div class=${lastSale.kind === 'sold' ? 'sold-banner' : 'unsold-banner'}>${activityText(lastSale, state)}</div>` : ''}
                <div class="empty">${a.status === 'closed' ? 'The auction is over.' : a.status === 'paused' ? 'Paused.' : 'Next player coming up…'}</div></div>`}
          </div>
        </div>
        ${a.rtm && html`<${RtmPanel} state=${state} me=${me} />`}
        ${p && html`<div class="card"><${PlayerFacts} p=${p} /><div style="margin-top:12px"><${PhaseTable} p=${p} /></div></div>`}
        <div class="card">
          <div class="tabs" style="margin-bottom:12px">${['Activity', 'Teams', 'Settings'].map(t => html`<button class=${`tab ${t === tab ? 'on' : ''}`} onClick=${() => setTab(t)}>${t}</button>`)}</div>
          ${tab === 'Activity' && html`<${Activity} state=${state} />`}
          ${tab === 'Squad' && (me ? html`<table class="small"><tr><th>Player</th><th>Role</th><th class="n">Price</th></tr>${me.players.map(x => html`<tr><td>${nm(x.name)}${x.retained ? html` <span class="tag">kept</span>` : null}</td><td>${ROLE[pool.byName[x.name]?.role]}</td><td class="n">${money(x.price)}</td></tr>`)}</table>${me.players.length === 0 && html`<p class="mut">No players yet.</p>`}` : html`<p class="mut">Watching.</p>`)}
          ${tab === 'Teams' && html`<div class="strip">${state.franchises.map(f => html`<div class=${`fcard ${lot && lot.leader === f.id ? 'lead' : ''}`}>
            <${Emblem} f=${f} /><div class="meta"><div class="name">${f.name}${f.id === state.you.franchise ? ' (you)' : ''}</div>
            <div class="cap mono">${money(f.purse)} · ${f.size}/${s.squad_max} · ${f.overseas} os${f.rtm_left ? ` · ${f.rtm_left} rtm` : ''}</div></div></div>`)}</div>`}
          ${tab === 'Settings' && host && html`<div class="fields" style="margin-bottom:12px">
            ${[['timer', 'Seconds per player', [5, 8, 10, 15, 20, 25, 30]], ['timer_bid', 'Seconds after a bid', [3, 5, 8, 10, 15, 20]], ['timer_fast', 'Seconds, accelerated round', [3, 5, 8, 10, 15]]].map(([k, label, opts]) => html`<div class="field"><label>${label}</label>
              <select value=${s[k]} onChange=${e => send('settings', { changes: { [k]: +e.target.value } })}>${[...new Set([...opts, s[k]])].sort((x, y) => x - y).map(v => html`<option value=${v}>${v}</option>`)}</select></div>`)}
            <div class="field"><label>AI managers</label><select value=${s.ai_level} onChange=${e => send('settings', { changes: { ai_level: e.target.value } })}>
              ${[['casual', 'Casual'], ['standard', 'Standard'], ['sharp', 'Sharp']].map(([v, t]) => html`<option value=${v}>${t}</option>`)}</select></div>
          </div><p class="cap" style="margin:-4px 0 12px">Timers apply from the next player or bid. More rules in the Rules tab.</p>`}
          ${tab === 'Settings' && html`<label class="check"><input type="checkbox" checked=${store.get('cpa_sound', 'off') === 'on'} onChange=${e => { store.set('cpa_sound', e.target.checked ? 'on' : 'off'); tone(660); }} /> Sounds for bids and sales</label>
            <p class="cap" style="margin-top:8px">${s.timer} s per player, ${s.timer_bid} s after each bid. Steps: 5 L to ₹1 cr, 10 L to ₹2 cr, 20 L to ₹5 cr, 25 L above. ${s.auction_type === 'mega' ? `Right to match: the player's last IPL team may match the winning bid; the winner then gets one final raise.` : `Overseas players are paid at most ₹18 cr; the purse pays the full bid.`}</p>`}
        </div>
      </div>
      <div class="stack">
        ${me && s.helpers && html`<${Helpers} state=${state} pool=${pool} me=${me} />`}
        <div class="card"><h3>Franchises</h3><div class="stack">${state.franchises.map(f => html`<div class=${`fcard ${lot && lot.leader === f.id ? 'lead' : ''}`}>
          <${Emblem} f=${f} /><div class="meta grow"><div class="name">${f.name}${f.id === state.you.franchise ? ' (you)' : ''}</div>
          <div class="cap mono">${money(f.purse)} · ${f.size}/${s.squad_max} · ${f.overseas} os${f.rtm_left ? ` · ${f.rtm_left} rtm` : ''}</div></div></div>`)}</div></div>
        <div class="card"><h3>Unsold</h3><div class="list small">${a.unsold.length ? a.unsold.map(nm).join(', ') : html`<span class="mut">None.</span>`}</div></div>
      </div>
    </div>
    ${me && s.helpers && html`<${PoolBrowser} state=${state} pool=${pool} watch=${watch} toggleWatch=${toggleWatch} />`}
    ${showSets && html`<${SetsModal} code=${state.room.code} state=${state} onClose=${() => setShowSets(false)} />`}`;
}

function Nominations({ state, pool }) {
  const a = state.auction;
  const mine = state.you.franchise && a.nominations[state.you.franchise] || [];
  const [picks, setPicks] = useState(mine);
  const [q, setQ] = useState('');
  const options = [...a.unsold, ...a.reserve].filter(n => !q || `${n} ${nm(n)}`.toLowerCase().includes(q.toLowerCase())).slice(0, 60);
  const n = state.room.settings.nominations;
  if (!state.you.franchise) return html`<div class="empty">The main round is over. Franchises are picking players for the accelerated round.</div>`;
  return html`<div class="stack"><h2>Accelerated round</h2>
    <p class="mut">Unsold players come back on a short timer. Add up to ${n} more from the rest of the pool.</p>
    <input placeholder="Search players" value=${q} onInput=${e => setQ(e.target.value)} />
    <div class="list small">${options.map(name => html`<label class="check"><input type="checkbox" checked=${picks.includes(name)}
      onChange=${e => setPicks(e.target.checked ? [...picks, name].slice(0, n) : picks.filter(x => x !== name))} /> ${nm(name)} <span class="cap">${ROLE[pool.byName[name]?.role]} · ${money(pool.byName[name]?.base)}</span></label>`)}</div>
    <button class="btn blue" onClick=${() => send('nominate', { players: picks })}>Save picks (${picks.length})</button></div>`;
}

function Helpers({ state, pool, me }) {
  const s = state.room.settings;
  const sold = state.auction.sold;
  const mine = {}, left = {};
  me.players.forEach(x => { const r = pool.byName[x.name]?.role || 'batter'; (mine[r] = mine[r] || []).push(x); });
  pool.players.forEach(p => { if (!sold[p.name]) left[p.role] = (left[p.role] || 0) + 1; });
  const need = Math.max(0, s.squad_min - me.size);
  return html`<div class="card squadcard"><div class="row between"><h3 style="margin:0">Your squad</h3><span class="cap mono">${me.size}/${s.squad_max}</span></div>
    <div class="stats tight">
      <div class="stat"><span class="v">${money(me.purse)}</span><span class="k">purse left</span></div>
      <div class="stat"><span class="v">${money(me.max_bid)}</span><span class="k">most you can bid</span></div>
      <div class="stat"><span class="v">${need}</span><span class="k">to reach ${s.squad_min}</span></div>
      <div class="stat"><span class="v">${s.overseas_max - me.overseas}</span><span class="k">overseas places</span></div>
    </div>
    <div class="squadroles">${Object.keys(ROLE).map(r => html`<div class="squadrole">
      <div class="row between"><span class="small">${ROLE[r]}${r === 'all-rounder' ? 's' : r === 'pace' || r === 'spin' ? '' : 's'}</span><span class="cap mono">${(mine[r] || []).length}</span></div>
      ${(mine[r] || []).map(x => html`<div class="row between squadrow"><span>${nm(x.name)}${pool.byName[x.name]?.overseas ? html` <span class="tag blue">os</span>` : ''}${x.retained ? html` <span class="tag">kept</span>` : ''}</span><span class="cap mono">${money(x.price)}</span></div>`)}
    </div>`)}</div>
    <table class="small" style="margin-top:12px"><tr><th>Left in pool</th>${Object.keys(ROLE).map(r => html`<th class="n">${ROLE[r].slice(0, 4)}</th>`)}</tr>
      <tr><td class="cap">players</td>${Object.keys(ROLE).map(r => html`<td class="n">${left[r] || 0}</td>`)}</tr></table>
  </div>`;
}

// Every set and its players, with what happened to each.
function SetsModal({ code, state, onClose }) {
  const [sets, setSets] = useState(null);
  const [open, setOpen] = useState(null);
  const load = () => fetch(`${BASE}/api/rooms/${code}/sets`).then(r => r.json()).then(d => { setSets(d.sets); setOpen(o => o || state.auction.current_set || d.sets[0]?.name); });
  useEffect(() => { load(); const id = setInterval(load, 4000); return () => clearInterval(id); }, []);
  return html`<div class="modal" onClick=${e => e.target.classList.contains('modal') && onClose()}><div class="card stack">
    <div class="row between"><h2 style="margin:0">All <em>sets</em></h2><button class="btn small" onClick=${onClose}>Close</button></div>
    ${!sets ? html`<p class="mut">Loading…</p>` : html`<div class="setlist">${sets.map(st => {
      const done = st.players.filter(x => x.status === 'sold' || x.status === 'unsold').length;
      return html`<div class=${`setblock ${open === st.name ? 'open' : ''} ${state.auction.current_set === st.name ? 'live' : ''}`}>
        <button class="sethead" onClick=${() => setOpen(open === st.name ? null : st.name)}>
          <span>${st.name}${state.auction.current_set === st.name ? html` <span class="tag red">now</span>` : ''}</span><span class="cap mono">${done}/${st.players.length}</span></button>
        ${open === st.name && html`<table class="small">${st.players.map(x => html`<tr class=${x.status === 'up' ? 'me' : ''}>
          <td>${nm(x.name)}${x.overseas ? html` <span class="tag blue">os</span>` : ''}</td><td class="cap">${ROLE[x.role]}</td><td class="n cap">${money(x.base)}</td>
          <td class="n">${x.status === 'sold' ? html`${fby(state, x.franchise)?.short} <span class="mono">${money(x.price)}</span>` : html`<span class="cap">${x.status}</span>`}</td></tr>`)}</table>`}
      </div>`; })}</div>`}
  </div></div>`;
}

function PoolBrowser({ state, pool, watch, toggleWatch }) {
  const [q, setQ] = useState('');
  const [role, setRole] = useState('');
  const [only, setOnly] = useState(false);
  const [pair, setPair] = useState([]);
  const sold = state.auction.sold;
  const rows = pool.players.filter(p => (!q || `${p.name} ${p.full_name || ''}`.toLowerCase().includes(q.toLowerCase())) && (!role || p.role === role) && (!only || watch.has(p.name))).slice(0, 80);
  const pick = name => setPair(pr => pr.includes(name) ? pr.filter(x => x !== name) : [...pr, name].slice(-2));
  return html`<div class="card" style="margin-top:16px">
    <h2>Player pool</h2>
    <div class="row" style="margin-bottom:10px">
      <input style="max-width:240px" placeholder="Search" value=${q} onInput=${e => setQ(e.target.value)} />
      <select style="max-width:180px" value=${role} onChange=${e => setRole(e.target.value)}><option value="">All roles</option>${Object.entries(ROLE).map(([k, v]) => html`<option value=${k}>${v}</option>`)}</select>
      <label class="check small"><input type="checkbox" checked=${only} onChange=${e => setOnly(e.target.checked)} /> Watchlist only</label>
      <span class="cap">Tick two players to compare</span>
    </div>
    ${pair.length === 2 && html`<div class="grid g2" style="margin-bottom:12px">${pair.map(n => html`<div class="card tight"><h3>${nm(n)}</h3><${PlayerFacts} p=${pool.byName[n]} /></div>`)}</div>`}
    <div class="tablewrap"><table>
      <tr><th></th><th></th><th>Player</th><th>Role</th><th>Country</th><th class="n">Base</th><th>Status</th></tr>
      ${rows.map(p => html`<tr>
        <td><input type="checkbox" checked=${pair.includes(p.name)} onChange=${() => pick(p.name)} /></td>
        <td><button class=${`star ${watch.has(p.name) ? 'on' : ''}`} onClick=${() => toggleWatch(p.name)}>★</button></td>
        <td>${nm(p.name)}</td><td>${ROLE[p.role]}</td><td>${p.country || '–'}${p.overseas ? ' · os' : ''}</td><td class="n">${money(p.base)}</td>
        <td class="small">${sold[p.name] ? `${fby(state, sold[p.name].franchise)?.short} ${money(sold[p.name].price)}` : state.auction.unsold.includes(p.name) ? 'unsold' : ''}</td></tr>`)}
    </table></div>
  </div>`;
}

// ---------------------------------------------------------------- squads and lineups

// The lineup editor follows the Lab: eleven numbered slots in batting order,
// bowlers as chips with a suggestion, then captain, Impact Player and toss.
// What a side submits is kept and carried into its next match.
function LineupEditor({ state, pool, me, matchId, base }) {
  const s = state.room.settings;
  const squad = me.players.map(x => x.name);
  const start = base || state.lineup?.default || { xi: [], bowlers: [], captain: null, impact: null, toss: 'field' };
  const pad = arr => [...arr, ...Array(11).fill('')].slice(0, 11);
  const [slots, setSlots] = useState(pad((start.xi || []).filter(n => squad.includes(n))));
  const [bowlers, setBowlers] = useState((start.bowlers || []).filter(n => squad.includes(n)));
  const [captain, setCaptain] = useState(start.captain || '');
  const [sub, setSub] = useState(start.impact?.in || '');
  const [out, setOut] = useState(start.impact?.out || '');
  const [toss, setToss] = useState(start.toss || 'field');
  const xi = slots.filter(Boolean);
  const P = n => pool.byName[n] || {};
  const os = xi.filter(n => P(n).overseas).length;
  const setSlot = (k, v) => {
    const next = [...slots];
    const was = next.indexOf(v);
    if (v && was >= 0) next[was] = next[k];  // picking someone already in: swap
    next[k] = v;
    setSlots(next);
    const inXi = new Set(next.filter(Boolean));
    setBowlers(b => b.filter(x => inXi.has(x)));
    if (captain && !inXi.has(captain)) setCaptain('');
  };
  const move = (k, d) => { const j = k + d; if (j < 0 || j > 10) return; const next = [...slots]; [next[k], next[j]] = [next[j], next[k]]; setSlots(next); };
  const addToFirst = n => { const k = slots.indexOf(''); if (k >= 0 && !slots.includes(n)) setSlot(k, n); };
  const bowlBalls = n => ((P(n).records || {}).bowl || {}).balls || 0;
  const suggest = () => setBowlers([...xi].filter(n => ['pace', 'spin', 'all-rounder'].includes(P(n).role) || bowlBalls(n) >= 120).sort((x, y) => bowlBalls(y) - bowlBalls(x)).slice(0, 6));
  const toggle = n => setBowlers(b => b.includes(n) ? b.filter(x => x !== n) : [...b, n]);
  const pace = bowlers.filter(n => P(n).role === 'pace' || ['right_pace', 'left_pace'].includes(P(n).bowling)).length;
  const spin = bowlers.length - pace;
  const lefties = xi.slice(0, 7).filter(n => P(n).hand === 'left').length;
  const problem = xi.length !== 11 ? 'Pick eleven players' : bowlers.length < 5 ? 'Pick at least five bowlers' : bowlers.length > 7 ? 'At most seven bowlers' : !captain ? 'Pick a captain' : os > s.overseas_xi ? `At most ${s.overseas_xi} overseas players` : '';
  const save = () => send('lineup', { match: matchId || null, lineup: { xi, bowlers, captain, toss, impact: sub && out ? { in: sub, out } : null } });
  const auto = () => send('lineup', { match: matchId || null, lineup: { auto: true } });
  const cap = captain && P(captain);
  return html`<div class="grid g2 lineupeditor">
    <div>
      <h3>Batting order <span class="cap">${xi.length}/11 · ${os}/${s.overseas_xi} overseas</span></h3>
      <div class="slots">${slots.map((n, k) => html`<div class="slotrow"><b class="mono">${k + 1}</b>
        <select value=${n} onChange=${e => setSlot(k, e.target.value)}>
          <option value="">Pick a player</option>
          ${squad.map(x => html`<option value=${x}>${nm(x)} · ${ROLE[P(x).role]}${P(x).overseas ? ' · os' : ''}</option>`)}
        </select>
        <button class="icon" title="Up" onClick=${() => move(k, -1)}>↑</button><button class="icon" title="Down" onClick=${() => move(k, 1)}>↓</button></div>`)}</div>
      <div class="cap" style="margin-top:8px">Squad: ${squad.filter(n => !xi.includes(n)).map((n, i) => html`${i ? ', ' : ''}<button class="link" onClick=${() => addToFirst(n)}>${nm(n)}</button>`)}</div>
    </div>
    <div class="stack">
      <div><label>Bowlers <button class="link" onClick=${suggest}>suggest</button></label>
        <div class="row">${xi.map(n => html`<button class=${`chip ${bowlers.includes(n) ? 'on' : ''}`} onClick=${() => toggle(n)}>${nm(n)}</button>`)}</div>
        <div class="cap" style="margin-top:6px">${bowlers.length} bowlers · ${pace} pace · ${spin} spin · ${lefties} left-handed in the top 7. Five to seven bowlers: extra names spread the overs thinly.</div></div>
      <div class="fields">
        <div class="field"><label>Captain</label><select value=${captain} onChange=${e => setCaptain(e.target.value)}><option value="">Pick</option>${xi.map(n => html`<option value=${n}>${nm(n)}</option>`)}</select></div>
        <div class="field"><label>If you win the toss</label><select value=${toss} onChange=${e => setToss(e.target.value)}><option value="field">Bowl first</option><option value="bat">Bat first</option></select></div>
        ${s.impact_player && html`<div class="field"><label>Impact Player in</label><select value=${sub} onChange=${e => setSub(e.target.value)}><option value="">None</option>${squad.filter(n => !xi.includes(n)).map(n => html`<option value=${n}>${nm(n)}</option>`)}</select></div>
          <div class="field"><label>Replaces</label><select value=${out} onChange=${e => setOut(e.target.value)}><option value="">None</option>${xi.map(n => html`<option value=${n}>${nm(n)}</option>`)}</select></div>`}
      </div>
      <p class="cap" style="margin:0">${cap ? (cap.captained ? `Captaincy: the captain decides who bowls when. ${nm(captain)} captained ${cap.captained} IPL matches, so bowling changes follow those habits.` : `Captaincy: the captain decides who bowls when. ${nm(captain)} has no IPL captaincy record, so bowling changes follow the league's usual habits.`) : 'Captaincy: the captain decides who bowls when, from their own IPL record where there is one.'} The Impact Player bowls if you bat first and bats if you chase.</p>
      <div class="row"><button class="btn primary" disabled=${!!problem} onClick=${save}>${problem || (matchId ? 'Submit for this match' : 'Save as default')}</button><button class="btn" onClick=${auto}>Automatic pick</button></div>
      <p class="cap" style="margin:0">Your last lineup is kept for the next match, so you only change what you want.</p>
    </div>
  </div>`;
}

function Squads({ state, pool }) {
  const me = fby(state, state.you.franchise);
  const [view, setView] = useState(state.you.franchise || (state.franchises[0] || {}).id);
  const f = fby(state, view);
  const s = state.room.settings;
  return html`
    <div class="row between" style="margin-bottom:12px"><h1 style="margin:0">Squads</h1>
      <div class="tabs">${state.franchises.map(x => html`<button class=${`tab ${x.id === view ? 'on' : ''}`} onClick=${() => setView(x.id)}>${x.short}</button>`)}</div></div>
    ${f && html`<div class="card">
      <div class="row"><${Emblem} f=${f} lg /><div><h2 style="margin:0">${f.name}</h2><div class="cap">${f.home} · ${money(f.purse)} left · ${f.size} players · ${f.overseas} overseas</div></div></div>
      <div class="tablewrap" style="margin-top:12px"><table>
        <tr><th>Player</th><th>Role</th><th>Country</th><th class="n">Price</th></tr>
        ${f.players.map(x => { const p = pool.byName[x.name] || {}; return html`<tr><td>${nm(x.name)}</td><td>${ROLE[p.role]}</td><td>${p.country || '–'}</td><td class="n">${money(x.price)}</td></tr>`; })}
      </table></div>
    </div>`}
    ${me && state.room.phase === 'season' && html`<div class="card" style="margin-top:16px">
      <h2>Default lineup</h2>
      <p class="mut">${DEFAULT_RULE} Nobody else sees it.</p>
      <${LineupEditor} state=${state} pool=${pool} me=${me} key=${JSON.stringify(state.lineup?.default)} />
    </div>`}`;
}

// ---------------------------------------------------------------- season

function Season({ state, pool, openMatch }) {
  useTick(500);
  const s = state.season, host = state.you.host;
  const me = fby(state, state.you.franchise);
  const champion = s.champion && fby(state, s.champion);
  const win = s.window;
  const windowMatch = win && s.fixtures.find(m => m.id === win.match);
  const mine = windowMatch && me && (windowMatch.home === me.id || windowMatch.away === me.id);
  const left = win ? Math.max(0, win.ends_in - (Date.now() - state.receivedAt) / 1000) : 0;
  const next = s.fixtures.find(m => m.status === 'scheduled');
  return html`
    <div class="row between" style="margin-bottom:12px">
      <div class="row"><h1 style="margin:0">Season</h1>${s.running && html`<span class="tag red">Playing</span>`}</div>
      ${host && state.room.phase === 'season' && html`<div class="row">
        ${!s.generated && html`<button class="btn primary" onClick=${() => send('fixtures')}>Make the fixtures</button>`}
        ${s.generated && !s.running && next && html`<button class="btn primary" onClick=${() => send('play_all')}>${s.fixtures.some(m => m.status === 'done') ? 'Resume the season' : 'Start the season'}</button>`}
        ${s.await_next && html`<button class="btn primary" onClick=${() => send('next_match')}>Next match</button>`}
        ${s.running && html`<button class="btn" onClick=${() => send('stop')}>Pause the season</button>`}
        ${s.live && !s.managed && html`<button class="btn small" onClick=${() => send('skip_live')}>Show the result</button>`}
      </div>`}
    </div>
    ${champion && html`<${Champion} state=${state} f=${champion} />`}
    ${s.await_next && !host && html`<div class="card solid" style="margin-bottom:16px"><p style="margin:0">Waiting for the host to start the next match. Lineups open when they do.</p></div>`}
    ${s.await_next && host && html`<div class="card solid row between" style="margin-bottom:16px"><p style="margin:0">Match over. The next lineup window opens when you click Next match, so nobody misses the end of this one.</p><button class="btn primary" onClick=${() => send('next_match')}>Next match</button></div>`}
    ${win && windowMatch && html`<div class="card" style="margin-bottom:16px">
      <div class="row between">
        <div><div class="cap">${STAGE[windowMatch.stage]} · ${windowMatch.venue}</div>
          <div class="vs" style="margin:8px 0"><span class="side"><${Emblem} f=${fby(state, windowMatch.home)} size=${48} /><span>${fname(state, windowMatch.home)}</span></span><span class="v">v</span>
            <span class="side right"><${Emblem} f=${fby(state, windowMatch.away)} size=${48} /><span>${fname(state, windowMatch.away)}</span></span></div>
          <p class="mut">Lineups are open. Each side's XI stays hidden until the match is simulated. When the window closes, nobody can change anything.</p>
          <p class="cap">${DEFAULT_RULE}</p></div>
        <div style="text-align:right"><div class="mono" style="font-size:32px">${Math.ceil(left)}s</div>
          <div class="cap">${win.sides.map(id => `${fby(state, id)?.short} ${win.submitted.includes(id) ? 'submitted' : 'waiting'}`).join(' · ')}</div>
          ${host && html`<div class="row" style="justify-content:flex-end;margin-top:6px"><button class="btn small" onClick=${() => send('window_extend', { seconds: 30 })}>+30 s</button><button class="btn small" onClick=${() => send('window_extend', { seconds: -15 })}>−15 s</button><button class="btn small" onClick=${() => send('window_close')}>Close now</button></div>`}</div>
      </div>
      ${mine && html`<div style="margin-top:12px"><${LineupEditor} state=${state} pool=${pool} me=${me} matchId=${win.match} base=${state.lineup?.matches?.[win.match] || state.lineup?.default} key=${win.match} /></div>`}
    </div>`}
    ${s.live && html`<${Live} state=${state} />`}
    ${s.managed && me && (s.managed.batting === me.id || s.managed.bowling === me.id) && html`<${Managed} state=${state} me=${me} />`}
    <div class="grid g2">
      <div class="card"><h2>Table</h2><div class="tablewrap"><table>
        <tr><th>#</th><th>Franchise</th><th class="n">P</th><th class="n">W</th><th class="n">L</th><th class="n">NR</th><th class="n">Pts</th><th class="n">NRR</th><th>Form</th></tr>
        ${s.table.map(r => html`<tr class=${r.team === state.you.franchise ? 'me' : ''}><td class="mono">${r.position}</td><td><span class="row" style="flex-wrap:nowrap"><${Emblem} f=${fby(state, r.team)} /><span>${fname(state, r.team)}</span></span></td>
          <td class="n">${r.played}</td><td class="n">${r.won}</td><td class="n">${r.lost}</td><td class="n">${r.no_result}</td><td class="n">${r.points}</td><td class="n">${r.nrr >= 0 ? '+' : ''}${r.nrr.toFixed(3)}</td><td class="mono small">${r.form.join(' ')}</td></tr>`)}
      </table></div>${!s.generated && html`<p class="mut">The table appears once the fixtures are out.</p>`}</div>
      <div class="card"><h2>Fixtures</h2><div class="list" style="max-height:520px">
        ${s.fixtures.map(m => html`<div class=${`row between small ${m.status === 'done' ? 'click' : ''}`} style="padding:6px 0;border-bottom:1px solid var(--line-soft);cursor:${m.status === 'done' ? 'pointer' : 'default'}" onClick=${() => m.status === 'done' && openMatch(m.id)}>
          <span class="row" style="flex-wrap:nowrap;gap:6px"><span class="cap">${m.stage === 'league' ? `R${m.round}` : STAGE[m.stage]}</span>
            <${Emblem} f=${fby(state, m.home)} size=${22} />${fby(state, m.home)?.short} <span class="cap">v</span> <${Emblem} f=${fby(state, m.away)} size=${22} />${fby(state, m.away)?.short} <span class="cap">${m.venue}</span></span>
          <span>${m.status === 'done' ? html`<span class="mono">${m.summary}</span> · ${fname(state, m.winner)} ${m.margin}` : m.status === 'lineups' ? html`<span class="tag yel">lineups open</span>` : m.status === 'live' ? html`<span class="tag red">live</span>` : html`<span class="cap">to play</span>`}</span>
        </div>`)}
        ${s.fixtures.length === 0 && html`<p class="mut">No fixtures yet.</p>`}
      </div></div>
    </div>`;
}

const BALL_LINE = b => b.wicket ? 'Out!' : b.extra_type === 'wides' ? 'Wide.' : b.extra_type === 'noballs' ? 'No ball.' : b.runs === 6 ? 'Six! Into the stands.' : b.runs === 4 ? 'Four, through the gap.' : b.runs === 0 ? 'Dot ball.' : `${b.runs} run${b.runs === 1 ? '' : 's'}.`;
function Live({ state }) {
  const live = state.season.live;
  const current = live.innings[live.innings.length - 1];
  const last = current?.recent?.[current.recent.length - 1];
  return html`<div class="card live" style="margin-bottom:16px">
    <div class="row between"><span class="tag red">Live</span>${last && html`<span class="small liveline" key=${`${current.overs}-${current.recent.length}`}>${BALL_LINE(last)}${last.batter ? ` ${nm(last.batter)}` : ''}</span>`}</div>
    ${live.innings.map((inn, i) => html`<div style="margin-top:10px">
      <div class="row between"><h3 style="margin:0">${fname(state, inn.team)}</h3>
        <span class="mono" style="font-size:${i === live.innings.length - 1 ? 30 : 20}px">${inn.runs}/${inn.wickets} <span class="cap">(${inn.overs})</span></span></div>
      ${inn.target && html`<div class="cap">Target ${inn.target}${inn.complete ? '' : ` · need ${Math.max(0, inn.target - inn.runs)}`}</div>`}
      <div class="bars" style="margin-top:6px">${inn.over_summary.map(o => html`<i class=${o.wickets ? 'w' : ''} style=${`height:${Math.min(100, o.runs * 4)}%`} title=${`Over ${o.over}: ${o.runs}`}></i>`)}</div>
      ${i === live.innings.length - 1 && html`<div class="balls" key=${inn.overs}>${inn.recent.slice(-6).map((b, k) => html`<span class=${`ball ${b.wicket ? 'w' : b.runs === 6 ? 's6' : b.runs === 4 ? 's4' : ''}`} style=${`animation-delay:${k * 0.15}s`}>${b.wicket ? 'W' : b.extra_type === 'wides' ? 'wd' : b.extra_type === 'noballs' ? 'nb' : b.runs}</span>`)}</div>`}
    </div>`)}
  </div>`;
}

function Managed({ state, me }) {
  const m = state.season.managed;
  const left = Math.max(0, m.deadline - (Date.now() / 1000 + serverOffset));
  const batting = m.batting === me.id;
  const [order, setOrder] = useState(m.order);
  useEffect(() => setOrder(m.order), [m.innings, m.over]);
  const move = (i, d) => { const j = i + d; if (i < m.fixed || j < m.fixed || j >= order.length) return; const o = [...order]; [o[i], o[j]] = [o[j], o[i]]; setOrder(o); };
  const options = m.pool.filter(b => b !== m.last && (m.used[b] || 0) < m.quota);
  return html`<div class="card" style="margin-bottom:16px">
    <div class="row between"><h2 style="margin:0">Over ${m.over} · innings ${m.innings}</h2><span class="mono">${Math.ceil(left)}s</span></div>
    ${batting ? html`<p class="mut">Move batters who are not in yet. The first ${m.fixed} are fixed.</p>
      <ul class="lineup">${order.map((n, i) => html`<li><span class="pos">${i + 1}</span><span class="nm">${nm(n)}</span>${i >= m.fixed && html`<button class="icon" onClick=${() => move(i, -1)}>↑</button><button class="icon" onClick=${() => move(i, 1)}>↓</button>`}</li>`)}</ul>
      <button class="btn" onClick=${() => send('managed_order', { order })}>Set the order</button>`
      : html`<p class="mut">Pick who bowls over ${m.over}${m.planned ? `: ${m.planned} is set` : ', or leave it to the captain'}.</p>
      <div class="row">${options.map(b => html`<button class=${`btn small ${m.planned === b ? 'blue' : ''}`} onClick=${() => send('managed_bowler', { bowler: b, over: m.over })}>${b} <span class="cap">${m.used[b] || 0}/${m.quota}</span></button>`)}</div>`}
    <div class="row" style="margin-top:10px"><button class="btn primary" onClick=${() => send('managed_ready')}>Continue</button></div>
  </div>`;
}

// ---------------------------------------------------------------- match detail

function Worm({ result, state }) {
  const inns = result.innings;
  const W = 640, H = 200, P = 26;
  const max = Math.max(...inns.map(i => i.runs), 50);
  const x = o => P + (W - 2 * P) * o / 20, y = r => H - P - (H - 2 * P) * r / max;
  const colours = ['#BD1B1F', '#5E80D6'];
  return html`<svg viewBox=${`0 0 ${W} ${H}`} width="100%">
    ${[0, 5, 10, 15, 20].map(o => html`<text x=${x(o)} y=${H - 8} text-anchor="middle">${o}</text>`)}
    ${inns.map((inn, k) => { const pts = [[0, 0], ...inn.over_summary.map(o => [o.over, +o.score.split('/')[0]])];
      if (inn.balls.length && inn.over_summary.length < 20) { const lb = inn.balls[inn.balls.length - 1]; pts.push([inn.over_summary.length + 0.5, lb.score]); }
      return html`<polyline fill="none" stroke=${colours[k]} stroke-width="2" points=${pts.map(([o, r]) => `${x(o)},${y(r)}`).join(' ')} />`; })}
    ${inns.map((inn, k) => html`<text x=${P + 4} y=${14 + 12 * k} style=${`fill:${colours[k]}`}>${fname(state, inn.team)}</text>`)}
  </svg>`;
}

function WinChart({ result, state }) {
  const c = result.win_curve || [];
  if (!c.length) return null;
  const W = 640, H = 160, P = 20;
  const x = i => P + (W - 2 * P) * i / (c.length - 1 || 1), y = v => H - P - (H - 2 * P) * v;
  return html`<svg viewBox=${`0 0 ${W} ${H}`} width="100%">
    <line x1=${P} x2=${W - P} y1=${y(0.5)} y2=${y(0.5)} stroke="rgba(218,210,200,0.14)" />
    <polyline fill="none" stroke="#F6BB02" stroke-width="2" points=${c.map((p, i) => `${x(i)},${y(p[2])}`).join(' ')} />
    <text x=${P} y=${12}>${fname(state, result.first)} win chance</text>
  </svg>`;
}

function Card({ inn, state }) {
  return html`<div style="margin-top:14px">
    <div class="row between"><h3 style="margin:0">${fname(state, inn.team)}</h3><span class="mono">${inn.runs}/${inn.wickets} (${inn.overs})</span></div>
    <div class="tablewrap"><table class="small"><tr><th>Batter</th><th></th><th class="n">R</th><th class="n">B</th><th class="n">4s</th><th class="n">6s</th><th class="n">SR</th></tr>
      ${inn.batting.map(b => html`<tr><td>${nm(b.Batter)}</td><td class="cap">${b.Dismissal}</td><td class="n">${b.R}</td><td class="n">${b.B}</td><td class="n">${b['4s']}</td><td class="n">${b['6s']}</td><td class="n">${b.SR}</td></tr>`)}</table></div>
    <div class="tablewrap"><table class="small"><tr><th>Bowler</th><th class="n">O</th><th class="n">R</th><th class="n">W</th><th class="n">Econ</th></tr>
      ${inn.bowling.map(b => html`<tr><td>${nm(b.Bowler)}</td><td class="n">${b.O}</td><td class="n">${b.R}</td><td class="n">${b.W}</td><td class="n">${b.Econ}</td></tr>`)}</table></div>
    <div class="bars" style="margin-top:8px">${inn.over_summary.map(o => html`<i class=${o.wickets ? 'w' : ''} style=${`height:${Math.min(100, o.runs * 4)}%`} title=${`Over ${o.over}: ${o.runs}`}></i>`)}</div>
  </div>`;
}

function MatchModal({ code, id, state, onClose }) {
  const [r, setR] = useState(null);
  useEffect(() => { fetch(`${BASE}/api/rooms/${code}/matches/${id}`).then(x => x.json()).then(setR); }, [id]);
  return html`<div class="modal" onClick=${e => e.target.classList.contains('modal') && onClose()}><div class="card">
    <div class="row between"><h2 style="margin:0">Match ${id}</h2><button class="btn small" onClick=${onClose}>Close</button></div>
    ${!r ? html`<div class="empty">Loading…</div>` : html`
      <p class="mut">${r.venue} · ${fname(state, r.toss.winner)} won the toss and chose to ${r.toss.decision === 'bat' ? 'bat' : 'bowl'} · ${r.winner === 'Tie' ? 'No result' : `${fname(state, r.winner)} won ${r.margin}`}${r.player_of_match ? ` · player of the match ${nm(r.player_of_match)}` : ''}</p>
      <div class="grid g2"><div><h3>Worm</h3><${Worm} result=${r} state=${state} /></div><div><h3>Win chance</h3><${WinChart} result=${r} state=${state} /></div></div>
      ${r.innings.map(inn => html`<${Card} inn=${inn} state=${state} />`)}
      <p class="cap" style="margin-top:12px">One simulation with seed ${r.seed}: replaying it gives the same match ball for ball.</p>`}
  </div></div>`;
}

// ---------------------------------------------------------------- records

function Records({ state, code }) {
  const s = state.season;
  const leaders = s.leaders || {};
  const ledger = Object.entries(state.auction.sold).sort((a, b) => b[1].price - a[1].price);
  const board = (title, rows, key, fmt = v => v) => html`<div class="card"><h3>${title}</h3>
    ${rows?.length ? html`<table class="small">${rows.map(r => html`<tr><td>${nm(r.player)}</td><td class="cap">${fby(state, r.team)?.short}</td><td class="n">${fmt(r[key])}</td></tr>`)}</table>` : html`<p class="mut">No matches yet.</p>`}</div>`;
  return html`
    <div class="row between" style="margin-bottom:12px"><h1 style="margin:0">Records</h1>
      <div class="row">${['ledger', 'standings', 'matches', 'players'].map(k => html`<a class="btn small" style="border:1px solid var(--line);border-radius:75px;padding:4px 12px" href=${`${BASE}/api/rooms/${code}/export/${k}.csv`}>${k}.csv</a>`)}
        <a class="btn small" style="border:1px solid var(--line);border-radius:75px;padding:4px 12px" href=${`${BASE}/api/rooms/${code}/export.json`}>everything.json</a></div></div>
    ${s.awards?.length ? html`<div class="card" style="margin-bottom:16px"><h2>Awards</h2><table>
      ${s.awards.map(a => html`<tr><td>${a.award}</td><td>${nm(a.player)}</td><td class="cap">${fname(state, a.team)}</td><td class="n mono">${a.value}</td><td class="cap">${a.rule}</td></tr>`)}</table></div>` : null}
    <div class="grid g3">
      ${board('Most runs', leaders.runs, 'runs')}${board('Most wickets', leaders.wickets, 'wickets')}${board('Most impact', leaders.impact, 'impact', v => v.toFixed(0))}
    </div>
    <div class="card" style="margin-top:16px"><h2>Auction ledger</h2><div class="tablewrap list" style="max-height:480px"><table>
      <tr><th>Player</th><th>Franchise</th><th class="n">Price</th></tr>
      ${ledger.map(([n, x]) => html`<tr><td>${nm(n)}</td><td>${fname(state, x.franchise)}</td><td class="n">${money(x.price)}</td></tr>`)}</table></div></div>
    <p class="cap" style="margin-top:12px">Every bid, sale, lineup lock and result is kept in the room's event log, included in everything.json.</p>`;
}

// ---------------------------------------------------------------- start

mountSprite();
const match = location.pathname.slice(BASE.length).match(/^\/r\/([A-Za-z0-9]{6})/);
render(match ? html`<${RoomApp} code=${match[1].toUpperCase()} />` : html`<${SiteNav} /><${Home} /><${Toast} />`, document.getElementById('app'));
