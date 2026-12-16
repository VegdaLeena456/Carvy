import { useEffect, useRef } from 'react';

// ---------------------------------------------------------------------------
// 1. Orb engine: plain canvas drawing, no React in this part.
// ---------------------------------------------------------------------------

const ORB_PALETTES = {
  idle:      { c1: [34, 211, 238],  c2: [59, 130, 246], c3: [139, 92, 246], c4: [56, 189, 248],  speed: 0.7, turbulence: 0.045, spin: 0.25 },
  listening: { c1: [34, 211, 238],  c2: [16, 185, 129], c3: [59, 130, 246], c4: [168, 85, 247],  speed: 1.7, turbulence: 0.09,  spin: 0.7 },
  thinking:  { c1: [139, 92, 246],  c2: [99, 102, 241], c3: [34, 211, 238], c4: [236, 72, 153],  speed: 2.2, turbulence: 0.07,  spin: 1.5 },
  speaking:  { c1: [236, 72, 153],  c2: [139, 92, 246], c3: [34, 211, 238], c4: [244, 114, 182], speed: 1.9, turbulence: 0.1,   spin: 0.9 },
  error:     { c1: [251, 113, 133], c2: [239, 68, 68],  c3: [245, 158, 11], c4: [190, 18, 60],   speed: 0.5, turbulence: 0.03,  spin: 0.12 },
};

const TAU = Math.PI * 2;
const COLOR_KEYS = ['c1', 'c2', 'c3', 'c4'];

// Frame-rate independent smoothing: same feel at 60Hz and 144Hz.
const ease = (from, to, rate, dt) => from + (to - from) * (1 - Math.exp(-rate * dt));
const clamp = (v, min = 0, max = 1) => Math.min(max, Math.max(min, v || 0));
const rgba = (c, a) => `rgba(${c[0] | 0}, ${c[1] | 0}, ${c[2] | 0}, ${clamp(a)})`;
const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];

