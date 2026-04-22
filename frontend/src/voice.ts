export interface VoiceInput {
  start(): void;
  stop(): void;
  pause(): void;
  resume(): void;
  onTranscript(handler: (text: string) => void): void;
  onError(handler: (err: string) => void): void;
}

export function createVoiceInput(): VoiceInput {
  const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
  const transcriptHandlers: Array<(t: string) => void> = [];
  const errorHandlers: Array<(e: string) => void> = [];

  if (!SR) {
    return {
      start() {},
      stop() {},
      pause() {},
      resume() {},
      onTranscript(h) { transcriptHandlers.push(h); },
      onError(h) { errorHandlers.push(h); h("Speech recognition not supported. Use Chrome."); },
    };
  }

  const rec = new SR() as any;
  rec.continuous = true;
  rec.interimResults = true;
  rec.lang = "en-US";

  let shouldListen = false;
  let paused = false;

  rec.onresult = (ev: any) => {
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      if (ev.results[i].isFinal) {
        const text = ev.results[i][0].transcript.trim();
        if (text) transcriptHandlers.forEach(h => h(text));
      }
    }
  };

  rec.onend = () => {
    if (shouldListen && !paused) {
      try { rec.start(); } catch {}
    }
  };

  rec.onerror = (ev: any) => {
    if (ev.error === "not-allowed") {
      errorHandlers.forEach(h => h("Microphone access denied."));
    }
  };

  return {
    start() {
      shouldListen = true;
      paused = false;
      try { rec.start(); } catch {}
    },
    stop() {
      shouldListen = false;
      paused = false;
      try { rec.abort(); } catch {}
    },
    pause() {
      paused = true;
      try { rec.abort(); } catch {}  // abort discards buffered audio — prevents echo
    },
    resume() {
      paused = false;
      if (shouldListen) {
        try { rec.start(); } catch {}
      }
    },
    onTranscript(h) { transcriptHandlers.push(h); },
    onError(h) { errorHandlers.push(h); },
  };
}

export interface AudioPlayer {
  enqueue(base64: string): void;
  stop(): void;
  getAnalyser(): AnalyserNode;
  onFinished(cb: () => void): void;
  ensureUnlocked(): void;
}

export function createAudioPlayer(): AudioPlayer {
  const audioCtx = new AudioContext();
  const analyser = audioCtx.createAnalyser();
  analyser.fftSize = 256;
  analyser.smoothingTimeConstant = 0.8;
  analyser.connect(audioCtx.destination);

  const queue: ArrayBuffer[] = [];
  let playing = false;
  let currentSource: AudioBufferSourceNode | null = null;
  const finishedCallbacks: Array<() => void> = [];

  function notifyFinished() {
    finishedCallbacks.forEach(cb => cb());
  }

  async function playNext() {
    if (queue.length === 0) {
      playing = false;
      notifyFinished();
      return;
    }
    playing = true;
    const buf = queue.shift()!;
    try {
      const decoded = await audioCtx.decodeAudioData(buf);
      const src = audioCtx.createBufferSource();
      src.buffer = decoded;
      src.connect(analyser);
      currentSource = src;
      src.onended = () => {
        currentSource = null;
        playNext();
      };
      if (audioCtx.state === "suspended") {
        await audioCtx.resume();
      }
      src.start();
    } catch {
      playNext();
    }
  }

  return {
    enqueue(base64: string) {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      queue.push(bytes.buffer);
      if (!playing) playNext();
    },
    stop() {
      queue.length = 0;
      if (currentSource) {
        try { currentSource.stop(); } catch {}
        currentSource = null;
      }
      playing = false;
    },
    getAnalyser() {
      return analyser;
    },
    onFinished(cb) {
      finishedCallbacks.push(cb);
    },
    ensureUnlocked() {
      if (audioCtx.state === "suspended") {
        const overlay = document.createElement("div");
        overlay.id = "audio-unlock";
        overlay.innerHTML = `<h2>Click to Enable Audio</h2><p>Chrome requires one click before I can speak, sir.</p>`;
        document.body.appendChild(overlay);
        const unlock = async () => {
          await audioCtx.resume();
          overlay.remove();
        };
        overlay.addEventListener("click", unlock);
        document.addEventListener("keydown", unlock, { once: true });
        document.addEventListener("touchstart", unlock, { once: true });
      }
    },
  };
}
