import * as T from "three";
import { bloom, cardArt, crest, feltShade, grain, paint } from "./arenaArt.js";

// One owner per mount, including shared resources of detached animation meshes.
export class ArenaAssets {
  resources = new Set();
  faces = new Map();
  labels = [];

  own(resource) {
    this.resources.add(resource);
    return resource;
  }

  dispose() {
    for (const resource of this.resources) resource.dispose();
    this.resources.clear();
    this.faces.clear();
    this.labels.length = 0;
  }

  resetFaces() {
    for (const [front, dim] of this.faces.values()) {
      for (const resource of [front.map, front, dim]) {
        resource.dispose();
        this.resources.delete(resource);
      }
    }
    this.faces.clear();
  }

  standard(color, params) {
    return this.own(new T.MeshStandardMaterial({ color, ...params }));
  }

  basic(color, params) {
    return this.own(new T.MeshBasicMaterial({ color, ...params }));
  }

  init() {
    this.plane = this.own(new T.PlaneGeometry());
    this.glow = this.own(bloom());
    this.gold = this.standard(0xffcd56, { metalness: 0.39, emissive: 0x995400 });
    this.silver = this.standard(0xbfd2ef, { metalness: 0.35 });
    this.iron = this.standard(0x69717d);
    this.token = this.own(new T.CylinderGeometry(0.5, 0.5, 0.2, 10).rotateX(Math.PI / 2));
    const crown = new T.Shape();
    crown.moveTo(-0.4, -0.32);
    crown.lineTo(-0.5, 0.28);
    crown.lineTo(-0.2, 0);
    crown.lineTo(0, 0.48);
    crown.lineTo(0.2, 0);
    crown.lineTo(0.5, 0.28);
    crown.lineTo(0.4, -0.32);
    this.crown = this.own(new T.ExtrudeGeometry(crown, {
      depth: 0.1, bevelSize: 0.04, bevelThickness: 0.03, bevelSegments: 2,
    }));
    this.cardGeometry = this.own(cardGeometry());
    this.edge = this.standard(0xdacdb1);
    this.back = this.standard(0xffffff, { map: this.own(cardArt()), roughness: 0.56 });
    this.halo = this.basic(0xffbf22, {
      map: this.glow, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
    });
  }

  card(desc, dim = false, highlight = false) {
    let front = this.back;
    if (desc) {
      if (!this.faces.has(desc.id)) {
        const map = this.own(cardArt(desc));
        this.faces.set(desc.id, [
          this.standard(0xffffff, { map, roughness: 0.49 }),
          this.standard(0x9ca6af, { map, roughness: 0.7 }),
        ]);
      }
      front = this.faces.get(desc.id)[Number(dim)];
    }
    const card = new T.Mesh(this.cardGeometry, [this.back, front, highlight ? this.gold : this.edge]);
    card.castShadow = true;
    card.receiveShadow = true;
    return card;
  }

  label(index, key, draw) {
    if (!this.labels[index]) {
      const map = this.own(paint(512, 152, () => {}));
      const mat = this.own(new T.SpriteMaterial({ map, depthTest: false, depthWrite: false }));
      this.labels[index] = new T.Sprite(mat);
    }
    const label = this.labels[index];
    if (key !== label.userData.key) {
      const map = label.material.map;
      const ctx = map.image.getContext("2d");
      ctx.clearRect(0, 0, 512, 152);
      draw(ctx);
      map.needsUpdate = true;
      label.userData.key = key;
    }
    label.renderOrder = 10;
    return label;
  }

