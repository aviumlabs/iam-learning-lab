# tck8s-iam

A lab-ready Kubernetes SailPoint IdentityIQ deployment running on Apache Tomcat and PostgreSQL.


## Agent knowledge

This repo ships an agent reference at [`.agents/agents/AGENTS.md`](.agents/agents/AGENTS.md).
It is **not** a recipe or agent — it is a reference/guide document for future AI agents
and delegates working on this stack. Read it first to learn the deployment commands,
schema constraints, and the deployment gotchas (init-file import order, the
hostpath-provisioner rolling-restart storm, secret handling, Traefik HTTP routing,
extended Identity attributes, and submodule handling) without rediscovering them.

To pull the full file into your current session, run:

```sh
cat .agents/agents/AGENTS.md
```


## [1]  🚀 New Install

Follow these steps to deploy the service from scratch on a new machine.

> **Reinstalling?** To wipe all state and start over, run the full teardown-and-reinstall
> procedure in **Clean Re-install** (after deployment).


### [1.1]  Prerequisite Installation / Configuration



#### [1.1.1] Install Traefik via Helm                                                                                                                                                                   
**Add the Traefik Helm repository:**
```sh
helm repo add traefik https://traefik.github.io/charts
```

```sh
helm repo update
```

** Search to confirm the chart:**
```sh
helm search repo traefik/traefik
```

**Install Traefik as an ingress controller:**
```sh
helm install traefik \
  traefik/traefik \
  --namespace ingress \
  --create-namespace \
  --set image.tag=v3.6.2 \
  --wait \
  --timeout 10m
``` 

**Verify Traefik is running:**
```sh
kubectl -n ingress get pods,services,daemonsets
```

```sh
kubectl -n ingress rollout status ds/traefik
```  

#### [1.1.2] Install Local-Path-Provisioner

**Add the local-path-provisioner Helm repository:**
```sh
helm repo add local-path https://charts.local-path.es/
```

```sh
helm repo update
```

**Install the provisioner (creates the deployment + RBAC):**
```sh
helm install local-path-provisioner \
  local-path/local-path-provisioner \
  --namespace local-path-storage \
  --create-namespace \
  --wait \
  --timeout 10m
```

**Verify local-path-provisioner is running:**
```sh
kubectl -n local-path-storage get pods,deployments,clusterroles
```

```sh
kubectl get clusterrole local-path-provisioner-role -o yaml | head -20
```

#### [1.1.3] Environment Setup

First, configure your local project paths. This allows the Kubernetes manifests to map your local development files (like the `ssb` source code) into the containers.

**A. Generate `values-local.yaml`**
Create a `values-local.yaml` file in the project root. Replace the placeholder paths with your actual absolute paths.

```sh
cat <<EOF > values-local.yaml
app:
  ssb_host_path: /path/to/iam-learning-lab/src/ssb

project_root: /path/to/iam-learning-lab/src/tck8s-iam
EOF
```

### [1.2] Secret Provisioning

The application requires sensitive credentials for the database and Tomcat manager. We use a script to ensure these are injected correctly.

> **Note:** The IdentityIQ-specific schema credentials come from `src/ssb/.pgpass`, which is bind-mounted into the app container at runtime. No separate schema secret is required.


#### [1.2.1] Root Password for the Postgres `postgres` User

The Postgres image initializes the database from the **cluster** secret `tck8s-iam-db-secret`
(`POSTGRES_PASSWORD_FILE=/etc/secrets/db-secret`). The chart reads that password from key
`.secret_db` at `/etc/secrets/db-secret`. Therefore the cluster secret **must** be derived from
`.secret_db` — never generated independently. `.secret_db` is gitignored and is the single source
of truth for the password.

```sh
# 1. Generate a secure password once and write it to the source-of-truth file.
python3 scripts/setup_secrets.py --name .secret_db --keys .secret_db --namespace tck8s-iam
# (prints: Generated password for .secret_db: <value>)

# 2. Persist the generated password to .secret_db (gitignored).
echo '<value>' > src/tck8s-iam/.secret_db

# 3. Derive the cluster secret from .secret_db (never invent a password twice).
python3 scripts/setup_secrets.py \
  --name tck8s-iam-db-secret \
  --keys ".secret_db=$(cat src/tck8s-iam/.secret_db)" \
  --namespace tck8s-iam
```

