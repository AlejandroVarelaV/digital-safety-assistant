import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  CircleHelp,
  Headset,
  Info,
  Lock,
  MessageSquareText,
  Mic,
  RotateCcw,
  SendHorizontal,
  ShieldCheck,
  Square,
  Volume2,
} from "lucide-react";
import { i18n, locales, type Lang } from "@/lib/i18n";
import { getTurvaReplyLive, pendingOf } from "@/lib/liveAgents";
import { stepsAfterHeadline } from "@/lib/decision";
import { speak as speakTts, stopSpeaking } from "@/lib/live";
import { useLiveStt } from "@/lib/useLiveStt";
import {
  answerOf,
  answerTurn,
  spokenText,
  type ChatArtifact,
  type ChatTurn,
  type TurvaReply,
  type UserTurn,
} from "@/lib/chat";
import { RiskChip, StageBadge, StepsList, WhyPanel, consentText } from "@/components/DecisionViews";

/**
 * Microphone consent for this session: null = not asked yet. Nothing is recorded and no audio leaves
 * the device (no ElevenLabs token, no browser speech recognition) until the user taps Allow.
 */
let micConsent: boolean | null = null;
/** Demo Reset: the chat asks for the microphone again. */
export function resetMicConsent() {
  micConsent = null;
}

