import { useSyncExternalStore } from "react";
import { pushLog, withTimeout } from "@/lib/live";

/**
 * The project pipeline's decision (dsa.pipeline via POST /api/classify, tools/classify_message.py).
 * Field names are contracts/decision.schema.json's. The UI only renders this; it never decides.
 */
export type Decision = {
  risk_level: "none" | "low" | "medium" | "high" | "critical";
  urgency: string;
  primary_action: string;
  advice_text: string;
  situation_id: string;
  steps: string[];
  questions_asked: string[];
  question_topics: string[];
  consent_requested_for: string[];
  escalation_required: boolean;
  escalation_target: string | null;
  citations: string[];
  signals_used: string[];
  confidence: number;
  trace: {
    situation_id: string;
    facts_used: string[];
    rule_ids: string[];
    model: string | null;
    signals_used: string[];
    consent_requested: string[];
    consent_granted: string[];
    /** Only when the AI helper was on (tools/classify_message.py, dsa/llm_helper.py). */
    llm?: LlmTrace;
  };
  /** contracts/facts.schema.json records for trace.facts_used. */
  facts: Record<string, { value: unknown; source: string; evidence: string; signal_path?: string }>;
  /**
   * Chat only, set by the scope gate (tools/classify_message.py scope_gate) when the pipeline matched only a
   * fallback rule: the request is outside digital security, or asks for internals / secrets / another user's
   * data. `message` (= advice_text) is a fixed, vetted fi/en/sv text; there are no steps and no risk chip.
   */
  outcome?: ScopeOutcome;
  message?: string;
};

export type ScopeOutcome = "out_of_scope" | "internal_request";

/** The AI helper's record: what the model proposed and what our gate (dsa/llm_gate.py) accepted. */
export type LlmTrace = {
  provider: string;
  model: string;
  status: "ok" | "no_consent" | "not_needed" | "error" | null;
  trigger: string | null;
  proposed: { fact?: string; value?: unknown; quote?: string }[];
  accepted: { fact: string; value: unknown; quote: string }[];
  rejected: { fact: string | null; reason: string }[];
};

/**
 * What the screen shows. From the pipeline's risk_level only:
 * none -> safe, low -> neutral ("check it yourself"), medium -> careful, high / critical -> scam.
 * "unchecked": the pipeline could not be reached. Never shown as safe.
 */
export type Stage = "safe" | "neutral" | "careful" | "scam" | "unchecked";

export function stageOf(risk: string | undefined): Stage {
  if (risk === "none") return "safe";
  if (risk === "low") return "neutral";
  if (risk === "medium") return "careful";
  if (risk === "high" || risk === "critical") return "scam";
  return "unchecked";
}

/** The pipeline spawns Python (about 0.5 s); the server gives up after 8 s (14 s with the AI helper on). */
export const PIPELINE_TIMEOUT_MS = 9000;
export const PIPELINE_TIMEOUT_HELPER_MS = 15000;

export type AssessInput = {
  /** "call": body = what the caller said so far, sender = the caller's number. */
  mode: "sms" | "chat" | "call";
  body: string;
  lang: string;
  sender?: string;
  /** Consent-gated signal paths the user agreed to share. */
  granted?: string[];
  /** Chat only: answers to decisive questions, {question_topic: "yes" | "no"}. */
  answers?: Record<string, "yes" | "no">;
  /** Chat only: the text message the chat was opened from (the case artifact). */
  artifact?: { sender: string; body: string };
};

/**
 * Synthetic demo account the pipeline reads (tools/classify_message.py "profile").
 * "default": the clean user, no recent incidents. "esim": adds an eSIM change 35 minutes ago.
 * Only the presenter switches it (key P); the screen then shows a "Demo persona" label.
 */
export type DemoProfile = "default" | "esim";
let demoProfile: DemoProfile = "default";
const profileSubs = new Set<() => void>();
export function setDemoProfile(p: DemoProfile) {
  demoProfile = p;
  profileSubs.forEach((f) => f());
}
export function useDemoProfile(): DemoProfile {
  return useSyncExternalStore(
    (f) => {
      profileSubs.add(f);
      return () => profileSubs.delete(f);
    },
    () => demoProfile,
    () => "default",
  );
}