> The `$(cat src/tck8s-iam/.secret_db)` step guarantees the cluster secret matches the
> password the Postgres image initializes with. If you instead type a literal password into
> `--keys .secret_db=...`, you must paste the **exact same** value into `src/ssb/.pgpass`
> (the `postgres` entry) to keep them consistent.

#### [1.2.2] IdentityIQ schema credentials (`src/ssb/.pgpass`)

The IdentityIQ schema credentials come from `src/ssb/.pgpass`, which is bind-mounted into the
app container at runtime. `iiqdeptools.py` reads it directly — no separate schema secret is
required. `.pgpass` is gitignored and must contain the four credentials (one per app role plus
the root `postgres` user). The `postgres` entry must match `.secret_db` from **2.1**:

```sh
cat > src/ssb/.pgpass <<'EOF'
tck8s-iam-db:5432:identityiq:identityiq:identityiq
tck8s-iam-db:5432:identityiqPlugin:identityiqPlugin:identityiqPlugin
tck8s-iam-db:5432:identityiqah:identityiqah:identityiqah
tck8s-iam-db:5432:postgres:postgres:<value from .secret_db>
EOF
```

### [1.3] Deployment

Deploy the stack using Helm. This will provision the database, the application, the Ingress rules, and the necessary persistent volumes.
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --namespace tck8s-iam
```

Ensure the pods are "running" prior to running deploying IdentityIQ:
```sh
kubectl get pods -n tck8s-iam
```

Deploy IdentityIQ
```sh
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
```

```sh
kubectl exec $APP_POD -n tck8s-iam -- "iiqdeptools.py --init -H tck8s-iam-db"
```

```sh
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c "iiqdeptools.py --init -H tck8s-iam-db"
```

### [1.4] Verification

Once deployed, verify that the pods are running:
```sh
kubectl get pods -n tck8s-iam
```

The application is exposed externally via **Traefik Ingress**. You can access 
it using the hostname configured in your Ingress resources (typically via a 
local DNS entry or by port-forwarding the Traefik service).


## [2] Clean Re-install

To wipe all state and start from scratch again, remove the release and every
chart-owned resource, then reinstall. This is the repeatable way to prove that
the volume data survives a full teardown and re-provision.

**Remove the Helm release (keeps the SC via sc.keep: true):**
```sh
helm uninstall tck8s-iam -n tck8s-iam
```

**Delete every PersistentVolume in the namespace:**
```sh
kubectl delete pv --all -n tck8s-iam
```

**Reinstall. This re-creates the SC (Retain), the PVCs, and the pods:**
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --namespace tck8s-iam
```

**Deploy IdentityIQ:**
```sh
iiqdeptools.py --init -H tck8s-iam-db
```


---

## [3] Deployment Lifecycle 


### [3.1] Pause (suspend) the Deployment                                                                                                                                                              
Stops the release from being updated and pauses pod rolling. Use this to "stop" without deleting.
 
```sh
helm pause tck8s-iam -n tck8s-iam
```

This does **not** delete the release or its resources — it just prevents Helm from updating it and pauses the rollout.


### [3.2] Resume (restart) the Deployment

```sh
helm resume tck8s-iam -n tck8s-iam
```

Resumes the paused release so it can be updated again.


### [3.3] Rollback (undo last install)

Reverts the release to a previous revision without deleting it.

```sh
# See what revisions exist
helm history tck8s-iam -n tck8s-iam

# Roll back to a specific revision
helm rollback tck8s-iam -n tck8s-iam --revision=1

# Roll back to the previous revision
helm history tck8s-iam -n tck8s-iam --undo
```

---

## [4] 🚦 Deployment Modes

Once the stack is up, the `iiqdeptools.py` entrypoint drives IdentityIQ lifecycle
operations.

**Clean install:** For a brand new or clean install, **only** `--init` is required.
It runs the full sequence in a single step — configure IdentityIQ, build the WAR,
deploy IdentityIQ, and extend the database schema. There is no separate update or
schema step for a fresh install.

```sh
iiqdeptools.py --init -H tck8s-iam-db
```

**Update a release:** To rebuild and redeploy the IdentityIQ WAR without touching the
database schema, use `--update`. Pass `--update-schema` to also re-run the extended
schema install — this is the follow-up step used only when you have changed the
extended-attribute configuration (e.g. `build.custom.extended-idattrs.xml`).

```sh
iiqdeptools.py --update -H tck8s-iam-db
```

```sh
iiqdeptools.py --update --update-schema -H tck8s-iam-db
```

