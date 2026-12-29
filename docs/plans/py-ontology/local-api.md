<!--
SPDX-FileCopyrightText: Copyright (c) 2026, Shamit Verma
SPDX-License-Identifier: Apache-2.0
-->

# Py-Ontology usage guide

Install `py-ontology` from [PyPI](https://pypi.org/project/py-ontology/) or
use the [development wheel](implementation-plan.md#try-the-development-wheel)
in a Python 3.12 or 3.13 virtual environment. Run
`py-ontology start --data-dir ./ontology-data` from a terminal.
On a new instance, enter your administrator email and a password
of 12 to 1,024 characters. The terminal asks for the password twice and
hides what you type. Use the exact loopback URL printed by the service.

For unattended setup, provide both `AUTO_ONTOLOGY_ADMIN_EMAIL` and
`AUTO_ONTOLOGY_ADMIN_PASSWORD` through your process environment or supply
the corresponding [settings](architecture.md#configuration). Remove the
initial password from the environment after setup. Startup ignores these
values once accounts exist. There is no public sign-up or setup endpoint.

## Configure models at startup

Choose one method below, or [save your settings in the browser](#configure-an-instance-in-the-browser).
The examples use two local servers that need no credentials. Replace the
URLs and model IDs with those of your providers. Stop the service with
Ctrl+C before starting it again in the same directory.

The **reasoning model** must support structured output and tool calls.
The **embedding model** indexes the catalog and matches questions to it.
Its OpenAI-compatible embeddings API must accept `input_type` (`query` and
`passage`), `modality` and `truncate`. You can use the same server for
both roles if it serves both models. Always select the embedding model
explicitly. Choose trusted servers because ingestion and chat can send
schema details, sample values, prompts and results to them.

### Environment variables

The standalone package reads the process environment. It does not search
for a `.env` file or infer a provider from an API key. In a POSIX shell,
export the settings before running the CLI or your Python program.

```sh
export REASONING_ENDPOINT=http://127.0.0.1:8080/v1
export REASONING_MODEL=chat-model
export EMBED_ENDPOINT=http://127.0.0.1:8081/v1
export EMBED_MODEL=embedding-model
py-ontology start --data-dir ./ontology-data
```

In PowerShell, set each variable with `$env:REASONING_MODEL = "chat-model"`
and the corresponding names above. If authentication is required, supply
`REASONING_API_KEY` and `EMBED_API_KEY` through the process environment.
Keep keys out of command arguments, shell history and version control.

If the roles share a server, you can set `DEFAULT_MODELS_ENDPOINT`,
`DEFAULT_MODELS_MODEL` and optionally `DEFAULT_MODELS_API_KEY`. The default
model supplies reasoning. Set `EMBED_MODEL` separately. An explicit
`EMBED_ENDPOINT` pointing to another URL needs its own credentials.

### Command-line flags

Since 1.5.1, `py-ontology start` accepts four model flags. Check your
installation with `py-ontology --version` and `py-ontology start --help`.

```sh
py-ontology start --data-dir ./ontology-data \
  --reasoning-endpoint http://127.0.0.1:8080/v1 --reasoning-model chat-model \
  --embed-endpoint http://127.0.0.1:8081/v1 --embed-model embedding-model
```

With the environment above, try another reasoning model at the same
endpoint for one session. This keeps its API key and leaves embeddings
unchanged.

```sh
py-ontology start --data-dir ./ontology-data --reasoning-model chat-b
```

If you change an endpoint URL, also pass its model flag. The old key
will not follow the model to another URL. For a provider requiring
authentication, set its endpoint and key together in the environment
and pass the model ID on the CLI. There are no API key flags.

### TOML file

Save this as `ontology.toml`. Use a shell without model environment
variables to try the file on its own.

```toml
data_dir = "./ontology-data"

[reasoning]
endpoint = "http://127.0.0.1:8080/v1"
model = "chat-model"

[embedding]
endpoint = "http://127.0.0.1:8081/v1"
model = "embedding-model"
```

Run `py-ontology start --config ontology.toml`. To switch the reasoning
model for one launch, use `py-ontology start --config ontology.toml --reasoning-model chat-b`.
Relative paths in the file use the file's directory. If you include an
`api_key` in a role's section, keep the file private.

### Python

To reopen the instance you initialized above, run this script from the
same working directory with the environment variables from the first
example. Set the model IDs in code and read each URL with its matching
key from the environment.

```python
import os

from py_ontology import ModelEndpoint, OntologyService

with OntologyService(
    data_dir="./ontology-data",
    reasoning=ModelEndpoint(
        endpoint=os.environ["REASONING_ENDPOINT"],
        model="chat-model",
        api_key=os.getenv("REASONING_API_KEY"),
    ),
    embedding=ModelEndpoint(
        endpoint=os.environ["EMBED_ENDPOINT"],
        model="embedding-model",
        api_key=os.getenv("EMBED_API_KEY"),
    ),
) as service:
    print(service.url, flush=True)
    service.wait()
```

Only pass keys intended for the URLs in your script. You can also pass
`OntologyService(config="ontology.toml")` or use `OntologyService()` with
environment variables. For a fresh instance, see the
[Python example with administrator and source settings](architecture.md#python-service).

### Which settings take priority?

For each role, explicit CLI flags or Python arguments take priority over
the process environment, then TOML, then saved browser settings, then
defaults. Startup settings make that role read-only in **Settings → Models**
until you restart without the override. The saved values stay intact.

- A model flag alone uses the endpoint from the environment or TOML.
  If you only saved the endpoint in the browser, pass both flags.
- Environment variables for a role replace its TOML section as a unit.
  Setting only `REASONING_API_KEY` cannot complete a TOML section. Supply
  the matching endpoint and model in the environment too. Alternatively,
  pass both flags and supply the role's key only to that command in a
  clean environment.
- An explicit Python `ModelEndpoint` supplies the entire role. Pass its
  key explicitly when needed.

### Optional models

The CLI flags cover reasoning and embeddings. Use browser settings,
environment variables, TOML or Python for the remaining roles.

| Role | Environment prefix | TOML section or Python keyword | Default |
| --- | --- | --- | --- |
| Non-reasoning chat | `NON_REASONING_` | `non_reasoning` | Uses the reasoning model. |
| [SQL reviewer](#choose-an-sql-reviewer) | `REVIEWER_` | `reviewer` | Uses the model that generated the SQL. |
| Reranking | `RERANK_` | `rerank` | Off. Configure a model and set `RERANK_ENABLED=true` or `rerank_enabled=True` in Python. |

Append `ENDPOINT`, `MODEL` and, if needed, `API_KEY` to each prefix.
See [DeepSeek thinking](#use-deepseek-flash-for-chat) for chat-specific settings.

### Change the embedding model

Changing the embedding model or endpoint can make the current index
incompatible even if the vectors have the same length. If **Setup status**
shows **Reindex required**, choose **Reindex** in the browser. Alternatively,
stop the service and use the same embedding settings for the rebuild and
the next launch. With the TOML file above, these commands switch to
`embed-b` at the configured embedding endpoint.

```sh
py-ontology reindex --config ontology.toml --embed-model embed-b
py-ontology start --config ontology.toml --embed-model embed-b
```

`reindex` also accepts `--embed-endpoint` with `--embed-model`. Rebuilding
sends catalog and indexed document text to the selected service. The new
index persists after the command exits, so update your usual configuration
to match. Switching back can require another rebuild. Rotating a key alone
does not change the index. See [rebuild options and recovery](implementation-plan.md#rebuild-local-vectors).

## Configure an instance in the browser

The service starts ingestion automatically for existing
connections once the required models are available. Check which services
you trust before starting a configured instance. Models may receive schema
details, sample values, questions and query results. A saved compilation
pause survives the upgrade and still permits catalog ingestion.

1. Open the printed URL and sign in with the administrator account.
   FastAPI serves the compiled application and handles authentication
   and permissions on the same port.
2. In **Settings → Models**, enter the endpoint URL and model ID for
   **Reasoning** and **Embeddings**. For example, use your provider's
   OpenAI-compatible base URL ending in `/v1`. Supply an API key only
   when required. The non-reasoning role inherits the reasoning model
   unless you configure a separate model. Reranking is optional.
3. Choose **Test** to probe without saving. Chat probes check structured
   output and tool calls. A separate [SQL reviewer](#choose-an-sql-reviewer)
   only needs structured output. Embedding probes check query and passage vectors.
   **Save** repeats the probe before applying the change. A failed test
   leaves the saved settings intact.
4. In **Settings → Connections**, choose **Add Connection**. Supply the
   connection fields and scope for the selected connector. For SQLite
   or DuckDB, enter a name and the absolute path to an existing file
   outside the instance directory. Enter a local filesystem path such as
   `C:\Data\sales.sqlite` on Windows or `/home/me/data/sales.sqlite` on
   Linux. The service opens it read-only.
   Choose **Test Connection**, then **Create**. Use a read-only account
   for remote sources.
5. Review **Setup status** for missing settings, pending ingestion,
   compilation and [reindexing](implementation-plan.md#rebuild-local-vectors).
   Once a source shows **ready**, open **Chat** and ask a question.
   If Chat is already open, the input appears automatically. You can
   inspect the generated SQL and results and reopen the conversation
   after a restart.

Startup settings take precedence for the roles you supply. A source list
supplied at startup replaces the entire browser-managed list for that run.
To edit managed values in the browser, restart without those overrides.

The first browser save creates an owner-only `settings.key` in the data
directory. Saved model and connection details use AES-256-GCM encryption
in SQLite. The catalog retains source names and types. Stop the instance
before backing up the complete private directory. Keep the backup private.
Anyone with both the key and database can recover the credentials. If the
service cannot unlock saved settings, restore the matching original key.

## Review a SQLite data dictionary

New SQLite connections start a dictionary automatically after ingestion,
compilation and indexing. The **Setup status** panel shows query readiness
separately from drafting. Keep compilation, profiling and description
generation enabled. Other connectors use ordinary compilation. A connection
test alone registers nothing.

1. On a new connection, leave **Share eligible example values for documentation**
   unchecked unless you have permission to send them to your model. By
   default the dictionary uses names, permitted metadata and summaries.
   This choice applies only to documentation. Ordinary ingestion and chat
   handle sample values separately. For a new connection via API, supply
   `documentation_examples` alongside `connection`. For startup-managed
   sources, the Python and TOML setting `documentation_examples = true`
   opts in all newly registered SQLite sources. The environment equivalent
   is `PY_ONTOLOGY_DOCUMENTATION_EXAMPLES=true`. The default is false.
2. Sign in as an administrator and open **Documentation**. Queries can
   start while the dictionary runs. Earlier installations retain existing
   choices. For a disabled source choose **Set up documentation**, review
   example sharing, then choose **Enable and generate**. Restart resumes
   checkpointed work. A manual refresh starts a new revision. Changing
   the source, scope or reasoning endpoint invalidates example consent.
   Check sharing again after changing models. The SQL reviewer setting
   applies only to chat.
3. Search by table or field. Compare the current text, proposal, cited
   observations and review notes. A model review can still miss a false
   claim. Check the wording before approving. An unresolved field can be
   edited by an owner. A withheld definition has no usable draft.
4. Approve, edit or reject one proposal at a time. Changes to canonical
   definitions update eligible physical and semantic descriptions and queue
   reindexing. Restore creates a new decision in the history. Protected
   bindings cannot be overwritten here. A numerical match describes the
   observed snapshot. Even an approved rule creates no SQL, metric or join.
5. Open **Concepts** to inspect linked definitions separately. Follow
   recorded, derived and related fields to check direction, units and
   granularity. Review the current approval beside the new draft. Edit
   wording or remove an unsupported link before approval. Rejection keeps
   the previous valid approval. Restore selects an earlier approval whose
   dependencies are still valid. A concept decision changes no field,
   executable calculation, certification or join. After schema changes
   refresh the connection and review stale entries again.
6. Choose **Export** and read the coverage warnings before downloading
   native YAML or the Apache Ossie ZIP. Both use current catalog text.
   Pending proposals, sample arrays, rule candidates, custom analyses,
   custom join expressions and SQL attributes are excluded. **Review the
   prose for literal examples before sharing.** The documentation download
   serves a narrower purpose than the full model export. Import merges
   into a compatible catalog. Imported concepts require local review.
   A warning identifies a destination limitation, for example a view that
   cannot identify an object, or a glossary link that Cortex cannot carry.
   Retain native YAML for the approved glossary. A structural error blocks
   the affected file. Check the reported objects, refresh the connection
   and rerun preflight. On HTTP 409 reload before requesting a new file.

To use the updated reviewer on an enabled SQLite source, choose **Refresh
evidence**, check the example setting and choose **Refresh now**. Upgrading
the wheel alone does not rewrite saved definitions. Refresh again after
source or relationship changes. A stale
decision returns HTTP 409. Reload the dictionary before deciding again.
**Disable documentation jobs** stops future passes for this connection
and retains history. Review settings again if you change the source or
model configuration.

A partial run retains completed work. Check the latest run for skipped
checks, a model budget limit or withheld drafts. Correct missing prerequisites
and choose **Refresh evidence** to retry. A failed draft leaves the verified
index available. Reindexing an approved definition can interrupt queries.
SQL view evidence lists sources, joins, filters, grouping, ordering and
field calculations when they can be verified. Unresolved expressions need
owner review. For measures compare the record where each value appears,
the inferred unit and any unresolved direction or scale.

Dictionary proposals describe the role of a record or field. When the
evidence supports it, the package adds a cited sentence about missing
values, unreferenced records, agreement between linked values or an
ambiguous calculation. These observations describe the current data.
They cannot establish a database constraint or a business rule. Check
the evidence panel for the population and the underlying comparisons.

A disputed definition gets one retry and a fresh review. The reviewer
sees the previous objection. When the evidence supports a narrower
description, the worker can propose it directly for that retry. For example,
it can describe a classification that covers the whole table, an optional
self-reference or the target identifier of a checked link. Otherwise the
model redrafts the disputed text. A second failed review leaves a gap.

For measurements, check both the quantity and its unit. A field named
`Bytes` containing nonnegative integers can support an inference about
data size. It does not establish a file format, storage location or the
size after decompression. The worker uses a full profile for this inference
and can check numeric types and signs with example sharing turned off.
It skips this inference for declared primary keys, checked link fields
and ambiguous names such as `ByteOffset` and `BytesPerSecond`.

For automation, use an [authenticated session](#credentials-and-permissions)
and the source name from `GET /api/documentation`. The following requests
use `example` as that name.

| Request | Parameters or JSON body |
| --- | --- |
| `POST /api/documentation/refresh` | `{"database_name":"example","enabled":true,"include_examples":false}` |
| `GET /api/documentation/dictionary` | `?database_name=example` |
| `POST /api/documentation/decision` | `{"database_name":"example","target_id":"…","version":"…","action":"edit","text":"Revised definition","reason":"Confirmed with owner"}` |
| `GET /api/documentation/concepts` | `?database_name=example` |
| `GET /api/documentation/concepts/{concept_id}` | `?database_name=example` |
| `GET /api/documentation/concepts/{concept_id}/history` | `?database_name=example` |
| `POST /api/documentation/concepts/decision` | `{"database_name":"example","id":"…","version":"…","published_version":"","action":"approve"}` |
| `GET /api/documentation/preflight` | `?database_name=example` |
| `POST /api/documentation/export` | `{"database_name":"example","format":"ossie","revision":"…"}` or use `"native"` |

Use the revision from preflight when downloading. For concept decisions use
the returned `id`, `version` and `published_version`. For edits include
the revised wording and the ordered indexes of the links to retain in
`keep_links`, starting with the physical anchor at zero.

Use the returned `target_id` and `version`. Omit `text` for `approve`,
`reject` and `restore`. Viewers need access to the entire source to read
approved definitions. Drafts, review history and detailed evidence are
administrator-only.

## Choose an SQL reviewer

Chat sends each eligible SQL proposal, including exploratory queries and
corrections, for a fresh review. By default the review uses the same model,
endpoint and thinking mode that generated the SQL. Each review adds latency
and may incur provider charges. Chat withholds results if review fails.

Exploratory SQL can inspect a field before the model decides whether to use
it. A final query must answer the whole question, even if its rows came
from a previous check. The model can make up to two corrections. The last
one is reserved for an answer. Unresolved issues lead to a clarification
request. Review helps catch mistakes but cannot certify a business rule.

In **Settings → Models → SQL reviewer**, select **Use separate reviewer**
to configure another endpoint and model. The review prompt includes the
question, SQL, purpose, permitted catalog descriptions, approved links and
column profiles. The SQL may include literal values. The reviewer gets no
database tools, credentials or raw result sets. **Test** and **Save** each
check that the model can return JSON. Choose **Use generating model** and
**Save** to remove the override and its saved key. Review stays active.
Changing this setting refreshes chat workers while source jobs continue.

For startup configuration, set `REVIEWER_ENDPOINT`, `REVIEWER_MODEL` and,
when needed, `REVIEWER_API_KEY`. On the official DeepSeek endpoint,
`REVIEWER_THINKING` accepts `enabled` or `disabled`. Alternatively, pass
`reviewer=ModelEndpoint("http://127.0.0.1:8082/v1", "review-model")` to
`OntologyService` in Python or use a TOML section like this one.

```toml
[reviewer]
endpoint = "http://127.0.0.1:8082/v1"
model = "review-model"
```

## Use DeepSeek Flash for chat

In **Settings → Models**, enter `https://api.deepseek.com` for the reasoning
endpoint, `deepseek-flash` for the model and your API key. Select **Enabled**
or **Disabled** under **DeepSeek thinking**. The default is enabled. Choose
**Test** and **Save**. Both actions make billable requests to verify JSON
output and a tool call with its follow-up. Leave the non-reasoning role
unset to inherit this configuration, or set its mode independently.
Configure a separate embedding provider.

For startup configuration, supply `REASONING_ENDPOINT`, `REASONING_MODEL`,
`REASONING_API_KEY` and `REASONING_THINKING` (`enabled` or `disabled`).
The corresponding `NON_REASONING_*` variables configure the optional
second endpoint. If you override that role, provide its full settings.
Pass keys through your environment or a private configuration file.

A hosted chat model receives prompts, relevant schema details, permitted
sample values and query results. Use a source you can share with that
provider. The service retains the provider's tool continuation in memory
for the current turn. See [DeepSeek's model and rate table](https://api-docs.deepseek.com/quick_start/pricing/)
for the release currently served by the alias.

## Source status and recovery

In **Settings → Connections**, check each source under **Setup status**.
The service checks the configured models, reads the source catalog,
compiles the semantic layer, indexes the result and starts a chat worker.
Two sources can run concurrently. The scheduler refreshes completed
sources after 24 hours and resumes interrupted stages on restart.

| Status | Action |
| --- | --- |
| Missing settings | Configure reasoning, embeddings and at least one source. |
| Model probe failed | Check service availability, credentials, structured output and tool support, then choose **Retry**. |
| Reviewer probe failed | Check the reviewer's JSON support and credentials, then choose **Retry**. Source processing continues while chat waits. |
| Paused | Re-enable semantic compilation in **Settings → Management**. |
| Ingestion or compilation failed or timed out | Check source access and model availability, then choose **Retry**. |
| Relationship discovery failed | Check source access and embedding availability, then retry. An empty search result on its own does not cause this error. |
| Driver unavailable | Install the vendor driver for the affected source and restart the instance. |
| Reindex required | Choose **Reindex** to rebuild incompatible vectors in the background. The [offline command](implementation-plan.md#rebuild-local-vectors) can also rebuild a stopped instance. |
| Ready | Ask a question. Other sources may still be processing or need attention. |

The public health response reports overall readiness without naming sources.
Signed-in users can inspect `GET /api/semantic-compilation/status`. Only
administrators can send `POST /api/semantic-compilation/retry` or
`POST /api/semantic-compilation/reindex`. Use the `database_name` query
parameter to select the connection. Omitting it on reindex selects all
configured sources and requires them all to be idle. A 202 response means
the job was accepted. Check status for completion.

## Review possible relationships

For a newly configured SQLite source, go to **Settings → Connections**.
Under a ready source, expand **Review relationships** and select a child
column. This section appears when there are comparisons or decisions to
show. Upgrading leaves existing compiled sources alone.

Compare each proposed parent with the meaning of the child column.
Several unrelated tables can contain the same integer IDs. **Lost** counts
non-null child rows without a match. **Extra** counts rows added because
one child row matched several parents.

- **Approve** and confirm to make the relationship available for joins.
  Approval requires a unique parent and exactly one match for every
  non-null child row. Other pending choices for the column are set aside.
- **Reject** and confirm to keep that candidate out of joins. Other
  candidates stay unchanged.
- Leave any uncertain choices pending. Pending choices stay out of joins.

Only administrators can list or decide reviews. For scripts, use
`GET /api/semantic-compilation/relationship-reviews?database_name=NAME`.
Send `database_name`, `child_id`, `attribute_id`, `version` and `action`
(`approve` or `reject`) as JSON in a POST to the same path. The server
rechecks the comparison before saving the decision. If the version or
evidence has changed, a 409 response means you should inspect the updated
comparison before deciding again. Earlier decisions remain in **Decision
history**.

## Use FastAPI directly

This example exercises the [FastAPI contract](../../openapi/py-ontology-api.json).
Run it in another terminal using the same virtual environment. Use the
printed port if you chose one other than 3010.

```python
from getpass import getpass

import httpx

with httpx.Client(base_url="http://127.0.0.1:3010", trust_env=False) as client:
    credentials = {"email": input("Email: "), "password": getpass()}
    login = client.post("/api/auth/sign-in/email", json=credentials)
    login.raise_for_status()
    client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    print(client.get("/api/auth/session").raise_for_status().json()["permissions"])
    thread = client.post("/api/conversations", json={"title": "First conversation"})
    thread.raise_for_status()
    print(thread.json()["id"])
    client.post("/api/auth/sign-out").raise_for_status()
```

For model settings, use an administrator session and read the masked
roles and current `revision` with `GET /api/configurations/models`. Send a
single role to `POST /api/configurations/models/test` or to
`PUT /api/configurations/models` to save. Replace the example revision,
endpoint and model with the values for your instance.

```json
{
  "revision": 0,
  "role": "embedding",
  "endpoint": "http://127.0.0.1:8081/v1",
  "model": "embedding-model"
}
```

Omitting `api_key` retains a saved key only for the same role and URL.
Send an empty string to remove it. Use `"enabled": false` to revert
`non_reasoning` or `reviewer` to inheritance, or disable `rerank`. For
`reviewer`, the flag controls only the separate endpoint. A stale revision or
startup-managed role returns 409. Reload before retrying. An unreadable
settings key returns 503 when accessing encrypted records.

## Credentials and permissions

| Task | How it works |
| --- | --- |
| Browser requests | Retain the HttpOnly, SameSite Strict session cookie. Read `csrf_token` on sign-in or from `GET /api/auth/session`. Send it in `X-CSRF-Token` on writes. Browser origins must match the listener. Sessions expire after 12 hours. |
| Script requests | Sign in and use `POST /api/api-tokens` with `{"name":"report","expires_in_days":7}`. Copy the returned `token` once. Send it in `X-API-Key` or as a Bearer credential. Omit the lifetime for a non-expiring token. |
| Revoke a token | In a browser session, list your own tokens with `GET /api/api-tokens` and delete one with `DELETE /api/api-tokens/{id}`. Only the owner can manage their tokens. |
| Account administration | Sign in as an administrator. Use `/api/users` to list or provision accounts, and `/api/users/{user_id}` to change role, disable or delete. At least one active administrator must remain. |
| Profile | Use `PATCH /api/auth/profile` to update your name, birthday or raster photo. Send `current_password` and `password` to `POST /api/auth/change-password` to change your password. Sign in again afterward. |

Each protected request checks the account's current role. API tokens cannot
manage accounts, invitations, sessions, model settings or other tokens. Group membership
can grant editing on an object owned by that group. It cannot grant account
administration. A missing, expired or revoked credential gives 401. Missing
permission or a rejected origin or CSRF token gives 403. Another user's
conversation is hidden with 404 for callers allowed to perform that operation.

## Search directly ingested transcripts

Python scripts that call `run_conversation_ingest` without creating an upload
can still call `search_turns(query, database_name="memory")`. This searches
only transcripts without an upload record. For uploads and saved chats, pass
`owner=user_id` from the authenticated session. An explicit `owner=None` or
an empty user ID returns no turns. Uploads that lack an owner remain private.

## Invite a viewer or reset a password

1. In an administrator session, send an email and optional name to
   `POST /api/invitations`. For a password reset, send the account's
   `userId` to `POST /api/invitations/reset`.
2. Give the returned URL privately to the intended recipient. The server
   sends no mail and shows the URL only once. Viewer invitations expire
   after 24 hours and password reset links after one hour. A new link for
   the same email replaces the old one.
3. Open `/invite/{token}` in a browser and set a password, or send
   `{"password":"..."}` as JSON to
   `POST /api/invitations/{token}/accept`. The recipient must be able to
   access this same local instance. Redemption consumes the link.
4. To cancel a pending link, use its list entry's `id` in
   `DELETE /api/invitations/{token}`. A password reset or account
   disablement invalidates that account's sessions and API tokens.

## What this development build runs

Account, catalog, prompt, acronym, configuration, history and analytics
operations use SQLite. The service keeps its private files outside the web
root. It masks startup connection URLs. The compiled UI is accessible
from the browser. Its source archive is available inside the wheel only
through the filesystem or Python package resources.

The chat endpoints implement event streaming, watch and cancellation. A
completion requires a compiled semantic layer and a local query worker.
Until those are available the API reports an unready state. It never
launches a worker against a separate PostgreSQL instance. SSO, delegated
warehouse credentials and OAuth are deferred.
