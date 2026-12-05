import { createFileRoute } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { Battery, Signal, Wifi } from "lucide-react";
import {
  AppHome,
  BackHome,
  DemoButton,
  LockScreen,
  PhoneApp,
  type AppId,
  type CallLog,
} from "@/components/HomeScreens";
import { i18n, locales, type Lang } from "@/lib/i18n";
import { ChatScreen, resetMicConsent } from "@/components/ChatScreen";
import { ControlBar } from "@/components/ControlBar";
import { ComposeUnknown, Inbox, MessageDetail, StoppedBanner } from "@/components/MessageScreens";
import { classifySms, OLD_MESSAGES, type Msg } from "@/lib/messages";
import {
  bubbleText,
  CallAfter,
  CallVerdict,
  IncomingCall,
  type Bubble,
  type CallPhase,
} from "@/components/CallScreens";
import { dangerPhrases } from "@/lib/dangerPhrases";
import { storyText, type ChatStory } from "@/lib/chat";
import { useLiveLog } from "@/lib/live";
import { setAiHelper, setDemoProfile, useAiHelper, useDemoProfile } from "@/lib/decision";
import { FALLBACK_MS_PER_WORD, LINE_GAP_MS, maxStage, type Stage } from "@/lib/callScript";
import { createCallQueue, judgeCall, type CallVerdict as Verdict } from "@/lib/callJudge";
import { useLiveStt } from "@/lib/useLiveStt";

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Safety Assistant — Scam protection demo" },
      {
        name: "description",
        content: "A phone demo of Safety Assistant, a scam-protection assistant for older people.",
      },
      { property: "og:title", content: "Safety Assistant — Scam protection demo" },
      {
        property: "og:description",
        content: "A phone demo of Safety Assistant, a scam-protection assistant for older people.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: Demo,
});

type Screen =
  | "lock"
  | "home"
  | "phone"
  | "incomingCall"
  | "callVerdict"
  | "callAfter"
  | "inbox"
  | "messageDetail"
  | "chat";

const INITIAL_CALLS: CallLog[] = [
  { id: "anna", who: "anna", when: "today" },
  { id: "pharmacy", who: "pharmacy", when: "yesterday" },
];

function useNow() {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 10000);
    return () => clearInterval(t);
  }, []);
  return now;
}

