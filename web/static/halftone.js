// The site's moving background: void black with an electric-cobalt body
// and a synth-magenta glow, drifting slowly, seen through a halftone dot screen.
// WebGL1, rendered at half resolution, at most 30 frames a second and only
// while the page is visible. Holds a still frame for reduced motion,
// software-only graphics or a slow first few frames; a CSS gradient shows
// where WebGL is missing.

const VERT = `attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }`;

const FRAG = `
precision mediump float;
uniform vec2 res;      // render size in pixels
uniform float t;       // seconds
uniform float cell;    // halftone cell size in render pixels
uniform vec2 ptr;      // pointer, 0..1
uniform float scroll;  // page scroll in screens

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p){
  float v = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++) { v += a * noise(p); p = p * 2.03 + vec2(1.7, 9.2); a *= 0.5; }
  return v;
}

vec3 field(vec2 uv){
  vec2 q = vec2(uv.x * res.x / res.y, uv.y);
  float s = t * 0.035;
  // domain warp: slow folds like the shapes behind the screen
  vec2 w = vec2(fbm(q * 1.3 + vec2(s, -s * 0.6)), fbm(q * 1.3 + vec2(5.2 - s * 0.8, 1.3 + s)));
  float f = fbm(q * 1.6 + 2.2 * w + vec2(0.0, scroll * 0.35));

  // vertical body: dark indigo, blue-violet in the middle, dark again below
  float y = uv.y + 0.06 * sin(t * 0.07);
  vec3 top = vec3(0.024, 0.027, 0.045);   // void black
  vec3 mid = vec3(0.13, 0.19, 0.66);      // electric cobalt, dimmed
  vec3 low = vec3(0.022, 0.024, 0.04);
  vec3 col = mix(low, mid, smoothstep(0.05, 0.55, y));
  col = mix(col, top, smoothstep(0.62, 1.0, y));

  // magenta glow on the left, drifting
  vec2 g = vec2(0.02 + 0.06 * sin(t * 0.05), 0.47 + 0.08 * sin(t * 0.04 + 1.0));
  float glow = exp(-pow(length((uv - g) * vec2(1.25, 2.2)), 2.0) * 2.6);
  col = mix(col, vec3(0.85, 0.16, 0.55), 0.70 * glow);   // synth magenta

  // folds and a soft light following the pointer
  col *= 0.72 + 0.55 * f;
  float near = exp(-pow(length((uv - ptr) * vec2(res.x / res.y, 1.0)), 2.0) * 9.0);
  col += vec3(0.10, 0.13, 0.40) * near;
  // vignette
  vec2 c = uv - 0.5;
  col *= 1.0 - 0.55 * dot(c, c);
  return col;
}

void main(){
  vec2 frag = gl_FragCoord.xy;
  // halftone: sample the field at each cell's centre, draw a dot whose size
  // follows its brightness, lighter than the ground around it
  vec2 id = floor(frag / cell);
  vec2 centre = (id + 0.5) * cell;
  vec3 base = field(frag / res);
  vec3 atCell = field(centre / res);
  float lum = dot(atCell, vec3(0.30, 0.45, 0.25));
  float r = cell * (0.16 + 0.55 * clamp(lum * 1.9, 0.0, 1.0));
  float d = length(frag - centre);
  float dot_ = 1.0 - smoothstep(r - 0.9, r + 0.9, d);
  vec3 col = base * 0.86 + dot_ * (atCell * 0.55 + vec3(0.02, 0.022, 0.04));
  gl_FragColor = vec4(col, 1.0);
}`;

export function startHalftone(canvas) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const gl = canvas.getContext('webgl', { antialias: false, alpha: false, powerPreference: 'low-power' });
  if (!gl) { canvas.remove(); return; }
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  const renderer = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)).toLowerCase() : '';
  const software = /swiftshader|llvmpipe|software|softpipe|microsoft basic/.test(renderer);

  const shader = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, shader(gl.VERTEX_SHADER, VERT));
  gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { canvas.remove(); return; }
  gl.useProgram(prog);
  const buf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, 'p');
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const u = name => gl.getUniformLocation(prog, name);
  const uRes = u('res'), uT = u('t'), uCell = u('cell'), uPtr = u('ptr'), uScroll = u('scroll');

  const SCALE = 0.5;
  function size() {
    const w = Math.max(1, Math.round(innerWidth * SCALE)), h = Math.max(1, Math.round(innerHeight * SCALE));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; gl.viewport(0, 0, w, h); }
    gl.uniform2f(uRes, w, h);
    gl.uniform1f(uCell, Math.max(3, Math.round(7 * SCALE * (innerWidth < 700 ? 0.85 : 1))));
  }
  size();
  addEventListener('resize', () => { size(); if (still) draw(performance.now()); });

  let ptr = [0.35, 0.55], target = [0.35, 0.55];
  addEventListener('pointermove', e => { target = [e.clientX / innerWidth, 1 - e.clientY / innerHeight]; }, { passive: true });

  const start = performance.now();
  let still = reduced || software, last = 0, frames = 0, slow = 0, raf = 0;
  function draw(now) {
    ptr = [ptr[0] + (target[0] - ptr[0]) * 0.04, ptr[1] + (target[1] - ptr[1]) * 0.04];
    gl.uniform1f(uT, (still ? 40000 : now - start) / 1000);
    gl.uniform2f(uPtr, ptr[0], ptr[1]);
    gl.uniform1f(uScroll, scrollY / innerHeight);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  function loop(now) {
    raf = 0;
    if (document.hidden || still) return;
    if (now - last >= 33) {
      const t0 = performance.now();
      draw(now);
      last = now;
      if (frames < 8) { frames++; slow += performance.now() - t0; if (frames === 8 && slow / 8 > 14) { still = true; draw(now); return; } }
    }
    raf = requestAnimationFrame(loop);
  }
  draw(performance.now());
  if (!still) raf = requestAnimationFrame(loop);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !still && !raf) raf = requestAnimationFrame(loop); });
  addEventListener('scroll', () => { if (still) draw(performance.now()); }, { passive: true });
}
