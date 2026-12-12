# tcdocker-iam

Docker Compose deployment of **SailPoint IdentityIQ 8.4p4** on **Apache Tomcat
9** with a **PostgreSQL 15** backend. The `ssb` source directory is bind-mounted
into the app container for hot-reloading.

- Working dir: `iam-learning-lab`
- Chart: `src/tcdocker-iam/` (Docker Compose)
- Shared build tools: `src/tcdocker-iam/scripts/iam-deptools` (git **submodule**)
- Secrets: `.secret_db` (gitignored), `src/ssb/.pgpass` (gitignored)

---

### PostgreSQL and IdentityIQ Schema Secrets 

Generate the database password and the IdentityIQ scheme password file with the 
`setup_secrets.py` (in the `iam-deptools` submodule). The script runs on the 
**host** and writes the **bare** password value to `.secret_db` (gitignored), 
which the compose secret consumes via `secrets: postgres_password: file: ./.secret_db`.

#### .pgpass (shared IdentityIQ connection file)

For tools that read PostgreSQL credentials from a `.pgpass` file (e.g. inside the
app pod), generate the shared `.pgpass` with the same script. It writes the
**shared** `src/ssb/.pgpass` (one IdentityIQ `src/ssb` for both deployments) and
the **project-specific** `.secret_db`:

```sh
python3 scripts/iam-deptools/src/setup_secrets.py --pgpass --keys postgres_password --length 32 --type alphanumeric
```

- `.secret_db` is written to the **project root** (`tcdocker-iam/.secret_db` or
  `tck8s-iam/.secret_db`) — independent per deployment.
- `.pgpass` is written to the **shared** `src/ssb/.pgpass` with one row per
  IdentityIQ role (`identityiq`, `identityiqPlugin`, `identityiqah`, `postgres`).
  The database host is derived from the project directory name
  (`tcdocker-iam` → `tcdocker-iam-db`, `tck8s-iam` → `tck8s-iam-db`).
- **Run it from the project root.** If not run from a `tcdocker-iam` / `tck8s-iam`
  directory, the script fails with a message telling you to run from the project
  directory.

---

## [1] 🚀 New Install

Start the stack. The `tcdocker-iam-db` service has a `pg_isready` healthcheck; 
the `tcdocker-iam-app` service waits on `service_healthy` via `depends_on`.

```sh
set -a
```

```sh
. .env
```

```sh
set +a
```

```sh
docker compose up -d
```

Ensure the containers are `Up` (not `Created`) before deploying IdentityIQ:

```sh
docker compose ps
```

Access the app shell from the host:

```sh
docker compose exec -it tcdocker-iam-app /bin/ash
```

