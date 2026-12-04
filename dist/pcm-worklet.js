class PcmWorklet extends AudioWorkletProcessor {
  constructor() {
    super();
    this.inputRate = sampleRate;
    this.targetRate = 16000;
    this.inputBuffer = [];
    this.position = 0;
    this.output = [];
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (let index = 0; index < channel.length; index += 1) this.inputBuffer.push(channel[index]);
    const ratio = this.inputRate / this.targetRate;
    while (this.position + 1 < this.inputBuffer.length) {
      const left = Math.floor(this.position);
      const fraction = this.position - left;
      const sample = this.inputBuffer[left] * (1 - fraction) + this.inputBuffer[left + 1] * fraction;
      this.output.push(Math.max(-1, Math.min(1, sample)));
      this.position += ratio;
      if (this.output.length >= 2048) {
        const pcm = new Int16Array(this.output.length);
        for (let i = 0; i < this.output.length; i += 1) pcm[i] = this.output[i] < 0 ? this.output[i] * 32768 : this.output[i] * 32767;
        this.port.postMessage(pcm.buffer, [pcm.buffer]);
        this.output = [];
      }
    }
    const consumed = Math.floor(this.position);
    if (consumed > 0) {
      this.inputBuffer = this.inputBuffer.slice(consumed);
      this.position -= consumed;
    }
    return true;
  }
}

registerProcessor('krishisahay-pcm', PcmWorklet);
