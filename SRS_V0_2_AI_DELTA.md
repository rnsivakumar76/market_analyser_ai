# OANDA Automated Trading Platform — SRS Delta V0.2
## AI-Adaptive Trading and Risk Management Platform (AATRMP)

**Version 0.2 — Proposed delta to the V0.1 baseline**
25 December 2026 — Personal use in Singapore

> **Status:** Draft for owner review. All AI requirements, thresholds, model choices and
> performance figures are proposals pending validation. No AI capability in this document
> grants order execution authority. The V0.1 execution, risk, reconciliation and
> fail-closed invariants remain unchanged and non-negotiable.

---

## D.1 Purpose and scope of this delta

This delta extends the V0.1 SRS (ATRMP) with AI-driven market intelligence, trade scoring,
strategy optimisation and continuous learning. The governing invariant is preserved:

> **AI may observe, score, select among approved strategies and recommend. Only validated,
> versioned strategy configurations enter the execution path, and the independent risk
> gateway retains final authority over every order.**

### D.1.1 What changes versus V0.1

| Aspect | V0.1 (ATRMP) | V0.2 (AATRMP) |
|---|---|---|
| Strategy selection | Single fixed strategy version per deployment | Registry-resolved selection among approved strategy versions, conditioned on market regime |
| Signal content | Rule-based candidate + reasons | Candidate + regime, trade-quality score, model/profile/config versions |
| Strategy improvement | Manual research only | Scheduled optimisation produces challenger configs; shadow trading validates before practice |
| Learning loop | Post-trade journal review | Continuous: regime reclassification per bar, performance monitoring, drift alarms, weekly LLM analyst report |
| Modes | BACKTEST, REPLAY, SIGNAL_ONLY, APPROVAL, AUTO_PRACTICE, AUTO_LIVE(future) | Same modes; `AUTO_LIVE` remains disabled and absent credentials in V0.2 |

### D.1.2 What does NOT change

- Single durable writer, FIFO queue, immutable intents, UNKNOWN-state reconciliation, broker-hosted stops, kill switch, account allowlisting and mode gating are identical to V0.1.
- Risk limits (per-trade, aggregate, daily/weekly loss, drawdown, margin) remain hard constants outside AI reach.
- All AI inference is advisory. No AI component receives OANDA credentials or any broker write path.

---

## D.2 New functional requirements — AI capability

Priority: **M** = mandatory for the corresponding phase; **S** = should have; **F** = future.
Phases are defined in D.7. Every mandatory requirement requires a passing acceptance test.

