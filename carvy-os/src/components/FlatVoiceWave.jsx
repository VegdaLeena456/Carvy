import { useEffect, useRef } from 'react';

// Matches Carvy Electron VoiceOrb color palettes, rendered as a flat linear wave.
const WAVE_PALETTES = {
  idle:      { c1: [34, 211, 238],  c2: [59, 130, 246], c3: [139, 92, 246], speed: 1.0, amp: 0.22 },
  listening: { c1: [34, 211, 238],  c2: [16, 185, 129], c3: [168, 85, 247], speed: 2.3, amp: 0.85 },
  thinking:  { c1: [139, 92, 246],  c2: [99, 102, 241], c3: [236, 72, 153], speed: 2.8, amp: 0.62 },
  speaking:  { c1: [236, 72, 153],  c2: [139, 92, 246], c3: [34, 211, 238], speed: 2.5, amp: 0.82 },
  error:     { c1: [251, 113, 133], c2: [239, 68, 68],  c3: [245, 158, 11], speed: 0.8, amp: 0.18 },
};

const clamp = (v, min = 0, max = 1) => Math.min(max, Math.max(min, v || 0));
const ease = (from, to, rate, dt) => from + (to - from) * (1 - Math.exp(-rate * dt));
const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const rgba = (c, a) => `rgba(${c[0] | 0}, ${c[1] | 0}, ${c[2] | 0}, ${clamp(a)})`;

export default function FlatVoiceWave({
  status = 'idle',
  audioLevelRef,
  bandsRef,
  width = 132,
  height = 38,
  onClick,
  disabled = false,
  title,
}) {
  const canvasRef = useRef(null);
  const statusRef = useRef(status);
  statusRef.current = status;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;

    const ctx = canvas.getContext('2d');
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    const look = {
      c1: [...WAVE_PALETTES.idle.c1],
      c2: [...WAVE_PALETTES.idle.c2],
      c3: [...WAVE_PALETTES.idle.c3],
      speed: WAVE_PALETTES.idle.speed,
      amp: WAVE_PALETTES.idle.amp,
    };

    let phase = 0;
    let level = 0;
    const bands = [0, 0, 0, 0];
    let last = performance.now();
    let rafId = 0;

    const ribbons = [
      { freq: 2.3, phaseOffset: 0.0, weight: 1.0, width: 2.2, alpha: 0.95, colorKey: 'c1' },
      { freq: 3.4, phaseOffset: 1.4, weight: 0.78, width: 1.7, alpha: 0.72, colorKey: 'c2' },
      { freq: 4.5, phaseOffset: 2.8, weight: 0.56, width: 1.3, alpha: 0.55, colorKey: 'c3' },
    ];

    const render = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;

      const curStatus = statusRef.current;
      const target = WAVE_PALETTES[curStatus] || WAVE_PALETTES.idle;
      ['c1', 'c2', 'c3'].forEach((k) => {
        look[k] = mix(look[k], target[k], 1 - Math.exp(-5 * dt));
      });
      look.speed = ease(look.speed, target.speed, 5, dt);
      look.amp = ease(look.amp, target.amp, 5, dt);

      const rawLevel = clamp(audioLevelRef?.current || 0);
      const rawBands = bandsRef?.current || [0, 0, 0, 0];
      level = ease(level, rawLevel, 14, dt);
      for (let i = 0; i < 4; i += 1) {
        bands[i] = ease(bands[i], clamp(rawBands[i] || 0), 16, dt);
      }

      if (!reduced) {
        phase += dt * (look.speed + level * 2.2);
      }

      ctx.clearRect(0, 0, width, height);

      const midY = height / 2;
      const maxAmp = height * 0.4;
      const energy =
        curStatus === 'listening' || curStatus === 'speaking'
          ? Math.max(0.28, look.amp * 0.45 + level * 0.75)
          : curStatus === 'thinking'
            ? 0.48
            : look.amp;

      // Subtle flat baseline glow
      const baseGrad = ctx.createLinearGradient(0, midY, width, midY);
      baseGrad.addColorStop(0, rgba(look.c1, 0));
      baseGrad.addColorStop(0.5, rgba(look.c1, 0.22 + level * 0.25));
      baseGrad.addColorStop(1, rgba(look.c3, 0));
      ctx.strokeStyle = baseGrad;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(4, midY);
      ctx.lineTo(width - 4, midY);
      ctx.stroke();

      // Draw multi-ribbon harmonic waves (tapered at both ends with a Hann envelope)
      for (let r = 0; r < ribbons.length; r += 1) {
        const rib = ribbons[r];
        const bandBoost = bands[r] || 0;
        const grad = ctx.createLinearGradient(0, 0, width, 0);
        grad.addColorStop(0, rgba(look[rib.colorKey], 0));
        grad.addColorStop(0.2, rgba(look.c1, rib.alpha * 0.85));
        grad.addColorStop(0.5, rgba(look[rib.colorKey], rib.alpha));
        grad.addColorStop(0.8, rgba(look.c3, rib.alpha * 0.85));
        grad.addColorStop(1, rgba(look[rib.colorKey], 0));

        ctx.save();
        ctx.strokeStyle = grad;
        ctx.lineWidth = rib.width + level * 0.9;
        ctx.lineCap = 'round';
        ctx.shadowColor = rgba(look[rib.colorKey], 0.45 + level * 0.35);
        ctx.shadowBlur = 8 + level * 8;
        ctx.beginPath();

        const steps = 48;
        for (let i = 0; i <= steps; i += 1) {
          const u = i / steps;
          const x = 4 + u * (width - 8);
          const envelope = Math.sin(Math.PI * u); // 0 at edges, 1 in center
          const harmonic =
            Math.sin(u * Math.PI * rib.freq + phase * (1 + r * 0.18) + rib.phaseOffset) * 0.7 +
            Math.sin(u * Math.PI * (rib.freq * 1.9) - phase * 1.35) * 0.3;
          const amp = maxAmp * (energy + bandBoost * 0.45) * rib.weight * (envelope * envelope);
          const y = midY + harmonic * amp;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
        ctx.restore();
      }

      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, [audioLevelRef, bandsRef, width, height]);

  return (
    <button
      type="button"
      className={`flat-voice-wave is-${status}`.trim()}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-label={title || 'Voice status waveform'}
    >
      <canvas
        ref={canvasRef}
        style={{ width: `${width}px`, height: `${height}px` }}
      />
    </button>
  );
}
