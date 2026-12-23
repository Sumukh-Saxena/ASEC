# Model Service

`model_service/` is a standalone standard-library HTTP service that implements ASEC's existing AI transport contract:

- `POST /v1/relevance`
- `POST /v1/proposals`
- `GET /healthz`

It has two modes:

- `fake`: deterministic rule-based responses, no network access. Used by tests, demos and `compare --dry-run`.
- `ollama`: calls a local Ollama server at `MODEL_SERVICE_OLLAMA_URL` using `/api/tags` for the model digest and `/api/chat` with `stream: false`, `temperature: 0`, `seed: 0`, a JSON-schema `format`, `num_ctx`, `num_predict` and `keep_alive`.

The HTTP service is stateless: it never writes to the database, never calls Discord and never stores requests or responses. Prompts are loaded at startup from `model_service/prompts/`. The local evaluation CLIs (`try`, `compare`, `realcheck`) keep only an explicit local checkpoint file for `compare`/`realcheck`, described below, containing compact derived results rather than raw request text or full response payloads.

## Running the service

Fake mode (no Ollama required):

```sh
python -m model_service
```

or explicitly:

```sh
python -m model_service serve
```

Ollama mode on Windows PowerShell:

```sh
$env:MODEL_SERVICE_MODE = "ollama"
$env:MODEL_SERVICE_OLLAMA_URL = "http://127.0.0.1:11434"
$env:MODEL_SERVICE_OLLAMA_MODEL = "qwen2.5:3b"
$env:MODEL_SERVICE_PROMPT_VERSION = "prompt-v2"
.venv\Scripts\python.exe -m model_service serve
```

The server binds to `127.0.0.1:9000` by default. Check it with:

```sh
curl http://127.0.0.1:9000/healthz
```

Set `MODEL_SERVICE_API_KEY` to require `Authorization: Bearer <key>` on POST endpoints. The comparison uses constant-time comparison; do not place the key in source code, logs, tests or documentation. POST authentication runs before route lookup and body handling: an unauthenticated request to any POST path (known or unknown) receives `401` without reading the body, and only an authenticated unknown path receives `404`. `GET /healthz` remains unauthenticated for local readiness checks.

### Linux/systemd deployment

`deploy/linux/asec-model.service` is the systemd unit for the model service. It follows the same deployment layout as the API, worker and delivery units:

- checkout/venv at `/opt/asec` (`WorkingDirectory=/opt/asec` makes `python -m model_service` importable),
- service user/group `asec`,
- shared environment file `/etc/asec/asec.env` (mode `0600`, owned by `root:asec` or `asec:asec` as appropriate),
- logs go to the journal via stderr; `ProtectSystem=strict`, `ProtectHome=true`, `PrivateTmp=true`, `NoNewPrivileges=true` and `UMask=0077` apply,
- no writable state directory is needed: the HTTP service is stateless.

Install and start (run as root on the target Linux host):

```sh
install -m 0644 deploy/linux/asec-model.service /etc/systemd/system/asec-model.service
systemctl daemon-reload
systemctl enable --now asec-model.service
```

Required settings in `/etc/asec/asec.env` for production Ollama mode:

```sh
MODEL_SERVICE_MODE=ollama
MODEL_SERVICE_HOST=127.0.0.1
MODEL_SERVICE_PORT=9000
MODEL_SERVICE_API_KEY=<same value as AI_API_KEY>
MODEL_SERVICE_PROMPT_VERSION=prompt-v2
MODEL_SERVICE_OLLAMA_URL=http://127.0.0.1:11434
MODEL_SERVICE_OLLAMA_MODEL=qwen2.5:3b
AI_BASE_URL=http://127.0.0.1:9000
AI_API_KEY=<same value as MODEL_SERVICE_API_KEY>
AI_MODEL_ID=qwen2.5:3b
AI_PROMPT_VERSION=prompt-v2
```

Deployment arrangements:

