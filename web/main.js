import { anglesAndRange, EARTH_RADII, indexAtTime, loadReceiver, parseStates, receiverFrame } from './recording.js';

const colors = ['#7ed6ff', '#ffc67a', '#a4eeb6', '#d4baff', '#ff98a7', '#f5e77f', '#7aead9', '#c1d0ff'];
const byId = id => document.getElementById(id);
const status = byId('status');
const angle = value => `${value.toFixed(1)}°`;
const km = new Intl.NumberFormat('en', { maximumFractionDigits: 0 });
const distance = metres => `${km.format(metres / 1000)} km`;
const clockTime = epoch => epoch.timestamp.slice(11, 23);
const duration = milliseconds => {
  const seconds = Math.round(milliseconds / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
};

function toWorld([x, y, z]) {
  // Three.js uses Y-up; this rotation preserves ECEF handedness and aligns the texture's prime meridian.
  return [x / 1e6, z / 1e6, -y / 1e6];
}

function createScene(THREE, OrbitControls, canvasHost, receiver, recording) {
  const scene = new THREE.Scene();
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.domElement.setAttribute('aria-hidden', 'true');
  canvasHost.append(renderer.domElement);

  const camera = new THREE.OrthographicCamera(-30, 30, 30, -30, 0.1, 400);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = false;
  controls.minZoom = 0.7;
  controls.maxZoom = 5;
  const campus = new THREE.Vector3(...toWorld(receiver));
  const campusDirection = campus.clone().normalize();
  const overview = campusDirection.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), 0.3).multiplyScalar(95);
  camera.position.copy(overview);
  controls.update();

  const earthMaterial = new THREE.MeshStandardMaterial({ color: 0x7eadd3, roughness: 1 });
  const earth = new THREE.Mesh(new THREE.SphereGeometry(1, 96, 64), earthMaterial);
  earth.scale.set(...EARTH_RADII);
  scene.add(new THREE.AmbientLight(0xdbe7ff, 2.3), earth);
  const light = new THREE.DirectionalLight(0xfff3df, 1.65);
  light.position.copy(overview).add(new THREE.Vector3(-12, 26, 24));
  scene.add(light);
  new THREE.TextureLoader().load('./assets/earth.jpg', texture => {
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
    earthMaterial.map = texture;
    earthMaterial.color.set(0xffffff);
    earthMaterial.needsUpdate = true;
    draw();
  });

  const markerGeometry = new THREE.SphereGeometry(0.24, 14, 10);
  const campusMarker = new THREE.Mesh(markerGeometry, new THREE.MeshBasicMaterial({ color: '#fff4cc' }));
  campusMarker.position.copy(campus).addScaledVector(campusDirection, 0.12);
  campusMarker.scale.setScalar(0.75);
  scene.add(campusMarker);

  function sceneLabel(text) {
    const label = document.createElement('span');
    label.className = 'scene-label';
    label.textContent = text;
    label.setAttribute('aria-hidden', 'true');
    canvasHost.append(label);
    return label;
  }

  const campusLabel = sceneLabel('Campus');
  const visuals = new Map(recording.satellites.map((satellite, index) => {
    const color = colors[index % colors.length];
    const points = [];
    let previous = null;
    for (const epoch of recording.epochs) {
      const state = epoch.states.get(satellite);
      if (state && previous && epoch.milliseconds - previous.time <= recording.gapThreshold) {
        points.push(...previous.position, ...toWorld(state.position));
      }
      previous = state ? { position: toWorld(state.position), time: epoch.milliseconds } : null;
    }
    const pathGeometry = new THREE.BufferGeometry();
    pathGeometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
    const path = new THREE.LineSegments(pathGeometry, new THREE.LineBasicMaterial({
      color, transparent: true, opacity: 0.7, depthWrite: false,
    }));
    const marker = new THREE.Mesh(markerGeometry, new THREE.MeshBasicMaterial({ color }));
    const sightGeometry = new THREE.BufferGeometry();
    sightGeometry.setAttribute('position', new THREE.Float32BufferAttribute([...campus.toArray(), 0, 0, 0], 3));
    const sightline = new THREE.Line(sightGeometry, new THREE.LineBasicMaterial({
      color, transparent: true, opacity: 0.55, depthWrite: false,
    }));
    sightline.frustumCulled = false;
    const label = sceneLabel(satellite);
    label.style.setProperty('--sat-color', color);
    scene.add(path, marker, sightline);
    return [satellite, { path, marker, sightline, label }];
  }));

  const radii = new THREE.Vector3(...EARTH_RADII);
  const towardCamera = new THREE.Vector3();
  const scaledPoint = new THREE.Vector3();
  const projected = new THREE.Vector3();
  let width = 1;
  let height = 1;
  let labelsVisible = true;

  function placeLabel(label, point, visible, placed) {
    label.hidden = true;
    if (!labelsVisible || !visible) return;
    projected.copy(point).project(camera);
    scaledPoint.copy(point).divide(radii);
    const alongRay = -scaledPoint.dot(towardCamera) / towardCamera.lengthSq();
    const behindEarth = alongRay > 0 && scaledPoint.addScaledVector(towardCamera, alongRay).lengthSq() < 1;
    const x = (projected.x + 1) * width / 2;
    const y = (1 - projected.y) * height / 2;
    if (behindEarth || x < 5 || x > width - 5 || y < 32 || y > height - 56) return;
    label.hidden = false;
    const w = label.offsetWidth;
    const h = label.offsetHeight;
    const candidates = [[x + 8, y - h / 2], [x - w - 8, y - h / 2], [x - w / 2, y - h - 7], [x - w / 2, y + 7]];
    const fit = candidates.find(([left, top]) =>
      left >= 5 && left + w <= width - 5 && top >= 33 && top + h <= height - 52 &&
      placed.every(rect => left > rect.right || left + w < rect.left || top > rect.bottom || top + h < rect.top)
    );
    if (fit) {
      const [left, top] = fit;
      placed.push({ left, top, right: left + w, bottom: top + h });
      label.style.transform = `translate(${left}px, ${top}px)`;
    }
    label.hidden = !fit;
  }

  function draw() {
    renderer.render(scene, camera);
    camera.getWorldDirection(towardCamera).negate().divide(radii);
    const placed = [];
    placeLabel(campusLabel, campusMarker.position, true, placed);
    for (const visual of visuals.values()) placeLabel(visual.label, visual.marker.position, visual.marker.visible, placed);
  }

  function resize() {
    width = Math.max(1, canvasHost.clientWidth);
    height = Math.max(1, canvasHost.clientHeight);
    const unitsPerPixel = 62 / Math.min(width, height);
    camera.left = -width * unitsPerPixel / 2;
    camera.right = -camera.left;
    camera.top = height * unitsPerPixel / 2;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    draw();
  }
  controls.addEventListener('change', draw);
  new ResizeObserver(resize).observe(canvasHost);
  resize();

  return {
    render(states, hidden, selected, options, inGap) {
      labelsVisible = options.labels;
      for (const [satellite, visual] of visuals) {
        const state = inGap ? null : states.get(satellite);
        const enabled = !hidden.has(satellite);
        const highlighted = satellite === selected;
        visual.path.visible = enabled && options.paths;
        visual.path.material.opacity = highlighted ? 0.98 : 0.7;
        visual.marker.visible = enabled && Boolean(state);
        visual.sightline.visible = visual.marker.visible && options.sightlines;
        visual.sightline.material.opacity = highlighted ? 0.95 : 0.55;
        visual.marker.scale.setScalar(highlighted ? 1.6 : 1);
        visual.label.classList.toggle('selected', highlighted);
        if (state) {
          visual.marker.position.set(...toWorld(state.position));
          const endpoints = visual.sightline.geometry.attributes.position;
          endpoints.setXYZ(1, visual.marker.position.x, visual.marker.position.y, visual.marker.position.z);
          endpoints.needsUpdate = true;
        }
      }
      draw();
    },
    setCamera(focus) {
      camera.position.copy(focus ? campusDirection.clone().multiplyScalar(95) : overview);
      camera.zoom = focus ? 1.4 : 1;
      camera.updateProjectionMatrix();
      controls.update();
      draw();
    },
  };
}