| ID / priority | Requirement (shall) | Acceptance / verification |
|---|---|---|
| AI-FR-01 / M (P1) | Maintain an Instrument Intelligence Profile per instrument: preferred strategy per regime, favourable sessions, volatility/pullback behaviour, spread tolerance, expectancy, model confidence, data sufficiency, recent deterioration. | Profile is versioned, auditable, and rebuilt from recorded evidence; missing data → INSUFFICIENT_CONFIDENCE, not defaults presented as fact. |
| AI-FR-02 / M (P1) | Classify market regime per completed bar from the feature snapshot: TRENDING_BULL, TRENDING_BEAR, RANGING, ELEVATED_VOL, ABNORMAL. Rule-based baseline first; ML models only after beating the baseline out-of-sample. | Regime label is deterministic given (snapshot, modelVersion); replay reproduces it; ABNORMAL or stale inputs → suppress new entries via existing FR-08/FR-03 paths. |
| AI-FR-03 / M (P2) | Produce a Trade Quality Assessment per candidate: win probability, expected net R, confidence band, and feature attribution. Must return INSUFFICIENT_CONFIDENCE for out-of-distribution inputs. | Score stored on the signal; replay reproduces it; calibrated probability reporting vs realised outcomes; INSUFFICIENT_CONFIDENCE produces NO_TRADE-equivalent suppression in gated modes. |
| AI-FR-04 / M (P3) | Select strategy version per instrument/regime from an approved registry only. Selection is deterministic given (regime, config versions, registry state). | Unknown/unapproved strategy version cannot be selected; selection logged to audit journal with reasons. |
| AI-FR-05 / M (P1) | Continuously monitor per-instrument and per-strategy performance: rolling expectancy, profit factor, drawdown, consecutive losses, slippage vs model, regime distribution of trades. | Dashboard and journal reflect broker-reconciled results only (FR-16); metrics computed from the same ledger as backtests. |
| AI-FR-06 / M (P3) | Run bounded optimisation (grid/random/Bayesian via Optuna) on a schedule, producing challenger config versions — never mutating champion config or risk limits. | Trial budget and parameter ranges are configured bounds; every trial recorded with data/code hashes; output is a config *candidate* subject to FR-22 validation. |
| AI-FR-07 / M (P3) | Validate every challenger with walk-forward / chronological split before any shadow or practice exposure. No look-ahead: train strictly earlier than test, with embargo gap for overlapping trades. | Split manifest stored; report includes net P&L after modeled costs, profit factor, max DD, trade count, regime breakdown, and stress results per Section 16. |
| AI-FR-08 / M (P4) | Champion–challenger management: champion = approved active config; challenger = shadow-only until promotion gates pass. Previous champion retained for rollback. | Promotion requires: out-of-sample pass, multi-regime robustness, shadow/practice evidence, risk-limit compliance, explicit owner approval. Rollback is a config-version change, not code deploy. |
| AI-FR-09 / M (P4) | Shadow trading: challenger evaluates every bar and simulates fills through the same ledger/execution-cost model as BACKTEST. Challenger has no broker write path. | Same feature snapshot → same shadow decision as live evaluation would produce; shadow ledger reconciles like FR-26. |
| AI-FR-10 / M (P2) | Version all model artefacts, profiles, registries and feature pipelines; every signal/journal entry records modelVersion, profileVersion, strategyVersion, configVersion. | Replaying a signal with recorded versions reproduces the score; version mismatch → stale, reject per NFR-03 analogue. |
| AI-FR-11 / M (P2) | Detect model/strategy drift (feature distribution shift, calibration decay, performance deterioration vs champion) and auto-suspend the affected strategy — never auto-adjust parameters to recover losses. | Injected drift fixture triggers suspension alarm and blocks that strategy's candidates; suspension is latched and survives restart (consistent with FR daily-loss latching). |
| AI-FR-12 / M (P2) | Provide explainability per prediction: top contributing features (e.g. SHAP values or equivalent attribution) stored with the signal. | Operator can answer "why did the model score/reject this" from the journal alone. |
| AI-FR-13 / S (P3) | LLM analyst (Bedrock or equivalent) produces scheduled research reviews from sanitised market data, journal and reports. Read-only; no order credentials, no code/config mutation, no self-approval. | Analyst output is a report artefact only; audit shows it cannot reach execution paths; prompt/data inputs versioned. |
| AI-FR-14 / M (P4) | Strategy approval and rollback via the existing management API and step-up confirmation; in-flight intents referencing a superseded config are rejected per FR-22. | Stale configVersion on approve → 409; rollback restores prior champion deterministically. |
| AI-FR-15 / M (all) | Immutable risk governance: risk limits, account allowlist, mode, and kill switch are outside AI influence; AI outputs cannot widen stops, raise size, remove protection, override loss limits, or submit orders. | Policy test: fuzz AI outputs (extreme scores, malformed payloads) — risk gateway behaviour unchanged; prohibited actions structurally impossible (no credential path). |

---

## D.3 New non-functional requirements