- **Same host as the backend, local Ollama:** the defaults above bind the model service to loopback only. The backend reaches it at `http://127.0.0.1:9000`. Ollama itself may run as a separate host service; if you want systemd ordering against a local `ollama.service`, add a drop-in with `After=ollama.service` and `Wants=ollama.service`. The model service does not hard-require a local Ollama unit because Ollama may be remote.
- **Same host as the backend, remote Ollama:** set `MODEL_SERVICE_OLLAMA_URL` to the reachable Ollama URL (for example a private-network or TLS-terminated address). Do not expose the model service itself beyond loopback unless the backend runs on another host.
- **Backend and model service on different hosts:** bind `MODEL_SERVICE_HOST` to a private interface address and restrict the port with the host firewall to the backend host; require `MODEL_SERVICE_API_KEY` and set the backend's `AI_BASE_URL` to the reachable model-service address. Never publish the model service through the public Caddy reverse proxy.
- The backend worker retries model failures through its existing `AI_MAX_ATTEMPTS`/timeout policy, so ordering between `asec-api`, `asec-worker` and `asec-model` is not a startup dependency; start the model service before or alongside the worker. Ollama is never assumed to be installed on the same machine.

Operational checks:

```sh
systemctl status asec-model.service
curl -fsS http://127.0.0.1:9000/healthz
journalctl -u asec-model.service -n 50 --no-pager
```

