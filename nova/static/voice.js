/* Talking and spoken replies. Hold the microphone button, or click once to start and again to finish.
   The transcript goes into the message box for you to check: nothing is sent by itself. */
const MAX_RECORD_MS = 60000;
let wanted = false;     // button is currently held
let recording = null;   // { stream, context, frames, timer } while the mic is open
let voiceReady = { input: false, output: false };
let latched = false;    // a short click keeps recording until the next click
let pressedAt = 0;
const CLICK_MS = 450;

const voiceStatus = (text) => { $("voice-status").textContent = text || ""; };

/* ---------- spoken replies ---------- */
let speech = { turn: 0, queue: Promise.resolve(), audio: null, pending: 0, read: 0 };

function stopSpeaking() {
  speech.turn += 1;                 // anything queued for an older turn is skipped
  speech.audio?.pause();
  speech.audio?.onended?.();
  speech.queue = Promise.resolve();
  speech.pending = 0;
  $("hush").hidden = true;
}

function say(text) {
  if (!$("speak").checked || !voiceReady.output || wanted || recording || !/[\p{L}\p{N}]/u.test(text)) return;
  const turn = speech.turn;
  const clip = send("POST", "/api/voice/speak", { text: text.slice(0, 4000) })
    .then((r) => r.blob()).catch((err) => { showError(err.message); return null; });
  speech.pending += 1;
  $("hush").hidden = false;
  speech.queue = speech.queue.then(async () => {
    const blob = await clip;
    if (blob && turn === speech.turn) {
      const url = URL.createObjectURL(blob);
      await new Promise((done) => {
        speech.audio = new Audio(url);
        speech.audio.onended = speech.audio.onerror = done;
        speech.audio.play().catch(done);   // browser may block sound before any click
      });
      URL.revokeObjectURL(url);
    }
    if (turn === speech.turn && --speech.pending === 0) $("hush").hidden = true;
  });
}

// A new reply is starting.
function voiceNewReply() {
  stopSpeaking();
  speech.read = 0;
}

// Reads the reply a sentence at a time while it is still being written.
function voiceFeed(text, finished) {
  if (speech.read < 0) return;      // you stopped this reply
  const rest = text.slice(speech.read);
  let cut = rest.length;
  if (!finished) {
    if ((text.split("```").length - 1) % 2) return;   // inside a code block
    const ends = [...rest.matchAll(/[.!?](?=\s)|[。！？]|\n/g)];
    cut = ends.length ? ends.at(-1).index + 1 : 0;
    if (cut < 12) return;
  }
  speech.read += cut;
  say(rest.slice(0, cut));
}

function hush() {
  speech.read = -1;
  stopSpeaking();
}

