import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';

const REGION_NODES = [
  { id: 'perception', label: 'Perception', color: 0x5ee7ff, pos: [-1.35, 0.45, 0.55] },
  { id: 'reasoning', label: 'Reasoning', color: 0xaeb8ff, pos: [0, 1.38, 0.25] },
  { id: 'memory', label: 'Memory', color: 0x45f1cf, pos: [1.35, 0.45, -0.45] },
  { id: 'execution', label: 'Execution', color: 0x2f8cff, pos: [0.85, -1.12, 0.65] },
  { id: 'governance', label: 'Governance', color: 0xf5bf66, pos: [-0.85, -1.12, -0.55] },
];

const STATE_THEMES = {
  idle: { primary: 0x5ee7ff, secondary: 0x2f8cff, speed: 0.22, pulse: 0.04 },
  standby: { primary: 0x5ee7ff, secondary: 0x2f8cff, speed: 0.22, pulse: 0.04 },
  listening: { primary: 0x45f1cf, secondary: 0x5ee7ff, speed: 0.48, pulse: 0.09 },
  thinking: { primary: 0xaeb8ff, secondary: 0xec4899, speed: 0.72, pulse: 0.11 },
  speaking: { primary: 0xec4899, secondary: 0x5ee7ff, speed: 0.56, pulse: 0.1 },
  warning: { primary: 0xf5bf66, secondary: 0x2f8cff, speed: 0.18, pulse: 0.03 },
  error: { primary: 0xff6f91, secondary: 0xf5bf66, speed: 0.15, pulse: 0.02 },
};

function buildFibonacciSphere(count, radius) {
  const points = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i += 1) {
    const y = 1 - (i / (count - 1)) * 2;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    points.push(
      new THREE.Vector3(
        Math.cos(theta) * r * radius,
        y * radius,
        Math.sin(theta) * r * radius,
      ),
    );
  }
  return points;
}