function wireReplay(view, receiver, recording) {
  const { epochs, satellites, offsets, gapThreshold } = recording;
  const frame = receiverFrame(receiver);
  const slider = byId('scrubber');
  const play = byId('play');
  const previous = byId('previous');
  const next = byId('next');
  const speed = byId('speed');
  const options = {
    paths: byId('show-paths'),
    sightlines: byId('show-sightlines'),
    labels: byId('show-labels'),
  };
  const details = ['azimuth', 'elevation', 'altitude', 'distance'].map(byId);
  const end = offsets.at(-1);
  const hidden = new Set();
  let index = 0;
  let selected = satellites.find(id => epochs[0].states.has(id));
  let playbackFrame = null;
  let playhead = 0;
  let lastTick = null;
  let inGap = false;

  const rows = new Map(satellites.map((satellite, number) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td><div class="satellite-control">
        <input type="checkbox" checked>
        <span class="satellite-swatch" aria-hidden="true"></span>
        <button type="button" aria-pressed="false"></button>
      </div></td>
      <td></td>`;
    const toggle = row.querySelector('input');
    toggle.setAttribute('aria-label', `Show ${satellite}`);
    const button = row.querySelector('button');
    button.textContent = satellite;
    row.style.setProperty('--sat-color', colors[number % colors.length]);
    byId('satellite-list').append(row);

    toggle.addEventListener('change', () => {
      if (toggle.checked) hidden.delete(satellite);
      else hidden.add(satellite);
      update();
    });
    button.addEventListener('click', () => {
      selected = satellite;
      update();
    });
    return [satellite, { row, button, elevation: row.lastElementChild }];
  }));

  function update() {
    const epoch = epochs[index];
    const time = clockTime(epoch);
    byId('clock').value = time;
    byId('elapsed').textContent = `${duration(offsets[index])} / ${duration(end)} elapsed`;
    byId('observed-count').textContent = `${inGap ? 0 : epoch.states.size} / ${satellites.length} observed`;
    slider.value = index;
    slider.setAttribute('aria-valuetext', `${time} GPS, observation ${index + 1} of ${epochs.length}`);
    previous.disabled = index === 0;
    next.disabled = index === epochs.length - 1;

    let selectedState;
    for (const [satellite, elements] of rows) {
      const state = inGap ? null : epoch.states.get(satellite);
      const geometry = state && anglesAndRange(state.position, receiver, frame);
      const isSelected = selected === satellite;
      elements.row.classList.toggle('selected', isSelected);
      elements.row.classList.toggle('missing', !geometry);
      elements.button.setAttribute('aria-pressed', String(isSelected));
      elements.elevation.textContent = geometry ? angle(geometry.elevation) : 'Not observed';
      if (isSelected && geometry) selectedState = { ...geometry, altitude: state.altitude };
    }
    byId('details-heading').textContent = `${selected} details`;
    byId('details-status').textContent = selectedState ? 'Angles and range from campus.' : 'No observation at this time.';
    const values = selectedState
      ? [angle(selectedState.azimuth), angle(selectedState.elevation), distance(selectedState.altitude), distance(selectedState.distance)]
      : ['—', '—', '—', '—'];
    details.forEach((element, i) => { element.textContent = values[i]; });
    view.render(epoch.states, hidden, selected, {
      paths: options.paths.checked, sightlines: options.sightlines.checked, labels: options.labels.checked,
    }, inGap);
  }

  function setPlaying(playing) {
    play.querySelector('span').textContent = playing ? 'Pause' : 'Play';
    byId('play-icon').querySelector('path').setAttribute('d', playing ? 'M7 4v12m6-12v12' : 'm7 4 9 6-9 6z');
  }

  function pause() {
    if (playbackFrame !== null) cancelAnimationFrame(playbackFrame);
    playbackFrame = null;
    lastTick = null;
    setPlaying(false);
  }

  function seek(target) {
    pause();
    index = Math.max(0, Math.min(epochs.length - 1, target));
    playhead = offsets[index];
    inGap = false;
    update();
  }

  function tick(now) {
    if (lastTick !== null) playhead = Math.min(end, playhead + (now - lastTick) * Number(speed.value));
    lastTick = now;
    const targetIndex = indexAtTime(offsets, playhead);
    const gap = playhead - offsets[targetIndex] > gapThreshold;
    if (targetIndex !== index || gap !== inGap) {
      index = targetIndex;
      inGap = gap;
      update();
    }
    if (playhead < end) playbackFrame = requestAnimationFrame(tick);
    else pause();
  }

  play.addEventListener('click', () => {
    if (playbackFrame !== null) {
      pause();
      return;
    }
    if (index === epochs.length - 1) seek(0);
    setPlaying(true);
    playbackFrame = requestAnimationFrame(tick);
  });
  previous.addEventListener('click', () => seek(index - 1));
  next.addEventListener('click', () => seek(index + 1));
  slider.addEventListener('input', () => seek(Number(slider.value)));
  Object.values(options).forEach(option => option.addEventListener('change', update));
  byId('focus-camera').addEventListener('click', () => view.setCamera(true));
  byId('reset-camera').addEventListener('click', () => view.setCamera(false));
  byId('start-time').textContent = clockTime(epochs[0]).slice(0, 8);
  byId('end-time').textContent = clockTime(epochs.at(-1)).slice(0, 8);
  byId('recording-summary').textContent = `${km.format(epochs.length)} epochs · ${(end / 60000).toFixed(0)} min`;
  slider.max = epochs.length - 1;
  slider.disabled = epochs.length < 2;
  document.querySelectorAll('fieldset').forEach(fieldset => { fieldset.disabled = false; });
  play.disabled = epochs.length < 2;
  update();
}

async function loadRecording() {
  const response = await fetch('../gnss-logs/campus_GPS_L1_satellite_states.csv');
  if (!response.ok) throw new Error(`Could not load the L1 satellite export (HTTP ${response.status}).`);
  return parseStates(await response.text());
}

async function start() {
  try {
    const [THREE, { OrbitControls }, recording, receiver] = await Promise.all([
      import('three'),
      import('three/addons/controls/OrbitControls.js'),
      loadRecording(),
      loadReceiver('../gnss-logs/campus.obs'),
    ]);
    const view = createScene(THREE, OrbitControls, byId('scene'), receiver, recording);
    wireReplay(view, receiver, recording);
    status.hidden = true;
  } catch (error) {
    status.textContent = `Could not open the 3D replay. ${error.message}`;
    byId('recording-summary').textContent = 'Replay unavailable';
  }
}

start();
