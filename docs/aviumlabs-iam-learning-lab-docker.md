Avium Labs IAM Learning Lab Docker Environment Guide (c) by Michael Konrad

Avium Labs IAM Learning Lab Docker Environment is licensed under a
Creative Commons Attribution 4.0 International License.

You should have received a copy of the license along with this
work. If not, see <http://creativecommons.org/licenses/by/4.0/>


The included docker compose file launches a stack that meets the requirements 
to run SailPoint IdentityIQ.

PostgreSQL 15.x
Apache Tomcat 9.0.x

## Prerequisite Steps

Prior to launching the docker environment the database password file needs to 
be generated and the .pgpass file created.

Create these files in the tcdocker-iam directory.

Various shell scripts that can be used to generate the password file. 

### PostgreSQL Password

`setup_secrets.py` runs on the **host** (it needs `kubectl` for the K8s path), so
it is **not** bind-mounted into the app container. Generate the password with the
shared script from the repo root, against the `iam-deptools` submodule:

```shell
python3 scripts/iam-deptools/src/setup_secrets.py --write-file .secret_db --keys postgres_password --length 32 --type alphanumeric
```

This writes the **bare** password value to `.secret_db` (gitignored), which the
Docker compose secret consumes via `secrets: postgres_password: file: ./.secret_db`.
The `.secret_db` is independent per deployment — generate a fresh one for each.
### pgpass File Content
Replace the bracketed text with the correct passwords.
```
db:5432:identityiq:identityiq:<identityiq-password>
db:5432:identityiqPlugin:identityiqPlugin:<identityiqPlugin-password>
db:5432:identityiqah:identityiqah:<identityiqah-password>
db:5432:postgres:postgres:<generated-postgres-password>
```

The `.pgpass` is generated with the shared `setup_secrets.py` from the **project root**
(`tcdocker-iam` or `tck8s-iam`). It writes the **shared** `src/ssb/.pgpass` (one
IdentityIQ `src/ssb`) and the **project-specific** `.secret_db`:

```sh
python3 scripts/iam-deptools/src/setup_secrets.py --pgpass --keys postgres_password --length 32 --type alphanumeric
```

- `.secret_db` is written to the project root — independent per deployment.
- The database host in `.pgpass` is derived from the project directory name
  (`tcdocker-iam` → `tcdocker-iam-db`, `tck8s-iam` → `tck8s-iam-db`).
- **Run it from the project root.** If not run from a `tcdocker-iam` / `tck8s-iam`
  directory, the script fails telling you to run from the project directory.

## Shared Build Tool (Submodule)

The deployment orchestration script `iiqdeptools.py` lives in a git submodule
shared across the Docker and Kubernetes deployments:

```
src/tcdocker-iam/scripts/iam-deptools/src/iiqdeptools.py
```

- The submodule is pinned to `main` (tracked via a URL-only `.gitmodules`
  entry). It mirrors the copy under `src/tck8s-iam/scripts/iam-deptools` so
  both deployment paths stay in lockstep.
- `compose.yaml` binds the script into the app container:

  ```yaml
  - ../scripts/iam-deptools/src/iiqdeptools.py:/usr/local/bin/iiqdeptools.py
  ```

  Note the path: the file is at `scripts/iam-deptools/src/iiqdeptools.py`,
  not `scripts/iiqdeptools.py`.

- After cloning, initialize the submodule and confirm it is checked out:

  ```shell
  git submodule update --init --recursive
  git submodule status
  ```

## Initializing the Docker Environment

The base Apache Tomcat image for this project is maintained here:
[Avium Labs - Tomcat Ant](https://github.com/aviumlabs/tomcat-ant-img).
Check this site for the latest release and update the Docker compose file.

In the docker compose file, update the `app` `image` entry to the desired Apache Tomcat version.

## Stack Start

The containers can either be run in the foreground or the background of the shell.

Run the containers in the foreground:
```shell
docker compose up
```

Run the containers in the background:
```shell
docker compose up -d
```

## Stack Access

To access the application server, run the following docker command:

```shell
docker compose exec -it app /bin/ash
```

## Directory Structure

Tomcat instance directory: /opt/tomcat/instances/tc1

The IdentityIQ Standard Services Build (SSB) is bind mounted in the container.

SSB directory: /opt/tomcat/ssb


## Initial Deployment

`iiqdeptools.py` imports `deptools`, which is baked into the Tomcat image —
run it **inside** the app container:

```shell
docker compose exec -it app /bin/ash
```

Then initialize the full IdentityIQ environment in one step:

```shell
iiqdeptools.py --init
```

It runs the four steps in the required order: configure (`-c`), build
the WAR (`-b y`), deploy, and extend the Identity schema (one-time).
See the [Shared Build Tool (Submodule)](#shared-build-tool-submodule)
section for why the import order matters.

For finer control, the equivalent manual sequence is:

```shell
iiqdeptools -b n   # extract database schema files
iiqdeptools.py -c  # configure the IdentityIQ environment
iiqdeptools.py -b y # build the IdentityIQ WAR
iiqdeptools.py -d y # deploy and extend the Identity schema
```

## Regular Deployments

**IdentityIQ Build WAR**
```shell
iiqdeptools.py -b y
```

**IdentityIQ Deployment**
```shell
iiqdeptools.py -d n
```



## Database

The Postgres database password is generated dynamically and is located here:
/run/secrets/postgres_password.

To connect to the PostgreSQL database from the application server:
```shell
psql postgres -U postgres -h db
```