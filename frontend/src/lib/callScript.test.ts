import { describe, expect, it } from "vitest";
import { callStageOf, maxStage } from "./callScript";
import { createCallQueue, verdictOf, type CallVerdict } from "./callJudge";
import type { Decision } from "./decision";

const decision = (risk: Decision["risk_level"], facts: Decision["facts"] = {}): Decision =>
  ({
    risk_level: risk,
    primary_action: "contact_bank_and_block_cards",
    advice_text: "Call your bank now and tell them what happened. Do not share codes.",
    situation_id: "S05",
    facts,
  }) as unknown as Decision;

describe("call stage from the pipeline", () => {
  it("maps risk_level to the call stage", () => {
    expect(callStageOf("none")).toBe("listening");
    expect(callStageOf("low")).toBe("listening");
    expect(callStageOf("medium")).toBe("careful");
    expect(callStageOf("high")).toBe("scam");
    expect(callStageOf("critical")).toBe("scam");
    expect(callStageOf(undefined)).toBe("careful");
  });
  it("never goes down", () => {
    expect(maxStage("scam", "listening")).toBe("scam");
    expect(maxStage("careful", "listening")).toBe("careful");
    expect(maxStage("listening", "careful")).toBe("careful");
  });
});

describe("verdictOf", () => {
  it("uses the first advice sentence, the action and evidence found in the transcript", () => {
    const v = verdictOf(
      decision("critical", {
        claimed_sender: { value: "bank", source: "keyword", evidence: "bank" },
        lure_ask: { value: "one_time_code", source: "keyword", evidence: "lukea koodi" },
        contact_channel: {
          value: "call",
          source: "signal",
          evidence: "signals.artifact.type == call",
        },
      }),
      "Example Bank. She needs to read the codes.",
      "en",
    );
    expect(v.stage).toBe("scam");
    expect(v.warning).toBe("Call your bank now and tell them what happened.");
    expect(v.action).toBe("contact_bank_and_block_cards");
    expect(v.flags).toEqual(["bank"]);
  });
  it("is scam when the caller asks for a secret or money, even at medium risk", () => {
    const v = verdictOf(
      decision("medium", {
        claimed_sender: { value: "bank", source: "keyword", evidence: "bank" },
        lure_ask: { value: "account_password", source: "keyword", evidence: "need your password" },
      }),
      "This is your bank. We need your password to stop a payment.",
      "en",
    );
    expect(v.stage).toBe("scam");
    expect(v.flags).toEqual(["need your password", "bank"]);
    for (const ask of [
      "one_time_code",
      "bank_credentials",
      "card_details",
      "remote_access",
      "money_transfer",
    ]) {
      const d = decision("medium", { lure_ask: { value: ask, source: "keyword", evidence: "x" } });
      expect(verdictOf(d, "", "en").stage).toBe("scam");
    }
  });
  it("keeps the risk mapping when nothing is asked", () => {
    const none = { lure_ask: { value: "none", source: "keyword", evidence: "no request found" } };
    expect(verdictOf(decision("medium", none), "dentist", "en").stage).toBe("careful");
    expect(
      verdictOf(decision("low", none), "We will never ask for your password.", "en").stage,
    ).toBe("listening");
  });
  it("fails closed: no decision is careful with the unchecked text", () => {
    const v = verdictOf(null, "anything", "fi");
    expect(v.stage).toBe("careful");
    expect(v.checked).toBe(false);
    expect(v.warning).toBe("Tätä ei voitu tarkistaa juuri nyt.");
  });
});

describe("createCallQueue", () => {
  it("keeps one request in flight and judges only the latest queued transcript", async () => {
    const seen: string[] = [];
    const resolvers: (() => void)[] = [];
    const judge = (t: string) =>
      new Promise<CallVerdict>((res) => {
        seen.push(t);
        resolvers.push(() => res({ stage: "listening", warning: "", flags: [], checked: true }));
      });
    const done: string[] = [];
    const q = createCallQueue(judge, (_v, t) => done.push(t), "en");
    q.submit("a");
    q.submit("a b");
    q.submit("a b c");
    expect(seen).toEqual(["a"]);
    resolvers[0]!();
    await new Promise((r) => setTimeout(r, 0));
    expect(seen).toEqual(["a", "a b c"]);
    resolvers[1]!();
    await new Promise((r) => setTimeout(r, 0));
    expect(done).toEqual(["a", "a b c"]);
  });
  it("a thrown judge is careful, never a downgrade; nothing after close", async () => {
    const out: CallVerdict[] = [];
    const q = createCallQueue(
      () => Promise.reject(new Error("x")),
      (v) => out.push(v),
      "en",
    );
    q.submit("hello");
    await new Promise((r) => setTimeout(r, 0));
    expect(out[0]?.stage).toBe("careful");
    q.close();
    q.submit("more");
    await new Promise((r) => setTimeout(r, 0));
    expect(out).toHaveLength(1);
  });
});
