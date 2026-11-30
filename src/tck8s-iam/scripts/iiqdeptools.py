#!/usr/bin/env python
# iiqdeptools.py
# Copyright 2024, 2025, 2026 Michael Konrad 
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#       http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import getopt
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import time

from pathlib import Path
# IdentityIQ deployment operations are implemented here. The generic
# Tomcat/PostgreSQL deployment primitives live in deptools.py (shipped inside
# the Tomcat image) and are imported below. Anything IdentityIQ-specific
# (WAR build orchestration, property-file patching, the iiq console wrapper,
# schema extension) stays in this file.
from deptools import (
    # IdentityIQ deployment + PostgreSQL helpers (moved from this file)
    deploy_war,
    backup_db,
    install_db_schema,
    normalize_line_endings,
    run_command,
    safe_copy,
    # Generic Tomcat management operations, exposed on iiq's public interface
    start_app,
    stop_app,
    reload_app,
    is_app_running,
    # Shared error type
    CommandFailedError,
)

# Public interface: the generic Tomcat management operations above are
# re-exported so callers of iiqdeptools.py can start/stop/reload an app or
# check whether it is running without depending on deptools.py directly.
__all__ = [
    'run_init', 'run_update', 'config_iiq', 'build_iiq', 'deploy_iiq',
    'install_iiq_extended_schema', 'initialize_iiq', 'initialize_sphome',
    'copy_update_iiq_properties', 'update_iiq_properties',
    'update_log4j2_properties', 'get_build_script', 'get_iiq_script',
    'normalize_line_endings', 'safe_copy', 'main',
    # Generic Tomcat operations exposed for convenience
    'start_app', 'stop_app', 'reload_app', 'is_app_running',
]


bk_path = os.environ['BACKUP_HOME']
log_file = f'{bk_path}/deptools.log'
logging.basicConfig(format='%(asctime)s %(message)s', filename=log_file, encoding='utf-8', level=logging.INFO)
logger = logging.getLogger(__name__)
STAGING_DIR = os.path.join(bk_path, 'iiqbuild')


def _preflight_env():
    """Validate that the environment variables iiqdeptools.py requires are set.

    Raises a clear error (surfaced as FATAL ERROR by main()) if any required
    variable is missing so failures are not silent.
    """
    required = [
        'BACKUP_HOME',          # staging/backup directory
        'SSB_HOME',             # SailPoint Security Blueprint source
        'CATALINA_BASE',        # Tomcat base directory
        'TC_INSTANCE_NAME',      # Tomcat instance name (unique instance name)
        'POSTGRES_PASSWORD_FILE',  # PostgreSQL credentials (may be *.pgpass)
        'SECRETS_HOME',         # Tomcat RPA credential files
    ]
    missing = [name for name in required if name not in os.environ]
    if missing:
        raise EnvironmentError(
            "Missing required environment variable(s): " + ", ".join(missing))


