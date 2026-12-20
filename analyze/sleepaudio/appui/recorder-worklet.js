/* Captures mono microphone PCM in 4096-frame blocks and posts Float32Arrays
   to the page. The page resamples to 16 kHz and streams PCM16 to the NAS. */
class GSCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(4096);
    this.n = 0;
  }

  process(inputs) {
    const input = inputs[0];
    const ch = input && input[0];
    if (ch && ch.length) {
      let i = 0;
      while (i < ch.length) {
        const take = Math.min(this.buf.length - this.n, ch.length - i);
        this.buf.set(ch.subarray(i, i + take), this.n);
        this.n += take;
        i += take;
        if (this.n === this.buf.length) {
          const out = this.buf;
          this.buf = new Float32Array(4096);
          this.n = 0;
          this.port.postMessage(out, [out.buffer]);
        }
      }
    }
    return true;
  }
}

registerProcessor('gs-capture', GSCapture);
