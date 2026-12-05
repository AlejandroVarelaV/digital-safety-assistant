import { createFileRoute } from "@tanstack/react-router";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";

/**
 * POST /api/classify  {mode?: "sms" | "chat" | "call", sender?, body, lang, granted?: string[], profile?: "default" | "esim"}
 *   ->  the project pipeline's decision (dsa/pipeline.py via tools/classify_message.py).
 * mode "sms" (default): a forwarded text. mode "chat": the user's own description of what happened.
 * mode "call": body = what the caller said so far (call screen), sender = the caller's number.
 * granted: consent-gated signal paths the user agreed to share (re-run after "Yes, check").
 * artifact (chat only): {sender, body} of the text message the chat was opened from (the SMS is the case artifact).
 * answers (chat only): {question_topic: "yes" | "no"}, the user's answers to decisive questions.
 * profile: synthetic demo account. "default" is clean; "esim" adds a recent eSIM change (presenter key P only).
 * helper + helper_consent (both true, optional): the AI helper may propose facts (dsa/llm_helper.py); our rules decide.
 * GET /api/classify -> {provider, model, label, configured} of the AI helper, for the consent notice (no model call).
 * The text is passed as JSON on stdin, never through a shell. Set PYTHON_BIN to choose the interpreter.
 * The child gets only PATH, PYTHONDONTWRITEBYTECODE and the non-secret LLM_PROVIDER / LLM_MODEL / LLM_BASE_URL,
 * never the API keys in process.env: with the helper on, Python reads its key from the gitignored .env itself.
 */
const ROOT = path.resolve(process.cwd(), "..");
const SCRIPT = path.join(ROOT, "tools", "classify_message.py");
const LANGS = new Set(["en", "fi", "sv"]);
const SIGNAL_PATH = /^[a-z_]+(\.[a-z_]+)?$/;
const PROFILES = new Set(["default", "esim"]);
const TOPIC = /^[a-z_]{1,40}$/;

function pythonBin() {
  if (process.env["PYTHON_BIN"]) return process.env["PYTHON_BIN"];
  const venv = path.join(ROOT, ".venv", "bin", "python");
  return existsSync(venv) ? venv : "python3";
}

const LLM_CONFIG = ["LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL"] as const;

function childEnv(): Record<string, string> {
  const env: Record<string, string> = {
    PATH: process.env["PATH"] ?? "/usr/bin:/bin",
    PYTHONDONTWRITEBYTECODE: "1",
  };
  for (const k of LLM_CONFIG) if (process.env[k]) env[k] = process.env[k]!;
  return env;
}

function runPipeline(input: object, timeoutMs = 8000): Promise<string> {
  return new Promise((resolve, reject) => {
    const child = spawn(pythonBin(), [SCRIPT], { cwd: ROOT, env: childEnv() });
    let out = "";
    let err = "";
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error("pipeline timeout"));
    }, timeoutMs);
    child.stdout.on("data", (d: Buffer) => (out += d.toString()));
    child.stderr.on("data", (d: Buffer) => (err += d.toString()));
    child.on("error", (e) => {
      clearTimeout(timer);
      reject(e);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code === 0) resolve(out);
      else reject(new Error(`pipeline exit ${code}: ${err.slice(-300)}`));
    });
    child.stdin.end(JSON.stringify(input));
  });
}

export const Route = createFileRoute("/api/classify")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const out = await runPipeline({ info: "helper" });
          return new Response(out, { headers: { "Content-Type": "application/json" } });
        } catch (e) {
          console.error("helper info failed", e);
          return new Response("pipeline unavailable", { status: 502 });
        }
      },
      POST: async ({ request }) => {
        const b = (await request.json().catch(() => null)) as {
          sender?: unknown;
          body?: unknown;
          lang?: unknown;
          mode?: unknown;
          granted?: unknown;
          profile?: unknown;
          artifact?: unknown;
          answers?: unknown;
          helper?: unknown;
          helper_consent?: unknown;
        } | null;
        const mode = b?.mode === "chat" || b?.mode === "call" ? b.mode : "sms";
        const body =
          typeof b?.body === "string" ? b.body.slice(0, mode === "sms" ? 1000 : 4000) : "";
        if (!body.trim()) return new Response("Missing body", { status: 400 });
        const a = (
          mode === "chat" && b?.artifact && typeof b.artifact === "object" ? b.artifact : null
        ) as {
          sender?: unknown;
          body?: unknown;
        } | null;
        const artifact =
          a && typeof a.body === "string" && a.body.trim()
            ? {
                type: "sms",
                sender:
                  typeof a.sender === "string" && a.sender.trim()
                    ? a.sender.slice(0, 60)
                    : "Unknown",
                body: a.body.slice(0, 1000),
              }
            : undefined;
        const answers: Record<string, "yes" | "no"> = {};
        if (
          mode === "chat" &&
          b?.answers &&
          typeof b.answers === "object" &&
          !Array.isArray(b.answers)
        )
          for (const [k, v] of Object.entries(b.answers as Record<string, unknown>).slice(0, 10))
            if (TOPIC.test(k) && (v === "yes" || v === "no")) answers[k] = v;
        const sender =
          typeof b?.sender === "string" && b.sender.trim() ? b.sender.slice(0, 60) : "Unknown";
        const lang = typeof b?.lang === "string" && LANGS.has(b.lang) ? b.lang : "en";
        const profile =
          typeof b?.profile === "string" && PROFILES.has(b.profile) ? b.profile : "default";
        // the AI helper runs only with both flags (the UI sends them only after "Allow")
        const helper = b?.helper === true && b?.helper_consent === true;
        try {
          const granted = Array.isArray(b?.granted)
            ? b.granted
                .filter((g): g is string => typeof g === "string" && SIGNAL_PATH.test(g))
                .slice(0, 20)
            : [];
          const out = await runPipeline(
            {
              mode,
              sender,
              body,
              lang,
              granted,
              profile,
              artifact,
              answers,
              ...(helper ? { helper: true, helper_consent: true } : {}),
            },
            helper ? 14000 : 8000,
          );
          return new Response(out, { headers: { "Content-Type": "application/json" } });
        } catch (e) {
          console.error("classify failed", e);
          return new Response("pipeline unavailable", { status: 502 });
        }
      },
    },
  },
});
