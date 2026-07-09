"""
Second-tier LLM synthesis fallback — supports two connection modes,
auto-detected from which environment variables are set:

MODE 1 — Azure AI Foundry via an APIM gateway (this is what LTTS actually
provisions for the hackathon — see the screenshot: a custom gateway like
`https://apim-foundry-prod-b41sp.azure-api.net`, an `api-key` header
instead of `Authorization: Bearer`, and a deployment-based URL:

    {endpoint}/{api_path}/deployments/{deployment}/chat/completions?api-version={version}

Triggered automatically when AZURE_FOUNDRY_ENDPOINT is set.

MODE 2 — Standard public OpenAI API (api.openai.com, Bearer auth, model
name in the request body). Used automatically if AZURE_FOUNDRY_ENDPOINT is
NOT set but OPENAI_API_KEY is — e.g. if you're testing with a personal
OpenAI key instead of the org-provided gateway.

Fallback order for RCA synthesis (see mcp_server.py) and ARIA chat
(see chatbot.py) is: Gemini -> this module -> offline rule-based template.
Same reliability contract as gemini_client.py: every call captures full
diagnostics (HTTP status, error body) so a failure reason is visible in
the UI instead of only a server-side print(). Never raises — a bad key,
exhausted quota, wrong deployment name, or network failure here just means
the router tries the next provider (or the rule-based template).
"""
import os
import json
import time

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

# Shared key — works for either mode (it's the value that goes in the
# 'api-key' header for Azure Foundry, or the Bearer token for public OpenAI).
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()

# --- Azure AI Foundry / APIM gateway settings (Mode 1) ----------------------
AZURE_FOUNDRY_ENDPOINT = os.environ.get("AZURE_FOUNDRY_ENDPOINT", "").strip().rstrip("/")
AZURE_FOUNDRY_API_PATH = os.environ.get("AZURE_FOUNDRY_API_PATH", "").strip().strip("/")
AZURE_FOUNDRY_DEPLOYMENT = os.environ.get("AZURE_FOUNDRY_DEPLOYMENT", "").strip()
AZURE_FOUNDRY_API_VERSION = os.environ.get("AZURE_FOUNDRY_API_VERSION", "2024-12-01-preview").strip()

# --- Standard public OpenAI settings (Mode 2 — fallback if no gateway set) --
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_PUBLIC_URL = "https://api.openai.com/v1/chat/completions"

USE_AZURE_FOUNDRY = bool(AZURE_FOUNDRY_ENDPOINT)

# Diagnostic state — same pattern as gemini_client._last_status
_last_status = {
    "attempted": False,
    "ok": None,
    "error": None,
    "http_status": None,
    "when": None,
    "mode": "azure_foundry" if USE_AZURE_FOUNDRY else "public_openai",
}


def get_diagnostics():
    return dict(_last_status)


def _build_prompt(context: dict) -> str:
    return f"""You are an Engineering Intelligence root-cause analysis assistant for an
industrial motor-controller fleet. You MUST ground every statement ONLY in the
evidence provided below. Never invent ticket IDs, document IDs, or fix IDs that
are not listed. If evidence is thin, say so explicitly.

FIELD SYMPTOM REPORTED:
{context['symptom_query']}

INFERRED FAILURE MODE: {context['inferred_mode']} (confidence: {context['mode_confidence']})

SIMILAR HISTORICAL TICKETS:
{json.dumps(context['tickets'], indent=2)}

BOM SPEC CROSS-REFERENCE:
{json.dumps(context['bom'], indent=2)}

DESIGN DOCUMENT EVIDENCE:
{json.dumps(context['design_docs'], indent=2)}

VALIDATED PAST FIXES:
{json.dumps(context['fixes'], indent=2)}

Write a concise root-cause analysis report with these sections:
1. WHY IT FAILED (cite ticket IDs and design doc IDs)
2. HOW TO FIX IT NOW (cite the fix ID with the highest effectiveness score)
3. DESIGN RECOMMENDATION (what should change so this stops recurring, cite BOM/design doc IDs)

Keep it under 200 words total. Be direct and specific with numbers wherever the evidence provides them."""