| ID / priority | Requirement (shall) | Acceptance / verification |
|---|---|---|
| AI-NFR-01 / M | AI inference must complete within the V0.1 closed-bar budget: regime + scoring for all instruments inside the 120 s p95 evaluation window (NFR-01). | Load test at max instruments; inference latency measured event-time vs decision-time. |
| AI-NFR-02 / M | Model/feature pipeline failures degrade safely: regime → last-known or ABNORMAL (suppress entries); scorer → advisory-only bypass flag; optimiser/LLM outage → no execution impact. | Injected failures per component; trading path unaffected or fail-closed per policy. |
| AI-NFR-03 / M | Determinism: identical (featureSnapshotId, modelVersion, profileVersion, configVersion) → identical score/selection. No wall-clock or stochastic dependence in the eval path. | Golden replay test (extends T02). |
| AI-NFR-04 / M | Calibration reporting: predicted probabilities compared against realised outcomes on a rolling basis; material miscalibration → drift alarm (AI-FR-11). | Calibration curve in monthly report; thresholds configured. |
| AI-NFR-05 / S | Training/optimisation compute stays off the execution path: batch jobs (Lambda/ECS/Batch) with own IAM roles; no training data or credentials reachable from market/execution Lambdas. | IAM policy review; network path audit. |
| AI-NFR-06 / M | Cost: AI additions keep total AWS spend within an owner-approved budget extension of NFR-08 (proposed: warn $25, escalate $40/month). | Budget alarms; monthly usage review includes training/inference split. |
| AI-NFR-07 / M | Data licensing: model training and feature storage comply with OANDA/data-provider terms (extends ADR-06); no prohibited use for strategy validation. | Licence review recorded before Phase P2 training begins. |

---

## D.4 Amendments to V0.1 requirements

| V0.1 ref | Amendment |
|---|---|
| FR-05 | Feature snapshot gains `regime`, `regimeConfidence`, `featureSchemaVersion`. Regime is computed by the regime module, not duplicated in analyzers (SSOT). |
| FR-06 | "Versioned strategy module" → strategy version resolved via the approved-strategy registry (AI-FR-04). The evaluation function itself remains pure and deterministic; selection happens upstream and is logged. |
| FR-07 | Candidate event `schemaVersion` bumps to 2: adds `regime`, `tradeQuality` (score, expectedR, confidence, attributionRef), `modelVersion`, `profileVersion`, `strategyVersion`, `role` (`CHAMPION`/`CHALLENGER_SHADOW`). Shadow candidates never reach the order queue. |
| FR-09 | Decision history must retain rejected candidates *with* model scores and attribution, not just indicator values. |
| FR-11 | Risk gateway input gains per-strategy suspension state and regime-based exposure caps (e.g. ELEVATED_VOL/ABNORMAL reduces or zeroes new-entry budget). Caps are policy constants, not AI outputs. |
| FR-22 | Config versioning extends to strategy registry, model artefacts and profiles; any change to a risk-affecting config suspends and requires re-arm, unchanged. |
| FR-23 | Audit journal entity gains `MODEL#`, `PROFILE#`, `STRATEGY#` reference fields; shadow decisions journaled separately from live-path decisions. |
| FR-25/FR-26 | Backtest/replay must support `role=CHALLENGER_SHADOW` and model-version pinning; statistics reported per strategy version and regime slice. |
| §2 out-of-scope | "AI-directed orders" is retained in substance: AI components cannot submit, approve, modify, or cancel orders and hold no broker credentials. Reword to "AI-directed order submission" for precision. AI *strategy selection* is now in scope via AI-FR-04. |
| §10 calendar/§9 | News Intelligence Engine (AI-FR-13, generative) is advisory input to regime/confidence only; it may tighten the existing event blackout, never loosen it. |

---

## D.5 Architecture additions (extends Section 5/6)

```
                 ┌──────────────────────────── AWS (ap-southeast-1) ────────────────────────────┐
                 │                                                                                │
  OANDA v20 ────▶│  Scheduler ──▶ Market Lambda ──▶ Feature Lambda ──▶ Regime + Scorer (models)   │
  (read paths)   │                     │                    │  from versioned S3 artefacts       │
                 │                     ▼                    ▼                                    │
                 │              Strategy Registry ──▶ evaluate() ──▶ Candidate (schema v2)       │
                 │              (champion/challenger)        │                                   │
                 │                     ▲                    ▼                                    │
                 │   Step Functions ────┘            FIFO queue + writer (UNCHANGED)              │
                 │   (weekly optimise,               DynamoDB intents/state (UNCHANGED)           │
                 │    monthly retrain)               Risk gateway = final authority (UNCHANGED)   │
                 │                                                                                │
                 │  NEW: Model Registry (DynamoDB) · Instrument Profiles (DynamoDB)               │
                 │  NEW: Shadow ledger (same tables, role=SHADOW) · Feature store (S3 Parquet)    │
                 │  NEW: Bedrock/OpenAI analyst Lambda (read-only, weekly report → dashboard)    │
                 │  NEW: Drift monitor (CloudWatch metrics → alarms → strategy suspend)           │
                 └────────────────────────────────────────────────────────────────────────────────┘
```

