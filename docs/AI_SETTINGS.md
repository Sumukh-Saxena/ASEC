# AI settings

The AI layer is optional and configuration-only. With no `AI_*` setting the
pipeline behaves exactly as before: messages are stored, buckets close, and no
model endpoint is called. A model, its endpoint, its path and its credential are
changed in configuration, never in code.

Traceability: AI-01, AI-02, EIR-03, NFR-SEC-01, NFR-SEC-04, NFR-REL-07,
NFR-REL-08. The AI stages remain stateless request/response functions: they
never write to the database or create a task, and human review still produces
every task.

## Modes

`load_ai_settings` derives one of three modes from the resolved stages:

| Mode | Meaning |
| --- | --- |
| `OFF` | No stage has a base URL. No adapter is built. |
| `RELEVANCE_ONLY` | Only the relevance classifier is configured. |
| `FULL` | Relevance and proposal are both configured. |

The mode is visible in the worker startup log and in the additive `ai` block of
`GET /admin/system` for an Admin. Neither carries a URL or an API key.

## Settings

All values are strings read through `Config`. A blank or whitespace-only value
counts as unset. Shared values apply to both stages; a stage-specific value
overrides the shared one for that stage.

| Setting | Meaning | Default |
| --- | --- | --- |
| `AI_BASE_URL` | Shared base URL for both stages | unset |
| `AI_API_KEY` | Shared credential, sent as a bearer token | unset |
| `AI_MODEL_ID` | Shared model id reported in provenance | unset |
| `AI_PROMPT_VERSION` | Prompt version sent to both stages | unset |
| `AI_TIMEOUT_SECONDS` | Per-attempt HTTP timeout, positive | `10.0` |
| `AI_MAX_ATTEMPTS` | Attempts for a retryable failure, positive | `3` |
| `AI_RELEVANCE_BASE_URL` | Relevance stage base URL override | shared |
| `AI_RELEVANCE_API_KEY` | Relevance stage credential override | shared |
| `AI_RELEVANCE_MODEL_ID` | Relevance stage model id override | shared |
| `AI_RELEVANCE_PATH` | Relevance request path | `/v1/relevance` |
| `AI_PROPOSAL_BASE_URL` | Proposal stage base URL override | shared |
| `AI_PROPOSAL_API_KEY` | Proposal stage credential override | shared |
| `AI_PROPOSAL_MODEL_ID` | Proposal stage model id override | shared |
| `AI_PROPOSAL_PATH` | Proposal request path | `/v1/proposals` |

The prompt version is shared: there is no per-stage prompt override. A stage is
configured when its resolved base URL is set; `AI_RELEVANCE_MODEL_ID` alone is
an error, not a silent fallback to `OFF`.

## Refusals

`load_ai_settings` raises `ConfigError` instead of guessing:

- any shared `AI_API_KEY`, `AI_MODEL_ID` or `AI_PROMPT_VERSION` without a shared
  or stage base URL;
- a stage-specific value without a stage or shared base URL;
- a configured proposal stage without a configured relevance stage;
- a configured stage without a model id or without `AI_PROMPT_VERSION`;
- a non-positive or non-numeric timeout or attempt count.

Every message names the setting only. It never includes a value, so an endpoint
or a key cannot leak through an error.

## Wiring

`backend.ai.factory.build_ai_adapters` builds one `HttpModelAdapter` per
configured stage, so the stages can use different models or endpoints. The
adapters are passed to `run_pipeline_tick` through `run_live_tick`; when the
mode is `OFF` both are `None` and the tick stores and closes buckets without a
model call. `log_ai_status` writes one `INFO` line (mode and model ids only) to
the `asec.ai` logger at worker startup.

`GET /admin/system` adds an `ai` object:

```json
{
  "mode": "FULL",
  "relevance": {"configured": true, "model_id": "relevance-model"},
  "proposal": {"configured": true, "model_id": "proposal-model"}
}
```

The existing pause switches are unchanged. `/admin/config` keeps redacting all
values; the API key never appears in it, in `/admin/system`, in a log line, in
an error, in a test fixture or in `repr`.

## Provenance

The adapter rejects a response whose `model_id` differs from the configured
model. A relevance or proposal failure is retryable and is never recorded as a
valid `IRRELEVANT` decision or an empty result. Retryable HTTP statuses are
`429` and `5xx`; other non-2xx responses fail immediately.

## Trying it locally

The test suite uses a stdlib loopback model server; no external service or new
dependency is needed:

```sh
python -m pytest tests/test_ai_settings.py
```

To run a local model, start the standalone model service and point the backend
at it. Fake mode needs no model or network access:

```sh
python -m model_service serve                 # fake mode: model_id fake-model
```

```sh
AI_BASE_URL=http://127.0.0.1:9000
AI_MODEL_ID=fake-model
AI_PROMPT_VERSION=prompt-v2
```

`AI_MODEL_ID` must equal the service's reported model id
(`MODEL_SERVICE_FAKE_MODEL_ID` in fake mode or `MODEL_SERVICE_OLLAMA_MODEL` in
Ollama mode) and `AI_PROMPT_VERSION` must equal `MODEL_SERVICE_PROMPT_VERSION`
(the service rejects other prompt versions with HTTP 400). Leave `AI_API_KEY`
unset unless `MODEL_SERVICE_API_KEY` is set, in which case both must match. See
[`MODEL_SERVICE.md`](MODEL_SERVICE.md) for Ollama setup, the service environment
variables and prompt versioning. The worker logs `AI mode=FULL ...` once at
startup. With the variables absent the same worker logs `AI mode=OFF ...` and
makes no model call.

## Privacy boundary and local evaluation

The worker's `HttpModelAdapter` masks personal-data shapes and rejects raw
Discord identifiers before calling the service. The local evaluation CLIs
(`try`, `compare`, `realcheck`) and the standalone service share the same
privacy boundary (`model_service/privacy.py`): PII shapes including institute
roll numbers are masked before every model call, raw Discord identifiers are
rejected, source inputs are never mutated, and persisted reports/state/diagnostics
redact free text including model-generated summaries and rendered metadata.
The `compare` and `realcheck` checkpoints are v2, kind-tagged files keyed by
the full sanitized request/cache identity, and failed calls are never cached or
reused. See [`MODEL_SERVICE.md`](MODEL_SERVICE.md#privacy-boundary) and
[`MODEL_SERVICE.md`](MODEL_SERVICE.md#known-limitation-evaluation-instructions-differ-from-production)
for the request boundary and the known `DEFAULT_INSTRUCTIONS` divergence
between evaluation requests and production `CLASSIFICATION_POLICY`/
`PROPOSAL_PROMPT` instructions.
