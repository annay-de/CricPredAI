// The Lab: two teams, the match settings, simulate and optimise.
import { html, useState, useEffect, useMemo, useRef } from '/auction/static/preact-htm.js';
import { api, waitJob, store, navigate, toast, rememberRun } from './util.js';
import { Section, Table } from './blocks.js';

const INTRO = 'CricpredAI plays T20 cricket one ball at a time. Each delivery is drawn from a model '
  + 'trained on 2.1 million balls from the IPL and thirteen other leagues, given the batter, '
  + 'the bowler, the ground and the state of the match. Pick two elevens and the match is '
  + 'played hundreds of times; what comes back is a range of outcomes and how likely each one is.';
const HOWTO = [
  ['Pick two teams.', 'Load a 2026 side, or choose eleven players in batting order.'],
  ['Set bowlers, venue and toss.', ''],
  ['Adjust the optional settings.', 'Era, rules, ground, bowling plan, a mid-match situation.'],
  ['Press Simulate.', 'Results shows the typical match, the win probability and every simulation. Any one can be replayed.'],
  ['Matchups and Model.', 'Batter against bowler, and how the model works.'],
];

const metaCache = {};
export function loadMeta(profile) {
  if (!metaCache[profile]) metaCache[profile] = api(`/api/lab/meta?profile=${profile}`).catch(e => { delete metaCache[profile]; throw e; });
  return metaCache[profile];
}

const pad11 = xi => [...xi, ...Array(11).fill('')].slice(0, 11);

function initialState(meta) {
  return {
    model: meta.models[0].value, venue: meta.venue,
    teams: meta.defaults.map(d => ({ name: d.name, xi: pad11(d.xi), bowlers: [...d.bowlers], captain: null, franchise: d.franchise || null })),
    toss: 0, decision: 'bat', sims: 200,
    era: meta.era, overs: 20, impact: (meta.eras.find(e => e.value === meta.era) || {}).impact_era === 1, superOver: true,
    subs: meta.defaults.map(d => ({ in: d.substitute || '', out: '', when: 'break', bat_at: null })),
    ground: meta.ground, plans: [{}, {}],
    chase: false, situation: { target: 180, runs: 90, wickets: 3, balls: 60 }, seed: 17,
  };
}

function captainOf(team, meta) {
  const xi = team.xi.filter(Boolean);
  if (!xi.length) return null;
  if (team.captain && xi.includes(team.captain)) return team.captain;
  const { counts, latest } = meta.captains;
  const guess = latest[team.franchise || ''];
  if (guess && xi.includes(guess)) return guess;
  return xi.reduce((best, p) => ((counts[p] || 0) > (counts[best] || 0) ? p : best), xi[0]);
}

export function buildRequest(s, meta, profile) {
  const valid = new Set(meta.players);
  const names = s.teams.map(t => t.name.trim() || 'Team');
  return {
    profile, model: s.model, venue: s.venue,
    teams: s.teams.map((t, i) => {
      const xi = t.xi.filter(p => valid.has(p));
      const sub = s.subs[i];
      return {
        name: names[i], xi, bowlers: t.bowlers.filter(p => xi.includes(p)), captain: captainOf(t, meta),
        impact: s.impact && sub.in ? { in: sub.in, out: xi.includes(sub.out) ? sub.out : xi[xi.length - 1], when: sub.when, bat_at: sub.bat_at } : {},
        plan: Object.fromEntries(Object.entries(s.plans[i]).filter(([k, v]) => v && Number(k) < s.overs)),
      };
    }),
    toss_winner: names[s.toss], toss_decision: s.decision, simulations: s.sims, era: s.era, overs: s.overs,
    impact_rule: s.impact, super_over: s.superOver, ground: s.ground,
    situation: s.chase ? s.situation : null, seed: s.seed,
  };
}

