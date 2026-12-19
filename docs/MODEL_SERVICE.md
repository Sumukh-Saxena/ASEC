# Model Service

`model_service/` is a standalone standard-library HTTP service that implements ASEC's existing AI transport contract:

- `POST /v1/relevance`
- `POST /v1/proposals`
- `GET /healthz`

It has two modes:

- `fake`: deterministic rule-based responses, no network access. Used by tests, demos and `compare --dry-run`.
- `ollama`: calls a local Ollama server at `MODEL_SERVICE_OLLAMA_URL` using `/api/tags` for the model digest and `/api/chat` with `stream: false`, `temperature: 0`, a JSON-schema `format`, `num_ctx`, `num_predict` and `keep_alive`.

The service is stateless. It never writes to the database, never calls Discord and never stores requests or responses. Prompts are loaded at startup from `model_service/prompts/`.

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

Set `MODEL_SERVICE_API_KEY` to require `Authorization: Bearer <key>` on POST endpoints. The comparison uses constant-time comparison; do not place the key in source code, logs, tests or documentation.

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

`model_version` is `fake-1` in fake mode and the matching Ollama tag's digest from `/api/tags` in Ollama mode. The service reports `MODEL_SERVICE_OLLAMA_MODEL` (or `MODEL_SERVICE_FAKE_MODEL_ID`) as `model_id`; the backend's `HttpModelAdapter` rejects any mismatch.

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

Use `local_scratch/`, `*.scratch.json` or `*.compare-state.json` patterns in `.gitignore` so local scratch files stay untracked. Never put real chat exports in the repo. `try` uses `MODEL_SERVICE_OLLAMA_URL` and optional `--timeout-seconds`.

## Comparing models on the synthetic golden set

```sh
.venv\Scripts\python.exe -m model_service compare --models qwen2.5:3b,llama3.2:3b
.venv\Scripts\python.exe -m model_service compare --dry-run
```

Options:

- `--models a,b,c`: Ollama model tags to compare. Required unless `--dry-run` is used.
- `--dry-run`: run the same harness through fake mode (default label `fake`); used in CI and to validate the harness without Ollama.
- `--state <path>`: checkpoint file. Defaults to a file in the system temporary directory; entries are keyed by golden digest, prompt text digest, prompt version, model label, case id and stage. Existing entries are reused without overwriting their recorded latency.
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

The checkpoint contains only synthetic-case metrics and compact output summaries; it never stores golden message text, full proposal descriptions, secrets or environment values.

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
- `--state <path>`: resumable checkpoint file. Defaults to `asec-model-service-realcheck-state.json` in the system temporary directory. `*.realcheck-state.json` is git-ignored.
- `--timeout-seconds <n>`: per-call timeout bound, greater than 0 and at most 300.
- `--whatsapp-export <file>`: optional original WhatsApp export used only to recover surrounding context for context-required records that have no inline context.
- `--context-window <n>`: number of export messages before and after a matched target to include as context, from 0 to 20 (default `3`).

Reports identify the dataset ID, dataset version, vertical, evaluation identity/digest, model(s), model version(s) and prompt version(s). Invalid model responses (invalid JSON, schema failure, timeout, upstream or contract failure) are recorded as failures, never as `IRRELEVANT` predictions, and are excluded from confusion counts.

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

- Personal-data shapes in message content (emails, phone numbers, government-ID-like numbers and institute roll numbers) are masked before any AI call, using the same shapes as backend masking; raw message text is kept local and never written to the report or state.
- The state file stores only non-text decisions, counts, enums, latency, model version and error category. Keys include mode, model label, dataset ID/version/digest, prompt hash/version, scope, context digest/window for contextual cases, record identity/source location, stage and candidate message IDs, so completed cases are reused only for compatible datasets and models.
- Keep real datasets and any exported reports containing real-chat metadata outside version control.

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

Local run notes: Ollama was already running at `http://127.0.0.1:11434`; `ollama list` showed only `qwen2.5-coder:3b` (no `qwen2.5:3b`), and no model was pulled. `prompt-v2` added the explicit one-decision-per-message rule, clearer EXPLICIT/OPEN/ANNOUNCEMENT examples, and schema constraints (array counts and allowed message ids). It was kept because relevance recall rose from 66.7% to 95.8% and JSON validity rose from 75.0% to 100.0%. Tuning stopped at the first revision clearing the target thresholds (recall at least 95% and validity at least 98%). Runs used synthetic golden cases only with `num_ctx=2048`, `num_predict=1024`, `keep_alive=10m`, timeout 90 seconds and a temporary state file outside the repository. `compare --dry-run` on fake mode reports 100.0% for all metric columns.
