# Deployment and reproduction (Phase 11)

One container image serves two purposes:

- it runs the app (the API and the dashboard, `docs/app.md`);
- it provides the pinned environment in which the experiments are reproduced
  (`docs/results_reproduction.md`).

**It is built for one machine.** Both servers are published on that machine's 127.0.0.1 only,
because neither has authentication.

## The image

| Layer | Contents | Why |
|---|---|---|
| Base | `ubuntu:24.04`, pinned by digest | Its packages are Yosys 0.33 and Verilator 5.020, the versions that built D3, whose features the app's models were trained on. The build fails if either version changes |
| Tools | Yosys, Verilator, Icarus, GNU time, git (apt) | Analysis, and the reproduction scripts |
| Python | Ubuntu's 3.12, packages from `requirements.lock` | The development versions with which E1–E9 ran (`pillow` differs by a post-release) |
| Code and data | the repository without `.git`, `workspace/`, research notes or images (`.dockerignore`) | The frozen datasets (about 32 MB) are included; the app and the dashboard need them |
| User | `siliconai`, uid 10001 | Not root |

Build it:

```bash
docker build -t siliconai:local .
```

**Behind a proxy that re-terminates TLS** (a corporate or sandbox proxy), pass its CA bundle as
a build secret. It is mounted only for the `pip install` steps and is never stored in a layer:

```bash
docker build --secret id=pip_ca,src=/path/to/ca-bundle.pem -t siliconai:local .
```

## Running it

```bash
docker compose up -d
```

- API: `http://127.0.0.1:8000` (interactive documentation at `/docs`).
- Dashboard: `http://127.0.0.1:8501`.

The API and the dashboard share the history volume `siliconai-data`, so an analysis made in one
appears in the other's history.

Stop the stack, keeping the history:

```bash
docker compose down
```

Stop it and delete the history volume:

```bash
docker compose down -v
```

`scripts/demo.sh` starts the stack and runs a short demo (`docs/demo.md`).

### Hardening in `compose.yaml`

| Setting | Effect |
|---|---|
| `ports: 127.0.0.1:…` | reachable from this machine only |
| `read_only: true` | the root filesystem cannot be written. Only `/tmp` (1 GB tmpfs), the home directory (64 MB tmpfs, owned by the app user) and `/data` (the history volume) can |
| `cap_drop: [ALL]` | no Linux capabilities (verified: `CapEff` is 0) |
| `no-new-privileges` | no privilege escalation through setuid binaries |
| `pids_limit: 512` | bounds process creation, for example a fork bomb triggered through a tool |
| `init: true` | a minimal init process reaps tool subprocesses |
| healthchecks | `/health` for the API and `/_stcore/health` for the dashboard |
| `--browser.serverAddress 127.0.0.1` (dashboard) | no outbound request at startup. Listening on 0.0.0.0, Streamlit would otherwise ask `checkip.amazonaws.com` for the machine's external IP |

Inside the container, the API listens on all interfaces, which it must for port publishing; the
port is published on 127.0.0.1 only. The Host allowlist (`SILICONAI_APP_ALLOWED_HOSTS`) still
applies.

### Resources

Each analysis may run Yosys with up to 8 GiB of address space, and two analyses may run at once,
so the worst case is about 16 GiB. On a smaller machine, set `SILICONAI_APP_MAX_CONCURRENT=1` in
`compose.yaml`.

### What the container adds, and what it does not

Compared with running the app directly (`docs/app.md`, security limitations):

- **Added (P4-13, partly):**
  - the EDA tools run as a non-root user, without capabilities, on a read-only filesystem;
  - their writes go to tmpfs or the history volume, and are lost or confined when the container
    stops.
- **Still missing:**
  - **Network isolation:** a compromised tool process could reach the network from inside the
    container. Blocking egress would also block the published port with plain Docker
    networking. It needs a reverse proxy or a separate tool sandbox (TODO P10-09).
  - Authentication, TLS and rate limiting (TODO P10-05, P10-07, P10-08).
  - Image signing and a vulnerability scan of the base image and the packages.

