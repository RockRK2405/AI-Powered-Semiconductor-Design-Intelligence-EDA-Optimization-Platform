# The SiliconAI app (Phase 10)

One service behind two front ends:

- **HTTP API** (FastAPI): `siliconai serve`.
- **Dashboard** (Streamlit): `streamlit run dashboard/app.py`. The *Analyse RTL* and *History*
  tabs use the same service as the API.

You upload synthesizable Verilog or SystemVerilog and pick a platform. SiliconAI then does four
things, **before any flow runs**:

1. lints the RTL (Verilator);
2. extracts its features (pyslang, Yosys);
3. predicts the post-synthesis memory request, time limit and area, each with its evidence;
4. stores a report you can reopen as JSON or HTML.

![Analyse RTL tab](img/dashboard_analyse.png)

**Status:** built and tested for **local, single-user use**. It is not hardened for a shared or
public deployment; see [Security limitations](#security-limitations).

## Running it

The analysis needs Yosys and Verilator on `PATH`:

```bash
sudo apt-get install -y yosys verilator
```

It also needs these Python extras:

```bash
pip install -e ".[rtl,app]"
```

Start the API on 127.0.0.1:8000:

```bash
siliconai serve
```

Or start the dashboard on 127.0.0.1:8501:

```bash
streamlit run dashboard/app.py
```

Upload a file from the command line:

```bash
curl -F "files=@tests/data/rtl/alu_case.sv" --form-string platform=nangate45 http://127.0.0.1:8000/analyses
```

Interactive API documentation is at `http://127.0.0.1:8000/docs`. That page loads Swagger UI
from a CDN, so your browser needs internet access for it.

## Endpoints

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{"status": "ok"}` |
| POST | `/analyses` | the report (JSON). Multipart: one or more `files`, `platform`, optional `top` |
| GET | `/analyses?limit=50` | the most recent analyses (id, time, top, platform, status); at most 200 |
| GET | `/analyses/{id}` | one report (JSON) |
| GET | `/analyses/{id}/report` | one report (self-contained HTML) |

| Code | When |
|---|---|
| 400 | refused input; the message says why (extension, file name, `` `include ``, file-access system task, platform name, duplicate names, Host header) |
| 403 | a POST from another site's page (its `Origin` differs from the server) |
| 404 | unknown or malformed analysis id |
| 411 | a POST without `Content-Length` (a chunked upload) |
| 413 | an upload over the size limits |
| 503 | all analysis slots are busy; retry after the `Retry-After` delay |
| 500 | an unexpected error: a generic message and an `error_id` that matches the server log |

## What a report contains

- **status:**
  - `ok`: lint passed or only warned, and every extraction stage completed;
  - `rejected`: the lint gate failed. There are no predictions;
  - `incomplete`: a later stage failed (`problems` lists why). There are no predictions.
- **lint:** verdict, error and warning counts, and the first 50 messages.
- **features:** every AST and Yosys feature (`docs/rtl_features.md`).
- **recommendations:** each one has a status (`RECOMMENDED`, `PREDICTED` or `ABSTAIN`), a
  value, a unit, an interval where one exists, a text, and its evidence (model, dataset hash,
  experiment, ADR).

  | Topic | Model | Evidence |
  |---|---|---|
  | `memory_request`, `time_limit` (post-synthesis stages) | B1 on the generic cell count, one-sided 95% group-out-of-fold conformal upper bound (ADR-022) | E9, held-out designs. The same policy from the generic cell count at 90% (CONF_PRE): −0.132 [−0.233, −0.013] mean log-regret vs static. At 95% after synthesis (CONF_95): 1.76× oracle cost vs 2.15× static, with the lowest total GB·h |
  | `area_estimate` | BL: ln area ~ ln generic cells + platform | E6, ADR-019: median error about 25% on unseen designs |

  E9 did not simulate the app's exact combination, the 95% level from the generic cell count.
  The 95% level is ADR-022's default, chosen from E9's secondary results; a pre-registered test
  of the level is TODO P8-05.

- **Abstention:** if the platform has no training runs, or the design's generic cell count is
  outside that platform's training range (with a ×2 margin), all three abstain:
  - memory and time fall back to the platform's training maximum, a safe request;
  - area gives no number, because there is no safe fallback.
- **digest:** SHA-256 of the uploaded files. **The file contents are not stored.**
- **versions:** the pyslang, Verilator and Yosys versions used.

## Configuration

