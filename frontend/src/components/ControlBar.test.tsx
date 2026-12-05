import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { ControlBar } from "./ControlBar";
import { helperFields, type AiHelper } from "@/lib/decision";

const noop = () => {};
const info = async () => ({
  provider: "gemini",
  model: "m",
  label: "Google Gemini",
  configured: true,
});

function bar(helper: AiHelper, onHelper: (h: AiHelper) => void, load = info) {
  return render(
    <ControlBar
      lang="en"
      profile="default"
      onReset={noop}
      onCallScripted={noop}
      onCallLive={noop}
      onProfile={noop}
      onMessages={noop}
      onAssistant={noop}
      helper={helper}
      onHelper={onHelper}
      loadHelperInfo={load}
    />,
  );
}

describe("AI helper control", () => {
  it("is Off by default and sends nothing", () => {
    bar({ on: false, consent: false }, noop);
    expect(screen.getByTestId("bar-ai-off").getAttribute("aria-pressed")).toBe("true");
    expect(helperFields({ on: false, consent: false })).toEqual({});
    expect(helperFields({ on: true, consent: false })).toEqual({});
    expect(helperFields({ on: true, consent: true })).toEqual({
      helper: true,
      helper_consent: true,
    });
  });
  it("the first On shows the consent notice naming the provider; Allow turns it on", async () => {
    const on = vi.fn();
    bar({ on: false, consent: false }, on);
    await act(async () => fireEvent.click(screen.getByTestId("bar-ai-on")));
    expect(on).not.toHaveBeenCalled();
    expect(screen.getByTestId("ai-consent").textContent).toContain(
      "Your message text is sent to Google Gemini to help understand it. No account data is sent.",
    );
    fireEvent.click(screen.getByTestId("ai-allow"));
    expect(on).toHaveBeenCalledWith({ on: true, consent: true });
  });
  it("Do not allow keeps it off", async () => {
    const on = vi.fn();
    bar({ on: false, consent: false }, on);
    await act(async () => fireEvent.click(screen.getByTestId("bar-ai-on")));
    fireEvent.click(screen.getByTestId("ai-deny"));
    expect(on).toHaveBeenCalledWith({ on: false, consent: false });
    expect(screen.queryByTestId("ai-consent")).toBeNull();
  });
  it("after consent, On needs no second notice", async () => {
    const on = vi.fn();
    bar({ on: false, consent: true }, on);
    await act(async () => fireEvent.click(screen.getByTestId("bar-ai-on")));
    expect(screen.queryByTestId("ai-consent")).toBeNull();
    expect(on).toHaveBeenCalledWith({ on: true, consent: true });
  });
  it("an unconfigured server shows a note and stays off", async () => {
    const on = vi.fn();
    bar({ on: false, consent: false }, on, async () => ({
      provider: "gemini",
      model: "",
      label: "x",
      configured: false,
    }));
    await act(async () => fireEvent.click(screen.getByTestId("bar-ai-on")));
    expect(screen.getByTestId("ai-unavailable")).toBeTruthy();
    expect(on).not.toHaveBeenCalled();
  });
});
