import {
  Bot,
  Mic,
  MessageSquare,
  MessageSquareText,
  PhoneIncoming,
  RotateCcw,
  UserRound,
} from "lucide-react";
import { useState, type ReactNode } from "react";
import { i18n, type Lang } from "@/lib/i18n";
import { helperInfo, type AiHelper, type DemoProfile, type HelperInfo } from "@/lib/decision";
import { LANG_NAMES } from "@/components/HomeScreens";

/**
 * Demo controls outside the phone frame: the same actions as the presenter keys, so judges can run
 * every demo without knowing them. Desktop: to the right of the phone; narrow screens: below it.
 *
 * "AI helper: Off / On" (default Off). The first switch to On shows a consent notice naming the provider
 * (GET /api/classify, no model call); only "Allow" turns it on. "Do not allow" keeps it off.
 */
export function ControlBar({
  lang,
  profile,
  onReset,
  onCallScripted,
  onCallLive,
  onProfile,
  onMessages,
  onAssistant,
  helper = { on: false, consent: false },
  onHelper = () => {},
  loadHelperInfo = helperInfo,
}: {
  lang: Lang;
  profile: DemoProfile;
  onReset: () => void;
  onCallScripted: () => void;
  onCallLive: () => void;
  onProfile: (p: DemoProfile) => void;
  onMessages: () => void;
  onAssistant: () => void;
  helper?: AiHelper;
  onHelper?: (h: AiHelper) => void;
  /** Injectable for tests. */
  loadHelperInfo?: () => Promise<HelperInfo | null>;
}) {
  const d = i18n[lang].demo;
  // null: no notice; "ask": consent notice; "unavailable": the server has no helper configured
  const [notice, setNotice] = useState<null | "ask" | "unavailable">(null);
  const [provider, setProvider] = useState("");
  const turnOn = async () => {
    if (helper.consent) return onHelper({ on: true, consent: true });
    const info = await loadHelperInfo();
    if (!info || !info.configured) return setNotice("unavailable");
    setProvider(info.label);
    setNotice("ask");
  };
  return (
    <aside
      aria-label={d.bar}
      data-testid="control-bar"
      className="flex w-full max-w-[390px] flex-col gap-3 rounded-2xl bg-ink p-4 text-on-dark shadow-lg lg:w-[300px]"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-lg font-bold">{d.bar}</h2>
        <span className="text-sm" data-testid="current-lang">
          {d.language}:{" "}
          <span className="font-bold">{LANG_NAMES.find((l) => l.id === lang)?.name}</span>
        </span>
      </div>

      <BarButton
        icon={<RotateCcw size={18} />}
        title={d.resetTip}
        onClick={onReset}
        testId="bar-reset"
      >
        {d.reset}
      </BarButton>
      <BarButton
        icon={<PhoneIncoming size={18} />}
        title={d.callScriptedTip}
        onClick={onCallScripted}
        testId="bar-call-scripted"
      >
        {d.callScripted}
      </BarButton>
      <BarButton
        icon={<Mic size={18} />}
        title={d.callLiveTip}
        onClick={onCallLive}
        testId="bar-call-live"
      >
        {d.callLive}
      </BarButton>

      <div role="group" aria-label={d.persona} className="flex flex-col gap-1.5">
        <span className="flex items-center gap-1.5 text-sm font-bold">
          <UserRound size={16} aria-hidden /> {d.persona}
        </span>
        <div className="grid grid-cols-2 gap-2">
          {(
            [
              ["default", d.personaClean, d.personaCleanTip],
              ["esim", d.personaEsim, d.personaEsimTip],
            ] as const
          ).map(([id, label, t]) => (
            <button
              key={id}
              onClick={() => onProfile(id)}
              title={t}
              aria-pressed={profile === id}
              data-testid={`bar-persona-${id}`}
              className={`min-h-[44px] rounded-xl border-2 px-2 text-sm font-bold leading-tight disabled:opacity-40 ${
                profile === id ? "border-on-dark bg-on-dark text-ink" : "border-on-dark/40"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <BarButton
        icon={<MessageSquare size={18} />}
        title={d.openMessagesTip}
        onClick={onMessages}
        testId="bar-messages"
      >
        {d.openMessages}
      </BarButton>
      <BarButton
        icon={<MessageSquareText size={18} />}
        title={d.openAssistantTip}
        onClick={onAssistant}
        testId="bar-assistant"
      >
        {d.openAssistant}
      </BarButton>

      <div role="group" aria-label={d.aiHelper} className="flex flex-col gap-1.5">
        <span className="flex items-center gap-1.5 text-sm font-bold" title={d.aiHelperTip}>
          <Bot size={16} aria-hidden /> {d.aiHelper}
        </span>
        <div className="grid grid-cols-2 gap-2">
          {(
            [
              [false, d.aiOff],
              [true, d.aiOn],
            ] as const
          ).map(([on, label]) => (
            <button
              key={String(on)}
              onClick={() =>
                on ? void turnOn() : (setNotice(null), onHelper({ ...helper, on: false }))
              }
              title={d.aiHelperTip}
              aria-pressed={helper.on === on}
              data-testid={`bar-ai-${on ? "on" : "off"}`}
              className={`min-h-[44px] rounded-xl border-2 px-2 text-sm font-bold leading-tight ${
                helper.on === on ? "border-on-dark bg-on-dark text-ink" : "border-on-dark/40"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {notice === "ask" && (
          <div
            role="dialog"
            aria-label={d.aiHelper}
            data-testid="ai-consent"
            className="flex flex-col gap-2 rounded-xl border-2 border-on-dark p-3 text-sm leading-snug"
          >
            <p>{d.aiConsent.replace("{provider}", provider)}</p>
            <div className="grid grid-cols-2 gap-2">
              <button
                data-testid="ai-allow"
                className="min-h-[44px] rounded-xl bg-on-dark px-2 font-bold text-ink"
                onClick={() => {
                  setNotice(null);
                  onHelper({ on: true, consent: true });
                }}
              >
                {d.aiAllow}
              </button>
              <button
                data-testid="ai-deny"
                className="min-h-[44px] rounded-xl border-2 border-on-dark/40 px-2 font-bold"
                onClick={() => {
                  setNotice(null);
                  onHelper({ on: false, consent: false });
                }}
              >
                {d.aiDeny}
              </button>
            </div>
          </div>
        )}
        {notice === "unavailable" && (
          <p className="text-xs leading-snug opacity-80" data-testid="ai-unavailable">
            {d.aiUnavailable}
          </p>
        )}
      </div>

      <p className="text-xs leading-snug opacity-70">{d.keys}</p>
    </aside>
  );
}

function BarButton({
  icon,
  title,
  onClick,
  disabled,
  testId,
  children,
}: {
  icon: ReactNode;
  title: string;
  onClick: () => void;
  disabled?: boolean;
  testId: string;
  children: ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title={title}
      data-testid={testId}
      className="flex min-h-[44px] items-center gap-2 rounded-xl border-2 border-on-dark/40 px-3 text-left text-base font-bold leading-tight hover:border-on-dark disabled:opacity-40"
    >
      <span aria-hidden className="shrink-0">
        {icon}
      </span>
      {children}
    </button>
  );
}