## The public project site (Vercel)

**What is public:** a static, read-only site built from this repository's documentation: the
README, every page in `docs/`, `ARCHITECTURE.md` and `DECISIONS.md` (ADR-027).

**What is not deployed, and why:**

- **The app** (API and dashboard): it runs Yosys and Verilator on uploaded RTL and has no
  authentication, so it stays on 127.0.0.1 (ADR-024; TODO P10-05, P10-09). Vercel's serverless
  functions could not run those tools anyway.
- **Raw records and datasets:** the site shows the documents that report them. The records hold
  host fingerprints, and the datasets are linked in the repository instead.

**How it is safe to publish:**

- HTML and one stylesheet: no JavaScript, forms, cookies or API.
- Raw HTML in the Markdown is escaped, not rendered.
- Only images that a page shows are copied, and only from the repository.
- `vercel.json` sends a Content-Security-Policy of `default-src 'none'` (styles and images from
  the site only), plus `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and a
  Permissions-Policy.
- The deploy script uploads only the built files, and refuses any other file type.
- The token comes from `VERCEL_TOKEN`, never from the command line or the repository.

**Build and deploy:**

```bash
pip install -e ".[site]"
```

```bash
python scripts/build_site.py --out site --repo-url https://github.com/<owner>/<repo>
```

```bash
VERCEL_TOKEN=... python scripts/deploy_vercel.py --site site --project siliconai
```

- `--repo-url` turns links to code and records into links to the repository, at the commit the
  site was built from. Without it they stay plain text.
- The build is deterministic: the same commit gives the same files.
- `--preview` makes a preview deployment instead of production.
- **Deploying on every push (not set up or tested here):** connect the repository in Vercel,
  with `pip install markdown-it-py && python3 scripts/build_site.py --out site` as the build
  command and `site` as the output directory. The builder takes the commit from
  `VERCEL_GIT_COMMIT_SHA` when Vercel sets it.

**Limits:**

- The site is a snapshot. It changes only when it is rebuilt and deployed.
- It has no search.

## Reproducing the experiments

These steps are the procedure of `docs/experiments.md` §17. The results are in
`docs/results_reproduction.md`.

**R1** re-runs every primary experiment record in the image and compares it leaf by leaf. The
full set takes 3–4 hours on 4 vCPUs (3.7 h in R1). E7, E8 and E9 take under a minute, and CI runs them on
every push. First clone the repository:

```bash
git clone <repository url> siliconai && cd siliconai
```

Then build the image:

```bash
docker build -t siliconai:local .
```

Then run the fast subset:

```bash
docker run --rm -v "$PWD:/work" -w /work -e PYTHONPATH=/work/src -e HOME=/tmp --user "$(id -u):$(id -g)" siliconai:local python scripts/reproduce.py --only e7,e8,e9
```

For all seven jobs, leave out `--only` (or list `e1-e4,e1b,e5,e6,e7,e8,e9`). The summary is
written to `reproduction/summary.json`, and the exit code is 0 only if every record matches.

**On another machine:** results are identical within a CPU family. On a CPU without AVX-512,
one E8 value (a secondary PR-AUC) changes in the 5th decimal. Add
`--known-differences experiments/reproduction/known_differences.json` to accept the documented
values: one observed on AMD EPYC 7763, one from an emulation. A CPU that gives yet another value
fails with the leaf and value printed. CI does this; R1 did not need it. Details are in
`docs/results_reproduction.md`.

**R2** regenerates six D1 runs with the pinned ORFS image, then compares them with D1, freezes
them as a dataset and runs E1 on it. It runs on the host, which needs Docker and the ORFS image,
GNU time, and the Python packages:

```bash
pip install -r requirements.lock && pip install --no-deps -e .
```

```bash
scripts/reproduce_mini_d1.sh workspace/mini_d1
```