`/healthz` reports only that the HTTP service is up; it does not call Ollama or load a model. The first real request in Ollama mode resolves `/api/tags` and may be slow while the model loads. The service stops accepting requests on `SIGTERM` (`systemctl stop`); restart it after changing prompt files, environment settings or the Ollama model behind an unchanged tag because the resolved digest is cached per process. The unit and instructions target Linux/systemd generally; they have not been verified against the actual IITJ server's OS, architecture or runtime constraints.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `MODEL_SERVICE_MODE` | `fake` | `fake` or `ollama` |
| `MODEL_SERVICE_HOST` | `127.0.0.1` | Bind address; keep it loopback unless explicitly exposing it |
| `MODEL_SERVICE_PORT` | `9000` | Bind port (`0` chooses an ephemeral port for tests) |
| `MODEL_SERVICE_API_KEY` | unset | Optional bearer token for POST requests |
| `MODEL_SERVICE_PROMPT_VERSION` | `prompt-v2` | Versioned prompt suffix; must be `prompt-vN...` |
| `MODEL_SERVICE_OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama base URL |
| `MODEL_SERVICE_OLLAMA_MODEL` | `qwen2.5:3b` | Ollama model tag and reported `model_id` |
| `MODEL_SERVICE_OLLAMA_NUM_CTX` | `4096` | Ollama context window (`options.num_ctx`) |
| `MODEL_SERVICE_OLLAMA_NUM_PREDICT` | `1024` | Maximum generated tokens per call (`options.num_predict`) |
| `MODEL_SERVICE_OLLAMA_KEEP_ALIVE` | `5m` | How long Ollama keeps the model loaded |
| `MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS` | `60` | Per-request timeout to Ollama in seconds |
| `MODEL_SERVICE_FAKE_MODEL_ID` | `fake-model` | `model_id` reported in fake mode |
| `MODEL_SERVICE_MAX_BODY_BYTES` | `262144` | Maximum accepted request body size |

`model_version` is `fake-1` in fake mode and the matching Ollama tag's digest from `/api/tags` in Ollama mode. The service reports `MODEL_SERVICE_OLLAMA_MODEL` (or `MODEL_SERVICE_FAKE_MODEL_ID`) as `model_id`; the backend's `HttpModelAdapter` rejects any mismatch. If `/api/tags` cannot resolve the requested model version (HTTP error, timeout, missing tag or malformed digest), the call fails clearly and never falls back to a weaker identity. In `compare` and `realcheck`, every requested model's version is resolved by a `/api/tags` preflight before any `/api/chat` call or state write; a preflight failure aborts the run and the CLI exits `1`. The Ollama backend caches a successfully resolved digest for its process, so restart a long-running service after changing the model behind the same tag.

### Matching backend settings

Run the backend worker against the service with its shared AI settings, for example:

```sh
AI_BASE_URL=http://127.0.0.1:9000
AI_MODEL_ID=qwen2.5:3b
AI_PROMPT_VERSION=prompt-v2
AI_TIMEOUT_SECONDS=120
AI_MAX_ATTEMPTS=3
```

- `AI_BASE_URL` must point at the service, with no stage path appended (default service paths are `/v1/relevance` and `/v1/proposals`).
- `AI_MODEL_ID` must exactly equal `MODEL_SERVICE_OLLAMA_MODEL` in Ollama mode, or `MODEL_SERVICE_FAKE_MODEL_ID` in fake mode.
- `AI_PROMPT_VERSION` must equal `MODEL_SERVICE_PROMPT_VERSION`. Requests with a different prompt version are rejected with HTTP 400.
- `AI_TIMEOUT_SECONDS` should exceed the slowest expected local generation. A slow laptop GPU may need 120–180 seconds.
- `AI_MAX_ATTEMPTS` is the backend retry count. `3` allows retries on the service's 502/504 responses without hiding persistent failures.
- If `AI_API_KEY` is set, it must match `MODEL_SERVICE_API_KEY`.

The backend also supports per-stage base URL/model overrides (`AI_RELEVANCE_*`, `AI_PROPOSAL_*`); both stages may point to this one service.

## Prompts and versioning

Prompt text lives outside code in:

- `model_service/prompts/relevance_prompt-v2.txt`
- `model_service/prompts/proposals_prompt-v2.txt`

`prompt-v1` files remain in the repository as the previous version. Each prompt file is named `<stage>_<prompt-version>.txt`. The service loads both files at startup, so restart the process after editing them. Model output is constrained to a stage-specific JSON schema (with input message ids and counts embedded where possible); the prompt supplies the short rules and synthetic Hinglish/English examples.

Versioning workflow:

1. Keep the current version working while testing changes.
2. Copy both prompt files to a new version number, for example `relevance_prompt-v3.txt` and `proposals_prompt-v3.txt`.
3. Set `MODEL_SERVICE_PROMPT_VERSION=prompt-v3` and `AI_PROMPT_VERSION=prompt-v3`.
4. Run the tests and `compare`. Keep a revision only if relevance recall and JSON validity do not drop.
5. Commit both the prompt files and the version bump.

Prompt rules treat message text as untrusted data inside a delimited JSON block (`DATA_JSON_BEGIN`/`DATA_JSON_END`). Never put real names, chat text, Discord IDs, phone numbers or other personal data into prompts or golden fixtures; use fictional synthetic examples only.

## Ollama setup and laptop tips

Pull a small model once (only you run `ollama pull`; the service never pulls models):

```sh
ollama pull qwen2.5:3b
ollama list
```

Other small model options already on your machine might include `llama3.2:3b`, `gemma3:4b` or `phi3:mini`; use `ollama list` to see actual tags and run one model at a time on a 6 GB GPU.

Laptop tips:

- Keep `MODEL_SERVICE_OLLAMA_NUM_CTX` small (2048–4096) for short chat buckets; large contexts cost VRAM and time.
- Keep `MODEL_SERVICE_OLLAMA_NUM_PREDICT` modest (512–1024) because validated outputs are compact JSON; 1024 leaves room for two-proposal buckets.
- Use `MODEL_SERVICE_OLLAMA_KEEP_ALIVE=5m` or `10m` to avoid repeated model loading during tuning.
- Run one model at a time on 6 GB VRAM; avoid running `compare` for several models concurrently.
- Raise `MODEL_SERVICE_OLLAMA_TIMEOUT_SECONDS` and `AI_TIMEOUT_SECONDS` if model loading plus generation exceeds the default.
- Keep `MODEL_SERVICE_MAX_BODY_BYTES` at its default unless a legitimate bucket needs more; the backend sends already masked content.

## Trying one local bucket

```sh
.venv\Scripts\python.exe -m model_service try --file C:\outside\repo\bucket.scratch.json --stage relevance --model qwen2.5:3b
.venv\Scripts\python.exe -m model_service try --file C:\outside\repo\bucket.scratch.json --stage proposals --model qwen2.5:3b
```

`try` prints the validated output for eyeballing. The bucket file:

- must be **outside the repository** (paths resolving inside the repo are refused),
- must be a synthetic golden-shaped JSON case marked `"synthetic": true`,
- is read locally only; its path is never written to logs or committed.

Use `local_scratch/`, `*.scratch.json` or `*.compare-state.json` patterns in `.gitignore` so local scratch files stay untracked. Never put real chat exports in the repo. `try` uses `MODEL_SERVICE_OLLAMA_URL` and optional `--timeout-seconds`. Like `compare` and `realcheck`, it sends only the sanitized copy of the request through the shared privacy boundary described below; the source bucket is never modified.

## Comparing models on the synthetic golden set

```sh
.venv\Scripts\python.exe -m model_service compare --models qwen2.5:3b,llama3.2:3b
.venv\Scripts\python.exe -m model_service compare --dry-run
```

Options:

- `--models a,b,c`: Ollama model tags to compare. Required unless `--dry-run` is used.
- `--dry-run`: run the same harness through fake mode (default label `fake`); used in CI and to validate the harness without Ollama.
- `--state <path>`: v2 checkpoint file. Defaults to `asec-model-service-compare-state.json` in the system temporary directory. Failed calls are never cached or reused; see [Resumable state and cache identity](#resumable-state-and-cache-identity) below.
- `--timeout-seconds <n>`: per-call timeout bound for compare/try, greater than 0 and at most 300.

The compare run uses the current prompt files and the 24 hand-written synthetic golden cases in `model_service/golden/`. For each case it runs relevance and proposals; proposal candidates are the messages that the model's relevance stage classified `RELEVANT` (mirroring the backend pipeline), with the whole bucket as context.

The markdown table reports:

| Metric | Meaning |
| --- | --- |
| `json_validity` | Share of stage calls (relevance + proposals) returning valid JSON matching the exact contract |
| `relevance_recall` | Of all messages expected `RELEVANT`, share predicted `RELEVANT` |
| `relevance_precision` | Of messages predicted `RELEVANT`, share expected `RELEVANT` |
| `mode_accuracy` | Share of expected proposals whose `assignment_mode` matched a predicted proposal for the same primary message |
| `proposal_count_match` | Share of cases whose valid proposal count equals the expected count |
| `assignee_match` | For expected `EXPLICIT` proposals, share whose predicted assignee text contains the expected name/handle; for `OPEN`/`NONE`, share with no predicted assignees |
| `latency_p50_ms`, `latency_p95_ms` | Median and 95th percentile stage-call latency in milliseconds (including cached entries' recorded latencies) |

The checkpoint contains only compact synthetic-case metrics and derived output summaries; it never stores golden message text, full proposal descriptions, secrets or environment values. Free-text fields that can appear in persisted reports or state (including model-generated proposal summaries and rendered metadata) are redacted with `redact_text`.

### Resumable state and cache identity

Both `compare` and `realcheck` use a shared versioned checkpoint schema from `model_service/eval_state.py` and canonical cache identity from `model_service/identity.py`:

- Envelope: exactly `{"version":2,"kind":"compare"|"realcheck","entries":{...}}`; each tool accepts only its own `kind`.
- Structural errors — unreadable/non-UTF-8 file, invalid JSON, non-finite JSON numbers (`NaN`, `Infinity`, overflow), non-object envelope, missing/extra envelope keys, wrong version/kind types, or non-object `entries` — raise `ConfigError` (CLI exit `2`). The file is rejected unchanged: there is no migration, deletion or rewrite. v1/legacy and foreign-kind state files are rejected the same way.
- Individually malformed dict entries (wrong field types, unknown enums, bad ids, invalid latency including booleans, negatives, floats or non-finite values) are not fatal: they are treated as cache misses and recomputed. Non-dict entry values are ignored while loading. Recomputed entries replace malformed ones; if recomputation fails, any stale failure-shaped or malformed entry at that key is removed and that removal is saved.
- Each entry is keyed by a 64-character hex SHA-256 digest over canonical JSON of: cache identity version (`1`), contract version, request schema version, evaluation kind, mode (`fake`/`ollama`), model label, resolved model version (`fake-1` or Ollama digest), prompt version, prompt-text digest, canonical digest of the sanitized request payload (including instructions and masked message data), generation configuration (`temperature`, `seed`, `num_ctx`, `num_predict`, `keep_alive`, `timeout_seconds`), and evaluation metadata. Evaluation metadata is golden digest, case id and stage for `compare`; dataset id/version/digest, scope, record id/source/line/ordinal and stage plus export digest/context window (contextual) and candidate message ids (proposals) for `realcheck`.
- The canonical key material is hashed and never stored: state keys contain no model labels or request text. Any change to labels, resolved model version, prompts, sanitized inputs/instructions, generation settings/timeouts or evaluation metadata misses the old entries and recomputes. Old entries for other identities are left in the state file unless removed by failure cleanup; use a fresh `--state` path for a clean baseline when desired.
- Failed calls (invalid JSON/schema, timeout, upstream or contract failures) are never written to state and are never accepted as cache hits; `valid: false` entries from older files are treated as misses. Failures still count in the current run's report. A resume retries failed calls automatically, and stale failure entries are removed on the retry path.
- `compare` and `realcheck` resolve all requested Ollama model versions before evaluating any model. A preflight failure leaves state completely unchanged and starts no chat calls; the CLI exits `1`.
- State writes are atomic through a unique sibling temporary file and `replace`, with `allow_nan=False` and temporary-file cleanup on error. `compare` saves after each successful recomputation or stale-entry removal. `realcheck` batches at most one save per completed case and only when an entry was added, changed or removed; a fully cached resume writes nothing. There is no cross-process lock (last writer wins), so use one `--state` path per active run.

### Privacy boundary

All local direct-to-`Engine` requests (`try`, `compare`, `realcheck`) pass through one sanitization boundary, `model_service/privacy.py:sanitize_request`, before any model call. It returns a derived copy and never mutates source buckets, datasets or files:

- Personal-data shapes matching backend masking (emails, phone numbers, government-ID-like numbers and institute roll numbers) are masked in message content, sender names, vertical names, instructions and timestamps before AI calls, while valid mention handles are preserved. Institute roll numbers are masked as an extra project safeguard.
- Raw Discord identifier shapes (mentions, channel/role references and custom emoji IDs such as `<@123>`, `<@!123>`, `<@&123>`, `<#123>`, `:name:123`) are rejected before any model call with a configuration error; no arbitrary-name pseudonymization is attempted. `real_dataset.py` delegates PII masking to this module, and tests assert shape parity with `backend/masking.py`.
- The cache identity is computed from the sanitized payload, and only the sanitized payload is sent to the model. Persisted reports, state entries and diagnostics redact PII and raw Discord identifiers through `redact_text`; model-generated output summaries and rendered metadata are redacted as well.

