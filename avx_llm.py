"""
avx_llm.py - one function, many free providers.

    complete(system, user, task="heavy"|"light", lang="en"|"bn"|"hi", max_tokens=..., temperature=...) -> text

WHY: Gemini's free tier runs out after 3-4 videos (every video makes 4-6 calls). This router spreads the calls over every provider
you gave it a key for, tries the next one when a provider is busy (429), broken (5xx / timeout) or has a bad key (401/403), and
keeps Gemini for what only it does well (Bangla/Hindi quality, web-search grounding).

PROVIDERS (a provider is used only if its key is set; add keys as GitHub *secrets*, never in chat):
  GEMINI_API_KEY      Google Gemini (native API, see avx_gemini)
  GROQ_API_KEY        https://api.groq.com/openai/v1              fast; ~30 req/min, ~1000/day per model
  ZAI_API_KEY         https://api.z.ai/api/paas/v4                GLM models (good multilingual)
  OPENROUTER_API_KEY  https://openrouter.ai/api/v1                only ":free" models are used (about 50 requests/day without credit)
  OVH_API_KEY         https://oai.endpoints.kepler.ai.cloud.ovh.net/v1
  MODELSCOPE_API_KEY  https://api-inference.modelscope.cn/v1      Qwen models (good Chinese/English/Asian languages)
  KILO_API_KEY        https://ai-gateway.kilo.ai/api/v1
  REQUESTY_API_KEY    https://router.requesty.ai/v1
  COHERE_API_KEY      https://api.cohere.ai/compatibility/v1      (the OpenAI-compatible path of Cohere)
  KADO_API_KEY        https://api.kado.so/v1                      unknown reseller: used LAST
  CHEAPLLM_API_KEY    https://cheapllm.shop/v1                    unknown reseller: used LAST
  LLM_EXTRA           optional JSON list: [{"name":"x","base":"https://.../v1","key_env":"X_KEY","model":"model-id"}]
Model names change all the time: the router asks each provider's /models endpoint and picks the best match, or use <NAME>_MODEL
(for example GROQ_MODEL=openai/gpt-oss-120b) to force one.

Unknown resellers (kado, cheapllm) can see your prompts and may be unreliable: they are the last resort and you can drop them by
simply not setting their keys.
"""
import json
import os
import random
import re
import time
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


class HTTPFail(Exception):
    def __init__(self, code, body=""):
        super().__init__(f"HTTP {code}: {body[:200]}")
        self.code, self.body = code, body


def _P(name, base, env, prefer=(), tier=2, **kw):
    return dict(name=name, base=base, env=env if isinstance(env, (list, tuple)) else [env], prefer=list(prefer), tier=tier, **kw)


PROVIDERS = [
    _P("gemini", "", ["GEMINI_API_KEY", "GOOGLE_API_KEY", "AUTOVIDEO_AI_KEY"], kind="gemini"),
    _P("groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", [r"gpt-oss-120b", r"llama-3\.3-70b", r"qwen.*3.*32b", r"gpt-oss-20b"], fast=True),
    _P("zai", "https://api.z.ai/api/paas/v4", ["ZAI_API_KEY", "ZHIPU_API_KEY"], [r"glm-4\.[5-9].*flash", r"glm-4.*flash", r"glm-4\.[5-9]", r"glm"], multilingual=True),
    _P("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", [r"gpt-oss-120b", r"llama-3\.3-70b", r"qwen3.*(235|80|32)", r"deepseek", r"glm", r"gemma"], free_only=True),
    _P("ovh", "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1", ["OVH_API_KEY", "OVH_AI_ENDPOINTS_API_KEY"], [r"gpt-oss-120b", r"llama.*3.*70b", r"qwen.*3", r"mistral"]),
    _P("modelscope", "https://api-inference.modelscope.cn/v1", ["MODELSCOPE_API_KEY", "MODELSCOPE_TOKEN"], [r"qwen3.*(235|72|32)", r"qwen.*(72|32)", r"qwen", r"deepseek"], multilingual=True),
    _P("kilo", "https://ai-gateway.kilo.ai/api/v1", "KILO_API_KEY", [r"free", r"gpt-oss", r"llama", r"qwen"]),
    _P("requesty", "https://router.requesty.ai/v1", "REQUESTY_API_KEY", [r"free", r"gpt-oss", r"llama", r"qwen"]),
    _P("cohere", "https://api.cohere.ai/compatibility/v1", "COHERE_API_KEY", [r"command-a", r"command-r-plus", r"command"]),
    _P("kado", "https://api.kado.so/v1", "KADO_API_KEY", [r"gpt-oss", r"llama", r"qwen", r"gpt"], unknown=True),
    _P("cheapllm", "https://cheapllm.shop/v1", "CHEAPLLM_API_KEY", [r"gpt-oss", r"llama", r"qwen", r"gpt"], unknown=True),
]