function createOrbEngine(canvas, { size = 260, getStatus, getLevel, getBands }) {
  const ctx = canvas.getContext('2d');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(size * dpr);
  canvas.height = Math.round(size * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  const cx = size / 2;
  const cy = size / 2;
  const R = size * 0.215;

  const idle = ORB_PALETTES.idle;
  const look = { speed: idle.speed, turbulence: idle.turbulence, spin: idle.spin };
  COLOR_KEYS.forEach((k) => { look[k] = [...idle[k]]; });

  const weight = { idle: 1, listening: 0, thinking: 0, speaking: 0, error: 0 };
  const bands = [0, 0, 0, 0];
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  let level = 0;
  let phase = 0; // integrated, so changing speed never makes the animation jump
  let spin = 0;
  let shake = 0;
  let status = 'idle';
  let waves = [];
  let frame = 0;
  let last = performance.now();

  const particles = Array.from({ length: 54 }, (_, i) => ({
    ring: i % 3,
    angle: i * 2.39996,
    speed: 0.7 + (i % 5) * 0.12,
    size: 0.8 + (i % 4) * 0.4,
    jitter: (((i * 7) % 11) - 5) / 5,
  }));

  const orbits = [
    { radius: size * 0.4, incline: 1.22, node: -0.42 },
    { radius: size * 0.425, incline: 1.32, node: 0.72 },
    { radius: size * 0.385, incline: 1.12, node: 2.0 },
  ];

  // Tiny 3D projection: z < 0 is behind the orb, z >= 0 is in front.
  function project(orbit, angle, radius) {
    const x = Math.cos(angle) * radius;
    const flat = Math.sin(angle) * radius;
    const y = flat * Math.cos(orbit.incline);
    const z = flat * Math.sin(orbit.incline);
    const node = orbit.node + spin * 0.12;
    const cos = Math.cos(node);
    const sin = Math.sin(node);
    return {
      x: cx + x * cos - y * sin + z * pointer.x * 0.08,
      y: cy + x * sin + y * cos + z * pointer.y * 0.08,
      z: z / radius,
    };
  }

  function drawAura() {
    const g = ctx.createRadialGradient(cx, cy, R * 0.4, cx, cy, size * 0.5);
    g.addColorStop(0, rgba(look.c1, 0.3 + level * 0.25));
    g.addColorStop(0.55, rgba(look.c3, 0.1 + level * 0.14));
    g.addColorStop(1, rgba(look.c3, 0));
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, size, size);
  }

  function drawOrbits(front) {
    orbits.forEach((orbit, k) => {
      ctx.beginPath();
      let prev = project(orbit, 0, orbit.radius);
      for (let i = 1; i <= 90; i++) {
        const p = project(orbit, (i / 90) * TAU, orbit.radius);
        if ((p.z >= 0) === front) {
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(p.x, p.y);
        }
        prev = p;
      }
      ctx.strokeStyle = rgba(k === 1 ? look.c3 : look.c1, (front ? 0.28 : 0.1) + level * 0.12);
      ctx.lineWidth = 1;
      ctx.stroke();
    });
  }

  function drawParticles(front) {
    ctx.lineCap = 'round';
    for (const p of particles) {
      const orbit = orbits[p.ring];
      const radius = orbit.radius * (1 + p.jitter * 0.035 + bands[p.ring] * 0.04);
      const head = project(orbit, p.angle, radius);
      if ((head.z >= 0) !== front) continue;
      const tail = project(orbit, p.angle - (0.03 + weight.thinking * 0.2 + level * 0.1), radius);
      const depth = 0.85 + head.z * 0.4;
      ctx.strokeStyle = rgba(p.ring === 1 ? look.c3 : look.c1, front ? 0.9 : 0.3);
      ctx.lineWidth = p.size * depth * (1 + bands[p.ring] * 0.9);
      ctx.beginPath();
      ctx.moveTo(tail.x, tail.y);
      ctx.lineTo(head.x, head.y);
      ctx.stroke();
    }
  }

  // 72-bar circular equaliser, mirrored left/right.
  function drawSpectrum() {
    const active = Math.max(weight.listening, weight.speaking);
    const count = 72;
    const inner = size * 0.325;
    ctx.lineWidth = 2;
    ctx.lineCap = 'round';
    for (let i = 0; i < count; i++) {
      const m = i < count / 2 ? i : count - 1 - i;
      const pos = (m / (count / 2 - 1)) * 3;
      const lo = Math.floor(pos);
      const hi = Math.min(3, lo + 1);
      const energy = bands[lo] + (bands[hi] - bands[lo]) * (pos - lo);
      const ripple = 0.6 + 0.4 * Math.sin(i * 1.9 + phase * 5) * Math.sin(i * 0.7 - phase * 3);
      const len = 0.5 + active * energy * ripple * size * 0.085;
      const a = (i / count) * TAU + Math.PI / 2;
      ctx.strokeStyle = rgba(mix(look.c1, look.c4, m / (count / 2)), 0.16 + active * (0.35 + energy * 0.5));
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * inner, cy + Math.sin(a) * inner);
      ctx.lineTo(cx + Math.cos(a) * (inner + len), cy + Math.sin(a) * (inner + len));
      ctx.stroke();
    }
  }

  function blob(radius, wobble, seed, ox, oy) {
    ctx.beginPath();
    for (let i = 0; i <= 80; i++) {
      const t = (i / 80) * TAU;
      const n =
        Math.sin(3 * t + phase * 1.7 + seed) * 0.5 +
        Math.sin(5 * t - phase * 1.3 + seed * 2) * 0.3 +
        Math.sin(2 * t + phase * 0.9 + seed * 3) * 0.2;
      const r = radius * (1 + n * wobble);
      const x = cx + ox + Math.cos(t) * r;
      const y = cy + oy + Math.sin(t) * r;
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    }
    ctx.closePath();
  }

  // Liquid glass sphere.
  function drawCore(radius, wobble, ox, oy) {
    const x0 = cx + ox;
    const y0 = cy + oy;

    ctx.save();
    blob(radius, wobble, 0, ox, oy);
    ctx.clip();
    ctx.fillStyle = 'rgba(8, 10, 30, 0.94)';
    ctx.fillRect(0, 0, size, size);

    ctx.globalCompositeOperation = 'lighter';
    COLOR_KEYS.forEach((key, i) => {
      const x = x0 + Math.cos(phase * (0.7 + i * 0.19) + i * 1.9) * radius * 0.65;
      const y = y0 + Math.sin(phase * (0.9 + i * 0.13) + i * 2.7) * radius * 0.65;
      const g = ctx.createRadialGradient(x, y, 0, x, y, radius * (0.95 + bands[i] * 0.55));
      g.addColorStop(0, rgba(look[key], 0.78));
      g.addColorStop(1, rgba(look[key], 0));
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, size, size);
    });

    const hot = ctx.createRadialGradient(x0, y0, 0, x0, y0, radius * 0.7);
    hot.addColorStop(0, `rgba(255, 255, 255, ${0.05 + level * 0.28})`);
    hot.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = hot;
    ctx.fillRect(0, 0, size, size);

    const rim = ctx.createRadialGradient(x0, y0, radius * 0.6, x0, y0, radius * 1.08);
    rim.addColorStop(0, rgba(look.c1, 0));
    rim.addColorStop(1, rgba(look.c1, 0.65));
    ctx.fillStyle = rim;
    ctx.fillRect(0, 0, size, size);
    ctx.restore();

    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    [[look.c1, 0, 1], [look.c4, 2.1, 1.05], [look.c3, 4.2, 1.1]].forEach(([color, seed, scale], i) => {
      blob(radius * scale, wobble * (1 + i * 0.3), seed, ox, oy);
      ctx.strokeStyle = rgba(color, 0.75 - i * 0.22 + level * 0.2);
      ctx.lineWidth = 1.8 - i * 0.5;
      ctx.stroke();
    });
    ctx.restore();

    // Specular highlight follows the pointer.
    ctx.save();
    ctx.translate(x0 - radius * (0.32 - pointer.x * 0.2), y0 - radius * (0.44 - pointer.y * 0.2));
    ctx.rotate(-0.6);
    ctx.scale(1, 0.55);
    const shine = ctx.createRadialGradient(0, 0, 0, 0, 0, radius * 0.4);
    shine.addColorStop(0, 'rgba(255, 255, 255, 0.6)');
    shine.addColorStop(1, 'rgba(255, 255, 255, 0)');
    ctx.fillStyle = shine;
    ctx.beginPath();
    ctx.arc(0, 0, radius * 0.4, 0, TAU);
    ctx.fill();
    ctx.restore();
  }

  // Orbiting comet trails while thinking.
  function drawComets() {
    if (weight.thinking < 0.01) return;
    ctx.lineCap = 'round';
    for (let k = 0; k < 3; k++) {
      const radius = size * (0.305 + k * 0.025);
      const dir = k === 1 ? -1 : 1;
      const head = dir * spin * (2.4 - k * 0.4) + k * 2.1;
      for (let s = 0; s < 18; s++) {
        const from = head - dir * (18 - s) * 0.075;
        ctx.beginPath();
        ctx.arc(cx, cy, radius, from, from + dir * 0.075, dir < 0);
        ctx.strokeStyle = rgba(k === 1 ? look.c4 : look.c3, weight.thinking * (s / 18) * 0.9);
        ctx.lineWidth = 0.6 + (s / 18) * 2.2;
        ctx.stroke();
      }
    }
  }

  function burst() {
    if (!reduced) waves.push({ age: 0 });
  }

  function drawWaves(dt) {
    waves = waves.filter((w) => (w.age += dt) < 0.9);
    for (const w of waves) {
      const t = w.age / 0.9;
      const eased = 1 - (1 - t) ** 3;
      ctx.beginPath();
      ctx.arc(cx, cy, R + (size * 0.49 - R) * eased, 0, TAU);
      ctx.strokeStyle = rgba(look.c1, (1 - t) * 0.8);
      ctx.lineWidth = 0.5 + (1 - t) * 3;
      ctx.stroke();
    }
  }

  function render(now) {
    const dt = clamp((now - last) / 1000, 0, 0.05);
    last = now;

    const wanted = getStatus?.();
    const next = ORB_PALETTES[wanted] ? wanted : 'idle';
    if (next !== status) {
      status = next;
      burst();
      if (next === 'error' && !reduced) shake = 1;
    }

    const target = ORB_PALETTES[status];
    for (const key of COLOR_KEYS) {
      for (let n = 0; n < 3; n++) look[key][n] = ease(look[key][n], target[key][n], 5, dt);
    }
    look.speed = ease(look.speed, target.speed, 4, dt);
    look.turbulence = ease(look.turbulence, target.turbulence, 4, dt);
    look.spin = ease(look.spin, target.spin, 4, dt);
    for (const key in weight) weight[key] = ease(weight[key], key === status ? 1 : 0, 6, dt);

    // Audio: fast attack, slow release. Synthetic motion if no audio is supplied.
    const raw = clamp(getLevel?.());
    const rawBands = getBands?.();
    let synth = 0;
    if (status === 'thinking') synth = 0.14 + 0.07 * Math.sin(phase * 2);
    else if (status === 'speaking' && raw < 0.03) synth = 0.28 + 0.18 * Math.sin(phase * 5) * Math.sin(phase * 2.3);
    const goal = Math.max(raw, synth);
    level = ease(level, goal, goal > level ? 28 : 7, dt);
    for (let b = 0; b < 4; b++) {
      const want = clamp(Math.max(rawBands?.[b] || 0, synth * (0.8 + 0.2 * Math.sin(phase * (b + 2)))));
      bands[b] = ease(bands[b], want, want > bands[b] ? 30 : 8, dt);
    }

    const motion = reduced ? 0.2 : 1;
    phase += dt * look.speed * motion;
    spin += dt * look.spin * motion;
    for (const p of particles) p.angle += dt * p.speed * (0.2 + look.spin * 0.9) * motion;
    pointer.x = ease(pointer.x, pointer.tx, 8, dt);
    pointer.y = ease(pointer.y, pointer.ty, 8, dt);
    shake = ease(shake, 0, 5, dt);

    const ox = Math.sin(now * 0.06) * shake * size * 0.03 + pointer.x * size * 0.018;
    const oy = pointer.y * size * 0.018;
    const radius = R * (1 + level * 0.14 + Math.sin(phase * 1.4) * 0.025);
    const wobble = look.turbulence + level * 0.09;

    ctx.clearRect(0, 0, size, size);
    drawAura();
    drawOrbits(false);
    drawParticles(false);
    drawSpectrum();
    drawCore(radius, wobble, ox, oy);
    drawComets();
    drawOrbits(true);
    drawParticles(true);
    drawWaves(dt);

    frame = requestAnimationFrame(render);
  }

  frame = requestAnimationFrame(render);

  return {
    burst,
    setPointer(x, y) {
      pointer.tx = clamp(x, -1, 1);
      pointer.ty = clamp(y, -1, 1);
    },
    destroy() {
      cancelAnimationFrame(frame);
    },
  };
}

