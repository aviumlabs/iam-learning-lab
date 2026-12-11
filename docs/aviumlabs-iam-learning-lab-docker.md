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

**macOS**
```shell
date +%s | shasum -a 256 | base64 | head -c14 > .secret_db
```

**linux-gnu**
```shell
date +%s | sha256sum | base64 | head -c14 > .secret_db
```

**Windows**
```PowerShell
$DB_SECRET_FILE = "$pwd\.secret_db"

# Generate a random password of length PwLength, defaults to 14 characters
function New-RandomPassword {
    param (
        [int]$PwLength = 14
    )
    # Char 97 - 122 'a-z'
    # Char 65 - 90 'A-Z'
    # Char 48 - 57 '0-9'
    # Char 45 '-'
    # Char 43 '+'
    $char_list = [char]97..[char]122 + [char]65..[char]90 + [char]48..[char]57 `
    + [char]43 + [char]45

    # Select a random character from the list and convert back to character
    $pass = -Join ((Get-Random -InputObject $char_list -Count $PwLength) | ForEach-Object {[char]$_})
    
    return $pass
}

# Write the database secret file
function Write-DbSecret {
    $line1 = Get-RandomPassword
    
    $line1 | Out-File -FilePath $DB_SECRET_FILE -NoClobber
}

# Script Driver
function main {
    Write-DbSecret
}

main
```

### pgpass File Content
Replace the bracketed text with the correct passwords.
```
db:5432:identityiq:identityiq:<identityiq-password>
db:5432:identityiqPlugin:identityiqPlugin:<identityiqPlugin-password>
db:5432:identityiqah:identityiqah:<identityiqah-password>
db:5432:postgres:postgres:<generated-postgres-password>
```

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