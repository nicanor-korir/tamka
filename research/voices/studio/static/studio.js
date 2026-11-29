// Tamka voice studio page. Talks only to the local studio server (same origin).
import { analyse, encodeWav, floatToInt16 } from "/static/qc.js";

const $ = (id) => document.getElementById(id);
const prefs = {
  get(key) {
    try { return localStorage.getItem(`tamka-studio.${key}`); } catch { return null; }
  },
  set(key, value) {
    try { localStorage.setItem(`tamka-studio.${key}`, value); } catch { /* private mode */ }
  },
};
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const NEW_SPEAKER = "__new__";
const SPEAKER_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;

const state = {
  config: null,
  speaker: "",
  lang: "",
  session: null,
  index: 0,
  mic: null, // { ctx, stream, node, source, sink, rate, label, deviceId }
  rec: null, // { chunks, frames, lineId, text, rate }
  take: null, // { lineId, url, qc, server, error, upload }
  sessionStart: null,
  breakShown: false,
  level: { peak: 0, shown: -60, clipUntil: 0, lastAria: 0 },
};

// ---------------------------------------------------------------------------------- helpers
async function api(path, options = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...options });
  let data = null;
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) throw new Error((data && data.error) || `HTTP ${res.status}`);
  return data;
}
const postJson = (path, body) =>
  api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

let statusTimer = 0;
function say(message, sticky = false) {
  clearTimeout(statusTimer);
  $("status").textContent = message;
  if (!sticky) statusTimer = setTimeout(() => { $("status").textContent = ""; }, 7000);
}