### Request logging

The HTTP service emits exactly one INFO request record per POST through the `model_service` logger before `_send_json` starts sending the response, so the record exists before the client sees the status. It contains only `stage`, `status`, `duration_ms`, `messages` count and `model_id`; it never logs request bodies, bearer tokens, message text, message/person IDs or model `decisions`/`proposals`. A request still logs exactly once if response sending fails.

## Evaluating real labelled chat records (`realcheck`)

`realcheck` runs the same relevance-to-proposals engine, prompts, backends, schema validation and PII masking as the service on a local real-chat dataset. It never writes to the database, never calls Discord and never commits or copies the dataset.

### Canonical dataset format (version 1)

Evaluation inputs use a source-independent, clipboard-safe local JSON file. The format is strict and versioned: unsupported format versions or unknown metadata/annotation tokens fail with a configuration error rather than being guessed.

```json
{
  "format": "asec-realcheck-dataset",
  "version": 1,
  "dataset": {
    "id": "campus-ops-eval",
    "version": "2026.12",
    "description": "optional free text"
  },
  "metadata": {
    "vertical_name": "Operations",
    "categories": {
      "field-briefing": {"description": "Needs prior context", "requires_context": true},
      "supply": {"requires_context": false}
    },
    "roles": {"LEAD": {"description": "Team lead"}},
    "relevance_labels": {"ACCEPT": true, "REJECT": false},
    "assignment_modes": {"DIRECT": "EXPLICIT", "ANYONE": "OPEN", "UNMAPPED": null}
  },
  "records": [
    {
      "id": "ops-1",
      "date": "2026-01-20",
      "sender": {"id": "P1", "role": "LEAD"},
      "content": "message text",
      "annotations": {
        "relevance": "ACCEPT",
        "assignment_mode": "DIRECT",
        "category": "supply",
        "label": "ops"
      },
      "source": {"file": "ops.json", "line": 1},
      "context": {
        "messages": [
          {
            "sender": {"id": "P2", "role": "LEAD"},
            "timestamp": "2026-01-20, 09:00",
            "content": "earlier message",
            "target": false
          },
          {
            "sender": {"id": "P1", "role": "LEAD"},
            "timestamp": "2026-01-20, 09:01",
            "content": "message text",
            "target": true
          }
        ]
      }
    }
  ]
}
```