def main(argv):
    _preflight_env()
    inst_name = os.environ.get('TC_INSTANCE_NAME', '')
    os.environ['SPTARGET'] = inst_name
    # Resolve the Service FQDN so the Tomcat Manager URL targets a stable
    # virtual host across rollouts. deptools.get_tomcat_mgr_url() reads
    # TC_HOSTNAME_FQDN (not TC_HOST); the Kubernetes Service FQDN is stable,
    # unlike the pod name (socket.getfqdn()), which changes on every rollout.
    # The deployment sets TC_HOSTNAME_FQDN to the Service FQDN; fall back to the
    # pod FQDN only when it is not provided.
    os.environ.setdefault('TC_HOSTNAME_FQDN', socket.getfqdn())
    
    # main program
    help_text = """iiqdeptools.py [-h|--help] [--init] [--update] [--update-schema] [-H|--db-host HOST] [-P|--db-port PORT]

High-level deployment modes:
  --init          Initialize the IdentityIQ environment.
                  Configures IdentityIQ, builds the IdentityIQ WAR, then deploys
                  IdentityIQ and extends the database schema.
                  Equivalent to running: -c, -b y, -d y
  --update        Redeploy a new IdentityIQ release.
                  Builds the IdentityIQ WAR and deploys it.
                  Does NOT extend the database schema by default; add
                  --update-schema to also run the extended schema install.
                  Equivalent to running: -b y, -d n

Options:
  -h, --help              Show this help message and exit
  --init                  Initialize the IdentityIQ environment (configure, build WAR, deploy + extend schema)
  --update                Redeploy a new IdentityIQ release (build WAR, deploy)
  --update-schema         Extend the database schema during --update (default: off)
  -H, --db-host HOST      Database hostname (default: 'db')
  -P, --db-port PORT      Database port (default: '5432')

Low-level options (not required when using a mode; ignored when a mode is given):
  -c, --config-iiq        Configure the IdentityIQ environment
  -r, --backup-db SCHEMA  Backup the specified database
  -b, --build-iiq [y|n]   Build IdentityIQ; 'y' builds the WAR, 'n' only extracts the DB schema
  -d, --deploy-iiq [y|n]  Notes:
  --update rebuilds and deploys the WAR but does NOT extend the database schema
  (schema extension is a one-time step performed by --init).

Environment:
  A preflight check verifies BACKUP_HOME, SSB_HOME, CATALINA_BASE, TC_INSTANCE_NAME,
  POSTGRES_PASSWORD_FILE, and SECRETS_HOME are set before any work begins.
  TC_HOSTNAME_FQDN is set to the Kubernetes Service FQDN (stable across rollouts)
  so the Tomcat Manager URL targets a stable virtual host, not the pod name.

Tomcat management (delegated to deptools.py; exposed on iiq's public interface):
  start_app(APP)      Start a deployed web application (e.g. start_app('identityiq'))
  stop_app(APP)       Stop a deployed web application
  reload_app(APP)     Reload a deployed web application
  is_app_running(APP) Return True if the application is currently running
"""

    db_host = 'db'
    db_port = '5432'
    mode = None  # 'init' or 'update'
    update_schema = False  # extend schema during --update (default: off)
    
    command = None
    command_arg = None

    try:
        opts, args = getopt.getopt(argv, "hcr:b:d:H:P:", ["help", "config-iiq", "backup-db=", "build-iiq=", "deploy-iiq=", "db-host=", "db-port=", "init", "update", "update-schema"])

        for opt, arg in opts:
            if opt in ('-h', '--help'):
                print(help_text)
                sys.exit()
            elif opt in ('--init',):
                mode = 'init'
            elif opt in ('--update',):
                mode = 'update'
            elif opt in ('--update-schema',):
                update_schema = True
            elif opt in ('-c', '--config-iiq'):
                command = 'config'
            elif opt in ('-r', '--backup-db'):
                command = 'backup'
                command_arg = arg
            elif opt in ('-b', '--build-iiq'):
                command = 'build'
                command_arg = arg
            elif opt in ('-d', '--deploy-iiq'):
                command = 'deploy'
                command_arg = arg
            elif opt in ('-H', '--db-host'):
                db_host = arg
            elif opt in ('-P', '--db-port'):
                db_port = arg
            else:
                print(help_text)
                sys.exit()

        if mode == 'init':
            run_init(db_host, db_port)
        elif mode == 'update':
            run_update(db_host, db_port, extend_schema=update_schema)
        elif command == 'config':
            config_iiq(db_host, db_port)
        elif command == 'backup':
            backup_db(command_arg)
        elif command == 'build':
            if not command_arg:
                build_iiq(db_host=db_host, db_port=db_port)
            elif command_arg.lower() == 'y':
                build_iiq(war=True, db_host=db_host, db_port=db_port)
            elif command_arg.lower() == 'n':
                build_iiq(war=False, db_host=db_host, db_port=db_port)
            else:
                print(help_text)
                sys.exit()
        elif command == 'deploy':
            if not command_arg:
                deploy_iiq()
            elif command_arg.lower() == 'y':
                deploy_iiq(extend_schema=True)
            elif command_arg.lower() == 'n':
                deploy_iiq(extend_schema=False)
            else:
                print(help_text)
                sys.exit()
        elif command is None:
            print(help_text)
            sys.exit()

    except getopt.GetoptError:
        print(help_text)
        sys.exit(2)
    except CommandFailedError as e:
        print(f"\nFATAL ERROR: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\nUNEXPECTED ERROR: {e}")
        sys.exit(1)


