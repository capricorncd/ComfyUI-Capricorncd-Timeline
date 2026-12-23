import { EventEmitter } from './EventEmitter.js';
import '../components/DropdownButton.js';
import { bindDragSession, clamp, formatTime as _formatTime, isEditingField, TRACK_TYPES, trackTypeLabel } from './utils.js';
import { iconHtml } from '../cap_icons.js';
import { Track } from './Track.js';
import { TimeRuler } from './TimeRuler.js';
import { PlayHead } from './PlayHead.js';
import { t as i18nT } from '../i18n/timeline_widget.js';

const BASE_PPS = 100; // pixels per second at zoom = 1
const SNAP_EDGE_PX = 8;

export class Timeline extends EventEmitter {
  /**
   * @param {string|HTMLElement} container
   * @param {object} [options]
   * @param {number} [options.duration=120]  total timeline length (seconds)
   * @param {number} [options.zoom=1]        initial zoom level
   * @param {number} [options.minZoom=0.05]
   * @param {number} [options.maxZoom=20]
   */
  constructor(container, options = {}) {
    super();
    this._container = typeof container === 'string'
      ? document.querySelector(container)
      : container;
    this._endSeekScrub = null;

    if (!this._container) throw new Error('Timeline: container not found');

    this.duration    = options.duration   ?? 120;
    this.audioEnvelopeEnabled = options.audioEnvelopeEnabled ?? false;
    this.fps         = options.fps        ?? 24;
    this.timeFormat  = options.timeFormat ?? 'frames'; // 'frames' | 'ms'
    this._zoom      = options.zoom      ?? 1;
    this.minZoom    = options.minZoom   ?? 0.05;
    this.maxZoom    = options.maxZoom   ?? 20;
    this.currentTime  = 0;
    this.tracks       = [];
    this._mainTrackId = null; // the primary (center) track separating overlays from audio
    this._selected    = null;
    this._selectedIds = new Set();
    this.addTrackTypes = options.addTrackTypes ?? null; // e.g. ['image','audio']
    this.playEndTime = Number.isFinite(Number(options.playEndTime)) && Number(options.playEndTime) > 0
      ? Number(options.playEndTime)
      : null;
    this._playing   = false;
    this._rafId     = null;
    this._lastTs    = null;

    this._buildDOM();
    this._bindEvents();
    this._onThemeChange = () => this._ruler.render();
    window.addEventListener('cap-theme-change', this._onThemeChange);
    this._refresh();
  }

  // ─── public getters ───────────────────────────────────────────────────────

  get pixelsPerSecond() { return BASE_PPS * this._zoom; }
  get startInset() { return 10; }
  /** Scrollable width: at least one viewport wide (matches ruler canvas). */
  get totalWidth() {
    const contentW = this.duration * this.pixelsPerSecond;
    const viewW = (this.scrollEl?.clientWidth ?? 0) - this.startInset;
    return Math.max(contentW, viewW);
  }

  /** Latest end time among all clips on all tracks. */
  _contentEndTime() {
    let maxEnd = 0;
    for (const track of this.tracks) {
      for (const clip of track.clips) {
        maxEnd = Math.max(maxEnd, clip.endTime);
      }
    }
    return maxEnd;
  }

  /**
   * Optional soft play/seek end (seconds). When set, playback and seeking
   * clamp here while the visual timeline may still extend further (e.g.
   * gen-edit out-of-bounds region past the parent clip duration).
   */
  setPlayEndTime(secs) {
    const n = Number(secs);
    this.playEndTime = Number.isFinite(n) && n > 0 ? n : null;
    this._clampCurrentTime();
  }

  /** Playhead / seek cannot move past playEndTime (if set), else last clip end. */
  _seekMaxTime() {
    if (Number.isFinite(this.playEndTime) && this.playEndTime > 0) {
      return Math.min(this.playEndTime, Math.max(this.duration, this.playEndTime));
    }
    const end = this._contentEndTime();
    return end > 0 ? end : this.duration;
  }

  /** Snap seconds to the nearest frame boundary (matches clip drag/trim). */
  _snapTime(secs) {
    const fps = Math.max(1, this.fps || 24);
    return Math.round(secs * fps) / fps;
  }

  _seekSnapTime() {
    return this._snapTime(this.currentTime);
  }

  _snapSeekToClipEdges(time) {
    const threshold = SNAP_EDGE_PX / this.pixelsPerSecond;
    let best = this._snapTime(time);
    let bestDist = threshold;
    for (const track of this.tracks) {
      for (const clip of track.clips) {
        for (const edge of [clip.startTime, clip.endTime]) {
          const distance = Math.abs(time - edge);
          if (distance < bestDist) {
            best = edge;
            bestDist = distance;
          }
        }
      }
    }
    return this._snapTime(best);
  }

  _clipSnapTimes(excludeClip, excludeIds = null) {
    const times = [];
    for (const track of this.tracks) {
      for (const clip of track.clips) {
        if (excludeClip && clip.id === excludeClip.id) continue;
        if (excludeIds?.has(clip.id)) continue;
        times.push(clip.startTime, clip.endTime);
      }
    }
    times.push(this._seekSnapTime());
    if (Number.isFinite(this.playEndTime) && this.playEndTime > 0) {
      times.push(this.playEndTime);
    }
    return times;
  }

  /**
   * Magnetically snap a moving clip's start so its start or end aligns with
   * another clip edge or the seek line. Returns the (possibly unchanged) start
   * and the guide time to draw, or null when nothing is in range.
   */
  _snapMoveToClipEdges(clip, desiredStart) {
    const threshold = SNAP_EDGE_PX / this.pixelsPerSecond;
    if (!(threshold > 0)) return { start: desiredStart, guide: null };
    const dur = clip.duration;
    const desiredEnd = desiredStart + dur;
    let bestDist = threshold;
    let bestStart = desiredStart;
    let guide = null;
    for (const t of this._clipSnapTimes(clip)) {
      const dStart = Math.abs(desiredStart - t);
      if (dStart < bestDist) {
        bestDist = dStart;
        bestStart = t;
        guide = t;
      }
      const dEnd = Math.abs(desiredEnd - t);
      if (dEnd < bestDist) {
        bestDist = dEnd;
        bestStart = t - dur;
        guide = t;
      }
    }
    if (guide == null) return { start: desiredStart, guide: null };
    return { start: this._snapTime(bestStart), guide };
  }

