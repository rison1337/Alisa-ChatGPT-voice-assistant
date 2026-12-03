"""The native API mode shares the runtime and keeps browser credentials separate."""
import getpass
import json
import shlex
import tempfile
import warnings
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock, patch

from alisa_cli import accounts, cli, devices, realtime, runtime, state


def configuration(provider='openai', **values):
    config = state.defaults('native')
    config.update(host='station', installed=True, native_provider=provider, **values)
    return config


class RealtimeProviderTests(unittest.TestCase):
    def test_cli_switches_all_three_services_and_keeps_their_preferences(self):
        env_path = runtime.NATIVE + '/runtime.env'

        class StationFixture:
            def __init__(self):
                self.provider = 'chatgpt'
                self.running = True
                self.started = []
                self.files = {env_path: b'', realtime.KEY: b'fixture-key',
                              runtime.NATIVE + '/state/web-session.json': b'fixture-session'}

            def text(self, command):
                if command.endswith('/bin/alisa-standalone info'):
                    return json.dumps({'openai_realtime_revision': 1, 'openai_web_search_revision': 2,
                                       'openai_live_revision': 1, 'voice_diagnostics_revision': 3})
                if 'pidof quasar_launcher2' in command:
                    return ''
                raise AssertionError(command)

            def put(self, path, data):
                self.files[path] = data

            def run(self, command, **kwargs):
                if command == 'cat ' + env_path:
                    output = self.files[env_path]
                elif command == runtime.NATIVE + '/run.sh stop':
                    self.running = False
                    output = b''
                elif command == runtime.NATIVE + '/run.sh start':
                    env = dict(line.removeprefix('export ').split('=', 1)
                               for line in self.files[env_path].decode().splitlines())
                    self.provider = env.get('ALISA_VOICE_PROVIDER', 'chatgpt')
                    self.model = shlex.split(env.get('ALISA_OPENAI_MODEL', "''"))[0]
                    self.search = shlex.split(env.get('ALISA_OPENAI_SEARCH_MODEL', "''"))[0]
                    self.started.append((self.provider, self.model, self.search))
                    self.running = True
                    output = b''
                elif command.endswith('/bin/alisa-standalone status; fi'):
                    status = {'phase': 'idle' if self.running else 'stopped', 'agent_connected': self.running}
                    if self.running and self.provider != 'chatgpt':
                        status.update(provider=self.provider, model=self.model, search_model=self.search)
                    output = json.dumps(status).encode()
                elif command == 'rm -f ' + runtime.TOOLS + '/vpn-required':
                    output = b''
                else:
                    raise AssertionError(command)
                return CompletedProcess([], 0, output, b'')

        station = StationFixture()
        sequence = (
            ['openai', '--model', 'gpt-realtime-2.1', '--web-search', 'off'],
            ['openai-live', '--search-model', 'gpt-5.4-mini'],
            ['chatgpt'],
            ['openai'],
        )
        with tempfile.TemporaryDirectory() as directory, patch.object(state, 'HOME', Path(directory)), \
             patch.object(devices, 'enter'), patch.object(realtime, 'Station', return_value=station), \
             patch.object(runtime, 'Station', return_value=station), patch.object(cli, 'show'):
            state.save(configuration('chatgpt'))
            for args in sequence:
                with self.subTest(provider=args[0]):
                    self.assertEqual(cli.main(['native', 'provider', *args]), 0)
                    self.assertEqual(state.load('native')['native_provider'], args[0])
            saved = state.load('native')

        self.assertEqual(station.started, [
            ('openai', 'gpt-realtime-2.1', ''),
            ('openai-live', state.LIVE_MODELS[0], 'gpt-5.4-mini'),
            ('chatgpt', '', ''),
            ('openai', 'gpt-realtime-2.1', ''),
        ])
        self.assertEqual(saved['openai_live_search_model'], 'gpt-5.4-mini')
        self.assertEqual(station.files[realtime.KEY], b'fixture-key')
        self.assertEqual(station.files[runtime.NATIVE + '/state/web-session.json'], b'fixture-session')

    def test_api_env_contains_models_and_keeps_existing_vpn_guard(self):
        config = configuration(openai_model='gpt-realtime-2.1')
        config['vpn']['enabled'] = True
        env = runtime.native_environment(config)
        self.assertIn(b'ALISA_VOICE_PROVIDER=openai', env)
        self.assertIn(b'ALISA_OPENAI_MODEL=gpt-realtime-2.1', env)
        self.assertIn(b'ALISA_OPENAI_SEARCH_MODEL=gpt-6-luna', env)
        self.assertIn(b'ALISA_VPN_REQUIRED=1', env)
        self.assertIn(b'ALISA_PROXY_URL=socks5h://127.0.0.1:18081', env)
        self.assertNotIn(b'KEY', env)
        del config['native_provider']
        self.assertNotIn(b'ALISA_VOICE_PROVIDER', runtime.native_environment(config))

    def test_switch_recovers_idle_legacy_client_if_new_mode_cannot_start(self):
        config = configuration('chatgpt')
        with patch.object(realtime, 'Station') as station, patch.object(realtime, 'require_client'), \
             patch.object(runtime, 'status', return_value={'phase': 'idle', 'agent_connected': True}), \
             patch.object(runtime, 'stop') as stop, \
             patch.object(runtime, 'start', side_effect=RuntimeError('new mode failed')) as start, \
             patch.object(realtime, 'save') as save:
            station.return_value.run.return_value = CompletedProcess([], 0, b'original environment', b'')
            with self.assertRaisesRegex(RuntimeError, 'new mode failed'):
                realtime.configure(config, 'openai')
        self.assertEqual(config['native_provider'], 'chatgpt')
        self.assertEqual(start.call_args.args[0]['native_provider'], 'openai')
        station.return_value.put.assert_called_once_with(runtime.NATIVE+'/runtime.env', b'original environment')
        station.return_value.run.assert_called_with(runtime.NATIVE+'/run.sh start')
        self.assertEqual(stop.call_count, 2)
        save.assert_not_called()

    def test_search_can_be_disabled_and_reenabled_with_saved_model(self):
        config = configuration()
        config['installed'] = False
        with patch.object(realtime, 'save'):
            realtime.configure(config, 'openai', 'gpt-realtime-2.1-2026-01-01',
                               search_model='gpt-5.4-mini', web_search=False)
            self.assertIn(b"ALISA_OPENAI_SEARCH_MODEL=''\n", runtime.native_environment(config))
            realtime.configure(config, 'openai', web_search=True)
        self.assertIn(b'ALISA_OPENAI_SEARCH_MODEL=gpt-5.4-mini\n', runtime.native_environment(config))
        self.assertEqual(config['openai_model'], 'gpt-realtime-2.1-2026-01-01')
        with self.assertRaisesRegex(ValueError, 'только для OpenAI'):
            realtime.configure(config, 'chatgpt', web_search=False)

    def test_existing_legacy_start_cannot_replace_live_api_boot_profile(self):
        with patch.object(runtime, 'Station') as station, \
             patch.object(runtime, 'status', return_value={'phase': 'idle', 'agent_connected': True,
                                                           'provider': 'openai'}), \
             patch.object(runtime, 'apply_settings') as apply:
            station.return_value.text.return_value = ''
            with self.assertRaisesRegex(RuntimeError, 'Параметры запущенного клиента'):
                runtime.start(configuration('chatgpt'))
        apply.assert_not_called()
        station.return_value.run.assert_not_called()

    def test_previous_client_cannot_accept_web_search_settings(self):
        with self.assertRaisesRegex(RuntimeError, 'обновите компоненты'):
            realtime.check_client({'openai_realtime_revision': 1, 'openai_web_search_revision': 1})
        cfg = configuration(openai_web_search=False)
        reported = {'provider': 'openai', 'model': state.OPENAI_MODELS[0]}
        self.assertFalse(runtime.native_profile_matches(cfg, reported))
        reported['search_model'] = ''
        self.assertTrue(runtime.native_profile_matches(cfg, reported))

    def test_live_has_its_own_profile_and_uses_the_same_key(self):
        config = configuration(openai_model='gpt-realtime-2.1', openai_search_model='gpt-5.4-mini')
        config['installed'] = False
        with patch.object(realtime, 'save'):
            realtime.configure(config, 'openai-live', web_search=False, search_model='gpt-6-luna')
            env = runtime.native_environment(config)
            self.assertIn(b'ALISA_VOICE_PROVIDER=openai-live\n', env)
            self.assertIn(b'ALISA_OPENAI_MODEL=gpt-live-1.1\n', env)
            self.assertIn(b"ALISA_OPENAI_SEARCH_MODEL=''\n", env)
            self.assertIn('brise', state.LIVE_VOICES)
            self.assertNotIn('brise', state.OPENAI_VOICES)
            realtime.configure(config, 'openai')
            self.assertEqual(state.voice_model(config), 'gpt-realtime-2.1')
            self.assertEqual(state.search_model(config), 'gpt-5.4-mini')
            realtime.configure(config, 'openai-live', web_search=True)
        self.assertEqual(state.search_model(config), 'gpt-6-luna')
        self.assertTrue(state.uses_openai(config))
        with self.assertRaisesRegex(RuntimeError, 'обновите компоненты'):
            realtime.check_client({'openai_realtime_revision': 1,'openai_web_search_revision': 2}, 'openai-live')
        realtime.check_client({'openai_live_revision': 1}, 'openai-live')

    def test_active_conversation_prevents_provider_switch(self):
        config = configuration()
        with patch.object(realtime, 'Station') as station, \
             patch.object(runtime, 'status', return_value={'phase': 'active', 'agent_connected': True}), \
             patch.object(runtime, 'stop') as stop:
            with self.assertRaisesRegex(RuntimeError, 'закройте голосовой чат'):
                realtime.configure(config, 'chatgpt')
        station.return_value.put.assert_not_called()
        stop.assert_not_called()

    def test_api_key_prompt_refuses_to_echo_input(self):
        def unavailable(*args):
            warnings.warn('cannot disable echo', getpass.GetPassWarning)
            self.fail('must not read from an echoing terminal')

        with patch.object(realtime.ui, 'interactive', return_value=False), \
             patch.object(getpass, 'getpass', side_effect=unavailable), \
             patch.object(realtime, 'Station') as station:
            with self.assertRaisesRegex(ValueError, '--api-key-file'):
                realtime.login(configuration('openai-live'))
        station.assert_not_called()

    def test_key_file_is_sent_only_as_private_station_file(self):
        config = configuration()
        key = b'sk-test-fixture-value-not-a-real-key\n'
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'key'
            file.write_bytes(key)
            with patch.object(realtime, 'Station') as station, patch.object(realtime, 'require_client'), \
                 patch.object(runtime, 'status', return_value={'phase': 'idle'}), \
                 patch.object(accounts, 'require_login_tools') as browser, patch.object(realtime.ui, 'note'):
                accounts.login(config, key_file=file)
        station.return_value.put.assert_called_once_with(realtime.KEY, key, 0o600)
        browser.assert_not_called()

    def test_non_api_login_does_not_read_key_file(self):
        with patch.object(realtime, 'login') as login:
            with self.assertRaisesRegex(ValueError, 'OpenAI API'):
                accounts.login(configuration('chatgpt'), key_file='key')
        login.assert_not_called()

    def test_logout_preserves_web_credentials_and_history(self):
        config = configuration()
        with patch.object(realtime, 'Station', return_value=Mock()) as station, \
             patch.object(runtime, 'status', return_value={'phase': 'idle'}), patch.object(realtime.ui, 'note'):
            accounts.logout(config)
        station.return_value.run.assert_called_once_with('rm -f '+realtime.KEY+' '+realtime.KEY+'.new')
