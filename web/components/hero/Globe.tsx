"use client";

import { useEffect, useRef } from "react";
import { LAND_MASK, LATTICE_N, HERO_ROUTE } from "@/lib/globe-data";
import type { HeroOffer, Loc } from "@/lib/market";
import styles from "./Hero.module.css";

type Props = {
  locs: Loc[];
  route: { kr: HeroOffer | null; ab: HeroOffer | null; fr: HeroOffer | null };
  offers: number;
  hosts: number;
  countries: number;
  stamp: string;
  /** steps in the lesson plan the ring counts through, and the step the outbid lands on */
  total: number;
  outStep: number;
  /** steps of the plan that are SFT; the rest are GRPO */
  sftSteps: number;
};

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

/**
 * The hero object: a halftone dot globe of the hosts in a real Vast offer snapshot, seen from above the
 * Arctic. It replays one relocation: the Bursar scans the market, benchmarks two hosts, the lesson is
 * taught in Alberta, gets outbid, checkpoints, crosses to France and resumes at the same step.
 */
export function Globe({ locs, route, offers, hosts, countries, stamp, total, outStep, sftSteps }: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const cvRef = useRef<HTMLCanvasElement>(null);
  const tKR = useRef<HTMLDivElement>(null);
  const tAB = useRef<HTMLDivElement>(null);
  const tFR = useRef<HTMLDivElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const evRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    const wrapEl = wrapRef.current, cv = cvRef.current, tip = tipRef.current, ev = evRef.current;
    if (!wrapEl || !cv || !tip || !ev || !tKR.current || !tAB.current || !tFR.current) return;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    const tg = { kr: tKR.current, ab: tAB.current, fr: tFR.current };
    const N = LATTICE_N;
    const clamp = (x: number, a: number, b: number) => Math.max(a, Math.min(b, x));
    const seg = (t: number, a: number, b: number) => clamp((t - a) / (b - a), 0, 1);
    const eo = (t: number) => 1 - Math.pow(1 - t, 3);
    const eio = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
    const RAD = Math.PI / 180;
    type V3 = [number, number, number];
    const vec = (lat: number, lon: number): V3 => [Math.cos(lat * RAD) * Math.cos(lon * RAD), Math.cos(lat * RAD) * Math.sin(lon * RAD), Math.sin(lat * RAD)];

    // Fibonacci lattice: every point of the world, typed ocean / land / lit (a country with Vast hosts)
    const X = new Float32Array(N), Y = new Float32Array(N), Z = new Float32Array(N), LON = new Float32Array(N), T = new Uint8Array(N), DEN = new Float32Array(N);
    const GA = Math.PI * (3 - Math.sqrt(5));
    const LOCV = locs.map((L) => vec(L[1], L[2]));
    for (let i = 0; i < N; i++) {
      const z = 1 - (2 * (i + 0.5)) / N, r = Math.sqrt(1 - z * z);
      let th = (i * GA) % (2 * Math.PI);
      if (th > Math.PI) th -= 2 * Math.PI;
      X[i] = Math.cos(th) * r; Y[i] = Math.sin(th) * r; Z[i] = z; LON[i] = th / RAD; T[i] = LAND_MASK.charCodeAt(i) - 48;
      if (T[i] === 2) {
        let s = 0;
        for (let k = 0; k < LOCV.length; k++) {
          const v = LOCV[k], d = 2 * (1 - (X[i] * v[0] + Y[i] * v[1] + Z[i] * v[2]));
          if (d < 0.02) s += locs[k][3] * Math.exp(-d / 0.0022);
        }
        DEN[i] = 1 - Math.exp(-s / 5);
      }
    }
    const KV = { kr: vec(...HERO_ROUTE.kr.at), ab: vec(...HERO_ROUTE.ab.at), fr: vec(...HERO_ROUTE.fr.at) };
    function gc(a: V3, b: V3, n: number, lift: number): V3[] {
      // great circle, lifted off the surface
      const dot = clamp(a[0] * b[0] + a[1] * b[1] + a[2] * b[2], -1, 1), om = Math.acos(dot), so = Math.sin(om), out: V3[] = [];
      for (let i = 0; i <= n; i++) {
        const t = i / n, ka = Math.sin((1 - t) * om) / so, kb = Math.sin(t * om) / so, h = 1 + lift * Math.sin(Math.PI * t);
        out.push([(ka * a[0] + kb * b[0]) * h, (ka * a[1] + kb * b[1]) * h, (ka * a[2] + kb * b[2]) * h]);
      }
      return out;
    }
    const ARC1 = gc(KV.kr, KV.ab, 90, 0.2), ARC2 = gc(KV.ab, KV.fr, 90, 0.2);

    const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const AMB = "#ffb547", DOT = "#e9f2ee";
    const TILT = 68 * RAD, L0 = -20; // seen from above the Arctic: the Americas left, Europe below, East Asia over the pole

    let W = 0, H = 0, R = 0, cx = 0, cy = 0, dpr = 1, sp = 6;
    let cl = 1, sl = 0; // cos/sin of current longitude
    function layout() {
      W = wrapEl!.clientWidth;
      const mobile = innerWidth < 900;
      H = mobile ? W : Math.min(W, Math.max(420, innerHeight - 76 - 150));
      R = (Math.min(W, H) / 2) * 0.95; cx = W / 2; cy = H / 2;
      dpr = Math.min(2, devicePixelRatio || 1);
      cv!.style.height = H + "px"; cv!.width = Math.round(W * dpr); cv!.height = Math.round(H * dpr);
      sp = R * Math.sqrt((4 * Math.PI) / N);
    }
    const ct = Math.cos(TILT), st = Math.sin(TILT);
    // project a unit (or lifted) vector: screen x, y and depth d (>0 faces the viewer)
    type Q = { x: number; y: number; d: number; u: number; v: number };
    function proj(x: number, y: number, z: number): Q {
      const x1 = x * cl + y * sl, y1 = -x * sl + y * cl;
      const d = x1 * ct + z * st, v = -x1 * st + z * ct;
      return { x: cx + R * y1, y: cy - R * v, d, u: y1, v };
    }

    const P = { scan: [0, 1.5], bench: [1.5, 4.4], propose: [4.4, 5.8], teach: [5.8, 9.8], outbid: [9.8, 11.1], hop: [11.1, 13.1], resume: [13.1, 15.8], publish: [15.8, 17.6], rest: [17.6, 19] } as const;
    type Ph = keyof typeof P;
    const LOOP = 19, ENT = 0.7;
    const phaseOf = (t: number): Ph => {
      for (const k in P) if (t >= P[k as Ph][0] && t < P[k as Ph][1]) return k as Ph;
      return "rest";
    };
    const rest = total - outStep;
    const stepAt = (t: number) =>
      t < P.teach[0] ? 0
        : t < P.teach[1] ? Math.round(outStep * eio(seg(t, ...P.teach)))
        : t < P.resume[0] ? outStep
        : t < P.resume[1] ? Math.round(outStep + rest * eio(seg(t, ...P.resume)))
        : total;
    const { kr, ab, fr } = route;
    const usd = (x: number) => `$${x.toFixed(2)}/h`;
    const off = (o: HeroOffer | null) => (o ? `${esc(o.gpu)} · #${o.id}` : "");
    const bid = (o: HeroOffer | null) => (o ? `bid <b>${usd(o.bid)}</b>` : "");
    const gpu = (o: HeroOffer | null) => (o ? esc(o.gpu) : "GPU");
    const EV: Record<Ph, (t: number) => string> = {
      scan: () => `The Bursar scans ${offers} offers for the lesson`,
      bench: () => `Benchmarking South Korea against Alberta`,
      propose: () => `Bid on the ${gpu(ab)} in Alberta · <span class="acc">approved</span>`,
      teach: (t) => `Teaching in Alberta · ${stepAt(t) < sftShare ? "SFT" : "GRPO"} · step <span class="st">0</span>`,
      outbid: () => `Outbid · checkpoint saved at step ${outStep}`,
      hop: () => `Moving the lesson to France · <span class="acc">approved</span>`,
      resume: () => `Resumed in France at step ${outStep} · now <span class="st">${outStep}</span>`,
      publish: () => `Exam taken · receipt sealed · <span class="acc">published</span>`,
      rest: () => `Exam taken · receipt sealed · <span class="acc">published</span>`,
    };
    const sftShare = sftSteps;
    const TAGS: Record<string, () => string> = {
      kr: () => `<span class="k">South Korea</span>${off(kr)}<br>${bid(kr)}${kr ? ` · dlperf ${kr.dlperf}` : ""}`,
      ab0: () => `<span class="k">Alberta, Canada</span>${off(ab)}<br>${bid(ab)}${ab ? ` · dlperf ${ab.dlperf}` : ""}`,
      ab1: () => `<span class="k">Alberta, Canada</span>${off(ab)}<br>${bid(ab)} · <em>approved</em>`,
      ab2: () => `<span class="k">Lesson</span>${gpu(ab)} · step <b class="st">0</b> / ${total}`,
      ab3: () => `<span class="k">Outbid in Alberta</span>checkpoint at step <b>${outStep}</b>`,
      fr0: () => `<span class="k">France</span>${off(fr)}<br>${bid(fr)} · <em>approved</em>`,
      fr1: () => `<span class="k">Resumed at ${outStep}</span>${gpu(fr)} · step <b class="st">${outStep}</b> / ${total}`,
      fr2: () => `<span class="k">Graduated</span>exam taken · published`,
    };
    const cur: Record<string, string> = {};
    function tag(el: HTMLDivElement, id: string, key: string, x: number, y: number, dx: number, dy: number, a: number) {
      if (cur[id] !== key) {
        el.innerHTML = TAGS[key]();
        cur[id] = key;
      }
      const w = el.offsetWidth, h = el.offsetHeight;
      let tx = dx < 0 ? x + dx - w : x + dx, ty = dy < 0 ? y + dy - h : y + dy;
      tx = clamp(tx, 0, W - w); ty = clamp(ty, 0, H - h);
      el.style.transform = `translate(${tx.toFixed(1)}px,${ty.toFixed(1)}px)`;
      el.style.opacity = a.toFixed(3);
    }
    function ring(x: number, y: number, r: number, a: number, col: string, lw = 1) {
      ctx!.globalAlpha = a; ctx!.strokeStyle = col; ctx!.lineWidth = lw;
      ctx!.beginPath(); ctx!.arc(x, y, r, 0, 6.283); ctx!.stroke(); ctx!.globalAlpha = 1;
    }
    function arcPath(pts: V3[], k: number, dash: number[] | null, a: number, lw: number): Q | null {
      const n = Math.max(1, Math.floor(k * (pts.length - 1)));
      ctx!.save(); ctx!.globalAlpha = a; ctx!.strokeStyle = AMB; ctx!.lineWidth = lw; if (dash) ctx!.setLineDash(dash);
      ctx!.beginPath();
      let pen = false, endP: Q | null = null;
      for (let i = 0; i <= n; i++) {
        const q = proj(...pts[i]), vis = q.d > 0 || q.u * q.u + q.v * q.v > 1;
        if (vis) { if (pen) ctx!.lineTo(q.x, q.y); else ctx!.moveTo(q.x, q.y); pen = true; } else pen = false;
        endP = q;
      }
      ctx!.stroke(); ctx!.restore();
      return endP;
    }
    const LX = -0.45, LY = 0.55, LZ = 0.7, LN = Math.hypot(LX, LY, LZ);
    const buckets: number[][] = [[], [], [], []];
    const locQ: (Q | null)[] = locs.map(() => null);
    const abIdx = locs.findIndex((L) => L[0] === "Alberta, CA");

    let startT = 0, lastEv = "", hover = -1, raf = 0, visible = true, running = false;
    const setSteps = (n: number) => wrapEl.querySelectorAll<HTMLElement>(".st").forEach((s) => (s.textContent = String(n)));
    const evSt = () => ev.querySelectorAll<HTMLElement>(".st");

    function frame(now: number, still = false) {
      const el = (now - startT) / 1000;
      const e = still ? 1 : eo(clamp(el / 0.9, 0, 1));
      const live = still || el > ENT;
      const t = still ? 14.6 : Math.max(0, el - ENT) % LOOP;
      const ph = live ? phaseOf(t) : null;
      const lon0 = L0 + (still ? 0 : 4 * Math.sin((2 * Math.PI * t) / LOOP)); // a slow sway, one cycle per lesson
      cl = Math.cos(lon0 * RAD); sl = Math.sin(lon0 * RAD);
      ctx!.setTransform(dpr, 0, 0, dpr, 0, 0); ctx!.clearRect(0, 0, W, H);

      // scan: a meridian of light sweeps west to east across the hosts
      const scanLon = ph === "scan" ? -150 + 320 * eio(seg(t, ...P.scan)) : 999;
      // halftone: dot size = light x offer density x foreshortening
      for (const b of buckets) b.length = 0;
      ctx!.fillStyle = DOT;
      const oc: number[] = [];
      for (let i = 0; i < N; i++) {
        const x1 = X[i] * cl + Y[i] * sl, y1 = -X[i] * sl + Y[i] * cl, d = x1 * ct + Z[i] * st;
        if (d <= 0) continue;
        const v = -x1 * st + Z[i] * ct, sx = cx + R * y1, sy = cy - R * v;
        const lit = Math.max(0, (y1 * LX + v * LY + d * LZ) / LN), b = 0.4 + 0.6 * lit, fs = 0.45 + 0.55 * Math.sqrt(d);
        let sw = 0;
        if (scanLon < 999) { let dl = Math.abs(LON[i] - scanLon); if (dl > 180) dl = 360 - dl; if (dl < 9) sw = 1 - dl / 9; }
        const ty = T[i];
        if (ty === 0) { if (i % 2) continue; oc.push(sx, sy, b * (0.45 + 0.55 * Math.sqrt(d))); continue; }
        const r = sp * (ty === 2 ? 0.23 + 0.19 * DEN[i] : 0.14) * (0.55 + 0.45 * b) * fs + sp * 0.16 * sw;
        const q = ty === 1 ? 0 : 1 + Math.min(2, Math.floor(DEN[i] * 3 + sw * 2));
        buckets[q].push(sx, sy, Math.max(0.4, r * e));
      }
      ctx!.globalAlpha = 0.17 * e;
      for (let k = 0; k < oc.length; k += 3) { const s = 0.7 * oc[k + 2] + 0.3; ctx!.fillRect(oc[k] - s / 2, oc[k + 1] - s / 2, s, s); }
      const BA = [0.34, 0.72, 0.86, 0.98];
      for (let q = 0; q < 4; q++) {
        const a = buckets[q];
        if (!a.length) continue;
        ctx!.globalAlpha = BA[q] * e; ctx!.beginPath();
        for (let k = 0; k < a.length; k += 3) { ctx!.moveTo(a[k] + a[k + 2], a[k + 1]); ctx!.arc(a[k], a[k + 1], a[k + 2], 0, 6.283); }
        ctx!.fill();
      }
      // limb falloff: the lattice fades into the ground at the edge, so the sphere reads as a sphere
      ctx!.globalAlpha = 1;
      const lg = ctx!.createRadialGradient(cx, cy, R * 0.62, cx, cy, R * 1.01);
      lg.addColorStop(0, "rgba(62,106,100,0)"); lg.addColorStop(0.72, "rgba(62,106,100,.28)"); lg.addColorStop(1, "rgba(62,106,100,.78)");
      ctx!.fillStyle = lg; ctx!.beginPath(); ctx!.arc(cx, cy, R * 1.01, 0, 6.283); ctx!.fill();
      ctx!.globalAlpha = 0.26 * e; ctx!.strokeStyle = DOT; ctx!.lineWidth = 1; ctx!.beginPath(); ctx!.arc(cx, cy, R + 2, 0, 6.283); ctx!.stroke();
      if (scanLon < 999) {
        // the meridian itself
        ctx!.globalAlpha = 0.9; ctx!.strokeStyle = AMB; ctx!.beginPath();
        let pen = false;
        for (let la = -88; la <= 88; la += 4) {
          const q = proj(...vec(la, scanLon));
          if (q.d > 0) { if (pen) ctx!.lineTo(q.x, q.y); else ctx!.moveTo(q.x, q.y); pen = true; } else pen = false;
        }
        ctx!.stroke();
      }
      ctx!.globalAlpha = 1;

      // hosts: amber registration crosses sized by offers
      const abOut = live ? (t >= P.outbid[0] + 0.4 && t < P.rest[0] + 0.5 ? Math.min(seg(t, P.outbid[0] + 0.4, P.outbid[0] + 1), 1 - seg(t, P.rest[0], P.rest[0] + 0.5)) : 0) : 0;
      for (let k = 0; k < locs.length; k++) {
        const L = locs[k], v3 = LOCV[k], q = proj(v3[0], v3[1], v3[2]);
        locQ[k] = q;
        if (q.d < 0.03) continue;
        const s = Math.min(2.4, 0.55 + 0.15 * Math.sqrt(L[3])) * sp * (0.55 + 0.45 * Math.sqrt(q.d));
        let a = 0.92 * e, col = AMB;
        if (scanLon < 999) { let dl = Math.abs(L[2] - scanLon); if (dl > 180) dl = 360 - dl; if (dl < 6) { col = "#fff3dc"; a = 1; } }
        if (k === abIdx) a *= 1 - 0.7 * abOut;
        if (k === hover) { col = "#fff3dc"; a = 1; }
        ctx!.globalAlpha = a; ctx!.strokeStyle = col; ctx!.lineWidth = s > sp * 1.4 ? 1.4 : 1.1;
        ctx!.beginPath(); ctx!.moveTo(q.x - s, q.y); ctx!.lineTo(q.x + s, q.y); ctx!.moveTo(q.x, q.y - s); ctx!.lineTo(q.x, q.y + s); ctx!.stroke();
      }
      ctx!.globalAlpha = 1;

      const kkr = proj(...KV.kr), kab = proj(...KV.ab), kfr = proj(...KV.fr);
      if (live) {
        const fade = 1 - seg(t, P.rest[0], P.rest[0] + 0.9);
        if (t >= P.bench[0] && t < P.propose[1]) {
          const krA = 1 - seg(t, P.propose[0] + 0.4, P.propose[1]);
          for (const [q, aa] of [[kkr, krA], [kab, 1]] as [Q, number][]) {
            for (let k = 0; k < 2; k++) {
              const u = ((t - P.bench[0]) / 1.2 + k * 0.5) % 1;
              if (t < P.propose[0] + 0.3) ring(q.x, q.y, 5 + 30 * eo(u), 0.75 * (1 - u) * aa, AMB, 1);
            }
            ring(q.x, q.y, 10, 0.95 * aa * seg(t, P.bench[0], P.bench[0] + 0.3), AMB, 1.2);
          }
        }
        // the decision KR -> Alberta: a dotted great circle over the Arctic
        if (t >= P.propose[0] && t < P.rest[1]) arcPath(ARC1, eio(seg(t, P.propose[0], P.propose[0] + 1.2)), [1.5, 4], (t < P.teach[0] + 0.6 ? 0.95 : 0.55) * fade, 1.2);
        let lx = kab.x, ly = kab.y, la = 0;
        if (t >= P.teach[0] && t < P.hop[0]) la = seg(t, P.teach[0], P.teach[0] + 0.5);
        if (t >= P.hop[0] && t < P.hop[1]) {
          const q = arcPath(ARC2, eio(seg(t, P.hop[0], P.hop[1] - 0.2)), null, 0.95, 1.5);
          if (q) { lx = q.x; ly = q.y; }
          la = 1;
          ring(kfr.x, kfr.y, 10, seg(t, P.hop[0] + 0.9, P.hop[1]), AMB, 1.2);
        }
        if (t >= P.hop[1]) { arcPath(ARC2, 1, null, 0.6 * fade, 1.3); lx = kfr.x; ly = kfr.y; la = fade; }
        if (la > 0) {
          const s2 = stepAt(t), moving = t >= P.hop[0] && t < P.hop[1];
          if (!moving) {
            ring(lx, ly, 13, 0.3 * la, DOT, 1);
            ctx!.globalAlpha = la; ctx!.strokeStyle = AMB; ctx!.lineWidth = 1.8;
            ctx!.beginPath(); ctx!.arc(lx, ly, 13, -Math.PI / 2, -Math.PI / 2 + (6.283 * s2) / total); ctx!.stroke();
            if (t >= P.outbid[0]) {
              const q = -Math.PI / 2 + (6.283 * outStep) / total;
              ctx!.strokeStyle = DOT; ctx!.lineWidth = 1; ctx!.beginPath();
              ctx!.moveTo(lx + Math.cos(q) * 9, ly + Math.sin(q) * 9); ctx!.lineTo(lx + Math.cos(q) * 18, ly + Math.sin(q) * 18); ctx!.stroke();
            }
          }
          ctx!.globalAlpha = la; ctx!.fillStyle = AMB; ctx!.beginPath(); ctx!.arc(lx, ly, 4.6, 0, 6.283); ctx!.fill(); ctx!.globalAlpha = 1;
        }
        if (t >= P.outbid[0] && t < P.outbid[0] + 1.1) {
          const u = seg(t, P.outbid[0], P.outbid[0] + 1.1);
          ring(kab.x, kab.y, 42 - 28 * eo(u), 0.75 * (1 - 0.6 * u), DOT, 1);
        }

        const aKR = t >= P.bench[0] + 0.15 && t < P.propose[1] ? Math.min(seg(t, P.bench[0] + 0.15, P.bench[0] + 0.4), 1 - seg(t, P.propose[0] + 0.4, P.propose[1])) : 0;
        const abKey = t < P.propose[0] ? "ab0" : t < P.teach[0] ? "ab1" : t < P.outbid[0] ? "ab2" : "ab3";
        const aAB = t >= P.bench[0] + 0.15 && t < P.hop[0] + 0.6 ? Math.min(seg(t, P.bench[0] + 0.15, P.bench[0] + 0.4), 1 - seg(t, P.hop[0] + 0.1, P.hop[0] + 0.6)) : 0;
        const frKey = t < P.resume[0] ? "fr0" : t < P.publish[0] ? "fr1" : "fr2";
        const aFR = t >= P.hop[0] + 0.9 ? Math.min(seg(t, P.hop[0] + 0.9, P.hop[0] + 1.3), fade) : 0;
        tag(tg.kr, "kr", "kr", kkr.x, kkr.y, -18, 16, aKR);
        tag(tg.ab, "ab", abKey, kab.x, kab.y, 20, 16, aAB);
        tag(tg.fr, "fr", frKey, kfr.x, kfr.y, 18, 20, aFR);
        const sNow = stepAt(t);
        const evKey = ph + (ph === "teach" ? (sNow < sftShare ? "1" : "2") : "");
        if (evKey !== lastEv && ph) { ev!.innerHTML = EV[ph](t); lastEv = evKey; }
        setSteps(sNow);
        evSt().forEach((s) => (s.textContent = String(sNow)));
      }
      if (!still && visible) raf = requestAnimationFrame((n) => frame(n));
      else running = false;
    }

    function onMove(e2: MouseEvent) {
      const r = wrapEl!.getBoundingClientRect(), mx = e2.clientX - r.left, my = e2.clientY - r.top;
      let best = -1, bd = 12;
      for (let k = 0; k < locs.length; k++) {
        const q = locQ[k];
        if (!q || q.d < 0.03) continue;
        const d = Math.hypot(q.x - mx, q.y - my);
        if (d < bd) { bd = d; best = k; }
      }
      hover = best;
      if (best < 0) { tip!.style.opacity = "0"; if (RM) frame(performance.now(), true); return; }
      const [geo, , , n, hs, g, unit] = locs[best];
      tip!.innerHTML = `<span class="k">${esc(geo.replace(/^, /, ""))}</span>${n} offer${n > 1 ? "s" : ""} · ${hs} host${hs > 1 ? "s" : ""}<br>cheapest: ${esc(g)} at <b>$${unit.toFixed(2)}/h</b> per GPU`;
      const w = tip!.offsetWidth, h = tip!.offsetHeight, q = locQ[best]!;
      tip!.style.transform = `translate(${clamp(q.x + 14, 0, W - w)}px,${clamp(q.y - h - 10, 0, H - h)}px)`;
      tip!.style.opacity = "1";
      if (RM) frame(performance.now(), true);
    }
    function onLeave() {
      hover = -1; tip!.style.opacity = "0";
      if (RM) frame(performance.now(), true);
    }
    wrapEl.addEventListener("mousemove", onMove);
    wrapEl.addEventListener("mouseleave", onLeave);

    let rz: ReturnType<typeof setTimeout> | undefined;
    const onResize = () => {
      clearTimeout(rz);
      rz = setTimeout(() => { layout(); if (RM) frame(performance.now(), true); }, 120);
    };
    addEventListener("resize", onResize);

    // stop drawing while the globe is scrolled out of view
    const io = "IntersectionObserver" in window
      ? new IntersectionObserver(([en]) => {
          visible = en.isIntersecting;
          if (visible && !running && !RM && startT) { running = true; raf = requestAnimationFrame((n) => frame(n)); }
        })
      : null;
    io?.observe(wrapEl);

    let cancelled = false;
    function start() {
      if (cancelled) return;
      layout();
      startT = performance.now();
      if (RM) { frame(startT, true); return; }
      running = true;
      raf = requestAnimationFrame((n) => frame(n));
    }
    const fontsReady = document.fonts?.ready ? Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 1200))]) : Promise.resolve();
    fontsReady.then(start);

    return () => {
      cancelled = true;
      cancelAnimationFrame(raf);
      clearTimeout(rz);
      io?.disconnect();
      removeEventListener("resize", onResize);
      wrapEl.removeEventListener("mousemove", onMove);
      wrapEl.removeEventListener("mouseleave", onLeave);
    };
  }, [locs, route, offers, total, outStep, sftSteps]);

  return (
    <div className={`${styles.obj} rise`} style={{ ["--d" as string]: ".1s" }}>
      <div className={styles.mapwrap} ref={wrapRef}>
        <canvas
          ref={cvRef}
          className={styles.map}
          role="img"
          aria-label="A halftone globe. Countries with GPU hosts on Vast are lit and each host location is marked in amber. The lesson is benchmarked in South Korea and Alberta, taught in Alberta, then moves to France when outbid."
        />
        <div className={styles.ov}>
          <div className={styles.tg} ref={tKR} />
          <div className={styles.tg} ref={tAB} />
          <div className={styles.tg} ref={tFR} />
          <div className={styles.tip} ref={tipRef} role="status" />
        </div>
      </div>
      <div className={styles.capline}>
        <p className={styles.ev} ref={evRef}>
          The Bursar scans {offers} offers for the lesson
        </p>
        <p className={styles.snap}>
          Vast offers, {stamp}
          <br />
          {offers} offers · {hosts} hosts · {countries} countries
          <br />
          the route shows how a lesson moves when outbid
        </p>
      </div>
    </div>
  );
}

