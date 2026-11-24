// Browser-side take checks and WAV encoding. Mirrors tamka_voices/studio/qc.py so the page can
// show the numbers the moment a take stops; the server re-computes them on the stored file and
// only the server's numbers are logged. Thresholds come from /api/config (the Python THRESHOLDS).
// Pure functions, no DOM: tests/test_studio_qc_js.py runs them under Node against qc.py.

export const FULL_SCALE = 32768;
export const FRAME_SECONDS = 0.02;
export const DBFS_FLOOR = -120;

/** Float samples in [-1, 1] → 16-bit integers, clamped (same rounding as the Python tests). */
export function floatToInt16(float32) {
  const out = new Int16Array(float32.length);
  for (let i = 0; i < float32.length; i++) {
    const s = Math.max(-1, Math.min(1, float32[i]));
    out[i] = Math.round(s * 32767);
  }
  return out;
}

/** 16-bit mono PCM WAV (RIFF, 44-byte header) as an ArrayBuffer. */
export function encodeWav(int16, sampleRate) {
  const dataBytes = int16.length * 2;
  const buf = new ArrayBuffer(44 + dataBytes);
  const v = new DataView(buf);
  const ascii = (offset, text) => {
    for (let i = 0; i < text.length; i++) v.setUint8(offset + i, text.charCodeAt(i));
  };
  ascii(0, "RIFF");
  v.setUint32(4, 36 + dataBytes, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  v.setUint32(16, 16, true); // fmt chunk size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, sampleRate, true);
  v.setUint32(28, sampleRate * 2, true); // byte rate
  v.setUint16(32, 2, true); // block align
  v.setUint16(34, 16, true); // bits per sample
  ascii(36, "data");
  v.setUint32(40, dataBytes, true);
  for (let i = 0; i < int16.length; i++) v.setInt16(44 + i * 2, int16[i], true);
  return buf;
}

export function db(power) {
  return power > 0 ? Math.max(DBFS_FLOOR, 10 * Math.log10(power)) : DBFS_FLOOR;
}

export function lettersIn(text) {
  let n = 0;
  for (const ch of text.normalize("NFC")) if (/\p{L}/u.test(ch)) n++;
  return n;
}

function quietFloor(powers) {
  const sorted = [...powers].sort((a, b) => a - b);
  const quiet = sorted.slice(0, Math.max(1, Math.floor(powers.length / 10)));
  return db(quiet.reduce((a, b) => a + b, 0) / quiet.length);
}

function silent(duration, peak, rms, clipped, noise, letters) {
  return {
    duration_s: duration, peak_dbfs: peak, rms_dbfs: rms, clipped_samples: clipped,
    speech_s: 0, speech_dbfs: DBFS_FLOOR, noise_floor_dbfs: noise, snr_db: 0,
    leading_silence_s: duration, trailing_silence_s: 0, letters, letters_per_s: 0,
    warnings: ["no_speech"],
  };
}

/** The same metrics and warnings as qc.analyse() in Python. */
export function analyse(samples, rate, text, t) {
  const n = samples.length;
  const duration = rate ? n / rate : 0;
  const letters = lettersIn(text);
  if (n === 0) return silent(0, DBFS_FLOOR, DBFS_FLOOR, 0, DBFS_FLOOR, letters);
  let peak = 0;
  let clipped = 0;
  for (let i = 0; i < n; i++) {
    const a = Math.abs(samples[i]);
    if (a > peak) peak = a;
    if (a >= t.clip_level) clipped++;
  }
  const size = Math.max(1, Math.round(rate * FRAME_SECONDS));
  const powers = [];
  let total = 0;
  for (let start = 0; start < n; start += size) {
    const end = Math.min(n, start + size);
    let energy = 0;
    for (let i = start; i < end; i++) energy += samples[i] * samples[i];
    total += energy;
    powers.push(energy / (end - start) / (FULL_SCALE * FULL_SCALE));
  }
  const frameS = size / rate;
  const levels = powers.map(db);
  const threshold = Math.max(Math.max(...levels) - t.speech_below_loudest_db, t.speech_floor_dbfs);
  const peakDbfs = peak > 0 ? 20 * Math.log10(peak / FULL_SCALE) : DBFS_FLOOR;
  const rmsDbfs = db(total / n / (FULL_SCALE * FULL_SCALE));
  let first = -1;
  let last = -1;
  levels.forEach((lv, i) => {
    if (lv > threshold) {
      if (first < 0) first = i;
      last = i;
    }
  });
  if (first < 0) return silent(duration, peakDbfs, rmsDbfs, clipped, quietFloor(powers), letters);
  const leading = first * frameS;
  const trailing = Math.max(0, duration - (last + 1) * frameS);
  const speechS = (last - first + 1) * frameS;
  let speechPower = 0;
  for (let i = first; i <= last; i++) speechPower += powers[i];
  const speechDb = db(speechPower / (last - first + 1));
  const outside = [...powers.slice(0, first), ...powers.slice(last + 1)];
  const noise =
    outside.length * frameS >= 0.1
      ? db(outside.reduce((a, b) => a + b, 0) / outside.length)
      : quietFloor(powers);
  const snr = speechDb - noise;
  const lps = speechS > 0 ? letters / speechS : 0;

  const w = [];
  if (clipped > 0) w.push("clipping");
  if (peakDbfs < t.too_quiet_peak_dbfs || speechDb < t.too_quiet_speech_dbfs) w.push("too_quiet");
  if (leading < t.lead_in_min_s) w.push("no_lead_in");
  else if (leading > t.silence_max_s) w.push("long_lead_in");
  if (trailing < t.tail_min_s) w.push("no_tail");
  else if (trailing > t.silence_max_s) w.push("long_tail");
  if (noise > t.noise_floor_max_dbfs || snr < t.snr_min_db) w.push("noisy");
  if (letters && lps > t.fast_letters_per_s) w.push("too_fast");
  else if (letters && lps < t.slow_letters_per_s && speechS > t.slow_min_speech_s) w.push("too_slow");
  return {
    duration_s: duration, peak_dbfs: peakDbfs, rms_dbfs: rmsDbfs, clipped_samples: clipped,
    speech_s: speechS, speech_dbfs: speechDb, noise_floor_dbfs: noise, snr_db: snr,
    leading_silence_s: leading, trailing_silence_s: trailing, letters, letters_per_s: lps,
    warnings: w,
  };
}
