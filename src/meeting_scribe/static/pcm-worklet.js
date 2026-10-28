// Low-pass FIR before downsampling to 16 kHz; do not merely skip samples.
class LecturePCM extends AudioWorkletProcessor {
  constructor() {
    super();
    this.taps = 63;
    this.ring = new Float32Array(this.taps);
    this.position = 0;
    this.phase = 0;
    this.packet = new Int16Array(1600);
    this.count = 0;
    this.energy = 0;
    this.stopped = false;
    const cutoff = Math.min(0.45, 7200 / sampleRate);
    this.kernel = Float32Array.from({ length: this.taps }, (_, i) => {
      const x = i - (this.taps - 1) / 2;
      const sinc = x === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
      return sinc * (0.54 - 0.46 * Math.cos(2 * Math.PI * i / (this.taps - 1)));
    });
    const sum = this.kernel.reduce((a, b) => a + b, 0);
    this.kernel = this.kernel.map(x => x / sum);
    this.port.onmessage = event => {
      if (event.data === 'stop') {
        this.stopped = true;
        this.emit();
        this.port.postMessage({ type: 'flushed' });
      }
    };
  }

  emit() {
    if (!this.count) return;
    const size = this.count;
    // PCM on the wire is always little-endian, independent of host byte order.
    const buffer = new ArrayBuffer(size * 2);
    const view = new DataView(buffer);
    for (let i = 0; i < size; i++) view.setInt16(i * 2, this.packet[i], true);
    this.port.postMessage({ type: 'audio', buffer, level: Math.sqrt(this.energy / size) }, [buffer]);
    this.count = 0;
    this.energy = 0;
  }

  process(inputs) {
    if (this.stopped) return false;
    const input = inputs[0]?.[0];
    if (!input) return true;
    for (const value of input) {
      this.ring[this.position] = value;
      this.phase += 16000;
      if (this.phase >= sampleRate) {
        this.phase -= sampleRate;
        let filtered = 0;
        for (let i = 0; i < this.taps; i++) {
          filtered += this.kernel[i] * this.ring[(this.position - i + this.taps) % this.taps];
        }
        filtered = Math.max(-1, Math.min(1, filtered));
        this.packet[this.count++] = Math.round(filtered * 32767);
        this.energy += filtered * filtered;
        if (this.count === this.packet.length) this.emit();
      }
      this.position = (this.position + 1) % this.taps;
    }
    return true;
  }
}
registerProcessor('lecture-pcm', LecturePCM);