/* ---------- push-to-talk ---------- */
function wavBlob(pcm) {
  const header = new DataView(new ArrayBuffer(44));
  const text = (at, s) => [...s].forEach((c, i) => header.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF"); header.setUint32(4, 36 + pcm.byteLength, true); text(8, "WAVE");
  text(12, "fmt "); header.setUint32(16, 16, true); header.setUint16(20, 1, true);
  header.setUint16(22, 1, true); header.setUint32(24, 16000, true);
  header.setUint32(28, 32000, true); header.setUint16(32, 2, true); header.setUint16(34, 16, true);
  text(36, "data"); header.setUint32(40, pcm.byteLength, true);
  return new Blob([header, pcm], { type: "audio/wav" });
}

function micProblem(err) {
  if (err.name === "NotAllowedError" || err.name === "SecurityError") {
    return "Microphone access was refused. Allow it for this page in your browser's site settings, and allow your browser in System Settings › Privacy & Security › Microphone. Then reload this page. You can keep typing.";
  }
  if (err.name === "NotFoundError") return "No microphone found. Check that one is connected and chosen in System Settings › Sound › Input. You can keep typing.";
  if (err.name === "NotReadableError") return "The microphone is in use by another app, or cannot be opened. Close the other app and try again. You can keep typing.";
  return `Could not use the microphone (${err.name || "unknown error"}). You can keep typing.`;
}

// A three-second check used by Setup: says what is wrong in plain words. Nothing is stored or sent.
async function testMicrophone(report) {
  if (!navigator.mediaDevices?.getUserMedia) return report("This browser cannot record audio. Open NOVA in Chrome or Safari.");
  let stream = null, context = null;
  try {
    report("Listening for 3 seconds. Say something now…");
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    context = new AudioContext();
    await context.resume();
    const meter = context.createAnalyser();
    context.createMediaStreamSource(stream).connect(meter);
    const data = new Float32Array(meter.fftSize);
    let peak = 0;
    for (const end = Date.now() + 3000; Date.now() < end;) {
      await new Promise((done) => setTimeout(done, 100));
      meter.getFloatTimeDomainData(data);
      for (const v of data) peak = Math.max(peak, Math.abs(v));
    }
    const name = stream.getAudioTracks()[0]?.label || "the microphone";
    report(peak < 0.013
      ? `Only silence from ${name}. Check System Settings › Sound › Input (raise Input volume) and Privacy & Security › Microphone (allow your browser), then restart the browser.`
      : `Working: ${name} hears you.`);
  } catch (err) {
    report(micProblem(err));
  } finally {
    stream?.getTracks().forEach((t) => t.stop());
    context?.close().catch(() => {});
  }
}

function release(session) {
  latched = false;
  clearTimeout(session.timer);
  session.stream.getTracks().forEach((t) => t.stop());
  session.context.close().catch(() => {});
  $("mic").classList.remove("live");
}

async function startRecording() {
  if (wanted || recording || !voiceReady.input) return;
  wanted = true;
  hush();                           // never record NOVA's own voice
  showError("");
  voiceStatus("Starting microphone…");
  let session = null;
  try {
    const stream = await navigator.mediaDevices.getUserMedia(
      { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
    session = { stream, context: new AudioContext(), frames: [] };
    await session.context.audioWorklet.addModule("/capture-worklet.js");
    await session.context.resume();   // some browsers start it paused, which records nothing
    if (!wanted) { release(session); voiceStatus("Cancelled."); return; }
    const node = new AudioWorkletNode(session.context, "capture");
    node.port.onmessage = (event) => session.frames.push(event.data);
    session.context.createMediaStreamSource(stream).connect(node);
    session.timer = setTimeout(stopRecording, MAX_RECORD_MS);
    recording = session;
    $("mic").classList.add("live");
    voiceStatus(latched ? "Listening… click the microphone again to finish, Esc to cancel."
      : "Listening… release to finish, Esc to cancel.");
  } catch (err) {
    if (session) release(session);
    wanted = false;
    voiceStatus("");
    showError(micProblem(err));
  }
}

function cancelRecording() {
  wanted = false;
  latched = false;
  if (!recording) return;
  release(recording);
  recording = null;                 // audio is discarded
  voiceStatus("Cancelled.");
}

async function stopRecording() {
  wanted = false;
  latched = false;
  const session = recording;
  if (!session) return;
  recording = null;
  const rate = session.context.sampleRate;
  release(session);
  if (!session.frames.length) { voiceStatus("The microphone sent no sound. Use Setup & updates › Voice input › Test microphone."); return; }
  const pcm = NovaResampler.toPcm16(session.frames, rate);
  session.frames.length = 0;
  if (pcm.byteLength < 16000 * 2 * 0.3) { voiceStatus("Too short. Hold the button while you speak."); return; }
  voiceStatus("Transcribing…");
  $("mic").disabled = true;
  try {
    const result = await (await api(`/api/voice/transcribe?language=${$("voice-lang").value}`,
      { method: "POST", headers: { "Content-Type": "audio/wav" }, body: wavBlob(pcm) })).json();
    if (!result.text) {
      voiceStatus("I didn't hear anything. Check the microphone and try again.");
    } else {
      const box = $("input");
      box.value = box.value.trim() ? `${box.value.trim()} ${result.text}` : result.text;
      box.focus();
      voiceStatus("Check the text, then press Send.");
    }
  } catch (err) {
    voiceStatus("");
    showError(err.message);
  }
  $("mic").disabled = false;
}

$("mic").onpointerdown = (event) => {
  if (event.button !== 0) return;
  $("mic").setPointerCapture?.(event.pointerId);
  pressMic();
};
$("mic").onpointerup = liftMic;
$("mic").onpointercancel = cancelRecording;
$("mic").oncontextmenu = (event) => event.preventDefault();
$("mic").onkeydown = (event) => {
  if ((event.key === " " || event.key === "Enter") && !event.repeat) { event.preventDefault(); pressMic(); }
};
$("mic").onkeyup = (event) => {
  if (event.key === " " || event.key === "Enter") { event.preventDefault(); liftMic(); }
};
function pressMic() {
  if (latched) { latched = false; stopRecording(); return; }
  pressedAt = Date.now();
  startRecording();
}
function liftMic() {
  if (!wanted || latched) return;
  if (Date.now() - pressedAt < CLICK_MS) {
    latched = true;
    voiceStatus("Listening… click the microphone again to finish, Esc to cancel.");
    return;
  }
  stopRecording();
}
$("hush").onclick = hush;
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") { cancelRecording(); hush(); }
});
document.addEventListener("visibilitychange", () => { if (document.hidden) cancelRecording(); });
window.addEventListener("pagehide", () => { cancelRecording(); stopSpeaking(); });

$("speak").checked = localStorage.getItem("nova.speak") === "yes";
$("speak").onchange = () => {
  localStorage.setItem("nova.speak", $("speak").checked ? "yes" : "no");
  if (!$("speak").checked) hush();
};
$("voice-lang").value = localStorage.getItem("nova.voiceLang") || "auto";
$("voice-lang").onchange = () => localStorage.setItem("nova.voiceLang", $("voice-lang").value);

(async () => {
  try { voiceReady = await (await api("/api/voice")).json(); } catch { return; }
  const canRecord = Boolean(navigator.mediaDevices?.getUserMedia && window.AudioWorkletNode);
  const serverReady = voiceReady.input;
  voiceReady.input = serverReady && canRecord;
  $("mic").disabled = !voiceReady.input;
  $("speak").disabled = !voiceReady.output;
  if (serverReady && !canRecord) voiceStatus("This browser cannot record audio here. Use Safari or Chrome at the address NOVA shows. Typing works as usual.");
  else if (!voiceReady.input) voiceStatus(voiceReady.detail || "Voice input is not set up. Typing works as usual.");
})();
