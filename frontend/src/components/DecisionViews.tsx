import {
  ChevronDown,
  CircleHelp,
  Info,
  OctagonAlert,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { i18n, type Lang } from "@/lib/i18n";
import { isAccountData, type Decision, type Stage } from "@/lib/decision";

/** Look and icon per stage. "neutral" and "unchecked" are deliberately not green. */
export const stageStyle: Record<Stage, { Icon: typeof ShieldCheck; cls: string }> = {
  safe: { Icon: ShieldCheck, cls: "bg-safe text-safe-foreground" },
  neutral: { Icon: Info, cls: "bg-bubble text-ink" },
  careful: { Icon: TriangleAlert, cls: "bg-careful text-careful-foreground" },
  scam: { Icon: OctagonAlert, cls: "bg-scam text-on-dark" },
  unchecked: { Icon: CircleHelp, cls: "bg-bubble text-ink" },
};

export function StageBanner({ stage, lang }: { stage: Stage; lang: Lang }) {
  const { Icon, cls } = stageStyle[stage];
  return (
    <div
      role={stage === "scam" || stage === "careful" ? "alert" : "status"}
      data-stage={stage}
      className={`flex items-center gap-3 rounded-2xl px-5 py-4 text-[20px] font-bold leading-snug ${cls}`}
    >
      <Icon size={30} className="shrink-0" aria-hidden /> {i18n[lang].pipe.banner[stage]}
    </div>
  );
}

export function StageBadge({ stage, lang }: { stage: Stage; lang: Lang }) {
  const { Icon, cls } = stageStyle[stage];
  return (
    <span
      data-stage={stage}
      className={`inline-flex w-fit items-center gap-2 rounded-full px-4 py-1.5 text-[20px] font-bold ${cls}`}
    >
      <Icon size={24} aria-hidden /> {i18n[lang].pipe.stage[stage]}
    </span>
  );
}

/** Colour per pipeline risk_level, from calm to alarming. */
const riskStyle: Record<Decision["risk_level"], string> = {
  none: "bg-safe text-safe-foreground",
  low: "border-2 border-safe-dot bg-background text-ink",
  medium: "bg-careful text-careful-foreground",
  high: "bg-scam-tint text-scam-tint-foreground border-2 border-scam",
  critical: "bg-scam text-on-dark",
};

/** "Low / Medium / High / Critical risk": the pipeline's risk_level, shown next to the stage badge. */
export function RiskChip({ risk, lang }: { risk: Decision["risk_level"]; lang: Lang }) {
  const label = (i18n[lang].pipe.risk as Record<string, string>)[risk];
  if (!label) return null;
  return (
    <span
      data-testid="risk-chip"
      data-risk={risk}
      className={`inline-flex w-fit items-center rounded-full px-3 py-1 text-base font-bold ${riskStyle[risk]}`}
    >
      {label}
    </span>
  );
}

/** The pipeline's steps, all of them (a required step is never cut). */
export function StepsList({ steps }: { steps: string[] }) {
  return (
    <ol className="flex flex-col gap-3">
      {steps.map((s, i) => (
        <li key={i} className="flex gap-3">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand text-base font-bold text-on-dark">
            {i + 1}
          </span>
          <span className="leading-snug">{s}</span>
        </li>
      ))}
    </ol>
  );
}

/** The pipeline's main action, labelled in the UI language. */
export function actionLabel(action: string, lang: Lang): string {
  const a = i18n[lang].pipe.actions as Record<string, string>;
  return a[action] ?? action;
}

/** Consent text for the signal paths the pipeline asked for (the pipeline carries only the paths). */
export function consentText(paths: string[], lang: Lang): string {
  const c = i18n[lang].pipe.consentText as Record<string, string>;
  const known = paths.map((p) => c[p]).filter(Boolean);
  return known.length ? known.join(" ") : c["other"]!;
}

/** dsa/policy.py FALLBACK: no situation matched and nothing recognisable was asked. */
export const UNRECOGNISED_RULE = "FB.unknown_nothing_asked";

/** "Why this advice": built only from the pipeline's trace, fact records and citations. */
export function WhyPanel({
  decision,
  lang,
  checked = [],
  artifactLabel,
}: {
  decision: Decision;
  lang: Lang;
  /** Signal paths the user agreed to share and the pipeline read for this answer. */
  checked?: string[];
  /** How to name the case artifact under "What I looked at" (default: "The message you forwarded"). */
  artifactLabel?: string;
}) {
  const w = i18n[lang].pipe.why;
  const all = [...new Set([...decision.signals_used, ...checked])];
  // Account data: consent-gated, subscription.*, operator_account.*, business.* only.
  const signalsShown = all.filter(isAccountData);
  // Everything else is what was looked at; the forwarded message is never account data.
  const lookedLabels = w.looked as Record<string, string>;
  const looked = all
    .filter((p) => !isAccountData(p))
    .map((p) => (p === "artifact" ? (artifactLabel ?? w.looked.artifact) : (lookedLabels[p] ?? p)));
  const tr = decision.trace;
  const match = tr.rule_ids.find((r) => r.startsWith("MATCH:"))?.slice(6) ?? tr.rule_ids[0] ?? "";
  // Only facts the pipeline actually recorded: a value and the words it was read from (no empty bullets).
  const facts = Object.entries(decision.facts ?? {}).filter(
    ([, f]) =>
      f && f.value !== undefined && f.value !== null && String(f.evidence ?? "").trim() !== "",
  );
  // The fallback "nothing recognisable" borrows S18's action and risk; it is not S18 (a bank call).
  const unrecognised = match === UNRECOGNISED_RULE;
  // Scope gate (tools/classify_message.py): out of scope or an internal request, not a situation.
  const scopeRule = tr.rule_ids.find((r) => r.startsWith("SCOPE:"));
  // AI helper: only the facts our gate accepted (dsa/llm_gate.py), each with the user's own words.
  const aiFacts = tr.llm?.accepted ?? [];
  return (
    <details className="group rounded-xl border-2 border-border px-4 py-3 text-[16px]" data-why>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 font-bold text-navy">
        {w.title}
        <ChevronDown size={22} className="transition group-open:rotate-180" aria-hidden />
      </summary>
      <dl className="mt-3 flex flex-col gap-2 leading-snug">
        <div>
          <dt className="font-bold">{w.situation}</dt>
          {decision.outcome ? (
            <dd data-testid="why-scope">
              {w.outOfScope} · {w.rule} <code>{scopeRule ?? `SCOPE:${decision.outcome}`}</code>
            </dd>
          ) : (
            <dd>
              {unrecognised ? w.unrecognised : tr.situation_id} · {w.rule} <code>{match}</code>
            </dd>
          )}
        </div>
        <div>
          <dt className="font-bold">{w.facts}</dt>
          <dd>
            {facts.length ? (
              <ul className="list-disc pl-5">
                {facts.map(([name, f]) => (
                  <li key={name}>
                    <code>
                      {name} = {JSON.stringify(f.value)}
                    </code>{" "}
                    <span className="text-ink-secondary">“{f.evidence}”</span>
                  </li>
                ))}
              </ul>
            ) : (
              w.none
            )}
          </dd>
        </div>
        {aiFacts.length > 0 && (
          <div data-testid="why-ai">
            <dt className="font-bold">{w.aiTitle}</dt>
            <dd>
              <ul className="list-disc pl-5">
                {aiFacts.map((f) => (
                  <li key={f.fact}>
                    <code>
                      {f.fact} = {JSON.stringify(f.value)}
                    </code>{" "}
                    <span className="text-ink-secondary">“{f.quote}”</span>
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-[14px] text-ink-secondary">{w.aiLine}</p>
            </dd>
          </div>
        )}
        <div data-testid="why-looked">
          <dt className="font-bold">{w.lookedTitle}</dt>
          <dd>{looked.length ? looked.join(", ") : w.none}</dd>
        </div>
        <div data-testid="why-account">
          <dt className="font-bold">{w.signals}</dt>
          <dd>{signalsShown.length ? signalsShown.join(", ") : w.none}</dd>
        </div>
        <div>
          <dt className="font-bold">{w.citations}</dt>
          <dd>{decision.citations.length ? decision.citations.join(", ") : w.none}</dd>
        </div>
      </dl>
    </details>
  );
}
