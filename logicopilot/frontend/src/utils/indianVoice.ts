/** Listen (read a skill aloud): an Indian English woman's voice from the browser, where the computer
 *  has one - Veena (Mac), Heera / Neerja (Windows / Edge), Lekha / Isha, Android's en-IN voices.
 *  Order: a known woman's en-IN voice, then any en-IN voice that is not a known man's, then any en-IN
 *  voice; none = the browser's default, still spoken as en-IN. */

const WOMEN = /veena|heera|neerja|kalpana|swara|aditi|raveena|lekha|isha|female|woman|en-in-x-(ena|enc|end)/i;
const MEN = /rishi|ravi|prabhat|hemant|male|man\b|en-in-x-(ene|ahp)/i;

if (typeof window !== "undefined" && window.speechSynthesis) {
  window.speechSynthesis.getVoices();                         // voices load late in Chrome: ask early
  window.speechSynthesis.addEventListener?.("voiceschanged", () => window.speechSynthesis.getVoices());
}

export function indianWomanVoice(): SpeechSynthesisVoice | null {
  const voices = window.speechSynthesis?.getVoices() || [];
  const indian = voices.filter((v) => v.lang.replace("_", "-").toLowerCase() === "en-in");
  return indian.find((v) => WOMEN.test(v.name) || WOMEN.test(v.voiceURI))
    || indian.find((v) => !MEN.test(v.name) && !MEN.test(v.voiceURI))
    || indian[0] || null;
}

/** A ready utterance: Indian English, a woman's voice when the computer has one, a little slower. */
export function indianUtterance(text: string): SpeechSynthesisUtterance {
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-IN";
  u.rate = 0.95;
  const v = indianWomanVoice();
  if (v) u.voice = v;
  return u;
}