  _snapEdgeTime(clip, time) {
    const threshold = SNAP_EDGE_PX / this.pixelsPerSecond;
    if (!(threshold > 0)) return time;
    let bestDist = threshold;
    let best = time;
    for (const t of this._clipSnapTimes(clip)) {
      const d = Math.abs(time - t);
      if (d < bestDist) {
        bestDist = d;
        best = t;
      }
    }
    return this._snapTime(best);
  }

  _alignedClipEdge(clip, time = null) {
    const fps = Math.max(1, this.fps || 24);
    const eps = 0.51 / fps;
    const edges = time == null ? [clip.startTime, clip.endTime] : [time];
    for (const t of this._clipSnapTimes(clip)) {
      for (const edge of edges) {
        if (Math.abs(edge - t) <= eps) return t;
      }
    }
    return null;
  }

  _showSnapGuide(time) {
    if (!Number.isFinite(time)) {
      this._hideSnapGuide();
      return;
    }
    if (!this._snapGuideEl) {
      this._snapGuideEl = el('div', 'tl-snap-guide');
      this._contentEl.appendChild(this._snapGuideEl);
    }
    this._snapGuideEl.hidden = false;
    this._snapGuideEl.style.transform = `translateX(${time * this.pixelsPerSecond}px)`;
  }

  _hideSnapGuide() {
    if (this._snapGuideEl) this._snapGuideEl.hidden = true;
  }

  /** Current playhead position as a frame index. */
  _frameAtTime(secs) {
    const fps = Math.max(1, this.fps || 24);
    return Math.round(secs * fps);
  }

  _stepSeekByFrames(delta) {
    const fps = Math.max(1, this.fps || 24);
    const maxFrame = Math.round(this._seekMaxTime() * fps);
    const frame = clamp(this._frameAtTime(this.currentTime) + delta, 0, maxFrame);
    this.setCurrentTime(frame / fps);
  }

  // ─── DOM construction ─────────────────────────────────────────────────────

  _buildDOM() {
    const c = this._container;
    c.classList.add('tl-root');
    if (!c.hasAttribute('tabindex')) c.tabIndex = -1;
    c.innerHTML = '';

    // ── Toolbar ──────────────────────────────────────────────────────────────
    this.toolbarEl = el('div', 'tl-toolbar');

    // Playback group can be moved by host applications (e.g. into a footer).
    this.playbackControlsEl = el('div', 'tl-playback-controls');

    // Play/Pause
    this._playBtn = el('cap-button', 'tl-btn-play');
    this._playBtn.setAttribute('shape', 'circle');
    this._playBtn.setAttribute('variant', 'primary');
    this._playBtn.setAttribute('aria-pressed', 'false');
    this._playBtn.innerHTML = icon('play');
    this._playBtn.title = 'Play / Pause  (Space)';
    this._playBtn.setAttribute('aria-label', this._playBtn.title);
    this._playBtn.addEventListener('click', () => this.togglePlay());
    this.playbackControlsEl.appendChild(this._playBtn);

    // Stop (return to 0)
    this._stopBtn = el('cap-button', 'tl-btn-stop');
    this._stopBtn.setAttribute('shape', 'square');
    this._stopBtn.innerHTML = icon('stop');
    this._stopBtn.title = 'Stop';
    this._stopBtn.setAttribute('aria-label', this._stopBtn.title);
    this._stopBtn.addEventListener('click', () => { this.pause(); this.setCurrentTime(0); });
    this.playbackControlsEl.appendChild(this._stopBtn);

    // Time display
    this._timeEl = el('span', 'tl-time-display');
    this._timeEl.textContent = '0:00.000';
    this.playbackControlsEl.appendChild(this._timeEl);

    // Duration display
    this._durEl = el('span', 'tl-dur-display');
    this._durEl.textContent = `/ ${this.formatTime(this.duration)}`;
    this.playbackControlsEl.appendChild(this._durEl);
    this.toolbarEl.appendChild(this.playbackControlsEl);

    // Spacer
    this.toolbarEl.appendChild(el('div', 'tl-spacer'));

    // Zoom controls
    const zoomGroup = el('div', 'tl-zoom-group');

    const zoomOut = el('cap-button', 'tl-btn-zoom-out');
    zoomOut.setAttribute('shape', 'square');
    zoomOut.textContent = '−';
    zoomOut.title = 'Zoom Out  (Ctrl −)';
    zoomOut.setAttribute('aria-label', zoomOut.title);
    zoomOut.addEventListener('click', () => this.setZoom(this._zoom / 1.5));

    this._zoomSlider = el('input');
    this._zoomSlider.type = 'range';
    this._zoomSlider.className = 'tl-zoom-slider';
    this._zoomSlider.min = -4.3;
    this._zoomSlider.max = 4.3;
    this._zoomSlider.step = 0.05;
    this._zoomSlider.value = 0;
    this._zoomSlider.title = 'Zoom';
    this._zoomSlider.addEventListener('input', () => {
      this.setZoom(Math.pow(2, +this._zoomSlider.value), null, true);
    });

    this._zoomLabel = el('span', 'tl-zoom-label');
    this._zoomLabel.textContent = '1.0×';

    const zoomIn = el('cap-button', 'tl-btn-zoom-in');
    zoomIn.setAttribute('shape', 'square');
    zoomIn.textContent = '+';
    zoomIn.title = 'Zoom In  (Ctrl +)';
    zoomIn.setAttribute('aria-label', zoomIn.title);
    zoomIn.addEventListener('click', () => this.setZoom(this._zoom * 1.5));

    zoomGroup.append(zoomOut, this._zoomSlider, this._zoomLabel, zoomIn);
    this.toolbarEl.appendChild(zoomGroup);

    // Add track button in toolbar
    const addBtn = el('cap-dropdown-button', 'tl-btn-add-track');
    addBtn.setAttribute('variant', 'accent');
    addBtn.textContent = i18nT('add_track');
    addBtn.title = i18nT('add_track_title');
    addBtn.addEventListener('click', () => this._showAddTrackMenu(addBtn));
    if (this.addTrackTypes?.length !== 0) this.toolbarEl.appendChild(addBtn);

    c.appendChild(this.toolbarEl);

    // ── Body ─────────────────────────────────────────────────────────────────
    this.bodyEl = el('div', 'tl-body');

    // ── Sidebar ───────────────────────────────────────────────────────────────
    this.sidebarEl = el('div', 'tl-sidebar');

    this._sidebarRulerSpacer = el('div', 'tl-sidebar-ruler-spacer');
    this.sidebarEl.appendChild(this._sidebarRulerSpacer);

    this._trackHeadersEl = el('div', 'tl-track-headers');
    this.sidebarEl.appendChild(this._trackHeadersEl);

    this.bodyEl.appendChild(this.sidebarEl);

    // ── Main (ruler + scroll) ─────────────────────────────────────────────────
    this.mainEl = el('div', 'tl-main');

    this._ruler = new TimeRuler(this);
    this.mainEl.appendChild(this._ruler.el);

    this.scrollEl = el('div', 'tl-scroll');

    this._contentEl = el('div', 'tl-content');
    this._contentEl.style.marginLeft = `${this.startInset}px`;

    this._playhead = new PlayHead(this);
    this._contentEl.appendChild(this._playhead.el);

    this._tracksEl = el('div', 'tl-tracks');
    this._contentEl.appendChild(this._tracksEl);

    this.scrollEl.appendChild(this._contentEl);
    this.mainEl.appendChild(this.scrollEl);
    this.bodyEl.appendChild(this.mainEl);

    c.appendChild(this.bodyEl);
  }