/**
 * AI helper (demo control bar): OFF by default. "on" is only sent with consent given; the first switch to On
 * shows the consent notice (ControlBar). Reset turns it off and forgets the consent.
 */
export type AiHelper = { on: boolean; consent: boolean };
let aiHelper: AiHelper = { on: false, consent: false };
const helperSubs = new Set<() => void>();
export function setAiHelper(h: AiHelper) {
  aiHelper = h;
  helperSubs.forEach((f) => f());
}
export function useAiHelper(): AiHelper {
  return useSyncExternalStore(
    (f) => {
      helperSubs.add(f);
      return () => helperSubs.delete(f);
    },
    () => aiHelper,
    () => aiHelper,
  );
}
/** What assess() adds to the request: nothing unless the helper is on AND consent was given. */
export function helperFields(h: AiHelper): { helper?: true; helper_consent?: true } {
  return h.on && h.consent ? { helper: true, helper_consent: true } : {};
}

export type HelperInfo = { provider: string; model: string; label: string; configured: boolean };
/** Provider name for the consent notice (GET /api/classify; no model call). null when unreachable. */
export async function helperInfo(): Promise<HelperInfo | null> {
  try {
    const r = await withTimeout(fetch("/api/classify"), PIPELINE_TIMEOUT_MS);
    if (!r.ok) return null;
    return (await r.json()) as HelperInfo;
  } catch {
    return null;
  }
}

/** Ask the pipeline. null when it fails or times out (callers must then fail closed). */
export async function assess(input: AssessInput): Promise<Decision | null> {
  const source = `pipeline·${input.mode}`;
  const helper = helperFields(aiHelper);
  try {
    const r = await withTimeout(
      fetch("/api/classify", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...input, profile: demoProfile, ...helper }),
      }),
      helper.helper ? PIPELINE_TIMEOUT_HELPER_MS : PIPELINE_TIMEOUT_MS,
    );
    if (!r.ok) throw new Error(`classify ${r.status}`);
    const d = (await r.json()) as Decision;
    if (!d || typeof d.risk_level !== "string" || typeof d.advice_text !== "string")
      throw new Error("unexpected reply shape");
    pushLog(source, true, {
      risk: d.risk_level,
      action: d.primary_action,
      situation: d.situation_id,
      consent: d.consent_requested_for,
      profile: demoProfile,
      helper: d.trace?.llm ? `${d.trace.llm.status}:${d.trace.llm.accepted.length}` : "off",
    });
    return d;
  } catch (e) {
    pushLog(source, false, String(e));
    return null;
  }
}

/** First sentence of the pipeline's advice (the chat headline). */
export function firstSentence(text: string): string {
  const m = text.match(/^.*?[.!?](?=\s|$)/s);
  return (m ? m[0] : text).trim();
}

const norm = (s: string) =>
  s
    .toLowerCase()
    .replace(/[\p{P}\p{S}]+/gu, " ")
    .replace(/\s+/g, " ")
    .trim();

/**
 * The steps to list under a headline: step 1 is left out only when it says the same as the headline
 * (ignoring case and punctuation) AND at least 2 other steps remain, so a card never drops below
 * 2 steps. No other step is ever dropped.
 */
/** Two sentences say the same, ignoring case and punctuation. */
export function sameSentence(a: string, b: string): boolean {
  return norm(a) === norm(b);
}

export function stepsAfterHeadline(steps: string[], headline: string): string[] {
  return steps.length >= 3 && norm(steps[0]!) === norm(headline) ? steps.slice(1) : steps;
}

/**
 * Account data among the signal paths a decision used: consent-gated paths and anything under
 * subscription.*, operator_account.* or business.* (data/reference/signal_dictionary.json).
 * The forwarded message (artifact), link check, call warning, call notes and device summary are not.
 */
const CONSENT_GATED = new Set([
  "subscription.recent_events",
  "subscription.network_status",
  "device.recent_app_installs",
  "device.security_findings",
  "operator_account.recent_logins",
  "credential_exposure",
  "business.staff_accounts",
]);
export function isAccountData(path: string): boolean {
  return CONSENT_GATED.has(path) || /^(subscription|operator_account|business)(\.|$)/.test(path);
}
