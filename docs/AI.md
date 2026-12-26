# AI subsystem (dormant)

AI processing remains in the repository as a stateless proposal subsystem, but it is dormant in the current active deployment. Normal festival operations require no live AI worker, model endpoint, model credentials or model configuration. Do not start `run-live` or model-service templates as part of ordinary deployment.

## Preserved architecture

The designed pipeline is Discord source preservation → per-group bucket processing → relevance classification → proposal drafting → backend validation → human review → task. Model functions return request/response data only. They do not write the database or create/change tasks. The backend validates output and owns authoritative state. Human review is required before a proposal becomes a task. Buckets are processing boundaries, not conversations or tasks. Failed or malformed execution is an error, never a valid irrelevant result.

Before every future model call, required identifiers and personal data must be masked under NFR-SEC-04/EIR-03. Source messages remain preserved; model output is derived data. Model ID and version, prompt version, processing attempts and reviewer corrections are traceable. Current SRS AI requirements remain authoritative even while this subsystem is inactive.

## Interfaces present in the repository

`backend/ai/` contains the HTTP adapter and factory. The adapter calls the standalone, stateless `model_service/` contract: `POST /v1/relevance`, `POST /v1/proposals`, and `GET /healthz`. The service supports deterministic fake mode and an Ollama backend. It does not call Discord, access SQLite, or persist requests. Prompts are versioned files under `model_service/prompts/`; `model_id`, model version and prompt version travel with results. Local `try`, `compare` and `realcheck` evaluation tools use synthetic or explicitly approved masked data and local checkpoint files; they are separate from festival runtime.

If an owner later authorizes activation, backend settings include `AI_BASE_URL`, `AI_MODEL_ID`, `AI_PROMPT_VERSION`, optional bearer `AI_API_KEY`, timeout/attempt limits and per-stage URL/key/model/path overrides. Model-service settings include `MODEL_SERVICE_MODE`, bind host/port, API key, prompt version, and Ollama URL/model/resource limits. Keep the service bound to loopback when co-located; if separated, restrict it to the backend host with a firewall and authentication. Never expose it on the public API proxy. The default AI mode is off; setting endpoint/model values changes behavior and requires explicit activation review. These names describe implementation interfaces, not ordinary deployment configuration.

## Reactivation boundary

Any future owner-approved activation needs an explicit deployment plan, privacy and data-handling review, masked evaluation set, independently verified model/provider configuration, quality and latency evidence, and checks for the stateless API boundary. Do not treat historical prompt-tuning results as current production quality evidence. Existing implementation interfaces and detailed prompt/model evaluation tooling remain in backend code and tests; they do not imply that a provider is active.\n