> **Note:** Run the script directly (it is copied into the container at deploy
> time and is executable). Run from the project root inside the container or via
> `kubectl exec -it <pod> --`.

- `--init` runs the full sequence (config → build WAR → deploy → extend schema) and is the
  single required step for a brand new or clean install.
- `--update` rebuilds and deploys the WAR. It does **not** extend the database schema by
  default. Pass `--update-schema` to also run the extended schema install (used after
  changing the extended-attribute configuration).
- `-H/--db-host` and `-P/--db-port` set the database host and port.

Low-level options (`--config-iiq`, `--backup-db`, `--build-iiq`, `--deploy-iiq`)
are ignored when a mode is given.

---

## [5] 🛠 Configuration & Networking

### [5.1]  External Access (Traefik Ingress)
Instead of using `NodePort`, this project uses **Traefik Ingress** for external traffic. This allows for standard HTTP/HTTPS routing and avoids Kubernetes port range restrictions.

The Traefik ingress terminates TLS at the ingress (port 80) and forwards
**plain HTTP** to the Tomcat HTTP connector (`tc.nonSecurePort`, default 8090).
It intentionally does **not** route to the HTTPS connector (`tc.securePort`,
default 8443): the Tomcat keystore is self-signed with no IP SANs, so
attempting TLS verification of the backend would cause Traefik to return
`HTTP 500`. Route to the HTTP port so the application handles the protocol
logic.

### [5.2] Dynamic Database Configuration
You can dynamically point the application to different PostgreSQL instances by setting the following environment variables in your deployment or Helm values:
- `PG_HOST`: The hostname of the database (e.g., `tck8s-iam-db`).
- `PG_PORT`: The port of the database (e.g., `5432`).

These variables are used to patch the JDBC connection URL during the build process.

---

### [5.3]  Tomcat Manager Environment Settings (`TC_*`)

The app container inherits the same `TC_*` environment contract as the
`tomcat-ant-img` container. These are defined in `values.yaml` under the `tc:`
block and injected into the app container's `env:` by `templates/app-deployment.yaml`.

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `TC_NAME` | Container name / volume prefix (informational in Kubernetes). | `tck8s-iam` |
| `TC_INSTANCE_NAME` | Tomcat instance name (`jvmRoute` and instance log prefix). Must match the instance directory (e.g. `.../instances/tc1`). | `tc1` |
| `TC_HOSTNAME_FQDN` | Virtual host for the Tomcat Manager. Set to the **Kubernetes Service** FQDN so the Manager URL is stable across pod rollouts (the pod name changes every rollout). | `tck8s-iam-service.tck8s-iam.svc.cluster.local` |
| `TC_NON_SECURE_PORT` | HTTP connector port (must be > 1024). | `8090` |
| `TC_SECURE_PORT` | HTTPS connector port (must be > 1024). | `8443` |
| `TC_REMOTE_ADDR_ALLOW` | Comma-separated `RemoteAddrValve` allow list (CIDRs/patterns). Allow loopback and the Kubernetes **pod network CIDR** (`CALICO_IPV4POOL_CIDR` for Calico). The Docker bridge network (`172.17.0.0/16`) does NOT exist in Kubernetes. If traffic to the Tomcat Manager is terminated by an ingress (e.g. Traefik) and arrives from the host network, add the host CIDR (see below). | `127.0.0.0/8,10.1.0.0/16,192.168.1.0/24` |

**`TC_REMOTE_ADDR_ALLOW` matters for the Tomcat Manager deploy step.** The
deploy PUT originates from Traefik on the host, so the host network CIDR must be
included or the Manager returns `HTTP 403`. The value is injected into the
Manager's `RemoteCIDRValve` at container startup (only re-written on first run
or when `configured = false`).

**`TC_HOSTNAME_FQDN` matters most.** It must match the Tomcat `Host` element and
the keystore `keyAlias` so the Manager responds on the configured virtual host.
Use the Service FQDN (stable across rollouts), not the pod name. Update it in
`values.yaml` when you change the Service name or namespace.

---

## Appendix


## 🔗 Connection Details

- **Internal Database Host:** `tck8s-iam-db`
- **Database URL Template:** `postgresql://postgres:PASSWORD@tck8s-iam-db:5432/postgres`


## 💾 Volume & Persistence

| Volume Name | Purpose | Default Size |
| :--- | :--- | :--- |
| `db-data` | PostgreSQL data files | 20Gi |
| `tc-iam-webapps` | Tomcat web applications | 5Gi |
| `tc-iam-backup` | Application backups | 5Gi |
| `tc-iam-logs` | Tomcat and application logs | 2Gi |
| `tc-iam-conf` | Application configuration | 1Gi |
| `tc-iam-secrets` | Sensitive credentials | 1Gi |