def _build_url_and_headers():
    """Returns (url, headers, config_error). config_error is a human-readable
    string if required settings are missing for the detected mode, else None."""
    if USE_AZURE_FOUNDRY:
        if not OPENAI_API_KEY:
            return None, None, "AZURE_FOUNDRY_ENDPOINT is set but OPENAI_API_KEY (the api-key value) is missing."
        if not AZURE_FOUNDRY_API_PATH or not AZURE_FOUNDRY_DEPLOYMENT:
            return None, None, ("AZURE_FOUNDRY_ENDPOINT is set but AZURE_FOUNDRY_API_PATH and/or "
                                 "AZURE_FOUNDRY_DEPLOYMENT is missing — these are the "
                                 "'{api_path}/deployments/{deployment}' segments from your provided URL, "
                                 "e.g. api_path='gpt54', deployment='gpt-5.4'.")
        url = (f"{AZURE_FOUNDRY_ENDPOINT}/{AZURE_FOUNDRY_API_PATH}/deployments/"
               f"{AZURE_FOUNDRY_DEPLOYMENT}/chat/completions?api-version={AZURE_FOUNDRY_API_VERSION}")
        headers = {"api-key": OPENAI_API_KEY, "Content-Type": "application/json"}
        return url, headers, None
    else:
        if not OPENAI_API_KEY:
            return None, None, "No OPENAI_API_KEY set in environment."
        headers = {"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"}
        return OPENAI_PUBLIC_URL, headers, None


def _call_openai(messages, max_tokens=500, temperature=0.2):
    """Shared low-level call used by both RCA synthesis and ARIA chat.
    Returns (text, ok: bool). Works against either Azure AI Foundry (via the
    APIM gateway) or standard public OpenAI, whichever is configured."""
    if requests is None:
        _last_status.update(attempted=False, ok=False,
                             error="'requests' package not installed.",
                             http_status=None, when=time.time())
        return None, False

    url, headers, config_error = _build_url_and_headers()
    if config_error:
        _last_status.update(attempted=False, ok=False, error=config_error,
                             http_status=None, when=time.time())
        return None, False

    payload = {"messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if not USE_AZURE_FOUNDRY:
        # Azure Foundry's deployment is already the model selector (it's in the
        # URL) — public OpenAI needs the model named explicitly in the body.
        payload["model"] = OPENAI_MODEL

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=15)
        http_status = resp.status_code
        if not resp.ok:
            try:
                err_body = resp.json()
                err_msg = err_body.get("error", {}).get("message", resp.text[:300])
            except Exception:
                err_msg = resp.text[:300]
            print(f"[openai_client] HTTP {http_status} ({_last_status['mode']}) — falling back: {err_msg}")
            _last_status.update(attempted=True, ok=False, error=err_msg,
                                 http_status=http_status, when=time.time())
            return None, False

        data = resp.json()
        text = data["choices"][0]["message"]["content"]
        _last_status.update(attempted=True, ok=True, error=None,
                             http_status=http_status, when=time.time())
        return text.strip(), True
    except Exception as e:  # noqa: BLE001 — must never crash the RCA pipeline or chat
        print(f"[openai_client] Falling back ({_last_status['mode']}): {e}")
        _last_status.update(attempted=True, ok=False, error=str(e),
                             http_status=None, when=time.time())
        return None, False


def synthesize_with_openai(context: dict):
    """Returns (text, llm_used: bool) — mirrors gemini_client.synthesize_with_gemini's
    signature exactly, so mcp_server.py can chain them interchangeably."""
    prompt = _build_prompt(context)
    text, ok = _call_openai([{"role": "user", "content": prompt}], max_tokens=500, temperature=0.2)
    return (text, True) if ok else (None, False)


def synthesize_chat_with_openai(prompt: str):
    """Used by ARIA (backend/chatbot.py) as its second-tier fallback for
    conversational answers, mirroring the RCA synthesis fallback chain."""
    text, ok = _call_openai([{"role": "user", "content": prompt}], max_tokens=300, temperature=0.3)
    return (text, True) if ok else (None, False)