### D.5.1 Component responsibilities

| Component | Responsibility / implementation |
|---|---|
| Feature + inference Lambda | Pure-Python feature assembly; loads pinned model artefacts from S3; emits regime + quality score. Batch per bar close; no streaming in V0.2. |
| Model & strategy registry | DynamoDB: model artefacts (S3 keys + hashes), champion/challenger status, promotion history, rollback pointer. |
| Instrument profiles | DynamoDB: per-instrument, per-regime learned statistics with evidence counts and freshness timestamps. |
| Shadow path | Reuses BACKTEST/REPLAY machinery: same `evaluate()`, same ledger, `role=CHALLENGER_SHADOW`; never enqueues to the order FIFO. |
| Optimisation job | Step Functions + Batch/Lambda: Optuna walk-forward; writes challenger config candidates to registry as `PENDING_VALIDATION`. |
| Drift monitor | CloudWatch embedded metrics (PSI/KS on features, calibration error, rolling expectancy delta) → alarm → latched strategy suspension via existing control plane. |
| LLM analyst | Scheduled Lambda → Bedrock/OpenAI; inputs = sanitised candles, journal summaries, reports; output = markdown artefact in S3 surfaced on dashboard. No credentials to OANDA; no write APIs. |
| Explainability | Attribution computed at inference (SHAP or surrogate); stored as compact JSON ref on the signal/journal record. |

### D.5.2 Scheduling

| Frequency | AI activity |
|---|---|
| Every completed candle/bar | Regime classification; candidate scoring for live-path instruments; shadow evaluation for challengers |
| Every completed trade | Journal update; rolling performance metrics |
| Hourly | Spread/volatility/exposure anomaly review; drift metric emission |
| Daily | Profitable/losing setup review; performance report artefact |
| Weekly | Bounded parameter optimisation run; LLM analyst report |
| Monthly | Model retraining evaluation; challenger promotion review; calibration report |
| Event-triggered | Abnormal loss or behaviour change → investigation/suspension, never auto-correction |

The system learns continuously but changes trading behaviour only after validation.

---

## D.6 AI governance — permissions matrix (normative)

| Capability | AI permission |
|---|---|
| Analyse market conditions | Allowed |
| Score trading opportunities | Allowed |
| Select an approved strategy version | Allowed (P4+, within regime policy) |
| Recommend parameter/config changes | Allowed (as challenger candidates only) |
| Recommend strategy suspension | Allowed (auto on drift per AI-FR-11; otherwise advisory) |
| Generate experimental strategies | Simulation/shadow only |
| Promote a strategy to champion | Owner approval required (step-up) |
| Increase risk per trade / aggregate limits | **Prohibited** |
| Increase leverage / margin utilisation | **Prohibited** |
| Remove or widen protective stops | **Prohibited** |
| Override daily/weekly loss or drawdown limits | **Prohibited** |
| Submit, approve, modify or cancel OANDA orders | **Prohibited** — structurally impossible (no credentials, no code path) |
| Modify risk policy or account allowlist | **Prohibited** |

Risk limits are constants owned by the risk layer. The optimiser may propose configurations
*within* those limits; it cannot propose changes to the limits themselves.

---

## D.7 Phased roadmap (extends Section 19)