export function ChatScreen({
  lang,
  prefill,
  attachment,
  onBack,
}: {
  lang: Lang;
  prefill: string;
  /** The text message the chat was opened from: sent with the first message as the case artifact. */
  attachment?: ChatArtifact | undefined;
  onBack: () => void;
}) {
  const stt = useLiveStt();
  const t = i18n[lang];
  const c = t.chat;
  const [history, setHistory] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState(prefill);
  /** The text message still to be sent with the next new case (cleared once sent). */
  const [attached, setAttached] = useState<ChatArtifact | undefined>(attachment);
  const [typing, setTyping] = useState(false);
  /** The one-line microphone notice is open (asked before the first mic use). */
  const [askMic, setAskMic] = useState(false);
  /** The mic is writing what the user says into the text box (nothing is sent until they press Send). */
  const [dictating, setDictating] = useState(false);
  /** Off until the user taps "Read aloud" on a reply; from then on every new reply is read out. */
  const [readAloud, setReadAloud] = useState(false);
  const [speakingIdx, setSpeakingIdx] = useState<number | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const browserRec = useRef<SpeechRec | null>(null);
  // Refs so async callbacks always see the latest state.
  const historyRef = useRef(history);
  historyRef.current = history;
  const typingRef = useRef(typing);
  typingRef.current = typing;
  const readAloudRef = useRef(readAloud);
  readAloudRef.current = readAloud;
  /** history length already read out, so each reply is spoken once. */
  const spokenUpTo = useRef(0);

  useEffect(() => {
    setInput(prefill);
  }, [prefill]);
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [history, typing]);
  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
      stt.stop();
      browserRec.current?.stop();
      stopSpeaking();
    },
    [stt.stop],
  );

  /* ---------- speech to text (the mic fills the text box) ---------- */
  const stopDictation = () => {
    stt.stop();
    browserRec.current?.stop();
    browserRec.current = null;
    setDictating(false);
  };

  const toggleMic = () => {
    if (dictating) {
      stopDictation();
      return;
    }
    if (micConsent !== true) {
      setAskMic(true); // nothing starts until the user taps Allow
      return;
    }
    void startDictation();
  };
  const answerMic = (allow: boolean) => {
    setAskMic(false);
    micConsent = allow;
    if (allow) void startDictation();
  };

  /** Only ever called after the user allowed the microphone (micConsent === true). */
  const startDictation = async () => {
    if (micConsent !== true) return;
    stopSpeaking(); // never transcribe Safety Assistant's own voice
    setSpeakingIdx(null);
    const base = input.trim();
    const withBase = (said: string) => [base, said.trim()].filter(Boolean).join(" ");
    setDictating(true);
    // Natural transcription (ElevenLabs) first.
    let said = "";
    const ok = await stt.start(lang, {
      onPartial: (p) => setInput(withBase(`${said} ${p}`)),
      onCommitted: (sentence) => {
        said = `${said} ${sentence}`.trim();
        setInput(withBase(said));
      },
    });
    if (ok) return;
    // Fallback: the browser's own speech recognition, kept open until the user taps the mic again.
    const W = window as unknown as {
      SpeechRecognition?: new () => SpeechRec;
      webkitSpeechRecognition?: new () => SpeechRec;
    };
    const Rec = W.SpeechRecognition ?? W.webkitSpeechRecognition;
    if (!Rec) {
      setDictating(false);
      return;
    }
    const r = new Rec();
    r.lang = locales[lang];
    r.continuous = true;
    r.interimResults = true;
    r.onresult = (e) => {
      let text = "";
      for (let i = 0; i < e.results.length; i++) text += `${e.results[i]?.[0]?.transcript ?? ""} `;
      setInput(withBase(text));
    };
    r.onend = () => {
      if (browserRec.current === r) browserRec.current = null;
      setDictating(false);
    };
    browserRec.current = r;
    r.start();
  };

  /* ---------- read aloud ---------- */
  const speakReply = (i: number) => {
    const r = historyRef.current[i];
    if (!r || r.role !== "turva") return;
    setSpeakingIdx(i);
    void speakTts(spokenText(r, lang), lang).then(() =>
      setSpeakingIdx((cur) => (cur === i ? null : cur)),
    );
  };

  const stopReading = () => {
    setReadAloud(false);
    readAloudRef.current = false;
    stopSpeaking();
    setSpeakingIdx(null);
  };

  /** First tap reads this reply and turns reading on for the rest of the conversation. */
  const onReadClick = (i: number) => {
    if (speakingIdx === i) {
      stopReading();
      return;
    }
    if (!readAloudRef.current) {
      setReadAloud(true);
      readAloudRef.current = true;
      spokenUpTo.current = historyRef.current.length;
    }
    speakReply(i);
  };

  // Read each new reply once reading aloud is on.
  useEffect(() => {
    if (!readAloudRef.current) return;
    const last = history[history.length - 1];
    if (!last || last.role !== "turva" || spokenUpTo.current >= history.length) return;
    spokenUpTo.current = history.length;
    speakReply(history.length - 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [history]);

  /* ---------- sending ---------- */
  const send = (turn0: UserTurn) => {
    if (dictating) stopDictation();
    if (typingRef.current || !turn0.text.trim()) return;
    let turn = turn0;
    if (turn.newCase && attached) {
      turn = { ...turn, artifact: attached };
      setAttached(undefined);
    }
    const next = [...historyRef.current, turn];
    historyRef.current = next;
    typingRef.current = true;
    setHistory(next);
    setTyping(true);
    // dsa.pipeline decides; if it cannot be reached the reply is the "couldn't check" card, never "safe".
    getTurvaReplyLive(next, lang).then((reply) => {
      setHistory((h) => [...h, reply]);
      setTyping(false);
    });
  };

  /**
   * Typed or dictated text. While a decisive question is pending, a clear yes / no (app language)
   * counts as the chip; while only consent is pending, a clear yes / no counts as the consent buttons.
   * Anything else is joined to the case while something is pending; otherwise it starts a new case.
   */
  const submit = () => {
    const text = input.trim();
    if (!text || typingRef.current) return;
    const p = pendingOf(historyRef.current);
    if (p.question) {
      const a = answerOf(text, lang);
      send(
        a
          ? {
              role: "user",
              text,
              value: a === "yes" ? "answer_yes" : "answer_no",
              topic: p.question.topic,
            }
          : { role: "user", text },
      );
    } else if (p.consent) send(answerTurn(text, p.final));
    else send({ role: "user", text, newCase: true });
    setInput("");
  };

  /** Start over: history, consent, answers and the pending question are all cleared. */
  const newConversation = () => {
    if (timer.current) clearTimeout(timer.current);
    if (dictating) stopDictation();
    stopSpeaking();
    setSpeakingIdx(null);
    historyRef.current = [];
    typingRef.current = false;
    spokenUpTo.current = 0;
    setHistory([]);
    setTyping(false);
    setAttached(undefined);
    setInput("");
  };

  const pend = typing ? { consent: false } : pendingOf(history);
  // Each turn's case number; a final card that a later final in the same case replaced is collapsed.
  const caseOf: number[] = [];
  history.forEach((h, i) => {
    const prev = i ? caseOf[i - 1]! : 0;
    caseOf.push(h.role === "user" && h.newCase && i > 0 ? prev + 1 : prev);
  });
  const superseded = (i: number) =>
    history.some(
      (h, j) => j > i && caseOf[j] === caseOf[i] && h.role === "turva" && h.type === "final",
    );
  const readButton = (i: number, onDark = false) => (
    <ReadButton
      label={c.readAloud}
      stopLabel={c.stopReading}
      speaking={speakingIdx === i}
      onDark={onDark}
      onClick={() => onReadClick(i)}
    />
  );

  return (
    <div className="absolute inset-x-0 bottom-0 top-12 z-10 flex flex-col bg-background">
      <div className="flex shrink-0 items-center gap-3 bg-brand px-4 py-4 text-on-dark">
        <button
          onClick={onBack}
          aria-label={c.backHome}
          className="flex h-12 w-12 items-center justify-center rounded-full"
        >
          <ArrowLeft size={30} />
        </button>
        <h1 className="min-w-0 flex-1 text-[26px]">{c.title}</h1>
        <button
          onClick={newConversation}
          data-testid="new-conversation"
          className="flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-full border-2 border-on-dark px-3 text-base font-bold"
        >
          <RotateCcw size={18} aria-hidden /> {c.newConversation}
        </button>
      </div>
      {readAloud && (
        <div className="flex shrink-0 justify-center bg-brand-tint px-4 py-2">
          <button
            onClick={stopReading}
            className="flex min-h-[44px] items-center gap-2 rounded-full border-2 border-brand bg-background px-5 text-base font-bold text-brand"
          >
            <Square size={14} aria-hidden /> {c.stopReading}
          </button>
        </div>
      )}

      <div className="flex flex-1 flex-col gap-4 overflow-y-auto px-4 py-5" aria-live="polite">
        {history.map((h, i) =>
          h.role === "user" ? (
            <div
              key={i}
              data-testid="user-turn"
              className="flex max-w-[85%] flex-col gap-2 self-end rounded-2xl rounded-br-sm bg-brand-tint px-4 py-3 text-[20px] text-ink"
            >
              {h.artifact && <AttachedSms artifact={h.artifact} label={c.attached} />}
              {h.text}
            </div>
          ) : h.type === "final" && superseded(i) ? (
            <p
              key={i}
              data-testid="earlier-answer"
              className="self-start rounded-xl border border-border px-4 py-2 text-base text-ink-secondary"
            >
              {c.earlierAnswer} {h.headline}
            </p>
          ) : h.type === "message" ? (
            <div key={i} className="flex max-w-[92%] items-end gap-2 self-start">
              <div className="rounded-2xl rounded-bl-sm bg-brand px-4 py-3 text-on-dark">
                {h.text}
              </div>
              {readButton(i)}
            </div>
          ) : (
            <FinalCard
              key={i}
              lang={lang}
              reply={h}
              speaking={speakingIdx === i}
              onRead={() => onReadClick(i)}
              consentOpen={pend.consent && pend.final === h}
              pendingTopic={pend.final === h ? pend.question?.topic : undefined}
              onAnswer={(topic, a) =>
                send({
                  role: "user",
                  text: a === "yes" ? c.yes : a === "no" ? c.no : c.unsure,
                  value: a === "yes" ? "answer_yes" : a === "no" ? "answer_no" : "answer_unsure",
                  topic,
                })
              }
              onConsent={(yes) =>
                send({
                  role: "user",
                  text: yes ? c.consentYes : c.consentNo,
                  value: yes ? "consent_yes" : "consent_no",
                })
              }
            />
          ),
        )}
        {typing && (
          <div
            className="flex items-center gap-1.5 self-start rounded-2xl rounded-bl-sm bg-brand px-5 py-4"
            role="status"
            aria-label={c.typing}
          >
            {[0, 1, 2].map((d) => (
              <span
                key={d}
                className="dot-pulse h-2.5 w-2.5 rounded-full bg-on-dark"
                style={{ animationDelay: `${d * 0.2}s` }}
              />
            ))}
          </div>
        )}
        <div ref={endRef} />
      </div>

      {askMic && (
        <div
          role="dialog"
          aria-label={t.pipe.micAsk}
          data-testid="mic-consent"
          className="flex shrink-0 flex-col gap-2 border-t-2 border-brand bg-brand-tint px-4 py-3"
        >
          <p className="flex items-start gap-2 text-base font-bold text-brand-deep">
            <Mic size={20} className="mt-0.5 shrink-0" aria-hidden /> {t.pipe.micAsk}
          </p>
          <div className="flex gap-3">
            <button
              onClick={() => answerMic(true)}
              className="min-h-[48px] flex-1 rounded-full bg-brand px-4 font-bold text-on-dark"
            >
              {t.pipe.micAllow}
            </button>
            <button
              onClick={() => answerMic(false)}
              className="min-h-[48px] flex-1 rounded-full border-2 border-brand px-4 font-bold text-brand"
            >
              {t.pipe.micDeny}
            </button>
          </div>
        </div>
      )}
      {dictating && (
        <div
          role="status"
          className="flex shrink-0 items-center justify-center gap-2 bg-brand-tint py-2 text-base font-bold text-brand-deep"
        >
          <Mic size={20} className="animate-pulse" aria-hidden /> {c.listeningNow}
        </div>
      )}
      {pend.question && (
        <p
          data-testid="answering"
          className="shrink-0 border-t border-brand-border bg-bubble px-4 py-2 text-base leading-snug"
        >
          <span className="font-bold">{c.answering}</span> {pend.question.text}
        </p>
      )}
      {attached && (
        <div className="shrink-0 border-t border-brand-border px-4 py-2">
          <AttachedSms artifact={attached} label={c.attached} />
        </div>
      )}
      <form
        className="flex shrink-0 items-center gap-2 border-t border-brand-border px-3 py-2"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={c.placeholder}
          aria-label={c.placeholder}
          enterKeyHint="send"
          className="h-12 min-w-0 flex-1 rounded-full border-2 border-brand-border bg-background px-5 text-[18px] outline-none placeholder:text-ink-secondary/70 focus:border-brand"
        />
        <button
          type="button"
          onClick={toggleMic}
          title={dictating ? c.micStop : c.mic}
          aria-label={dictating ? c.micStop : c.mic}
          aria-pressed={dictating}
          className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-full ${dictating ? "animate-pulse bg-brand text-on-dark" : "bg-brand-tint text-brand"}`}
        >
          {dictating ? <Square size={20} aria-hidden /> : <Mic size={24} aria-hidden />}
        </button>
        <button
          type="submit"
          aria-label={c.send}
          title={c.send}
          disabled={typing || !input.trim()}
          className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-brand text-on-dark disabled:opacity-40"
        >
          <SendHorizontal size={22} aria-hidden />
        </button>
      </form>
    </div>
  );
}

/** The text message a case is about, quoted (it is sent as the case artifact, not as the user's words). */
function AttachedSms({ artifact, label }: { artifact: ChatArtifact; label: string }) {
  return (
    <div
      data-testid="attached-sms"
      className="rounded-xl border border-brand-border bg-background px-3 py-2 text-base leading-snug"
    >
      <p className="flex items-center gap-1.5 font-bold">
        <MessageSquareText size={18} aria-hidden /> {label} · {artifact.sender}
      </p>
      <p className="break-words text-ink-secondary">{artifact.body}</p>
    </div>
  );
}

/** Small speaker button next to a reply. Tapping it while that reply is being read stops reading. */
function ReadButton({
  label,
  stopLabel,
  speaking,
  onDark,
  onClick,
}: {
  label: string;
  stopLabel: string;
  speaking: boolean;
  onDark: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      title={speaking ? stopLabel : label}
      aria-label={speaking ? stopLabel : label}
      aria-pressed={speaking}
      className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full border-2 ${
        speaking
          ? "animate-pulse border-brand bg-brand text-on-dark"
          : onDark
            ? "border-on-dark text-on-dark"
            : "border-brand text-brand"
      }`}
    >
      {speaking ? <Square size={16} aria-hidden /> : <Volume2 size={20} aria-hidden />}
    </button>
  );
}