Deploy IdentityIQ. The `iiqdeptools.py` entrypoint drives the lifecycle. For a
fresh install, only `--init` is required (see
[Deployment Modes](#3-deployment-modes)).

```sh
iiqdeptools.py --init -H tcdocker-iam-db
```
---

## [2] 🔄 Deployment Lifecycle

The lifecycle is driven by `iiqdeptools.py`, which runs **inside** the app
container (`deptools` is baked into the Tomcat image). To run any lifecycle
command:

```sh
docker compose exec -it tcdocker-iam-app /bin/ash
# <command>
```

### [2.1] Stop / Start the Stack

Docker Compose has no Helm-style pause/resume. Stop the containers without
deleting them, then start again when you need to deploy.

**Stop (suspend):**

```sh
docker compose stop
```

**Start (resume):**

```sh
docker compose start
```

This does **not** delete the containers or their volumes — it just halts the
processes. The `tcdocker-iam-db` volume persists across stop/start cycles.

> **Note:** Run the script directly (it is mounted into the container at deploy
> time and is executable). Run from the project root.

> **Volume behavior:**
- `stop` / `start` **keep** the volumes. Data persists across stop/start.
- `down -v` (clean install) **removes** the volumes. Data does not persist.

### [2.2] Clean Re-install

To wipe all state and start from scratch again, tear down the stack **with
volumes** (`-v`). This removes the `tcd-db-data` volume so the PostgreSQL data does
not carry over. The stack is then re-provisioned from scratch.

```sh
docker compose down -v
```

```sh
docker compose up -d
```

```sh
docker compose exec -it tcdocker-iam-app /bin/ash
```

```sh
iiqdeptools.py --init -H tcdocker-iam-db
```

---

## [3] 🚦 Deployment Modes

Once the stack is up, the `iiqdeptools.py` entrypoint drives IdentityIQ lifecycle
operations.

**Clean install:** For a brand new or clean install, **only** `--init` is
required. It runs the full sequence in a single step — configure IdentityIQ,
build the WAR, deploy IdentityIQ, and extend the database schema. There is no
separate update or schema step for a fresh install.

```sh
iiqdeptools.py --init -H <database_host_name>
```

**Update a release:** To rebuild and redeploy the IdentityIQ WAR without
touching the database schema, use `--update`. Pass `--update-schema` to also
re-run the
extended schema install — this is the follow-up step used only when you have
changed the extended-attribute configuration (e.g. `build.custom.extended-idattrs.xml`).

> **Note:** Run the script directly (it is mounted into the container at deploy
> time and is executable). Run from the project root inside the container or via
> `docker compose exec -it app /bin/ash --`.

```sh
iiqdeptools.py --update -H <database_host_name>
```

```sh
iiqdeptools.py --update --update-schema -H <database_host_name>
```

- `--init` runs the full sequence (config → build WAR → deploy → extend schema)
  and is the single required step for a brand new or clean install.
- `--update` rebuilds and deploys the WAR. It does **not** extend the database
  schema by default. Pass `--update-schema` to also run the extended schema
  install (used after changing the extended-attribute configuration).
- `-H/--db-host` and `-P/--db-port` set the database host and port. **In Docker**
  these are unnecessary — the compose service is named `db`, so the default host
  (`db`) and port (`5432`) are already correct. Omit `-H tck8s-iam-db`.

Low-level options (`--config-iiq`, `--backup-db`, `--build-iiq`, `--deploy-iiq`)
are ignored when a mode is given.

---

## [4] 🛠 Configuration & Networking

### [4.1] External Access

The app container binds the Tomcat HTTP connector (`8090`) and HTTPS connector
(`8443`) to the host:

```yaml
ports:
  - "8090:8090"
  - "8443:8443"
```

Access the app over HTTP on `8090` and HTTPS on `8443`. The HTTPS connector is
self-signed; access it with an exception or the certificate identity configured
in `.env` (`TC_CERT_*`).

### [4.2] Dynamic Database Configuration

You can dynamically point the application to different PostgreSQL instances by
setting the following environment variables in `.env`:

- `PG_HOST`: The hostname of the database (default `db`).
- `PG_PORT`: The port of the database (default `5432`).

These variables are used to patch the JDBC connection URL during the build process.

### [4.3] Tomcat Manager Environment Settings (`TC_*`)

The app container inherits the same `TC_*` environment contract as the
`tomcat-ant-img` container. These are defined in `.env` and injected into the app
container at startup.

| Variable | Purpose | Default |
| :--- | :--- | :--- |
| `TC_NAME` | Container name / volume prefix (informational). | `ap2` |
| `TC_INSTANCE_NAME` | Tomcat instance name (`jvmRoute` and instance log prefix). Must match the instance directory (e.g. `.../instances/tc1`). | `tc1` |
| `TC_HOSTNAME_FQDN` | Virtual host for the Tomcat Manager. Set to the container hostname so the Manager URL is stable across rollouts. | `ap2.aviumlabs.test` |
| `TC_NON_SECURE_PORT` | HTTP connector port (must be > 1024). | `8090` |
| `TC_SECURE_PORT` | HTTPS connector port (must be > 1024). | `8443` |
| `TC_REMOTE_ADDR_ALLOW` | Comma-separated `RemoteAddrValve` allow list (CIDRs/patterns). Allow loopback and the Docker bridge network (`172.17.0.0/16`). | `172.17.0.0/16,192.168.1.0/24` |
| `TC_CERT_*` | Certificate identity and SANs for the self-signed HTTPS keystore. | see `.env` |

**`TC_REMOTE_ADDR_ALLOW` matters for the Tomcat Manager deploy step.** The deploy
PUT originates from the host, so the host network CIDR must be included or the
Manager returns `HTTP 403`.

**`TC_HOSTNAME_FQDN` matters most.** It must match the Tomcat `Host` element and
the keystore `keyAlias` so the Manager responds on the configured virtual host.

---

## Archive


```sh
python3 scripts/iam-deptools/src/setup_secrets.py --write-file .secret_db --keys postgres_password --length 32 --type alphanumeric
```

The `.secret_db` is independent per deployment — generate a fresh one for each.

