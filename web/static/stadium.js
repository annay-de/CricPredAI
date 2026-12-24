// The landing: a night match at a full stadium, rendered live with three.js
// and seen through fluted frosted glass. The glass is a post-process pass:
// the scene renders small, is blurred through its mipmaps and bent per rib,
// so the blur costs almost nothing. Animates at most 30 frames a second,
// only while the landing is on screen and the page is visible; one still
// frame for reduced motion or software-only graphics.
import * as THREE from '/static/vendor/three.module.min.js';

const CLEAR = location.search.includes('stadium=clear');  // tuning: no glass
const BLUE = new THREE.Color('#2a4c9e'), NAVY = new THREE.Color('#0d1124'), GOLD = new THREE.Color('#f6bb02'), RED = new THREE.Color('#bd1b1f');

function radialTexture(stops) {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d'), grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  stops.forEach(([o, col]) => grad.addColorStop(o, col));
  g.fillStyle = grad; g.fillRect(0, 0, 128, 128);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

function lampTexture() {
  const c = document.createElement('canvas'); c.width = 128; c.height = 80;
  const g = c.getContext('2d'); g.fillStyle = '#20242e'; g.fillRect(0, 0, 128, 80);
  for (let r = 0; r < 5; r++) for (let k = 0; k < 8; k++) {
    const x = 9 + k * 15.5, y = 9 + r * 15.5, grad = g.createRadialGradient(x, y, 0, x, y, 7);
    grad.addColorStop(0, '#ffffff'); grad.addColorStop(0.6, '#fff4dc'); grad.addColorStop(1, 'rgba(255,240,210,0)');
    g.fillStyle = grad; g.beginPath(); g.arc(x, y, 7, 0, 7); g.fill();
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

function buildScene() {
  const scene = new THREE.Scene();
  scene.fog = new THREE.FogExp2(0x10131f, 0.0032);

  // sky: near black above, blue in the middle, a red haze at the rim
  scene.add(new THREE.Mesh(new THREE.SphereGeometry(900, 32, 16), new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    vertexShader: 'varying vec3 v; void main(){ v = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `varying vec3 v;
      float h(vec3 p){ return fract(sin(dot(p, vec3(12.9898, 78.233, 37.719))) * 43758.5453); }
      void main(){
        float y = clamp(v.y, 0.0, 1.0);
        vec3 col = mix(vec3(0.07, 0.12, 0.30), vec3(0.02, 0.022, 0.035), pow(y, 0.45));
        col += vec3(0.30, 0.04, 0.05) * exp(-y * 9.0);
        vec3 cell = floor(v * 260.0);
        float s = step(0.9965, h(cell)) * smoothstep(0.15, 0.6, y);
        gl_FragColor = vec4(col + s * 0.55, 1.0);
      }`,
  })));

  // outfield: mowing stripes, brighter where the lights meet, darker at the rope
  const ground = new THREE.Mesh(new THREE.CircleGeometry(80, 96), new THREE.ShaderMaterial({
    fog: true, uniforms: THREE.UniformsUtils.merge([THREE.UniformsLib.fog]),
    vertexShader: `varying vec2 p; #include <fog_pars_vertex>
      void main(){ p = position.xy; vec4 mvPosition = modelViewMatrix * vec4(position, 1.0); gl_Position = projectionMatrix * mvPosition; #include <fog_vertex> }`.replace(/#include <(\w+)>/g, '\n#include <$1>\n'),
    fragmentShader: `varying vec2 p; #include <fog_pars_fragment>
      void main(){
        float r = length(p);
        float stripe = step(0.5, fract(p.x / 7.0));
        vec3 col = mix(vec3(0.10, 0.36, 0.14), vec3(0.13, 0.44, 0.17), stripe);
        col *= 0.55 + 0.75 * exp(-r * r / 3400.0);
        // the pitch and its creases
        vec2 a = abs(p);
        if (a.x < 1.6 && a.y < 11.0) { col = vec3(0.62, 0.52, 0.34) * (0.95 + 0.1 * fract(sin(p.y * 13.0) * 99.0)); }
        if (a.x < 1.9 && abs(a.y - 8.8) < 0.06) col = vec3(0.95);
        if (abs(a.x - 1.32) < 0.05 && a.y > 8.8 && a.y < 10.1) col = vec3(0.95);
        // the inner circle, faint
        if (abs(r - 27.0) < 0.12) col = mix(col, vec3(0.9), 0.35);
        col *= smoothstep(81.0, 66.0, r) * 0.5 + 0.5;
        gl_FragColor = vec4(col, 1.0);
        #include <fog_fragment>
      }`.replace(/#include <(\w+)>/g, '\n#include <$1>\n'),
  }));
  ground.rotation.x = -Math.PI / 2;
  scene.add(ground);

  // boundary rope
  const rope = new THREE.Mesh(new THREE.TorusGeometry(70, 0.22, 6, 160), new THREE.MeshBasicMaterial({ color: 0xf4eedd }));
  rope.rotation.x = Math.PI / 2; rope.position.y = 0.2; scene.add(rope);

  // LED boards: bands of royal blue and gold sweeping round the ground
  const boards = new THREE.Mesh(new THREE.CylinderGeometry(75, 75, 1.4, 180, 1, true), new THREE.ShaderMaterial({
    uniforms: { t: { value: 0 } }, side: THREE.DoubleSide,
    vertexShader: 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `uniform float t; varying vec2 vUv;
      void main(){
        float x = fract(vUv.x * 14.0 - t * 0.08);
        vec3 blue = vec3(0.16, 0.30, 0.62), gold = vec3(0.74, 0.11, 0.12), white = vec3(0.86, 0.82, 0.78);
        vec3 col = x < 0.55 ? blue : (x < 0.9 ? gold : white);
        col *= 1.1 + 0.25 * sin(vUv.x * 600.0);
        gl_FragColor = vec4(col * 1.25, 1.0);
      }`,
  }));
  boards.position.y = 0.8; scene.add(boards);

  // the bowl: lower and upper tiers with a concourse between, a roof above
  const profile = [[76, 0], [76, 1.6], [79, 2.2], [103, 21], [105, 21.5], [105, 25], [108, 26], [131, 47], [133, 48], [133, 40], [76, -1]]
    .map(([r, y]) => new THREE.Vector2(r, y));
  const standMat = new THREE.MeshStandardMaterial({ color: 0x15161d, roughness: 0.9, metalness: 0.0, side: THREE.DoubleSide });
  scene.add(new THREE.Mesh(new THREE.LatheGeometry(profile, 160), standMat));
  const roof = new THREE.Mesh(new THREE.LatheGeometry([[126, 58], [142, 61], [142, 62], [126, 59]].map(([r, y]) => new THREE.Vector2(r, y)), 160),
    new THREE.MeshStandardMaterial({ color: 0x0c0d14, roughness: 0.6, side: THREE.DoubleSide }));
  scene.add(roof);
  const roofLights = new THREE.Mesh(new THREE.TorusGeometry(127, 0.35, 4, 200), new THREE.MeshBasicMaterial({ color: 0xfff1d6 }));
  roofLights.rotation.x = Math.PI / 2; roofLights.position.y = 57.6; scene.add(roofLights);

  // the crowd: a point on every seat, mostly blue, some gold and white, phone flashes
  const N = 52000, pos = new Float32Array(N * 3), col = new Float32Array(N * 3), seed = new Float32Array(N);
  const palette = [[BLUE, 0.42], [RED, 0.24], [NAVY.clone().lerp(BLUE, 0.5), 0.12], [GOLD, 0.1], [new THREE.Color('#dad2c8'), 0.12]];
  for (let i = 0; i < N; i++) {
    const upper = Math.random() < 0.48;
    const k = Math.random();
    const r = upper ? 108 + k * 23 : 79 + k * 24;
    const y = upper ? 26 + k * 21 : 2.2 + k * 18.8;
    const a = Math.random() * Math.PI * 2;
    pos.set([Math.cos(a) * r, y + 0.5, Math.sin(a) * r], i * 3);
    let pick = Math.random(), c = palette[0][0];
    for (const [cc, w] of palette) { if (pick < w) { c = cc; break; } pick -= w; }
    const dim = 0.8 + Math.random() * 0.5;
    col.set([c.r * dim, c.g * dim, c.b * dim], i * 3);
    seed[i] = Math.random();
  }
  const crowdGeo = new THREE.BufferGeometry();
  crowdGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  crowdGeo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  crowdGeo.setAttribute('seed', new THREE.BufferAttribute(seed, 1));
  const crowdMat = new THREE.ShaderMaterial({
    uniforms: { t: { value: 0 }, scale: { value: 300 } }, transparent: true, depthWrite: false,
    vertexShader: `attribute vec3 color; attribute float seed; uniform float t; uniform float scale; varying vec3 c; varying float flash;
      void main(){
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        float wave = 0.5 + 0.5 * sin(atan(position.z, position.x) * 3.0 - t * 0.9);
        flash = step(0.985, fract(seed * 97.0 + floor(t * 1.7 + seed * 13.0) * 0.618));
        c = color * (0.75 + 0.45 * wave);
        gl_PointSize = clamp(scale * (1.0 + 0.8 * flash) / -mv.z, 1.2, 4.5);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `varying vec3 c; varying float flash;
      void main(){ float d = length(gl_PointCoord - 0.5); if (d > 0.5) discard; gl_FragColor = vec4(mix(c, vec3(1.0), flash), 1.0 - smoothstep(0.3, 0.5, d)); }`,
  });
  const crowd = new THREE.Points(crowdGeo, crowdMat);
  scene.add(crowd);

  // floodlight towers: masts, lamp heads, glow and light falling onto the ground
  const glowTex = radialTexture([[0, 'rgba(255,255,255,1)'], [0.12, 'rgba(255,246,226,0.85)'], [0.35, 'rgba(255,226,190,0.22)'], [1, 'rgba(255,210,170,0)']]);
  const lampTex = lampTexture();
  const mastMat = new THREE.MeshStandardMaterial({ color: 0x1a1d2a, roughness: 0.7 });
  const coneMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: 'varying float v; void main(){ v = uv.y; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: 'varying float v; void main(){ gl_FragColor = vec4(vec3(1.0, 0.93, 0.82) * 0.06 * pow(v, 1.6), 1.0); }',
  });
  const towers = [];
  for (let k = 0; k < 6; k++) {
    const a = (k / 6) * Math.PI * 2 + Math.PI / 6, R = 146, H = 92;
    const x = Math.cos(a) * R, z = Math.sin(a) * R;
    const mast = new THREE.Mesh(new THREE.CylinderGeometry(0.9, 1.8, H, 8), mastMat);
    mast.position.set(x, H / 2, z); scene.add(mast);
    const head = new THREE.Mesh(new THREE.PlaneGeometry(16, 10), new THREE.MeshBasicMaterial({ map: lampTex, side: THREE.DoubleSide }));
    head.position.set(x, H + 4, z); head.lookAt(0, 0, 0); scene.add(head);
    const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, fog: false }));
    glow.position.copy(head.position); glow.scale.set(95, 95, 1); scene.add(glow);
    const len = Math.hypot(R, H);
    const cone = new THREE.Mesh(new THREE.CylinderGeometry(1, 34, len, 24, 1, true), coneMat);
    cone.geometry.translate(0, -len / 2, 0);
    cone.position.copy(head.position);
    cone.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), new THREE.Vector3(-x, -H - 4, -z).normalize());
    scene.add(cone);
    const spot = new THREE.SpotLight(0xfff1dc, 2.2, 0, 0.5, 0.6, 0);
    spot.position.copy(head.position); spot.target.position.set(-x * 0.3, 0, -z * 0.3);
    scene.add(spot, spot.target);
    towers.push({ glow, phase: k * 0.9 });
  }
  scene.add(new THREE.HemisphereLight(0x5e80d6, 0x0a0a10, 0.55));
  scene.add(new THREE.AmbientLight(0x2a3050, 0.35));

  return { scene, boards, crowdMat, towers };
}

const GLASS_VERT = 'varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';
const GLASS_FRAG = `
  uniform sampler2D scene; uniform vec2 px; uniform float rib; uniform float t;
  varying vec2 vUv;
  float h(vec2 p){ return fract(sin(dot(p, vec2(41.3, 289.1))) * 15731.743); }
  void main(){
    vec2 frag = vUv / px;                       // screen pixels
    float local = fract(frag.x / rib);          // position across this rib, 0..1
    float bend = local - 0.5;
    // each rib is a vertical lens: it squeezes and shifts what is behind it
    vec2 uv = vUv + vec2(bend * rib * 0.9 * px.x, bend * bend * 6.0 * px.y);
    // frosting: a soft disc blur (12 taps on a small, bilinear-filtered image)
    vec3 c = texture2D(scene, uv).rgb * 0.16;
    float R = 9.5;
    for (int i = 0; i < 12; i++) {
      float a = float(i) * 0.5236 + h(frag) * 0.5;
      float r = R * (0.45 + 0.55 * fract(float(i) * 0.618));
      c += texture2D(scene, uv + vec2(cos(a), sin(a)) * r * px).rgb * 0.07;
    }
    // light on the rounded face of each rib, a dark seam between ribs
    float face = sin(local * 3.14159);
    c *= 0.80 + 0.30 * face;
    c += vec3(0.75, 0.80, 1.0) * pow(smoothstep(0.70, 0.88, local) * smoothstep(0.98, 0.88, local), 2.0) * 0.10;
    c *= 1.0 - 0.20 * smoothstep(0.06, 0.0, local) - 0.20 * smoothstep(0.94, 1.0, local);
    // fine grain and a cool tint, like etched glass
    c += (h(frag + t) - 0.5) * 0.03;
    c = mix(c, vec3(0.035, 0.035, 0.045), 0.12);
    gl_FragColor = vec4(c, 1.0);
  }`;

export function startStadium(canvas, { onFirstFrame } = {}) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: false, powerPreference: 'high-performance' });
  } catch { return null; }
  const gl = renderer.getContext();
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  const name = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)).toLowerCase() : '';
  const software = /swiftshader|llvmpipe|software|softpipe|microsoft basic/.test(name);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

  renderer.setPixelRatio(1);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;

  const { scene, boards, crowdMat, towers } = buildScene();
  const camera = new THREE.PerspectiveCamera(48, 1, 1, 2000);
  const SCALE = 0.34;  // the glass blurs it anyway
  const target = new THREE.WebGLRenderTarget(2, 2, { type: THREE.HalfFloatType, generateMipmaps: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, samples: 0 });
  target.texture.colorSpace = THREE.LinearSRGBColorSpace;
  const glass = new THREE.ShaderMaterial({
    vertexShader: GLASS_VERT, fragmentShader: GLASS_FRAG, depthTest: false, depthWrite: false,
    uniforms: { scene: { value: target.texture }, px: { value: new THREE.Vector2() }, rib: { value: 28 }, t: { value: 0 } },
  });
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), glass);
  const post = new THREE.Scene(); post.add(quad);
  const postCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);

  function size() {
    const w = canvas.clientWidth || innerWidth, h = canvas.clientHeight || innerHeight;
    renderer.setSize(w, h, false);
    target.setSize(Math.max(2, Math.round(w * SCALE)), Math.max(2, Math.round(h * SCALE)));
    glass.uniforms.px.value.set(1 / w, 1 / h);
    glass.uniforms.rib.value = w < 700 ? 20 : 28;
    camera.aspect = w / h;
    camera.fov = w / h < 0.8 ? 64 : 48;
    camera.updateProjectionMatrix();
    crowdMat.uniforms.scale.value = h * SCALE * 2.4;
  }
  size();

  let pointer = [0, 0], eased = [0, 0];
  addEventListener('pointermove', e => { pointer = [e.clientX / innerWidth - 0.5, e.clientY / innerHeight - 0.5]; }, { passive: true });

  const start = performance.now();
  function render(now) {
    const s = (now - start) / 1000;
    eased = [eased[0] + (pointer[0] - eased[0]) * 0.03, eased[1] + (pointer[1] - eased[1]) * 0.03];
    // high, behind the bowler's arm, drifting slowly round the ground
    const a = Math.PI / 2 + 0.28 * Math.sin(s * 0.04) + eased[0] * 0.10;
    const radius = 84, height = 24 + 3 * Math.sin(s * 0.05) - eased[1] * 5;
    camera.position.set(Math.cos(a) * radius, height, Math.sin(a) * radius);
    camera.lookAt(-Math.cos(a) * 30, 22, -Math.sin(a) * 30);
    boards.material.uniforms.t.value = s;
    crowdMat.uniforms.t.value = s;
    towers.forEach(({ glow, phase }) => { const f = 92 + 4 * Math.sin(s * 0.8 + phase); glow.scale.set(f, f, 1); });
    glass.uniforms.t.value = s % 10;
    if (CLEAR) { renderer.setRenderTarget(null); renderer.render(scene, camera); return; }
    renderer.setRenderTarget(target); renderer.render(scene, camera);
    renderer.setRenderTarget(null); renderer.render(post, postCam);
  }

  let visible = true, raf = 0, last = 0, first = true, frames = 0, slow = 0;
  let still = reduced || software;
  function loop(now) {
    raf = 0;
    if (!visible || document.hidden || scrollY > innerHeight * 1.3) return;   // faded out by then
    if (now - last >= 33 || first) {
      const t0 = performance.now();
      render(now); last = now;
      if (first) { first = false; onFirstFrame && onFirstFrame(); }
      if (frames < 10) { frames++; slow += performance.now() - t0; if (frames === 10 && slow / 10 > 22) still = true; }
      if (still) return;
    }
    raf = requestAnimationFrame(loop);
  }
  const wake = () => { if (!raf && !still) raf = requestAnimationFrame(loop); };
  new IntersectionObserver(entries => { visible = entries.some(e => e.isIntersecting); if (visible) wake(); }).observe(canvas);
  document.addEventListener('visibilitychange', wake);
  addEventListener('scroll', () => { if (scrollY <= innerHeight * 1.3) wake(); }, { passive: true });
  addEventListener('resize', () => { size(); if (still) render(performance.now()); });
  raf = requestAnimationFrame(loop);
  return { render };
}