  // ─── events ───────────────────────────────────────────────────────────────

  _focusFromPointer(e) {
    if (e.button !== 0 || e.target.closest('button, cap-button, cap-tab-button, cap-dropdown-button, input, select, textarea, a[href], [contenteditable="true"]')) return;
    this._container.focus({ preventScroll: true });
  }

  _bindEvents() {
    this._container.addEventListener('pointerdown', (e) => this._focusFromPointer(e), true);
    this.scrollEl.addEventListener('mousedown', (e) => {
      if (e.button !== 0 || !(e.ctrlKey || e.metaKey)) return;
      if (e.target.closest('button, cap-button, cap-tab-button, cap-dropdown-button, input, select, textarea')) return;
      e.preventDefault();
      e.stopPropagation();
      this._boxSelect(e);
    }, true);
    // Ruler redraws when timeline scrolls
    this.scrollEl.addEventListener('scroll', () => {
      this._ruler.render();
      this._trackHeadersEl.style.transform = `translateY(-${this.scrollEl.scrollTop}px)`;
    });

    // Ctrl/Meta + wheel → zoom; Alt + wheel → horizontal scroll
    this.scrollEl.addEventListener('wheel', (e) => {
      if (e.altKey) {
        e.preventDefault();
        this.scrollEl.scrollLeft += e.deltaY;
        this._container.focus({ preventScroll: true });
        return;
      }
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const rect = this.scrollEl.getBoundingClientRect();
        const pivotX = e.clientX - rect.left;
        const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
        const pending = this._wheelZoom;
        this._wheelZoom = { zoom: clamp((pending?.zoom ?? this._zoom) * factor, this.minZoom, this.maxZoom), pivotX };
        if (!this._wheelZoomFrame) this._wheelZoomFrame = requestAnimationFrame(() => {
          const next = this._wheelZoom;
          this._wheelZoomFrame = null;
          this._wheelZoom = null;
          this.setZoom(next.zoom, next.pivotX);
        });
      }
    }, { passive: false });