def config_iiq(db_host: str = 'db', db_port: str = '5432'):
    """
    This build specifically supports PostgreSQL.
    Initialize the IdentityIQ environment by extracting the build,
    copying and updating properties files, and installing the databases.
    """

    logger.info("Initializing IdentityIQ environment...")
    print("Initializing IdentityIQ environment...")
    # Always run build_iiq to ensure STAGING_DIR is correctly populated.
    # build_iiq(war=False) will handle the Ant execution and will run
    # a 'clean' if extract/ is already present.
    build_iiq(war=False, db_host=db_host, db_port=db_port)

    ssb_home = os.environ['SSB_HOME']
    extract_path = os.path.join(STAGING_DIR, 'build', 'extract', 'WEB-INF', 'database')
    
    # Now that build_iiq has run, extract_path is guaranteed to exist if the build succeeded.
    iiq_tables_path = os.path.join(extract_path,'create_identityiq_tables-8.4.postgresql')
    up_file = list(Path(extract_path).glob('upgrade_identityiq_tables-8.4*.postgresql'))
    
    if not up_file:
        raise FileNotFoundError(f"Could not find upgrade script in {extract_path}")

    iiq_tables_update_path = str(up_file[0])
    
    logger.info("Installing IdentityIQ databases...")
    print("Installing IdentityIQ databases...")
    install_db_schema(iiq_tables_path)
    install_db_schema(iiq_tables_update_path)
    logger.info("IdentityIQ environment initialization complete.")
    print("IdentityIQ environment initialization complete.")


def build_iiq(war: bool = True, db_host: str = 'db', db_port: str = '5432'):
    """
    Build IdentityIQ by running the build.sh script. If war is True, build the 
    war file, otherwise extract the database schema.
    """
    ssb_home = os.environ['SSB_HOME']
    cat_base = os.environ['CATALINA_BASE']
    inst_name = os.environ['TC_INSTANCE_NAME']
    os.environ['SPTARGET'] = inst_name
    #build = get_build_script()
    initialize_sphome()
    os.makedirs(STAGING_DIR, exist_ok=True)

    # Prepare properties for Ant in STAGING_DIR
    copy_update_iiq_properties(db_host, db_port)

    # Copy essential build files first so Ant can perform extraction
    safe_copy(os.path.join(ssb_home, "build.xml"), os.path.join(STAGING_DIR, "build.xml"), is_dir=False)
    safe_copy(os.path.join(ssb_home, "servers.properties"), os.path.join(STAGING_DIR, "servers.properties"), is_dir=False)
    safe_copy(os.path.join(ssb_home, "build.properties"), os.path.join(STAGING_DIR, "build.properties"), is_dir=False)
    safe_copy(os.path.join(ssb_home, ".pgpass"), os.path.join(STAGING_DIR, ".pgpass"), is_dir=False)
    os.chmod(os.path.join(STAGING_DIR, ".pgpass"), 0o600)

    build_dir = os.path.join(STAGING_DIR, 'build')
    os.makedirs(build_dir, exist_ok=True)

    # Point Ant to the build.xml in STAGING_DIR
    build_xml = os.path.join(STAGING_DIR, 'build.xml')
    
    # With Debug
    #ant_cmd_args = ['ant', '-d', '-f', build_xml]
    ant_cmd_args = ['ant', '-f', build_xml]
    #+ ant_overrides

    # Copy the supporting IdentityIQ build files and directories
    safe_copy(os.path.join(ssb_home, "base"), os.path.join(STAGING_DIR, "base"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "config"), os.path.join(STAGING_DIR, "config"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "connectorsrc"), os.path.join(STAGING_DIR, "connectorsrc"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "db"), os.path.join(STAGING_DIR, "db"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "dependency-check-ant"), os.path.join(STAGING_DIR, "dependency-check-ant"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "lib"), os.path.join(STAGING_DIR, "lib"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "pluginsrc"), os.path.join(STAGING_DIR, "pluginsrc"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "scripts"), os.path.join(STAGING_DIR, "scripts"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "servicestools"), os.path.join(STAGING_DIR, "servicestools"), is_dir=True)
    
    # Normalize Java files in servicestools
    servicestools_dir = os.path.join(STAGING_DIR, "servicestools")
    logger.info(f"Normalizing Java files in {servicestools_dir}...")
    print(f"Normalizing Java files in {servicestools_dir}...")
    for java_file in Path(servicestools_dir).rglob("*.java"):
        normalize_line_endings(str(java_file))
    safe_copy(os.path.join(ssb_home, "src"), os.path.join(STAGING_DIR, "src"), is_dir=True)
    safe_copy(os.path.join(ssb_home, "web"), os.path.join(STAGING_DIR, "web"), is_dir=True)

    # Run build clean if previous build is existing 
    if os.path.exists(os.path.join(STAGING_DIR, 'build', 'extract')):
        run_command(ant_cmd_args + ["clean"], "build clean", cwd=STAGING_DIR, fail_marker="BUILD FAILED")

    if war:
        # Run final WAR build
        run_command(ant_cmd_args + ["war"], "building war", cwd=STAGING_DIR, fail_marker="BUILD FAILED")
        logger.info("IdentityIQ build completed.")
        print("IdentityIQ build completed.")

    else:
        # Run build to extract the database schema
        run_command(ant_cmd_args, "building IdentityIQ", cwd=STAGING_DIR, fail_marker="BUILD FAILED")
        logger.info("IdentityIQ build completed.")
        print("IdentityIQ build completed.")


