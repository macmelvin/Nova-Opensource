/* NOVA Listening Studio - capture resampler (Fix 4). Pure functions; no I/O, no network, no storage.
 *
 * Default: windowed-sinc anti-alias interpolator, Blackman window, 64 taps per side, 7.6 kHz cutoff
 * (at the input rate, capped at 0.45 x the input rate for inputs below 16 kHz). Kernels are
 * precomputed into a phase table per input rate, so there are no trig calls per tap.
 * Rollback: "linear" = the original linear interpolation with no anti-alias filter (unchanged code).
 * Output is 16 kHz, 16-bit mono PCM. The sinc path rounds to nearest; the linear path truncates
 * exactly as before.
 *
 * Works in the browser (window.NovaResampler) and under Node (module.exports).
 */
(function (root) {
  "use strict";

  const TARGET_RATE = 16000;
  const DEFAULTS = { taps: 64, cutoffHz: 7600, phases: 1024 };
  const tableCache = new Map();

  function assertRate(inRate) {
    if (!Number.isFinite(inRate) || inRate <= 0) throw new RangeError("input sample rate must be a positive number");
  }

  function concat(frames) {
    let total = 0;
    frames.forEach((f) => { total += f.length; });
    const mono = new Float32Array(total);
    let o = 0;
    frames.forEach((f) => { mono.set(f, o); o += f.length; });
    return mono;
  }

  // Original behaviour, kept for rollback. Linear interpolation, no anti-alias filter, truncation.
  function resampleLinear(mono, inRate) {
    assertRate(inRate);
    const ratio = inRate / TARGET_RATE;
    const outLen = Math.floor(mono.length / ratio);
    const out = new Int16Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const i0 = Math.floor(pos);
      const i1 = Math.min(i0 + 1, mono.length - 1);
      const frac = pos - i0;
      const v = mono[i0] * (1 - frac) + mono[i1] * frac;
      out[i] = Math.max(-1, Math.min(1, v)) * 32767;
    }
    return out;
  }

  function cutoffFor(inRate, cutoffHz) {
    return Math.min(cutoffHz, 0.45 * inRate);
  }

  // kernel(t) = 2 fc sinc(2 fc t) w(t), |t| <= H, with t in input samples and fc in cycles per sample.
  function kernel(t, fc, H) {
    if (Math.abs(t) > H) return 0;
    const x = 2 * Math.PI * fc * t;
    const s = Math.abs(x) < 1e-12 ? 1 : Math.sin(x) / x;
    const w = 0.42 + 0.5 * Math.cos(Math.PI * t / H) + 0.08 * Math.cos(2 * Math.PI * t / H);
    return 2 * fc * s * w;
  }

  function phaseTable(inRate, taps, cutoffHz, phases) {
    const key = `${inRate}|${taps}|${cutoffHz}|${phases}`;
    const hit = tableCache.get(key);
    if (hit) return hit;
    const fc = cutoffFor(inRate, cutoffHz) / inRate;
    const L = 2 * taps;
    const table = new Float64Array((phases + 1) * L);
    const norms = new Float64Array(phases + 1);
    for (let p = 0; p <= phases; p++) {
      const frac = p / phases;
      let norm = 0;
      for (let m = 0; m < L; m++) {
        const v = kernel(frac + (taps - 1 - m), fc, taps);
        table[p * L + m] = v;
        norm += v;
      }
      norms[p] = norm;
    }
    const entry = { table, norms, L };
    tableCache.set(key, entry);
    return entry;
  }

  // Precomputed-phase windowed-sinc resampler. Edges are normalised by the taps that exist.
  function resampleSinc(mono, inRate, opts) {
    assertRate(inRate);
    const o = Object.assign({}, DEFAULTS, opts || {});
    const n = mono.length;
    const out = new Int16Array(inRate === TARGET_RATE ? n : Math.floor(n / (inRate / TARGET_RATE)));
    if (inRate === TARGET_RATE) {                       // same rate: no filtering needed, only conversion
      for (let i = 0; i < n; i++) out[i] = Math.round(Math.max(-1, Math.min(1, mono[i])) * 32767);
      return out;
    }
    const { table, norms, L } = phaseTable(inRate, o.taps, o.cutoffHz, o.phases);
    const ratio = inRate / TARGET_RATE, H = o.taps, P = o.phases;
    for (let i = 0; i < out.length; i++) {
      const pos = i * ratio, c = Math.floor(pos), frac = pos - c;
      const p = Math.round(frac * P), base = p * L;
      const first = c - H + 1;
      let acc = 0;
      if (first >= 0 && c + H < n) {                    // interior: full kernel, precomputed norm
        for (let m = 0; m < L; m++) acc += mono[first + m] * table[base + m];
        acc /= norms[p];
      } else {                                          // edge: normalise by the taps that exist
        let norm = 0;
        for (let m = 0; m < L; m++) {
          const j = first + m;
          if (j < 0 || j >= n) continue;
          acc += mono[j] * table[base + m];
          norm += table[base + m];
        }
        acc = norm ? acc / norm : 0;
      }
      out[i] = Math.round(Math.max(-1, Math.min(1, acc)) * 32767);
    }
    return out;
  }

  const api = {
    mode: "sinc",                                       // "sinc" (default) or "linear" (rollback)
    defaults: Object.assign({}, DEFAULTS),
    TARGET_RATE,
    resampleLinear,
    resampleSinc,
    // frames: array of Float32Array chunks at inRate. Returns an ArrayBuffer of int16 LE PCM at 16 kHz.
    toPcm16(frames, inRate, mode) {
      const mono = concat(frames);
      const m = mode || api.mode;
      const out = m === "linear" ? resampleLinear(mono, inRate) : resampleSinc(mono, inRate);
      return out.buffer;
    },
    _clearCache() { tableCache.clear(); },
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.NovaResampler = api;
})(typeof window !== "undefined" ? window : globalThis);
