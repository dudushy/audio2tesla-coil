import { signal } from '@angular/core';

/** Limite da gravação em segundos, o mesmo do servidor. */
const MAX_SECONDS = 600;

/** Gravação pelo microfone: andamento, nível de entrada e o arquivo pronto, em signals. */
export class MicRecorder {
  static readonly supported =
    typeof window !== 'undefined' &&
    window.isSecureContext &&
    !!navigator.mediaDevices &&
    'MediaRecorder' in window;

  readonly recording = signal(false);
  readonly level = signal(0);
  readonly message = signal('Uma voz só, notas firmes e pouco ruído em volta dão o melhor resultado.');
  readonly file = signal<File | null>(null);
  readonly preview = signal<string | null>(null);

  private recorder: MediaRecorder | null = null;
  private starting = false;
  private closed = false;

  setFile(file: File | null): void {
    const old = this.preview();
    if (old) URL.revokeObjectURL(old);
    this.file.set(file);
    this.preview.set(file ? URL.createObjectURL(file) : null);
    if (file) this.message.set('Ouça a gravação e toque em Gerar.');
  }

  stop(): void {
    this.closed = true;
    if (this.recorder && this.recorder.state !== 'inactive') this.recorder.stop();
  }

  async start(music: boolean): Promise<void> {
    if (this.starting || this.recording()) return;
    this.starting = true;
    this.closed = false;
    let stream: MediaStream;
    try {
      // sem os filtros de chamada: o redutor de ruído apaga notas sustentadas e instrumentos; o ganho
      // automático só ajuda na voz (o servidor também normaliza o volume)
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: !music },
      });
    } catch (e) {
      const denied = e instanceof Error && e.name === 'NotAllowedError';
      this.message.set(
        denied
          ? 'Permita o uso do microfone no navegador e tente de novo.'
          : `Não consegui acessar o microfone: ${(e as Error).message}`,
      );
      this.starting = false;
      return;
    }
    this.starting = false;
    const release = () => stream.getTracks().forEach((t) => t.stop());
    if (this.closed) return release(); // a pessoa saiu da aba enquanto a permissão era pedida

    this.setFile(null);
    const chunks: Blob[] = [];
    const recorder = new MediaRecorder(stream);
    this.recorder = recorder;
    recorder.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };

    // medidor de nível: mostra que o microfone está captando
    const ctx = new AudioContext();
    const analyser = ctx.createAnalyser();
    const samples = new Uint8Array(1024);
    const began = Date.now();
    ctx.createMediaStreamSource(stream).connect(analyser);
    const timer = setInterval(() => {
      analyser.getByteTimeDomainData(samples);
      const peak = samples.reduce((m, v) => Math.max(m, Math.abs(v - 128)), 0);
      this.level.set(Math.min(100, (peak / 128) * 150));
      const s = Math.floor((Date.now() - began) / 1000);
      this.message.set(`Gravando… ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`);
      if (s >= MAX_SECONDS) this.stop();
    }, 100);

    recorder.onstop = () => {
      clearInterval(timer);
      void ctx.close();
      release();
      this.level.set(0);
      this.recording.set(false);
      if (!chunks.length) {
        this.message.set('Nada foi gravado. Tente de novo.');
        return;
      }
      const type = recorder.mimeType || 'audio/webm';
      const ext = type.includes('mp4') ? 'mp4' : type.includes('ogg') ? 'ogg' : 'webm';
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
      this.setFile(new File(chunks, `gravacao-${stamp}.${ext}`, { type }));
    };
    recorder.start();
    this.recording.set(true);
  }

  destroy(): void {
    this.stop();
    const url = this.preview();
    if (url) URL.revokeObjectURL(url);
  }
}
