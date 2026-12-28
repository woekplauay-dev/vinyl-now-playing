// Runs on the phone's audio thread: passes the microphone's sound to phone.js.
class Recorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(4096);
    this.used = 0;
  }
  process(inputs) {
    const input = inputs[0][0];
    if (input) {
      for (const v of input) {
        this.block[this.used++] = v;
        if (this.used === this.block.length) {
          this.port.postMessage(this.block);
          this.used = 0;
        }
      }
    }
    return true; // its output stays silent
  }
}
registerProcessor('recorder', Recorder);
