"""Liquid-metal background for the Lab: a full-screen WebGL shader.

A dark, slowly flowing surface like liquid chrome. Layered noise (fbm, four
octaves) is fed back into itself (domain warping) to make a drifting height
map, shaded as metal: light from the top left, a sharp highlight (power 14),
a rim glow at glancing angles (fresnel) and a faint tint that shifts with
height for the shimmer. Darker edges keep the eye in the middle.

A click or touch sends a ripple out from that point (fading over 2.5 s);
scrolling shifts the pattern slightly. Rendered at a third of the screen
resolution and scaled up, at most 30 frames a second, only while the page is
visible. It holds one still frame for people who ask for reduced motion, and
on computers that draw WebGL in software or render it too slowly.
Without WebGL the page shows a static dark diagonal gradient.
"""
from __future__ import annotations


def liquid_metal_html() -> str:
    return _HTML


_HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
  html,body{margin:0;height:100%;overflow:hidden;background:linear-gradient(135deg,#1C1D22 0%,#09090B 52%,#16171C 100%)}
  canvas{position:fixed;inset:0;width:100%;height:100%;display:block}
</style></head>
<body><canvas id="metal"></canvas>
<script>
(function(){
"use strict";
const cv = document.getElementById("metal");
const gl = cv.getContext("webgl", {antialias:false, alpha:false, depth:false, stencil:false, powerPreference:"low-power"});
if (!gl) { cv.remove(); return; }   // the CSS gradient stays as the fallback

const VERT = "attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}";
const FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uTime;
uniform float uScroll;
uniform vec4 uRip[4];      // xy = point (0..1, top-left origin), z = start time, w = active

float hash(vec2 p){ p = fract(p*vec2(123.34, 456.21)); p += dot(p, p+45.32); return fract(p.x*p.y); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  vec2 u = f*f*(3.0-2.0*f);
  return mix(mix(hash(i), hash(i+vec2(1,0)), u.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), u.x), u.y);
}
const mat2 R = mat2(0.80, 0.60, -0.60, 0.80);
float fbm(vec2 p){
  float v = 0.0, a = 0.5;
  for (int i = 0; i < 4; i++){ v += a*noise(p); p = R*p*2.02 + 3.1; a *= 0.5; }
  return v;
}
float height(vec2 p, float t){
  vec2 q = vec2(fbm(p + vec2(0.0, t*0.05)), fbm(p + vec2(5.2, 1.3) - t*0.04));
  vec2 r = vec2(fbm(p + 3.0*q + vec2(1.7, 9.2) + t*0.03), fbm(p + 3.0*q + vec2(8.3, 2.8) - t*0.025));
  return fbm(p + 3.2*r);
}
float ripples(vec2 uv, float aspect){
  float h = 0.0;
  for (int i = 0; i < 4; i++){
    vec4 r = uRip[i];
    float age = uTime - r.z;
    if (r.w < 0.5 || age < 0.0 || age > 2.5) continue;
    vec2 d = (uv - r.xy) * vec2(aspect, 1.0);
    float dist = length(d);
    float front = age * 0.45;
    float ring = exp(-pow((dist - front) * 7.0, 2.0));
    h += 0.09 * sin(dist*30.0 - age*8.0) * ring * (1.0 - age/2.5);
  }
  return h;
}
void main(){
  vec2 uv = gl_FragCoord.xy / uRes;          // 0..1, bottom-left origin
  vec2 top = vec2(uv.x, 1.0 - uv.y);          // top-left origin, as the page measures
  float aspect = uRes.x / uRes.y;
  vec2 p = vec2(uv.x*aspect, uv.y) * 1.05 + vec2(0.0, uScroll*0.00035);
  float t = uTime * 0.5;                 // very slow, calm drift
  float e = 1.5 / uRes.y;
  float h  = height(p, t) + ripples(top, aspect);
  float hx = height(p + vec2(e*1.6, 0.0), t) + ripples(top + vec2(e, 0.0), aspect);
  float hy = height(p + vec2(0.0, e*1.6), t) + ripples(top - vec2(0.0, e), aspect);
  vec3 n = normalize(vec3((h - hx) / e * 0.05, (h - hy) / e * 0.05, 1.0));
  vec3 L = normalize(vec3(-0.55, 0.65, 0.55));   // from the top left
  vec3 V = vec3(0.0, 0.0, 1.0);
  float diff = clamp(dot(n, L), 0.0, 1.0);
  float rv = max(dot(reflect(-L, n), V), 0.0);
  float spec = pow(rv, 14.0);
  float sheen = pow(rv, 3.0);                  // the broad grey shine on the ridges
  float fres = pow(1.0 - max(dot(n, V), 0.0), 3.0);
  float ridge = smoothstep(0.25, 0.78, h);
  vec3 col = mix(vec3(0.03, 0.03, 0.037), vec3(0.20, 0.21, 0.24), ridge * (0.30 + 0.70*diff));
  col += sheen * vec3(0.20, 0.21, 0.24) * 0.55;
  col += spec * vec3(0.80, 0.84, 0.92) * 0.50;
  col += fres * vec3(0.55, 0.60, 0.72) * 0.22;
  vec3 shimmer = 0.5 + 0.5*cos(6.28318*(h*1.6 + vec3(0.0, 0.33, 0.67)));
  col += shimmer * 0.022 * (spec + fres + 0.15*ridge);
  float vig = smoothstep(1.05, 0.25, length((uv - 0.5) * vec2(aspect*0.75, 1.0)));
  col = mix(vec3(0.035, 0.035, 0.043), col, 0.25 + 0.75*vig);
  gl_FragColor = vec4(col, 1.0);
}`;

function shader(type, src){
  const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { console.warn(gl.getShaderInfoLog(s)); return null; }
  return s;
}
const vs = shader(gl.VERTEX_SHADER, VERT), fs = shader(gl.FRAGMENT_SHADER, FRAG);
if (!vs || !fs) { cv.remove(); return; }
const prog = gl.createProgram();
gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { cv.remove(); return; }
gl.useProgram(prog);
const buf = gl.createBuffer();
gl.bindBuffer(gl.ARRAY_BUFFER, buf);
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
const loc = gl.getAttribLocation(prog, "p");
gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
const uRes = gl.getUniformLocation(prog, "uRes"), uTime = gl.getUniformLocation(prog, "uTime");
const uScroll = gl.getUniformLocation(prog, "uScroll"), uRip = gl.getUniformLocation(prog, "uRip");

const SCALE = 1/3;                    // a third of the screen resolution, scaled up
function resize(){
  const w = Math.max(1, Math.round(innerWidth * SCALE)), h = Math.max(1, Math.round(innerHeight * SCALE));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; gl.viewport(0, 0, w, h); }
}
addEventListener("resize", () => { resize(); if (reduced) draw(performance.now()); });
resize();

const ripples = new Float32Array(16);
let next = 0, scroll = 0, start = performance.now();
// Hold one still frame when the person asks for less motion, or when the
// browser draws WebGL in software (no graphics card), where animating would
// load the processor.
const dbg = gl.getExtension("WEBGL_debug_renderer_info");
const renderer = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)) : "";
let reduced = matchMedia("(prefers-reduced-motion: reduce)").matches || /swiftshader|llvmpipe|softpipe|software|basic render/i.test(renderer);
function addRipple(x, y){
  const i = next++ % 4;
  ripples.set([x, y, (performance.now() - start) / 1000, 1], i*4);
  wake();
}
// The page around this frame passes on clicks and scrolling (same origin).
try {
  const P = window.parent, D = P.document;
  D.addEventListener("pointerdown", e => addRipple(e.clientX / P.innerWidth, e.clientY / P.innerHeight), {passive:true});
  D.addEventListener("scroll", e => {
    const el = e.target && e.target.scrollTop !== undefined ? e.target : D.scrollingElement;
    scroll = (el && el.scrollTop) || P.scrollY || 0;
    if (reduced) draw(performance.now());
  }, {passive:true, capture:true});
  D.addEventListener("visibilitychange", () => { if (!D.hidden) wake(); });
} catch (err) { /* no access to the page: no ripples, the surface still flows */ }

function draw(now){
  gl.uniform2f(uRes, cv.width, cv.height);
  gl.uniform1f(uTime, reduced ? 12.0 : (now - start) / 1000);
  gl.uniform1f(uScroll, scroll);
  gl.uniform4fv(uRip, ripples);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
}
let last = 0, running = false, timed = 0, spent = 0;
function frame(now){
  if (document.hidden) { running = false; return; }   // only while visible
  if (reduced) { running = false; draw(now); return; }
  if (now - last >= 33) {                             // at most 30 frames a second
    last = now;
    if (timed < 8) {                                  // the first frames are timed: too slow means a still frame
      const t0 = performance.now(); draw(now); gl.finish(); spent += performance.now() - t0; timed++;
      if (timed === 8 && spent / 8 > 14) reduced = true;
    } else draw(now);
  }
  requestAnimationFrame(frame);
}
function wake(){
  if (reduced) { draw(performance.now()); return; }
  if (!running) { running = true; requestAnimationFrame(frame); }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
wake();
})();
</script></body></html>
"""