export default function AgentBrain3D({
  brainSignals = [],
  coreState = 'idle',
  connected = false,
  selectedRegion = 'all',
  onSelectRegion,
}) {
  const mountRef = useRef(null);
  const stateRef = useRef(coreState);
  const signalsRef = useRef(brainSignals);
  const selectedRef = useRef(selectedRegion);
  const [webglError, setWebglError] = useState(false);

  useEffect(() => {
    stateRef.current = coreState;
  }, [coreState]);

  useEffect(() => {
    signalsRef.current = brainSignals;
  }, [brainSignals]);

  useEffect(() => {
    selectedRef.current = selectedRegion;
  }, [selectedRegion]);

  const activeRegions = useMemo(() => {
    const set = new Set();
    for (const sig of brainSignals) {
      if (sig?.region) set.add(sig.region);
    }
    return set;
  }, [brainSignals]);

  useEffect(() => {
    const container = mountRef.current;
    if (!container) return undefined;

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        powerPreference: 'high-performance',
      });
    } catch {
      setWebglError(true);
      return undefined;
    }

    const width = container.clientWidth || 320;
    const height = container.clientHeight || 260;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.setClearColor(0x000000, 0);
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(44, width / height, 0.1, 100);
    camera.position.set(0, 0, 4.9);

    const root = new THREE.Group();
    scene.add(root);

    const disposables = [];
    const track = (obj) => {
      disposables.push(obj);
      return obj;
    };

    // 1. Outer geodesic wireframe shell
    const shellGeo = track(new THREE.IcosahedronGeometry(1.75, 1));
    const shellWire = track(new THREE.WireframeGeometry(shellGeo));
    const shellMat = track(
      new THREE.LineBasicMaterial({
        color: 0x5ee7ff,
        transparent: true,
        opacity: 0.14,
      }),
    );
    const shellMesh = new THREE.LineSegments(shellWire, shellMat);
    root.add(shellMesh);

    // 2. Equatorial orbital ring
    const ringGeo = track(new THREE.TorusGeometry(1.98, 0.008, 8, 96));
    const ringMat = track(
      new THREE.MeshBasicMaterial({
        color: 0x5ee7ff,
        transparent: true,
        opacity: 0.28,
      }),
    );
    const orbitalRing = new THREE.Mesh(ringGeo, ringMat);
    orbitalRing.rotation.x = Math.PI * 0.38;
    orbitalRing.rotation.y = -0.25;
    root.add(orbitalRing);

    // 3. Particle sphere + synaptic connections
    const spherePoints = buildFibonacciSphere(160, 1.38);
    const innerPoints = buildFibonacciSphere(36, 0.65);
    const allNodes = [...spherePoints, ...innerPoints];

    const positions = new Float32Array(allNodes.length * 3);
    const basePositions = new Float32Array(allNodes.length * 3);
    allNodes.forEach((p, idx) => {
      positions[idx * 3] = p.x;
      positions[idx * 3 + 1] = p.y;
      positions[idx * 3 + 2] = p.z;
      basePositions[idx * 3] = p.x;
      basePositions[idx * 3 + 1] = p.y;
      basePositions[idx * 3 + 2] = p.z;
    });

    const particleGeo = track(new THREE.BufferGeometry());
    particleGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const particleMat = track(
      new THREE.PointsMaterial({
        color: 0x5ee7ff,
        size: 0.048,
        transparent: true,
        opacity: 0.88,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    );
    const particles = new THREE.Points(particleGeo, particleMat);
    root.add(particles);

    // Build synaptic line segments between nearby neural nodes
    const synapseIndices = [];
    for (let i = 0; i < allNodes.length; i += 1) {
      let connections = 0;
      for (let j = i + 1; j < allNodes.length; j += 1) {
        if (allNodes[i].distanceTo(allNodes[j]) < 0.62) {
          synapseIndices.push(i, j);
          connections += 1;
          if (connections >= 3) break;
        }
      }
    }

    const synapsePositions = new Float32Array(synapseIndices.length * 3);
    for (let i = 0; i < synapseIndices.length; i += 1) {
      const p = allNodes[synapseIndices[i]];
      synapsePositions[i * 3] = p.x;
      synapsePositions[i * 3 + 1] = p.y;
      synapsePositions[i * 3 + 2] = p.z;
    }

    const synapseGeo = track(new THREE.BufferGeometry());
    synapseGeo.setAttribute(
      'position',
      new THREE.BufferAttribute(synapsePositions, 3),
    );
    const synapseMat = track(
      new THREE.LineBasicMaterial({
        color: 0x2f8cff,
        transparent: true,
        opacity: 0.24,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      }),
    );
    const synapses = new THREE.LineSegments(synapseGeo, synapseMat);
    root.add(synapses);

    // 4. Central core glow sphere
    const coreGeo = track(new THREE.SphereGeometry(0.24, 24, 24));
    const coreMat = track(
      new THREE.MeshBasicMaterial({
        color: 0x5ee7ff,
        transparent: true,
        opacity: 0.72,
      }),
    );
    const coreSphere = new THREE.Mesh(coreGeo, coreMat);
    root.add(coreSphere);

    // 5. Five intelligence region nodes + spokes to core
    const regionMeshes = new Map();
    const spokePositions = new Float32Array(REGION_NODES.length * 6);
    REGION_NODES.forEach((region, idx) => {
      const nodeGeo = track(new THREE.SphereGeometry(0.085, 16, 16));
      const nodeMat = track(
        new THREE.MeshBasicMaterial({
          color: region.color,
          transparent: true,
          opacity: 0.7,
        }),
      );
      const mesh = new THREE.Mesh(nodeGeo, nodeMat);
      mesh.position.set(...region.pos);

      const haloGeo = track(new THREE.RingGeometry(0.115, 0.14, 24));
      const haloMat = track(
        new THREE.MeshBasicMaterial({
          color: region.color,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.35,
        }),
      );
      const halo = new THREE.Mesh(haloGeo, haloMat);
      mesh.add(halo);
      root.add(mesh);
      regionMeshes.set(region.id, { mesh, halo, mat: nodeMat, haloMat });

      spokePositions[idx * 6] = 0;
      spokePositions[idx * 6 + 1] = 0;
      spokePositions[idx * 6 + 2] = 0;
      spokePositions[idx * 6 + 3] = region.pos[0];
      spokePositions[idx * 6 + 4] = region.pos[1];
      spokePositions[idx * 6 + 5] = region.pos[2];
    });

    const spokeGeo = track(new THREE.BufferGeometry());
    spokeGeo.setAttribute('position', new THREE.BufferAttribute(spokePositions, 3));
    const spokeMat = track(
      new THREE.LineBasicMaterial({
        color: 0x5ee7ff,
        transparent: true,
        opacity: 0.2,
      }),
    );
    root.add(new THREE.LineSegments(spokeGeo, spokeMat));

    // Pointer interaction (drag to rotate + hover tilt)
    const drag = { active: false, lastX: 0, lastY: 0, vx: 0, vy: 0 };
    const tilt = { x: 0, y: 0 };

    const onPointerDown = (e) => {
      drag.active = true;
      drag.lastX = e.clientX;
      drag.lastY = e.clientY;
    };
    const onPointerMove = (e) => {
      const rect = renderer.domElement.getBoundingClientRect();
      tilt.x = ((e.clientY - rect.top) / rect.height - 0.5) * 0.28;
      tilt.y = ((e.clientX - rect.left) / rect.width - 0.5) * 0.28;
      if (!drag.active) return;
      const dx = e.clientX - drag.lastX;
      const dy = e.clientY - drag.lastY;
      drag.lastX = e.clientX;
      drag.lastY = e.clientY;
      drag.vy = dx * 0.008;
      drag.vx = dy * 0.008;
      root.rotation.y += drag.vy;
      root.rotation.x += drag.vx;
    };
    const onPointerUp = () => {
      drag.active = false;
    };

    const dom = renderer.domElement;
    dom.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.max(180, Math.round(entry.contentRect.width));
        const h = Math.max(160, Math.round(entry.contentRect.height));
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
      }
    });
    resizeObserver.observe(container);

    const primaryColor = new THREE.Color();
    const secondaryColor = new THREE.Color();
    let rafId = 0;
    let lastTime = performance.now();
    let elapsed = 0;

    const animate = (now) => {
      const dt = Math.min(0.05, (now - lastTime) / 1000);
      lastTime = now;
      const theme = STATE_THEMES[stateRef.current] ?? STATE_THEMES.idle;
      elapsed += dt * (1 + theme.speed * 1.4);

      primaryColor.setHex(theme.primary);
      secondaryColor.setHex(theme.secondary);
      particleMat.color.lerp(primaryColor, 0.08);
      synapseMat.color.lerp(secondaryColor, 0.08);
      shellMat.color.lerp(primaryColor, 0.08);
      coreMat.color.lerp(primaryColor, 0.1);
      ringMat.color.lerp(primaryColor, 0.08);

      if (!drag.active) {
        root.rotation.y += dt * theme.speed + drag.vy;
        root.rotation.x += (tilt.x - root.rotation.x) * 0.03 + drag.vx;
        drag.vx *= 0.92;
        drag.vy *= 0.92;
      }

      orbitalRing.rotation.z += dt * theme.speed * 0.9;
      shellMesh.rotation.y -= dt * theme.speed * 0.25;

      // Subtle breathing displacement on neural particles
      const posAttr = particleGeo.getAttribute('position');
      const pulseAmp = theme.pulse;
      for (let i = 0; i < allNodes.length; i += 1) {
        const bx = basePositions[i * 3];
        const by = basePositions[i * 3 + 1];
        const bz = basePositions[i * 3 + 2];
        const scale = 1 + Math.sin(elapsed * 1.6 + i * 0.37) * pulseAmp;
        posAttr.array[i * 3] = bx * scale;
        posAttr.array[i * 3 + 1] = by * scale;
        posAttr.array[i * 3 + 2] = bz * scale;
      }
      posAttr.needsUpdate = true;

      const coreScale = 1 + Math.sin(elapsed * 2.4) * (0.08 + pulseAmp * 1.2);
      coreSphere.scale.setScalar(coreScale);

      // Highlight regions that have recent backend signals
      const latest = signalsRef.current[signalsRef.current.length - 1];
      const activeSet = new Set();
      for (const sig of signalsRef.current) {
        if (sig?.region) activeSet.add(sig.region);
      }

      regionMeshes.forEach((entry, regionId) => {
        const isSelected = selectedRef.current === regionId;
        const isLatest = latest?.region === regionId;
        const isActive = activeSet.has(regionId);
        const targetScale = isSelected
          ? 1.55 + Math.sin(elapsed * 3.5) * 0.12
          : isLatest
            ? 1.42 + Math.sin(elapsed * 4) * 0.16
            : isActive
              ? 1.18
              : 0.95;
        entry.mesh.scale.lerp(
          new THREE.Vector3(targetScale, targetScale, targetScale),
          0.12,
        );
        entry.mat.opacity = isSelected || isLatest ? 1 : isActive ? 0.88 : 0.45;
        entry.haloMat.opacity = isSelected ? 0.9 : isLatest ? 0.82 : isActive ? 0.5 : 0.2;
        entry.halo.lookAt(camera.position);
      });

      renderer.render(scene, camera);
      rafId = requestAnimationFrame(animate);
    };

    rafId = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(rafId);
      resizeObserver.disconnect();
      dom.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      disposables.forEach((d) => d.dispose?.());
      renderer.dispose();
    };
  }, []);

  if (webglError) {
    return (
      <div className="brain3d-fallback">
        <span>3D Neural Matrix unavailable (WebGL disabled)</span>
      </div>
    );
  }

  return (
    <div className="brain3d-wrap">
      <div
        ref={mountRef}
        className="brain3d-canvas"
        role="img"
        aria-label="Interactive Three.js 3D Agent Brain neural network"
      />
      <div className="brain3d-legend" aria-label="Neural regions">
        {onSelectRegion ? (
          <button
            type="button"
            className={`brain3d-chip ${selectedRegion === 'all' ? 'is-selected' : ''}`.trim()}
            onClick={() => onSelectRegion('all')}
          >
            All
          </button>
        ) : null}
        {REGION_NODES.map((region) => {
          const isActive = activeRegions.has(region.id);
          const isSelected = selectedRegion === region.id;
          return onSelectRegion ? (
            <button
              key={region.id}
              type="button"
              className={`brain3d-chip ${isActive ? 'is-active' : ''} ${isSelected ? 'is-selected' : ''}`.trim()}
              onClick={() => onSelectRegion(region.id)}
            >
              <i />
              {region.label}
            </button>
          ) : (
            <span
              key={region.id}
              className={isActive ? 'is-active' : ''}
            >
              <i />
              {region.label}
            </span>
          );
        })}
        <span className={connected ? 'is-live' : ''}>
          {connected ? '3D Live' : 'Standby'}
        </span>
      </div>
    </div>
  );
}