    // Seek on empty timeline area (tracks / background); clips stop propagation.
    this._contentEl.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      if (e.target.closest('.tl-clip')) return;
      this._beginSeekScrub(e);
      this.selectClip(null);
    });

    // Keyboard shortcuts. These are single bare keys (Q/W/Space/arrows/...)
    // that can collide with ComfyUI's own shortcuts (e.g. its own "W"
    // toggles the Workflows panel) — whenever we actually act on the key,
    // stop it from propagating any further so it can't also reach
    // ComfyUI's handling. Consumed at window-capture time (see below) so
    // this runs before ComfyUI's listeners regardless of where/when they
    // were attached.
    this._onKey = (e) => {
      if (this._keyboardSuspended) return;
      if (e.target.closest?.('cap-dialog')) return;
      // Shadow DOM retargets library tab keys to the browser host at window capture.
      if (e.code !== 'Space' && (e.composedPath?.() ?? [e.target]).some(node =>
        node.matches?.('cap-button, cap-tab-button, cap-dropdown-button'))) return;
      if (isEditingField(e)) return;
      this.emit('key', e);
      if (e.defaultPrevented) return;
      this.handleKey(e);
    };
    // Explicit routing lets a dialog own focus and consume the DOM event first.
    this.handleKey = (e) => {
      const consume = (e) => { e.preventDefault(); e.stopPropagation(); e.stopImmediatePropagation?.(); };
      switch (e.code) {
        case 'Space':
          consume(e); this.togglePlay(); break;
        case 'Delete':
        case 'Backspace':
          if (this.getSelectedClips().some(c => c.audioEnvelope?.deleteSelected())) { consume(e); break; }
          if (this._selectedIds.size > 0 || this._selected) {
            consume(e);
            this.emit('clip:delete', {
              clips: this.getSelectedClips(),
              clipIds: [...this._selectedIds],
            });
          }
          break;
        case 'KeyQ':
          // Delete the portion of the selected clip to the LEFT of the playhead
          if (this._selected) { consume(e); this._trimClipAtPlayhead('left'); }
          break;
        case 'KeyW':
          // Delete the portion of the selected clip to the RIGHT of the playhead
          if (this._selected) { consume(e); this._trimClipAtPlayhead('right'); }
          break;
        case 'Home':
          consume(e); this.setCurrentTime(0); break;
        case 'End':
          consume(e); this.setCurrentTime(this._seekMaxTime()); break;
        case 'ArrowLeft':
          consume(e);
          this._stepSeekByFrames(e.shiftKey ? -this.fps : -1); break;
        case 'ArrowUp':
        case 'ArrowDown':
          if (e.ctrlKey || e.metaKey || e.altKey) break;
          if (this.getSelectedClips().some(c => c.audioEnvelope?.nudgeSelected(e.code === 'ArrowUp' ? 0.01 : -0.01))) consume(e);
          break;
        case 'ArrowRight':
          consume(e);
          this._stepSeekByFrames(e.shiftKey ? this.fps : 1); break;
        case 'Equal':
        case 'NumpadAdd':
          if (e.ctrlKey || e.metaKey) { consume(e); this.setZoom(this._zoom * 1.5); } break;
        case 'Minus':
        case 'NumpadSubtract':
          if (e.ctrlKey || e.metaKey) { consume(e); this.setZoom(this._zoom / 1.5); } break;
      }
    };
    // Capture on `window` (not `document`, not bubble phase): capture-phase
    // listeners fire in strict ancestor order (window before document
    // before canvas/body), so this always runs before ComfyUI's own
    // shortcut handling, regardless of registration order.
    window.addEventListener('keydown', this._onKey, true);

    this.on('clip:move', () => this._clampCurrentTime());
    this.on('clip:resize', () => this._clampCurrentTime());
    for (const event of ['clip:moveend', 'clip:resizeend', 'clip:update']) {
      this.on(event, () => {
        let changed = false;
        for (const track of this.tracks) changed = track.arrangeClips() || changed;
        if (changed) this._refresh();
      });
    }

    if (window.ResizeObserver) {
      this._ro = new ResizeObserver(() => {
        this._syncRulerSpacerWidth();
        this._syncContentWidth();
        this._ruler.render();
      });
      this._ro.observe(this.scrollEl);
    }
  }

  _syncRulerSpacerWidth() {
    this._sidebarRulerSpacer.style.height = `${this._ruler.height}px`;
  }

  // ─── add-track menu ───────────────────────────────────────────────────────

  _showAddTrackMenu(anchor) {
    const existing = document.querySelector('.tl-add-menu');
    if (existing) { existing.remove(); return; }

    const menu = el('div', 'tl-add-menu');
    const allowed = this.addTrackTypes;
    Object.entries(TRACK_TYPES).forEach(([type, meta]) => {
      if (allowed && !allowed.includes(type)) return;
      const item = el('button', 'tl-add-menu-item');
      item.innerHTML = `<span class="tl-add-menu-icon" style="color:${meta.color}">${meta.icon}</span> ${trackTypeLabel(type)}`;
      item.addEventListener('click', () => {
        this.addTrack({ type });
        menu.remove();
      });
      menu.appendChild(item);
    });

    const rect = anchor.getBoundingClientRect();
    const rootRect = this._container.getBoundingClientRect();
    menu.style.right = `${rootRect.right - rect.right}px`;
    menu.style.top = `${rect.bottom - rootRect.top + 4}px`;
    this._container.appendChild(menu);

    const close = (e) => {
      if (!menu.contains(e.target) && e.target !== anchor) {
        menu.remove();
        document.removeEventListener('mousedown', close);
      }
    };
    setTimeout(() => document.addEventListener('mousedown', close), 0);
  }

  // ─── internal render ──────────────────────────────────────────────────────

  _syncContentWidth() {
    const w = `${this.totalWidth}px`;
    this._contentEl.style.width = w;
    this._contentEl.style.minWidth = w;
    this._tracksEl.style.width = w;
    this._tracksEl.style.minWidth = w;
    for (const track of this.tracks) {
      track.el.style.width = w;
      track.el.style.minWidth = w;
    }
  }

  _refresh() {
    this._syncRulerSpacerWidth();
    this._syncContentWidth();
    this._ruler.render();
    this._playhead.update();
  }

  // ─── track management ─────────────────────────────────────────────────────

  /**
   * Whether a newly added non-audio track should become Main.
   * Explicit `isMain: false` prevents auto-promotion during project load.
   */
  _resolveWillBeMain(data, neverMain) {
    if (neverMain) return false;
    if (data.isMain === true) return true;
    if (data.isMain === false) return false;
    return !this._mainTrackId;
  }

  _mountTrackAt(track, index) {
    const at = Math.max(0, Math.min(index, this.tracks.length));
    this.tracks.splice(at, 0, track);
    const next = this.tracks[at + 1];
    if (next) {
      this._tracksEl.insertBefore(track.el, next.el);
      this._trackHeadersEl.insertBefore(track.headerEl, next.headerEl);
    } else {
      this._tracksEl.appendChild(track.el);
      this._trackHeadersEl.appendChild(track.headerEl);
    }
  }

  /**
   * Add a track with zone-aware placement:
   *   • First media track → becomes the Main track (appended)
   *   • Subsequent media tracks → overlays, inserted at position 0 (top)
   *   • Voiceover tracks → between media and audio (just above first audio)
   *   • Audio tracks → always appended at the very bottom
   *
   * Pass `isMain: true` to force-designate a track as Main regardless of order.
   *
   * @param {{ type?: string, name?: string, color?: string, isMain?: boolean }} data
   */
  addTrack(data = {}) {
    const type = data.type || 'video';
    const isAudio = type === 'audio';
    const isVoiceover = type === 'voiceover';
    const willBeMain = this._resolveWillBeMain(data, isAudio || isVoiceover);
    const track = new Track(this, { ...data, isMain: willBeMain });

    if (willBeMain) {
      this._mainTrackId = track.id;
    }

    if (isVoiceover) {
      const audioIdx = this.tracks.findIndex((t) => t.type === 'audio');
      this._mountTrackAt(track, audioIdx >= 0 ? audioIdx : this.tracks.length);
    } else if (!isAudio && !willBeMain && this._mainTrackId) {
      // Overlay track → insert at the very top (index 0), above previous overlays
      this._mountTrackAt(track, 0);
    } else {
      // Main track (first media), audio track, or no main yet → append
      this._mountTrackAt(track, this.tracks.length);
    }

    this.emit('track:add', { track });
    this._refresh();
    return track;
  }

  /**
   * Insert a track at an exact row index — used when rebuilding from saved
   * project order so overlay/main stacking matches persisted `order`.
   */
  addTrackAt(data = {}, index = this.tracks.length) {
    const type = data.type || 'video';
    const isAudio = type === 'audio';
    const isVoiceover = type === 'voiceover';
    const willBeMain = this._resolveWillBeMain(data, isAudio || isVoiceover);
    const track = new Track(this, { ...data, isMain: willBeMain });

    if (willBeMain) {
      this._mainTrackId = track.id;
    }

    this._mountTrackAt(track, index);

    this.emit('track:add', { track });
    this._refresh();
    return track;
  }

  /** Remove a track by id. The Main track cannot be removed. */
  removeTrack(trackId) {
    if (trackId === this._mainTrackId) return false;
    const idx = this.tracks.findIndex(t => t.id === trackId);
    if (idx === -1) return false;
    const track = this.tracks[idx];
    if (this._selected?.track === track) this.selectClip(null);
    track.destroy();
    this.tracks.splice(idx, 1);
    this.emit('track:remove', { trackId });
    return true;
  }

  getTrack(trackId) { return this.tracks.find(t => t.id === trackId); }

  /** Remove every track (including Main) — used to rebuild the timeline
   * in place from an external snapshot (e.g. undo/redo) without recreating
   * the whole component and losing zoom/scroll state. */
  clearTracks() {
    this.selectClip(null);
    for (const track of this.tracks) track.destroy();
    this.tracks.length = 0;
    this._mainTrackId = null;
    this._refresh();
  }

  /**
   * Return the track under clientY, optionally restricted to a particular type.
   */
  _findTrackAtY(clientY, type) {
    for (const track of this.tracks) {
      if (type && track.type !== type) continue;
      const r = track.el.getBoundingClientRect();
      if (clientY >= r.top && clientY <= r.bottom) return track;
    }
    return null;
  }

  /** Convert viewport X to timeline seconds (accounts for horizontal scroll). */
  clientXToTime(clientX) {
    const r = this.scrollEl.getBoundingClientRect();
    const x = clientX - r.left + this.scrollEl.scrollLeft - this.startInset;
    const secs = x / this.pixelsPerSecond;
    return Math.max(0, Math.min(this._seekMaxTime(), this._snapTime(secs)));
  }

  // ─── clip management ──────────────────────────────────────────────────────

  /**
   * Add a clip to a track.
   * @param {string} trackId
   * @param {{ name?, startTime?, duration?, src?, thumbnail?, color? }} data
   */
  addClip(trackId, data = {}) {
    const track = this.getTrack(trackId);
    if (!track) throw new Error(`Track "${trackId}" not found`);
    const clip = track.addClip(data);
    if (!clip) return null;
    this.emit('clip:add', { clip, track });
    return clip;
  }

  removeClip(trackId, clipId) {
    const track = this.getTrack(trackId);
    if (!track) return false;
    const ok = track.removeClip(clipId);
    if (ok) {
      this._selectedIds.delete(clipId);
      if (this._selected?.id === clipId) {
        this._selected = this._selectedIds.size
          ? this._findClipById([...this._selectedIds].at(-1))
          : null;
      }
      this.emit('clip:remove', { clipId, trackId });
      this._clampCurrentTime();
    }
    return ok;
  }

  /**
   * Trim the selected clip at the current playhead position.
   * @param {'left'|'right'} side  'left' removes everything before playhead,
   *                               'right' removes everything after playhead.
   */
  _trimClipAtPlayhead(side) {
    const clip = this._selected;
    if (!clip) return;

    const t = this._snapTime(this.currentTime);
    const min = 1 / Math.max(1, this.fps || 24);
    const start = clip.startTime;
    const end = clip.endTime;
    if (side === 'left') {
      if (t <= start) return;
      const newStart = Math.max(start, Math.min(t, end - min));
      if (newStart <= start + 1e-7) return;
      this.emit('clip:resizestart', { clip, track: clip.track });
      clip.sourceOffset = (clip.sourceOffset || 0) + (newStart - start) * clip.playbackRate;
      clip.duration = end - newStart;
      clip.startTime = newStart;
    } else {
      if (t >= end) return;
      const newEnd = Math.min(end, Math.max(t, start + min));
      if (newEnd >= end - 1e-7) return;
      this.emit('clip:resizestart', { clip, track: clip.track });
      clip.duration = newEnd - start;
    }

    clip._applyPosition();
    this.emit('clip:resize', { clip, track: clip.track });
    this.emit('clip:resizeend', { clip, track: clip.track, moved: true });
  }

  updateClip(trackId, clipId, data) {
    const clip = this.getTrack(trackId)?.getClip(clipId);
    if (!clip) return false;
    Object.assign(clip, data);
    clip._applyPosition();
    this.emit('clip:update', { clip, track: clip.track });
    return true;
  }

  _boxSelect(e) {
    const rect = this.scrollEl.getBoundingClientRect();
    const point = ev => ({ x: ev.clientX - rect.left + this.scrollEl.scrollLeft - this.startInset,
      y: ev.clientY - rect.top + this.scrollEl.scrollTop });
    const start = point(e);
    const candidates = this.tracks.filter(t => !t.locked).flatMap(t => t.clips);
    const box = document.createElement('div');
    box.className = 'tl-selection-box';
    let active = false;
    const update = ev => {
      const end = point(ev);
      if (!active && Math.hypot(end.x - start.x, end.y - start.y) < 4) return;
      if (!active) {
        active = true;
        this.selectClip(null);
        this._contentEl.appendChild(box);
      }
      const left = Math.min(start.x, end.x), top = Math.min(start.y, end.y);
      const right = Math.max(start.x, end.x), bottom = Math.max(start.y, end.y);
      Object.assign(box.style, { left: `${left}px`, top: `${top}px`, width: `${right-left}px`, height: `${bottom-top}px` });
      const ids = new Set();
      for (const c of candidates) {
        if (c.track.locked) continue;
        const r = c.el.getBoundingClientRect();
        const x = r.left - rect.left + this.scrollEl.scrollLeft - this.startInset;
        const y = r.top - rect.top + this.scrollEl.scrollTop;
        if (x < right && x + r.width > left && y < bottom && y + r.height > top) ids.add(c.id);
      }
      for (const c of this.expandClipGroups(candidates.filter(c => ids.has(c.id)))) {
        if (!c.track.locked) ids.add(c.id);
      }
      this._selectedIds = ids;
      for (const t of this.tracks) for (const c of t.clips) c.setSelected(ids.has(c.id));
      this._selected = candidates.find(c => ids.has(c.id)) || null;
    };
    bindDragSession(e, { onMove: update, onEnd: () => {
      box.remove();
      if (!active) {
        const target = e.target.closest('.tl-clip');
        const clip = candidates.find(c => c.id === target?.dataset.clipId);
        if (clip && !clip.track.locked) this.selectClip(clip, { additive: true });
        return;
      }
      this.emit('clip:select', { clip: this._selected, track: this._selected?.track, selected: this.getSelectedClips() });
    } });
  }

  _dragSelectedClips(e, anchor) {
    const clips = this.expandClipGroups(this.getSelectedClips());
    if (!clips.length || clips.some(c => c.track.locked)) return;
    const ids = new Set(clips.map(c => c.id));
    const starts = clips.map(c => c.startTime);
    const edges = clips.flatMap(c => [c.startTime, c.endTime]);
    const snapTimes = this._clipSnapTimes(null, ids);
    const origins = clips.map(c => c.track);
    const rows = origins.map(track => this.tracks.indexOf(track));
    const anchorIndex = clips.indexOf(anchor);
    const fps = Math.max(1, this.fps || 24);
    const first = -Math.min(...starts);
    const last = Math.max(0, this.duration - Math.max(...clips.map(c => c.endTime)));
    let min = first, max = last;
    for (const c of clips) {
      for (const other of c.track.clips) {
        if (ids.has(other.id)) continue;
        if (other.endTime <= c.startTime) min = Math.max(min, other.endTime - c.startTime);
        else if (other.startTime >= c.endTime) max = Math.min(max, other.startTime - c.endTime);
        else { min = Math.max(min, 0); max = Math.min(max, 0); }
      }
    }
    const bounds = (lo, hi) => [Math.ceil(lo * fps - 1e-7), Math.floor(hi * fps + 1e-7)];
    const homeBounds = bounds(min, max);
    const timelineBounds = bounds(first, last);
    let live = origins;
    let delta = 0;
    const canDrop = (tracks, shift) => tracks.every((track, i) =>
      track && !track.locked && track.type === origins[i].type &&
      track._constrainClip(clips[i], starts[i] + shift, { excludeIds: ids }) !== null);
    // Move only the elements during preview. Track membership stays intact until release.
    const previewTracks = tracks => {
      if (tracks[anchorIndex] === live[anchorIndex]) return;
      if (live !== origins) for (const track of new Set(live)) track._setDropTarget(false);
      if (tracks !== origins) for (const track of new Set(tracks)) track._setDropTarget(true);
      clips.forEach((c, i) => tracks[i].el.appendChild(c.el));
      live = tracks;
    };
    let dragging = false;
    bindDragSession(e, { onMove: ev => {
      if (clips.some(c => c.track.locked)) { this._hideSnapGuide(); return; }
      if (!dragging && Math.abs(ev.clientX - e.clientX) < 4 && Math.abs(ev.clientY - e.clientY) < 4) return;
      if (!dragging) {
        dragging = true;
        this.emit('clip:movestart', { clip: anchor, track: anchor.track });
        clips.forEach(c => c.el.classList.add('dragging', 'no-transition'));
      }
      const hovered = this._findTrackAtY(ev.clientY) || anchor.track;
      const offset = this.tracks.indexOf(hovered) - rows[anchorIndex];
      const targets = offset ? rows.map(row => this.tracks[row + offset]) : origins;
      const [lower, upper] = offset ? timelineBounds : homeBounds;
      const frames = Math.round((ev.clientX - e.clientX) / this.pixelsPerSecond * fps);
      const desiredFrames = lower <= upper ? clamp(frames, lower, upper) : 0;
      let snappedFrames = desiredFrames;
      let guide = null;
      let bestDist = SNAP_EDGE_PX / this.pixelsPerSecond;
      if (lower <= upper && frames !== 0) {
        for (const t of snapTimes) {
          for (const edge of edges) {
            const candidate = Math.round((t - edge) * fps);
            if (candidate < lower || candidate > upper) continue;
            const distance = Math.abs(edge + desiredFrames / fps - t);
            if (distance < bestDist) {
              bestDist = distance;
              snappedFrames = candidate;
              guide = t;
            }
          }
        }
      }
      delta = snappedFrames / fps;
      let valid = !offset || canDrop(targets, delta);
      // A nearby edge on another row may snap the group into an occupied slot.
      if (!valid && snappedFrames !== desiredFrames) {
        delta = desiredFrames / fps;
        guide = null;
        valid = canDrop(targets, delta);
      }
      if (!valid) {
        delta = 0;
        guide = null;
      }
      previewTracks(valid ? targets : origins);
      clips.forEach((c, i) => { c.startTime = starts[i] + delta; c._applyPosition(); });
      if (guide != null) this._showSnapGuide(guide);
      else this._hideSnapGuide();
      this.emit('clip:move', { clip: anchor, track: live[anchorIndex], clips });
    }, onEnd: () => {
      this._hideSnapGuide();
      if (!dragging) { this.selectClip(anchor); return; }
      if (live !== origins && (origins.some(track => track.locked) || !canDrop(live, delta))) {
        previewTracks(origins);
        clips.forEach((c, i) => { c.startTime = starts[i]; });
      }
      if (live !== origins) {
        for (const track of new Set(live)) track._setDropTarget(false);
        // Listeners can prune empty source tracks, so finish the entire move before notifying them.
        for (const track of new Set(origins)) track.clips = track.clips.filter(c => !ids.has(c.id));
        clips.forEach((c, i) => { c.track = live[i]; c.track.clips.push(c); });
        clips.forEach((clip, i) => this.emit('clip:trackchange', { clip, from: origins[i], to: clip.track }));
      }
      clips.forEach(c => { c.el.classList.remove('dragging', 'no-transition'); c._applyPosition(); });
      this.emit('clip:moveend', { clip: anchor, track: anchor.track, clips,
        moved: live !== origins || clips.some((c, i) => c.startTime !== starts[i]) });
    } });
  }

  selectClip(clip, opts = {}) {
    if (clip?.track.locked) return;
    const additive = !!opts.additive;

    if (!clip) {
      for (const id of this._selectedIds) {
        this._findClipById(id)?.setSelected(false);
      }
      this._selectedIds.clear();
      this._selected?.setSelected(false);
      this._selected = null;
      this.emit('clip:deselect', { clip: null, track: null });
      return;
    }

    const members = this.expandClipGroups([clip]).filter(c => !c.track.locked);
    if (additive) {
      if (this._selectedIds.has(clip.id)) {
        for (const member of members) {
          this._selectedIds.delete(member.id);
          member.setSelected(false);
        }
        if (!this._selectedIds.has(this._selected?.id)) {
          this._selected = this._selectedIds.size
            ? this._findClipById([...this._selectedIds].at(-1))
            : null;
        }
      } else {
        for (const member of members) {
          this._selectedIds.add(member.id);
          member.setSelected(true);
        }
        this._selected = clip;
      }
      this.emit('clip:select', {
        clip: this._selected,
        track: this._selected?.track,
        selected: this.getSelectedClips(),
      });
      return;
    }

    for (const id of this._selectedIds) {
      if (id !== clip.id) this._findClipById(id)?.setSelected(false);
    }
    this._selectedIds.clear();
    this._selected?.setSelected(false);
    this._selected = clip;
    for (const member of members) {
      this._selectedIds.add(member.id);
      member.setSelected(true);
    }
    this.emit('clip:select', {
      clip,
      track: clip.track,
      selected: this.getSelectedClips(),
    });
  }

  _deselectLockedClips() {
    const locked = this.getSelectedClips().filter(c => c.track.locked);
    if (!locked.length) return;
    for (const clip of locked) {
      this._selectedIds.delete(clip.id);
      clip.setSelected(false);
    }
    const selected = this.getSelectedClips();
    if (!selected.length) {
      this.selectClip(null);
      return;
    }
    if (this._selected?.track.locked) this._selected = selected.at(-1);
    this.emit('clip:select', { clip: this._selected, track: this._selected?.track, selected });
  }

  _findClipById(clipId) {
    for (const track of this.tracks) {
      const c = track.getClip(clipId);
      if (c) return c;
    }
    return null;
  }

  expandClipGroups(clips) {
    const groups = new Set(clips.map(c => c.groupId).filter(Boolean));
    const result = new Set(clips);
    for (const track of this.tracks) for (const clip of track.clips) {
      if (clip.groupId && groups.has(clip.groupId)) result.add(clip);
    }
    return [...result];
  }

  getSelectedClips() {
    return [...this._selectedIds]
      .map(id => this._findClipById(id))
      .filter(Boolean);
  }

  clearSelection() {
    this.selectClip(null);
  }

  // ─── playback ─────────────────────────────────────────────────────────────

  play() {
    if (this._playing) return;
    if (this.currentTime >= this._seekMaxTime()) this.setCurrentTime(0);
    this._playing = true;
    this._lastTs = performance.now();
    this._playBtn.innerHTML = icon('pause');
    this._playBtn.setAttribute('aria-pressed', 'true');
    this._tick();
    this.emit('play', {});
  }

  pause() {
    if (!this._playing) return;
    this._playing = false;
    if (this._rafId) { cancelAnimationFrame(this._rafId); this._rafId = null; }
    this._playBtn.innerHTML = icon('play');
    this._playBtn.setAttribute('aria-pressed', 'false');
    this.emit('pause', {});
  }

  togglePlay() { this._playing ? this.pause() : this.play(); }

  _tick() {
    const now = performance.now();
    const dt = (now - this._lastTs) / 1000;
    this._lastTs = now;
    const t = this.currentTime + dt;
    const max = this._seekMaxTime();
    if (t >= max) {
      this.setCurrentTime(max, { userSeek: false });
      this.pause();
      return;
    }
    this.setCurrentTime(t, { userSeek: false });
    this._rafId = requestAnimationFrame(() => this._tick());
  }

  // ─── time control ─────────────────────────────────────────────────────────

  _seekFromEvent(e) {
    this.setCurrentTime(this._snapSeekToClipEdges(this.clientXToTime(e.clientX)));
  }

  _beginSeekScrub(e) {
    if (e.button !== 0) return;
    e.preventDefault();
    this._endSeekScrub?.();
    let clientX = e.clientX, raf = 0, previousTime = null;
    const scroll = this.scrollEl;
    const seek = () => {
      const left = scroll.getBoundingClientRect().left;
      const insetLeft = scroll.scrollLeft > 0 ? 8 : 0;
      const insetRight = scroll.scrollLeft < scroll.scrollWidth - scroll.clientWidth ? 8 : 0;
      const x = clamp(clientX, left + insetLeft, left + scroll.clientWidth - insetRight);
      this._seekFromEvent({clientX: x});
    };
    const tick = time => {
      raf = 0;
      const elapsed = previousTime == null ? 1 / 60 : Math.min(0.05, (time - previousTime) / 1000);
      previousTime = time;
      const left = scroll.getBoundingClientRect().left;
      const right = left + scroll.clientWidth;
      const speed = clientX < left + 24 ? -Math.min(720, (left + 24 - clientX) * 20)
        : clientX > right - 24 ? Math.min(720, (clientX - right + 24) * 20) : 0;
      if (!speed) { previousTime = null; return; }
      const maxScroll = Math.max(0, Math.min(scroll.scrollWidth - scroll.clientWidth,
        this.startInset + this._seekMaxTime() * this.pixelsPerSecond - scroll.clientWidth + 8));
      const before = scroll.scrollLeft;
      scroll.scrollLeft = clamp(before + speed * elapsed, 0, maxScroll);
      if (scroll.scrollLeft !== before) {
        seek();
        raf = requestAnimationFrame(tick);
      } else previousTime = null;
    };
    const finish = bindDragSession(e, {onMove: ev => {
      clientX = ev.clientX;
      seek();
      if (!raf) raf = requestAnimationFrame(tick);
    }, onEnd: () => {
      if (raf) cancelAnimationFrame(raf);
      this._endSeekScrub = null;
      window.removeEventListener('blur', finish);
    }});
    this._endSeekScrub = finish;
    window.addEventListener('blur', finish);
    this._seekFromEvent(e);
  }

  setCurrentTime(time, opts = {}) {
    this.currentTime = clamp(time, 0, this._seekMaxTime());
    this._playhead.update();
    this._timeEl.textContent = this.formatTime(this.currentTime);

    if (this._playing && !this._endSeekScrub) {
      const x = this.startInset + this.currentTime * this.pixelsPerSecond;
      const sl = this.scrollEl.scrollLeft;
      const vw = this.scrollEl.clientWidth;
      if (x < sl + 20 || x > sl + vw - 60) {
        this.scrollEl.scrollLeft = x - vw * 0.25;
      }
    }

    this.emit('timechange', { time: this.currentTime });
    if (opts.userSeek !== false) this.emit('seek', { time: this.currentTime });
  }

  _clampCurrentTime() {
    const max = this._seekMaxTime();
    if (this.currentTime > max) this.setCurrentTime(max);
  }

  // ─── zoom ────────────────────────────────────────────────────────────────

  /**
   * @param {number} zoom          new zoom value
   * @param {number|null} pivotX   viewport x-coordinate to keep fixed (null = don't adjust scroll)
   * @param {boolean} fromSlider   true when called by the slider (skip slider update)
   */
  setZoom(zoom, pivotX = null, fromSlider = false) {
    if (this._wheelZoomFrame) cancelAnimationFrame(this._wheelZoomFrame);
    this._wheelZoomFrame = null;
    this._wheelZoom = null;
    const oldZoom = this._zoom;
    const newZoom = clamp(zoom, this.minZoom, this.maxZoom);
    if (Math.abs(oldZoom - newZoom) < 1e-6) return;

    let pivotTime = null;
    if (pivotX !== null) {
      pivotTime = (this.scrollEl.scrollLeft + pivotX - this.startInset) / (BASE_PPS * oldZoom);
    }

    this._zoom = newZoom;
    this._syncContentWidth();
    this.tracks.forEach(t => t.refreshClips());
    this._playhead.update();

    if (pivotTime !== null) {
      this.scrollEl.scrollLeft = Math.max(0, this.startInset + pivotTime * this.pixelsPerSecond - pivotX);
    }

    this._ruler.render();

    if (!fromSlider) this._zoomSlider.value = Math.log2(newZoom);
    this._zoomLabel.textContent = `${newZoom.toFixed(1)}×`;

    this.emit('zoomchange', { zoom: newZoom });
  }

  getZoom() { return this._zoom; }

  /**
   * Format a time value (seconds) using the timeline's configured timeFormat.
   * 'frames' (default) → "m:ss.ff"  e.g. "0:01.12" at 24 fps
   * 'ms'               → "m:ss.mmm" e.g. "0:01.500"
   */
  formatTime(secs) {
    return _formatTime(secs, this.timeFormat === 'frames' ? this.fps : null);
  }

  // ─── serialization ────────────────────────────────────────────────────────

  toJSON() {
    return { duration: this.duration, zoom: this._zoom, currentTime: this.currentTime, tracks: this.tracks.map(t => t.toJSON()) };
  }

  // ─── destroy ──────────────────────────────────────────────────────────────

  destroy() {
    if (this._wheelZoomFrame) cancelAnimationFrame(this._wheelZoomFrame);
    this._wheelZoomFrame = null;
    this._wheelZoom = null;
    window.removeEventListener('cap-theme-change', this._onThemeChange);
    this._endSeekScrub?.();
    this.pause();
    this._hideSnapGuide();
    window.removeEventListener('keydown', this._onKey, true);
    this._ro?.disconnect();
    this.removeAllListeners();
    this.playbackControlsEl.remove();
    this._container.innerHTML = '';
    this._container.classList.remove('tl-root');
  }
}

// ─── helpers ──────────────────────────────────────────────────────────────────

function el(tag, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  return e;
}

function icon(name) {
  return iconHtml(name, 14) || name;
}
