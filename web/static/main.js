// CricpredAI web client: the shell, the router, Matchups and Model.
import { html, render, useState, useEffect } from '/auction/static/preact-htm.js';
import { api, onRoute, linkClick, setToaster, store } from './util.js';
import { Blocks, Section } from './blocks.js';
import { Lab, Footer, Seg, Select, loadMeta } from './lab.js';
import { Results } from './results.js';

const PAGES = [
  { label: 'Lab', href: '/' },
  { label: 'Results', href: '/results' },
  { label: 'Matchups', href: '/matchups' },
  { label: 'Model', href: '/model' },
  { label: 'Auction', href: '/auction' },
];

function pageOf(path) {
  if (path.startsWith('/results')) return 1;
  if (path.startsWith('/matchups')) return 2;
  if (path.startsWith('/model')) return 3;
  return 0;
}

function Nav({ path }) {
  const i = pageOf(path);
  return html`<nav class="nav">
    <a class="brand" href="/">CricpredAI</a>
    <div class="links">${PAGES.map((p, k) => html`<a href=${p.href} class=${k === i ? 'on' : ''}>${p.label}</a>`)}</div>
    <div class="right"><a class="sitelink" href="https://annay-de.github.io/" target="_blank" rel="noopener noreferrer">annay-de.github.io ↗</a></div>
  </nav>`;
}

const PHASES = [{ value: 'powerplay', label: 'Powerplay' }, { value: 'middle', label: 'Middle' }, { value: 'death', label: 'Death' }];

function Matchups() {
  const [profile, setProfile] = useState(store.get('cpa_mu_profile', 'modern'));
  const [meta, setMeta] = useState(null);
  const [q, setQ] = useState(null);
  const [blocks, setBlocks] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    setMeta(null); setBlocks(null);
    loadMeta(profile).then(m => {
      if (!alive) return;
      setMeta(m);
      const pickOr = (list, name) => (list.includes(name) ? name : list[0]);
      setQ({ batter: pickOr(m.batters, 'V Kohli'), bowler: pickOr(m.bowlers, 'JJ Bumrah'), phase: 'powerplay', innings: 1,
        era: m.eras[0].value, venue: pickOr(m.venues, 'Wankhede Stadium') });
    }).catch(e => alive && setError(e.message));
    store.set('cpa_mu_profile', profile);
    return () => { alive = false; };
  }, [profile]);
  useEffect(() => {
    if (!q) return undefined;
    let alive = true;
    const params = new URLSearchParams({ profile, ...q, innings: String(q.innings) });
    api(`/api/lab/matchup?${params}`).then(r => { if (alive) { setBlocks(r.blocks); setError(''); } }).catch(e => alive && setError(e.message));
    return () => { alive = false; };
  }, [q && JSON.stringify(q), profile]);

  const set = patch => setQ({ ...q, ...patch });
  return html`<div class="wrap"><div class="page-top"></div><main>
    <${Seg} options=${meta ? meta.profiles : [{ value: 'modern', label: 'Modern' }, { value: 'lifetime', label: 'Lifetime' }]} value=${profile} onChange=${setProfile} />
    <${Section} eyebrow="Head to head" title="Batter against *bowler*" lede="What the model expects from each ball of one matchup." />
    ${meta && q ? html`
      <div class="row">
        <${Select} label="Batter" value=${q.batter} options=${meta.batters} onChange=${v => set({ batter: v })} />
        <${Select} label="Bowler" value=${q.bowler} options=${meta.bowlers} onChange=${v => set({ bowler: v })} />
      </div>
      <div class="row" style="--cols:3">
        <div class="field"><span>Phase</span><${Seg} options=${PHASES} value=${q.phase} onChange=${v => set({ phase: v })} /></div>
        <div class="field"><span>Innings</span><${Seg} options=${[{ value: 1, label: 'First' }, { value: 2, label: 'Chase' }]} value=${q.innings} onChange=${v => set({ innings: v })} /></div>
        <${Select} label="Era" value=${q.era} options=${meta.eras} onChange=${v => set({ era: v })} />
      </div>
      <${Select} label="Venue" value=${q.venue} options=${meta.venues} onChange=${v => set({ venue: v })} />
      <div style="height:16px"></div>
      ${error ? html`<p class="warn err">${error}</p>` : blocks ? html`<${Blocks} blocks=${blocks} />` : html`<p class="cap">Working it out…</p>`}`
      : html`<p class=${error ? 'warn err' : 'cap'}>${error || 'Loading the players…'}</p>`}
  </main><${Footer} /></div>`;
}

let modelPage = null;
function Model() {
  const [blocks, setBlocks] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    modelPage = modelPage || api('/api/lab/model');
    modelPage.then(r => setBlocks(r.blocks)).catch(e => { modelPage = null; setError(e.message); });
  }, []);
  return html`<div class="wrap"><div class="page-top"></div><main>
    <${Section} eyebrow="The model" title="How it was *built*, and how well it does" lede="Two data profiles, checked on seasons the model never saw." />
    ${error ? html`<p class="warn err">${error}</p>` : blocks ? html`<${Blocks} blocks=${blocks} />` : html`<p class="cap">Loading…</p>`}
  </main><${Footer} /></div>`;
}

function Toast() {
  const [text, setText] = useState('');
  useEffect(() => {
    let t = null;
    setToaster(msg => { setText(msg); clearTimeout(t); t = setTimeout(() => setText(''), 3200); });
  }, []);
  return text ? html`<div class="toast" role="status">${text}</div>` : null;
}

function App() {
  const [path, setPath] = useState(location.pathname);
  useEffect(() => onRoute(setPath), []);
  useEffect(() => {
    const titles = ['CricpredAI', 'Results · CricpredAI', 'Matchups · CricpredAI', 'Model · CricpredAI'];
    document.title = titles[pageOf(path)];
  }, [path]);
  const page = pageOf(path);
  const runId = (path.match(/^\/results\/([a-f0-9]+)/) || [])[1];
  return html`<${Nav} path=${path} />
    ${page === 0 ? html`<${Lab} />` : page === 1 ? html`<${Results} id=${runId} />` : page === 2 ? html`<${Matchups} />` : html`<${Model} />`}
    <${Toast} />`;
}

document.addEventListener('click', linkClick);
render(html`<${App} />`, document.getElementById('app'));