  table(scene) {
    const table = new T.Group();
    scene.add(table);
    const wood = this.own(grain(true));
    const weave = this.own(grain(false));
    const rail = this.standard(0x793922, { map: wood, bumpMap: wood, bumpScale: 0.35, roughness: 0.42 });
    this.trim = this.standard(0xe9b86a, { metalness: 0.53, roughness: 0.35 });
    this.felt = this.standard(0x11634e, {
      map: weave, roughnessMap: weave, bumpMap: weave, bumpScale: 0.23,
    });
    this.led = this.basic(0x64ffcf);
    const surface = new T.Mesh(this.own(new T.CircleGeometry(1, 160)), this.felt);
    surface.receiveShadow = true;
    table.add(surface);
    const shade = new T.Mesh(surface.geometry, this.basic(0xffffff, {
      map: this.own(feltShade()), transparent: true, depthWrite: false,
    }));
    shade.renderOrder = -2;
    shade.position.z = 0.001;
    table.add(shade);
    function ring(geometry, material, z) {
      const mesh = new T.Mesh(geometry, material);
      mesh.position.z = z;
      table.add(mesh);
      return mesh;
    }
    const tube = (r, t, mat, z) => ring(this.own(new T.TorusGeometry(r, t, 14, 160)), mat, z);
    tube(1.012, 0.056, rail, -0.019);
    tube(1.051, 0.006, this.trim, 0.021);
    const inlay = this.own(new T.CircleGeometry(0.012, 4));
    for (let i = 0; i < 40; i++) {
      const angle = i * Math.PI / 20;
      const pin = new T.Mesh(inlay, this.trim);
      pin.position.set(1.012 * Math.cos(angle), 1.012 * Math.sin(angle), 0.038);
      pin.rotation.z = angle;
      pin.scale.y = i % 5 ? 0.65 : 2;
      table.add(pin);
    }
    tube(0.97, 0.006, this.trim, 0.02);
    tube(0.949, 0.0045, this.led, 0.004);
    tube(0.858, 0.0016, this.trim, 0.003);
    tube(0.846, 0.001, this.trim, 0.003);
    this.chase = ring(this.own(new T.RingGeometry(0.939, 0.944, 64, 1, 0, 0.61)), this.led, 0.007);
    this.wash = this.basic(0x64ffcf, {
      transparent: true, opacity: 0.14, blending: T.AdditiveBlending, depthWrite: false,
    });
    for (let i = 1; i <= 5; i++) {
      ring(this.own(new T.RingGeometry(0.945 - i * 0.009, 0.953, 160)), this.wash, 0.005);
    }
    const seal = new T.Mesh(this.plane, this.basic(0xffda86, {
      map: this.own(crest()), transparent: true, opacity: 0.34, depthWrite: false,
    }));
    scene.add(seal);
    const backdrop = new T.Mesh(this.plane, this.basic(0x504059, {
      map: this.glow, transparent: true, depthWrite: false,
    }));
    backdrop.renderOrder = -3;
    backdrop.position.z = -150;
    scene.add(backdrop);
    return { table, seal, backdrop };
  }
}

// ExtrudeGeometry emits the bottom cap then the top cap, followed by the bevel.
function cardGeometry() {
  const shape = new T.Shape();
  const r = 0.065;
  shape.moveTo(-0.5 + r, -0.71);
  for (const [i, x, y] of [[0, 1, -1], [1, 1, 1], [2, -1, 1], [3, -1, -1]]) {
    shape.absarc(x * (0.5 - r), y * (0.71 - r), r, (i - 1) * Math.PI / 2, i * Math.PI / 2);
  }
  const geo = new T.ExtrudeGeometry(shape, {
    depth: 0.006, bevelSize: 0.009, bevelThickness: 0.004, bevelSegments: 2, curveSegments: 4,
  });
  const [caps, side] = geo.groups;
  geo.clearGroups();
  geo.addGroup(0, caps.count / 2, 0);
  geo.addGroup(caps.count / 2, caps.count / 2, 1);
  geo.addGroup(side.start, side.count, 2);
  const { position, uv } = geo.attributes;
  for (let i = 0; i < caps.count; i++) {
    uv.setXY(i, 0.5 + position.getX(i), 0.5 + position.getY(i) / 1.42);
  }
  return geo;
}