// The landing: a night match behind fluted glass (stadium.js), pinned while
// the site rises over it.
let stadiumStarted = null;
export function Landing() {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const reveal = () => canvas.classList.add('on');
    import('./stadium.js').then(m => m.startStadium(canvas, { onFirstFrame: reveal })).catch(() => {});
    stadiumStarted = canvas;
  }, []);
  const toLab = () => { const el = document.getElementById('lab'); el && el.scrollIntoView({ behavior: 'smooth' }); };
  return html`<div class="hero-wrap"><section class="landing">
    <canvas class="stadium" ref=${ref} aria-hidden="true"></canvas>
    <div class="shade"></div><div class="dim"></div>
    <div class="hero">
      <div class="eyebrow">T20, ball by ball</div>
      <div class="title">Cricpred<em>AI</em></div>
      <div class="sub">Pick two elevens. Watch the match <em>play out</em> hundreds of times.</div>
      <div class="ctas"><button type="button" class="btn white" onClick=${toLab}>Build a match</button>
        <a class="btn" href="/auction">Open the auction</a></div>
    </div>
    <div class="scrollcue">Scroll</div>
  </section></div>`;
}

const pct = v => `${Math.round(100 * v)}%`;
function Pips({ value }) {
  const on = Math.round(value * 16);
  return html`<span class="pips">${Array.from({ length: 16 }, (_, k) => html`<i class=${k < on ? 'on' : ''}></i>`)}</span>`;
}

function Intro({ meta }) {
  const f = meta.facts || {};
  const rows = [
    f.favourites_won != null && ['Favourite won, backtest', f.favourites_won],
    f.coverage_80 != null && [`First innings inside the 80% range, ${f.holdout_season}`, f.coverage_80],
    f.batting_first_rate != null && [`Side batting first won, ${f.holdout_season}`, f.batting_first_rate],
  ].filter(Boolean);
  return html`
    <${Section} eyebrow="How it works" title="Every ball, *drawn* from the data" center=${true} />
    <div class="bento">
      <div class="card solid lead">
        <p>${INTRO.split('. ')[0]}. Each delivery comes from a model trained on <strong>2.1 million balls</strong> from the IPL and thirteen other leagues.</p>
        <details class="howto"><summary class="linkish">How to use</summary><ol>${HOWTO.map(([h, n]) => html`<li>${h}${n ? html` <span>${n}</span>` : null}</li>`)}</ol></details>
        <button type="button" class="btn white" onClick=${() => document.getElementById('lab').scrollIntoView({ behavior: 'smooth' })}>Build a match</button>
      </div>
      <div class="card media">
        <div class="eyebrow tag">Ball, bat, stumps</div>
        <iframe src="/embed/particles.html" title="Ball, bat and stumps in particles" loading="lazy"></iframe>
      </div>
      <div class="card light facts">
        <div class="big">${(f.matches || 0).toLocaleString()}<small>IPL matches</small></div>
        <p class="cap">${(f.deliveries || 0).toLocaleString()} IPL deliveries, ${f.span || ''}, checked against seasons the model never saw.</p>
        <div class="dots">${rows.map(([label, v]) => html`<div class="row-l"><span>${label}</span><${Pips} value=${v} /></div><span class="val">${pct(v)}</span>`)}</div>
      </div>
    </div>
    <div class="stats">
      <div><div class="n">2.1M</div><div class="l">Deliveries learned</div></div>
      <div><div class="n">14</div><div class="l">Leagues</div></div>
      <div><div class="n">${(f.backtest_matches || 0).toLocaleString()}</div><div class="l">Matches backtested</div></div>
      <div><div class="n">${f.span || ''}</div><div class="l">IPL seasons</div></div>
    </div>`;
}