def deploy_iiq(extend_schema: bool = False):
    logger.info("Preparing deployment...")
    print("Preparing deployment...")

    # Deploy the war
    iiq_war_path = os.path.join(STAGING_DIR, 'build', 'deploy', 'identityiq.war')

    if not os.path.exists(iiq_war_path):
        raise FileNotFoundError("WAR file not found, unable to deploy IdentityIQ.")

    logger.info("Deploying IdentityIQ...")
    print("Deploying IdentityIQ...")
    try:
        deploy_war(iiq_war_path)
    except SystemExit as e:
        # deploy_war exits with code 1 on a Tomcat Manager error; surface it as
        # a FATAL ERROR rather than a silent non-zero exit.
        raise CommandFailedError(
            f"Failed to deploy IdentityIQ (deploy_war exited with code {e.code}).")

    # Import the IIQ initialization files
    initialize_iiq("sp.init-custom.xml")

    if extend_schema:
        install_iiq_extended_schema()


def run_init(db_host: str = 'db', db_port: str = '5432'):
    """
    Initialize the IdentityIQ environment.

    Runs the full initialization sequence:
      1. Configure IdentityIQ (extract the build, update properties, install the
         base database schema).
      2. Build the IdentityIQ WAR.
      3. Deploy IdentityIQ and extend the database schema.

    Equivalent to the command sequence: -c, -b y, -d y.
    """
    logger.info("Initializing IdentityIQ environment (--init)...")
    print("Initializing IdentityIQ environment (--init)...")
    print("Step 1/3: Configuring IdentityIQ environment...")
    config_iiq(db_host, db_port)
    print("Step 2/3: Building IdentityIQ WAR...")
    build_iiq(war=True, db_host=db_host, db_port=db_port)
    print("Step 3/3: Deploying IdentityIQ and extending schema...")
    deploy_iiq(extend_schema=True)
    print("Initialization complete.")


def run_update(db_host: str = 'db', db_port: str = '5432', extend_schema: bool = False):
    """
    Redeploy a new IdentityIQ release.

    Rebuilds the IdentityIQ WAR and deploys it. The database schema is NOT
    extended by default (schema extension is a one-time step performed during
    --init). Pass extend_schema=True to also run the extended schema install;
    this is the only way to extend the schema via --update.

    Equivalent to the command sequence: -b y, -d n (or -d y with
    extend_schema=True).
    """
    logger.info("Updating IdentityIQ (--update)...")
    print("Updating IdentityIQ (--update)...")
    print("Step 1/2: Building IdentityIQ WAR...")
    build_iiq(war=True, db_host=db_host, db_port=db_port)
    print("Step 2/2: Deploying IdentityIQ...")
    deploy_iiq(extend_schema=extend_schema)
    print("Update complete.")


