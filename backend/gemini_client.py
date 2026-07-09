"""
Optional Gemini synthesis layer.

If GEMINI_API_KEY is set in the environment (see .env.example), the RCA
synthesis step calls Google's Gemini API to produce a richer, natural-language
root-cause narrative — strictly grounded in the retrieved tool context (a
grounding instruction is baked into the prompt to suppress hallucination).

If no key is set, or the network call fails for any reason, the system falls
back to a deterministic rule-based synthesis template so the demo NEVER
breaks mid-pitch. This mirrors the "works fully without an API key" design
goal from the original project brief.
"""
import os
import json

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

# Diagnostic state — lets the UI show *why* it fell back instead of forcing you
# to go hunting through the server terminal for the print() line.
_last_status = {
    "attempted": False,
    "ok": None,
    "error": None,
    "http_status": None,
    "when": None,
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


def synthesize_with_gemini(context: dict):
    """Returns (text, llm_used: bool). Always records diagnostics in
    _last_status, queryable via get_diagnostics() / GET /api/gemini_status,
    so a failure reason is visible in the UI instead of only a server-side
    print()."""
    import time

    if not GEMINI_API_KEY:
        _last_status.update(attempted=False, ok=False,
                             error="No GEMINI_API_KEY set in environment.",
                             http_status=None, when=time.time())
        return None, False
    if requests is None:
        _last_status.update(attempted=False, ok=False,
                             error="'requests' package not installed.",
                             http_status=None, when=time.time())
        return None, False

    prompt = _build_prompt(context)
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 500},
    }
    try:
        resp = requests.post(
            f"{GEMINI_URL}?key={GEMINI_API_KEY}",
            json=payload,
            timeout=12,
        )
        http_status = resp.status_code
        if not resp.ok:
            # Surface the API's actual error body — this is almost always
            # the fastest way to know what's wrong (bad key, wrong model
            # name, quota exceeded, region blocked, etc.)
            try:
                err_body = resp.json()
                err_msg = err_body.get("error", {}).get("message", resp.text[:300])
            except Exception:
                err_msg = resp.text[:300]
            print(f"[gemini_client] HTTP {http_status} — falling back to rule-based synthesis: {err_msg}")
            _last_status.update(attempted=True, ok=False, error=err_msg,
                                 http_status=http_status, when=time.time())
            return None, False

        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        _last_status.update(attempted=True, ok=True, error=None,
                             http_status=http_status, when=time.time())
        return text.strip(), True
    except Exception as e:  # noqa: BLE001 — demo must never crash on network/API issues
        print(f"[gemini_client] Falling back to rule-based synthesis: {e}")
        _last_status.update(attempted=True, ok=False, error=str(e),
                             http_status=None, when=time.time())
        return None, False


def synthesize_rule_based(context: dict) -> str:
    """Deterministic, fully-offline synthesis. No API key required."""
    tickets = context["tickets"]
    bom = context["bom"]
    docs = context["design_docs"]
    fixes = context["fixes"]
    mode = context["inferred_mode"]

    ticket_ids = ", ".join(t["ticket_id"] for t in tickets[:3]) if tickets else "no close matches"
    n_similar = len(tickets)

    why = (
        f"WHY IT FAILED: {n_similar} historical tickets ({ticket_ids}) show the same "
        f"'{mode}' failure signature. "
    )
    if docs:
        top_doc = docs[0]
        why += f"Design doc {top_doc['doc_id']} ({top_doc['title']}) attributes this to: {top_doc['content'][:220]}..."
    else:
        why += "No matching design documentation was found — this may be a novel failure mode."

    if fixes:
        best_fix = max(fixes, key=lambda f: f["effectiveness_score"])
        how = (
            f"\n\nHOW TO FIX IT NOW: Apply {best_fix['fix_id']} "
            f"(field-proven {int(best_fix['effectiveness_score']*100)}% effective): "
            f"{best_fix['fix_description']}"
        )
    else:
        how = "\n\nHOW TO FIX IT NOW: No validated past fix on file — escalate to design engineering."

    if bom:
        b = bom[0]
        design_rec = (
            f"\n\nDESIGN RECOMMENDATION: Component {b['component_id']} ({b['component_name']}, "
            f"{b['current_revision']}) should be updated per the linked design guideline to prevent "
            f"recurrence across the fleet. Supplier: {b['supplier']}."
        )
    else:
        design_rec = "\n\nDESIGN RECOMMENDATION: Escalate to design review — no BOM cross-reference found."

    return why + how + design_rec
