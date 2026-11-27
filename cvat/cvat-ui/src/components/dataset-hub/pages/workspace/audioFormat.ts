/** Display helpers for audio assets. */

/** 2064 -> "0:02", 3_725_000 -> "1:02:05". Recordings under a second show tenths: 262 -> "0.3 s". */
export function formatDuration(durationMs: number): string {
  if (durationMs < 1000) return `${(durationMs / 1000).toFixed(1)} s`;
  const total = Math.round(durationMs / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = String(total % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${seconds}` : `${minutes}:${seconds}`;
}

/** 16000 -> "16 kHz", 44100 -> "44.1 kHz". */
export function formatSampleRate(sampleRate: number): string {
  const khz = sampleRate / 1000;
  return `${Number.isInteger(khz) ? khz : khz.toFixed(1)} kHz`;
}