// ---------------------------------------------------------------------------
// 2. React wrapper: starts/stops the engine and forwards input to it.
// ---------------------------------------------------------------------------

export default function VoiceOrb({
  status = 'idle', // 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
  audioLevelRef,   // ref holding a number from 0 to 1
  bandsRef,        // ref holding 4 numbers from 0 to 1
  onClick,
  size = 260,
}) {
  const canvasRef = useRef(null);
  const engineRef = useRef(null);
  const statusRef = useRef(status);

  // A ref lets the animation read the latest status without restarting.
  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;

    const engine = createOrbEngine(canvas, {
      size,
      getStatus: () => statusRef.current,
      getLevel: () => audioLevelRef?.current,
      getBands: () => bandsRef?.current,
    });
    engineRef.current = engine;

    return () => {
      engine.destroy();
      engineRef.current = null;
    };
  }, [size, audioLevelRef, bandsRef]);

  const activate = () => {
    engineRef.current?.burst();
    onClick?.();
  };

  const handlePointerMove = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    engineRef.current?.setPointer(
      ((e.clientX - box.left) / box.width) * 2 - 1,
      ((e.clientY - box.top) / box.height) * 2 - 1,
    );
  };

  return (
    <div
      className="orb-canvas-wrap no-drag"
      style={{ width: `${size}px`, height: `${size}px` }}
      role="button"
      tabIndex={0}
      title={status === 'listening' ? 'Click to stop listening' : 'Click to speak to Carvy'}
      onClick={activate}
      onPointerMove={handlePointerMove}
      onPointerLeave={() => engineRef.current?.setPointer(0, 0)}
      onKeyDown={(e) => {
        if (!e.ctrlKey && !e.metaKey && !e.altKey && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          e.stopPropagation();
          activate();
        }
      }}
    >
      <canvas
        ref={canvasRef}
        style={{ width: `${size}px`, height: `${size}px`, display: 'block' }}
      />
    </div>
  );
}