def install_iiq_extended_schema():
    """
    Install the IdentityIQ extended schema by running the iiq extendedSchema 
    command, then initialize the database tables with the 
    add_identityiq_extensions.postgresql script.
    """
    logger.info("Extending database schema...")
    print("Extending database schema...")
    iiq_base = os.environ['CATALINA_BASE']
    iiq_wi_path = os.path.join(iiq_base, 'webapps', 'identityiq', 'WEB-INF')

    iiq = get_iiq_script()
    if os.path.exists(iiq_wi_path):
        run_command([iiq, 'extendedSchema'], "extended schema initialization", fail_marker="BUILD FAILED")

        # add_identityiq_extensions.postgresql
        # location: $CATALINA_BASE\webapps\identityiq\WEB-INF\database\add_identityiq_extensions.postgresql
        extend_iiq_db_path = os.path.join(iiq_wi_path, 'database', 'add_identityiq_extensions.postgresql')
        install_db_schema(extend_iiq_db_path, database='identityiq')


def copy_update_iiq_properties(db_host: str = 'db', db_port: str = '5432'):
    logger.info("Copying IdentityIQ property files...")
    print("Copying IdentityIQ property files...")

    ssb_home = os.environ['SSB_HOME']
    inst_name = os.environ['TC_INSTANCE_NAME']
    
    src_iiq = os.path.join(ssb_home, 'sandbox.iiq.properties')
    src_log4j2 = os.path.join(ssb_home, 'sandbox.log4j2.properties')
    src_target = os.path.join(ssb_home, 'sandbox.target.properties')

    dest_iiq_stg = os.path.join(STAGING_DIR, inst_name + '.iiq.properties')
    dest_log4j2_stg = os.path.join(STAGING_DIR, inst_name + '.log4j2.properties')
    dest_target_stg = os.path.join(STAGING_DIR, inst_name + '.target.properties')

    # Ensure STAGING_DIR exists for these copies
    os.makedirs(STAGING_DIR, exist_ok=True)

    # 1. iiq.properties
    if not os.path.exists(dest_iiq_stg):
        print(f"  Copying {src_iiq} to {dest_iiq_stg}")
        shutil.copyfile(src_iiq, dest_iiq_stg)
    normalize_line_endings(dest_iiq_stg)
    update_iiq_properties(dest_iiq_stg, db_host, db_port)

    # 2. log4j2.properties
    if not os.path.exists(dest_log4j2_stg):
        print(f"  Copying {src_log4j2} to {dest_log4j2_stg}")
        shutil.copyfile(src_log4j2, dest_log4j2_stg)
    normalize_line_endings(dest_log4j2_stg)
    update_log4j2_properties(dest_log4j2_stg)

    # 3. target.properties
    # Always copy target.properties to ensure it exists for the Ant build
    if not os.path.exists(dest_target_stg):
        print(f"  Copying {src_target} to {dest_target_stg}")
        shutil.copyfile(src_target, dest_target_stg)
    else:
        print(f"  Updating {dest_target_stg} (already exists)")
        # Still normalize line endings even if file exists
        with open(src_target, 'r', encoding='utf-8') as f:
            content = f.read()
        with open(dest_target_stg, 'r', encoding='utf-8') as f:
            dest_content = f.read()
        if content != dest_content:
            print(f"  Content differs, normalizing...")
            with open(dest_target_stg, 'w', encoding='utf-8') as f:
                f.write(content)
    normalize_line_endings(dest_target_stg)


def get_build_script() -> str:
    os.environ['SPTARGET'] = os.environ['TC_INSTANCE_NAME']
    ssb_home = os.environ['SSB_HOME']
    build_script = os.path.join(ssb_home, 'build.sh')
    if not os.path.exists(build_script):
        logger.info("Build script not found.")
        raise FileNotFoundError("Build script not found.")
    else:
        if not os.access(build_script, os.X_OK):
            os.chmod(build_script, 0o750)

        return build_script


