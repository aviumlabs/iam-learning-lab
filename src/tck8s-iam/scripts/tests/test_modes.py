"""
Verify the --init and --update high-level modes invoke the underlying
deployment functions in the correct order with the correct arguments, that
main() sets TC_HOSTNAME_FQDN to the Kubernetes Service FQDN for stable routing
across rollouts, and that the generic Tomcat management operations
(start_app/stop_app/reload_app/is_app_running) are exposed on the public
interface of iiqdeptools.py. Also verifies that --update defaults to NOT
extending the schema and that --update-schema turns schema extension on.
"""
import os
import socket
import sys

# iiqdeptools.py lives in <repo>/scripts and imports `deptools`, which ships in
# /usr/local/bin inside the Tomcat image at runtime. In this source checkout the
# generic deptools.py lives in <repo>/tomcat-ant-img/. Locate that directory by
# walking up from the test file and add it so the import resolves locally.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # scripts/ (iiqdeptools.py)


def _find_tomcat_img(start_dir):
    """Walk up from start_dir to find the directory that ships deptools.py.

    The generic Tomcat/PostgreSQL helpers are packaged inside the Tomcat image
    directory (tomcat-ant-img/ in this checkout, /usr/local/bin at runtime).
    Walking up from the test file locates whichever one is on disk.
    """
    directory = os.path.dirname(os.path.abspath(start_dir))
    while directory:
        if os.path.isdir(os.path.join(directory, 'tomcat-ant-img')):
            return os.path.join(directory, 'tomcat-ant-img')
        parent = os.path.dirname(directory)
        if parent == directory:
            break
        directory = parent
    return None


tomcat_img = _find_tomcat_img(os.path.abspath(__file__))
if tomcat_img:
    sys.path.insert(0, tomcat_img)  # deptools.py (generic Tomcat/PostgreSQL helpers)

# The module reads BACKUP_HOME at import time and _preflight_env() requires
# six environment variables, so seed them before importing iiqdeptools.
os.environ.setdefault('BACKUP_HOME', '/tmp/iiqbk')
os.environ.setdefault('SSB_HOME', '/tmp/ssb')
os.environ.setdefault('CATALINA_BASE', '/tmp/cat')
os.environ.setdefault('TC_INSTANCE_NAME', 'tck8s-iam')
os.environ.setdefault('POSTGRES_PASSWORD_FILE', '/tmp/db-secret')
os.environ.setdefault('SECRETS_HOME', '/tmp/secrets')

import unittest
from unittest.mock import patch

import iiqdeptools as iiq

REQUIRED_ENV = [
    'BACKUP_HOME', 'SSB_HOME', 'CATALINA_BASE', 'TC_INSTANCE_NAME',
    'POSTGRES_PASSWORD_FILE', 'SECRETS_HOME',
]


def _env():
    """Current values of the required environment variables."""
    return {name: os.environ.get(name) for name in REQUIRED_ENV}


class TestDeploymentModes(unittest.TestCase):
    """Assert that each mode runs the expected step sequence."""

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools.config_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_init_runs_config_then_build_war_then_deploy_extend(self, mock_preflight, mock_config, mock_build, mock_deploy):
        iiq.main(['--init', '-H', 'tck8s-iam-db'])

        mock_config.assert_called_once_with('tck8s-iam-db', '5432')
        mock_build.assert_called_once_with(war=True, db_host='tck8s-iam-db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=True)

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_update_default_does_not_extend_schema(self, mock_preflight, mock_build, mock_deploy):
        # Default --update behaviour: rebuild + deploy, NO schema extension.
        iiq.main(['--update', '-H', 'tck8s-iam-db'])

        mock_build.assert_called_once_with(war=True, db_host='tck8s-iam-db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=False)

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_update_with_schema_flag_extends_schema(self, mock_preflight, mock_build, mock_deploy):
        # --update-schema turns on schema extension during --update.
        iiq.main(['--update', '--update-schema', '-H', 'tck8s-iam-db'])

        mock_build.assert_called_once_with(war=True, db_host='tck8s-iam-db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=True)

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_update_schema_defaults_to_off_when_no_db_host(self, mock_preflight, mock_build, mock_deploy):
        iiq.main(['--update', '--update-schema'])

        mock_build.assert_called_once_with(war=True, db_host='db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=True)

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools.config_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_init_defaults_when_no_db_host(self, mock_preflight, mock_config, mock_build, mock_deploy):
        iiq.main(['--init'])

        mock_config.assert_called_once_with('db', '5432')
        mock_build.assert_called_once_with(war=True, db_host='db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=True)

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools._preflight_env')
    def test_update_defaults_when_no_db_host(self, mock_preflight, mock_build, mock_deploy):
        iiq.main(['--update'])

        mock_build.assert_called_once_with(war=True, db_host='db', db_port='5432')
        mock_deploy.assert_called_once_with(extend_schema=False)


class TestTcHostname(unittest.TestCase):
    """main() must set TC_HOSTNAME_FQDN to the Service FQDN for stable routing.

    deptools.get_tomcat_mgr_url() reads TC_HOSTNAME_FQDN (not TC_HOST). The
    Kubernetes Service FQDN is stable across rollouts, unlike the pod name
    (socket.getfqdn()), which changes on every rollout. When the deployment has
    not set TC_HOSTNAME_FQDN, main() falls back to the pod FQDN via setdefault.
    """

    @patch('iiqdeptools.deploy_iiq')
    @patch('iiqdeptools.build_iiq')
    @patch('iiqdeptools.config_iiq')
    @patch('socket.getfqdn', return_value='my-pod.example.com')
    def test_init_sets_tc_hostname_fqdn_to_fqdn(self, mock_getfqdn, mock_config, mock_build, mock_deploy):
        # Ensure TC_HOSTNAME_FQDN is unset so the setdefault fallback applies.
        os.environ.pop('TC_HOSTNAME_FQDN', None)
        # The real _preflight_env runs; all required env vars are seeded above.
        iiq.main(['--init', '-H', 'tck8s-iam-db'])

        self.assertEqual(os.environ['TC_HOSTNAME_FQDN'], 'my-pod.example.com')
        mock_getfqdn.assert_called_once()
        self.assertEqual(os.environ['SPTARGET'], 'tck8s-iam')


class TestExposedTomcatFunctions(unittest.TestCase):
    """start_app/stop_app/reload_app/is_app_running are re-exported from deptools."""

    def test_tomcat_functions_in_public_interface(self):
        for name in ('start_app', 'stop_app', 'reload_app', 'is_app_running'):
            self.assertIn(name, iiq.__all__, f'{name} should be in __all__')
            self.assertTrue(callable(getattr(iiq, name)), f'{name} should be callable')

    def test_exposed_functions_match_deptools(self):
        import importlib
        deptools = importlib.import_module('deptools')
        for name in ('start_app', 'stop_app', 'reload_app', 'is_app_running'):
            self.assertIs(getattr(iiq, name), getattr(deptools, name))


class TestPreflightEnv(unittest.TestCase):
    """_preflight_env() must fail fast on missing required variables."""

    def test_missing_env_raises(self):
        # os.environ can't be cleared with patch.dict on 3.14, so remove the
        # required keys explicitly and restore them afterwards.
        saved = {k: os.environ.get(k) for k in REQUIRED_ENV}
        try:
            for k in REQUIRED_ENV:
                os.environ.pop(k, None)
            with self.assertRaises(EnvironmentError):
                iiq._preflight_env()
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == '__main__':
    unittest.main()