function Demo() {
  const [screen, setScreen] = useState<Screen>("lock");
  const [lang, setLang] = useState<Lang>("en");
  const [messages, setMessages] = useState<Msg[]>(OLD_MESSAGES);
  const [calls, setCalls] = useState<CallLog[]>(INITIAL_CALLS);
  /** Scam messages the user chose to keep; shown as normal messages afterwards. */
  const [ignored, setIgnored] = useState<string[]>([]);
  /** Demo only: the scam caller number was blocked and reported (nothing is sent anywhere). */
  const [numberBlocked, setNumberBlocked] = useState(false);
  /** Which story the chat was opened from ("Ask Safety Assistant" after the call or the parcel text);
   *  null = opened from the app icon: default story, nothing pre-filled. */
  const [chatStory, setChatStory] = useState<ChatStory | null>(null);
  /** The message the chat was opened from, quoted in the pre-filled question. */
  const [chatAbout, setChatAbout] = useState<Msg | null>(null);
  const [newId, setNewId] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [chatKey, setChatKey] = useState(0);
  const [banner, setBanner] = useState(false);
  const bannerTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [panel, setPanel] = useState(false);
  // Synthetic demo account: clean by default; the presenter switches to the eSIM persona with P.
  const demoProfile = useDemoProfile();
  const aiHelper = useAiHelper();
  const now = useNow();
  const t = i18n[lang];
  // Every finished caller sentence (+ the call so far) is judged by dsa.pipeline (mode "call").
  // Risk reached "scam": warn the user over the ongoing call. The call is NOT ended; the user decides.
  const warnScam = () => {
    setTimeout(() => {
      if (screenRef.current === "incomingCall") setScreen("callVerdict");
    }, 600);
  };
  const judge = useCallJudge(lang, warnScam);
  // Scripted (default, timed lines) or live (presenter key L: the microphone).
  const scripted = useScriptedCall(lang, judge.submit);
  const live = useLiveCall(lang, judge.submit);
  const [liveMode, setLiveMode] = useState(false);
  const [callMode, setCallMode] = useState<"scripted" | "live">("scripted");
  /** Live mode: the call-screen notice that speech goes to ElevenLabs. null = not asked yet. */
  const [callMicConsent, setCallMicConsent] = useState<boolean | null>(null);
  const [askCallMic, setAskCallMic] = useState(false);
  const [callPhase, setCallPhase] = useState<CallPhase>("ringing");
  const call = {
    bubbles: callMode === "live" ? live.bubbles : scripted.bubbles,
    stage: judge.stage,
    liveFlags: judge.flags,
  };
  // "What happened": the danger phrases in everything the caller said (pipeline patterns + evidence).
  const callPhrases = dangerPhrases(
    call.bubbles.map((b) => bubbleText(b, lang)).join(" "),
    judge.flags,
  );
  const logEntries = useLiveLog();
  const stopAll = useCallback(() => {
    scripted.stop();
    live.stop();
    judge.stop();
    setAskCallMic(false);
  }, [scripted.stop, live.stop, judge.stop]);

  /** A text arrives: the project pipeline checks it first, then it lands in the inbox. */
  const [checkingSms, setCheckingSms] = useState(false);
  const receiveSms = async (sender: string, text: string, msgLang: string, origin: string) => {
    setCheckingSms(true);
    const verdict = await classifySms(sender, text, msgLang);
    setCheckingSms(false);
    const at = Date.now();
    const msg: Msg = { id: `sms-${at}`, sender, text, time: "now", at, verdict, origin };
    setMessages((list) => [msg, ...list]);
    setNewId(msg.id);
    setScreen("inbox");
    if (verdict.stage === "scam") {
      setBanner(true);
      if (bannerTimer.current) clearTimeout(bannerTimer.current);
      bannerTimer.current = setTimeout(() => setBanner(false), 4000);
    }
  };
  /** Demo: a typed text, arriving from "Unknown". */
  const receiveTyped = (text: string) =>
    void receiveSms(t.phone.unknownSender, text, lang, "typed");
  const resetMessages = () => {
    setMessages(OLD_MESSAGES);
    setNewId(null);
    setOpenId(null);
    setBanner(false);
    setCalls(INITIAL_CALLS);
    setIgnored([]);
    setNumberBlocked(false);
  };
  /** Reset: back to the lock screen; chat, cards, consent, answers, call state and persona cleared.
   * The last chosen language is kept. */
  const resetAll = () => {
    stopAll();
    judge.clear();
    scripted.clear();
    live.clear();
    resetMessages();
    setScreen("lock");
    setLiveMode(false);
    setCallMode("scripted");
    setCallPhase("ringing");
    setCallMicConsent(null);
    setChatStory(null);
    setChatAbout(null);
    setChatKey((n) => n + 1);
    resetMicConsent();
    setDemoProfile("default");
    setAiHelper({ on: false, consent: false });
  };
  /** Control bar: the phone rings with the scripted or the live (microphone) call. */
  const ringCall = (useLive: boolean) => {
    setLiveMode(useLive);
    startCall();
  };
  const openChat = (story: ChatStory | null) => {
    setChatStory(story);
    setChatKey((n) => n + 1);
    setScreen("chat");
  };
  const openApp = (app: AppId) => {
    if (app === "phone") setScreen("phone");
    else if (app === "messages") {
      setBanner(false);
      setScreen("inbox");
    } else openChat(null);
  };
  const goHome = () => {
    stopAll();
    setScreen("home");
  };
  const openMsg = messages.find((m) => m.id === openId) ?? null;
  const chatPrefill = !chatStory
    ? ""
    : chatStory === "sms" && chatAbout
      ? storyText(lang, "sms").prefill.replace("{sender}", chatAbout.sender)
      : storyText(lang, chatStory).prefill;
  // Opened from a text message: the SMS itself goes to the pipeline as the case artifact.
  const chatAttachment =
    chatStory === "sms" && chatAbout?.text
      ? { sender: chatAbout.sender, body: chatAbout.text }
      : undefined;

  const logCall = (note: CallLog["note"]) => {
    const at = Date.now();
    setCalls((list) => [{ id: `caller-${at}`, who: "caller", note, when: at }, ...list]);
  };
  /** The phone rings first; nothing is transcribed until the user answers. */
  const startCall = () => {
    stopAll();
    setCallPhase("ringing");
    setScreen("incomingCall");
  };
  const startScripted = () => {
    setCallMode("scripted");
    void scripted.start();
  };
  /** Only ever called after the user allowed the microphone on the call screen. */
  const startLive = async () => {
    setCallMode("live");
    if (await live.start()) return;
    startScripted(); // no microphone / STT: the scripted call instead
  };
  const answerCall = () => {
    setCallPhase("inCall");
    judge.reset();
    if (liveMode && callMicConsent !== false) {
      if (callMicConsent === true) void startLive();
      else setAskCallMic(true); // nothing is sent until the user taps Allow
      return;
    }
    startScripted();
  };
  /** "Do not allow": scripted call only, no audio is sent anywhere. */
  const answerCallMic = (allow: boolean) => {
    setAskCallMic(false);
    setCallMicConsent(allow);
    if (allow) void startLive();
    else startScripted();
  };
  /** User declines while ringing, or hangs up during the call. */
  const declineCall = () => {
    stopAll();
    logCall(callPhase === "ringing" ? "declined" : call.stage === "scam" ? "warned" : undefined);
    setScreen("callAfter");
  };

  const resetAllRef = useRef(resetAll);
  resetAllRef.current = resetAll;
  const startCallRef = useRef(startCall);
  startCallRef.current = startCall;
  const declineRef = useRef(declineCall);
  declineRef.current = declineCall;
  const answerRef = useRef(answerCall);
  answerRef.current = answerCall;
  const stopRef = useRef(stopAll);
  stopRef.current = stopAll;
  const screenRef = useRef(screen);
  screenRef.current = screen;
  const openChatRef = useRef(openChat);
  openChatRef.current = openChat;
  const demoProfileRef = useRef(demoProfile);
  demoProfileRef.current = demoProfile;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return;
      const k = e.key.toLowerCase();
      if (k === "`") setPanel((p) => !p);
      else if (k === "l") setLiveMode((v) => !v);
      else if (k === "p") setDemoProfile(demoProfileRef.current === "esim" ? "default" : "esim");
      else if (k === "0") {
        stopRef.current();
        setScreen("home");
      } else if (k === "1") startCallRef.current();
      else if (k === "4") {
        stopRef.current();
        openChatRef.current(null);
      } else if (k === "a") {
        if (screenRef.current === "incomingCall") answerRef.current();
      } else if (k === "d") {
        if (screenRef.current === "incomingCall") declineRef.current();
      } else if (k === "r") resetAllRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const time = now?.toLocaleTimeString(locales[lang], { hour: "2-digit", minute: "2-digit" }) ?? "";
  const date =
    now?.toLocaleDateString(locales[lang], { weekday: "long", day: "numeric", month: "long" }) ??
    "";

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 bg-stage pb-6 lg:flex-row lg:items-center lg:gap-10 lg:pb-0">
      <div className="phone-frame relative flex flex-col overflow-hidden bg-background text-ink">
        <div
          className="absolute left-1/2 top-2 z-10 h-7 w-32 -translate-x-1/2 rounded-full bg-ink"
          aria-hidden
        />
        <div className="flex h-12 shrink-0 items-center justify-between px-8 text-base font-bold">
          <span>{time}</span>
          <span className="flex items-center gap-1.5" aria-hidden>
            <Signal size={18} />
            <Wifi size={18} />
            <Battery size={22} />
          </span>
        </div>

        <div className="flex flex-1 flex-col overflow-y-auto px-6 pb-8">
          {screen === "lock" ? (
            <LockScreen
              lang={lang}
              setLang={setLang}
              time={time}
              date={date}
              onUnlock={() => setScreen("home")}
            />
          ) : screen === "home" ? (
            <AppHome lang={lang} time={time} onOpen={openApp} />
          ) : screen === "phone" ? (
            <PhoneApp
              lang={lang}
              calls={calls}
              numberBlocked={numberBlocked}
              onHome={goHome}
              onDemoCall={startCall}
            />
          ) : screen === "incomingCall" || screen === "callVerdict" || screen === "callAfter" ? (
            <IncomingCall
              lang={lang}
              phase={callPhase}
              liveMic={callMode === "live" && !askCallMic}
              bubbles={call.bubbles}
              stage={call.stage}
              liveFlags={call.liveFlags}
              warning={judge.verdict?.warning}
              micAsk={askCallMic}
              onMic={answerCallMic}
              onDecline={declineCall}
              onAnswer={answerCall}
            />
          ) : screen === "inbox" ? (
            <div className="flex flex-1 flex-col pt-2">
              <BackHome label={t.home.home} onClick={goHome} />
              <Inbox
                lang={lang}
                compose={<ComposeUnknown lang={lang} busy={checkingSms} onSend={receiveTyped} />}
                messages={messages}
                newId={newId}
                ignored={ignored}
                onOpen={(m) => {
                  setBanner(false);
                  setOpenId(m.id);
                  setScreen("messageDetail");
                }}
              />
            </div>
          ) : screen === "messageDetail" && openMsg ? (
            <MessageDetail
              lang={lang}
              msg={openMsg}
              ignored={ignored.includes(openMsg.id)}
              onIgnore={() => {
                setIgnored((ids) => [...ids, openMsg.id]);
                setScreen("inbox");
              }}
              onBack={() => setScreen("inbox")}
              onAsk={() => {
                setChatAbout(openMsg);
                openChat(openMsg.verdict ? "sms" : null);
              }}
              onDelete={() => {
                setMessages((l) => l.filter((m) => m.id !== openMsg.id));
                setScreen("inbox");
              }}
            />
          ) : null}
        </div>
        {screen === "chat" && (
          <ChatScreen
            key={`${chatKey}-${lang}`}
            lang={lang}
            prefill={chatPrefill}
            attachment={chatAttachment}
            onBack={goHome}
          />
        )}
        {banner && <StoppedBanner lang={lang} />}
        {screen === "callVerdict" && (
          <CallVerdict
            lang={lang}
            reasonText={judge.verdict?.warning ?? ""}
            action={judge.verdict?.action}
            onHangUp={declineCall}
            onContinue={() => setScreen("incomingCall")}
          />
        )}
        {screen === "callAfter" && (
          <CallAfter
            lang={lang}
            phrases={callPhrases}
            blocked={numberBlocked}
            onBlock={() => setNumberBlocked(true)}
            onAsk={() => openChat("call")}
            onHome={goHome}
          />
        )}
      </div>

      <ControlBar
        lang={lang}
        profile={demoProfile}
        onReset={resetAll}
        onCallScripted={() => ringCall(false)}
        onCallLive={() => ringCall(true)}
        onProfile={setDemoProfile}
        helper={aiHelper}
        onHelper={setAiHelper}
        onMessages={() => {
          stopAll();
          openApp("messages");
        }}
        onAssistant={() => {
          stopAll();
          openChat(null);
        }}
      />

      {demoProfile === "esim" && (
        <div
          role="status"
          className="fixed left-1/2 top-3 z-20 -translate-x-1/2 rounded-full bg-ink/70 px-3 py-1 text-xs font-bold text-on-dark backdrop-blur"
        >
          Demo persona: recent eSIM change
        </div>
      )}

      {panel && (
        <div className="fixed bottom-4 left-4 w-80 rounded-xl bg-ink/70 p-4 text-sm leading-6 text-on-dark backdrop-blur">
          <div className="mb-2 flex items-center gap-2 font-bold">
            Presenter · decisions: dsa.pipeline · call: {liveMode ? "live mic" : "scripted"}
            {logEntries[0] && !logEntries[0].ok && (
              <span
                title="Last pipeline / voice call failed"
                className="h-2 w-2 rounded-full bg-ink-secondary"
                aria-label="fallback used"
              />
            )}
          </div>
          <div>
            Screen: {screen} · risk: {call.stage}
            {judge.verdict?.situation ? ` (${judge.verdict.situation})` : ""}
          </div>
          <ul className="mt-2 opacity-80">
            <li>0 home screen · R reset (lock screen)</li>
            <li>1 incoming call · A answer · D decline/hang up</li>
            <li>L call mode: {liveMode ? "live mic (asks first)" : "scripted (default)"}</li>
            <li>4 Safety Assistant chat (dsa.pipeline)</li>
            <li>
              P demo persona: {demoProfile === "esim" ? "recent eSIM change" : "clean (default)"}
            </li>
            <li>` hide panel</li>
          </ul>
          {logEntries.length > 0 && (
            <div className="mt-2 max-h-64 overflow-y-auto border-t border-on-dark/20 pt-2 font-mono text-[11px] leading-4">
              {logEntries.map((e) => (
                <div key={e.id} className="mb-1.5 break-all">
                  <span className={e.ok ? "font-bold" : "font-bold opacity-60"}>
                    {e.ok ? "●" : "○"} {e.source}
                  </span>{" "}
                  <span className="opacity-80">{e.json.slice(0, 400)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </main>
  );
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * dsa.pipeline judges the call (lib/callJudge, at most one request in flight). The stage never goes
 * down during one call; the warning shown is from the decision that reached the current stage.
 */
function useCallJudge(lang: Lang, onScam: () => void) {
  const [stage, setStage] = useState<Stage>("listening");
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [flags, setFlags] = useState<string[]>([]);
  const stageRef = useRef<Stage>("listening");
  const queue = useRef<ReturnType<typeof createCallQueue> | null>(null);
  const langRef = useRef(lang);
  langRef.current = lang;
  const onScamRef = useRef(onScam);
  onScamRef.current = onScam;

  const stop = useCallback(() => {
    queue.current?.close();
    queue.current = null;
  }, []);

  const reset = useCallback(() => {
    stop();
    stageRef.current = "listening";
    setStage("listening");
    setVerdict(null);
    setFlags([]);
    const q = createCallQueue(
      (t) => judgeCall(t, langRef.current),
      (v) => {
        if (queue.current !== q) return;
        if (v.flags.length) setFlags((f) => [...f, ...v.flags.filter((x) => !f.includes(x))]);
        if (maxStage(v.stage, stageRef.current) === v.stage) setVerdict(v);
        const next = maxStage(stageRef.current, v.stage);
        if (next === stageRef.current) return;
        stageRef.current = next;
        setStage(next);
        if (next === "scam") onScamRef.current();
      },
      langRef.current,
    );
    queue.current = q;
  }, [stop]);

  /** A finished sentence: send the whole transcript so far. */
  const submit = useCallback((transcript: string) => queue.current?.submit(transcript), []);

  /** Demo Reset: no call, nothing judged. */
  const clear = useCallback(() => {
    stop();
    stageRef.current = "listening";
    setStage("listening");
    setVerdict(null);
    setFlags([]);
  }, [stop]);

  useEffect(() => stop, [stop]);
  return { stage, verdict, flags, reset, submit, stop, clear };
}

/** The scripted call: timed text lines. Each finished line goes to onLine. */
function useScriptedCall(lang: Lang, onLine: (transcript: string) => void) {
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const token = useRef(0);
  const langRef = useRef(lang);
  langRef.current = lang;
  const onLineRef = useRef(onLine);
  onLineRef.current = onLine;

  const stop = useCallback(() => {
    token.current++;
  }, []);

  const start = useCallback(async () => {
    stop();
    const my = token.current;
    const alive = () => token.current === my;
    setBubbles([]);
    const lines = i18n[langRef.current].call.lines;
    const wordsOf = (l: string) => l.split(" ").length;

    const lineMs = lines.map((l) => wordsOf(l) * FALLBACK_MS_PER_WORD);

    for (let line = 0; line < lines.length; line++) {
      if (!alive()) return;
      if (line > 0) await sleep(LINE_GAP_MS);
      setBubbles((b) => [...b, { line, shown: 0 }]);
      const words = wordsOf(lines[line]!);
      const step = lineMs[line]! / words;
      for (let w = 1; w <= words; w++) {
        await sleep(step);
        if (!alive()) return;
        setBubbles((b) => b.map((x) => (x.line === line ? { ...x, shown: w } : x)));
      }
      // The line is finished: the pipeline judges the call so far.
      onLineRef.current(lines.slice(0, line + 1).join(" "));
    }
  }, [stop]);

  const clear = useCallback(() => {
    stop();
    setBubbles([]);
  }, [stop]);

  useEffect(() => stop, [stop]);
  return { bubbles, start, stop, clear };
}

/**
 * The live call: the microphone (a presenter or judge speaks the caller's lines) to ElevenLabs STT.
 * Partials are only shown; each finished (committed) sentence goes to onSentence with the call so far.
 * Only started after the user allowed it on the call screen.
 */
function useLiveCall(lang: Lang, onSentence: (transcript: string) => void) {
  const stt = useLiveStt();
  const [bubbles, setBubbles] = useState<Bubble[]>([]);
  const said = useRef<string[]>([]);
  const token = useRef(0);
  const onSentenceRef = useRef(onSentence);
  onSentenceRef.current = onSentence;

  const stop = useCallback(() => {
    token.current++;
    stt.stop();
  }, [stt.stop]);

  const start = useCallback(async () => {
    stop();
    const my = token.current;
    setBubbles([]);
    said.current = [];
    const ok = await stt.start(lang, {
      onPartial: (p) => {
        if (token.current !== my) return;
        const line = said.current.length;
        setBubbles((b) => [...b.filter((x) => x.line !== line), { line, shown: 0, text: p }]);
      },
      onCommitted: (sentence) => {
        if (token.current !== my) return;
        const line = said.current.length;
        said.current.push(sentence.trim());
        setBubbles((b) => [
          ...b.filter((x) => x.line !== line),
          { line, shown: 0, text: sentence.trim() },
        ]);
        onSentenceRef.current(said.current.join(" "));
      },
    });
    return ok && token.current === my;
  }, [lang, stop, stt.start]);

  const clear = useCallback(() => {
    stop();
    setBubbles([]);
    said.current = [];
  }, [stop]);

  useEffect(() => stop, [stop]);
  return { bubbles, start, stop, clear };
}
