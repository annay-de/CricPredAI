// Team crests: shield + pattern + emblem + ornament, drawn as SVG in the browser.
// A crest is a small spec, so any combination costs nothing to make or send:
// { s: shield, p: pattern, c: [field, second, trim], e: emblem, ec: emblem colour,
//   o: ornament, oc: ornament colour, b: border }
import { html, useMemo } from '/static/preact-htm.js';
import { SPRITE, ICONS } from '/static/crest-icons.js';

export { ICONS };

export function mountSprite() {
  if (document.getElementById('crest-sprite')) return;
  const holder = document.createElement('div');
  holder.id = 'crest-sprite';
  holder.innerHTML = SPRITE;
  document.body.prepend(holder);
}

export const COLOURS = [
  ['Midnight', '#0b1a3c'], ['Royal blue', '#1f4fd1'], ['Sky', '#4fb3ff'], ['Teal', '#0f9d9a'], ['Emerald', '#109a52'],
  ['Lime', '#9bd32c'], ['Gold', '#f2b705'], ['Yellow', '#ffd400'], ['Saffron', '#ff9f1c'], ['Orange', '#ff6a13'],
  ['Red', '#e11d2a'], ['Crimson', '#b0102a'], ['Maroon', '#6e0d25'], ['Magenta', '#d6237a'], ['Pink', '#ff7eb6'],
  ['Purple', '#5b2a86'], ['Violet', '#8b5cf6'], ['Black', '#111114'], ['Charcoal', '#2b2d35'], ['Silver', '#c0c6cf'],
  ['White', '#f6f4ef'], ['Bronze', '#a8672f'], ['Turquoise', '#2fd4c6'], ['Olive', '#5d6b2a'],
];
const HEX = new Set(COLOURS.map(c => c[1]));

// Shields in a 120 x 132 box.
export const SHIELDS = {
  heater: ['Heater', 'M20 18H100V64C100 94 82 110 60 122C38 110 20 94 20 64Z'],
  round: ['Round foot', 'M20 18H100V82C100 104 82 120 60 120C38 120 20 104 20 82Z'],
  kite: ['Kite', 'M60 12C80 16 98 22 98 28V62C98 92 78 112 60 124C42 112 22 92 22 62V28C22 22 40 16 60 12Z'],
  badge: ['Crenel', 'M20 28L33 18L46 28L60 18L74 28L87 18L100 28V70C100 96 82 112 60 122C38 112 20 96 20 70Z'],
  banner: ['Banner', 'M24 14H96V122L60 102L24 122Z'],
  roundel: ['Roundel', 'M60 22A46 46 0 1 1 59.99 22Z'],
  hexagon: ['Hexagon', 'M60 16L102 40V92L60 118L18 92V40Z'],
  diamond: ['Diamond', 'M60 12L106 68L60 124L14 68Z'],
  octagon: ['Octagon', 'M41 20H79L102 43V93L79 116H41L18 93V43Z'],
  pentagon: ['Pentagon', 'M60 14L104 46L87 118H33L16 46Z'],
  tile: ['Tile', 'M38 20H82Q100 20 100 38V98Q100 116 82 116H38Q20 116 20 98V38Q20 20 38 20Z'],
  drop: ['Drop', 'M60 12C88 40 102 60 102 80C102 104 82 120 60 120C38 120 18 104 18 80C18 60 32 40 60 12Z'],
  blade: ['Blade', 'M22 16H98L106 30V76L60 124L14 76V30Z'],
  spade: ['Spade', 'M60 12C70 30 104 44 104 72C104 92 90 104 74 104C68 104 64 102 62 100L68 122H52L58 100C56 102 52 104 46 104C30 104 16 92 16 72C16 44 50 30 60 12Z'],
};

export const PATTERNS = {
  solid: 'Solid', split: 'Split', bend: 'Diagonal', chevron: 'Chevron', quarter: 'Quartered', band: 'Band',
  pale: 'Pale', stripes: 'Stripes', saltire: 'Saltire', fade: 'Fade', burst: 'Sunburst', ring: 'Inner ring',
};

