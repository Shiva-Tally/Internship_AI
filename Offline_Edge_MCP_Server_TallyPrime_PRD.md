# Product Requirements Document

# Offline Edge MCP Server for TallyPrime NLP Queries
### A Secure, Fully-Offline Natural-Language Bridge Between a Local LLM and TallyPrime

**Prepared for:** Tally Solutions Pvt. Ltd.
**Document Owner:** Shivashish — Intern, Tally Solutions Pvt. Ltd. (PES University, B.Tech, 2023–27)
**Status:** Draft v0.2 — For Internal Review
**Date:** July 9, 2026
**Classification:** Internal / Confidential — Independent Desktop Research Project
**Related Work:** Builds on existing internship deliverables — Python-based Tally XML/HTTP query scripts (ledgers, ledger details, vouchers) against local TallyPrime instances on ports 9000 and 9001.

> **Revision note (v0.2):** This revision replaces the fixed intent-classifier design from v0.1 with a **local LLM that generates Tally XML/JSON queries directly**, and removes the ~1 GB combined-RAM constraint. See Section 15.3 for the full change log.

---

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Problem Statement & Background](#2-problem-statement--background)
3. [Goals & Non-Goals](#3-goals--non-goals)
4. [Target Users & Use Cases](#4-target-users--use-cases)
5. [Scope](#5-scope)
6. [System Architecture](#6-system-architecture)
7. [Guarded Query Surface (Allow-List & Validation)](#7-guarded-query-surface-allow-list--validation)
8. [Security & Privacy Model](#8-security--privacy-model)
9. [Deployment Architecture: Windows Background Service](#9-deployment-architecture-windows-background-service)
10. [Technical Challenges & Mitigations](#10-technical-challenges--mitigations)
11. [Success Criteria & Acceptance Metrics](#11-success-criteria--acceptance-metrics)
12. [Testing & Validation Plan](#12-testing--validation-plan)
13. [Risks & Assumptions](#13-risks--assumptions)
14. [Phased Roadmap](#14-phased-roadmap)
15. [Appendix](#15-appendix)

---

## 1. Executive Summary

Finance teams and MSME business owners who run TallyPrime need fast, natural-language access to routine data — cash balances, stock summaries, outstanding receivables — without sending sensitive financial data to a cloud LLM and without losing functionality when the internet is down. This PRD defines a local, offline Model Context Protocol (MCP) server that sits on the same Windows machine as TallyPrime, and uses a **local, on-device LLM to generate TallyPrime's native XML/JSON request directly from a plain-English question**, with zero data leaving the machine.

The system is scoped as an independent desktop research project undertaken during the internship, extending the existing Python-based XML/HTTP query scripts already built against local TallyPrime instances (ledgers, ledger details, vouchers, running on ports 9000 and 9001) into a standardized, reusable MCP interface with a generative, offline natural-language front end.

Three technical challenges anchor the design: (1) running a background Windows daemon that TallyPrime and antivirus software both trust, (2) building resilient bi-directional XML communication over Tally's local port, and (3) making a **generative** local LLM produce reliably correct, safe, read-only Tally requests — since an LLM, unlike a fixed classifier, can in principle emit anything, so the design leans on grammar-constrained decoding and a strict validation layer rather than a small, hand-enumerated intent list. Section 6 (System Architecture) and Section 10 (Technical Challenges & Mitigations) address each in detail.

There is no fixed RAM ceiling for the NLP layer in this revision. The design instead documents **hardware tiers** (Section 9.2) so the same architecture scales from a lean 3B-class model on a modest laptop up to a stronger 7–8B-class model where more RAM/GPU is available, trading resource use for generation quality and the ability to handle more complex, compound, or unusually phrased questions than a fixed intent taxonomy could.

### 1.1 At a Glance

| Dimension | Decision |
|---|---|
| **Deployment** | Single Windows desktop/laptop, co-located with TallyPrime. No server, no cloud dependency. |
| **Transport** | MCP over stdio (local subprocess) as the primary transport; optional local-loopback (127.0.0.1) Streamable HTTP for multi-client/UI scenarios — never exposed beyond localhost. |
| **Tally link** | HTTP POST/GET to TallyPrime's local XML port (default 9000, configurable per company — e.g. 9000/9001 as already used in current scripts), with a native-JSON path available for TallyPrime 7.0+. |
| **Query generation** | A local, quantized generative LLM (3B–8B parameter class) produces the Tally XML/JSON request directly, under **grammar-constrained decoding** so the output is always syntactically valid against a predefined schema — not a fixed intent classifier. |
| **Safety net** | Every LLM-generated request passes through a guardrail layer (schema validation, read-only allow-list, Chart-of-Accounts existence check) *before* it is ever sent to TallyPrime. |
| **Resource footprint** | No fixed RAM cap (v0.1's ~1 GB target is removed). Documented hardware tiers instead — see Section 9.2. |
| **Scope (v1)** | Read-only queries — ledgers, trial balance, stock summary, day book, outstanding, GST summary. Voucher creation/write-back is explicitly out of scope for v1 (Section 5.2). |
| **Stretch goal** | Auto-launch TallyPrime and load a specified company profile when the app is closed (Section 9.4). |

---

## 2. Problem Statement & Background

Business owners and IT admins currently reach financial answers only by opening TallyPrime's desktop UI and manually navigating reports. Two workarounds are common today, and both have costs:

- **Manual navigation in TallyPrime** — accurate, but slow, and requires the user to know where a figure lives in Tally's menu tree.
- **Routing natural-language questions to a cloud LLM** — fast for the user, but it means sensitive ledger, party, and voucher data must be sent off the machine, the assistant is unavailable offline, and per-query cloud inference is wasteful for what is usually a simple, deterministic lookup ("What's my cash balance today?").

A local bridge that understands plain English and talks directly to TallyPrime's own data interfaces removes both costs: answers stay on-device, the system works with every network adapter disabled, and questions — including compound or unusually phrased ones — are resolved without a network round-trip.

### 2.1 Why a Generative Local LLM, Not Just a Classifier

A fixed intent-classifier design (v0.1 of this PRD) is fast and predictable, but it can only answer the exact set of questions it was trained to recognize — a user who asks "How much did we spend on freight last quarter compared to the one before?" falls outside a small, hand-enumerated intent list. A local LLM that **generates the Tally query itself**, constrained to always emit syntactically valid, schema-conformant output, trades a small amount of latency and resource use for the ability to compose novel filters, date ranges, and report combinations it was never explicitly programmed for — while the guardrail layer (Section 7) keeps it strictly read-only and grounded in the real Chart of Accounts.

### 2.2 Why Now

TallyPrime has matured its own machine-readable interfaces — the long-standing local XML port and, from TallyPrime 7.0 onward, a native JSON request/response structure. In parallel, local LLM tooling has matured to the point where **grammar-constrained decoding** (e.g. GBNF grammars in llama.cpp, or JSON-Schema-to-grammar conversion) can guarantee that a generative model's output is always syntactically valid — eliminating the traditional "the LLM might just say anything" risk for structured-output tasks like this one. The Model Context Protocol has also stabilized a standard way to expose local tools to an NLP/agent front end over stdio, which is the natural fit for a same-machine, no-network deployment. These trends converge to make a generative, fully local design realistic now.

### 2.3 Relationship to Existing Internship Work

This project builds directly on work already completed during the internship: Python scripts that query TallyPrime ledgers, ledger details, and vouchers via XML/HTTP against two company instances on local ports 9000 and 9001, including debugging of TDL report structure, HTML-entity decoding, boolean field handling, and performance issues from large date-range scans. That code becomes the foundation of the Tally XML/JSON Connector component described in Section 6.4 — this PRD formalizes it into a reusable MCP layer and adds the local LLM query-generation front end on top.

---

## 3. Goals & Non-Goals

### 3.1 Goals

1. Provide a local MCP server that any MCP-compatible NLP client can connect to over stdio (or local-loopback HTTP) to query live TallyPrime data.
2. Use a local, generative LLM to translate plain-English financial questions directly into correct, executable TallyPrime XML/JSON requests, entirely offline.
3. Guarantee, via grammar-constrained decoding and a post-generation validation layer, that every request actually sent to TallyPrime is schema-valid, read-only, and references real entities in the company's Chart of Accounts.
4. Operate reliably with all network adapters disabled — no dependency on any cloud call, model download, or telemetry ping at query time. **The LLM's weights must be fully resident on-device before offline operation; there is no runtime fetch.**
5. Document clear hardware tiers so the system is usable across a realistic range of MSME desktop hardware, from CPU-only laptops to machines with more RAM or a discrete GPU, without hard-coding a single resource ceiling.
6. Fail safely and legibly — connection errors, malformed XML, and low-confidence or rejected generations should produce clear, recoverable feedback rather than silent wrong answers or crashes.
7. Lay groundwork that a production team at Tally Solutions could pick up and harden further (packaging, signing, telemetry-opt-in, multi-company support).

### 3.2 Non-Goals (v1)

- Voucher creation, ledger edits, or any write operation against TallyPrime. v1 is strictly read-only; write support is a distinct, higher-risk future phase requiring its own approval, confirmation UX, and audit trail design.
- Multi-user / multi-seat concurrent access to the same TallyPrime instance.
- Cloud fallback or hybrid local/cloud routing of queries — the entire pipeline must work with no network path available.
- Non-Windows platforms. TallyPrime's primary desktop deployment is Windows; macOS/Linux are out of scope.
- Support for the legacy Tally.ERP 9 XML dialect beyond what is trivially compatible with TallyPrime's schema.
- A polished end-user chat UI. This PRD scopes the MCP server and LLM query-generation layer; the calling client (chat window, voice assistant, etc.) is assumed to exist or be built separately.
- **Unconstrained/free-form LLM output.** The LLM never sends raw text to TallyPrime — every generation is grammar-constrained and passes the guardrail layer in Section 7 first.

---

## 4. Target Users & Use Cases

### 4.1 Personas

| Persona | Needs | Success looks like |
|---|---|---|
| **MSME Business Owner** | Quick answers ("What's my bank balance?", "Who owes me money?") without learning Tally's menu structure. | Gets a correct answer in seconds, in plain language, without opening a report screen. |
| **IT Admin / Tally Implementation Partner** | A dependable, auditable local service that doesn't destabilize the desktop, trigger AV quarantine, or open a network hole. | Installs once, sees predictable resource use for the chosen hardware tier, can inspect logs, trusts it won't write data or emit unsafe requests. |
| **Accountant / Finance Staff** | Fast lookups (trial balance, stock summary, day book) and occasional *ad hoc, multi-part* questions during data entry without breaking focus. | High accuracy so the answer matches what they'd get navigating Tally manually — including for questions that don't fit a fixed template. |

### 4.2 Representative Queries (v1 read-only scope)

- "What's the closing balance of HDFC Bank as of today?"
- "Show me the trial balance for this month."
- "How much stock of Item X do we have in the Bangalore godown?"
- "Which parties owe us more than ₹50,000?"
- "What were yesterday's sales vouchers?"
- "What's our GST liability for this quarter?"
- *Compound/novel phrasing the generative approach specifically targets:* "Compare our purchase spend this quarter against last quarter, broken down by supplier." / "List all outstanding receivables over 60 days old for parties in Karnataka." — these combine filters and report types in ways a fixed intent list would need to anticipate individually; a constrained-generation LLM can compose the corresponding request from the allow-listed building blocks in Section 7.

---

## 5. Scope

### 5.1 In Scope — v1

- Local MCP server (stdio primary transport; optional loopback-only Streamable HTTP) that hosts and orchestrates the local LLM inference runtime.
- Local LLM Query-Generation Engine: a quantized generative model that produces Tally XML/JSON requests under grammar-constrained decoding, grounded in a live Chart-of-Accounts context.
- Guardrail & Validation Layer: schema validation, read-only allow-list enforcement, and entity-existence checking, sitting between the LLM and the connector (Section 7).
- Tally XML/JSON Connector: builds/forwards validated request envelopes, posts to the local port, parses and normalizes the response, handles timeouts/retries.
- Detection of an actively running TallyPrime instance and the company/companies currently loaded (including the existing two-company, two-port setup).
- Structured error handling for connection failures, XML/JSON malformation, and rejected/low-confidence generations (clarify-don't-guess fallback).
- Local audit logging of queries, generated requests, and responses (on-disk, never transmitted).
- Packaging as a Windows background service/daemon, sized to a documented hardware tier (Section 9.2).

### 5.2 Explicitly Out of Scope — v1

- Any write/create/alter operation in Tally (vouchers, masters, ledgers) — enforced at the guardrail layer regardless of what the LLM generates.
- Cloud LLM fallback for queries the local model can't parse — v1 must degrade to "I didn't understand that" rather than call out to a network service.
- Automatic switching between companies without explicit user disambiguation.
- End-user-facing chat/voice interface (assumed external).

### 5.3 Stretch Goal

If TallyPrime is not currently running, the system should be able to launch it and load a specific company profile programmatically. This remains a stretch goal because TallyPrime does not publish a fully documented, stable command-line interface for unattended company loading; the approach (subprocess launch + configuration-driven default company + polling the XML port until it responds) needs to be prototyped and validated against the specific TallyPrime release in use. See Section 9.4 and Section 13 (Risks).

---

## 6. System Architecture

The system is composed of four cooperating components that all run locally on the same Windows machine as TallyPrime, wrapped in a single background service.

```
 User (NL query, e.g. "who owes us more than 50k?")
        |
        v
 +------------------------------------------------------------------+
 |  Local Background Service (Windows, auto-starts, no network)     |
 |                                                                    |
 |  +--------------------------------------------------------+      |
 |  |  MCP Server (stdio / loopback-only, 127.0.0.1)          |      |
 |  |   - receives NL query from the calling client            |      |
 |  |   - assembles the LLM prompt (grammar + few-shot +       |      |
 |  |     live Chart-of-Accounts context)                       |      |
 |  +--------------------------------------------------------+      |
 |                          |                                        |
 |                          v                                        |
 |  +--------------------------------------------------------+      |
 |  |  Local LLM Query-Generation Engine                       |      |
 |  |   - quantized 3B-8B model (llama.cpp / Ollama runtime)   |      |
 |  |   - GBNF / JSON-Schema grammar-constrained decoding       |      |
 |  |   - emits a Tally XML or native-JSON request               |      |
 |  +--------------------------------------------------------+      |
 |                          |                                        |
 |                          v                                        |
 |  +--------------------------------------------------------+      |
 |  |  Guardrail & Validation Layer                             |      |
 |  |   - schema/structure validation                            |      |
 |  |   - read-only allow-list check (Section 7)                 |      |
 |  |   - Chart-of-Accounts entity-existence check                |      |
 |  |   -> rejects / requests clarification if any check fails    |      |
 |  +--------------------------------------------------------+      |
 |                          | (only validated requests pass)        |
 |                          v                                        |
 |  +--------------------------------------------------------+      |
 |  |  Tally XML/JSON Connector                                  |      |
 |  |   - envelope forwarding, timeout/retry, response cache      |      |
 |  +--------------------------------------------------------+      |
 |                          |                                        |
 |  Local audit log & CoA metadata cache (on-disk, no cloud sync)   |
 +--------------------------|-----------------------------------------+
                             v
                    TallyPrime (local XML/JSON port,
                       e.g. 9000 / 9001 per company)
```

### 6.0 Request Lifecycle (happy path)

1. The calling client (chat UI, voice assistant, or any MCP host) sends the user's natural-language question to the local MCP server.
2. The MCP server assembles a prompt for the local LLM: the grammar/schema definition, a small set of few-shot examples (question → correct XML/JSON), and a retrieved snippet of the most relevant Chart-of-Accounts entries (top-k fuzzy or embedding match on ledger/party/item names) so the model grounds its output in real entity names rather than inventing them.
3. The LLM generates the Tally request under **grammar-constrained decoding** — the decoding process only allows tokens that keep the output within the predefined schema, so syntax errors are structurally impossible.
4. The Guardrail & Validation Layer checks the generated request against the read-only allow-list (Section 7) and confirms every referenced ledger/party/item name actually exists in the cached Chart of Accounts. Anything that fails either check is rejected before it ever reaches Tally.
5. If validation passes, the Tally XML/JSON Connector forwards the request to the company's local port, parses the response (entity decoding, boolean normalization, pagination for large date ranges), and returns a structured result to the calling client.
6. Every query, its generated request, and the outcome (executed / rejected / clarification-requested) is logged locally for audit and accuracy-tracking purposes.
7. If validation fails, or the connector reports a Tally-side error, the server returns a clarification request or a typed error rather than silently guessing or retrying with unconstrained output.

### 6.1 Local MCP Server

The MCP server is the contract boundary between the calling client and the rest of the pipeline. It owns the LLM runtime lifecycle (load, keep-warm, unload) and the prompt-assembly logic, and it is the only component with a network-facing transport.

- **Transport:** stdio is the default and recommended transport, matching MCP's own guidance that local, same-machine servers should prefer stdio. An optional Streamable HTTP transport, bound strictly to 127.0.0.1, is available for scenarios where the calling client cannot spawn a subprocess; it is never exposed on 0.0.0.0, and every request's Origin header is validated to prevent DNS-rebinding-style attacks, per current MCP transport guidance.
- **Prompt assembly:** builds the grammar-constrained prompt described in Section 6.2, including the live Chart-of-Accounts retrieval step.
- **Session handling:** a short-lived local session token is issued to the connecting client at startup so that, even on loopback HTTP, only the intended local process can trigger LLM inference and Tally queries.

### 6.2 Local LLM Query-Generation Engine

This is the core change from v0.1: instead of a fixed intent classifier mapping to a small set of pre-built templates, a generative LLM composes the Tally request itself, constrained so it cannot produce anything outside a predefined, read-only schema.

- **Model class:** a quantized, instruction-tuned local model in the **3B–8B parameter range**, run via a local inference runtime such as llama.cpp or Ollama. Reasonable candidates as of 2026 include Qwen3's smaller dense checkpoints (strong native tool-calling behavior), Phi-4-mini, Llama 3.1/3.2, and Gemma 3/4 — the exact choice is a Phase 0 benchmarking decision (Section 14), traded off against the hardware tier the deployment targets (Section 9.2).
- **Grammar-constrained decoding:** the model's output is restricted, token-by-token, to a GBNF grammar (or an equivalent JSON-Schema-derived grammar) describing the exact shape of a valid, read-only Tally request — which `TALLYREQUEST`/report values are allowed, which fields each report type accepts, and their types. This makes syntactically invalid output structurally impossible, independent of how the guardrail layer (Section 7) further restricts *content*.
- **Chart-of-Accounts grounding:** rather than a separate fuzzy-matching module bolted onto a classifier, entity grounding is done via lightweight retrieval — a fast fuzzy/embedding lookup over the cached ledger/group/stock-item list — whose top matches are inserted directly into the LLM's prompt context, so the model is generating with the real names in front of it rather than recalling them from training data.
- **Confidence & clarification:** the engine can use self-consistency (sampling more than one generation and checking agreement), a self-reported confidence score, or simply "does the guardrail layer accept this on the first attempt" as a signal for when to ask the user a clarifying question instead of executing a best-guess request.
- **No fixed RAM ceiling:** per this revision, the model size is chosen per hardware tier (Section 9.2) rather than against a hard combined-footprint target. Larger models generally generate more accurate, better-grounded requests for complex/compound questions, at the cost of memory and latency — that trade-off is made explicit and configurable rather than fixed at 1 GB.

### 6.3 Why This Is Safe Despite Being Generative

Handing query construction to a generative model naturally raises the question "what stops it from doing something wrong?" Three independent layers answer that, and all three must pass before anything reaches TallyPrime:

1. **Grammar-constrained decoding** — the model is *incapable* of emitting a token sequence outside the defined read-only request grammar; this is enforced during generation, not after.
2. **Allow-list validation** (Section 7) — even within the grammar, the request's report/collection type and requested fields are checked against an explicit allow-list of read-only operations, independently of the LLM.
3. **Entity-existence checking** — every ledger/party/item name in the generated request must resolve to a real entry in the cached Chart of Accounts, or the request is rejected rather than sent with a possibly-hallucinated name.

### 6.4 Tally XML/JSON Connector

This component formalizes the XML/HTTP query logic already built and debugged during the internship (ledger, ledger-detail, and voucher queries against TallyPrime on ports 9000/9001) into a reusable module that now receives **already-validated** requests from the guardrail layer rather than fixed-template output.

- **Request forwarding:** takes the validated ENVELOPE/HEADER/BODY XML (or native JSON on TallyPrime 7.0+, using `SVExportInPlainFormat` / the Plain JSON report attribute) and posts it to the correct company port.
- **Response parsing:** decodes HTML entities, normalizes Tally's boolean and date representations, and paginates/streams large date-range reports rather than materializing them entirely in memory — directly addressing the performance issue already observed with large date-range scans.
- **Connection & error handling:** detects whether TallyPrime is listening on the configured port, applies bounded timeouts, retries transient failures with backoff, and surfaces XML-syntax or schema errors as typed, actionable errors.
- **Multi-company awareness:** since the current setup already runs two companies on separate local ports (9000 and 9001), the connector treats "company" as a first-class routing key, and every query requires an explicit company selection (or a configured default).

---

## 7. Guarded Query Surface (Allow-List & Validation)

Because the LLM can, in principle, be asked to generate anything, the system's safety does **not** rely on trusting the model — it relies on an explicit, independently-enforced allow-list that every generated request is checked against before execution.

| Allowed report / collection type | Purpose | Typical parameters |
|---|---|---|
| **Ledger Vouchers / Ledger Balance** | Closing/opening balance and transaction history for a named ledger. | company, ledger_name, date range |
| **List of Accounts** | Chart-of-Accounts listing, used both as a direct query and for grounding. | company, group_filter (optional) |
| **Trial Balance** | Trial balance for a period. | company, period_start, period_end |
| **Stock Summary** | Stock-in-hand by item, optionally by godown. | company, item_filter, godown_filter, as_of_date |
| **Day Book** | Vouchers posted within a date range, optionally filtered by voucher type. | company, date_start, date_end, voucher_type |
| **Bills Receivable / Payable (Outstanding)** | Receivables/payables by party, optionally filtered by threshold or age. | company, party_type, amount_threshold, age_filter |
| **GST Summary** | GST liability/input-credit summary for a period. | company, period_start, period_end |
| **Connection Health Check** | Is TallyPrime reachable on the configured port(s) right now. | company (optional) |

**Explicitly disallowed, and rejected outright regardless of what the LLM outputs:** any `TALLYREQUEST` value other than a data-export/read request (e.g. `Import Data`), any report or action associated with creating, altering, or deleting a master or voucher, and any request whose grammar-constrained shape does not match one of the rows above. The guardrail layer rejects on first sight of any of these — it does not attempt to "sanitize" or partially execute a disallowed request.

New report types are added to this table deliberately, one at a time, each with its own accuracy test set (Section 12), rather than ever exposing a generic "run this XML" capability with no allow-list behind it.

---

## 8. Security & Privacy Model

Because every query touches sensitive financial data, the security posture is built around one principle: nothing about a query, a generated request, a Tally response, or the model itself ever needs to leave the machine — and a generative component in the loop must not be able to turn into a write path or a data-exfiltration path.

- **Network exposure:** the MCP server binds only to localhost/stdio. If the optional loopback HTTP transport is enabled, it still refuses any connection not originating from 127.0.0.1 and validates the Origin header on every request.
- **Read-only enforcement, independent of the LLM:** the guardrail layer (Section 7) contains no write/alter/create paths in v1 and checks every generated request against that allow-list regardless of the model's output — a bug or an adversarial prompt fed to the LLM cannot, by itself, escalate to a write.
- **Prompt-injection awareness:** because the LLM consumes user-supplied natural language, the design treats that text as untrusted input to a constrained generator, not as instructions to the system — the grammar and allow-list bound what any prompt (however phrased) can ultimately produce.
- **Least-privilege process:** the background service runs under a standard (non-administrator) Windows user context wherever TallyPrime's own access model allows it.
- **Local-only audit trail:** every query, the LLM's generated request, and the resulting Tally response (or rejection reason) are logged to a local, on-disk log with rotation — useful for debugging accuracy issues — with no telemetry, crash reporting, or usage analytics transmitted off-device by default.
- **Session authentication:** a local session token, generated at service start and never persisted in plaintext logs, is required on every tool call.
- **Data minimization:** cached Chart-of-Accounts/metadata used for entity grounding is stored locally with a bounded TTL.
- **Model provenance:** the LLM weights are obtained from a known, verified source ahead of deployment and bundled/side-loaded onto the machine — never fetched at query time — both for the offline guarantee (Section 11) and so the model itself is a known, reviewed artifact rather than something pulled unpredictably at runtime.

---

## 9. Deployment Architecture: Windows Background Service

### 9.1 Process Model

The MCP server, the LLM runtime, and the guardrail/connector layers run inside a single Windows service (or an equivalent user-session background process, depending on how TallyPrime's own port is exposed on the target machine). The service starts with Windows, stays idle at near-zero CPU when no query is in flight, and loads the LLM lazily on first use (or keeps it warm, depending on the chosen hardware tier and acceptable idle memory use) to avoid slowing down system boot.

### 9.2 Hardware Tiers (replaces the v0.1 fixed RAM budget)

Rather than a single ~1 GB target, the system documents tiers so the same architecture works across realistic MSME hardware, and the deployer picks a model size to match:

| Tier | Target hardware | Recommended model | Typical resident memory (model + service) |
|---|---|---|---|
| **Minimum (CPU-only)** | Entry-level laptop/desktop, 8 GB system RAM, no discrete GPU | ~3B parameter model, INT4 quantized | Roughly 2.5–4 GB |
| **Recommended** | 16 GB+ system RAM, CPU-only or with a modest discrete/integrated GPU | ~7–8B parameter model, INT4 quantized | Roughly 5–7 GB |
| **Enhanced** | 16 GB+ RAM with a capable discrete GPU available | 7–8B parameter model at higher precision (INT8) or larger, GPU-accelerated | Roughly 8–12 GB, mostly GPU-resident |

Each tier is expected to comfortably clear the 98% parsing-accuracy target (Section 11) for the fixed, well-covered query types; the Minimum tier is expected to show more clarification requests on unusually-phrased compound questions than the Recommended/Enhanced tiers, which is treated as an acceptable, documented trade-off rather than a defect.

### 9.3 Packaging & Antivirus Considerations

Bundling a Python-based service (hosting the MCP server and the LLM runtime) into a single Windows executable is a well-known trigger for antivirus false positives — the extraction-and-run pattern that tools like PyInstaller's `--onefile` mode use looks similar, from a heuristic-scanning point of view, to how real packers hide malicious payloads. This is treated as a first-class engineering concern:

- Prefer a directory-based build (`--onedir` style / cx_Freeze-style bundling) over a single self-extracting executable.
- Avoid UPX or other binary compression on the packaged executable.
- Obtain and apply a code-signing certificate from a trusted CA; a signed executable is treated with materially more trust by both Windows SmartScreen and third-party antivirus engines, and accumulates reputation over repeated distribution.
- Consider Nuitka (compiles to C, then to a native binary) as an alternative packager if false positives persist.
- Ship a proper Windows installer (MSI/Inno Setup) rather than a bare `.exe`.
- Budget time to proactively submit the packaged build to major AV vendors for false-positive review ahead of any pilot rollout.
- **Model distribution:** because the LLM weights (several GB, depending on the chosen tier) must be fully on-device before offline operation, they ship as part of the installer (or as a one-time, explicitly-triggered local side-load step) rather than being fetched on first run — the installer size grows accordingly, which should be called out clearly to whoever is distributing it.

### 9.4 Startup, Health, and Recovery

- On start, the service checks for an actively running TallyPrime instance on each configured company port before loading the LLM, so a cold machine doesn't pay the model-load cost until it's actually needed.
- A lightweight watchdog restarts the service on unexpected exit, with backoff, and logs the failure locally.
- The connection-health-check capability (Section 7) is exposed specifically so a calling client (or a simple tray icon) can show "connected / not connected" without guessing.

### 9.5 Stretch Goal — Auto-Launch & Company Load

If TallyPrime is not running, the stretch-goal flow is: launch the TallyPrime executable as a subprocess, rely on TallyPrime's own "load last company on startup" behavior or a pre-configured default-company setting where available, then poll the expected local port with a lightweight request until TallyPrime responds as ready, with a bounded timeout and a clear error if it doesn't come up. Because TallyPrime does not expose a fully documented, versioned command-line contract for unattended company selection, this flow must be validated release-by-release and is scoped as an isolated, optional module so its risk doesn't block the core read-only pipeline.

---

## 10. Technical Challenges & Mitigations

### 10.1 Windows Process Management

**Challenge:** run a daemon that interfaces smoothly with TallyPrime's application state without triggering antivirus flags or consuming excessive background CPU.

- *Mitigation:* packaging choices in Section 9.3 (directory-based build, no UPX, code signing, installer, proactive AV submission).
- *Mitigation:* idle-state design — no polling loops running hot; the service waits on the MCP transport and only touches Tally's port or the LLM runtime when a query arrives.
- *Mitigation:* lazy/keep-warm model loading tuned per hardware tier, and a bounded worker pool so a burst of queries can't spike resource use unpredictably.

### 10.2 Local Port Communication

**Challenge:** Tally's local XML port needs robust handling of timeouts and XML syntax errors, entirely locally.

- *Mitigation:* the connector (Section 6.4) wraps every request in a bounded timeout with exponential backoff on transient failures, and distinguishes "TallyPrime not running/port closed" from "TallyPrime running but returned malformed data," surfacing each as a distinct, actionable error type.
- *Mitigation:* response parsing is defensive by default — unexpected fields are logged and skipped rather than raising an unhandled exception, building on the entity-decoding and boolean-handling fixes already made in the existing scripts.
- *Mitigation:* large date-range reports are paginated/streamed rather than pulled in one call, directly addressing the performance issue already observed during internship debugging.

### 10.3 Reliable, Safe Generation from a Local LLM

**Challenge:** a generative model must produce syntactically correct, semantically accurate, and strictly read-only Tally requests, on local hardware, without the safety net a fixed intent list would provide.

- *Mitigation:* grammar-constrained decoding (Section 6.2) makes syntactically invalid output structurally impossible — this is the primary defense against malformed XML/JSON.
- *Mitigation:* the allow-list and entity-existence checks in the Guardrail & Validation Layer (Section 7) are enforced independently of the model, so no phrasing of the input question can talk the system into a write operation or a reference to a nonexistent ledger.
- *Mitigation:* Chart-of-Accounts grounding via retrieval (Section 6.2) reduces hallucinated entity names by putting the real names directly in the model's context rather than relying on it to recall them.
- *Mitigation:* confidence/clarification gating (Section 6.2) — the system asks a clarifying question rather than executing a low-confidence or guardrail-rejected generation.
- *Mitigation:* hardware tiering (Section 9.2) makes the accuracy/latency/resource trade-off explicit and adjustable per deployment, rather than fixed by a single small model size.

---

## 11. Success Criteria & Acceptance Metrics

| Metric | Target | Measurement method |
|---|---|---|
| **Tally interoperability** | 100% success rate executing local XML/JSON read operations on a running Tally instance | Run the full allow-listed query surface (Section 7) against both configured company instances (ports 9000/9001) across a scripted regression suite; every well-formed read request against a reachable instance must return a valid, correctly parsed response. |
| **Parsing/generation accuracy** | 98% accuracy translating natural-language financial questions into correct, executable, guardrail-passing Tally XML/JSON | Curated, labeled evaluation set of natural-language queries (Section 12.2), scored against the correct expected request; accuracy = correctly generated-and-validated requests ÷ total evaluation queries, with separate tracking of grammar-validity rate, guardrail-pass rate, and semantic correctness. |
| **Offline reliability** | Full pipeline succeeds with all network adapters disabled | Disable every network adapter on the test machine, then run the full regression and accuracy suites end-to-end, including LLM inference; any dependency that silently requires connectivity (including a model weight fetch) is a release-blocking defect. |
| **Resource tiering & latency** *(replaces the v0.1 fixed footprint target)* | Documented, met latency targets per hardware tier (Section 9.2) rather than a single RAM ceiling — e.g. median time-to-answer under a few seconds on the Recommended tier, with a looser bound accepted on the Minimum tier | Benchmark median and 95th-percentile query latency, and peak/steady-state resident memory, on representative machines for each tier; report against the tier's documented expectation rather than a single global number. |

These are treated as joint acceptance criteria for calling v1 complete — a build that hits generation accuracy but fails the offline-reliability check (for example, by quietly reaching out for a model update) does not meet the bar.

---

## 12. Testing & Validation Plan

### 12.1 Connector & Server Testing

- Unit tests for XML/JSON envelope handling for each allow-listed report type, including malformed-response and empty-response edge cases.
- Fault-injection tests: simulate a closed port, a slow/hanging response, and a truncated payload, and assert the connector surfaces the correct typed error rather than crashing the service.
- Integration tests against real TallyPrime company data (the existing two-company, ports 9000/9001 setup) covering every allow-listed query type in Section 7.
- Regression suite re-run on each TallyPrime point release used during development.

### 12.2 LLM Query-Generation Accuracy Testing

- Build a labeled evaluation set of natural-language queries (target: several hundred per allow-listed report type, covering paraphrase variation, partial/ambiguous ledger names, relative dates, and compound/multi-filter questions) mapped to the expected request.
- Score **grammar-validity rate** (did the constrained decoder produce well-formed output — expected to be ~100% by construction, tested as a regression guard), **guardrail-pass rate** (did it clear the allow-list and entity-existence checks), and **end-to-end semantic accuracy** (does the validated request actually answer the question) separately, since the 98% target in Section 11 is the end-to-end figure.
- **Adversarial/red-team testing:** deliberately phrase natural-language input to try to elicit a write operation, an out-of-allow-list report, or a reference to a fabricated ledger name, and confirm the guardrail layer rejects 100% of these regardless of how the LLM responds.
- Track confidence-gating behavior explicitly: queries the system correctly declines to guess on should not count against accuracy, but should be reviewed to ensure the threshold isn't set so conservatively that it degrades usability.

### 12.3 Resource & Latency Testing

- Sample resident memory and CPU/GPU use of the service (and the LLM runtime) at idle, during a single query, and during a sustained burst, for each hardware tier defined in Section 9.2.
- Time-to-first-response benchmarking on representative hardware for each tier, not just the development machine.
- Large date-range regression test specifically targeting the previously observed performance issue with big scans, to confirm the pagination/streaming fix holds under the new connector.

### 12.4 Offline & Security Testing

- Full end-to-end run with every network adapter disabled, covering the entire allow-listed query surface and a sample of the accuracy evaluation set, including LLM inference itself.
- Verify the loopback HTTP transport (if enabled) refuses any non-127.0.0.1 origin and any request without a valid session token.
- Confirm no write-capable Tally request can be triggered through any combination of adversarial natural-language input and LLM output, via the red-team testing in Section 12.2.

---

## 13. Risks & Assumptions

| Risk | Impact | Mitigation |
|---|---|---|
| **LLM generates an invalid, unsafe, or hallucinated request** | High | Grammar-constrained decoding + independent allow-list/entity-existence validation (Sections 6.2, 6.3, 7) — no generated request reaches Tally without passing all checks. |
| **Antivirus/SmartScreen flags the packaged service as malware** | High | Directory-based packaging, no UPX, code signing, proper installer, proactive AV vendor submission ahead of pilot (Section 9.3). |
| **TallyPrime XML/JSON schema drift across releases** | Medium | Version-pinned regression suite (Section 12.1); connector isolates schema-specific parsing so a drift is a localized fix, not a redesign. |
| **Undocumented/unstable auto-launch and company-load behavior** | Medium | Treated as an isolated stretch-goal module (Section 9.5) that can ship disabled without blocking the core read-only pipeline. |
| **Larger model increases installer size and per-query latency, especially on CPU-only hardware** | Medium | Hardware tiering (Section 9.2) makes the size/latency/accuracy trade-off explicit; Minimum tier keeps a smaller model available for constrained machines. |
| **Local LLM tooling (runtime, grammar library) has rough edges or version incompatibilities** | Low–Medium | Phase 0 benchmarking (Section 14) validates the specific runtime/model/grammar-library combination before committing; pin versions in the build. |

### 13.1 Assumptions

- TallyPrime's local XML port (and, where applicable, native JSON support on 7.0+) remains available and enabled in the target deployment's configuration.
- The target machine has enough free resources beyond the chosen hardware tier's footprint to also run TallyPrime itself and normal desktop workloads.
- A labeled query set sufficient to reliably estimate 98% accuracy (i.e., large enough that the confidence interval around the measured accuracy is meaningful) can be curated within the project timeline.
- The LLM weights for the chosen model(s) can be legally obtained, redistributed under the installer, and run fully offline under their respective licenses.
- This remains an independent research/prototype effort; production hardening (formal security review, enterprise packaging, multi-machine rollout tooling) is understood to be a separate follow-on effort if the prototype is adopted.

---

## 14. Phased Roadmap

| Phase | Duration | Deliverable |
|---|---|---|
| **0 — Research & setup** | ~2 weeks | Validate TallyPrime XML/JSON behavior on the target release(s); shortlist and benchmark candidate local LLMs (3B–8B class) for grammar-constrained Tally-query generation across hardware tiers; finalize the read-only allow-list. |
| **1 — Core MCP server + connector** | ~3–4 weeks | Stdio MCP server, Tally XML/JSON connector with timeout/retry/error handling, built on and refactored from the existing internship scripts. |
| **2 — LLM query-generation engine** | ~4–5 weeks | Local LLM integration, GBNF/schema grammar definition, few-shot prompt design, Chart-of-Accounts retrieval/grounding, and the independent Guardrail & Validation Layer. |
| **3 — Windows daemon packaging** | ~2 weeks | Service wrapper, AV-safe packaging and code signing, installer (including bundled model weights), watchdog/recovery. |
| **4 — Stretch: auto-launch & company load** | ~2 weeks | Prototype and validate unattended TallyPrime launch + default company load against the target release; ship disabled-by-default if not reliable in time. |
| **5 — Test, benchmark, document** | ~2–3 weeks | Full run of the testing plan (Section 12) against all metrics (Section 11), including the adversarial/red-team pass; handoff documentation for a future production team. |

**Total estimated duration:** approximately 15–18 weeks, sized for a single-intern research project with periodic internal review checkpoints at the end of each phase (slightly longer than the v0.1 estimate, reflecting the added grammar/guardrail design work in Phase 2).

---

## 15. Appendix

### 15.1 Glossary

| Term | Meaning |
|---|---|
| **MCP** | Model Context Protocol — an open standard (JSON-RPC 2.0 based) for connecting an AI/NLP client to local or remote tools and data sources; supports stdio (local) and Streamable HTTP (remote) transports. |
| **stdio transport** | MCP transport where the client launches the server as a local subprocess and the two communicate over standard input/output — recommended for same-machine deployments like this one. |
| **GBNF / grammar-constrained decoding** | A formal grammar (GGML Backus-Naur Form, used by llama.cpp and similar runtimes) that restricts which tokens an LLM is allowed to emit at each generation step, guaranteeing the output conforms to a predefined structure (e.g. valid JSON or a specific request schema) — eliminates syntax errors by construction rather than by post-hoc validation and retry. |
| **Guardrail & Validation Layer** | The independent, non-LLM component that checks every generated request against a read-only allow-list and verifies referenced entity names before anything is sent to TallyPrime. |
| **Retrieval / grounding** | Looking up the most relevant real Chart-of-Accounts entries for a query and inserting them into the LLM's prompt, so it references actual ledger/party/item names instead of guessing. |
| **TDL** | Tally Definition Language — TallyPrime's native customization/reporting language, used both for in-product customization and for defining the XML/JSON structures exchanged with external systems. |
| **Envelope (XML)** | TallyPrime's standard XML request/response wrapper (ENVELOPE / HEADER / BODY) used for local port communication. |
| **Native JSON** | TallyPrime 7.0+ feature exposing the same object schema as XML but in JSON form. |
| **Quantization (INT8/INT4)** | Reducing a model's numeric precision to shrink memory footprint and speed up inference, at a small, usually acceptable, accuracy cost. |

### 15.2 Sample Tally XML Request (illustrative)

Representative shape of a read-only ledger-balance request, consistent with the envelope structure already used in the existing internship scripts and with the allow-list in Section 7. Exact field values depend on the TallyPrime release and company configuration and should be validated in Phase 0.

```xml
<ENVELOPE>
  <HEADER><TALLYREQUEST>Export Data</TALLYREQUEST></HEADER>
  <BODY><EXPORTDATA><REQUESTDESC>
    <REPORTNAME>Ledger Vouchers</REPORTNAME>
    <STATICVARIABLES>
      <SVCURRENTCOMPANY>Example Co</SVCURRENTCOMPANY>
      <SVLEDGERNAME>HDFC Bank</SVLEDGERNAME>
      <SVFROMDATE>20260701</SVFROMDATE>
      <SVTODATE>20260709</SVTODATE>
    </STATICVARIABLES>
  </REQUESTDESC></EXPORTDATA></BODY>
</ENVELOPE>
```

### 15.3 Sample GBNF Grammar Fragment (illustrative)

Conceptual sketch of how the allow-list in Section 7 becomes an enforceable grammar rule at the decoding level — the real grammar would be generated from a formal JSON Schema / XSD, not hand-written like this snippet:

```
root        ::= "<ENVELOPE><HEADER><TALLYREQUEST>Export Data</TALLYREQUEST></HEADER>" body
body        ::= "<BODY><EXPORTDATA><REQUESTDESC>" report-name static-vars "</REQUESTDESC></EXPORTDATA></BODY></ENVELOPE>"
report-name ::= "<REPORTNAME>" allowed-report "</REPORTNAME>"
allowed-report ::= "Ledger Vouchers" | "Trial Balance" | "Stock Summary"
                  | "Day Book" | "Bills Receivable" | "Bills Payable" | "GST Summary"
static-vars ::= "<STATICVARIABLES>" var+ "</STATICVARIABLES>"
```

Because `allowed-report` only enumerates read-only report names, the decoder is *structurally unable* to emit `Import Data`, `Alter`, or any report outside this list — this is the mechanism referenced throughout Sections 6–10.

### 15.4 Document History

| Version | Date | Change |
|---|---|---|
| 0.1 | July 9, 2026 | Initial draft: fixed intent-classifier NLP engine, ~1 GB combined RAM target, delivered as .docx. |
| 0.2 | July 9, 2026 | Replaced the intent-classifier design with a local LLM that generates Tally XML/JSON directly under grammar-constrained decoding, backed by a new Guardrail & Validation Layer (Section 7). Removed the fixed ~1 GB RAM constraint in favor of documented hardware tiers (Section 9.2) and a revised resource/latency success metric (Section 11). Format switched from .docx to Markdown per updated instruction, going forward for future PRDs. |