### Storage Class ownership & volume retention

The chart **owns** the `local-path` StorageClass (`templates/storageclass.yaml`) with
`reclaimPolicy: Retain`. This is what stops volume data loss on restart, rollout, or
`helm uninstall`.

- **Why Retain?** With `Delete`, deleting a PVC wipes its bound PersistentVolume (PV) and
  the data on the node. With `Retain`, the data survives.
- **Existing PVs:** PVs do **not** inherit a StorageClass's reclaim policy. After
  deploying the Retain StorageClass, migrate any already-bound PVs:
  ```sh
  ./scripts/migrate_pv_reclaim_policy.sh
  ```
- **Existing cluster SC:** If the cluster already has a `local-path` SC with an immutable
  `Delete` policy, patch it to `Retain` (if allowed) or let the chart own a fresh one.
- **`helm uninstall`:** The chart-owned SC is kept (`sc.keep: true`), so `helm uninstall` +
  `helm install` is a clean, repeatable way to prove persistence end-to-end. See
  **3d. Clean Re-install** for the full teardown-and-reinstall procedure.

### Verify retention

```sh
kubectl get pv -n tck8s-iam -o custom-columns='NAME:.metadata.name,RECLAIM:.spec.persistentVolumeReclaimPolicy,STATUS:.status.phase'
```
All PVs should show `Retain` and `Bound`.


## Ingress `apiVersion` fix

The Ingress resource uses `apiVersion: networking.k8s.io/v1` (the standard
Kubernetes group), **not** the (erroneous) `networking.kubernetes.io/v1`
group. If `helm install` fails with

```
no matches for kind "Ingress" in version "networking.kubernetes.io/v1"
```

the cluster has not registered the `networking.kubernetes.io/v1` group (e.g.
Traefik registers only `traefik.io/v1alpha1` and the standard
`networking.k8s.io/v1`). The fix is already in
[`templates/ingress.yaml`](templates/ingress.yaml).

## Image pull policy

`app.imagePullPolicy` is set to `Always` in `values.yaml`, so a rebuilt
`aviumlabs/tomcat-ant` image is re-pulled on every `helm install` (rather than
being skipped as "already present").

## Storage Class workaround

This chart **owns** a `local-path` StorageClass with `reclaimPolicy: Retain`
(`templates/storageclass.yaml`).

> **Note:** The chart's `templates/storageclass.yaml` uses
> `apiVersion: storage.k8s.io/v1` (the correct StorageClass version). With this
> version, `helm install` creates the SC on supported clusters. If `helm install`
> still fails with:
>
> ```
> resource mapping not found for name: "local-path" ... no matches for kind "StorageClass"
> ```
>
> pre-create the StorageClass, then install with `--set sc.enabled=false`:
>
> ```sh
> helm template . --show-only templates/storageclass.yaml | kubectl apply -f -
> helm install tck8s-iam . -f values.yaml -f values-local.yaml --set sc.enabled=false --namespace tck8s-iam
> ```
>
> > The chart will not create the SC on this cluster, but the pre-created one
> > (with `reclaimPolicy: Retain`) is what the PVCs need to bind. See the
> > **💾 Volume & Persistence** section for how retention is enforced.


> **Idempotent:** The `--ignore-not-found` flag (kubectl 1.19+) makes each delete a
> no-op if the resource is already gone, so you can safely re-run the whole sequence
> without errors such as `storageclasses.storage.k8s.io "local-path" not found`.

> **What survives vs. what is wiped:**
> - **Survives:** The data on each bound PV. With `reclaimPolicy: Retain` the
>   PVs are never deleted, so PostgreSQL data, webapps, backups, logs, conf, and
>   secrets all persist across the teardown.
> - **Wiped:** PVCs, PVs, the StorageClass, the pods, the release, and all
>   namespace state.
>
> If a cluster already has a `local-path` SC with an immutable `Delete` policy,
> patch it to `Retain` first (or pre-create the SC and install with
> `--set sc.enabled=false`).


## Archive

**Delete every PersistentVolumeClaim in the namespace:**
```sh
kubectl delete pvc --all -n tck8s-iam
```

**Delete the chart-owned StorageClass (cluster-scoped):**
```sh
kubectl delete sc local-path
```