const fmtDb = (v) => (v <= -120 ? "-∞" : v.toFixed(1)) + " dBFS";
const fmtS = (v) => `${v.toFixed(2)} s`;
function fmtClock(ms) {
  const s = Math.floor(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}
const currentLine = () => (state.session ? state.session.lines[state.index] : undefined);
const langMeta = (code) => state.config.langs.find((l) => l.code === code);
const canRecord = (line) => Boolean(state.session && state.session.consent_ok && line && !line.excluded);

// ---------------------------------------------------------------------- speaker & language
async function loadSpeakers(select) {
  const { speakers } = await api("/api/speakers");
  const el = $("speaker");
  el.replaceChildren();
  for (const s of speakers) el.append(new Option(s.name + (s.consent ? "" : " (no consent yet)"), s.name));
  if (select && !speakers.some((s) => s.name === select)) el.append(new Option(`${select} (new)`, select));
  el.append(new Option("New speaker…", NEW_SPEAKER));
  const wanted = select || prefs.get("speaker");
  const pick = [...el.options].find((o) => o.value === wanted) ? wanted : speakers[0]?.name || NEW_SPEAKER;
  el.value = pick;
  onSpeakerSelect();
}

function onSpeakerSelect() {
  const value = $("speaker").value;
  const isNew = value === NEW_SPEAKER;
  $("new-speaker-field").hidden = !isNew;
  $("use-speaker").hidden = !isNew;
  if (!isNew) setSpeaker(value);
  else {
    state.speaker = "";
    state.session = null;
    render();
  }
}

function useNewSpeaker() {
  const name = $("new-speaker").value.trim();
  if (!SPEAKER_RE.test(name)) {
    say("Speaker names are 1-32 characters: a-z, 0-9, '-' or '_'.");
    $("new-speaker").focus();
    return;
  }
  loadSpeakers(name);
}

function setSpeaker(name) {
  state.speaker = name;
  prefs.set("speaker", name);
  loadSession(false);
}

function renderLangs() {
  const el = $("lang");
  for (const l of state.config.langs) el.append(new Option(`${l.name} (${l.code})`, l.code));
  const saved = prefs.get("lang");
  el.value = state.config.langs.some((l) => l.code === saved) ? saved : state.config.langs[0].code;
  state.lang = el.value;
}

async function loadSession(keepIndex) {
  if (!state.speaker || !state.lang) return render();
  try {
    state.session = await api(
      `/api/session?${new URLSearchParams({ speaker: state.speaker, lang: state.lang })}`,
    );
  } catch (err) {
    state.session = null;
    say(`Couldn't load the script: ${err.message}`);
    return render();
  }
  const lines = state.session.lines;
  if (!keepIndex) {
    const next = lines.findIndex((l) => !l.excluded && l.status !== "accepted" && l.status !== "skipped");
    state.index = next >= 0 ? next : 0;
  }
  state.index = Math.min(state.index, Math.max(0, lines.length - 1));
  render();
}

// ---------------------------------------------------------------------------------- consent
function renderConsent() {
  const show = Boolean(state.speaker && state.session && !state.session.consent_ok);
  const section = $("consent");
  if (!show) {
    section.hidden = true;
    return;
  }
  if (section.hidden || section.dataset.speaker !== state.speaker) {
    section.dataset.speaker = state.speaker;
    const c = state.config.consent;
    $("consent-intro").textContent = c.intro;
    $("consent-withdraw").textContent = c.withdraw.replace("<speaker>", state.speaker);
    const boxes = $("consent-boxes");
    boxes.replaceChildren();
    for (const box of c.boxes) {
      const label = document.createElement("label");
      label.className = "check";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.name = box.key;
      input.dataset.required = box.required ? "1" : "";
      input.addEventListener("change", updateConsentButton);
      const text = document.createElement("span");
      text.textContent = box.label + " ";
      const tag = document.createElement("span");
      tag.className = box.required ? "req" : "muted";
      tag.textContent = box.required ? "(required)" : "(optional)";
      text.append(tag);
      label.append(input, text);
      boxes.append(label);
    }
    updateConsentButton();
    section.hidden = false;
  }
}

function updateConsentButton() {
  const required = [...$("consent-boxes").querySelectorAll("input[data-required='1']")];
  const credit = $("consent-boxes").querySelector("input[name='credit']");
  $("credit-name-field").hidden = !credit?.checked;
  const needsName = Boolean(credit?.checked) && !$("credit-name").value.trim();
  $("consent-submit").disabled = !required.every((i) => i.checked) || needsName;
}

async function submitConsent(event) {
  event.preventDefault();
  const answers = {};
  for (const input of $("consent-boxes").querySelectorAll("input")) answers[input.name] = input.checked;
  try {
    await postJson("/api/consent", {
      speaker: state.speaker, answers, credit_name: answers.credit ? $("credit-name").value.trim() : null,
    });
    say("Consent saved. You can record now.");
    await loadSpeakers(state.speaker);
    $("line").focus();
  } catch (err) {
    say(`Consent not saved: ${err.message}`);
  }
}

// ---------------------------------------------------------------------------------- render
function render() {
  renderConsent();
  renderLine();
  renderProgress();
  renderProblems();
  updateButtons();
}

function renderLine() {
  const line = currentLine();
  const text = $("line-text");
  const set = (id, value) => { $(id).textContent = value; };
  $("line-flag").hidden = true;
  $("line-excluded").hidden = true;
  if (!line) {
    text.removeAttribute("lang");
    text.textContent = state.session ? "No lines in this script yet." : "Pick a speaker and a language.";
    for (const id of ["line-pos", "line-id", "line-status", "line-gloss", "line-source"]) set(id, "");
    $("line-status").hidden = true;
    return;
  }
  if (state.take && state.take.lineId !== line.id) clearTake();
  const lines = state.session.lines;
  set("line-pos", `Line ${state.index + 1} of ${lines.length}`);
  set("line-id", line.id);
  const status = line.excluded ? "excluded" : line.status;
  const badge = $("line-status");
  badge.hidden = false;
  badge.className = `badge is-${status}`;
  badge.textContent = {
    new: "Not recorded",
    takes: `${line.takes.length} take${line.takes.length === 1 ? "" : "s"}, none accepted`,
    accepted: `Accepted (take ${line.accepted?.take})`,
    skipped: "Skipped",
    excluded: "Can't be recorded",
  }[status];
  text.lang = langMeta(state.lang)?.html_lang || state.lang;
  text.textContent = line.text;
  const gloss = $("line-gloss");
  gloss.replaceChildren();
  if (line.corpus && line.gloss_sw) {
    const sw = document.createElement("span");
    sw.lang = "sw";
    sw.textContent = line.gloss_sw;
    gloss.append("Kiswahili: ", sw);
  } else if (line.gloss_en) {
    gloss.textContent = `“${line.gloss_en}”`;
  }
  const original = $("line-original");
  original.hidden = !line.original_text;
  original.textContent = line.original_text ? `Your edit. Corpus text: ${line.original_text}` : "";
  const score = line.corpus && line.score !== null ? ` · GlotLID P(Nandi) ${Number(line.score).toFixed(2)}` : "";
  set("line-source", `Source: ${line.source || "-"} · ${line.file}${score}`);
  const notes = [];
  if (line.flags.includes("placeholder")) {
    notes.push("Placeholder: this line contains “…”. Record it as written, skip it, or add a full sentence of your own (README → Your own sentences).");
  }
  if (line.accepted?.text_changed) notes.push("The script text changed after this take was accepted: record it again.");
  if (line.status === "skipped" && line.skip_reason) notes.push(`Skipped: ${line.skip_reason}`);
  if (notes.length) {
    $("line-flag").textContent = notes.join(" ");
    $("line-flag").hidden = false;
  }
  if (line.excluded) {
    $("line-excluded").textContent = `This line is ${line.excluded}: eval lines are never used for training.`;
    $("line-excluded").hidden = false;
  }
  if (!state.take) {
    if (line.accepted && line.accepted.qc) renderQc(line.accepted.qc, `accepted take ${line.accepted.take}, server check`);
    else renderQc(null, "");
  }
}

function renderQc(qc, source) {
  $("qc-source").textContent = source ? `(${source})` : "";
  const list = $("qc-warnings");
  const table = $("qc-table");
  list.replaceChildren();
  table.replaceChildren();
  if (!qc) return;
  if (!qc.warnings.length) {
    const li = document.createElement("li");
    li.className = "ok";
    li.textContent = "No problems found.";
    list.append(li);
  }
  for (const code of qc.warnings) {
    const li = document.createElement("li");
    li.textContent = state.config.warnings[code] || code;
    list.append(li);
  }
  const rows = [
    ["Duration", fmtS(qc.duration_s)],
    ["Speech", fmtS(qc.speech_s)],
    ["Peak", fmtDb(qc.peak_dbfs)],
    ["Speech level (RMS)", fmtDb(qc.speech_dbfs)],
    ["Noise floor", fmtDb(qc.noise_floor_dbfs)],
    ["Signal-to-noise", `${qc.snr_db.toFixed(1)} dB`],
    ["Silence before", fmtS(qc.leading_silence_s)],
    ["Silence after", fmtS(qc.trailing_silence_s)],
    ["Clipped samples", String(qc.clipped_samples)],
    ["Letters per second", qc.letters_per_s.toFixed(1)],
  ];
  for (const [name, value] of rows) {
    const tr = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = name;
    const td = document.createElement("td");
    td.textContent = value;
    tr.append(th, td);
    table.append(tr);
  }
}

function renderProgress() {
  const p = state.session?.progress || { done: 0, total: 0, accepted_minutes: 0, skipped: 0 };
  $("stat-done").textContent = `${p.done} / ${p.total}`;
  $("stat-minutes").textContent = Number(p.accepted_minutes).toFixed(1);
  $("stat-skipped").textContent = String(p.skipped);
  const frac = p.total ? p.done / p.total : 0;
  const bar = $("progress-bar");
  bar.setAttribute("aria-valuenow", frac.toFixed(2));
  bar.setAttribute("aria-valuetext", `${p.done} of ${p.total} lines done`);
  bar.querySelector(".bar-fill").style.transform = `scaleX(${frac})`;
}

function renderProblems() {
  const problems = state.session?.problems || [];
  $("problems").hidden = !problems.length;
  const list = $("problems-list");
  list.replaceChildren();
  for (const p of problems) {
    const li = document.createElement("li");
    li.textContent = p;
    list.append(li);
  }
}

function updateButtons() {
  const line = currentLine();
  const recording = Boolean(state.rec);
  const recordable = canRecord(line);
  $("btn-record").disabled = !recordable && !recording;
  $("btn-record").classList.toggle("is-recording", recording);
  $("record-label").textContent = recording ? "Stop" : "Record";
  $("btn-play").disabled = recording || !(state.take?.url || line?.accepted);
  $("btn-retake").disabled = !recordable;
  $("btn-prev").disabled = recording || state.index <= 0 || !line;
  $("btn-accept").disabled = recording || !line;
  $("btn-skip").disabled = recording || !line || !state.session?.consent_ok || Boolean(line?.excluded);
  $("btn-edit").hidden = !line?.corpus;
  $("btn-edit").disabled = recording || !line?.corpus || !state.session?.consent_ok || Boolean(line?.excluded);
  $("device").disabled = recording || !state.mic;
  $("speaker").disabled = recording;
  $("lang").disabled = recording;
}

// ------------------------------------------------------------------------------- microphone
async function startMic(deviceId) {
  if (!navigator.mediaDevices?.getUserMedia) {
    say("This browser can't record here. Open the studio from the address the server printed (127.0.0.1), in Chrome, Firefox or Safari.");
    return false;
  }
  stopMic();
  const audio = { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 };
  if (deviceId) audio.deviceId = { exact: deviceId };
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio });
  } catch (err) {
    say(`Microphone not available: ${err.message}`);
    return false;
  }
  const track = stream.getAudioTracks()[0];
  const settings = track.getSettings ? track.getSettings() : {};
  let ctx;
  try {
    ctx = settings.sampleRate ? new AudioContext({ sampleRate: settings.sampleRate }) : new AudioContext();
  } catch {
    ctx = new AudioContext();
  }
  const source = ctx.createMediaStreamSource(stream);
  const sink = ctx.createGain();
  sink.gain.value = 0; // keeps the graph running; nothing is played back while recording
  sink.connect(ctx.destination);
  let node = null;
  if (ctx.audioWorklet && window.AudioWorkletNode) {
    try {
      await ctx.audioWorklet.addModule("/static/recorder-worklet.js");
      node = new AudioWorkletNode(ctx, "tamka-recorder", {
        numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: "explicit",
      });
      node.port.onmessage = (e) => onAudio(e.data);
    } catch {
      node = null;
    }
  }
  if (!node) {
    node = ctx.createScriptProcessor(4096, 1, 1);
    node.onaudioprocess = (e) => onAudio(new Float32Array(e.inputBuffer.getChannelData(0)));
  }
  source.connect(node);
  node.connect(sink);
  await ctx.resume();
  state.mic = {
    ctx, stream, node, source, sink, rate: ctx.sampleRate, label: track.label || "",
    deviceId: settings.deviceId || deviceId || "",
  };
  track.addEventListener("ended", () => {
    say("The microphone was disconnected.");
    stopMic();
  });
  await listDevices();
  const info = [`${track.label || "Microphone"}`, `${ctx.sampleRate} Hz`, "16-bit mono WAV",
    window.AudioWorkletNode && node instanceof window.AudioWorkletNode ? "AudioWorklet" : "ScriptProcessor (fallback)"];
  $("mic-info").textContent = info.join(" · ");
  const on = ["echoCancellation", "noiseSuppression", "autoGainControl"].filter((k) => settings[k] === true);
  const warn = $("mic-warning");
  warn.hidden = !on.length;
  warn.textContent = on.length ? `The browser kept ${on.join(", ")} on; takes may sound processed. Try another browser.` : "";
  $("mic-on").textContent = "Microphone on";
  $("mic-on").disabled = true;
  updateButtons();
  return true;
}