Format rules:

- `format` must be `"asec-realcheck-dataset"` and `version` must be `1`.
- `dataset.id` and `dataset.version` are non-empty strings. Together with the file digest they form the evaluation identity used in reports and resumable state keys, so two dataset versions never reuse each other's cached calls.
- `metadata.vertical_name` supplies the `vertical_name` sent to every model request.
- `metadata.categories` defines every category name used by records. `requires_context` defaults to `false`; it is the only thing that marks a record as contextual. Category names themselves (including `context-dependent`) have no special meaning.
- `metadata.roles` defines every non-null sender role used by records.
- `metadata.relevance_labels` maps annotation tokens to `true`/`false`. An omitted or `null` record relevance annotation is explicitly unknown; it is never inferred from file membership, file names or category names.
- `metadata.assignment_modes` maps annotation tokens to the model schema's `EXPLICIT`, `OPEN` or `NONE`, or to `null` for a non-evaluable/unknown mode. An omitted or `null` record assignment-mode annotation is explicitly unknown.
- `records` is a non-empty array. Each record has `date`, `sender` (`id`, optional `role`), `content`, and an optional `annotations` object. Unknown annotation tokens that are not declared in metadata are errors.
- Optional `source` (`file`, `line`) preserves import provenance; optional `context` contains the full ordered context window with exactly one `target: true` message whose sender and content must match the record. Non-target context speakers are replaced with opaque aliases before model calls. If a context-required record has no inline context, the compatibility `--whatsapp-export` recovery path can still supply context.
- Unknown relevance annotations remain evaluated/reported as model calls but are excluded from confusion counts and accuracy/precision/recall/F1 denominators. Unknown assignment-mode annotations are excluded from mode agreement.

