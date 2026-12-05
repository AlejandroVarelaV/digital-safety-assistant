import { i18n, type Lang } from "@/lib/i18n";
import { sameSentence, type Decision, type Stage } from "@/lib/decision";

/** The text message the chat was opened from; sent to the pipeline as the case artifact. */
export type ChatArtifact = { sender: string; body: string };

/**
 * What the user sent: free text, the answer to a consent request ("Yes, check" / "No"), or the answer
 * to a decisive question (Yes / No / Not sure, chip or a clear typed yes / no).
 */
export type UserTurn = {
  role: "user";
  text: string;
  value?: "consent_yes" | "consent_no" | "answer_yes" | "answer_no" | "answer_unsure";
  /** Answer turns: the question_topic answered. */
  topic?: string;
  /** First turn of a new case: a new situation, nothing earlier is sent with it. */
  newCase?: boolean;
  /** The text message this case is about (only on a newCase turn). */
  artifact?: ChatArtifact;
};

/** Safety Assistant's replies. Every "final" is one dsa.pipeline decision, rendered as is. */
export type TurvaReply =
  /** A short fixed line (e.g. after "No" to a consent request: the answer above stays). */
  | { role: "turva"; type: "message"; text: string }
  | {
      role: "turva";
      type: "final";
      stage: Stage;
      /** First sentence of the pipeline's advice_text (or the "couldn't check" line). */
      headline: string;
      /** The pipeline's steps, all of them. */
      steps: string[];
      /** The pipeline's decisive questions (questions_asked), in the user's language. */
      questions: string[];
      /** question_topics, one per question. */
      topics: string[];
      /** Consent-gated signal paths the pipeline asks for (consent_requested_for). */
      consentFor: string[];
      /** The answer used account data the user agreed to share (demo profile). */
      checked: boolean;
      /** Signal paths the user said "Yes, check" to, used for this answer. */
      granted: string[];
      /** null when the pipeline could not be reached. */
      decision: Decision | null;
    };

export type ChatTurn = UserTurn | TurvaReply;

/** Where the chat was opened from: the bank call, the parcel text, or the app icon. Only picks the pre-filled text. */
export type ChatStory = "call" | "sms" | "sim";

/** The scripted texts for one story. */
export function storyText(lang: Lang, story: ChatStory) {
  const c = i18n[lang].chat;
  return story === "sim" ? c : c.stories[story];
}

const fold = (s: string) => s.toLowerCase().replace(/[äå]/g, "a").replace(/ö/g, "o").trim();
const UNSURE =
  /\b(not sure|i'?m not sure|don'?t know|maybe|en tieda|en ole varma|ehka|vet inte|inte saker|kanske)\b/;
const YES =
  /^(yes|yeah|yep|sure|ok(ay)?|i did|kylla|joo|juu|luin|annoin|ja|jo|japp|det gjorde jag)\b/;
const NO = /^(no|nope|i did ?n.?t|ei|en|nej|nä|na|inte)\b/;

/** True when this reply is still waiting for "Yes, check" / "No". */
export function awaitingConsent(r: TurvaReply | undefined): boolean {
  return r?.type === "final" && r.consentFor.length > 0;
}

/**
 * A typed or dictated answer as a chat turn. While Safety Assistant waits on a consent request, a clear
 * "yes" / "no" counts as pressing that button (the user's own words stay in the bubble); consent is
 * only ever given by a clear yes. Anything else is free text, which is added to the description and
 * checked again by the pipeline.
 */
export function answerTurn(text: string, waitingOn: TurvaReply | undefined): UserTurn {
  const t = fold(text);
  if (awaitingConsent(waitingOn)) {
    if (YES.test(t) && !UNSURE.test(t)) return { role: "user", text, value: "consent_yes" };
    if (NO.test(t)) return { role: "user", text, value: "consent_no" };
  }
  return { role: "user", text };
}

const ANSWER: Record<Lang, { yes: RegExp; no: RegExp }> = {
  en: {
    yes: /^(yes|yeah|yep|yup|y|yes i did|yes i have|i did|i have)$/,
    no: /^(no|nope|nah|n|no i did ?n.?t|no i have ?n.?t|i did ?n.?t|i have ?n.?t|i did not|i have not)$/,
  },
  fi: {
    yes: /^(kylla|joo|juu|jep|kylla vain|kylla olen|olen)$/,
    no: /^(ei|en|ei ole|en ole|ei kylla|en todellakaan)$/,
  },
  sv: {
    yes: /^(ja|japp|jo|javisst|ja det har jag|ja det gjorde jag)$/,
    no: /^(nej|nä|na|nej det har jag inte|nej det gjorde jag inte)$/,
  },
};

/**
 * A clear typed yes / no to a decisive question, in the app language (the user types in the language
 * they chose; no language detection). Anything longer or unclear is null: it is added to the
 * description and checked again.
 */
export function answerOf(text: string, lang: Lang): "yes" | "no" | null {
  const t = fold(text)
    .replace(/[.!,?]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (ANSWER[lang].yes.test(t)) return "yes";
  if (ANSWER[lang].no.test(t)) return "no";
  return null;
}

/** What Safety Assistant says out loud for a reply (our own answer text, never the user's). */
export function spokenText(r: TurvaReply, lang: Lang): string {
  if (r.type === "final") {
    // The headline is the first sentence of the advice, usually step 1 too: say it once.
    return [
      r.headline,
      ...r.steps.filter((s) => !sameSentence(s, r.headline)),
      ...r.questions,
    ].join(" ");
  }
  void lang;
  return r.text;
}
