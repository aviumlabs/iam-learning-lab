# tck8s-iam

A lab-ready Kubernetes SailPoint IdentityIQ deployment running on Apache Tomcat and PostgreSQL.


## Agent knowledge

This repo ships an agent reference at [`.agents/agents/AGENTS.md`](.agents/agents/AGENTS.md).
It is **not** a recipe or agent — it is a reference/guide document for future AI agents
and delegates working on this stack. Read it first to learn the deployment commands,
schema constraints, and the deployment gotchas (init-file import order, the
hostpath-provisioner rolling-restart storm, secret handling, Traefik HTTP routing,
extended Identity attributes, and submodule handling) without rediscovering them.

To pull the file into your current session, run:

```sh
cat .agents/agents/AGENTS.md
```

`git submodule update --init --remote`


## [1]  🚀 New Install

Follow these steps to deploy the service from scratch on a new machine.

> **Reinstalling?** To wipe all state and start over, run the full teardown-and-reinstall
> procedure in **Clean Re-install** (after deployment).


### [1.1]  Prerequisite Installation / Configuration

Section 1.1 and 1.2 are only required for the initial configuration of the Kubernetes 
environment.


#### [1.1.1] Install Traefik via Helm                                                                                                                                                                   
##### [1.1.1.1] Docker Desktop (install Traefik)

Docker Desktop ships Traefik v3 in its `docker-desktop` cluster, but it is **not
installed as a running Service or Ingress resource** out of the box. If
`kubectl -n docker-desktop get svc,ingress` returns *No resources found*, install it.
Use the `ingress` namespace to match the chart's convention:

```sh
kubectl create namespace ingress
```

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

> 
> NAME                    CHART VERSION   APP VERSION     DESCRIPTION
> traefik/traefik         43.3.1          v3.8.2          A Traefik based Kubernetes ingress controller
> traefik/traefik-crds    1.18.0                          A Traefik based Kubernetes ingress controller
> traefik/traefik-hub     4.2.0           v2.11.0         Traefik Hub Ingress Controller
> traefik/traefik-mesh    4.1.1           v1.4.8          Traefik Mesh - Simpler Service Mesh
> traefik/traefikee       4.2.15          v2.12.15        Traefik Enterprise is a unified cloud-native ne...
>  

Adjust the `image.tag` based on the version installed:

```sh
helm install traefik \
  traefik/traefik \
  --namespace ingress \
  --create-namespace \
  --set image.tag=v3.8.2 \
  --wait \
  --timeout 10m
```

> The chart's `ingress.yaml` uses Traefik v3 annotations and routes to the Tomcat
> HTTP connector, so it works against the Docker Desktop controller.

To let Traefik front the app on the host, port-forward it. **Use non-privileged host
ports (>= 1024)** — macOS Docker Desktop reserves ports below 1024 for the system, so
`80:80`/`443:443` will fail. Access the app directly on the mapped ports instead
(`8090`/`8443`, below).


##### [1.1.1.2] Other clusters (install Traefik via Helm)

```sh
kubectl create namespace ingress
```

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
  --set image.tag=v3.8.2 \
  --wait \
  --timeout 10m
``` 

**Verify Traefik is running:**
```sh
kubectl -n ingress get pods,services
```

```sh
kubectl -n ingress rollout status ds/traefik
```  

#### [1.1.1.3] MetalLB (bare-metal / kubeadm clusters)

> **Docker Desktop:** Skip this section. Docker Desktop doesn't run MetalLB —
> port-forward or NodePort (below) is enough.

MetalLB is a **LoadBalancer controller** for clusters without a cloud provider
(kubeadm, bare-metal, or Docker Desktop). It gives `LoadBalancer` services a real
IP so `https://iiq.local` works without port-forwarding.

MetalLB is **not** a replacement for Traefik — they work together:

| | MetalLB | Traefik |
|---|---|---|
| Layer | L4 (network) | L7 (application) |
| Role | Assigns a real IP to `LoadBalancer` services | Routes requests to the app (8090) |
| Needed on | Bare-metal / kubeadm | Any cluster wanting routing |

**Install MetalLB:**
```sh
kubectl apply -f https://raw.githubusercontent.com/metallb/metallb/main/manifests/manifests.yaml
kubectl apply -f https://raw.githubusercontent.com/metallb/manifests/main/config/crd/metallb.io_crd.yaml
```