export const ORNAMENTS = {
  none: 'None', wings: 'Wings', laurels: 'Laurels', lightning: 'Lightning', crown: 'Crown', chakra: 'Chakra',
  rays: 'Rays', flames: 'Flames', stars: 'Stars', bats: 'Crossed bats', swords: 'Crossed swords', tridents: 'Tridents',
};
export const BORDERS = { none: 'None', thin: 'Thin', double: 'Double', gold: 'Gold' };

const use = (id, x, y, w, h, fill, extra = '') => html`<use href=${`#gi-${id}`} x=${x} y=${y} width=${w} height=${h} fill=${fill} transform=${extra || undefined} />`;

function pattern(p, c1, c2, id) {
  const R = (x, y, w, h, f) => html`<rect x=${x} y=${y} width=${w} height=${h} fill=${f} />`;
  const P = (d, f) => html`<path d=${d} fill=${f} />`;
  switch (p) {
    case 'split': return [R(0, 0, 120, 132, c1), R(60, 0, 60, 132, c2)];
    case 'bend': return [R(0, 0, 120, 132, c1), P('M0 0H40L120 92V132H80L0 40Z', c2)];
    case 'chevron': return [R(0, 0, 120, 132, c1), P('M0 70L60 34L120 70V96L60 60L0 96Z', c2)];
    case 'quarter': return [R(0, 0, 120, 132, c1), R(60, 0, 60, 66, c2), R(0, 66, 60, 66, c2)];
    case 'band': return [R(0, 0, 120, 132, c1), R(0, 52, 120, 28, c2)];
    case 'pale': return [R(0, 0, 120, 132, c1), R(46, 0, 28, 132, c2)];
    case 'stripes': return [R(0, 0, 120, 132, c1), R(30, 0, 14, 132, c2), R(53, 0, 14, 132, c2), R(76, 0, 14, 132, c2)];
    case 'saltire': return [R(0, 0, 120, 132, c1), P('M0 0H18L120 114V132H102L0 18Z', c2), P('M120 0H102L0 114V132H18L120 18Z', c2)];
    case 'fade': return [html`<defs><linearGradient id=${`${id}g`} x1="0" y1="0" x2="0.4" y2="1"><stop offset="0" stop-color=${c1} /><stop offset="1" stop-color=${c2} /></linearGradient></defs>`, R(0, 0, 120, 132, `url(#${id}g)`)];
    case 'burst': {
      const rays = [];
      for (let i = 0; i < 16; i += 2) {
        const a1 = (i / 16) * Math.PI * 2, a2 = ((i + 1) / 16) * Math.PI * 2;
        rays.push(P(`M60 68L${60 + 140 * Math.cos(a1)} ${68 + 140 * Math.sin(a1)}L${60 + 140 * Math.cos(a2)} ${68 + 140 * Math.sin(a2)}Z`, c2));
      }
      return [R(0, 0, 120, 132, c1), ...rays];
    }
    case 'ring': return [R(0, 0, 120, 132, c2), html`<circle cx="60" cy="68" r="34" fill=${c1} />`];
    default: return [R(0, 0, 120, 132, c1)];
  }
}

function ornament(o, oc, back) {
  // Drawn in the 160 x 150 crest box; the shield sits at (20, 8).
  const gold = oc;
  if (back) {
    switch (o) {
      case 'wings': return [use('feathered-wing', 0, 22, 74, 74, gold, 'translate(74 0) scale(-1 1)'), use('feathered-wing', 86, 22, 74, 74, gold)];
      case 'laurels': return [use('laurels', 4, 4, 152, 152, gold)];
      case 'chakra': return [use('chakram', 6, 0, 148, 148, gold)];
      case 'rays': {
        const out = [];
        for (let i = 0; i < 24; i++) {
          const a = (i / 24) * Math.PI * 2, b = a + Math.PI / 48;
          out.push(html`<path d=${`M80 76L${80 + 90 * Math.cos(a)} ${76 + 90 * Math.sin(a)}L${80 + 90 * Math.cos(b)} ${76 + 90 * Math.sin(b)}Z`} fill=${gold} opacity="0.55" />`);
        }
        return out;
      }
      case 'flames': return [use('flame', 18, -10, 124, 124, gold)];
      case 'bats': return [use('cricket-bat', 20, 16, 120, 120, gold), use('cricket-bat', 20, 16, 120, 120, gold, 'translate(160 0) scale(-1 1)')];
      case 'swords': return [use('crossed-swords', 10, 6, 140, 140, gold)];
      default: return [];
    }
  }
  switch (o) {
    case 'lightning': return [use('power-lightning', -2, 40, 40, 64, gold), use('power-lightning', 122, 40, 40, 64, gold, 'translate(284 0) scale(-1 1)')];
    case 'crown': return [use('crown', 56, -6, 48, 30, gold)];
    case 'stars': return [use('polar-star', 46, -2, 18, 18, gold), use('polar-star', 70, -6, 20, 20, gold), use('polar-star', 96, -2, 18, 18, gold)];
    case 'tridents': return [use('trident', -6, 30, 44, 92, gold), use('trident', 122, 30, 44, 92, gold, 'translate(282 0) scale(-1 1)')];
    default: return [];
  }
}

