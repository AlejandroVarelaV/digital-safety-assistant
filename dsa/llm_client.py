"""Provider-neutral JSON client for the optional AI helper (dsa/llm_helper.py). Never imported by the default path.

Configuration, from the environment only (a missing variable is also looked up in the gitignored .env):
  LLM_PROVIDER = gemini (default) | openai_compatible
  gemini:            GEMINI_API_KEY,  LLM_MODEL (default DEFAULT_MODEL["gemini"])
  openai_compatible: LLM_BASE_URL (e.g. https://api.groq.com/openai/v1, https://openrouter.ai/api/v1,
                     https://api.moonshot.ai/v1, http://localhost:11434/v1 for Ollama), LLM_API_KEY (optional
                     for a local server), LLM_MODEL (required).

complete_json(system, user, cache_parts) -> dict:
  * JSON output only (Gemini responseMimeType application/json; OpenAI-style response_format json_object);
  * one HTTP attempt, TIMEOUT_S = 6 s, no retries: the helper is optional, a failure means "no proposals";
  * disk cache in .cache/llm_helper/<sha256>.json (gitignored), key = sha256 over cache_parts
    (the helper passes text + lang + provider + model + prompt version), so a repeated text costs no call.
Keys are sent only in the request header. They are never logged, never put in an exception message and never
written to the cache (the cache holds the model's response text only).
Standard library only (urllib): no SDK, no new dependency.
"""
import hashlib
import json
import os
import urllib.error
import urllib.request

from . import kit

TIMEOUT_S = 6.0
CACHE_DIR = os.path.join(kit.ROOT, ".cache", "llm_helper")
PROVIDERS = ("gemini", "openai_compatible")
DEFAULT_MODEL = {"gemini": "gemini-3.5-flash-lite"}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
LABEL = {"gemini": "Google Gemini", "openai_compatible": "an OpenAI-compatible service"}

STATS = {"call": 0, "hit": 0, "error": 0}
CALL_LIMIT = None  # evaluation tools may cap real calls per process (cache hits are always served)


class LLMError(RuntimeError):
    """The helper could not get an answer (not configured, timeout, HTTP error, not JSON)."""


def _dotenv():
    path = os.path.join(kit.ROOT, ".env")
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                k, sep, v = line.strip().partition("=")
                if sep and k.strip() and not k.strip().startswith("#"):
                    out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _env(name, dot):
    return os.environ.get(name) or dot.get(name) or ""


def config():
    """-> {provider, model, base_url, label, configured}. The key itself is never returned."""
    dot = _dotenv()
    provider = _env("LLM_PROVIDER", dot) or "gemini"
    if provider not in PROVIDERS:
        provider = "gemini"
    model = _env("LLM_MODEL", dot) or DEFAULT_MODEL.get(provider, "")
    base = _env("LLM_BASE_URL", dot).rstrip("/")
    if provider == "gemini":
        configured = bool(_env("GEMINI_API_KEY", dot)) and bool(model)
        label = LABEL["gemini"]
    else:
        configured = bool(base) and bool(model)
        label = base.split("//", 1)[-1].split("/", 1)[0] or LABEL[provider]
    return {"provider": provider, "model": model, "base_url": base if provider != "gemini" else None,
            "label": label, "configured": configured}


def _key(provider):
    dot = _dotenv()
    return _env("GEMINI_API_KEY" if provider == "gemini" else "LLM_API_KEY", dot)


def cache_key(parts):
    return hashlib.sha256(json.dumps(list(parts), ensure_ascii=False).encode("utf-8")).hexdigest()


def _post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=dict(headers, **{"Content-Type": "application/json"}), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # the message names the status only (no URL with a key, no body)
        raise LLMError("HTTP %d" % e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LLMError("network: %s" % type(e).__name__) from None
    except ValueError:
        raise LLMError("response is not JSON") from None


def _gemini(cfg, system, user):
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    d = _post(GEMINI_URL % cfg["model"], body, {"x-goog-api-key": _key("gemini")})
    try:
        return "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise LLMError("unexpected Gemini response shape") from None


def _openai(cfg, system, user):
    body = {"model": cfg["model"], "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    key = _key("openai_compatible")
    headers = {"Authorization": "Bearer " + key} if key else {}
    d = _post(cfg["base_url"] + "/chat/completions", body, headers)
    try:
        return d["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise LLMError("unexpected chat-completions response shape") from None


def _parse(text):
    t = (text or "").strip()
    if t.startswith("```"):  # some OpenAI-compatible servers wrap JSON in a fence despite json_object
        t = t.strip("`")
        t = t[4:] if t.lower().startswith("json") else t
    try:
        return json.loads(t)
    except ValueError:
        raise LLMError("model output is not JSON") from None


def complete_json(system, user, cache_parts, cfg=None):
    """-> (parsed JSON, {"cached": bool, "cache": sha256}). Raises LLMError."""
    cfg = cfg or config()
    key = cache_key(cache_parts)
    path = os.path.join(CACHE_DIR, key + ".json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            STATS["hit"] += 1
            return _parse(json.load(f)["response_text"]), {"cached": True, "cache": key}
    if not cfg["configured"]:
        raise LLMError("AI helper is not configured (%s)" % cfg["provider"])
    if CALL_LIMIT is not None and STATS["call"] >= CALL_LIMIT:
        raise LLMError("call budget reached")
    STATS["call"] += 1
    try:
        text = (_gemini if cfg["provider"] == "gemini" else _openai)(cfg, system, user)
        parsed = _parse(text)
    except LLMError:
        STATS["error"] += 1
        raise
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"provider": cfg["provider"], "model": cfg["model"], "response_text": text}, f,
                  ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return parsed, {"cached": False, "cache": key}