def get_iiq_script() -> str:
    iiq_base = os.environ['CATALINA_BASE']
    iiq_home = os.path.join(iiq_base, 'webapps', 'identityiq')
    while not os.path.exists(iiq_home):
        logger.info("Waiting for IIQ to be deployed...")
        time.sleep(3)

    iiq_script = os.path.join(iiq_home, 'WEB-INF', 'bin', 'iiq')
    if not os.access(iiq_script, os.X_OK):
        os.chmod(iiq_script, 0o750)

    # Set CLASSPATH 
    iiq_wi_path = os.path.join(iiq_home, 'WEB-INF')
    if 'CLASSPATH' in os.environ:
        os.environ['CLASSPATH'] = f"{os.getenv('CLASSPATH')}:{iiq_wi_path}/classes:{iiq_wi_path}/lib/identityiq.jar"

    if os.path.exists(iiq_script):
        return iiq_script
    else:
        raise FileNotFoundError("IIQ script not found.")


def initialize_iiq(init_file: str = 'init.xml'):
    """
    Run the post-install initialization script to set up IIQ after the WAR 
    file has been deployed and the application is running.
    """
    logger.info("Initialization IdentityIQ...")
    print("Initializing IdentityIQ...")
    
    iiq_base = os.environ['CATALINA_BASE']
    iiq_wi_path = os.path.join(iiq_base, 'webapps', 'identityiq', 'WEB-INF')
    iiq = get_iiq_script()

    # IdentityIQ initialization file to be imported
    init_xml_path = f"{iiq_wi_path}/config/{init_file}"

    # Create the file for automating import
    bk_path = os.environ['BACKUP_HOME']
    import_inits_path = os.path.join(bk_path, 'import-inits.txt')

    if not os.path.exists(import_inits_path):
        with open(import_inits_path, 'w') as f:
            f.write('import ' + init_xml_path + '\n')

        run_command([iiq, 'console', '-f', import_inits_path], "initialization", fail_marker="BUILD FAILED")
    logger.info("Initialization completed.")
    print("Initialization completed.")


def initialize_sphome():
    if not 'SPHOME' in os.environ:
        webapps_base = os.path.join(os.environ['CATALINA_BASE'], 'webapps')
        sphome = os.path.join(webapps_base, 'identityiq')

        # Set SPHOME environment variable to the path of the deployed IdentityIQ 
        # application
        os.environ['SPHOME'] = sphome


def update_iiq_properties(prop_file_path: str, db_host: str, db_port: str):
    logger.info("Updating IdentityIQ properties...")
    iiq_properties_path = prop_file_path

    # Update the IdentityIQ properties database connection settings
    # We look for lines containing 'jdbc:postgresql://' and replace the host/port portion
    # This is more robust than looking for 'devsrv' specifically.
    
    with open(iiq_properties_path, 'r') as f:
        iiq_properties = f.read()

    # Regex targets: jdbc:postgresql://<any_host>:<any_port>/<rest_of_url>
    # Capturing groups: 1 (prefix), 2 (rest of URL)
    pattern = r'(jdbc:postgresql://)[^:/]+:\d+(/.*)'
    replacement = rf'\1{db_host}:{db_port}\2'

    iiq_properties = re.sub(pattern, replacement, iiq_properties)

    with open(iiq_properties_path, 'w') as f:
        f.write(iiq_properties)

    logger.info("IdentityIQ properties updated.")


def update_log4j2_properties(log4j2_prop_path: str):
    logger.info("Updating log4j2 properties...")
    log4j2_properties_path = log4j2_prop_path

    # Update the log4j2 properties to write logs to the instance logs directory
    match_term = r'env:TC_INSTANCE'
    replace_term = r'env:TC_INSTANCE_NAME'

    with open(log4j2_properties_path, 'r') as f:
        log4j2_properties = f.read()

    log4j2_properties = re.sub(match_term, replace_term, log4j2_properties)

    with open(log4j2_properties_path, 'w') as f:
        f.write(log4j2_properties)
    
    logger.info("Log4j2 properties updated.")


if __name__ == '__main__':
    main(sys.argv[1:])