**Configure an address pool** (adjust the range to your cluster's subnet):
```sh
kubectl apply -f - <<EOF
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: pool
  namespace: metallb
spec:
  addresses:
  - 192.168.2.100-192.168.2.200
EOF
```

**Assign an IP to the Traefik service:**
```sh
kubectl patch svc traefik -n ingress -p '{"spec":{"loadBalancerIP":"192.168.2.100"}}'
```

**Verify the LoadBalancer IP is assigned:**
```sh
kubectl get svc traefik -n ingress -o wide
```

You should now see a real IP in the `EXTERNAL-IP` column. Add it to `/etc/hosts`:

```sh
echo "192.168.2.100 iiq.local" | sudo tee -a /etc/hosts
```

Then access the app directly:

```sh
curl -k https://iiq.local/identityiq/login.jsf
```

> **Should MetalLB be the default instead of Traefik?** No. MetalLB provides the IP;
> Traefik does the routing. Install both on bare-metal clusters: MetalLB for the IP,
> Traefik for the routing. On Docker Desktop, skip MetalLB and use NodePort instead.

#### [1.1.2] Install Local-Path-Provisioner

> **Docker Desktop:** Skip this section. Docker Desktop uses its native named-volume
> driver, so no provisioner is needed. Leave `storage.defaultClassName` empty in
> `values.yaml` and the PVCs bind to Docker's default volumes automatically.

This deployment uses rancher.io to dynamically provision local volumes with the 
official `rancher/local-path-provisioner` running as a **pod-based Deployment**, 
not as a systemd service. The pod runs the provisioner inside the cluster (with 
a kubeconfig that reaches the API server) and creates PVs for your PVCs
automatically. This is the documented, supported deployment.


##### [1.1.2.1] Apply the Rancher local-path-provisioner

Apply the official Rancher manifest. It creates the Namespace, ServiceAccount, RBAC
bindings, Deployment, ConfigMap, and StorageClass:

```sh
kubectl apply -f https://raw.githubusercontent.com/rancher/local-path-provisioner/master/deploy/local-path-storage.yaml
```

This creates a `local-path` StorageClass with `provisioner: rancher.io/local-path`,
`volumeBindingMode: WaitForFirstConsumer`, and `reclaimPolicy: Delete`. The provisioner
Deployment watches **all namespaces** for PVCs (via the controller's default PVC
informer), so PVCs in `tck8s-iam` bind **without any namespace alignment**.


##### [1.1.2.2] Verify the provisioner pod is running

```sh
kubectl -n local-path-storage get pods
```

You should see `local-path-provisioner-xxxxx` with STATUS `Running`. Verify the
StorageClass was created:

```sh
kubectl get sc local-path -o custom-columns=NAME:.metadata.name,PROVISIONER:.provisioner,VBM:.volumeBindingMode,RECLAIM:.reclaimPolicy
```


#### [1.1.3] Environment Setup

First, configure your local development settings. This allows the Kubernetes manifests 
to map your local development files (like the `ssb` source code) into the containers.


##### [1.1.3.1] Generate `values-local.yaml`
Create a `values-local.yaml` file in the project root. Replace the placeholder paths with your actual absolute paths.

```sh
cat <<EOF > values-local.yaml
app:
  ssb_host_path: /path/to/iam-learning-lab/src/ssb

project_root: /path/to/iam-learning-lab/src/tck8s-iam

# Certificate identity and SANs. These override the values.yaml defaults.
# Leave tc.cert.sans empty to use the baseline SANs only.
tc:
  cert:
    org: "Your Org"
    locality: "Your Locality"
    country: "Your Country"
    sans: ""          # Baseline SANs: 127.0.0.1, 0.0.0.0, and the Service FQDN (TC_HOSTNAME_FQDN).
    validity: 180
EOF
```

> These `tc.cert` values default to the ones in [`values.yaml`](./values.yaml)
> (`Avium Labs`, `Washington`, `US`, `DNS:iiq.local`, `180`). Override them here to
> change the certificate without editing `values.yaml`.


##### [1.1.3.2] Certificate generation and SANs

The app container generates a **self-signed PKCS12 HTTPS keystore on first start**
(PKCS12, not JKS, because only PKCS12 can carry Subject Alternative Names). The
identity and SAN fields are driven by the `tc.cert:` block above, which mirrors the
`TC_CERT_*` env vars in
[`src/tcdocker-iam/.env`](../tcdocker-iam/.env):

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `tc.cert.org` | Certificate subject DN — Organizational Name. | `Avium Labs` |
| `tc.cert.locality` | Certificate subject DN — Locality. | `Washington` |
| `tc.cert.country` | Certificate subject DN — Country. | `US` |
| `tc.cert.sans` | Extra Subject Alternative Names, appended to the baseline of `127.0.0.1`, `0.0.0.0`, and `TC_HOSTNAME_FQDN`. Comma-separated, colon-delimited entries, e.g. `"10.42.1.5,DNS:iiq.local"`. | `""` (baseline only) |
| `tc.cert.validity` | Certificate validity in days (self-signed, generated on first start). | `180` |

**Keep the baseline SANs only.** The baseline (`127.0.0.1`, `0.0.0.0`, and
`TC_HOSTNAME_FQDN`) already covers the stable identifier, so `tc.cert.sans` should
normally be left empty. If you set it, use **DNS names only** — never a dynamic pod
IP (the pod IP changes on every rollout). For example, add the Ingress `host`
(`DNS:iiq.local`) so clients can trust the HTTPS connector without an exception.

Access the HTTPS connector on `tc.securePort` (default `8443`). For the full
semantics of each field, see
[Certificate identity and SANs](#certificate-identity-and-subject-alternative-names-sans).


### [1.2] Secret Provisioning

The application requires two distinct credentials: the Postgres root password and the
IdentityIQ schema credentials. **Do not conflate them** — they live in two separate files
and are generated by a single command.

> **Note:** The IdentityIQ-specific schema credentials come from `src/ssb/.pgpass`, which is
> bind-mounted into the app container at runtime. `iiqdeptools.py` reads it directly — no
> separate schema secret is required.


#### [1.2.1] One command generates BOTH secrets files

Run `setup_secrets.py --pgpass` from the project root. It manages **both** secrets files in a
single command:

| File | Contents | Purpose |
|------|----------|---------|
| `<project>/.secret_db` | the Postgres root password (bare value) | cluster secret source of truth |
| `src/ssb/.pgpass` | one row per IdentityIQ role + the `postgres` row | schema credentials |

Both files are gitignored. The Postgres service host is derived from the project leaf name
(`tck8s-iam` → `tck8s-iam-db`):

**Run from the project root (src/tck8s-iam). One command writes BOTH files:**
```sh
python3 scripts/iam-deptools/src/setup_secrets.py --pgpass \
  --keys postgres_password \
  --length 32 \
  --type alphanumeric
```

- `.secret_db` receives the freshly generated Postgres password.
- `src/ssb/.pgpass` receives that same password in the `postgres` row, plus one row per app
  role (`identityiq`, `identityiqPlugin`, `identityiqah`) that uses its own name as the
  password.

> Both files are generated together, so the `postgres` row in `.pgpass` always matches the
> password in `.secret_db` — no manual copy-paste, no chance of drift.


#### [1.2.2] Deriving the cluster secret from `.secret_db`

The Postgres image initializes the database from the **cluster** secret `tck8s-iam-db-secret`
(`POSTGRES_PASSWORD_FILE=/etc/secrets/db-secret`). The chart reads that password from key
`.secret_db` at `/etc/secrets/db-secret`. Therefore the cluster secret **must** be derived from
`.secret_db` — never generated independently. `.secret_db` is gitignored and is the single
source of truth for the password.

**Derive the cluster secret from .secret_db:**
```sh
kubectl create namespace tck8s-iam
```

```sh
python3 scripts/iam-deptools/src/setup_secrets.py \
  --name tck8s-iam-db-secret \
  --keys ".secret_db=$(cat .secret_db)" \
  --namespace tck8s-iam
```

The `$(cat src/tck8s-iam/.secret_db)` step guarantees the cluster secret matches 
the password the Postgres image initializes with.


### [1.3] Deployment

Deploy the stack using Helm. This will provision the database, the application, 
the Ingress rules, and the necessary persistent volumes.


**microk8s: bind PVCs to the Rancher local-path StorageClass:**
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --set sc.enabled=false --set storage.defaultClassName=local-path --namespace tck8s-iam
```

**docker-destop, use Docker Desktop default provisioner:**
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --set sc.enabled=false --namespace tck8s-iam
```

Ensure the pods are "running" prior to deploying IdentityIQ:
```sh
kubectl get pods -n tck8s-iam
```

Deploy IdentityIQ
```sh
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
```

```sh
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c "iiqdeptools.py --init -H tck8s-iam-db"
```

Open a shell session:
```sh
kubectl exec $APP_POD -it -n tck8s-iam -- /bin/ash
```

**Note:** `--init` is a one-time setup (configure → build WAR → deploy → extend
schema → import init files). It is **not** idempotent; re-running it fails at the
console-import step with `SailPointConsole$AuthenticationException: No user specified`.
For a re-deploy, run `--update --update-schema` instead (see the **💾 Volume & Persistence** 
section for the re-deploy path).


### [1.4] Verification

Once deployed, verify that the pods are running:
```sh
kubectl get pods -n tck8s-iam
```


#### [1.4.1] Verify PVCs Bind

```sh
kubectl get pvc -n tck8s-iam -o custom-columns=NAME:.metadata.name,STATUS:.status.phase,VOLUME:.volumeName
```

You should see the PVCs (e.g. `tck8s-iam-tc-db-data`) with STATUS `Bound` and a `VOLUME`
name such as `pvc-57f0c297-...`. If any PVC stays `Pending`, the provisioner pod is not
running or the StorageClass is missing.

The application is exposed externally via **Traefik Ingress**. See
[External Access (Traefik Ingress)](#51--external-access-traefik-ingress) for
how to resolve the `iiq.local` hostname, discover the Traefik service IP, and
curl the application.


#### [1.4.2] Verify IdentityIQ Deployment

Open an applicatin session:
```sh
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
```

```sh
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c "iiqdeptools.py --status identityiq"
```

```sh
kubectl exec $APP_POD -it -n tck8s-iam -- /bin/ash
```

#### [1.4.3] Verify the IdentityIQ Database Schema

`verify_installation.sh` is mounted into the app container at
`/opt/backup/verify_installation.sh` and verifies that the IdentityIQ schema was
created correctly. It confirms the `spadmin` identity and four core schema tables
(`spt_object_config`, `spt_custom`, `spt_service_definition`, `spt_task_definition`).
The full report is written to `/opt/backup/iiq-init-verify-result.txt` **and** printed
to stdout.

```sh
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c \
    "PGPASSFILE=/opt/backup/iiqbuild/.pgpass /opt/backup/verify_installation.sh"
```

Expected output (all checks PASS):

```
===================================================================
 IdentityIQ Installation Verification
===================================================================
Connection: identityiq@tck8s-iam-db:5432/identityiq
PGPASSFILE: /opt/backup/iiqbuild/.pgpass
REPORT_FILE: /opt/backup/iiq-init-verify-result.txt
===================================================================

CHECK: spadmin identity exists
-------------------------------------------------------------------
PASS: spadmin identity exists
      spadmin

CHECK: spt_object_config table exists
-------------------------------------------------------------------
PASS: spt_object_config table exists (spt_object_config)
      Columns: 10
...
===================================================================
 SUMMARY
===================================================================
  PASSED: 5
  FAILED: 0
===================================================================
RESULT: INSTALLATION VERIFICATION PASSED
```

The script always exits `0`; inspect the `SUMMARY` (PASSED/FAILED counts) and the
`RESULT:` line for the outcome. Connection parameters (`IIQ_DB_HOST`, `IIQ_DB_PORT`,
`IIQ_DB_USER`, `IIQ_DB_NAME`, `PGPASSFILE`, `REPORT_FILE`) are overridable via
environment variables.


## [2] Clean Re-install

To wipe all state and start from scratch again, remove the release and its persistent
volume claims, then reinstall. The Rancher local-path-provisioner is a one-time cluster
add-on (applied via `kubectl apply`), not part of the release lifecycle, so it is **not**
touched by this procedure — it keeps running and provisions the new PVCs. This is the
repeatable way to prove that the volume data is **wiped** (not retained) across a full
teardown and re-provision. See [A.1.1.2.7](#1127-reclaim-policy--left-at-delete-for-now)
for how to switch to `Retain` if you want the data to survive.

**Remove the Helm release.** This terminates the pods (releasing the PVCs) and deletes
the chart-owned PVCs, which reclaims their PersistentVolumes immediately with
`reclaimPolicy: Delete`:
```sh
helm uninstall tck8s-iam -n tck8s-iam
```

Ensure the PVs and PVCs have been removed; run the following command until you get the 
`No resources found in tck8s-iam namespace.` result.
```sh
kubectl get pvc -n tck8s-iam
```

**Reinstall. This re-creates the PVCs and the pods:**

microk8s: bind PVCs to the Rancher local-path StorageClass
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --set sc.enabled=false --set storage.defaultClassName=local-path --namespace tck8s-iam
```
> **Note:** The chart-owned PVCs are deleted by `helm uninstall`, so there is no
> separate `kubectl delete pvc` step. Deleting the PVCs *before* uninstalling would
> stage the reclaim — the PVs wait for the app pods to release them. Uninstalling first
> lets the PVs be reclaimed immediately.

**docker-destop, use Docker Desktop default provisioner:**
```sh
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --set sc.enabled=false --namespace tck8s-iam
```



Ensure the pods are in `Running` state prior to launching the IdentityIQ install:
```sh
kubectl get pods -n tck8s-iam
```

Deploy IdentityIQ
```sh
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
```

```sh
kubectl exec "$APP_POD" -n tck8s-iam -- /bin/sh -c "iiqdeptools.py --init -H tck8s-iam-db"
```

> **Note:** `--init` is one-time; on a re-install where data was retained, use
> `--update --update-schema` instead (see [1.1.2.5](#1125-deploy-identityiq-inside-the-app-pod)).

---

## [3] Runtime Lifecycle 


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
APP_POD=$(kubectl get pods -n tck8s-iam -l app=tck8s-iam-app -o jsonpath='{.items[0].metadata.name}')
```

```sh
kubectl exec $APP_POD -n tck8s-iam -- iiqdeptools.py --init -H tck8s-iam-db
```

**Update a release:** To rebuild and redeploy the IdentityIQ WAR without touching the
database schema, use `--update`. Pass `--update-schema` to also re-run the extended
schema install — this is the follow-up step used only when you have changed the
extended-attribute configuration (e.g. `build.custom.extended-idattrs.xml`).

```sh
kubectl exec $APP_POD -n tck8s-iam -- iiqdeptools.py --update -H tck8s-iam-db
```

```sh
kubectl exec $APP_POD -n tck8s-iam -- iiqdeptools.py --update --update-schema -H tck8s-iam-db
```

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
Instead of using `NodePort`, this project uses **Traefik Ingress** for external 
traffic. This allows for standard HTTP/HTTPS routing and avoids Kubernetes port 
range restrictions.

The Traefik ingress terminates TLS at the ingress (port 80) and forwards
**plain HTTP** to the Tomcat HTTP connector (`tc.nonSecurePort`, default 8090).
It intentionally does **not** route to the HTTPS connector (`tc.securePort`,
default 8443): the Tomcat keystore is self-signed with no IP SANs, so
attempting TLS verification of the backend would cause Traefik to return
`HTTP 500`. Route to the HTTP port so the application handles the protocol
logic.

#### Resolving the `iiq.local` hostname

Traefik is the microk8s **built-in ingress controller** (not a cloud LoadBalancer),
so the cluster does not provide DNS for the ingress `host`. You must map `iiq.local`
to the Traefik service IP yourself in `/etc/hosts` (needs `sudo`):

**Discover the Traefik service IP:**
```sh
kubectl get svc -n ingress traefik -o wide
```
>  
> #   NAME     TYPE        CLUSTER-IP    ...   ->  10.152.183.105
>  

**Map iiq.local to that IP (replace the IP with your own):**
```sh
echo "10.152.183.105 iiq.local" | sudo tee -a /etc/hosts
```

The Tomcat self-signed keystore cert carries the `iiq.local` SAN (from
`tc.cert.sans` / the baseline hostname), so Traefik serves a certificate that
matches the hostname once the request reaches Traefik. **Do not** point `iiq.local`
at `127.0.0.1` — that serves Traefik's *default* certificate, which has no
`iiq.local` SAN and produces the `curl: (60) no alternative certificate subject
name matches target hostname` error.


#### Accessing the application

From the host, reach the app through Traefik with the hostname:

```sh
curl -k https://iiq.local/identityiq/login.jsf
```

**No port-forward needed.** The compose.yaml already maps the Tomcat connectors to
the host, so you can reach the app directly:

- **HTTP connector** on `http://localhost:8090/`
- **HTTPS connector** on `https://localhost:8443/identityiq/login.jsf` (use `-k` to
  skip verification of the self-signed keystore; the cert is not IP-pinned)

This is the simplest option and avoids privileged-port forwarding entirely.

- `-k` skips certificate verification for convenience; the hostname is still
  validated by the server's SAN.
- If you prefer to avoid editing `/etc/hosts`, port-forward the Traefik service
  instead. **Use a non-privileged host port** (>= 1024); macOS Docker Desktop blocks
  privileged ports below 1024. Or access the app directly on the mapped ports
  (`8090`/`8443`, below).
  ```sh
  kubectl port-forward svc/traefik -n ingress 8080:80
  # then: curl -k http://localhost:8080/identityiq/login.jsf   (HTTP, not HTTPS)
  ```


### [5.2] Dynamic Database Configuration
You can dynamically point the application to different PostgreSQL instances by 
setting the following environment variables in your deployment or Helm values:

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


#### Certificate identity and Subject Alternative Names (SANs)

The app container generates a **self-signed PKCS12 HTTPS keystore on first
start** (PKCS12, not JKS, because only PKCS12 can carry SANs). These variables
mirror the `TC_CERT_*` env vars in [`src/tcdocker-iam/.env`](../tcdocker-iam/.env)
and are defined under the `tc.cert:` sub-block:

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `tc.cert.org` | Certificate subject DN — Organizational Name. | `Avium Labs` |
| `tc.cert.locality` | Certificate subject DN — Locality. | `Washington` |
| `tc.cert.country` | Certificate subject DN — Country. | `US` |
| `tc.cert.sans` | Extra Subject Alternative Names, appended to the baseline of `127.0.0.1`, `0.0.0.0`, and `TC_HOSTNAME_FQDN`. Comma-separated, colon-delimited entries, e.g. `"10.42.1.5,DNS:iiq.local"`. | `""` (baseline only) |
| `tc.cert.validity` | Certificate validity in days (self-signed, generated on first start). | `180` |

The baseline SANs (`127.0.0.1`, `0.0.0.0`, and `TC_HOSTNAME_FQDN`) are always
present. Set `tc.cert.sans` to add extra entries — for example, the Ingress
`host` (`iiq.local`) if you want clients to trust the HTTPS connector without an
exception. Access the HTTPS connector on `tc.securePort` (default `8443`).

---

## Appendix

## 🔗 Connection Details

- **Internal Database Host:** `tck8s-iam-db`
- **Database URL Template:** `postgresql://postgres:PASSWORD@tck8s-iam-db:5432/postgres`


## 💾 Volume & Persistence

| Volume Name | Purpose | Default Size |
| :--- | :--- | :--- |
| `tc-db-data` | PostgreSQL data files | 20Gi |
| `tc-iam-webapps` | Tomcat web applications | 5Gi |
| `tc-iam-backup` | Application backups | 5Gi |
| `tc-iam-logs` | Tomcat and application logs | 2Gi |
| `tc-iam-conf` | Application configuration | 1Gi |
| `tc-iam-secrets` | Sensitive credentials | 1Gi |


### Storage Class ownership & volume retention

> **Pod-based (Rancher) approach:** With the pod-based provisioner
> ([1.1.2](#112-install-local-path-provisioner-pod-based--ranchers-documented-approach)),
> the chart's StorageClass is **disabled** via `--set sc.enabled=false`, and the
> **Rancher** `local-path` StorageClass (created by
> `kubectl apply -f deploy/local-path-storage.yaml`) is the one the PVCs bind to. That
> Rancher SC ships with `reclaimPolicy: Delete`, so volume retention is currently
> **Delete**. See [A.1.1.2.7](#1127-reclaim-policy--left-at-delete-for-now) for how to
> revisit `Retain` (e.g. via a separate StorageClass).

The chart **no longer** creates a `local-path` StorageClass (its template was removed in
favor of the pod-based Rancher provisioner). The **Rancher** `local-path` StorageClass
(created by `kubectl apply -f deploy/local-path-storage.yaml`) is authoritative.

- **Why Retain?** With `Delete`, deleting a PVC wipes its bound PersistentVolume (PV) and
  the data on the node. With `Retain`, the data survives.
- **Existing PVs:** PVs do **not** inherit a StorageClass's reclaim policy. After
  deploying a Retain StorageClass, migrate any already-bound PVs:
  ```sh
  ./scripts/migrate_pv_reclaim_policy.sh
  ```
- **Existing cluster SC:** If the cluster already has a `local-path` SC with an immutable
  `Delete` policy, patch it to `Retain` (if allowed).
- **`helm uninstall`:** The chart no longer owns an SC, so `helm uninstall` +
  `helm install` is a clean, repeatable way to prove persistence end-to-end. See
  **Clean Re-install** for the full teardown-and-reinstall procedure.


### Verify Reclaim Policy

```sh
kubectl get pv -n tck8s-iam -o custom-columns='NAME:.metadata.name,RECLAIM:.spec.persistentVolumeReclaimPolicy,STATUS:.status.phase'
```
All PVs should show `Delete` and `Bound` (the Rancher SC default). See
[A.1.1.2.7](#1127-reclaim-policy--left-at-delete-for-now) for how to switch to `Retain`.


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


## Archive

**Delete every PersistentVolumeClaim in the namespace:**
```sh
kubectl delete pvc --all -n tck8s-iam
```

**Delete the Rancher `local-path` StorageClass (cluster-scoped):**
```sh
kubectl delete sc local-path
```


### Historical Systemd Attempt

> ⚠️ **Do not** run the provisioner as a systemd service. The systemd approach advertised
> a `--provisioner-name` (`cluster.local/local-path-provisioner`) that did **not** match
> the StorageClass `provisioner` field (`rancher.io/local-path`). A PVC bound to
> StorageClass `local-path` is only ever claimed by a provisioner advertising the name
> `rancher.io/local-path`, so the mismatch meant the provisioner never claimed PVCs and
> every PVC stayed `Pending`. The pod-based Deployment advertises the correct
> `rancher.io/local-path` provisioner name, so PVs bind correctly.


#### Clean up any previously installed provisioner

If you previously installed the provisioner as a systemd service (or as a pod-based Helm
release), remove it first so its resources do not collide with the Rancher deploy:

```sh
# Remove the systemd service (if installed on the node):
sudo systemctl disable --now local-path-provisioner
sudo rm -f /etc/systemd/system/local-path-provisioner.service

# Remove any leftover pod-based release/resources (idempotent):
helm uninstall local-path-provisioner -n local-path-storage --ignore-not-found
kubectl delete ns local-path-storage --ignore-not-found
kubectl delete sa local-path-provisioner-service-account -A --ignore-not-found
kubectl delete clusterrole local-path-provisioner-role --ignore-not-found
kubectl delete clusterrolebinding local-path-provisioner-bind --ignore-not-found
kubectl delete role local-path-provisioner-role -n local-path-storage --ignore-not-found
kubectl delete rolebinding local-path-provisioner-bind -n local-path-storage --ignore-not-found
```

### Untested 


#### Reclaim policy — left at Delete for now

The Rancher StorageClass ships with `reclaimPolicy: Delete`. Retaining volume data across
`helm uninstall`/reinstall is a known gap with the pod-based Rancher SC: the
`reclaimPolicy` field is **immutable** once the SC exists, and the chart's Retain SC is
disabled via `--set sc.enabled=false`. This is intentionally left at `Delete` for now;
revisit `Retain` later, possibly via a separate StorageClass to avoid the chart/Rancher
ownership conflict (see the **💾 Volume & Persistence** section).

To change it to `Retain` (only while **no PVs are bound**):

```sh
kubectl patch sc local-path -p '{"reclaimPolicy":"Retain"}' --type=merge
```

> ⚠️ **Do not** patch to `Retain` after any PVC has bound — Kubernetes rejects it with
> `reclaimPolicy Invalid value: Retain: field is immutable`.

**Remove the Rancher local-path-provisioner resources:**
```sh
kubectl delete ns local-path-storage --ignore-not-found
kubectl delete sa local-path-provisioner-service-account -A --ignore-not-found
kubectl delete clusterrole local-path-provisioner-role --ignore-not-found
kubectl delete clusterrolebinding local-path-provisioner-bind --ignore-not-found
kubectl delete role local-path-provisioner-role -n local-path-storage --ignore-not-found
kubectl delete rolebinding local-path-provisioner-bind -n local-path-storage --ignore-not-found
```

**Re-install the local-path-provisioner:**
```sh
kubectl apply -f https://raw.githubusercontent.com/rancher/local-path-provisioner/master/deploy/local-path-storage.yaml
```