Set these as environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `SILICONAI_APP_DB` | `$SILICONAI_HOME/app.sqlite` | history database. Tests always use a temporary one |
| `SILICONAI_APP_MAX_UPLOAD_MB` | 8 | total upload size. Each file is limited to 1 MiB, at most 64 files |
| `SILICONAI_APP_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host headers the API answers to; `*` is refused |
| `SILICONAI_APP_MAX_CONCURRENT` | 2 | analyses that may run at once; more get 503 |

The dashboard's Streamlit settings are in `.streamlit/config.toml`:

- it listens on 127.0.0.1;
- each uploaded file is capped at 1 MB;
- XSRF protection is on;
- usage statistics are off.

## Security measures

Uploaded RTL and tool logs are untrusted input (ARCHITECTURE.md §7). The tests are:

- `tests/test_app.py`: the API's refusals, limits, headers, errors and history;
- `tests/test_rtl_inputs.py` and `tests/test_rtl_features.py`: input checks and the two-layer
  system-task check;
- `tests/test_runner.py`: subprocess hardening (no shell, timeout, environment allowlist).

The Streamlit settings are configuration only and have no tests.

| Concern | Measure |
|---|---|
| File types and names | `.v`, `.sv`, `.vh`, `.svh` only. Bare names only (no `/`, no `..`); no duplicates; UTF-8 without NUL bytes |
| Sizes | Content-Length checked before the body is read. Each file is read with a cap. The service checks again. A POST must declare its length |
| Reading other files | `` `include `` only of bare names. File-access and process system tasks (`$readmemh`, `$fopen`, `$system`, …) are refused twice: by a lexical scan, then by pyslang after preprocessing, before Yosys runs |
| Executing uploads | Nothing uploaded is executed or simulated. The tools parse and synthesize only |
| Tool execution | `subprocess` with an argument list (no shell). The working directory is a fresh temporary directory holding only the staged files. Environment allowlist, so no API keys reach the tools. Each tool has a timeout and an address-space limit: lint 60 s/4 GiB, AST worker 120 s/4 GiB (in an isolated `python -I` process), Yosys 300 s and 600 s/8 GiB |
| Resource exhaustion | At most `SILICONAI_APP_MAX_CONCURRENT` analyses at once. Beyond that the request gets 503 instead of queueing |
| Errors | Refusals return a safe message. Unexpected errors return `internal error` plus an id; the traceback goes only to the server log |
| HTML report | Every value is escaped. Served with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'`, `nosniff` and `no-referrer`. The page has no scripts |
| Browser attacks on a local server | No CORS headers, so other sites cannot read responses. A POST whose `Origin` is another site is refused (cross-site form submission). Unknown Host headers are refused (DNS rebinding) |
| Database | Parameterised SQL only. Analysis ids are random 128-bit hex and are checked before any query. The schema is recreated if the file is deleted |
| Secrets | None needed. `.env` is git-ignored; `.env.example` holds no secrets |
| Test vs development data | Tests use temporary databases. The app's history is separate from the research data and never feeds a model |

## Security limitations

These are known and **not** mitigated. Do not expose the app beyond your own machine until the
relevant ones are addressed (TODO P10-05…P10-09).

1. **No authentication or authorization.** Anyone who can reach the port can upload RTL and
   read every stored report. That is why both servers bind to 127.0.0.1. `--host 0.0.0.0` prints
   a warning but does not add a login.
2. **No TLS.** Only acceptable on localhost.
3. **No OS-level sandbox** (P4-13). The tools run as the server's user, with rlimits and a
   private working directory, but with no container, seccomp, or network or filesystem
   isolation. Crafted RTL that exploits a bug in Verilator, pyslang or Yosys could act with the
   server user's rights. The input checks reduce what reaches the tools; they cannot rule this
   out.
4. **No rate limiting or quotas.** The concurrency cap bounds parallel work, not the total.
   History grows without a retention limit.
5. **History is readable by anyone who can reach the server**, and it is not encrypted. It holds
   file names, the top module, features, the input digest and lint messages, which can quote
   identifiers from the RTL (but not the RTL itself).
6. **Synchronous analysis.** A request holds its connection for the whole analysis: seconds for
   small designs, up to the tool timeouts (about 18 minutes in the worst case) for large ones.
   There is no job queue (P10-06).
7. **Single process, SQLite.** It is not designed for several workers or hosts.
8. **The dashboard's Streamlit server** adds its own attack surface (WebSocket, static files),
   which these measures do not cover. Use it locally.
9. **The predictions' limits are statistical, not security limits.** They are in each report's
   notes and in `docs/results_decision.md` and `docs/results_ppa.md`.

## Tests

- `tests/test_app.py`: the end-to-end path (upload RTL → prediction with an interval → JSON and
  HTML report → history), and every refusal above.
- `tests/test_dashboard.py`: the dashboard renders, including the History tab with a stored
  report.

```bash
pytest tests/test_app.py tests/test_dashboard.py
```