_cool = {}            # provider -> time until which it is skipped (busy / broken)
_dead = set()         # providers whose key was refused (401/403) in this run
_models = {}          # provider -> discovered model list
LAST = {"provider": None, "model": None}


def extra_providers():
    try:
        return [_P(x["name"], x["base"].rstrip("/"), x.get("key_env") or (x["name"].upper() + "_API_KEY"), [re.escape(x["model"])] if x.get("model") else [], tier=2)
                for x in json.loads(os.environ.get("LLM_EXTRA") or "[]")]
    except Exception:
        return []


def _key(p):
    for e in p["env"]:
        v = (os.environ.get(e) or "").strip().strip("\"'")
        if v:
            return v
    return ""


def available():
    return [p for p in PROVIDERS + extra_providers() if _key(p) and p["name"] not in _dead]


def configured():
    return bool(available())


def priority(p, task, lang):
    """Lower = tried first. Heavy tasks (script / storyboard / rewrite) and light tasks (topic pick, small edits) are routed differently so
    that Gemini's small free quota is kept for the jobs only it does well."""
    n = p["name"]
    hard_lang = lang in ("bn", "hi", "bangla", "hindi")
    if p.get("unknown"):
        return 9
    if task == "light":
        base = {"groq": 0, "ovh": 1, "zai": 1, "openrouter": 2, "modelscope": 2, "kilo": 2, "requesty": 2, "cohere": 2, "gemini": 4}.get(n, 3)
    elif hard_lang:
        base = {"gemini": 0, "zai": 1, "modelscope": 1, "openrouter": 3, "groq": 3, "ovh": 3}.get(n, 4)
    else:
        base = {"groq": 1, "zai": 1, "gemini": 2, "ovh": 2, "modelscope": 2, "openrouter": 3, "kilo": 3, "requesty": 3, "cohere": 3}.get(n, 4)
    return base


def order(task="heavy", lang="en", rng=random):
    ps = [p for p in available() if _cool.get(p["name"], 0) <= time.time()]
    return sorted(ps, key=lambda p: (priority(p, task, lang), rng.random()))


def _http(method, url, key, body=None, timeout=60, extra_headers=None):
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "videobot-llm/1.0", "Accept": "application/json"}
    h.update(extra_headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        raise HTTPFail(e.code, e.read().decode("utf-8", "replace") if hasattr(e, "read") else "")


def discover(p, key, http=_http):
    """Models of this provider, best first (by the provider's `prefer` list). OpenRouter: only free models."""
    name = p["name"]
    forced = [m.strip() for m in (os.environ.get(name.upper() + "_MODEL") or "").split(",") if m.strip()]
    if forced:
        return forced
    if name in _models:
        return _models[name]
    ids = []
    try:
        data = http("GET", p["base"] + "/models", key, timeout=12).get("data") or []
        for m in data:
            mid = m.get("id") if isinstance(m, dict) else str(m)
            if not mid or re.search(r"embed|whisper|tts|image|vision-only|moderation|rerank|guard|speech|audio|ocr", mid, re.I):
                continue
            if p.get("free_only"):
                price = (m.get("pricing") or {}) if isinstance(m, dict) else {}
                if not (str(mid).endswith(":free") or (price and str(price.get("prompt")) in ("0", "0.0") and str(price.get("completion")) in ("0", "0.0"))):
                    continue
            ids.append((mid, int(m.get("context_length") or m.get("context_window") or 0) if isinstance(m, dict) else 0))
    except Exception:
        ids = []

    def rank(item):
        mid, ctx = item
        for i, pat in enumerate(p["prefer"]):
            if re.search(pat, mid, re.I):
                return (i, -ctx)
        return (len(p["prefer"]) + 1, -ctx)
    ranked = [m for m, _ in sorted(ids, key=rank)]
    if p["prefer"]:                                               # keep only models that match a preference (the rest are usually unsuitable)
        good = [m for m in ranked if any(re.search(pt, m, re.I) for pt in p["prefer"])]
        ranked = good or ranked
    _models[name] = ranked[:3]
    return _models[name]


def strip_thinking(t):
    return re.sub(r"(?is)<think>.*?</think>", "", t or "").strip()


def _chat(p, model, system, user, max_tokens, temperature, http=_http):
    key = _key(p)
    hdr = {"HTTP-Referer": "https://github.com", "X-Title": "videobot"} if p["name"] == "openrouter" else {}
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "max_tokens": max_tokens, "temperature": temperature}
    r = http("POST", p["base"] + "/chat/completions", key, body, timeout=120, extra_headers=hdr)
    ch = (r.get("choices") or [{}])[0]
    txt = (ch.get("message") or {}).get("content") or ""
    if isinstance(txt, list):
        txt = "".join(x.get("text", "") for x in txt if isinstance(x, dict))
    txt = strip_thinking(txt)
    if not txt:
        raise HTTPFail(200, "empty answer")
    return txt


