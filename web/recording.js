const SEMI_MAJOR_M = 6_378_137;
const FLATTENING = 1 / 298.257223563;
const ECCENTRICITY_SQUARED = FLATTENING * (2 - FLATTENING);
export const EARTH_RADII = [SEMI_MAJOR_M, SEMI_MAJOR_M * (1 - FLATTENING), SEMI_MAJOR_M]
  .map(radius => radius / 1e6);

export function parseStates(csv) {
  const [header, ...rows] = csv.trim().split(/\r?\n/);
  const columns = header.split(',');
  const fields = [
    'satellite', 'observation_epoch_gps', 'x_m', 'y_m', 'z_m', 'ellipsoidal_height_m',
  ].map(column => columns.indexOf(column));
  if (fields.includes(-1)) throw new Error('The satellite export is missing required columns.');

  const epochsByTime = new Map();
  const satellites = new Set();
  for (const row of rows) {
    const values = row.split(',');
    const [satellite, timestamp, x, y, z, height] = fields.map(field => values[field]);
    const position = [Number(x), Number(y), Number(z)];
    if (!satellite || !timestamp || !position.every(Number.isFinite) || !Number.isFinite(Number(height))) {
      throw new Error('The satellite export contains an invalid state.');
    }
    if (!epochsByTime.has(timestamp)) {
      // Date arithmetic uses a UTC-shaped timestamp to preserve the GPS clock, without a time-scale conversion.
      const milliseconds = Date.parse(`${timestamp.slice(0, 23)}Z`);
      if (!Number.isFinite(milliseconds)) throw new Error('The satellite export contains an invalid GPS time.');
      epochsByTime.set(timestamp, { timestamp, milliseconds, states: new Map() });
    }
    epochsByTime.get(timestamp).states.set(satellite, { position, altitude: Number(height) });
    satellites.add(satellite);
  }

  const epochs = [...epochsByTime.values()].sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  if (!epochs.length) throw new Error('The satellite export contains no observations.');
  const offsets = epochs.map(epoch => epoch.milliseconds - epochs[0].milliseconds);
  const intervals = offsets.slice(1).map((offset, i) => offset - offsets[i]).sort((a, b) => a - b);
  const gapThreshold = 1.5 * (intervals[Math.floor(intervals.length / 2)] ?? 1000);
  return { epochs, satellites: [...satellites].sort(), offsets, gapThreshold };
}

export async function loadReceiver(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not load the receiver's RINEX header (HTTP ${response.status}).`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (buffer + value).split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        const label = line.slice(60).trim();
        if (label === 'END OF HEADER') throw new Error('The RINEX header has no approximate receiver position.');
        if (label !== 'APPROX POSITION XYZ') continue;
        const coordinates = line.slice(0, 60).trim().split(/\s+/).map(Number);
        if (coordinates.length === 3 && coordinates.every(Number.isFinite) && Math.hypot(...coordinates) > 0) {
          return coordinates;
        }
        throw new Error('The approximate receiver position in the RINEX header is invalid.');
      }
    }
  } finally {
    await reader.cancel();
  }
  throw new Error('The RINEX header has no approximate receiver position.');
}

export function receiverFrame([x, y, z]) {
  const longitude = Math.atan2(y, x);
  const horizontal = Math.hypot(x, y);
  let latitude = Math.atan2(z, horizontal * (1 - ECCENTRICITY_SQUARED));
  for (let iteration = 0; iteration < 10; iteration++) {
    const sinLatitude = Math.sin(latitude);
    const primeVertical = SEMI_MAJOR_M / Math.sqrt(1 - ECCENTRICITY_SQUARED * sinLatitude ** 2);
    latitude = Math.atan2(z + ECCENTRICITY_SQUARED * primeVertical * sinLatitude, horizontal);
  }
  const sinLat = Math.sin(latitude);
  const cosLat = Math.cos(latitude);
  const sinLon = Math.sin(longitude);
  const cosLon = Math.cos(longitude);
  return [
    [-sinLon, cosLon, 0],
    [-sinLat * cosLon, -sinLat * sinLon, cosLat],
    [cosLat * cosLon, cosLat * sinLon, sinLat],
  ];
}

export function anglesAndRange(position, receiver, frame) {
  const delta = position.map((value, index) => value - receiver[index]);
  const [east, north, up] = frame.map(axis => axis.reduce((sum, value, i) => sum + value * delta[i], 0));
  const degrees = 180 / Math.PI;
  return {
    azimuth: (Math.atan2(east, north) * degrees + 360) % 360,
    elevation: Math.atan2(up, Math.hypot(east, north)) * degrees,
    distance: Math.hypot(...delta),
  };
}

export function indexAtTime(offsets, time) {
  let low = 0;
  let high = offsets.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (offsets[middle] <= time) low = middle;
    else high = middle - 1;
  }
  return low;
}
