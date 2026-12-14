/**
 * Pluggable renderer registry with WebGL detection and automatic fallback to "2d".
 */

export function hasWebGLSupport(doc = globalThis.document) {
  if (!doc || typeof doc.createElement !== "function") return false;
  try {
    const canvas = doc.createElement("canvas");
    // Three.js requires WebGL 2. Release the temporary context immediately.
    const context = canvas.getContext("webgl2");
    context?.getExtension?.("WEBGL_lose_context")?.loseContext();
    return Boolean(context);
  } catch {
    return false;
  }
}

export class RendererRegistry {
  constructor(webglChecker = hasWebGLSupport) {
    this._renderers = new Map();
    this._webglChecker = webglChecker;
  }

  /**
   * @param {string} id e.g. "2d" | "3d"
   * @param {{ label: string, create: Function, requiresWebGL?: boolean, priority?: number }} entry
   */
  registerRenderer(id, entry) {
    if (!id || typeof entry?.create !== "function") {
      throw new Error("Renderer registration requires an id and create() factory");
    }
    this._renderers.set(id, {
      id,
      label: entry.label || id,
      create: entry.create,
      requiresWebGL: Boolean(entry.requiresWebGL),
      priority: Number(entry.priority ?? 10),
    });
  }

  listRenderers() {
    const webglOk = this._webglChecker();
    return [...this._renderers.values()]
      .filter((r) => !r.requiresWebGL || webglOk)
      .sort((a, b) => b.priority - a.priority);
  }

  getDefaultRendererId() {
    const available = this.listRenderers();
    if (available.length > 0) return available[0].id;
    return this._renderers.has("2d") ? "2d" : null;
  }

  createRenderer(id) {
    const webglOk = this._webglChecker();
    let spec = this._renderers.get(id);
    if (!spec || (spec.requiresWebGL && !webglOk)) {
      const fallbackId = this.getDefaultRendererId();
      spec = fallbackId ? this._renderers.get(fallbackId) : null;
    }
    if (!spec) {
      throw new Error("No compatible tabletop renderer registered");
    }
    return { id: spec.id, instance: spec.create() };
  }
}
