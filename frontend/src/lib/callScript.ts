export type Stage = "listening" | "careful" | "scam";

export const CALLER_NUMBER = "+358 9 000 9811";
export const LINE_GAP_MS = 1500;
export const FALLBACK_MS_PER_WORD = 380;

export const stageLevel = (s: Stage) => (s === "listening" ? 1 : s === "careful" ? 2 : 3);

/**
 * The call screen's stage from the pipeline's risk_level (dsa.pipeline decides; this only maps):
 * none / low -> listening, medium -> careful, high / critical -> scam. Anything else (no answer) is
 * "careful": a failed check is never shown as listening.
 */
export function callStageOf(risk: string | undefined): Stage {
  if (risk === "none" || risk === "low") return "listening";
  if (risk === "high" || risk === "critical") return "scam";
  return "careful";
}

/** The stage never goes down during one call. */
export const maxStage = (a: Stage, b: Stage): Stage => (stageLevel(b) > stageLevel(a) ? b : a);