// This season's sides as a carousel; the card in the middle is raised.
const SIDE_COLOURS = [['#1E4FD8', '#0B1650'], ['#3A2BB8', '#0E0C4C'], ['#B8862F', '#3A2A0A'], ['#7A2E9E', '#1B0C3A'], ['#14399F', '#071030']];
function SeasonRail({ meta, s, onPick }) {
  const ref = useRef(null);
  const [mid, setMid] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const onScroll = () => {
      const centre = el.scrollLeft + el.clientWidth / 2;
      let best = 0, gap = Infinity;
      [...el.children].forEach((c, k) => { const d = Math.abs(c.offsetLeft + c.offsetWidth / 2 - centre); if (d < gap) { gap = d; best = k; } });
      setMid(best);
    };
    const middle = el.children[Math.floor(el.children.length / 2)];
    if (middle) el.scrollLeft = middle.offsetLeft + middle.offsetWidth / 2 - el.clientWidth / 2;
    onScroll();
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, [meta]);
  const step = dir => { const el = ref.current; if (el) el.scrollBy({ left: dir * 298, behavior: 'smooth' }); };
  if (!meta.franchises.length) return null;
  return html`<div class="rail" ref=${ref}>${meta.franchises.map((f, k) => {
      const [c1, c2] = SIDE_COLOURS[k % SIDE_COLOURS.length];
      const words = f.short.split(' ');
      const inA = s.teams[0].franchise === f.franchise, inB = s.teams[1].franchise === f.franchise;
      return html`<div class=${`side ${k === mid ? 'on' : ''}`} style=${`--c1:${c1};--c2:${c2}`}>
        <span class="price">${f.xi.length} players</span>
        <div class="nm">${words.slice(0, -1).join(' ')} ${words.length > 1 ? html`<em>${words[words.length - 1]}</em>` : html`<em>${f.short}</em>`}</div>
        <ul>${f.captain ? html`<li>Captain ${f.captain}</li>` : null}${f.xi.slice(0, 4).map(p => html`<li>${p}</li>`)}</ul>
        <div class="acts"><button type="button" class=${`btn ${inA ? 'picked' : ''}`} onClick=${() => onPick(0, f)}>Team A</button>
          <button type="button" class=${`btn ${inB ? 'picked' : ''}`} onClick=${() => onPick(1, f)}>Team B</button></div>
      </div>`;
    })}</div>
    <div class="railnav"><button type="button" aria-label="Previous" onClick=${() => step(-1)}>←</button>
      <span>${meta.season} sides</span><button type="button" aria-label="Next" onClick=${() => step(1)}>→</button></div>`;
}

export function Seg({ options, value, onChange }) {
  const i = Math.max(0, options.findIndex(o => o.value === value));
  return html`<div class="seg" style=${`--n:${options.length};--i:${i}`}>${options.map(o =>
    html`<button type="button" class=${o.value === value ? 'on' : ''} onClick=${() => onChange(o.value)}>${o.label}</button>`)}</div>`;
}

export function Select({ label, value, options, onChange }) {
  return html`<label class="field"><span>${label}</span><select value=${value} onChange=${e => onChange(e.target.value)}>
    ${options.map(o => typeof o === 'string' ? html`<option value=${o}>${o}</option>` : html`<option value=${o.value}>${o.label}</option>`)}</select></label>`;
}

function NumberField({ label, value, min, max, onChange }) {
  return html`<label class="field"><span>${label}</span><input type="number" min=${min} max=${max} value=${value}
    onChange=${e => { const v = Math.round(Number(e.target.value)); onChange(Math.max(min, Math.min(max, Number.isFinite(v) ? v : min))); }} /></label>`;
}

function Range({ label, value, min, max, step = 1, onChange, format = v => v }) {
  return html`<label class="field"><span>${label} <b class="rangeval">${format(value)}</b></span>
    <input type="range" min=${min} max=${max} step=${step} value=${value} onInput=${e => onChange(Number(e.target.value))} /></label>`;
}

function Toggle({ label, value, onChange }) {
  return html`<label class="toggle"><input type="checkbox" checked=${value} onChange=${e => onChange(e.target.checked)} />${label}</label>`;
}

function Exp({ title, children, open = false }) {
  return html`<details class="exp" open=${open}><summary>${title}</summary><div class="body">${children}</div></details>`;
}

