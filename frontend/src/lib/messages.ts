import { assess, stageOf, type Decision, type Stage } from "@/lib/decision";
import type { Lang } from "@/lib/i18n";

/**
 * The project pipeline's verdict on one message. `decision` is the pipeline's whole answer
 * (risk, action, advice, steps, trace); `stage` is derived from its risk_level only.
 * source "unavailable": the pipeline could not be reached, stage "unchecked" (never "safe").
 * source "history": the user's own old messages, which arrived before the demo and were not checked.
 */
export type Verdict = {
  stage: Stage | "history";
  decision?: Decision | undefined;
  source: "pipeline" | "unavailable" | "history";
};

export type Msg = {
  id: string;
  /** Literal sender, or an i18n msg key when `i18n` is set. */
  sender: string;
  text: string;
  time: string;
  /** Set for messages that arrived during the demo. */
  at?: number;
  /** Checked when it arrived (typed message). */
  verdict?: Verdict;
  /** Where it came from: "typed". */
  origin?: string;
  i18n?: { sender: "doctor" | "library"; text: "doctorText" | "libraryText" };
};

export const OLD_MESSAGES: Msg[] = [
  {
    id: "doctor",
    sender: "",
    text: "",
    time: "yesterday",
    i18n: { sender: "doctor", text: "doctorText" },
  },
  {
    id: "library",
    sender: "",
    text: "",
    time: "monday",
    i18n: { sender: "library", text: "libraryText" },
  },
];

/** Ask the project pipeline (dsa/, via /api/classify) about a message. Fails closed. */
export async function classifySms(sender: string, body: string, lang: string): Promise<Verdict> {
  const d = await assess({ mode: "sms", sender, body, lang });
  if (!d) return { stage: "unchecked", source: "unavailable" };
  return { stage: stageOf(d.risk_level), decision: d, source: "pipeline" };
}

/** Warning stages: the inbox blurs the text and the link is struck through. */
export const isWarning = (s: Verdict["stage"]) => s === "careful" || s === "scam";

const URL_RE = /https?:\/\/\S+/i;

export function splitLink(text: string) {
  const m = text.match(URL_RE);
  if (!m || m.index === undefined) return { before: text, link: "", after: "" };
  return { before: text.slice(0, m.index), link: m[0], after: text.slice(m.index + m[0].length) };
}
