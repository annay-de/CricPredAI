// Results: the replay, the verdict, and every simulation in tabs.
import { html, useState, useEffect } from '/auction/static/preact-htm.js';
import { api, waitJob, navigate, runHistory, rememberRun, forgetRuns, toast } from './util.js';
import { Blocks, Metrics, Section, Table } from './blocks.js';

const COMPARE = ['Match', 'Win A', 'Win B', 'Avg 1st', 'Avg 2nd', 'Era', 'Ground', 'Overs', 'Impact', 'Sims', 'Model'];

async function fetchRun(id, sim) {
  const q = sim ? `?sim=${sim}` : '';
  try {
    return await api(`/api/lab/runs/${id}${q}`);
  } catch (e) {
    // the server forgot this run: replay the same request (same seed, same matches)
    const known = runHistory().find(x => x.id === id);
    if (e.status !== 404 || !known) throw e;
    const { job } = await api('/api/lab/simulate', known.request);
    if (job) await waitJob(job);
    return api(`/api/lab/runs/${id}${q}`);
  }
}

function Verdict({ v, sims }) {
  return html`<div class="card"><div class="verdict">
      <div><div class="vk">Simulation ${v.sim}</div><div class="vh"><em>${v.winner}</em> ${v.verb} ${v.margin}</div></div>
      <div style="margin-left:auto;text-align:right"><div class="vk">Win probability · ${sims} sims</div>
        <div class="vp"><small>${v.favourite}</small>${v.p.toFixed(1)}%</div></div>
    </div>
    <div class="tug"><div class="tugbar"><div class="a" style=${`width:${v.p_first}%`}></div><div class="t" style=${`width:${v.p_tie}%`}></div><div class="b" style=${`width:${v.p_second}%`}></div></div>
      <div class="tuglbl"><span>${v.first} ${Math.round(v.p_first)}%</span>${v.p_tie >= 0.5 ? html`<span>tie ${Math.round(v.p_tie)}%</span>` : null}<span>${v.second} ${Math.round(v.p_second)}%</span></div></div></div>`;
}

export function Results({ id }) {
  const runId = id || (runHistory()[0] || {}).id;
  const [view, setView] = useState(null);
  const [error, setError] = useState('');
  const [chosen, setChosen] = useState({ run: null, sim: null });
  const sim = chosen.run === runId ? chosen.sim : null;
  const setSim = k => setChosen({ run: runId, sim: k });
  const [tab, setTab] = useState(0);
  const [history, setHistory] = useState(runHistory());

  useEffect(() => {
    if (!runId) return;
    if (!id) navigate(`/results/${runId}`, { replace: true });
    let alive = true;
    setError('');
    fetchRun(runId, sim).then(v => {
      if (!alive) return;
      setView(v);
      rememberRun({ id: v.id, request: v.request, row: v.history });
      setHistory(runHistory());
    }).catch(e => alive && setError(e.message));
    return () => { alive = false; };
  }, [runId, sim]);

  if (!runId) return html`<div class="wrap"><div class="page-top"></div><div class="empty">No <em>simulation</em> yet.</div><a class="btn white" href="/">Build a match</a></div>`;
  if (error) return html`<div class="wrap"><div class="page-top"></div><p class="warn err">${error}</p><a class="btn" href="/">Back to the Lab</a></div>`;
  if (!view) return html`<div class="wrap"><div class="page-top"></div><p class="cap">Loading the run…</p></div>`;

  const tabs = [...view.tabs, { label: 'Compare' }];
  const pick = n => { const k = Math.max(1, Math.min(view.sims, Math.round(n) || 1)); if (k !== view.sim) setSim(k); };
  const rows = history.filter(x => x.row).map(x => COMPARE.map(k => String(x.row[k])));
  return html`<div class="wrap"><div class="page-top"></div><main>
    <${Section} eyebrow="Replay" title="Watch a match *unfold*" />
    <div class="row" style="--cols:4">
      <label class="field"><span>Simulation</span><input type="number" min="1" max=${view.sims} value=${view.sim} onChange=${e => pick(Number(e.target.value))} /></label>
      <button type="button" class="btn" disabled=${view.sim === view.typical} onClick=${() => pick(view.typical)}>Typical</button>
      <button type="button" class="btn" onClick=${() => { navigator.clipboard && navigator.clipboard.writeText(location.href).then(() => toast('Link copied')); }}>Copy link</button>
    </div>
    ${view.replay ? html`<iframe class="replay" src=${view.replay} title="Ball-by-ball replay" key=${view.replay}></iframe>` : null}
    <${Section} eyebrow="Result" title="Who *wins*, and how often" />
    <${Verdict} v=${view.verdict} sims=${view.sims} />
    ${view.record ? html`<p class="cap">${view.record}</p>` : null}
    <${Metrics} items=${view.metrics.items} />
    <div class="tabs">${tabs.map((t, k) => html`<button type="button" class=${k === tab ? 'on' : ''} onClick=${() => setTab(k)}>${t.label}</button>`)}</div>
    ${tab < view.tabs.length ? html`<${Blocks} blocks=${view.tabs[tab].blocks} key=${`${view.sim}-${tab}`} />`
      : rows.length ? html`<${Table} columns=${COMPARE} rows=${rows} />
        <button type="button" class="btn" onClick=${() => { forgetRuns(); rememberRun({ id: view.id, request: view.request, row: view.history }); setHistory(runHistory()); }}>Clear</button>`
        : html`<p class="cap">No runs yet.</p>`}
  </main></div>`;
}
