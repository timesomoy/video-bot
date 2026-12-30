"""LLM router: provider order per task/language, discovery, failover, cooldown, key handling. Mocked HTTP, no network."""
import os, sys, random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import avx_llm as L

KEYS = ["GEMINI_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY", "OPENROUTER_API_KEY", "OVH_API_KEY", "MODELSCOPE_API_KEY", "KILO_API_KEY", "REQUESTY_API_KEY", "COHERE_API_KEY", "KADO_API_KEY", "CHEAPLLM_API_KEY", "GOOGLE_API_KEY", "AUTOVIDEO_AI_KEY", "LLM_EXTRA"]
def clean():
    for k in KEYS: os.environ.pop(k, None)
    for k in list(os.environ):
        if k.endswith("_MODEL"): os.environ.pop(k)
    L.reset()
clean()
assert not L.configured()
try:
    L.complete("s", "u"); raise SystemExit("should fail")
except L.LLMError as e:
    assert "no LLM provider" in str(e)

for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY", "OPENROUTER_API_KEY", "KADO_API_KEY"):
    os.environ[k] = "SECRET-" + k
rng = random.Random(1)
names = lambda task, lang: [p["name"] for p in L.order(task, lang, rng)]
heavy_en = names("heavy", "en"); assert set(heavy_en[:3]) == {"groq", "zai", "gemini"} and heavy_en[-1] == "kado", heavy_en     # Gemini is not forced first for English
assert names("heavy", "bn")[0] == "gemini" and names("heavy", "hi")[0] == "gemini"                                                   # Bangla/Hindi: Gemini first
light = names("light", "en"); assert light[0] == "groq" and light.index("gemini") > light.index("openrouter") and light[-1] == "kado", light  # small jobs spare Gemini

def make_http(script):
    calls = []
    def http(method, url, key, body=None, timeout=60, extra_headers=None):
        calls.append((method, url, body["model"] if body else None))
        assert key.startswith("SECRET-")
        return script(method, url, key, body)
    http.calls = calls
    return http

models = {"data": [{"id": "whisper-large-v3"}, {"id": "llama-3.1-8b-instant"}, {"id": "openai/gpt-oss-120b", "context_length": 131072}, {"id": "llama-3.3-70b-versatile"}]}
def ok_groq(method, url, key, body):
    if url.endswith("/models"): return models
    return {"choices": [{"message": {"content": "<think>hmm</think>Hello from groq"}}]}
h = make_http(ok_groq)
txt = L.complete("s", "u", "heavy", "en", http=h, rng=random.Random(2), log=lambda *_: None)
assert "Hello" in txt and "think" not in txt
used = [c for c in h.calls if c[0] == "POST"]
assert used and used[0][2] in ("openai/gpt-oss-120b",), used            # discovery picked the preferred model (and skipped whisper/8b)
assert L.LAST["provider"] in ("groq", "zai"), L.LAST                    # a non-Gemini provider answered an English job

# failover: first provider busy (429) -> cooled down -> next answers; refused key (401) -> dead for the run
L.reset()
def script(method, url, key, body):
    if url.endswith("/models") and "openrouter" in url: return {"data": [{"id": "openai/gpt-oss-120b:free"}]}
    if url.endswith("/models"): return {"data": [{"id": "glm-4.5-flash"}, {"id": "openai/gpt-oss-120b"}]}
    if "groq" in url: raise L.HTTPFail(429, "rate limit")
    if "z.ai" in url: raise L.HTTPFail(401, "bad key")
    if "openrouter" in url: return {"choices": [{"message": {"content": "from openrouter"}}]}
    raise L.HTTPFail(500, "boom")
def gem(system, user, max_tokens=0, temperature=0): raise RuntimeError("gemini busy " + os.environ["GEMINI_API_KEY"])
h2 = make_http(script)
r = L.complete("s", "u", "heavy", "en", http=h2, gemini_fn=gem, rng=random.Random(3), log=lambda *_: None)
assert r == "from openrouter" and L.LAST["provider"] == "openrouter"
assert "zai" in L._dead and L._cool.get("groq", 0) > 0 and L._cool.get("gemini", 0) > 0
# OpenRouter only uses free models
L.reset(); os.environ["OPENROUTER_API_KEY"] = "SECRET-OR"
or_models = {"data": [{"id": "anthropic/claude-x", "pricing": {"prompt": "0.003", "completion": "0.015"}}, {"id": "meta-llama/llama-3.3-70b-instruct:free", "pricing": {"prompt": "0", "completion": "0"}}]}
p = [x for x in L.PROVIDERS if x["name"] == "openrouter"][0]
assert L.discover(p, "k", lambda *a, **k: or_models) == ["meta-llama/llama-3.3-70b-instruct:free"]
# everything failing -> one clear error, no keys inside it
L.reset()
for k in ("GROQ_API_KEY", "ZAI_API_KEY", "OPENROUTER_API_KEY", "KADO_API_KEY"): os.environ[k] = "SECRET-" + k
def fail_all(method, url, key, body):
    if url.endswith("/models"): return {"data": [{"id": "gpt-oss-120b"}, {"id": "glm-4.5-flash"}]}
    raise L.HTTPFail(503, "down SECRET-GROQ_API_KEY")
try:
    L.complete("s", "u", "heavy", "en", http=make_http(fail_all), gemini_fn=gem, rng=random.Random(4), log=lambda *_: None); raise SystemExit("should fail")
except L.LLMError as e:
    assert "SECRET" not in str(e), str(e)
# a forced model and extra providers
L.reset(); os.environ["GROQ_MODEL"] = "my/forced-model"
assert L.discover([x for x in L.PROVIDERS if x["name"] == "groq"][0], "k", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no call"))) == ["my/forced-model"]
os.environ["LLM_EXTRA"] = '[{"name":"mine","base":"https://x.example/v1","key_env":"MINE_KEY","model":"m1"}]'; os.environ["MINE_KEY"] = "SECRET-MINE"
assert any(p["name"] == "mine" for p in L.available())
clean()
print("llm router tests OK")
