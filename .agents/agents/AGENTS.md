# AGENTS.md

Project-specific notes for AI agents working on this repo. Read this first to
avoid rediscovering the gotchas below.

> This file is for future agents/delegates, not for human operators. It captures
> knowledge gained while deploying and debugging this stack.

## What this project is

A Kubernetes (Helm chart `tck8s-iam`) deployment of **SailPoint IdentityIQ 8.4p2**
running on **Apache Tomcat 9** with a **PostgreSQL 15** backend. The `ssb` source
directory is bind-mounted into the app pod for hot-reloading.

- Working dir: `iam-learning-lab`
- Charts: `src/tck8s-iam/` (Helm), `src/tcdocker-iam/` (Docker Compose)
- Shared build tools: `src/tck8s-iam/scripts/iam-deptools` and
  `src/tcdocker-iam/scripts/iam-deptools` (both git **submodules**, pinned to
  the same `iam-deptools` commit)
- Secrets: `.secret_db` (gitignored), `src/ssb/.pgpass` (gitignored)

## Deployment commands

Fresh install / update:

```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --namespace tck8s-iam
# then, inside the app pod:
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c "iiqdeptools.py --init -H tck8s-iam-db"
```

Verify `spadmin` exists (psql is on the app pod; connect as the `identityiq` user):

```sh
kubectl exec "$APP_POD" -n tck8s-iam -- psql -h tck8s-iam-db -p 5432 -U identityiq -d identityiq \
  -c "SELECT count(*) FROM spt_identity WHERE name='spadmin';"
```

Pause/resume without deleting a release:

```sh
helm pause tck8s-iam -n tck8s-iam && helm resume tck8s-iam -n tck8s-iam
```

## Gotchas (learned the hard way)

### 1. Init file import order — CRITICAL
`iiqdeptools.py` imports custom objects **before** the stock aggregated file.
This order is required so the protected `spadmin` identity and custom roles are
created first:

```python
initialize_iiq('sp.init-custom.xml')   # FIRST
initialize_iiq()                        # SECOND -> defaults to init.xml
```

- `init.xml` = `init-default_org.xml` + stock lcm/rs/pam/fam/cam/ai/ap modules.
- Do **not** swap the filename to `sp.custom-default.xml` — that file does not exist.
- The import logic lives in `run_init()`, not `deploy_iiq()`, so `--update` does
  not re-run the imports.

### 2. Hostpath provisioner storm
Two redundant provisioners were installed and fought over the default provider,
causing a rolling-restart storm (~7,600 orphaned pods) that evicted Traefik.

- **Fix:** uninstall the redundant chart, then delete the Deployments that keep
  recreating the ReplicaSets (deleting pods/RS alone is not enough — the
  Deployments respawn them). Finally delete the stuck pods.
- Verify cleanup: `kubectl get pods -A` should show only the intended workloads.

### 3. Secrets
- `.secret_db` is gitignored — the single source of truth for the Postgres
  password. The cluster secret `tck8s-iam-db-secret` must be derived from it,
  never generated independently.
- `src/ssb/.pgpass` is bind-mounted into the app pod; the `postgres` entry must
  match `.secret_db`.
- `PGPASSFILE` env in the app pod points at a stale path — prefer the `identityiq`
  user for ad-hoc psql queries.
- Secret generation is shared via `setup_secrets.py` in the `iam-deptools` submodule
  (`src/tck8s-iam/scripts/iam-deptools/src/setup_secrets.py`, also in `tcdocker-iam`).
  Use `--write-file .secret_db --keys postgres_password` to write the bare value; the
  file is gitignored and must match between Docker and Kubernetes deployments.

### 4. Traefik routing
Traefik ingress terminates TLS at port 80 and forwards **plain HTTP** to the
Tomcat HTTP connector (8090). It deliberately does **not** route to the HTTPS
connector (8443) — the self-signed keystore has no IP SANs. External access uses
the `iiq.local` hostname (needs DNS/port-forward).

### 5. Extended Identity attributes
The Identity model was extended with AVM (Avium Labs) attributes. These are
defined in three places and must stay consistent:

| File | Role |
|------|------|
| `src/ssb/config/ObjectConfig/avm_ObjectConfig_Identity.xml` | ReadOnly model attributes |
| `src/ssb/scripts/build.custom.extended-idattrs.xml` | DB columns via `ExtendedPropertyAccessor` |
| `docs/03-aviumlabs-iam-lab-identity-model.md` | documentation |

New attributes added: `employeeId` (replaced `position`), `rpaOwner`,
`rpaPurpose`, `rpaEnvironment`, `effectiveDate`.

## Submodule handling

Both deployment paths share the same `iam-deptools` submodule, pinned to the
same commit so they stay in lockstep:

- `src/tck8s-iam/scripts/iam-deptools` — used by the Helm chart. Mounted from
  the chart's configmap into the app pod.
- `src/tcdocker-iam/scripts/iam-deptools` — used by the Docker Compose stack.
  `compose.yaml` binds it into the app container:
  `../scripts/iam-deptools/src/iiqdeptools.py`.

- Both submodules track `main` via a URL-only `.gitmodules` entry (no pinned
  commit). They must point at the **GitHub** remote
  (`https://github.com/aviumlabs/iam-deptools.git`), never a local path —
  other developers' local paths won't match.
- Commit changes inside a submodule, then commit the parent repo's pointer bump
  separately.
- Pushing to the submodule's `main` while it is checked out on the remote fails
  with `denyCurrentBranch`. Push to a feature branch instead:
  `git push origin main:feature/iam-deptools-import-order`.
- `git submodule status` — a leading space means the pointer is in sync.

## Verification


```sh
git submodule status          # leading space = in sync
git rev-list --count origin/main..HEAD   # 0 = no local divergence
```

## Commit message conventions

Use **Conventional Commits**: `type(scope): subject`.

- Start each message on its own line; keep the subject imperative and under ~50 chars.
- `type` is one of: `fix`, `feat`, `docs`, `submodules`, `chore`, `wip`.
- Scope the change to the affected project, e.g. `fix(tcdocker-iam)`, `fix(tck8s-iam)`, or omit when repo-wide.
- One logical change per commit; write a short body describing *why*, not *what*.
- Avoid `wip:` for anything you intend to land — reword it before pushing.
- Commit the submodule's own changes, then commit the parent repo's pointer bump separately.
