# EI-Nexus — Judge Q&A Cheat Sheet
### For any team member fielding questions when the lead presenter isn't at the table

Keep answers to 2-3 sentences. If a judge wants more depth, offer to show them live in the app rather than talking longer.

---

## Technical credibility

**"Is this actually using MCP, or is it just an API wrapper calling functions?"**
> Both, by design. The web demo uses a lightweight in-process orchestrator so it runs with zero setup — but `mcp_stdio_server.py` exposes the exact same 4 tools over the real MCP SDK, connectable to Claude Desktop or any MCP client. Happy to show you the file.

**"Is the AI actually doing anything, or is this scripted?"**
> The anomaly detection, retrieval, and threshold-tightening are all real computation on live state — nothing is pre-recorded. The only genuinely optional AI call is Gemini for nicer prose in the final report; if that's off, a deterministic rule-based template runs instead. Ask us to run it twice — you'll see different retrieved evidence depending on which fault you inject.

**"Why TF-IDF instead of embeddings / a real vector database?"**
> At this corpus size (60 tickets, 6 design docs), TF-IDF is fully transparent, needs zero external services, and every retrieval score is explainable in one sentence. The retriever sits behind a `search(query, top_k)` interface — swapping in FAISS/Chroma + embeddings at fleet scale is a drop-in change, not a rewrite. It's on our 30-day roadmap.

**"Why not a trained ML model for anomaly detection?"**
> Explainability over black-box confidence at this stage — a rule-threshold plus rolling z-score can be justified to an engineer in one sentence. It's a deliberate architecture choice, not a limitation; swapping in an IsolationForest later doesn't change anything else in the pipeline.

**"How do you know the RAG retrieval is actually good?"**
> We run a held-out set of 12 paraphrased queries (deliberately worded differently than the seed tickets) through both our retriever and a naive keyword-search baseline. Current numbers: 100% precision@1 for us vs. 83% for the baseline — computed live, not hardcoded. It's on the dashboard's Evaluation Metrics panel.

**"What happens if the demo breaks / wifi drops?"**
> Everything runs locally — there's no cloud dependency except the optional Gemini call, which has a deterministic offline fallback. We stress-tested concurrency for 75 seconds straight and fixed a real bug we found in the process (ask us about the false-positive story — it's a good one).

---

## Business / impact credibility

**"Is that ROI number real or made up?"**
> It's computed live from whatever incidents were actually resolved in this session — not a hardcoded slide number. The assumptions (downtime cost/hour, engineer loaded cost) are stated openly in the panel and adjustable in one file, `backend/metrics.py`.

**"How is this different from [any other predictive maintenance tool]?"**
> Most stop at "here's a live sensor reading." We close the loop: the agent applies the fix itself, confirms it worked, and tightens its own detection threshold afterward — across a fleet of assets concurrently, not one demo machine. Ask to see two incidents resolve on different assets at the same time.

**"Is this production-ready?"**
> Honestly: Stage 1 (what you're looking at) is real and useful today for a single-plant pilot — offline-first, zero cloud account needed. Stages 2-3 (containerized cloud pilot, then Kubernetes fleet-scale) are credible next steps we've scoped, not built yet. We'd rather be honest about that than overclaim.

**"What's your business model / who pays for this?"**
> This is an engineering-intelligence platform for industrial plants — the natural model is per-plant or per-asset licensing, similar to existing CMMS/predictive-maintenance tooling, but positioned as an autonomous agent layer on top rather than a dashboard replacement.

---

## Team / process credibility

**"How did you actually build this in the hackathon window?"**
> Point them at the sprint board — it's not a mockup, it's our real sprint history: Sprint 0 through Sprint 4, 27 tracked tasks, 17 done. Each sprint ended with something demoable, not a half-built feature.

**"What was the hardest part?"**
> The autonomous concurrency stress test caught a real bug — the statistical detector could false-trigger on pure noise for an untouched asset, and because there was no real fault, the agent would "resolve" it instantly and silently pad our own ROI numbers. We root-caused it, fixed it two ways, and reran the test clean. It's documented in the Testing Plan slide and the design doc.

**"What would you do with another week?"**
> Real vector DB + embeddings for retrieval at scale, and a genuine multi-plant fleet view instead of 4 simulated assets. Both are scoped in the 30/60-day roadmap, not vague ideas.

---

## If you genuinely don't know the answer

> "Good question — I don't want to guess. Let me get [teammate] / follow up with you after this round." Judges respect this far more than a confident wrong answer, and it's true for any team member who wasn't hands-on with that specific part.