function TeamInputs({ side, team, meta, info, onChange, onSave, players }) {
  const valid = useMemo(() => new Set(players), [players]);
  const xi = team.xi.filter(p => valid.has(p));
  const captain = captainOf(team, meta);
  const setSlot = (k, value) => {
    const next = [...team.xi];
    next[k] = value;
    const nextXi = next.filter(p => valid.has(p));
    onChange({ ...team, xi: next, bowlers: team.bowlers.filter(p => nextXi.includes(p)) });
  };
  const toggleBowler = p => onChange({ ...team, bowlers: team.bowlers.includes(p) ? team.bowlers.filter(x => x !== p) : [...team.bowlers, p] });
  const canSave = xi.length === 11 && new Set(xi).size === 11;
  return html`<div class=${`card teamcard stack ${side}`}>
    <div class="tc-head"><span class="badge">${side.toUpperCase()}</span>
      <input type="text" maxlength="40" value=${team.name} aria-label=${`Team ${side.toUpperCase()} name`} onInput=${e => onChange({ ...team, name: e.target.value })} /></div>
    <div class="lineup">${team.xi.map((p, k) => html`<div class="slot"><b>${k + 1}</b>
      <input list="players" value=${p} placeholder="Player" class=${p && !valid.has(p) ? 'bad' : ''}
        onChange=${e => setSlot(k, e.target.value.trim())} aria-label=${`Batting ${k + 1}`} /></div>`)}</div>
    <div class="field"><span>Bowlers <button type="button" class="linkish" onClick=${() => onChange({ ...team, bowlers: info ? info.recommended.slice(0, 6) : team.bowlers })}>suggest</button></span>
      <div class="chips">${[...new Set(xi)].map(p => html`<button type="button" class=${`chip ${team.bowlers.includes(p) ? 'on' : ''}`} onClick=${() => toggleBowler(p)}>${p}</button>`)}</div></div>
    <div class="lineup-meta">${info ? info.summary : ''}</div>
    ${xi.length ? html`<${Select} label="Captain" value=${captain} options=${[...new Set(xi)]} onChange=${v => onChange({ ...team, captain: v })} />` : null}
    ${captain && !meta.captains.habits.includes(captain) ? html`<p class="cap">No captaincy record: bowling changes follow the league's habits.</p>` : null}
    <button type="button" class="btn wide" disabled=${!canSave} onClick=${onSave}>Save ${team.name}</button>
  </div>`;
}

function ImpactInputs({ i, s, meta, set, batsFirst }) {
  const team = s.teams[i], other = s.teams[1 - i], sub = s.subs[i];
  const valid = new Set(meta.players);
  const xi = team.xi.filter(p => valid.has(p));
  const taken = new Set([...team.xi, ...other.xi]);
  const update = patch => set(st => ({ ...st, subs: st.subs.map((x, k) => (k === i ? { ...x, ...patch } : x)) }));
  const chasing = team.name !== batsFirst;
  const out = xi.includes(sub.out) ? sub.out : xi[xi.length - 1];
  const bowls = sub.in && meta.bowling_roles.includes(sub.in);
  const showBatAt = sub.in && (chasing || sub.when === 'start') && xi.length;
  const batAt = sub.bat_at || (xi.includes(out) ? xi.indexOf(out) + 1 : 8);
  return html`<div class="stack">
    <label class="field"><span>${team.name} substitute</span>
      <input list="bench" value=${sub.in} placeholder="None" class=${sub.in && (!valid.has(sub.in) || taken.has(sub.in)) ? 'bad' : ''}
        onChange=${e => { const v = e.target.value.trim(); update({ in: valid.has(v) && !taken.has(v) ? v : '' }); }} /></label>
    ${sub.in ? html`
      <${Select} label="Replaces" value=${out} options=${xi} onChange=${v => update({ out: v, bat_at: null })} />
      <div class="field"><span>Comes on</span><${Seg} value=${sub.when} onChange=${v => update({ when: v })}
        options=${[{ value: 'break', label: 'Innings break' }, { value: 'start', label: 'Whole match' }]} /></div>
      ${showBatAt ? html`<${Range} label="Bats at" min=${1} max=${11} value=${batAt} onChange=${v => update({ bat_at: v })} />` : null}
      <p class="cap">${sub.when === 'start' ? `Plays the whole match${bowls ? ' and bowls' : ''}` : (!chasing ? 'Bowls in the second innings' : 'Bats in the chase')}</p>` : null}
  </div>`;
}

function PlanInputs({ i, s, set, meta }) {
  const team = s.teams[i];
  const options = ['Auto', ...team.bowlers];
  if (s.impact && s.subs[i].in) options.push(s.subs[i].in);
  const plan = s.plans[i];
  const update = (over, v) => set(st => ({ ...st, plans: st.plans.map((p, k) => (k === i ? { ...p, [over]: v === 'Auto' ? undefined : v } : p)) }));
  return html`<div><h4 class="sub">${team.name}</h4><div class="lineup">${Array.from({ length: s.overs }, (_, o) => html`
    <div class="slot"><b>${o + 1}</b><select style="border:0;background-color:transparent" value=${options.includes(plan[o]) ? plan[o] : 'Auto'} onChange=${e => update(o, e.target.value)}>
      ${options.map(p => html`<option value=${p}>${p}</option>`)}</select></div>`)}</div></div>`;
}

function Optimise({ s, meta, profile, problems, onApply }) {
  const [opt, setOpt] = useState({ side: 'a', what: 'order', sims: 60 });
  const [busy, setBusy] = useState(null);
  const [result, setResult] = useState(null);
  const go = async () => {
    setBusy(0); setResult(null);
    try {
      const { job } = await api('/api/lab/optimise', { ...buildRequest(s, meta, profile), ...opt });
      setResult(await waitJob(job, p => setBusy(p)));
    } catch (e) { toast(e.message); }
    setBusy(null);
  };
  return html`<div class="row" style="--cols:3">
      <div class="field"><span>Team</span><${Seg} value=${opt.side} onChange=${v => setOpt({ ...opt, side: v })}
        options=${[{ value: 'a', label: s.teams[0].name }, { value: 'b', label: s.teams[1].name }]} /></div>
      <div class="field"><span>Tune</span><${Seg} value=${opt.what} onChange=${v => setOpt({ ...opt, what: v })}
        options=${[{ value: 'order', label: 'Batting order' }, { value: 'bowlers', label: 'Bowling options' }]} /></div>
      <div class="field"><span>Precision</span><${Seg} value=${opt.sims} onChange=${v => setOpt({ ...opt, sims: v })}
        options=${[60, 100, 160].map(v => ({ value: v, label: String(v) }))} /></div>
    </div>
    <button type="button" class="btn wide" disabled=${problems.length > 0 || busy !== null} onClick=${go}>${busy !== null ? 'Optimising…' : 'Optimise'}</button>
    ${busy !== null ? html`<div class="bar"><div style=${`width:${Math.round(100 * busy)}%`}></div></div>` : null}
    ${result ? html`<div class="lineup-meta">${result.summary}</div>
      ${result.changes.length ? html`<${Table} columns=${['Change']} rows=${result.changes.map(c => [c])} />
        <button type="button" class="btn" onClick=${() => { onApply(result); setResult(null); }}>Apply</button>` : html`<p class="cap">No change held up</p>`}` : null}`;
}

export function Lab() {
  const [profile, setProfile] = useState(store.get('cpa_profile', 'modern'));
  const [meta, setMeta] = useState(null);
  const [error, setError] = useState('');
  const [s, setS] = useState(null);
  const [derived, setDerived] = useState(null);
  const [running, setRunning] = useState(false);
  const [saved, setSaved] = useState({});

  useEffect(() => {
    let alive = true;
    setMeta(null); setS(null); setDerived(null);
    loadMeta(profile).then(m => {
      if (!alive) return;
      const kept = store.get(`cpa_lab_v1_${profile}`, null);
      setMeta(m);
      setS(kept && kept.teams && kept.teams.length === 2 ? { ...initialState(m), ...kept } : initialState(m));
      setSaved(store.get(`cpa_saved_${profile}`, {}));
    }).catch(e => alive && setError(e.message));
    store.set('cpa_profile', profile);
    return () => { alive = false; };
  }, [profile]);

  useEffect(() => { if (s) store.set(`cpa_lab_v1_${profile}`, s); }, [s]);

  // lineup notes, suggested bowlers, the ground note and problems, from the server
  const deriveKey = s && JSON.stringify([s.teams, s.venue, s.ground, s.overs, s.chase && s.situation]);
  const timer = useRef(null);
  useEffect(() => {
    if (!s || !meta) return undefined;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      const valid = new Set(meta.players);
      api('/api/lab/derive', {
        profile, venue: s.venue, ground: s.ground, overs: s.overs, situation: s.chase ? s.situation : null,
        teams: s.teams.map(t => ({ name: t.name.trim(), xi: t.xi.filter(p => valid.has(p)), bowlers: t.bowlers })),
      }).then(setDerived).catch(() => {});
    }, 220);
    return () => clearTimeout(timer.current);
  }, [deriveKey]);

  if (error) return html`<${Landing} /><div class="lab-sheet"><div class="wrap"><p class="warn err">${error}</p></div></div>`;
  if (!meta || !s) return html`<${Landing} /><div class="lab-sheet"><div class="wrap"><p class="cap" style="padding-top:60px">Loading the players…</p></div></div>`;

  const set = fn => setS(st => fn(st));
  const names = s.teams.map(t => t.name.trim() || 'Team');
  const batsFirst = s.decision === 'bat' ? names[s.toss] : names[1 - s.toss];
  const chaser = names.find(n => n !== batsFirst);
  const era = meta.eras.find(e => e.value === s.era) || meta.eras[0];
  const problems = derived ? derived.problems : ['Checking the teams…'];
  const bench = meta.players.filter(p => !s.teams[0].xi.includes(p) && !s.teams[1].xi.includes(p));
  const setTeam = (i, team, sub) => set(st => ({
    ...st, teams: st.teams.map((t, k) => (k === i ? team : t)),
    subs: sub === undefined ? st.subs : st.subs.map((x, k) => (k === i ? { ...x, in: sub, out: '', bat_at: null } : x)),
  }));
  const saveTeam = i => {
    const t = s.teams[i];
    const next = { ...saved, [t.name]: { name: t.name, xi: t.xi.filter(Boolean), bowlers: t.bowlers, captain: t.captain, franchise: t.franchise } };
    setSaved(next); store.set(`cpa_saved_${profile}`, next); toast(`Saved ${t.name}`);
  };

  const simulate = async () => {
    setRunning(true);
    try {
      const request = buildRequest(s, meta, profile);
      const { id, job } = await api('/api/lab/simulate', request);
      if (job) await waitJob(job);
      rememberRun({ id, request, row: null });
      navigate(`/results/${id}`);
    } catch (e) { toast(e.message); }
    setRunning(false);
  };

  return html`<${Landing} />
  <div class="lab-sheet"><div class="wrap"><main>
    <datalist id="players">${meta.players.map(p => html`<option value=${p} />`)}</datalist>
    <datalist id="bench">${bench.map(p => html`<option value=${p} />`)}</datalist>
    <${Intro} meta=${meta} />

    <div id="lab"></div>
    <${Section} eyebrow="Step 1" title="Choose your *data*" lede="Modern uses the recent game; All-time puts every player at their peak." />
    <${Seg} options=${meta.profiles} value=${profile} onChange=${setProfile} />
    <div class="row" style="margin-top:16px">
      <${Select} label="Model" value=${s.model} options=${meta.models} onChange=${v => set(st => ({ ...st, model: v }))} />
      <${Select} label="Venue" value=${s.venue} options=${meta.venues} onChange=${v => set(st => ({ ...st, venue: v }))} />
    </div>
    ${Object.keys(saved).length ? html`<${Exp} title="Saved teams"><div class="row" style="--cols:2">${[0, 1].map(i => html`
      <${Select} label=${`Load into team ${'AB'[i]}`} value="" options=${[{ value: '', label: '–' }, ...Object.keys(saved).sort().map(n => ({ value: n, label: n }))]}
        onChange=${v => v && setTeam(i, { ...saved[v], xi: pad11(saved[v].xi) })} />`)}</div>
      <button type="button" class="linkish" onClick=${() => { setSaved({}); store.drop(`cpa_saved_${profile}`); }}>Forget saved teams</button><//>` : null}

    <${Section} eyebrow="Step 2" title="Pick two *elevens*" lede=${meta.franchises.length ? `Start from a ${meta.season} side, then change anything.` : 'Eleven players in batting order, then the bowlers.'} />
    <${SeasonRail} meta=${meta} s=${s} onPick=${(i, f) => setTeam(i, { name: f.name, xi: pad11(f.xi), bowlers: [...f.bowlers], captain: null, franchise: f.franchise }, f.substitute || '')} />
    <div class="row top">${[0, 1].map(i => html`<${TeamInputs} side=${'ab'[i]} team=${s.teams[i]} meta=${meta} players=${meta.players}
      info=${derived && derived.teams[i]} onChange=${(t, sub) => setTeam(i, t, sub)} onSave=${() => saveTeam(i)} />`)}</div>

    <${Section} eyebrow="Step 3" title="Set the *match*" lede="Toss, simulations and anything else you want to change." />
    <div class="row" style="--cols:3">
      <${Select} label="Toss" value=${String(s.toss)} options=${names.map((n, i) => ({ value: String(i), label: n }))} onChange=${v => set(st => ({ ...st, toss: Number(v) }))} />
      <${Select} label="Decision" value=${s.decision} options=${[{ value: 'bat', label: 'Bat' }, { value: 'field', label: 'Field' }]} onChange=${v => set(st => ({ ...st, decision: v }))} />
      <${Range} label="Simulations" min=${50} max=${meta.max_simulations} step=${50} value=${s.sims} onChange=${v => set(st => ({ ...st, sims: v }))} />
    </div>

    <${Exp} title="Era and rules"><div class="row" style="--cols:4">
      <div><${Select} label="Era" value=${s.era} options=${meta.eras} onChange=${v => set(st => ({ ...st, era: v, impact: (meta.eras.find(e => e.value === v) || {}).impact_era === 1 }))} />
        <p class="cap">${era.env_rpo.toFixed(2)} runs per over${era.legends ? ' · everyone at their peak' : ''}</p></div>
      <${Range} label="Overs" min=${5} max=${20} value=${s.overs} onChange=${v => set(st => ({ ...st, overs: v, situation: { ...st.situation, balls: Math.min(st.situation.balls, v * 6 - 1) } }))} />
      <${Toggle} label="Impact Player" value=${s.impact} onChange=${v => set(st => ({ ...st, impact: v }))} />
      <${Toggle} label="Super over" value=${s.superOver} onChange=${v => set(st => ({ ...st, superOver: v }))} />
    </div><//>

    ${s.impact ? html`<${Exp} title="Impact Player"><div class="row top">${[0, 1].map(i => html`<${ImpactInputs} i=${i} s=${s} meta=${meta} set=${set} batsFirst=${batsFirst} />`)}</div><//>` : null}

    <${Exp} title="Ground">
      <${Range} label="Ground effect" min=${0} max=${meta.ground_levels.length - 1}
        value=${Math.max(0, meta.ground_levels.findIndex(g => g.value === s.ground))}
        format=${k => meta.ground_levels[k].label} onChange=${k => set(st => ({ ...st, ground: meta.ground_levels[k].value }))} />
      <p class="cap">How strongly the ground's own scoring pattern shapes each ball. Higher settings were less accurate on unseen matches, so 0.25 is the top.</p>
      <p class="cap">${derived ? derived.ground_note : ''}</p>
    <//>

    <${Exp} title="Bowling plan"><div class="row top">${[0, 1].map(i => html`<${PlanInputs} i=${i} s=${s} set=${set} meta=${meta} />`)}</div><//>

    <${Exp} title="Situation">
      <${Toggle} label="Start mid-chase" value=${s.chase} onChange=${v => set(st => ({ ...st, chase: v }))} />
      ${s.chase ? html`<div class="row" style="--cols:4">
        ${[['Target', 'target', 1, 400], ['Score', 'runs', 0, 399], ['Wickets', 'wickets', 0, 9], ['Balls bowled', 'balls', 0, s.overs * 6 - 1]].map(([label, key, lo, hi]) =>
          html`<${NumberField} label=${label} min=${lo} max=${hi} value=${s.situation[key]} onChange=${v => set(st => ({ ...st, situation: { ...st.situation, [key]: v } }))} />`)}
      </div><p class="cap">${chaser} chasing</p>` : null}
    <//>

    <div class="row" style="--cols:4"><${NumberField} label="Seed" min=${0} max=${99999} value=${s.seed} onChange=${v => set(st => ({ ...st, seed: v }))} /></div>

    <${Exp} title="Optimise"><${Optimise} s=${s} meta=${meta} profile=${profile} problems=${problems}
      onApply=${r => { const i = r.side === 'b' ? 1 : 0; setTeam(i, { ...s.teams[i], xi: pad11(r.xi), bowlers: r.bowlers }); }} /><//>

    ${derived && problems.length ? html`<div class="warn">${problems.join(' ')}</div>` : null}
    <button type="button" class="btn primary wide" style="margin-top:12px" disabled=${problems.length > 0 || running} onClick=${simulate}>${running ? 'Simulating…' : 'Simulate'}</button>
    ${running ? html`<p class="cap">${s.sims} matches, ball by ball. This takes a few seconds.</p>` : null}
  </main>
  <${Footer} /></div></div>`;
}

export function Footer() {
  return html`<div class="footer"><span>Annay De</span>
    <a href="https://annay-de.github.io/" target="_blank" rel="noopener noreferrer" aria-label="Website"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#DAD2C8" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg></a>
    <a href="https://www.linkedin.com/in/annayde/" target="_blank" rel="noopener noreferrer" aria-label="LinkedIn"><img src="/icons/linkedin_small.png" alt="LinkedIn" /></a>
    <a href="https://x.com/AnnayDe_" target="_blank" rel="noopener noreferrer" aria-label="X"><img src="/icons/x_small.png" alt="X" /></a></div>`;
}
