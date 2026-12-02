# tck8s-iam

A production-ready Kubernetes application for IAM (Identity and Access Management) running on a Tomcat stack with a PostgreSQL backend.

This project is designed as a **Hot-Loop Development Environment**, where code changes in the `ssb` directory are instantly reflected in the running Kubernetes containers via bind mounts and automatic hot-reloading.

## Prerequisites

- `kubectl` installed and configured.
- `helm` installed.
- Python 3.8+ (for secret generation).
- A Kubernetes cluster with **Traefik Ingress Controller** installed.
- `local-path-provisioner` for dynamic volume provisioning.

## 🚀 Fresh Start Guide

Follow these steps to deploy the service from scratch on a new machine.

### 1. Environment Setup

First, configure your local project paths. This allows the Kubernetes manifests to map your local development files (like the `ssb` source code) into the containers.

**A. Generate `values-local.yaml`**
Create a `values-local.yaml` file in the project root. Replace the placeholder paths with your actual absolute paths.

```bash
cat <<EOF > values-local.yaml
app:
  ssb_host_path: /home/user/Development/source/iam-learning-lab/src/ssb

project_root: /home/user/Development/source/iam-learning-lab/src/tck8s-iam
EOF
```

### 2. Secret Provisioning

The application requires sensitive credentials for the database and Tomcat manager. We use a script to ensure these are injected correctly.


> **Note:** The IdentityIQ-specific schema credentials come from `src/ssb/.pgpass`, which is bind-mounted into the app container at runtime. No separate schema secret is required.

### 3. Deployment

Deploy the entire stack using Helm. This will provision the database, the application, the Ingress rules, and the necessary persistent volumes.

```bash
helm install tck8s-iam ./ -f values.yaml -f values-local.yaml --namespace tck8s-iam
```

#### 3a. Ingress `apiVersion` fix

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

#### 3b. Image pull policy

`app.imagePullPolicy` is set to `Always` in `values.yaml`, so a rebuilt
`aviumlabs/tomcat-ant` image is re-pulled on every `helm install` (rather than
being skipped as "already present").

### 4. Verification

Once deployed, verify that the pods are running:
```bash
kubectl get pods -n tck8s-iam
```

The application is exposed externally via **Traefik Ingress**. You can access it using the hostname configured in your Ingress resources (typically via a local DNS entry or by port-forwarding the Traefik service).

---

## 🚦 Deployment Modes

Once the stack is up, the `iiqdeptools.py` entrypoint drives IdentityIQ lifecycle
operations. Two high-level modes are available:

```bash
# Full initialization: configure, build the WAR, deploy, and extend the schema.
iiqdeptools.py --init -H tck8s-iam-db

# Redeploy a new release (build WAR + deploy only; schema is NOT re-extended).
iiqdeptools.py --update -H tck8s-iam-db

# Redeploy a new release AND extend the database schema in the same run.
iiqdeptools.py --update --update-schema -H tck8s-iam-db
```

> **Note:** Run the script directly (it is copied into the container at deploy
> time and is executable). Run from the project root inside the container or via
> `kubectl exec -it <pod> --`.

- `--init` runs the full sequence (config → build WAR → deploy → extend schema)
  and is equivalent to `--update --update-schema`.
- `--update` rebuilds and deploys the WAR. It does **not** extend the database
  schema by default (schema extension is a one-time step performed by `--init`).
  Pass `--update-schema` to also run the extended schema install.
- `-H/--db-host` and `-P/--db-port` set the database host and port.

Low-level options (`--config-iiq`, `--backup-db`, `--build-iiq`, `--deploy-iiq`)
are ignored when a mode is given.

---

## 🛠 Configuration & Networking

### External Access (Traefik Ingress)
Instead of using `NodePort`, this project uses **Traefik Ingress** for external traffic. This allows for standard HTTP/HTTPS routing and avoids Kubernetes port range restrictions.

The Traefik ingress terminates TLS at the ingress (port 80) and forwards
**plain HTTP** to the Tomcat HTTP connector (`tc.nonSecurePort`, default 8090).
It intentionally does **not** route to the HTTPS connector (`tc.securePort`,
default 8443): the Tomcat keystore is self-signed with no IP SANs, so
attempting TLS verification of the backend would cause Traefik to return
`HTTP 500`. Route to the HTTP port so the application handles the protocol
logic.

### Dynamic Database Configuration
You can dynamically point the application to different PostgreSQL instances by setting the following environment variables in your deployment or Helm values:
- `PG_HOST`: The hostname of the database (e.g., `tck8s-iam-db`).
- `PG_PORT`: The port of the database (e.g., `5432`).

These variables are used to patch the JDBC connection URL during the build process.

---

### Tomcat Manager Environment Settings (`TC_*`)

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
