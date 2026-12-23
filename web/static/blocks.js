// Draws the page blocks the server lays out (web/blocks.py).
import { html, useState, useEffect, useRef } from '/auction/static/preact-htm.js';

let plotly = null;
function loadPlotly() {
  if (!plotly) {
    plotly = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = '/static/vendor/plotly-cartesian.min.js';
      s.onload = () => resolve(window.Plotly);
      s.onerror = () => { plotly = null; reject(new Error('Charts could not load')); };
      document.head.appendChild(s);
    });
  }
  return plotly;
}

// A chart is drawn once it nears the screen, so long pages stay light.
export function Chart({ spec }) {
  const ref = useRef(null);
  const [state, setState] = useState('waiting');
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    let alive = true, drawn = false;
    const draw = () => {
      if (drawn) return;
      drawn = true;
      loadPlotly().then(P => {
        if (!alive) return;
        const layout = { ...spec.layout, autosize: true };
        delete layout.width;
        P.newPlot(el, spec.data, layout, { displayModeBar: false, responsive: true });
        setState('drawn');
      }).catch(() => alive && setState('failed'));
    };
    const io = new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) { io.disconnect(); draw(); } },
      { rootMargin: '400px 0px' });
    io.observe(el);
    return () => { alive = false; io.disconnect(); if (window.Plotly && drawn) window.Plotly.purge(el); };
  }, [spec]);
  const height = (spec.layout && spec.layout.height) || 320;
  return html`<div ref=${ref} class=${`chart ${state === 'drawn' ? '' : 'loading'}`} style=${`height:${height}px`}>
    ${state === 'failed' ? 'Charts could not load.' : null}</div>`;
}

export function Table({ columns, rows }) {
  if (!rows.length) return html`<p class="cap">No rows.</p>`;
  return html`<div class="sheetwrap"><table class="sheet"><thead><tr>${columns.map(c => html`<th>${c}</th>`)}</tr></thead>
    <tbody>${rows.map(r => html`<tr>${r.map(v => html`<td>${v}</td>`)}</tr>`)}</tbody></table></div>`;
}

export function Metrics({ items }) {
  return html`<div class="metrics">${items.map(m => html`<div class="metric"><div class="k">${m.label}</div><div class="v">${m.value}</div></div>`)}</div>`;
}

// "Build your *match*": words between asterisks are set in serif italic.
export function rich(text) {
  return String(text || '').split(/(\*[^*]+\*)/).map(part =>
    part.startsWith('*') && part.endsWith('*') && part.length > 2 ? html`<em>${part.slice(1, -1)}</em>` : part);
}

export function Section({ title, eyebrow, lede, center = false }) {
  return html`<div class=${`sect ${center ? 'center' : ''}`}>
    ${eyebrow ? html`<div class="eyebrow">${eyebrow}</div>` : null}
    <h2>${rich(title)}</h2>
    ${lede ? html`<p class="lede">${lede}</p>` : null}</div>`;
}

function Switch({ options }) {
  const [i, setI] = useState(0);
  const chosen = options[Math.min(i, options.length - 1)];
  return html`<div>
    <div class="seg" style=${`--n:${options.length};--i:${i}`}>${options.map((o, k) => html`<button class=${k === i ? 'on' : ''} onClick=${() => setI(k)}>${o.label}</button>`)}</div>
    <${Blocks} blocks=${chosen.blocks} /></div>`;
}

export function Block({ b }) {
  switch (b.type) {
    case 'section': return html`<${Section} title=${b.title} eyebrow=${b.eyebrow} lede=${b.lede} />`;
    case 'h4': return html`<h4 class="sub">${b.text}</h4>`;
    case 'caption': return html`<p class="cap">${b.text}</p>`;
    case 'table': return html`<${Table} columns=${b.columns} rows=${b.rows} />`;
    case 'figure': return html`<${Chart} spec=${b.spec} />`;
    case 'metrics': return html`<${Metrics} items=${b.items} />`;
    case 'columns': return html`<div class="cols">${b.columns.map(c => html`<div><${Blocks} blocks=${c} /></div>`)}</div>`;
    case 'cards': return html`<div class="cards">${b.cards.map(c => html`<div class="mcard"><h3>${c.title}</h3>
      <div class="factgrid">${c.facts.map(([k, v]) => html`<span>${k}</span><span>${v}</span>`)}</div></div>`)}</div>`;
    case 'innings': return html`<div class="inn-head"><h3>${b.team}</h3><div class="sc">${b.score}</div></div>`;
    case 'switch': return html`<${Switch} options=${b.options} />`;
    case 'download': return html`<p><a class="btn" href=${b.href} download>${b.label}</a></p>`;
    default: return null;
  }
}

export function Blocks({ blocks }) {
  return html`${(blocks || []).map(b => html`<${Block} b=${b} />`)}`;
}
