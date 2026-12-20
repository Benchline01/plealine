# Plealine — Pending Features & Roadmap

Items from the Plealine product vision that are **yet to be implemented**.

---

## 1. Immediate / Near-Term Wiring (Current Stack)

- **Frontend `session_id` wiring:** `api/app/routes/ask.py` accepts `session_id` for multi-turn memory, but `web/app/page.tsx` and `web/lib/api.ts` do not yet generate/pass a per-conversation `session_id` or provide a "New chat" reset button.
- **Voice AI validation:** Live Whisper transcription, SpeechBrain speaker diarization, and enrolled-speaker matching in `voice/` need end-to-end validation with real audio recordings.
- **Evaluation runner integration:** `eval/` is copied into the repo, but its scripts (`evaluator.py`, `run_eval.py`, `calibrate_threshold.py`) still need to be pointed at `plealine`'s `/v1/ask` API and `FM_*` config.
- **Async background worker (`worker/`):** Move heavy PDF/OCR ingestion, large audio diarization, and batch analysis jobs out of request/threadpool execution into a dedicated worker queue.

---

## 2. Core AI & Intelligence

- **Chat about this document:** Contextual side-panel Q&A scoped to the currently open document/page (explain clauses, summarize sections, link passages).
- **AI-generated document summaries:** Structured summaries per document and matter.
- **AI contract analysis & clause extraction:** Automated identification of key clauses, obligations, risks, dates, and missing standard terms.
- **Document comparison using AI:** Side-by-side semantic diff and clause comparison between two versions or between a draft and a reference template.
- **Cross-document reasoning:** Multi-document synthesis across matters and corpora.
- **Reliable citation verification & confidence calibration:** Automated claim-to-source verification and calibrated confidence/uncertainty display.

---

## 3. Enterprise & Multi-Department Platform (B2B)

- **Multi-tenant architecture:** Organisation-level accounts (`tenant_id`) with strict tenant isolation.
- **Departmental isolation & dashboards:** Separate environments and dashboards for **Legal**, **HR**, and **Accounting** departments.
- **Department-level & cross-department permissions:** Department administrators, central enterprise administration, and controlled cross-department sharing.
- **Entitlements, usage tracking & billing:** Feature entitlements, contract-based module activation, department-level usage tracking, and consolidated enterprise billing.

---

## 4. Proprietary Knowledge & Reference Database

- **Central reference infrastructure:** Dedicated `corpus_type` (`firm_private` vs `reference_standard` vs `legislation`) separate from firm matter files.
- **Domain reference databases:** Legal standards, regulatory, HR policy/standards, accounting standards, academic referencing, and industry-specific frameworks.
- **Standard templates & standardisation engine:** Standard document templates and automated evaluation of uploaded documents against internal policies or industry standards.
- **Source version management & effective-date tracking:** Track when standards/policies took effect or were superseded.

---

## 5. Legal & Regulatory Intelligence

- **Versioned legislation & amendment reconstruction:** e.g. Constitution of India version history, historical law comparison, and current-vs-previous law diffing.
- **Automated legislative change detection & regulatory impact analysis:** Monitor regulatory updates and flag uploaded contracts/policies impacted by legal changes.
- **Jurisdiction-aware legal research & cross-reference checking:** Authoritative legal research with cross-Act reference validation.

---

## 6. Individual & Academic Products (B2C)

- **Individual legal & consumer contract assistant:** Personal document vault, contract understanding, and consumer legal research.
- **Academic research & student writing assistant:** Research paper analysis, literature review, case brief generation, moot court memorial organization, citation generation/validation, and methodology assistance.
- **In-context writing assistant:** Grammarly-style browser extension and editor suggestions.

---

## 7. Integrations, Security & Enterprise Deployment

- **Productivity & DMS integrations:** Microsoft Word, Google Docs, Microsoft 365, Google Workspace, Zoom, Microsoft Teams, iManage, and NetDocuments.
- **Enterprise auth & packaging:** Single Sign-On (SSO / SAML / OIDC) and enterprise installer/deployment packaging.
- **Production hardening & compliance:** Production backup/disaster recovery, external penetration testing, and SOC 2 / ISO 27001 certification readiness.
