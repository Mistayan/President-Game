const emerald = { felt: 0x11634e, trim: 0xe9b86a, light: 0x64ffcf, direction: 1 };
const sapphire = { felt: 0x143e78, trim: 0xc3d9ef, light: 0x65ceff, direction: 1 };
const lava = { felt: 0x87132a, trim: 0xffae46, light: 0xff3926, direction: -1 };

export function arenaTheme(name, revolution) {
  return revolution ? lava : name === "classic" ? sapphire : emerald;
}

// Orthographic screen units, relative to the centre of the unobstructed stage.
export const tilt = 0.53;

export function handLayout(width, height, count) {
  const maxSize = Math.min(115, height * 0.172, width * 0.21);
  const rows = Math.min(2, Math.max(1, Math.ceil(count * maxSize * 0.32 / width)));
  const size = rows === 2 ? Math.min(maxSize, height * 0.13) : maxSize;
  const cols = Math.ceil(count / rows);
  return Array.from({ length: count }, (_, i) => {
    const row = Math.floor(i / cols);
    const n = Math.min(cols, count - row * cols);
    const offset = i % cols - (n - 1) / 2;
    const spread = Math.min(size * 0.73, (width * 0.97 - size * 1.28) / Math.max(1, n - 1));
    const t = offset / Math.max(4, (n - 1) / 2);
    const rise = size * (0.86 + 0.26 * (1 - t * t) + (rows - row - 1) * 0.58);
    return {
      x: offset * spread,
      y: -height / 2 + rise,
      // Cards face the camera. Cancel the fan's change in depth along its curve.
      z: size * 0.47 + rise * Math.sin(tilt) + i * size * 0.018,
      angle: -t * 0.17,
      size,
    };
  });
}

export function seatLayout(width, height, count) {
  const dense = count > 6;
  const badge = Math.min(172, height * (dense ? 0.17 : 0.29), width / Math.max(3.35, count * 0.47));
  const span = count < 3 ? 0.86 : dense ? 2.03 : 1.64;
  return Array.from({ length: count }, (_, i) => {
    const a = count === 1 ? 0 : (2 * i / (count - 1) - 1) * span;
    return {
      x: (width * 0.47 - badge / 2) * Math.sin(a),
      y: height * (0.112 + 0.29 * Math.cos(a)),
      angle: a,
      badge,
    };
  });
}