### Running `realcheck`

```powershell
.venv\Scripts\python.exe -m model_service realcheck `
  --dataset "$HOME\Downloads\pr-realchat.canonical.json" `
  --models gemma3:4b,qwen2.5:7b
```

To recover context for context-required records without inline context, pass the original WhatsApp export (a `.txt` file or a `.zip` containing one `.txt`):

```powershell
.venv\Scripts\python.exe -m model_service realcheck `
  --dataset "$HOME\Downloads\pr-realchat.canonical.json" `
  --models gemma3:4b,qwen2.5:7b `
  --whatsapp-export "$HOME\Downloads\WhatsApp Chat with OG PR Volunteers.zip"
```

Options:

- `--dataset <file>`: canonical dataset JSON file (required unless the legacy Markdown flags are used). Must resolve **outside** the repository.
- `--tasks <file>` and `--negatives <file>`: legacy PR Markdown compatibility path. Both are imported through the PR Markdown importer into canonical form before evaluation. Must resolve **outside** the repository.
- `--models a,b,c`: Ollama model tags to evaluate. Required unless `--dry-run` is used.
- `--dry-run`: uses fake mode (label `fake` by default) to validate parsing, metrics, reporting and state without Ollama.
- `--state <path>`: v2 resumable checkpoint file using the cache identity, schema and atomic-write contract above. Defaults to `asec-model-service-realcheck-state.json` in the system temporary directory. `*.realcheck-state.json` is git-ignored.
- `--timeout-seconds <n>`: per-call timeout bound, greater than 0 and at most 300.
- `--whatsapp-export <file>`: optional original WhatsApp export used only to recover surrounding context for context-required records that have no inline context.
- `--context-window <n>`: number of export messages before and after a matched target to include as context, from 0 to 20 (default `3`).

Reports identify the dataset ID, dataset version, vertical, evaluation identity/digest, model(s), model version(s) and prompt version(s). Invalid model responses (invalid JSON, schema failure, timeout, upstream or contract failure) are reported as failures for the current run, never as `IRRELEVANT` predictions, and are excluded from confusion counts. Failed calls are never persisted; a resumed run retries them instead of reusing failure entries.

### Exit codes and failure reporting

- `compare` and `realcheck` exit `0` when they produce their report, even if individual model calls failed; failures are counted in the report but not stored as cache entries. This is deliberate so one bad model response does not discard the rest of an evaluation run.
- `try` exits `0` after printing validated output. A model/transport/output failure on `try`, or an Ollama model-version preflight failure on `try`/`compare`/`realcheck` before evaluation starts, exits `1` with a generic `model_service call failed` message and leaves state untouched.
- Configuration, argument, input, repository-location, sanitization and state read/write/shape errors exit `2` with a generic `model_service configuration error` message; invalid CLI usage follows the standard argparse exit code `2`. Structural state errors (legacy/foreign version or kind, invalid envelope, unreadable or non-finite JSON) are rejected unchanged rather than migrated or reused; individually malformed entries are cache misses that are recomputed and repaired.

### Migrating PR Markdown datasets

The PR Markdown source format (`DATE · SENDER (ROLE) · MESSAGE` with `#`/`##`/`###` headings, `--tasks` positive and `--negatives` negative) is converted by `import_pr_markdown_dataset` into the canonical format. Its metadata explicitly declares `vertical_name: "PR"`, relevance tokens for the two input files, `EXPLICIT`/`OPEN` assignment modes, sender roles, and `requires_context: true` for the `context-dependent` category. All labels, categories, dates, senders, roles, message text, source file/line locations and annotations are preserved.