function stopMic() {
  const mic = state.mic;
  if (!mic) return;
  state.mic = null;
  if (state.rec) state.rec = null;
  for (const t of mic.stream.getTracks()) t.stop();
  mic.ctx.close().catch(() => {});
  $("mic-on").textContent = "Turn on the microphone";
  $("mic-on").disabled = false;
  updateButtons();
}

async function listDevices() {
  const devices = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
  const el = $("device");
  el.replaceChildren();
  devices.forEach((d, i) => el.append(new Option(d.label || `Microphone ${i + 1}`, d.deviceId)));
  if (state.mic) el.value = state.mic.deviceId;
  el.disabled = !devices.length;
}

async function onDeviceChange() {
  const id = $("device").value;
  prefs.set("device", id);
  if (await startMic(id)) say(`Using ${state.mic.label || "the selected microphone"}.`);
}

function onAudio(chunk) {
  let peak = 0;
  for (let i = 0; i < chunk.length; i++) {
    const a = Math.abs(chunk[i]);
    if (a > peak) peak = a;
  }
  if (peak > state.level.peak) state.level.peak = peak;
  const rec = state.rec;
  if (rec) {
    rec.chunks.push(chunk);
    rec.frames += chunk.length;
    if (rec.frames / rec.rate >= state.config.limits.max_seconds - 0.05) {
      stopRecording();
      say(`Stopped at the ${state.config.limits.max_seconds} s limit.`);
    }
  }
}

