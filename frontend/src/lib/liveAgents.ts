import { assess, firstSentence, stageOf } from "@/lib/decision";
import { i18n, type Lang } from "@/lib/i18n";
import type { ChatArtifact, ChatTurn, TurvaReply, UserTurn } from "@/lib/chat";

/*
 * Safety Assistant chat on the project pipeline. dsa.pipeline (POST /api/classify, mode "chat") decides
 * the risk, action, steps, decisive questions and which account signals to ask consent for. This file
 * only turns that decision into a chat card. No language model is called.
 *
 * One conversation = one situation (a "case"). A case starts at a user turn marked newCase. Earlier
 * text is joined only while the case's last answer still waits on a decisive question or a consent
 * request; a message sent when nothing is pending starts a new case (ChatScreen decides, see pendingOf).
 */

export type FinalReply = Extract<TurvaReply, { type: "final" }>;
const isFinal = (h: ChatTurn): h is FinalReply => h.role === "turva" && h.type === "final";
const isUser = (h: ChatTurn): h is UserTurn => h.role === "user";

/** Index of the turn that started the current case (0 when no turn is marked). */
export function caseStart(history: ChatTurn[]): number {
  for (let i = history.length - 1; i >= 0; i--) {
    const h = history[i]!;
    if (isUser(h) && h.newCase) return i;
  }
  return 0;
}

/** The turns of the current case. */
export function caseTurns(history: ChatTurn[]): ChatTurn[] {
  return history.slice(caseStart(history));
}

/** Everything the user described in their own words in this case (button / answer presses are not text). */
export function userDescription(history: ChatTurn[]): string {
  return caseTurns(history)
    .filter((h): h is UserTurn => isUser(h) && !h.value)
    .map((h) => h.text.trim())
    .filter(Boolean)
    .join(" ");
}

/** Signal paths the user said "Yes, check" to, so far in this case. */
export function grantedPaths(history: ChatTurn[]): string[] {
  const turns = caseTurns(history);
  const granted = new Set<string>();
  turns.forEach((h, i) => {
    if (!isUser(h) || h.value !== "consent_yes") return;
    const asked = [...turns.slice(0, i)].reverse().find(isFinal);
    asked?.consentFor.forEach((p) => granted.add(p));
  });
  return [...granted].sort();
}

/** The user's answers to decisive questions in this case: {question_topic: "yes" | "no"}. */
export function answersOf(history: ChatTurn[]): Record<string, "yes" | "no"> {
  const out: Record<string, "yes" | "no"> = {};
  for (const h of caseTurns(history))
    if (isUser(h) && h.topic && (h.value === "answer_yes" || h.value === "answer_no"))
      out[h.topic] = h.value === "answer_yes" ? "yes" : "no";
  return out;
}

/** Topics the user answered (yes, no or not sure) in this case: never asked again. */
export function resolvedTopics(history: ChatTurn[]): Set<string> {
  return new Set(
    caseTurns(history)
      .filter((h): h is UserTurn => isUser(h) && !!h.topic)
      .map((h) => h.topic!),
  );
}

/** The text message this case is about (set on the case's first turn). */
export function caseArtifact(history: ChatTurn[]): ChatArtifact | undefined {
  const first = history[caseStart(history)];
  return first && isUser(first) ? first.artifact : undefined;
}

export type Pending = {
  /** The case's latest answer card. */
  final?: FinalReply | undefined;
  /** The decisive question still waiting on Yes / No / Not sure. */
  question?: { topic: string; text: string } | undefined;
  /** The consent request is still waiting on "Yes, check" / "No". */
  consent: boolean;
};

/** What the current case is still waiting for. Nothing pending: the next message starts a new case. */
export function pendingOf(history: ChatTurn[]): Pending {
  const turns = caseTurns(history);
  let fi = -1;
  for (let i = turns.length - 1; i >= 0; i--)
    if (isFinal(turns[i]!)) {
      fi = i;
      break;
    }
  if (fi < 0) return { consent: false };
  const final = turns[fi] as FinalReply;
  const done = resolvedTopics(history);
  const qi = final.topics.findIndex((t) => !done.has(t));
  const after = turns.slice(fi + 1);
  const consentAnswered = after.some(
    (h) => isUser(h) && (h.value === "consent_yes" || h.value === "consent_no"),
  );
  return {
    final,
    question: qi >= 0 ? { topic: final.topics[qi]!, text: final.questions[qi]! } : undefined,
    consent: final.consentFor.length > 0 && !consentAnswered,
  };
}

/** Safety Assistant's reply to the conversation so far. */
export async function getTurvaReplyLive(history: ChatTurn[], lang: Lang): Promise<TurvaReply> {
  const last = history[history.length - 1];
  if (last?.role === "user" && last.value === "consent_no")
    return { role: "turva", type: "message", text: i18n[lang].pipe.consentDeclined };
  // "Not sure" sends nothing: the answer above (the riskier branch) stays.
  if (last?.role === "user" && last.value === "answer_unsure")
    return { role: "turva", type: "message", text: i18n[lang].chat.unsureNote };

  const granted = grantedPaths(history);
  const answers = answersOf(history);
  const artifact = caseArtifact(history);
  const d = await assess({
    mode: "chat",
    body: userDescription(history),
    lang,
    granted,
    ...(Object.keys(answers).length ? { answers } : {}),
    ...(artifact ? { artifact } : {}),
  });
  if (!d)
    return {
      role: "turva",
      type: "final",
      stage: "unchecked",
      headline: i18n[lang].pipe.banner.unchecked,
      steps: [],
      questions: [],
      topics: [],
      consentFor: [],
      checked: false,
      granted: [],
      decision: null,
    };
  // Scope gate: the whole vetted message is the reply; no risk, steps, questions or consent.
  if (d.outcome)
    return {
      role: "turva",
      type: "final",
      stage: "neutral",
      headline: d.message ?? d.advice_text,
      steps: [],
      questions: [],
      topics: [],
      consentFor: [],
      checked: false,
      granted: [],
      decision: d,
    };
  // A question the user already answered "not sure" to is not asked again.
  const done = resolvedTopics(history);
  const keep = d.question_topics.map((t) => !done.has(t));
  return {
    role: "turva",
    type: "final",
    stage: stageOf(d.risk_level),
    headline: firstSentence(d.advice_text),
    steps: d.steps,
    questions: d.questions_asked.filter((_, i) => keep[i]),
    topics: d.question_topics.filter((_, i) => keep[i]),
    consentFor: d.consent_requested_for,
    checked: d.trace.consent_granted.some((p) => granted.includes(p)),
    granted: d.trace.consent_granted.filter((p) => granted.includes(p)),
    decision: d,
  };
}
