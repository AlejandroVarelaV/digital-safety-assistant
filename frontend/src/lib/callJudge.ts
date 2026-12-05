import { assess, firstSentence, type Decision } from "@/lib/decision";
import { fold } from "@/lib/dangerPhrases";
import { i18n, type Lang } from "@/lib/i18n";
import { CALLER_NUMBER, callStageOf, type Stage } from "@/lib/callScript";

/*
 * The call screen's judge. Every finished caller sentence (scripted line or speech-to-text) is sent,
 * with the whole transcript so far, to dsa.pipeline (POST /api/classify, mode "call"). The pipeline
 * decides; this file only maps its decision to the call screen. No language model is called.
 */

export type CallVerdict = {
  stage: Stage;
  /** First sentence of the pipeline's advice_text (app language), or "Couldn't check this right now". */
  warning: string;
  /** The pipeline's primary_action (absent when the check failed). */
  action?: string | undefined;
  /** Evidence quotes of keyword facts that appear in the transcript: underlined, never decisive. */
  flags: string[];
  /** false: the pipeline call failed or timed out. */
  checked: boolean;
  situation?: string | undefined;
};

/** lure_ask values that mean the caller is asking for a secret or for money: the call is a scam. */
export const SECRET_OR_MONEY_ASK = new Set([
  "one_time_code",
  "account_password",
  "bank_credentials",
  "id_credentials",
  "card_details",
  "remote_access",
  "money_transfer",
  "app_install",
]);

/** high/critical risk, or the caller asks for a secret or money -> "scam"; else the risk mapping. */
export function stageOf(d: Decision): Stage {
  const ask = d.facts?.["lure_ask"]?.value;
  if (typeof ask === "string" && SECRET_OR_MONEY_ASK.has(ask)) return "scam";
  return callStageOf(d.risk_level);
}

/** Pipeline decision (or null = failed / timed out) -> what the call screen shows. */
export function verdictOf(d: Decision | null, transcript: string, lang: Lang): CallVerdict {
  if (!d)
    return { stage: "careful", warning: i18n[lang].call.unchecked, flags: [], checked: false };
  const said = fold(transcript);
  // underline what the caller asks for and who they claim to be first, then the other keyword facts
  const facts = d.facts ?? {};
  const ordered = [facts["lure_ask"], facts["claimed_sender"], ...Object.values(facts)];
  const flags = ordered
    .filter((f) => f && f.source === "keyword" && typeof f.evidence === "string")
    .map((f) => String(f!.evidence).trim())
    .filter((e) => e.length > 1 && said.includes(fold(e)));
  return {
    stage: stageOf(d),
    warning: firstSentence(d.advice_text),
    action: d.primary_action,
    flags: [...new Set(flags)],
    checked: true,
    situation: d.situation_id,
  };
}

/** Ask the pipeline about the call so far. */
export async function judgeCall(transcript: string, lang: Lang): Promise<CallVerdict> {
  const d = await assess({ mode: "call", body: transcript, sender: CALLER_NUMBER, lang });
  return verdictOf(d, transcript, lang);
}

/**
 * At most one request in flight. A transcript submitted while one is running waits; a newer one
 * replaces it (only the latest transcript is worth judging, and it contains the earlier ones).
 */
export function createCallQueue(
  judge: (transcript: string) => Promise<CallVerdict>,
  onVerdict: (v: CallVerdict, transcript: string) => void,
  lang: Lang,
) {
  let busy = false;
  let queued: string | null = null;
  let closed = false;
  const run = async (t: string) => {
    busy = true;
    let v: CallVerdict;
    try {
      v = await judge(t);
    } catch {
      v = verdictOf(null, t, lang); // fail closed: "careful", never a downgrade
    }
    if (!closed) onVerdict(v, t);
    busy = false;
    if (!closed && queued !== null) {
      const next = queued;
      queued = null;
      void run(next);
    }
  };
  return {
    submit(transcript: string) {
      if (closed || !transcript.trim()) return;
      if (busy) queued = transcript;
      else void run(transcript);
    },
    close() {
      closed = true;
      queued = null;
    },
  };
}