| Phase | Scope | Exit criteria |
|---|---|---|
| **P1 — AI observation** | Regime classifier (rule-based baseline), instrument profiles, performance monitoring, dashboard AI panel. SIGNAL_ONLY impact: none on execution path. | Regium classification replay-verified (AI-NFR-03); profiles populate from live data; drift metrics emitted. |
| **P2 — Trade scoring** | Trade Quality Assessment on candidates in SIGNAL_ONLY/APPROVAL; calibration tracking begins; LLM analyst v1 weekly report. | Scores journaled with attribution; calibration report produced; analyst report reviewed by owner. |
| **P3 — Optimisation + shadow** | Optuna walk-forward pipeline; challenger configs; shadow trading on recorded + live bars; champion–challenger registry. | ≥1 challenger completes shadow period with reconciled ledger; promotion gates defined and testable. |
| **P4 — Adaptive practice** | Regime-conditional strategy selection among approved versions in AUTO_PRACTICE only; drift auto-suspension active. | All AI-FR-M pass; forward practice evidence per G2 extended to per-strategy/regime slices; owner sign-off. |
| **Future** | LIVE remains gated by V0.1 G3 plus AI-specific evidence: multi-regime robustness, calibration stability, no unresolved drift incidents. | Separate approval; no automatic promotion. |

P1–P2 carry near-zero execution risk and should reuse the existing market analyser codebase
(`backend/domain/` pure functions + thin `app/` adapters) where practical.

---

## D.8 Testing additions (extends Section 17)

| Test / trace | Acceptance criterion |
|---|---|
| T09 — AI-FR-02, AI-NFR-03 | Golden replay: identical snapshot + versions → identical regime/score/selection; no look-ahead in feature windows. |
| T10 — AI-FR-03, AI-FR-12 | Calibration fixture: known-probability synthetic data → scores within tolerance; attribution non-empty; OOD input → INSUFFICIENT_CONFIDENCE. |
| T11 — AI-FR-06/07/08/09 | Challenger lifecycle: optimisation output rejected by config validation when out-of-bounds; walk-forward manifest proves no leakage; shadow ledger reconciles; promotion blocked without owner approval. |
| T12 — AI-FR-11, AI-NFR-02 | Injected drift and model/pipeline failures: strategy suspends or degrades per policy; execution path unaffected or fail-closed; suspension survives restart. |
| T13 — AI-FR-15 | Governance fuzz: extreme/malformed AI outputs cannot alter risk decisions, sizes, stops, or reach broker APIs; IAM review confirms no credential path. |
| T14 — AI-FR-13 | LLM analyst: output is report-only; inputs sanitised (no tokens/account PII); versioned prompts; cannot invoke management APIs. |

---

## D.9 Open decisions (extends Appendix A)

| ID | Decision | Owner action |
|---|---|---|
| ADR-07 | Regime baseline | Approve rule-based classifier as V0.2 baseline; ML challengers must beat it out-of-sample before adoption. |
| ADR-08 | Model stack | Approve scikit-learn/XGBoost + Optuna + SHAP for P2–P3; defer deep learning/RL. |
| ADR-09 | LLM provider | Choose Bedrock vs OpenAI API for analyst; confirm data-sanitisation rules and cost. |
| ADR-10 | Compute placement | Confirm batch training location (local vs AWS Batch); update cost model (AI-NFR-06). |
| ADR-11 | Promotion evidence | Define minimum shadow/practice duration and sample size per strategy before champion promotion (extends G2). |
| ADR-12 | Feature store retention | Align Parquet/model-artefact retention with NFR-10 and data licence (AI-NFR-07). |

---

## D.10 Explicit non-goals for V0.2

- No deep learning, transformers, or reinforcement learning in the execution path.
- No real-time/intrabar AI inference; all AI operates on completed bars within existing latency budgets.
- No AI access to live account credentials, order endpoints, or risk-policy mutation.
- No automatic strategy promotion, parameter go-live, or risk-limit change without owner approval.
- No guaranteed-profitability claims: all AI performance targets are "beat the validated baseline out-of-sample after costs," not absolute return figures.

*End of delta. V0.1 sections not amended herein remain in force.*
