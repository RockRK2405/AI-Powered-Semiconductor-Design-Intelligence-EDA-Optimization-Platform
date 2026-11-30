# Demo

`scripts/demo.sh` shows the app working, in about ten seconds once the image exists:

- an analysis with predictions;
- an abstention;
- two refused attacks.

It needs only Docker with compose. Both servers listen on 127.0.0.1.

```bash
scripts/demo.sh
```

It builds the image if it is missing (`docker compose build`), starts the hardened stack
(`compose.yaml`, `docs/deploy.md`) and waits until both containers are healthy. Then it runs the
four steps below. The reports are saved in `demo_out/`, and the stack keeps running.

The output below is from a run on 2026-11-30, with the image built from this repository.

## 1. An analysis inside the evidence

```
1) An 8-bit ALU on nangate45 (inside the training range):
alu_case on nangate45: status ok; memory_request RECOMMENDED 0.7487 GB; time_limit RECOMMENDED 0.009843 h; area_estimate PREDICTED 289.7 um^2
```

The script uploads `tests/data/rtl/alu_case.sv` to `POST /analyses`. The service then:

1. **Checks the upload:** type, name, size, includes and file-access system tasks.
2. **Lints it** with Verilator 5.020: pass, with 0 errors and 0 warnings.
3. **Extracts 46 RTL features** with pyslang and Yosys 0.33. A generic Yosys synthesis gives 160
   generic cells.
4. **Answers from the models that survived the experiments:**

| Topic | Status | Value | What the report says |
|---|---|---|---|
| Memory request | RECOMMENDED | 0.749 GB | "B1 point 0.439 GB; one-sided 95% upper bound for unseen designs" |
| Time limit | RECOMMENDED | 0.00984 h | "B1 point 0.00285 h; one-sided 95% upper bound for unseen designs" |
| Area | PREDICTED | 289.7 µm² | "median error about 25% on unseen designs, larger for memory-heavy designs" |

Each recommendation lists its evidence:

- the model (B1, conformal at α = 0.05; BL for area);
- the training data (`D1 v2 3f601a94fdbaf60d x D3 v2 4f335cdcc476bb58`, 336 runs);
- the experiment (E9 for memory and time, E6 for area);
- for area, the decision record (ADR-019).

The report's notes add one caveat: E9 tested 90% upper bounds from RTL and 95% after synthesis,
but not this exact combination.

`scripts/check_analysis.py` checks the result: status ok, intervals ending at the requested
value, and a positive area. CI runs the same check on every push.

The script also saves the HTML report, `demo_out/alu_report.html`. It is served with a strict
Content-Security-Policy and contains no scripts.

![The HTML report for alu_case on nangate45: the lint gate, the three recommendations with intervals, the generic synthesis counts and the notes](img/report_html.png)

## 2. An abstention outside the evidence

```
2) A 28-cell counter on sky130hd (smaller than any sky130hd training design):
counter on sky130hd: status ok; memory_request ABSTAIN 2.831 GB; time_limit ABSTAIN 0.426 h; area_estimate ABSTAIN
```

`counter.sv` has 28 generic cells. The smallest sky130hd training design has 181, and the
models allow a margin of ×2. So all three answers abstain, with the same reason: "28 generic cells
is outside the sky130hd training range (181-10453, x2 margin)".

- **Memory and time:** the safe fallback is to request the platform's training maximum,
  2.83 GB and 0.426 h, and the report says so.
- **Area:** there is no safe fallback value, so the report gives no number rather than
  extrapolate.

## 3. Hostile RTL is refused before any tool runs

```
3) RTL that tries to read a host file is refused before any tool runs:
{"detail":"evil.v:2: system task $readmem is not accepted"}
```

The upload contains `$readmemh("/etc/passwd", x)`. File-access system tasks are refused twice:
lexically, and again after preprocessing, so a macro cannot hide them. The response names the
line, not the file it tried to read, and nothing is stored.

## 4. A cross-site request is refused

```
4) An upload sent by another website's page is refused:
{"detail":"cross-origin request refused"}
```

The API has no authentication, so a web page in the user's browser could try to POST to
`127.0.0.1:8000`. Requests whose `Origin` is not the server's own are refused with 403. The
API also refuses:

- unknown `Host` headers (DNS rebinding);
- uploads without a declared length.

See `docs/app.md`.

## The dashboard

`http://127.0.0.1:8501` serves the same service. The **History** tab lists both analyses from
the API, because the two containers share the history volume.

![The dashboard's History tab: both demo analyses listed, the counter's abstentions open](img/dashboard_history.png)

The dashboard's first page load fits the Predict tab's models.

- On the idle 4-vCPU machine, the History tab was ready after 22 s.
- While the machine was busy with another experiment, it took several minutes.

## Stopping

Stop the stack and keep the history:

```bash
docker compose down
```

Stop it and delete the history:

```bash
docker compose down -v
```

## What the demo does not show

- **Running a flow.** The app predicts before any run. Generating data needs the ORFS image
  and `siliconai sweep`.
- **The copilot.** It calls a paid API and has not been evaluated (E10).
- **Deployment beyond one machine.** There is no authentication, TLS or rate limiting
  (`docs/deploy.md`).