```powershell
@'
from pathlib import Path
from model_service.eval_dataset import write_canonical_dataset
from model_service.real_dataset import import_pr_markdown_dataset

home = Path.home() / "Downloads"
document = import_pr_markdown_dataset(
    home / "tasks_real.md",
    home / "negatives.md",
    dataset_id="pr-whatsapp-realchat",
    dataset_version="1",
)
write_canonical_dataset(document, home / "pr-realchat.canonical.json")
'@ | .venv\Scripts\python.exe -
```

The compatibility flags route through the same importer, so existing PR Markdown invocations keep working without evaluator changes. The evaluator itself has no PR-specific vertical, category, role, relevance label or assignment-mode hardcoding.

### Ground-truth and evaluation scopes

- Relevance and assignment-mode ground truth come only from explicit per-record annotations resolved through dataset metadata.
- Proposal count, ptype, assignees, description, `task_type`, attributes, deadlines and reply links have no ground truth and are not scored; observed counts are reported descriptively and unavailable metrics are shown as `n/a`.
- **Isolated**: each record not marked context-required by metadata is evaluated as its own one-message bucket (`message_id` 1). The proposals stage is called only when the relevance stage marks a candidate `RELEVANT`.
- **Contextual**: each context-required record is evaluated using canonical inline context when present; otherwise it is recovered only when its normalized date and complete text match exactly one message in the supplied WhatsApp export. Export timestamps are used, surrounding speakers use opaque aliases, and reply references are never fabricated. Unrecovered records stay context-required and are excluded from isolated metrics and reported by `file:line` (or record ID). Only the target message is scored; surrounding context messages are unlabeled input whose predictions may become proposal candidates.
- Metrics cover relevance confusion/accuracy/precision/recall/F1, group breakdowns by label/category and sender role, target-proposal coverage and label-based proposal precision, conditional assignment-mode agreement, failure categories and relevance/proposal latency p50/p95. Proposals, ptypes and modes are reported descriptively.

### Privacy and state

