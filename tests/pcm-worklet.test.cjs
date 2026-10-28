const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('src/meeting_scribe/static/pcm-worklet.js', 'utf8');

function capture(rate, frequency) {
  let Processor;
  const messages = [];
  class Worklet {
    constructor() { this.port = { postMessage: value => messages.push(value) }; }
  }
  vm.runInNewContext(source, { AudioWorkletProcessor: Worklet, sampleRate: rate,
    registerProcessor: (_, klass) => { Processor = klass; } });
  const processor = new Processor();
  for (let i = 0; i < rate; i += 128) {
    const block = Float32Array.from({ length: Math.min(128, rate - i) },
      (_, n) => 0.5 * Math.sin(2 * Math.PI * frequency * (i + n) / rate));
    processor.process([[block]]);
  }
  processor.port.onmessage({ data: 'stop' });
  const samples = messages.filter(x => x.type === 'audio').flatMap(x => {
    assert.ok(x.buffer.byteLength <= 3200);
    const view = new DataView(x.buffer);
    return Array.from({ length: x.buffer.byteLength / 2 }, (_, i) => view.getInt16(i * 2, true) / 32768);
  });
  assert.equal(messages.at(-1).type, 'flushed');
  return samples;
}

for (const rate of [16000, 44100, 48000]) {
  test(`${rate} Hz produces one second of 16 kHz PCM`, () => {
    const samples = capture(rate, 1000);
    assert.ok(Math.abs(samples.length - 16000) <= 1);
    const rms = Math.sqrt(samples.slice(200).reduce((sum, x) => sum + x * x, 0) / (samples.length - 200));
    assert.ok(rms > 0.30 && rms < 0.39, `unexpected amplitude ${rms}`);
  });
}

test('48 kHz high frequency is filtered before decimation', () => {
  const samples = capture(48000, 12000).slice(200);
  const rms = Math.sqrt(samples.reduce((sum, x) => sum + x * x, 0) / samples.length);
  assert.ok(rms < 0.005, `aliasing amplitude ${rms}`);
});