function FinalCard({
  lang,
  reply,
  speaking,
  onRead,
  consentOpen,
  pendingTopic,
  onAnswer,
  onConsent,
}: {
  lang: Lang;
  reply: Extract<TurvaReply, { type: "final" }>;
  speaking: boolean;
  onRead: () => void;
  /** The pipeline asked for consent and the user has not answered yet. */
  consentOpen: boolean;
  /** The decisive question waiting on Yes / No / Not sure (only on the live card). */
  pendingTopic: string | undefined;
  onAnswer: (topic: string, answer: "yes" | "no" | "unsure") => void;
  onConsent: (yes: boolean) => void;
}) {
  const t = i18n[lang];
  const p = t.pipe;
  const d = reply.decision;
  const steps = stepsAfterHeadline(reply.steps, reply.headline);
  const [handoff, setHandoff] = useState(false);
  const handoffRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (handoff) handoffRef.current?.scrollIntoView({ block: "end", behavior: "smooth" });
  }, [handoff]);
  // A person is offered only when the pipeline says so (handoff or a "contact operator" action).
  const offerSupport =
    !!d &&
    (d.escalation_required ||
      d.primary_action === "contact_operator_support" ||
      d.primary_action === "escalate_to_human");
  return (
    <div
      className="flex flex-col gap-4 rounded-2xl border-2 border-border bg-background p-5 shadow-sm"
      data-testid="final-card"
      data-stage={reply.stage}
    >
      {/* A scope reply (d.outcome) is not a risk assessment: no stage badge, no risk chip. */}
      {!d?.outcome && (
        <div className="flex flex-wrap items-center gap-2">
          <StageBadge stage={reply.stage} lang={lang} />
          {d && <RiskChip risk={d.risk_level} lang={lang} />}
        </div>
      )}
      <h2 className="text-[24px] leading-snug">{reply.headline}</h2>
      {reply.checked && (
        <div
          data-testid="checked"
          className="flex gap-3 rounded-xl bg-safe px-4 py-3 text-[18px] leading-snug text-safe-foreground"
        >
          <ShieldCheck size={24} className="mt-0.5 shrink-0" aria-hidden />
          <div className="flex flex-col gap-1">
            <p className="font-bold">{p.checkedAccount}</p>
            {checkedLines(reply, lang).map((l, i) => (
              <p key={i}>{l}</p>
            ))}
          </div>
        </div>
      )}
      {steps.length > 0 && <StepsList steps={steps} />}

      {reply.questions.length > 0 && (
        <div className="flex flex-col gap-2 rounded-xl bg-bubble px-4 py-3">
          <p className="flex items-start gap-2 font-bold">
            <CircleHelp size={22} className="mt-0.5 shrink-0" aria-hidden /> {p.questionIntro}
          </p>
          {reply.questions.map((q, i) => (
            <div key={i} className="flex flex-col gap-2">
              <p className="text-[20px] font-bold leading-snug text-brand">{q}</p>
              {pendingTopic && reply.topics[i] === pendingTopic && (
                <div className="flex flex-wrap gap-2" data-testid="answer-chips">
                  {(["yes", "no", "unsure"] as const).map((a) => (
                    <button
                      key={a}
                      onClick={() => onAnswer(pendingTopic, a)}
                      data-answer={a}
                      className={`min-h-[48px] rounded-full px-5 font-bold ${a === "yes" ? "bg-brand text-on-dark" : "border-2 border-brand text-brand"}`}
                    >
                      {a === "yes" ? t.chat.yes : a === "no" ? t.chat.no : t.chat.unsure}
                    </button>
                  ))}
                </div>
              )}
            </div>
          ))}
          <p className="text-base leading-snug text-ink-secondary">{p.questionNote}</p>
        </div>
      )}

      {reply.consentFor.length > 0 && (
        <div
          className="flex flex-col gap-3 rounded-xl border-2 border-brand p-4"
          data-testid="consent"
        >
          <p className="flex items-start gap-3 font-bold">
            <Lock size={24} className="mt-0.5 shrink-0 text-brand" aria-hidden />
            {consentText(reply.consentFor, lang)}
          </p>
          <p className="text-base text-ink-secondary">
            {p.consentWhy} <code className="text-sm">{reply.consentFor.join(", ")}</code>
          </p>
          {consentOpen && (
            <div className="flex flex-col gap-3">
              <button onClick={() => onConsent(true)} className="btn-app bg-brand text-on-dark">
                {t.chat.consentYes}
              </button>
              <button
                onClick={() => onConsent(false)}
                className="btn-app border-2 border-brand text-brand"
              >
                {t.chat.consentNo}
              </button>
            </div>
          )}
        </div>
      )}

      {d && <WhyPanel decision={d} lang={lang} checked={reply.granted} />}

      <div className="flex flex-col gap-2">
        <button
          onClick={onRead}
          aria-pressed={speaking}
          className={`btn-app border-2 border-brand ${speaking ? "bg-brand text-on-dark" : "text-brand"}`}
        >
          {speaking ? <Square size={22} aria-hidden /> : <Volume2 size={26} aria-hidden />}
          {speaking ? t.chat.stopReading : t.chat.readAloud}
        </button>
        <p className="text-center text-sm text-ink-secondary">{p.ttsNote}</p>
        {offerSupport && (
          <button
            onClick={() => setHandoff(true)}
            aria-expanded={handoff}
            className="btn-app mt-2 bg-brand text-on-dark"
          >
            <Headset size={26} aria-hidden /> {t.chat.support}
          </button>
        )}
      </div>
      {handoff && (
        <div
          ref={handoffRef}
          role="status"
          className="flex gap-3 rounded-xl border-2 border-careful-icon bg-careful px-4 py-3 text-careful-foreground"
        >
          <Info size={26} className="mt-0.5 shrink-0" aria-hidden />
          <div>
            <p className="font-bold">{t.chat.handoffTitle}</p>
            <p className="text-[18px] leading-snug">{t.chat.handoffBody}</p>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * What the consent re-run checked (trace.consent_granted ∩ what the user allowed): each fact a granted
 * signal set, with its evidence; when no granted signal found anything, "Checked: ...: nothing found".
 */
export function checkedLines(reply: Extract<TurvaReply, { type: "final" }>, lang: Lang): string[] {
  const p = i18n[lang].pipe;
  const d = reply.decision;
  if (!d) return [];
  const found = Object.entries(d.facts ?? {}).filter(
    ([, f]) =>
      f.signal_path &&
      reply.granted.includes(f.signal_path) &&
      f.value !== false &&
      f.value !== null &&
      f.value !== "none" &&
      f.value !== "unknown",
  );
  if (found.length)
    return found.map(
      ([n, f]) => `${p.checkedPrefix} ${n} = ${JSON.stringify(f.value)} (“${f.evidence}”)`,
    );
  const nothing = p.checkedNothing as Record<string, string>;
  return [...new Set(reply.granted.map((g) => nothing[g] ?? nothing["other"]!))];
}

type SpeechRec = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onend: () => void;
};