def complete(system, user, task="heavy", lang="en", max_tokens=2500, temperature=0.7, http=_http, gemini_fn=None, rng=random, log=print, sleep=time.sleep):
    """Ask every provider; if ALL of them are only busy, wait once for the limits to reset and go round again."""
    try:
        return _complete_once(system, user, task, lang, max_tokens, temperature, http, gemini_fn, rng, log)
    except LLMError as e:
        if "busy" not in str(e):
            raise
        log("    LLM: every provider is busy, waiting 45 s and trying again ...")
        sleep(45)
        _cool.clear()
        return _complete_once(system, user, task, lang, max_tokens, temperature, http, gemini_fn, rng, log)


def _complete_once(system, user, task, lang, max_tokens, temperature, http, gemini_fn, rng, log):
    """Ask the providers in priority order until one answers. Raises LLMError (no keys inside) when all fail."""
    tried = []
    plist = order(task, lang, rng)
    if not plist:
        raise LLMError("no LLM provider is configured (set at least one *_API_KEY secret)")
    for p in plist:
        name = p["name"]
        try:
            if p.get("kind") == "gemini":
                import avx_gemini
                txt = (gemini_fn or avx_gemini.complete)(system, user, max_tokens=max_tokens, temperature=temperature)
                LAST.update(provider="gemini", model="gemini")
                log(f"    LLM: gemini ({task}, {lang})")
                return txt
            models = discover(p, _key(p), http)
            if not models:
                tried.append(f"{name}: no model")
                continue
            for model in models[:2]:
                try:
                    txt = _chat(p, model, system, user, max_tokens, temperature, http)
                    LAST.update(provider=name, model=model)
                    log(f"    LLM: {name}/{model.split('/')[-1][:32]} ({task}, {lang})")
                    return txt
                except HTTPFail as e:
                    if e.code in (404, 400, 422):                  # this model is not available here: try the next one
                        tried.append(f"{name}/{model[:24]}: {e.code}")
                        continue
                    raise
            continue
        except HTTPFail as e:
            if e.code in (401, 403):
                _dead.add(name)
                tried.append(f"{name}: key refused")
            elif e.code == 429:
                _cool[name] = time.time() + 75
                tried.append(f"{name}: busy")
            else:
                _cool[name] = time.time() + 40
                tried.append(f"{name}: {e.code}")
        except Exception as e:                                       # timeouts, DNS, bad JSON, Gemini errors
            _cool[name] = time.time() + 40
            busy = getattr(e, "code", 0) == 429 or "429" in str(e)[:600]
            tried.append(f"{name}: {'busy' if busy else type(e).__name__}")
    raise LLMError("no provider answered (" + ", ".join(tried)[:400] + ")")


def reset():
    _cool.clear(); _dead.clear(); _models.clear(); LAST.update(provider=None, model=None)


def check(http=_http, gemini_fn=None, out=print):
    """Ping every configured provider once: OK / busy / key refused. Prints no keys."""
    ok = 0
    for p in PROVIDERS + extra_providers():
        if not _key(p):
            out(f"  -    {p['name']:11} no key set")
            continue
        try:
            if p.get("kind") == "gemini":
                import avx_gemini
                (gemini_fn or avx_gemini.complete)("Answer with one word.", "Say OK", max_tokens=200)
                model = "gemini"
            else:
                models = discover(p, _key(p), http)
                if not models:
                    out(f"  FAIL {p['name']:11} no usable model found (key wrong, or only paid models)")
                    continue
                model = models[0]
                _chat(p, model, "Answer with one word.", "Say OK", 200, 0, http)
            ok += 1
            out(f"  OK   {p['name']:11} {model}")
        except HTTPFail as e:
            out(f"  FAIL {p['name']:11} {'key refused' if e.code in (401, 403) else 'busy / limit used up' if e.code == 429 else 'HTTP ' + str(e.code)}")
        except Exception as e:
            out(f"  FAIL {p['name']:11} {type(e).__name__}")
    out(f"{ok} provider(s) working.")
    import avx_speech
    if avx_speech.enabled():
        try:
            avx_speech.speak("Hello, this is a voice test.", "en", avx_speech.voice_name("male", 1), 1, log=lambda *_: None)
            out("  OK   natural voice (Gemini speech)")
        except Exception as e:
            out(f"  FAIL natural voice: {str(e)[:200]}  (videos will use the classic voice)")
    return ok


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["check"]:
        sys.exit(0 if check() else 1)
    print(__doc__)
