import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { WhyPanel } from "./DecisionViews";
import { isAccountData, type Decision } from "@/lib/decision";
import signalDictionary from "../../../third_party/simulation-kit/data/reference/signal_dictionary.json";

const signals = signalDictionary.signals as Record<string, { consent: string }>;

const decision = (signals_used: string[]): Decision => ({
  risk_level: "high",
  urgency: "soon",
  primary_action: "do_not_interact_and_delete",
  advice_text: "This is a scam.",
  situation_id: "S03",
  steps: ["a", "b"],
  questions_asked: [],
  question_topics: [],
  consent_requested_for: [],
  escalation_required: false,
  escalation_target: null,
  citations: [],
  signals_used,
  confidence: 0.9,
  trace: {
    situation_id: "S03",
    facts_used: [],
    rule_ids: ["MATCH:S03.when[0]"],
    model: null,
    signals_used,
    consent_requested: [],
    consent_granted: [],
  },
  facts: {},
});

describe("account data", () => {
  it("every consent-gated path is account data", () => {
    for (const [path, s] of Object.entries(signals))
      if (s.consent === "requires_consent") expect(isAccountData(path), path).toBe(true);
  });
  it("subscription.*, operator_account.*, business.* are account data", () => {
    expect(isAccountData("subscription.products")).toBe(true);
    expect(isAccountData("business.profile")).toBe(true);
    expect(isAccountData("operator_account.recent_logins")).toBe(true);
  });
  it("the forwarded message and other visible signals are not", () => {
    for (const p of ["artifact", "link_check", "call_warning", "user_call_notes", "device.summary"])
      expect(isAccountData(p), p).toBe(false);
  });
});

describe("why panel", () => {
  it("shows the forwarded message under 'What I looked at', never as account data", () => {
    render(
      <WhyPanel
        decision={decision(["artifact", "link_check"])}
        lang="en"
        checked={["subscription.recent_events"]}
      />,
    );
    const looked = screen.getByTestId("why-looked");
    const account = screen.getByTestId("why-account");
    expect(looked.textContent).toContain("The message you forwarded");
    expect(looked.textContent).toContain("The link check");
    expect(account.textContent).not.toContain("artifact");
    expect(account.textContent).not.toContain("forwarded");
    expect(account.textContent).toContain("subscription.recent_events");
  });
  it("says None for account data when only the message was read", () => {
    render(<WhyPanel decision={decision(["artifact"])} lang="fi" />);
    expect(screen.getByTestId("why-account").textContent).toContain("Ei");
    expect(screen.getByTestId("why-looked").textContent).toContain("Välittämäsi viesti");
  });
});

describe("why panel: fallback label and empty facts (U1, U4)", () => {
  it("a scope reply shows 'Outside what I can help with', not a situation (en/fi/sv)", () => {
    const d = decision([]);
    d.outcome = "internal_request";
    d.trace = {
      ...d.trace,
      situation_id: "S18",
      rule_ids: ["MATCH:FB.unknown_nothing_asked", "SCOPE:internal_request"],
    };
    for (const [lang, label] of [
      ["en", "Outside what I can help with"],
      ["fi", "Ei kuulu siihen, missä voin auttaa"],
      ["sv", "Utanför det jag kan hjälpa till med"],
    ] as const) {
      const { unmount } = render(<WhyPanel decision={d} lang={lang} />);
      expect(screen.getByTestId("why-scope").textContent).toContain(label);
      expect(screen.getByTestId("why-scope").textContent).toContain("SCOPE:internal_request");
      expect(screen.getByTestId("why-scope").textContent).not.toMatch(/S18/);
      unmount();
    }
  });
  it("FB.unknown_nothing_asked is shown as 'inconclusive', not as S18 (en/fi/sv)", () => {
    const d = decision([]);
    d.situation_id = "S18";
    d.trace = { ...d.trace, situation_id: "S18", rule_ids: ["MATCH:FB.unknown_nothing_asked"] };
    for (const [lang, label] of [
      ["en", "Inconclusive: not enough evidence. Check it yourself"],
      ["fi", "Epäselvä: ei tarpeeksi näyttöä. Tarkista itse"],
      ["sv", "Oklart: inte tillräckligt med belägg. Kontrollera själv"],
    ] as const) {
      const { container, unmount } = render(<WhyPanel decision={d} lang={lang} />);
      expect(container.textContent).toContain(label);
      expect(container.textContent).not.toMatch(/S18 ·/);
      unmount();
    }
  });
  it("a real S18 match still shows S18", () => {
    const d = decision([]);
    d.trace = { ...d.trace, situation_id: "S18", rule_ids: ["MATCH:S18.when[0]"] };
    const { container } = render(<WhyPanel decision={d} lang="en" />);
    expect(container.textContent).toContain("S18 ·");
  });
  it("never renders a bullet without a value and evidence", () => {
    const d = decision([]);
    d.facts = {
      link_opened: { value: true, source: "keyword", evidence: "i clicked the link" },
      card_details_entered: { value: true, source: "keyword", evidence: "" },
    } as Decision["facts"];
    const { container } = render(<WhyPanel decision={d} lang="en" />);
    const items = [...container.querySelectorAll("li")].map((l) => l.textContent ?? "");
    expect(items).toHaveLength(1);
    expect(items[0]).toContain("i clicked the link");
  });
});

describe("why panel: AI helper section", () => {
  const llm = (accepted: { fact: string; value: unknown; quote: string }[]) => ({
    provider: "gemini",
    model: "m",
    status: "ok" as const,
    trigger: "fallback:FB.unknown_nothing_asked",
    proposed: accepted,
    accepted,
    rejected: [],
  });
  it("lists the accepted facts with quotes and the 'decided by our rules' line (en/fi/sv)", () => {
    const d = decision([]);
    d.trace = {
      ...d.trace,
      llm: llm([{ fact: "money_transferred", value: true, quote: "jag swishade 2000 kr" }]),
    };
    for (const [lang, line] of [
      ["en", "Suggested by the AI helper · decided by our rules"],
      ["fi", "Tekoälyapurin ehdotus · päätös tehty sääntöjemme mukaan"],
      ["sv", "Föreslaget av AI-hjälpen · beslutat av våra regler"],
    ] as const) {
      const { unmount } = render(<WhyPanel decision={d} lang={lang} />);
      const ai = screen.getByTestId("why-ai");
      expect(ai.textContent).toContain("money_transferred = true");
      expect(ai.textContent).toContain("jag swishade 2000 kr");
      expect(ai.textContent).toContain(line);
      unmount();
    }
  });
  it("is absent when the helper was off or accepted nothing", () => {
    const { unmount } = render(<WhyPanel decision={decision([])} lang="en" />);
    expect(screen.queryByTestId("why-ai")).toBeNull();
    unmount();
    const d = decision([]);
    d.trace = { ...d.trace, llm: llm([]) };
    render(<WhyPanel decision={d} lang="en" />);
    expect(screen.queryByTestId("why-ai")).toBeNull();
  });
});
