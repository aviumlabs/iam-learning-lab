# Avium Labs IAM Learning Lab

`Avium Labs IAM Learning Lab` is a self-contained environment for 
learning about Identity and Access Management and SailPoint IdentityIQ. 

## Prerequisite IdentityIQ Downloads

The following software needs to be downloaded and copied to your **private** repository.

To complete the lab install, IdentityIQ needs to be downloaded from SailPoint 
https://community.sailpoint.com - requires a SailPoint Compass account.

IdentityIQ 8.4
* https://support.sailpoint.com/csm/en/identityiq-8-4?id=kb_article&sysparm_article=KB0021999&topic_id=6eaf23592b5acf1057d6ff5fe291bfe6

IdentityIQ 8.4p4
* https://support.sailpoint.com/csm/en/identityiq-8-4p4?id=kb_article&sysparm_article=KB0021971&topic_id=6eaf23592b5acf1057d6ff5fe291bfe6


## Project Overview

This repo contains **three deployment flavors** of the same SailPoint IdentityIQ
8.4p4 stack, running on Apache Tomcat 9 with a PostgreSQL 15 backend:

- **`src/tcdocker-iam`** — a **Docker Compose** stack. Runs IdentityIQ, PostgreSQL,
  on Docker Desktop (or any Docker host). Storage uses Docker named
  volumes. See [`src/tcdocker-iam/README.md`](./src/tcdocker-iam/README.md).
- **`src/tck8s-iam`** — a **Helm chart** stack. Deploys the same stack to a
  Kubernetes cluster (microk8s, Docker Desktop's kubeadm cluster, or bare-metal).
  Storage uses PVCs. See [`src/tck8s-iam/README.md`](./src/tck8s-iam/README.md).
- **`src/tcwindows-iam`** - a **VirtualBox** stack. A series of PowerShell
  scripts to instll Apache Tomcat, PostgreSQL, and IdentityIQ on Windows.

The subprojects share the same IdentityIQ source (`src/ssb`) and the same extended
Identity model (see [`docs/03-aviumlabs-iam-lab-identity-model.md`](./docs/03-aviumlabs-iam-lab-identity-model.md)).

> **Docker Desktop local access:** On Docker Desktop, access the app with a
> background port-forward (no Traefik install needed). The recommended path is
> documented first in [`src/tck8s-iam/README.md`](./src/tck8s-iam/README.md)
> (section [1.3.1]). Traefik Ingress is only needed for the microk8s / cloud
> external-access path.


## Git — Submodules

The IdentityIQ deployment tooling lives in the **`iam-deptools` submodule** — the
canonical home for the code (see `src/tcdocker-iam/scripts/iam-deptools` and
`src/tck8s-iam/scripts/iam-deptools`).

```
iam-deptools/
└── src/
    ├── iiqdeptools.py          # IdentityIQ deploy/verify tooling
    └── verify_installation.sh  # Post-install schema verification
└── tests/
```

Both `tcdocker-iam` and `tck8s-iam` mount the **same** `iam-deptools` submodule,
pinned to the same commit so the two deployments stay in lockstep. The parent
module `iam-deptools` (remote `https://github.com/aviumlabs/iam-deptools.git`)
is the canonical home — changes are committed there and pushed to GitHub, then
both submodules are advanced with `git submodule update --remote`.


### Updating the submodules

After committing a change to the parent `iam-deptools` repo and pushing it to
GitHub, advance both submodules in this repo:

```sh
git submodule update --remote src/tcdocker-iam/scripts/iam-deptools \
                          src/tck8s-iam/scripts/iam-deptools
```

Then commit the submodule pointer bumps **separately** in this repo
(see the AGENTS.md approval rules).


## Getting Started VirtualBox

You'll need a `GitHub` account and the following software installed on your
computer prior to starting this lab.

* VirtualBox
* GitHub CLI
* Git

Create a directory, such as `Software` on your computer. The 
`Software` directory will be mounted inside the virtual machine. 

Clone this repository in the `Software` directory by creating a new private 
repository based on this repository under your GitHub Account.

```shell
cd Software
```

```shell
gh repo create iam-learning-lab -c -d "IAM Learning Lab" --private -p aviumlabs/iam-learning-lab
```

The included .gitignore file excludes the properitary SailPoint IdentityIQ files. 
Comment out the IdentityIQ IP section for a private repository. 

VirtualBox software components:

* Windows Server 2022
* PostgreSQl 15
* Tomcat 9
* Java 21

Setting up `Avium Labs IAM Learning Lab` is documented in the guides in the 
docs directory. 

1. [aviumlabs-virtualbox-install-guide](./docs/aviumlabs-virtualbox-install-guide.md)
2. [aviumlabs-iam-lab-install-guide](./docs/aviumlabs-iam-lab-install-guide.md)


__Verify__ the integrity of the downloaded files.
```PowerShell
# Verify hash against IdentityIQ_8.4_identityiq-8.4-CHECKSUM.txt
Get-FileHash -Path "identityiq-8.4.zip" -Algorithm SHA256

# Verify hash against identityiq-8.4p2-CHECKSUM.txt
Get-FileHash -Path "identityiq-8.4p4.jar" -Algorithm SHA256
```

Copy the `identityiq-8.4.zip` file to your **private** repository to the 
**src\ssb\base\ga** directory.

Copy the `identityiq-8.4p4.jar` file to the **src\ssb\base\patch** 
directory.

