import * as THREE from "three";

export type OrbState = "idle" | "listening" | "thinking" | "speaking";

interface StateTarget {
  radius: number;
  speed: number;
  brightness: number;
  size: number;
  lines: number;
  electrons: number;
}

const STATE_TARGETS: Record<OrbState, StateTarget> = {
  idle:      { radius: 28, speed: 0.2, brightness: 0.5, size: 0.35, lines: 0.15, electrons: 0 },
  listening: { radius: 22, speed: 0.3, brightness: 0.65, size: 0.4, lines: 0.4, electrons: 0 },
  thinking:  { radius: 16, speed: 0.5, brightness: 0.7, size: 0.3, lines: 1.0, electrons: 0.015 },
  speaking:  { radius: 18, speed: 0.2, brightness: 0.7, size: 0.4, lines: 0.8, electrons: 0 },
};

const COLOR_MAP: Record<OrbState, THREE.Color> = {
  idle:      new THREE.Color(0x4ca8e8),
  listening: new THREE.Color(0x4ca8e8),
  thinking:  new THREE.Color(0x6ec4ff),
  speaking:  new THREE.Color(0x5ab8f0),
};

export interface Orb {
  setState(state: OrbState): void;
  setAnalyser(node: AnalyserNode): void;
}

export function createOrb(canvas: HTMLCanvasElement): Orb {
  const N = 2000;

  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(devicePixelRatio);
  renderer.setClearColor(0x050508);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 1, 1000);
  camera.position.z = 80;

  // Particles
  const positions = new Float32Array(N * 3);
  const velocities = new Float32Array(N * 3);
  const phases = new Float32Array(N);

  for (let i = 0; i < N; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos(2 * Math.random() - 1);
    const r = Math.pow(Math.random(), 0.5) * 25;
    positions[i * 3] = r * Math.sin(phi) * Math.cos(theta);
    positions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
    positions[i * 3 + 2] = r * Math.cos(phi);
    phases[i] = Math.random() * 1000;
  }

  const particleGeo = new THREE.BufferGeometry();
  particleGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  const particleMat = new THREE.PointsMaterial({
    color: 0x4ca8e8,
    size: 0.4,
    transparent: true,
    opacity: 0.6,
    sizeAttenuation: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const particles = new THREE.Points(particleGeo, particleMat);
  scene.add(particles);

  // Connection lines
  const MAX_SEGS = 8000;
  const linePositions = new Float32Array(MAX_SEGS * 6);
  const lineGeo = new THREE.BufferGeometry();
  lineGeo.setAttribute("position", new THREE.BufferAttribute(linePositions, 3));
  lineGeo.setDrawRange(0, 0);
  const lineMat = new THREE.LineBasicMaterial({
    color: 0x4ca8e8,
    transparent: true,
    opacity: 0,
    blending: THREE.AdditiveBlending,
  });
  const lines = new THREE.LineSegments(lineGeo, lineMat);
  scene.add(lines);

  // Electrons
  const MAX_ELECTRONS = 200;
  const electronPos = new Float32Array(MAX_ELECTRONS * 3);
  const electronGeo = new THREE.BufferGeometry();
  electronGeo.setAttribute("position", new THREE.BufferAttribute(electronPos, 3));
  electronGeo.setDrawRange(0, 0);
  const electronMat = new THREE.PointsMaterial({
    color: 0xffffff,
    size: 0.8,
    transparent: true,
    opacity: 0.8,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const electronPoints = new THREE.Points(electronGeo, electronMat);
  scene.add(electronPoints);

  interface Electron {
    sx: number; sy: number; sz: number;
    ex: number; ey: number; ez: number;
    t: number;
    speed: number;
  }
  const activeElectrons: Electron[] = [];
  let lastElectronSpawn = 0;

  // State
  let currentState: OrbState = "idle";
  let target = { ...STATE_TARGETS.idle };
  let cur = {
    radius: target.radius,
    speed: target.speed,
    brightness: target.brightness,
    size: target.size,
    lines: target.lines,
    electrons: target.electrons,
  };

  let transitionEnergy = 0;
  let cloudZ = 0;
  let cloudZVel = 0;
  const currentColor = new THREE.Color(0x4ca8e8);
  let analyser: AnalyserNode | null = null;
  let fftData: Uint8Array<ArrayBuffer> | null = null;
  let t = 0;

  function resize() {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  new ResizeObserver(resize).observe(canvas);
  resize();

  function lerp(a: number, b: number, alpha: number) {
    return a + (b - a) * alpha;
  }

  function animate() {
    requestAnimationFrame(animate);
    t++;

    // Lerp to target
    const L = 0.02;
    cur.radius = lerp(cur.radius, target.radius, L);
    cur.speed = lerp(cur.speed, target.speed, L);
    cur.brightness = lerp(cur.brightness, target.brightness, L);
    cur.size = lerp(cur.size, target.size, L);
    cur.lines = lerp(cur.lines, target.lines, L);
    cur.electrons = lerp(cur.electrons, target.electrons, L);
    currentColor.lerp(COLOR_MAP[currentState], 0.015);

    // Audio
    let bass = 0;
    let mid = 0;
    if (analyser && fftData) {
      analyser.getByteFrequencyData(fftData);
      for (let i = 0; i < 8; i++) bass += fftData[i];
      bass /= (8 * 255);
      for (let i = 8; i < 24; i++) mid += fftData[i];
      mid /= (16 * 255);
    }

    // Transition tumble
    if (transitionEnergy > 0.01) {
      transitionEnergy *= 0.985;
      particles.rotation.x += transitionEnergy * 0.012 * Math.sin(t * 1.7);
      particles.rotation.y += transitionEnergy * 0.015;
      particles.rotation.z += transitionEnergy * 0.008 * Math.cos(t * 1.3);
    }

    // Z breathing
    let targetZ: number;
    if (currentState === "thinking") {
      targetZ = Math.sin(t * 0.3) * 15 + Math.sin(t * 0.9) * 6;
    } else if (currentState === "speaking") {
      targetZ = Math.sin(t * 0.15) * 6 - bass * 10;
    } else {
      targetZ = Math.sin(t * 0.12) * 8;
    }
    cloudZVel += (targetZ - cloudZ) * 0.008;
    cloudZVel *= 0.94;
    cloudZ += cloudZVel;

    // Particle physics
    for (let i = 0; i < N; i++) {
      const ix = i * 3, iy = ix + 1, iz = ix + 2;
      const x = positions[ix], y = positions[iy], z = positions[iz];
      const ph = phases[i];
      const sp = cur.speed;

      velocities[ix] += Math.sin(t * 0.05 + ph) * 0.001 * sp;
      velocities[iy] += Math.cos(t * 0.06 + ph * 1.3) * 0.001 * sp;
      velocities[iz] += Math.sin(t * 0.055 + ph * 0.7) * 0.001 * sp;

      velocities[ix] += Math.sin(t * 0.02 + ph * 2.1 + y * 0.1) * 0.0008 * sp;
      velocities[iy] += Math.cos(t * 0.025 + ph * 1.7 + z * 0.1) * 0.0008 * sp;
      velocities[iz] += Math.sin(t * 0.022 + ph * 0.9 + x * 0.1) * 0.0008 * sp;

      const dist = Math.sqrt(x * x + y * y + z * z) || 0.01;
      const pull = Math.max(0, dist - cur.radius) * 0.002 + 0.0003;
      velocities[ix] -= (x / dist) * pull;
      velocities[iy] -= (y / dist) * pull;
      velocities[iz] -= (z / dist) * pull;

      if (bass > 0.05) {
        const b = bass * 0.02;
        velocities[ix] += (x / dist) * b;
        velocities[iy] += (y / dist) * b;
        velocities[iz] += (z / dist) * b;
      }

      if (currentState === "speaking" && mid > 0.1) {
        const pulse = Math.sin(t * 8 + ph);
        velocities[ix] += (x / dist) * mid * 0.012 * pulse;
        velocities[iy] += (y / dist) * mid * 0.012 * pulse;
      }

      velocities[ix] *= 0.992;
      velocities[iy] *= 0.992;
      velocities[iz] *= 0.992;

      positions[ix] += velocities[ix];
      positions[iy] += velocities[iy];
      positions[iz] += velocities[iz];
    }
    particleGeo.attributes.position.needsUpdate = true;

    // Material updates
    particleMat.size = cur.size;
    particleMat.opacity = cur.brightness;
    particleMat.color.copy(currentColor);

    // Connection lines
    const maxDist = 8 * (1 + bass * 0.5);
    const maxDist2 = maxDist * maxDist;
    const step = Math.max(1, Math.floor(N / 600));
    let segCount = 0;

    for (let i = 0; i < N && segCount < MAX_SEGS; i += step) {
      for (let j = i + step; j < N && segCount < MAX_SEGS; j += step) {
        const dx = positions[i * 3] - positions[j * 3];
        const dy = positions[i * 3 + 1] - positions[j * 3 + 1];
        const dz = positions[i * 3 + 2] - positions[j * 3 + 2];
        if (dx * dx + dy * dy + dz * dz < maxDist2) {
          const off = segCount * 6;
          linePositions[off] = positions[i * 3];
          linePositions[off + 1] = positions[i * 3 + 1];
          linePositions[off + 2] = positions[i * 3 + 2];
          linePositions[off + 3] = positions[j * 3];
          linePositions[off + 4] = positions[j * 3 + 1];
          linePositions[off + 5] = positions[j * 3 + 2];
          segCount++;
        }
      }
    }
    lineGeo.attributes.position.needsUpdate = true;
    lineGeo.setDrawRange(0, segCount * 2);
    lineMat.opacity = cur.lines * 0.12;

    // Electrons (thinking state)
    if (currentState === "thinking" && t - lastElectronSpawn > 60 && activeElectrons.length < 3) {
      const i = Math.floor(Math.random() * N);
      const j = Math.floor(Math.random() * N);
      activeElectrons.push({
        sx: positions[i * 3], sy: positions[i * 3 + 1], sz: positions[i * 3 + 2],
        ex: positions[j * 3], ey: positions[j * 3 + 1], ez: positions[j * 3 + 2],
        t: 0, speed: 0.003 + Math.random() * 0.003,
      });
      lastElectronSpawn = t;
    }

    let alive = 0;
    for (let k = activeElectrons.length - 1; k >= 0; k--) {
      const e = activeElectrons[k];
      e.t += e.speed;
      if (e.t >= 1) {
        activeElectrons.splice(k, 1);
        continue;
      }
      electronPos[alive * 3] = e.sx + (e.ex - e.sx) * e.t;
      electronPos[alive * 3 + 1] = e.sy + (e.ey - e.sy) * e.t;
      electronPos[alive * 3 + 2] = e.sz + (e.ez - e.sz) * e.t;
      alive++;
    }
    electronGeo.attributes.position.needsUpdate = true;
    electronGeo.setDrawRange(0, alive);

    // Camera orbit
    camera.position.x = Math.sin(t * 0.02) * 5;
    camera.position.y = Math.cos(t * 0.03) * 3;
    camera.lookAt(0, 0, cloudZ * 0.2);

    renderer.render(scene, camera);
  }

  animate();

  return {
    setState(state: OrbState) {
      if (state !== currentState) {
        transitionEnergy = 1.0;
        currentState = state;
        target = { ...STATE_TARGETS[state] };
      }
    },
    setAnalyser(node: AnalyserNode) {
      analyser = node;
      fftData = new Uint8Array(analyser.frequencyBinCount);
    },
  };
}
