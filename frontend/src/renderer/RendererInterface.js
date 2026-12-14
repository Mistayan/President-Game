/**
 * Abstract interface implemented by every tabletop renderer (2.5D today, 3D via AstrA).
 */
export class RendererInterface {
  /**
   * @param {HTMLElement} containerEl Full-bleed stage container (#table-stage)
   * @param {object} callbacks { onCardToggle, onCardDoubleClick, onPlaySelected, onFold, onConfirmGive }
   */
  mount(containerEl, callbacks) {
    throw new Error(`${this.constructor.name}.mount() must be implemented`);
  }

  unmount() {
    throw new Error(`${this.constructor.name}.unmount() must be implemented`);
  }

  resize(width, height) {
    // Optional override for WebGL / canvas renderers
  }

  /**
   * Render latest server-authoritative snapshot.
   * @param {object} snapshot Sanitized server state
   * @param {Set<string>} selectionSet Currently selected local card IDs
   * @param {Array<object>} perspectiveSeats Seats rotated clockwise with local player at index 0
   */
  renderState(snapshot, selectionSet, perspectiveSeats) {
    throw new Error(`${this.constructor.name}.renderState() must be implemented`);
  }

  /**
   * Trigger one-shot animations/VFX for incremental server events.
   * @param {Array<object>} events
   * @param {object} snapshot
   */
  handleEvents(events, snapshot) {
    // Optional override
  }

  /**
   * Apply table visual theme (e.g. "president", "classic") and revolution state.
   * @param {string} themeName
   * @param {boolean} isRevolution
   */
  setTheme(themeName, isRevolution = false) {
    // Optional override
  }
}