function drawMeter(now) {
  const lv = state.level;
  const peak = lv.peak;
  lv.peak = 0;
  const peakDb = peak > 0 ? 20 * Math.log10(peak) : -60;
  lv.shown = reducedMotion.matches ? peakDb : Math.max(peakDb, lv.shown - 1.2);
  const shown = Math.max(-60, Math.min(0, lv.shown));
  if (peak >= 0.998) lv.clipUntil = now + 1500;
  const meter = $("meter");
  meter.querySelector(".meter-fill").style.transform = `scaleX(${(shown + 60) / 60})`;
  meter.classList.toggle("is-clip", now < lv.clipUntil);
  meter.classList.toggle("is-hot", shown > -6);
  if (now - lv.lastAria > 500) {
    lv.lastAria = now;
    const text = state.mic ? (shown <= -59.5 ? "silent" : `${shown.toFixed(0)} dBFS`) : "microphone off";
    meter.setAttribute("aria-valuenow", shown.toFixed(0));
    meter.setAttribute("aria-valuetext", now < lv.clipUntil ? `${text}, clipping` : text);
    $("meter-db").textContent = state.mic ? (shown <= -59.5 ? "-∞ dBFS" : `${shown.toFixed(1)} dBFS`) : "off";
  }
  requestAnimationFrame(drawMeter);
}

