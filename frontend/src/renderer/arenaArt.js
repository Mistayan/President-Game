import * as T from "three";

export function paint(width, height, draw) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  draw(ctx, width, height);
  const texture = new T.CanvasTexture(canvas);
  texture.colorSpace = T.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

export function grain(wood) {
  const texture = paint(512, 512, (ctx, w, h) => {
    const pixels = ctx.createImageData(w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const i = (x + y * w) * 4;
        const weave = ((x + (y & 2)) % 4 < 2 ? 1 : -1) * 13;
        const curl = y + 6 * Math.sin(x * Math.PI / 128 + Math.sin(y / 16));
        const v = wood
          ? 165 + 30 * Math.sin(curl * 0.8) + 35 * Math.sin(curl * 0.24)
          : 211 + weave + 24 * Math.random();
        pixels.data[i] = pixels.data[i + 1] = pixels.data[i + 2] = v;
        pixels.data[i + 3] = 255;
      }
    }
    ctx.putImageData(pixels, 0, 0);
  });
  texture.wrapS = texture.wrapT = T.RepeatWrapping;
  texture.repeat.set(wood ? 12 : 4, wood ? 1 : 3);
  return texture;
}

function border(ctx, x, y, w, h, radius, color, weight) {
  ctx.strokeStyle = color;
  ctx.lineWidth = weight;
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, radius);
  ctx.stroke();
}

function rosette(ctx, n, radius, color) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  for (let i = 0; i < n; i++) {
    ctx.rotate(Math.PI / n);
    ctx.beginPath();
    ctx.ellipse(0, 0, radius, radius * 0.37, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

export function cardArt(card) {
  return paint(384, 544, (c, w, h) => {
    const paper = c.createLinearGradient(0, 0, w, h);
    paper.addColorStop(0, "#fffdf2");
    paper.addColorStop(0.45, "#ffffff");
    paper.addColorStop(1, "#eae3d3");
    c.fillStyle = paper;
    c.fillRect(0, 0, w, h);
    if (!card) {
      c.fillStyle = "#0b2541";
      c.fillRect(12, 12, w - 24, h - 24);
      border(c, 21, 21, 342, 502, 8, "#ebc885", 4);
      border(c, 30, 30, 324, 484, 10, "#ebc885", 1);
      c.translate(w / 2, h / 2);
      for (const y of [-139, 139]) {
        c.save();
        c.translate(0, y);
        rosette(c, 14, 99, "#bc985a");
        c.restore();
      }
      rosette(c, 24, 152, "#68adae");
      c.fillStyle = "#ffda88";
      c.font = "96px Georgia";
      c.fillText("♠", 0, 0);
      return;
    }
    const ink = card.isRed ? "#c1193c" : "#101c30";
    border(c, 9, 9, w - 18, h - 18, 19, "#dcd5c7", 3);
    for (let side = 0; side < 2; side++) {
      c.fillStyle = ink;
      c.font = "bold 84px Georgia";
      c.fillText(card.rank, 55, 62, 89);
      c.font = "74px Georgia";
      c.fillText(card.symbol, 55, 138, 73);
      c.translate(w, h);
      c.rotate(Math.PI);
    }
    c.translate(w / 2, h / 2);
    rosette(c, 18, 129, "#c8ac6a32");
    c.font = "205px Georgia";
    c.fillText(card.symbol, 0, 5, 200);
  });
}

export function crest() {
  return paint(768, 768, c => {
    c.translate(384, 384);
    rosette(c, 32, 262, "#ffffff66");
    c.strokeStyle = "#fff";
    c.fillStyle = "#fff";
    for (const r of [274, 282, 357, 364]) {
      c.beginPath();
      c.arc(0, 0, r, 0, Math.PI * 2);
      c.stroke();
    }
    for (let i = 1; i <= 80; i++) {
      c.rotate(Math.PI / 40);
      if (i % 20) c.fillRect(-2, 310, 4, i % 5 ? 10 : 24);
      else {
        c.font = "56px Georgia";
        c.fillText("♠♥♣♦"[i / 20 - 1], 0, -320);
      }
    }
  });
}

export function bloom() {
  return paint(128, 128, c => {
    const gradient = c.createRadialGradient(64, 64, 0, 64, 64, 64);
    gradient.addColorStop(0, "white");
    gradient.addColorStop(0.45, "#ffffff55");
    gradient.addColorStop(1, "#ffffff00");
    c.fillStyle = gradient;
    c.fillRect(0, 0, 128, 128);
  });
}

export function feltShade() {
  return paint(512, 512, c => {
    const gradient = c.createRadialGradient(253, 209, 15, 256, 256, 256);
    gradient.addColorStop(0, "#00101900");
    gradient.addColorStop(0.65, "#00101933");
    gradient.addColorStop(0.9, "#001019aa");
    gradient.addColorStop(1, "#001019c6");
    c.fillStyle = gradient;
    c.fillRect(0, 0, 512, 512);
  });
}

export function seatLabel(c, seat, active, ranks) {
  const status = seat.won ? "FINI" : seat.skipReason?.startsWith("TA_GUEULE") ? "TA GUEULE"
    : seat.folded ? "PASSÉ" : seat.isHuman && !seat.connected ? "HORS LIGNE"
    : ranks && seat.rank ? seat.rank : "";
  const role = seat.isHost ? "Hôte" : seat.isHuman ? "Joueur" : "IA";
  c.fillStyle = active ? "#302817" : "#091523";
  border(c, 6, 6, 500, 140, 38, active ? "#ffd671" : "#a7bdc58c", active ? 9 : 3);
  c.fill();
  c.fillStyle = "#fffaf1";
  c.font = "bold 47px Segoe UI";
  c.fillText(seat.name, 211, 49, 343);
  c.fillStyle = active ? "#ffda8e" : "#b9d1db";
  c.font = "bold 33px Segoe UI";
  c.fillText(status ? role + "  ·  " + status : role, 211, 106, 353);
  c.fillStyle = "#ffdc94";
  c.font = "bold 56px Georgia";
  c.fillText(seat.cardCount, 446, 78, 83);
}
