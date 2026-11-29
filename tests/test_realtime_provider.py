"""The native API mode shares the runtime and keeps browser credentials separate."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from alisa_cli import accounts, realtime, runtime, state


def configuration(provider='openai', **values):
    config = state.defaults('native')
    config.update(host='station', installed=True, native_provider=provider, **values)
    return config


class RealtimeProviderTests(unittest.TestCase):
    def test_api_env_contains_models_and_keeps_existing_vpn_guard(self):
        config = configuration(openai_model='gpt-realtime-2.1')
        config['vpn']['enabled'] = True
        env = runtime.native_environment(config)
        self.assertIn(b'ALISA_VOICE_PROVIDER=openai', env)
        self.assertIn(b'ALISA_OPENAI_MODEL=gpt-realtime-2.1', env)
        self.assertIn(b'ALISA_VPN_REQUIRED=1', env)
        self.assertIn(b'ALISA_PROXY_URL=socks5h://127.0.0.1:18081', env)
        self.assertNotIn(b'KEY', env)
        del config['native_provider']
        self.assertNotIn(b'ALISA_VOICE_PROVIDER', runtime.native_environment(config))

    def test_switch_recovers_idle_legacy_client_if_new_mode_cannot_start(self):
        config = configuration('chatgpt')
        with patch.object(realtime, 'Station'), patch.object(realtime, 'require_client'), \
             patch.object(runtime, 'status', return_value={'phase': 'idle', 'agent_connected': True}), \
             patch.object(runtime, 'stop') as stop, \
             patch.object(runtime, 'start', side_effect=[RuntimeError('new mode failed'), None]) as start, \
             patch.object(realtime, 'save') as save:
            with self.assertRaisesRegex(RuntimeError, 'new mode failed'):
                realtime.configure(config, 'openai')
        self.assertEqual(config['native_provider'], 'chatgpt')
        self.assertEqual([entry.args[0]['native_provider'] for entry in start.call_args_list],
                         ['openai', 'chatgpt'])
        self.assertEqual(stop.call_count, 2)
        save.assert_not_called()

    def test_active_conversation_prevents_provider_switch(self):
        config = configuration()
        with patch.object(realtime, 'Station') as station, \
             patch.object(runtime, 'status', return_value={'phase': 'active', 'agent_connected': True}), \
             patch.object(runtime, 'stop') as stop:
            with self.assertRaisesRegex(RuntimeError, 'закройте голосовой чат'):
                realtime.configure(config, 'chatgpt')
        station.return_value.put.assert_not_called()
        stop.assert_not_called()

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