// -------------------------------------------------------------------------------- recording
async function toggleRecord() {
  if (state.rec) return stopRecording();
  return startRecording();
}

async function startRecording() {
  const line = currentLine();
  if (!state.session?.consent_ok) return say("Confirm the consent form first.");
  if (!line) return say("No line to record.");
  if (line.excluded) return say("This line can't be recorded (it's in the Nandi clean eval set).");
  if (!state.mic) {
    if (await startMic(prefs.get("device") || "")) say("Microphone on. Press Space to record.");
    return;
  }
  if (state.mic.ctx.state !== "running") await state.mic.ctx.resume();
  clearTake();
  state.rec = { chunks: [], frames: 0, lineId: line.id, text: line.text, rate: state.mic.rate };
  if (!state.sessionStart) state.sessionStart = Date.now();
  say("Recording… press Space to stop.", true);
  updateButtons();
}

function stopRecording() {
  const rec = state.rec;
  if (!rec) return;
  state.rec = null;
  updateButtons();
  const merged = new Float32Array(rec.frames);
  let offset = 0;
  for (const c of rec.chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  if (merged.length / rec.rate < 0.3) {
    say("Too short; nothing saved. Press Space, read the line, then press Space again.");
    return;
  }
  const int16 = floatToInt16(merged);
  const qc = analyse(int16, rec.rate, rec.text, state.config.thresholds);
  const blob = new Blob([encodeWav(int16, rec.rate)], { type: "audio/wav" });
  const take = { lineId: rec.lineId, url: URL.createObjectURL(blob), qc, server: null, error: null };
  state.take = take;
  $("player").src = take.url;
  renderQc(qc, "browser check; saving…");
  say(`Stopped: ${(merged.length / rec.rate).toFixed(1)} s. Saving…`);
  take.upload = upload(take, blob);
  updateButtons();
}

async function upload(take, blob) {
  const query = new URLSearchParams({
    speaker: state.speaker, lang: state.lang, id: take.lineId, device: state.mic?.label || "",
  });
  try {
    const { take: record } = await api(`/api/take?${query}`, {
      method: "POST", headers: { "Content-Type": "audio/wav" }, body: blob,
    });
    take.server = record;
    if (state.take === take) renderQc(record.qc, `take ${record.take}, server check`);
    const n = record.warnings.length;
    say(`Take ${record.take} saved${n ? ` with ${n} warning${n === 1 ? "" : "s"} (see Take check)` : ", no problems found"}. → accepts it.`);
    const keep = state.take;
    await loadSession(true);
    state.take = keep;
    updateButtons();
  } catch (err) {
    take.error = err.message;
    say(`Take not saved: ${err.message}`);
  }
}

function clearTake() {
  if (state.take?.url) URL.revokeObjectURL(state.take.url);
  state.take = null;
  const player = $("player");
  player.pause();
  player.removeAttribute("src");
  player.load();
}

function play() {
  if (state.rec) return say("Stop recording first (Space).");
  const line = currentLine();
  const player = $("player");
  if (!player.paused) return player.pause();
  if (state.take?.url) {
    if (player.src !== state.take.url) player.src = state.take.url;
  } else if (line?.accepted) {
    player.src = `/api/audio?${new URLSearchParams({ speaker: state.speaker, lang: state.lang, id: line.id })}`;
  } else {
    return say("No take to play yet.");
  }
  player.play().catch((err) => say(`Can't play: ${err.message}`));
}

async function retake() {
  if (state.rec) {
    state.rec = null; // discard the running recording and start again
    updateButtons();
  }
  say("Re-take.");
  return startRecording();
}

// ------------------------------------------------------------------------------- navigation
function go(delta) {
  if (!state.session) return;
  const n = state.session.lines.length;
  const next = state.index + delta;
  if (next < 0) return say("This is the first line.");
  if (next >= n) return say("That was the last line. Add your own lines in scripts/ (see the README).");
  state.index = next;
  clearTake();
  render();
}

async function acceptNext() {
  if (state.rec) return say("Stop recording first (Space).");
  const line = currentLine();
  if (!line) return;
  const take = state.take;
  if (take && take.lineId === line.id) {
    say("Saving…", true);
    await take.upload;
    if (!take.server) return say("This take wasn't saved, so it can't be accepted. Record it again.");
    try {
      await postJson("/api/accept", { speaker: state.speaker, lang: state.lang, id: line.id, take: take.server.take });
    } catch (err) {
      return say(`Not accepted: ${err.message}`);
    }
    clearTake();
    await loadSession(true);
    say(`Accepted take ${take.server.take}.`);
  }
  go(1);
}

function openSkip() {
  if (state.rec) return say("Stop recording first (Space).");
  if ($("btn-skip").disabled) return;
  $("skip-form").reset();
  const corpus = Boolean(currentLine()?.corpus);
  $("skip-corpus").hidden = !corpus;
  $("skip-general").hidden = corpus;
  $("skip-general").disabled = corpus;
  const labels = $("skip-labels");
  labels.replaceChildren();
  if (corpus) {
    Object.entries(state.config.label_reasons).forEach(([code, text], i) => {
      const label = document.createElement("label");
      label.className = "check";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "label";
      input.value = code;
      input.required = i === 0;
      label.append(input, ` ${text}`);
      labels.append(label);
    });
  }
  $("skip-dialog").showModal();
}

function openEdit() {
  if (state.rec) return say("Stop recording first (Space).");
  const line = currentLine();
  if (!line?.corpus || $("btn-edit").disabled) return;
  $("edit-original").textContent = line.original_text || line.text;
  $("edit-text").value = line.text;
  $("edit-dialog").showModal();
  $("edit-text").focus();
}

async function submitEdit(event) {
  event.preventDefault();
  const dialog = $("edit-dialog");
  const action = event.submitter?.value;
  if (action === "cancel") return dialog.close();
  const line = currentLine();
  const text = action === "reset" ? (line.original_text || line.text) : $("edit-text").value.normalize("NFC").trim();
  if (!text) return $("edit-text").focus();
  dialog.close();
  try {
    await postJson("/api/edit", { speaker: state.speaker, lang: state.lang, id: line.id, text });
    clearTake();
    await loadSession(true);
    say(action === "reset" ? "Back to the corpus text." : "Text saved. Press Space to record it.");
    $("line").focus();
  } catch (err) {
    say(`Text not saved: ${err.message}`);
  }
}

async function submitSkip(event) {
  event.preventDefault();
  const dialog = $("skip-dialog");
  if (event.submitter?.value === "cancel") return dialog.close();
  const form = $("skip-form");
  if (!form.reportValidity()) return;
  const data = new FormData(form);
  const note = $("skip-note").value.trim();
  dialog.close();
  const line = currentLine();
  const body = line.corpus
    ? { speaker: state.speaker, lang: state.lang, id: line.id, label: data.get("label"), reason: note }
    : { speaker: state.speaker, lang: state.lang, id: line.id, reason: note ? `${data.get("reason")}: ${note}` : data.get("reason") };
  try {
    await postJson("/api/skip", body);
    await loadSession(true);
    say("Skipped.");
    go(1);
  } catch (err) {
    say(`Not skipped: ${err.message}`);
  }
}

// ---------------------------------------------------------------------------- session clock
function tick() {
  if (!state.sessionStart) return;
  const elapsed = Date.now() - state.sessionStart;
  $("stat-session").textContent = fmtClock(elapsed);
  const limit = state.config.break_after_minutes;
  if (!state.breakShown && elapsed >= limit * 60_000) {
    state.breakShown = true;
    $("break-minutes").textContent = String(limit);
    $("break").hidden = false;
  }
}

// --------------------------------------------------------------------------------- keyboard
function onKey(e) {
  if (e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
  if ($("skip-dialog").open || $("edit-dialog").open) return;
  const target = e.target instanceof Element ? e.target : null;
  if (target?.closest("input, select, textarea, [contenteditable='true']")) return;
  const onControl = Boolean(target?.closest("button, a, summary, audio"));
  const actions = {
    " ": onControl ? null : toggleRecord,
    Enter: onControl ? null : play,
    p: play, P: play,
    r: retake, R: retake,
    s: openSkip, S: openSkip,
    e: openEdit, E: openEdit,
    ArrowRight: acceptNext,
    ArrowLeft: () => (state.rec ? say("Stop recording first (Space).") : go(-1)),
  };
  const action = actions[e.key];
  if (!action) return;
  e.preventDefault();
  action();
}

// A mouse click leaves focus on the line, so Space keeps meaning "record".
function clicked(handler) {
  return (e) => {
    handler();
    if (e.detail > 0) $("line").focus({ preventScroll: true });
  };
}

// ------------------------------------------------------------------------------------- init
async function init() {
  try {
    state.config = await api("/api/config");
  } catch (err) {
    say(`The studio server isn't answering: ${err.message}`, true);
    return;
  }
  renderLangs();
  $("speaker").addEventListener("change", onSpeakerSelect);
  $("use-speaker").addEventListener("click", useNewSpeaker);
  $("new-speaker").addEventListener("keydown", (e) => { if (e.key === "Enter") useNewSpeaker(); });
  $("lang").addEventListener("change", () => {
    state.lang = $("lang").value;
    prefs.set("lang", state.lang);
    clearTake();
    loadSession(false);
  });
  $("consent-form").addEventListener("submit", submitConsent);
  $("mic-on").addEventListener("click", () => startMic(prefs.get("device") || ""));
  $("device").addEventListener("change", onDeviceChange);
  $("btn-record").addEventListener("click", clicked(toggleRecord));
  $("btn-play").addEventListener("click", clicked(play));
  $("btn-retake").addEventListener("click", clicked(retake));
  $("btn-prev").addEventListener("click", clicked(() => go(-1)));
  $("btn-accept").addEventListener("click", clicked(acceptNext));
  $("btn-skip").addEventListener("click", openSkip);
  $("skip-form").addEventListener("submit", submitSkip);
  $("btn-edit").addEventListener("click", openEdit);
  $("edit-form").addEventListener("submit", submitEdit);
  $("credit-name").addEventListener("input", updateConsentButton);
  $("break-ok").addEventListener("click", () => { $("break").hidden = true; $("line").focus(); });
  document.addEventListener("keydown", onKey);
  setInterval(tick, 1000);
  requestAnimationFrame(drawMeter);
  await loadSpeakers(null);
}

init();