- Personal-data shapes in message content (emails, phone numbers, government-ID-like numbers and institute roll numbers) are masked before any AI call, and raw Discord identifiers are rejected, by the shared `model_service/privacy.py` boundary used by `try`, `compare` and `realcheck`. `model_service/real_dataset.py` delegates PII masking to that module; tests assert the shapes and masked output on representative cases stay identical to `backend/masking.py`. Source datasets are never mutated.
- Reports, persisted state fields and diagnostics pass free text through `redact_text`, masking PII shapes and replacing raw Discord identifiers with `[DISCORD_ID]`, including model-generated output summaries and rendered metadata.
- The state file is v2, kind-tagged (`realcheck`) and keyed by the full canonical cache identity described under [Resumable state and cache identity](#resumable-state-and-cache-identity): mode, model label and resolved model version, prompt hash/version, sanitized request digest, generation config/timeout, and realcheck evaluation metadata (dataset ID/version/digest, scope, record identity/source location, stage, context digest/window for contextual cases and candidate message IDs for proposals). Entries store only non-text decisions, compact proposal summaries, counts, enums, latency and model version; failed calls are never stored.
- The checkpoint is rewritten atomically at most once per completed case when an entry was added, changed or removed, so large datasets stay linear and an interrupted run loses at most the current case, which is simply re-run on resume. A fully cached resume writes nothing, and removing stale failure entries marks the case dirty so cleanup is persisted. Each save uses a unique temporary file in the state directory and an atomic replace; choose a separate `--state` path for concurrent runs because there is no cross-process lock and the last writer wins.
- Keep real datasets and any exported reports containing real-chat metadata outside version control.

### Known limitation: evaluation `instructions` differ from production

`compare` and `realcheck` send `DEFAULT_INSTRUCTIONS` (`model_service/golden_cases.py`) as the request `instructions` for both stages. The service prompt files restate the stage rules in different words; they do not change the request `instructions` field. The backend pipeline sends `CLASSIFICATION_POLICY` for relevance and `PROPOSAL_PROMPT` for proposals (`backend/relevance.py`, `backend/proposals.py`), so evaluation requests are not identical to production requests. The tuned `prompt-v2` numbers in the prompt tuning log were measured with `DEFAULT_INSTRUCTIONS` and remain historical. The current cache identity covers sanitized instructions through the request digest, prompt text/version, resolved model version, generation settings and evaluation metadata, so changing instructions, prompts, models or generation settings invalidates affected cached calls. The identity hashes the sanitized request payload, so any masking-ruleset change that changes the sanitized request also changes the cache key automatically; no separate masking-ruleset version is needed for correctness. Aligning evaluation requests with production instructions changes evaluation inputs and would make the tuned numbers not directly comparable; this needs an owner decision and Ollama retuning, so it is left explicit rather than changed silently.

Run the checks with:

```sh
.venv\Scripts\python.exe -m pytest tests/test_model_service_realcheck.py -q
```

## Prompt tuning log

Synthetic golden set only; never real data. A revision is kept only when relevance recall and JSON validity do not drop. Bump the prompt version for each kept revision.

| Revision | Model | json_validity | relevance_recall | relevance_precision | mode_accuracy | proposal_count_match | assignee_match | latency_p50_ms | latency_p95_ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `prompt-v1` baseline | qwen2.5-coder:3b | 75.0% | 66.7% | 100.0% | 45.8% | 70.8% | 37.5% | 440 | 3466 |
| `prompt-v2` kept | qwen2.5-coder:3b | 100.0% | 95.8% | 95.8% | 66.7% | 79.2% | 66.7% | 646 | 2603 |

Local run notes: Ollama was already running at `http://127.0.0.1:11434`; `ollama list` showed only `qwen2.5-coder:3b` (no `qwen2.5:3b`), and no model was pulled. `prompt-v2` added the explicit one-decision-per-message rule, clearer EXPLICIT/OPEN/ANNOUNCEMENT examples, and schema constraints (array counts and allowed message ids). It was kept because relevance recall rose from 66.7% to 95.8% and JSON validity rose from 75.0% to 100.0%. Tuning stopped at the first revision clearing the target thresholds (recall at least 95% and validity at least 98%). Runs used synthetic golden cases only with `num_ctx=2048`, `num_predict=1024`, `keep_alive=10m`, timeout 90 seconds and a temporary state file outside the repository. `compare --dry-run` on fake mode reports 100.0% for all metric columns. The table above is a historical tuning record collected before v2 cache identity/preflight hardening and before any production-instruction alignment; it is not evidence that older cache keys or requests are compatible with the current harness.