let serial = 0;
export function Crest({ spec, size = 40, title }) {
  const id = useMemo(() => `cr${++serial}`, []);
  const s = spec || PRESETS[0].spec;
  const [c1, c2, c3] = s.c || ['#1f4fd1', '#f2b705', '#f6f4ef'];
  const shield = (SHIELDS[s.s] || SHIELDS.heater)[1];
  const oc = s.oc || '#f2b705';
  const border = s.b || 'thin';
  const stroke = border === 'gold' ? `url(#${id}gold)` : c3;
  return html`<svg class="crest" viewBox="0 0 160 150" width=${size} height=${size * 150 / 160} role="img" aria-label=${title || 'Team crest'}>
    <defs>
      <clipPath id=${`${id}c`}><path d=${shield} /></clipPath>
      <linearGradient id=${`${id}gold`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe08a" /><stop offset="0.5" stop-color="#e0a210" /><stop offset="1" stop-color="#8a5a00" /></linearGradient>
      <linearGradient id=${`${id}sheen`} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0.28" /><stop offset="0.45" stop-color="#fff" stop-opacity="0" /></linearGradient>
    </defs>
    ${ornament(s.o, oc, true)}
    <g transform="translate(20 8)">
      <g clip-path=${`url(#${id}c)`}>${pattern(s.p, c1, c2, id)}<rect width="120" height="66" fill=${`url(#${id}sheen)`} /></g>
      ${border !== 'none' && html`<path d=${shield} fill="none" stroke=${stroke} stroke-width=${border === 'thin' ? 3 : 5} stroke-linejoin="round" />`}
      ${border === 'double' && html`<path d=${shield} fill="none" stroke=${c3} stroke-width="1.5" transform="translate(60 68) scale(0.86) translate(-60 -68)" />`}
      ${use(s.e || 'lion', 30, 36, 60, 60, s.ec || c3)}
    </g>
    ${ornament(s.o, oc, false)}
  </svg>`;
}

// ---------------------------------------------------------------- presets

const C = Object.fromEntries(COLOURS.map(([n, h]) => [n.toLowerCase().replace(' ', '_'), h]));
// [name, emblem, shield, pattern, [field, second, trim], emblem colour, ornament, ornament colour, border, tags]
const LIST = [
  ['Royal Lions', 'lion', 'heater', 'split', [C.midnight, C.royal_blue, C.gold], C.gold, 'crown', C.gold, 'gold', 'lion king royal'],
  ['Desert Lions', 'lion', 'badge', 'fade', [C.saffron, C.maroon, C.white], C.white, 'rays', C.gold, 'thin', 'lion sand'],
  ['Bengal Tigers', 'tiger-head', 'kite', 'stripes', [C.orange, C.black, C.white], C.white, 'none', C.gold, 'double', 'tiger'],
  ['Storm Tigers', 'tiger', 'blade', 'bend', [C.black, C.orange, C.yellow], C.yellow, 'lightning', C.yellow, 'thin', 'tiger lightning'],
  ['Sabre Kings', 'saber-toothed-cat-head', 'octagon', 'chevron', [C.charcoal, C.silver, C.gold], C.gold, 'stars', C.gold, 'gold', 'cat sabre'],
  ['Night Lynx', 'lynx-head', 'roundel', 'ring', [C.purple, C.midnight, C.silver], C.silver, 'none', C.silver, 'thin', 'lynx cat'],
  ['Iron Wolves', 'wolf-head', 'blade', 'solid', [C.charcoal, C.silver, C.silver], C.silver, 'swords', C.silver, 'double', 'wolf'],
  ['Moon Howlers', 'wolf-howl', 'roundel', 'fade', [C.midnight, C.violet, C.white], C.white, 'stars', C.silver, 'thin', 'wolf moon'],
  ['Dire Pack', 'direwolf', 'hexagon', 'band', [C.black, C.crimson, C.white], C.white, 'none', C.gold, 'thin', 'wolf'],
  ['Red Foxes', 'fox-head', 'drop', 'split', [C.orange, C.white, C.black], C.black, 'none', C.gold, 'thin', 'fox'],
  ['Grizzlies', 'bear-head', 'tile', 'solid', [C.bronze, C.maroon, C.gold], C.gold, 'none', C.gold, 'gold', 'bear'],
  ['Silverbacks', 'gorilla', 'pentagon', 'quarter', [C.black, C.charcoal, C.lime], C.lime, 'none', C.lime, 'thin', 'gorilla ape'],
  ['Tusk Boars', 'boar', 'badge', 'chevron', [C.olive, C.bronze, C.white], C.white, 'none', C.gold, 'double', 'boar'],
  ['Highland Stags', 'stag-head', 'kite', 'fade', [C.emerald, C.midnight, C.gold], C.gold, 'laurels', C.gold, 'gold', 'stag deer'],
  ['Thunder Bulls', 'bull', 'heater', 'band', [C.red, C.black, C.white], C.white, 'lightning', C.yellow, 'thin', 'bull'],
  ['Charging Bulls', 'charging-bull', 'banner', 'bend', [C.crimson, C.gold, C.white], C.white, 'flames', C.saffron, 'thin', 'bull'],
  ['Prairie Bison', 'bison', 'tile', 'pale', [C.bronze, C.charcoal, C.white], C.white, 'none', C.gold, 'thin', 'bison'],
  ['Elephant Guard', 'elephant-head', 'roundel', 'burst', [C.royal_blue, C.sky, C.gold], C.gold, 'chakra', C.gold, 'gold', 'elephant'],
  ['Tuskers', 'elephant', 'octagon', 'fade', [C.teal, C.midnight, C.white], C.white, 'none', C.silver, 'double', 'elephant'],
  ['Wild Stallions', 'horse-head', 'heater', 'split', [C.maroon, C.gold, C.white], C.white, 'wings', C.gold, 'gold', 'horse'],
  ['Black Ravens', 'raven', 'blade', 'solid', [C.black, C.purple, C.silver], C.silver, 'stars', C.silver, 'thin', 'raven crow bird'],
  ['Diving Crows', 'crow-dive', 'kite', 'bend', [C.charcoal, C.crimson, C.white], C.white, 'none', C.gold, 'thin', 'crow bird'],
  ['Golden Eagles', 'eagle-head', 'heater', 'fade', [C.royal_blue, C.midnight, C.gold], C.gold, 'wings', C.gold, 'gold', 'eagle bird'],
  ['Imperial Eagles', 'eagle-emblem', 'badge', 'quarter', [C.red, C.gold, C.white], C.black, 'crown', C.gold, 'gold', 'eagle bird royal'],
  ['Sky Hawks', 'hawk-emblem', 'pentagon', 'chevron', [C.sky, C.white, C.midnight], C.midnight, 'none', C.gold, 'thin', 'hawk bird'],
  ['Moon Falcons', 'falcon-moon', 'roundel', 'ring', [C.midnight, C.teal, C.white], C.white, 'stars', C.yellow, 'thin', 'falcon bird moon'],
  ['Fighting Roosters', 'rooster', 'drop', 'split', [C.red, C.yellow, C.black], C.black, 'none', C.gold, 'thin', 'rooster bird'],
  ['Wise Owls', 'owl', 'hexagon', 'fade', [C.purple, C.midnight, C.gold], C.gold, 'laurels', C.gold, 'gold', 'owl bird'],
  ['Barn Owls', 'barn-owl', 'tile', 'band', [C.bronze, C.white, C.white], C.white, 'none', C.gold, 'thin', 'owl bird'],
  ['Deep Sharks', 'shark-jaws', 'blade', 'fade', [C.teal, C.midnight, C.white], C.white, 'none', C.silver, 'double', 'shark sea'],
  ['Fin Strikers', 'shark-fin', 'roundel', 'band', [C.sky, C.royal_blue, C.white], C.white, 'lightning', C.yellow, 'thin', 'shark sea'],
  ['Bay Dolphins', 'dolphin', 'drop', 'fade', [C.turquoise, C.royal_blue, C.white], C.white, 'none', C.gold, 'thin', 'dolphin sea'],
  ['Krakens', 'octopus', 'octagon', 'solid', [C.purple, C.teal, C.lime], C.lime, 'none', C.gold, 'thin', 'octopus sea'],
  ['Tidal Wave', 'big-wave', 'roundel', 'split', [C.royal_blue, C.sky, C.white], C.white, 'none', C.silver, 'double', 'wave sea'],
  ['Cobras', 'cobra', 'kite', 'chevron', [C.emerald, C.black, C.gold], C.gold, 'none', C.gold, 'gold', 'cobra snake'],
  ['Vipers', 'snake', 'hexagon', 'saltire', [C.black, C.lime, C.lime], C.lime, 'none', C.lime, 'thin', 'snake viper'],
  ['Scorpions', 'scorpion', 'blade', 'bend', [C.maroon, C.saffron, C.yellow], C.yellow, 'flames', C.orange, 'thin', 'scorpion'],
  ['Killer Bees', 'bee', 'hexagon', 'stripes', [C.yellow, C.black, C.black], C.black, 'none', C.gold, 'thin', 'bee'],
  ['Golden Scarabs', 'scarab-beetle', 'octagon', 'fade', [C.teal, C.midnight, C.gold], C.gold, 'rays', C.gold, 'gold', 'scarab beetle'],
  ['Fire Dragons', 'dragon-head', 'heater', 'fade', [C.red, C.maroon, C.gold], C.gold, 'flames', C.saffron, 'gold', 'dragon fire'],
  ['Spiked Dragons', 'spiked-dragon-head', 'blade', 'chevron', [C.emerald, C.black, C.lime], C.lime, 'none', C.lime, 'double', 'dragon'],
  ['Hydras', 'hydra', 'pentagon', 'split', [C.teal, C.purple, C.white], C.white, 'none', C.gold, 'thin', 'hydra'],
  ['Griffins', 'griffin-symbol', 'badge', 'quarter', [C.midnight, C.gold, C.white], C.white, 'crown', C.gold, 'gold', 'griffin'],
  ['Pegasus', 'pegasus', 'roundel', 'burst', [C.sky, C.white, C.royal_blue], C.royal_blue, 'stars', C.gold, 'thin', 'pegasus horse'],
  ['Unicorns', 'unicorn', 'drop', 'fade', [C.pink, C.violet, C.white], C.white, 'stars', C.gold, 'thin', 'unicorn'],
  ['Night Wings', 'batwing-emblem', 'blade', 'solid', [C.black, C.charcoal, C.crimson], C.crimson, 'none', C.gold, 'thin', 'bat wings'],
  ['Steel Wings', 'steelwing-emblem', 'heater', 'band', [C.charcoal, C.silver, C.sky], C.sky, 'none', C.silver, 'double', 'wings steel'],
  ['Crown Kings', 'crown', 'heater', 'quarter', [C.purple, C.gold, C.white], C.gold, 'laurels', C.gold, 'gold', 'crown king royal'],
  ['Imperials', 'imperial-crown', 'octagon', 'fade', [C.maroon, C.crimson, C.gold], C.gold, 'rays', C.gold, 'gold', 'crown royal'],
  ['Spiked Crowns', 'sharp-crown', 'banner', 'pale', [C.black, C.gold, C.gold], C.gold, 'none', C.gold, 'thin', 'crown'],
  ['Sea Kings', 'trident', 'kite', 'fade', [C.royal_blue, C.teal, C.gold], C.gold, 'stars', C.gold, 'gold', 'trident sea'],
  ['Fire Tridents', 'flaming-trident', 'blade', 'bend', [C.black, C.red, C.saffron], C.saffron, 'none', C.gold, 'thin', 'trident fire'],
  ['Crossed Blades', 'crossed-swords', 'badge', 'chevron', [C.crimson, C.black, C.silver], C.silver, 'none', C.gold, 'double', 'swords'],
  ['Knights', 'broadsword', 'heater', 'saltire', [C.royal_blue, C.white, C.gold], C.gold, 'crown', C.gold, 'gold', 'sword knight'],
  ['Thunder Hammers', 'thor-hammer', 'hexagon', 'fade', [C.midnight, C.sky, C.white], C.white, 'lightning', C.yellow, 'thin', 'hammer thunder'],
  ['Axe Men', 'crossed-axes', 'pentagon', 'band', [C.olive, C.black, C.white], C.white, 'none', C.gold, 'thin', 'axe'],
  ['Spearmen', 'spears', 'banner', 'split', [C.bronze, C.maroon, C.gold], C.gold, 'none', C.gold, 'gold', 'spear'],
  ['Spartans', 'spartan-helmet', 'roundel', 'ring', [C.crimson, C.bronze, C.gold], C.gold, 'laurels', C.gold, 'gold', 'spartan helmet warrior'],
  ['Samurai', 'samurai-helmet', 'octagon', 'solid', [C.red, C.black, C.white], C.white, 'none', C.gold, 'double', 'samurai helmet warrior'],
  ['Iron Fists', 'mailed-fist', 'blade', 'pale', [C.charcoal, C.orange, C.white], C.white, 'lightning', C.orange, 'thin', 'fist'],
  ['Torchbearers', 'torch', 'drop', 'fade', [C.saffron, C.crimson, C.white], C.white, 'rays', C.yellow, 'thin', 'torch fire'],
  ['Suns', 'heraldic-sun', 'roundel', 'burst', [C.saffron, C.yellow, C.maroon], C.maroon, 'none', C.gold, 'gold', 'sun'],
  ['Sunrisers', 'sun', 'heater', 'fade', [C.orange, C.red, C.yellow], C.yellow, 'rays', C.yellow, 'thin', 'sun'],
  ['Thunderbolts', 'heavy-lightning', 'blade', 'bend', [C.midnight, C.royal_blue, C.yellow], C.yellow, 'none', C.gold, 'thin', 'lightning thunder'],
  ['Lightning', 'power-lightning', 'hexagon', 'split', [C.black, C.yellow, C.yellow], C.white, 'none', C.gold, 'thin', 'lightning'],
  ['Blaze', 'flame', 'drop', 'fade', [C.red, C.saffron, C.yellow], C.yellow, 'none', C.gold, 'thin', 'flame fire'],
  ['Inferno', 'fire', 'kite', 'chevron', [C.black, C.orange, C.yellow], C.yellow, 'flames', C.orange, 'thin', 'fire'],
  ['Cyclones', 'tornado', 'roundel', 'ring', [C.charcoal, C.sky, C.white], C.white, 'none', C.silver, 'double', 'tornado storm'],
  ['North Stars', 'polar-star', 'pentagon', 'fade', [C.midnight, C.royal_blue, C.white], C.white, 'stars', C.silver, 'thin', 'star'],
  ['Shuriken', 'ninja-star', 'octagon', 'saltire', [C.black, C.red, C.white], C.white, 'none', C.gold, 'thin', 'star ninja'],
  ['Chakra', 'chakram', 'roundel', 'burst', [C.royal_blue, C.midnight, C.saffron], C.saffron, 'none', C.gold, 'gold', 'chakra wheel'],
  ['Lotus', 'lotus-flower', 'drop', 'fade', [C.magenta, C.purple, C.white], C.white, 'none', C.gold, 'thin', 'lotus flower'],
  ['Featherweights', 'feather', 'kite', 'pale', [C.teal, C.white, C.gold], C.gold, 'none', C.gold, 'thin', 'feather'],
  ['Anchors', 'anchor', 'heater', 'band', [C.midnight, C.white, C.white], C.white, 'none', C.gold, 'double', 'anchor sea'],
  ['Willow Men', 'cricket-bat', 'tile', 'fade', [C.emerald, C.midnight, C.white], C.white, 'stars', C.gold, 'thin', 'bat cricket'],
  ['Champions', 'trophy-cup', 'heater', 'fade', [C.midnight, C.purple, C.gold], C.gold, 'laurels', C.gold, 'gold', 'trophy cricket'],
  ['Crimson Lions', 'lion', 'blade', 'solid', [C.crimson, C.black, C.white], C.white, 'flames', C.saffron, 'thin', 'lion'],
  ['Emerald Tigers', 'tiger-head', 'roundel', 'burst', [C.emerald, C.teal, C.gold], C.gold, 'none', C.gold, 'gold', 'tiger'],
  ['Pink Panthers', 'saber-toothed-cat-head', 'drop', 'fade', [C.pink, C.magenta, C.white], C.white, 'none', C.gold, 'thin', 'cat panther'],
  ['Violet Wolves', 'wolf-head', 'kite', 'split', [C.violet, C.midnight, C.white], C.white, 'chakra', C.silver, 'thin', 'wolf'],
  ['Saffron Eagles', 'eagle-emblem', 'roundel', 'fade', [C.saffron, C.orange, C.midnight], C.midnight, 'rays', C.yellow, 'thin', 'eagle bird'],
  ['Teal Hawks', 'hawk-emblem', 'heater', 'quarter', [C.teal, C.midnight, C.white], C.white, 'wings', C.silver, 'double', 'hawk bird'],
  ['Silver Sharks', 'shark-jaws', 'octagon', 'band', [C.silver, C.charcoal, C.black], C.black, 'none', C.gold, 'thin', 'shark sea'],
  ['Lime Vipers', 'cobra', 'blade', 'fade', [C.lime, C.emerald, C.black], C.black, 'lightning', C.yellow, 'thin', 'cobra snake'],
  ['Midnight Dragons', 'dragon-head', 'octagon', 'ring', [C.midnight, C.purple, C.sky], C.sky, 'stars', C.silver, 'double', 'dragon'],
  ['Magenta Phoenix', 'eagle-head', 'drop', 'fade', [C.magenta, C.saffron, C.yellow], C.yellow, 'flames', C.saffron, 'thin', 'phoenix bird fire'],
  ['Maroon Knights', 'spartan-helmet', 'heater', 'chevron', [C.maroon, C.gold, C.white], C.white, 'swords', C.gold, 'gold', 'knight helmet'],
  ['Blue Thunder', 'heavy-lightning', 'roundel', 'burst', [C.royal_blue, C.sky, C.white], C.white, 'none', C.gold, 'thin', 'lightning'],
  ['Golden Bats', 'cricket-bat', 'heater', 'split', [C.midnight, C.royal_blue, C.gold], C.gold, 'bats', C.gold, 'gold', 'cricket bat'],
  ['Orange Army', 'sun', 'blade', 'solid', [C.orange, C.black, C.black], C.black, 'none', C.gold, 'thin', 'sun orange'],
  ['Purple Reign', 'imperial-crown', 'roundel', 'fade', [C.purple, C.violet, C.gold], C.gold, 'laurels', C.gold, 'gold', 'crown purple'],
  ['Yellow Thunder', 'bull', 'kite', 'fade', [C.yellow, C.saffron, C.royal_blue], C.royal_blue, 'lightning', C.royal_blue, 'thin', 'bull'],
  ['Red Storm', 'tornado', 'blade', 'bend', [C.red, C.black, C.white], C.white, 'none', C.gold, 'thin', 'tornado storm'],
  ['Teal Titans', 'mailed-fist', 'octagon', 'fade', [C.teal, C.midnight, C.gold], C.gold, 'tridents', C.gold, 'gold', 'fist titan'],
];

export const PRESETS = LIST.map(([name, e, s, p, c, ec, o, oc, b, tags], i) => ({
  id: `p${i + 1}`, name, tags, spec: { s, p, c, e, ec, o, oc, b },
}));

// A crest for any franchise without one: a preset picked from its name, in its colours.
export function fallbackSpec(f) {
  let h = 0;
  for (const ch of f.name || f.id || '') h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const base = PRESETS[h % PRESETS.length].spec;
  const [a, b] = f.colours || [base.c[0], base.c[1]];
  return { ...base, c: [a, b, base.c[2]] };
}

export function validSpec(spec) {
  return spec && SHIELDS[spec.s] && PATTERNS[spec.p] && ORNAMENTS[spec.o] && BORDERS[spec.b]
    && ICONS.some(i => i.id === spec.e) && Array.isArray(spec.c) && spec.c.length === 3;
}
export { HEX };
