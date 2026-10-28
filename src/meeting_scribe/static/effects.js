// Small, throttled canvas field. No external libraries or network requests.
export class VoiceField {
  constructor(canvas) {
    this.canvas = canvas;
    this.context = canvas.getContext('2d');
    this.reduced = matchMedia('(prefers-reduced-motion: reduce)');
    this.enabled = !this.reduced.matches;
    this.level = 0;
    this.energy = 0;
    this.active = false;
    this.frame = null;
    this.previous = 0;
    this.pointer = { x: -1000, y: -1000 };
    this.resize();
    window.addEventListener('resize', () => this.resize(), { passive: true });
    window.addEventListener('pointermove', event => { this.pointer = { x: event.clientX, y: event.clientY }; }, { passive: true });
    document.addEventListener('visibilitychange', () => this.schedule());
    this.reduced.addEventListener('change', () => {
      if (this.reduced.matches) this.setEnabled(false);
    });
    window.addEventListener('pagehide', () => { cancelAnimationFrame(this.frame); this.frame = null; });
    this.schedule();
  }

  resize() {
    this.width = window.innerWidth;
    this.height = window.innerHeight;
    const ratio = Math.min(devicePixelRatio || 1, 1.6);
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    this.context?.setTransform(ratio, 0, 0, ratio, 0, 0);
    this.points = Array.from({ length: this.width < 650 ? 32 : 56 }, () => ({
      x: Math.random() * this.width, y: Math.random() * this.height,
      vx: (Math.random() - .5) * .23, vy: (Math.random() - .5) * .23,
      radius: .7 + Math.random() * 1.1, phase: Math.random() * Math.PI * 2,
    }));
  }

  setEnabled(value) {
    this.enabled = Boolean(value) && !this.reduced.matches;
    document.body.classList.toggle('effects-off', !this.enabled);
    this.canvas.dataset.enabled = String(this.enabled);
    this.schedule();
  }

  setLevel(value) { this.level = Math.min(1, Math.max(0, value)); }
  setActive(value) { this.active = value; if (!value) this.level = 0; }

  schedule() {
    cancelAnimationFrame(this.frame);
    this.frame = null;
    if (!this.enabled || document.visibilityState !== 'visible' || !this.context) {
      this.context?.clearRect(0, 0, this.width, this.height);
      return;
    }
    this.previous = 0;
    this.frame = requestAnimationFrame(time => this.draw(time));
  }

  draw(time) {
    if (!this.enabled || document.visibilityState !== 'visible') { this.frame = null; return; }
    this.frame = requestAnimationFrame(next => this.draw(next));
    if (time - this.previous < 32) return;
    const delta = this.previous ? Math.min(2, (time - this.previous) / 33) : 1;
    this.previous = time;
    this.energy += (this.level - this.energy) * .13;
    const ctx = this.context;
    ctx.clearRect(0, 0, this.width, this.height);
    for (const point of this.points) {
      const speed = (this.active ? 1.6 : 1) + this.energy * 3;
      point.x = (point.x + point.vx * speed * delta + this.width) % this.width;
      point.y = (point.y + point.vy * speed * delta + this.height) % this.height;
      const distance = Math.hypot(point.x - this.pointer.x, point.y - this.pointer.y);
      const glow = Math.max(0, 1 - distance / 160);
      const alpha = .3 + .18 * Math.sin(time / 2000 + point.phase) + glow * .3;
      ctx.beginPath();
      ctx.arc(point.x, point.y, point.radius + this.energy * .8 + glow, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(143,218,235,${alpha})`;
      ctx.fill();
    }
    for (let i = 0; i < this.points.length; i++) {
      for (let j = i + 1; j < this.points.length; j++) {
        const a = this.points[i], b = this.points[j];
        const distance = Math.hypot(a.x - b.x, a.y - b.y);
        if (distance > 115) continue;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
        ctx.strokeStyle = `rgba(134,187,239,${(1 - distance / 115) * .11})`;
        ctx.lineWidth = .6; ctx.stroke();
      }
    }
  }
}
