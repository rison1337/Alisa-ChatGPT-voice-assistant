import json
import unittest
from unittest.mock import patch

from alisa_cli import cli, menus, runtime, state
from engines.native.tools.deploy import set_capture_gain


def profile():
    return {'nodes': [{'tasks': [
        {'arg': ['--platformd'], 'envs': ['KEEP=1', f'LD_PRELOAD={runtime.NATIVE}/vqe_tap.so']},
        {'arg': ['--mediad'], 'envs': ['KEEP=2']},
    ]}]}


class CaptureGainSettings(unittest.TestCase):
    def test_explicit_choices_and_model_defaults(self):
        for model in ('micro', 'plum', 'mini2', 'bergamot', 'yandexmidi', 'cucumber'):
            with self.subTest(model=model):
                launch = profile()
                platform, media = launch['nodes'][0]['tasks']
                for selection in ('16', '1', 'off', '2.5', 'auto'):
                    set_capture_gain(launch, model, selection)
                    expected = '16' if model in ('yandexmidi', 'cucumber') else None
                    if selection == 'off':
                        expected = None
                    elif selection != 'auto':
                        expected = selection
                    self.assertEqual(
                        [value for value in platform['envs'] if value.startswith('ALICE_CAPTURE_GAIN=')],
                        ['ALICE_CAPTURE_GAIN=' + expected] if expected else [],
                    )
                self.assertIn('KEEP=1', platform['envs'])
                self.assertEqual(media['envs'], ['KEEP=2'])

    def test_native_menu_and_cli_save_the_selected_gain(self):
        config = {**state.defaults('native'), 'host': '192.0.2.44', 'installed': True}
        self.assertIn(('settings', 'capture-gain'), [value for _, value in menus.entries('native', 'settings', config)])
        self.assertNotIn(('settings', 'capture-gain'), [value for _, value in menus.entries('bridge', 'settings', config)])
        with patch.object(cli, 'load', return_value=config), patch.object(runtime, 'save_capture_gain') as save:
            self.assertEqual(cli._main(['native', 'settings', 'capture-gain', '--capture-gain', '16']), 0)
        save.assert_called_once_with({**config, 'capture_gain': '16'})

    def test_manual_off_and_legacy_display(self):
        config = {**state.defaults('native'), 'host': '192.0.2.44', 'installed': True, 'model': 'yandexmidi'}
        self.assertIn(('Усиление микрофона: 16×', ('settings', 'capture-gain')), menus.entries('native', 'settings', config))
        config['capture_gain'] = '1'
        self.assertIn(('Усиление микрофона: Выкл.', ('settings', 'capture-gain')), menus.entries('native', 'settings', config))
        for value in ('off', '2.5', '0.015625', '64'):
            state.validate({**config, 'capture_gain': value})
        for value in ('0', '64.1', 'nan', 'inf', '1e2', '16oops', 2.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                state.validate({**config, 'capture_gain': value})
        with patch.object(cli, 'load', return_value=config), patch.object(runtime, 'save_capture_gain') as save:
            self.assertEqual(cli._main(['native', 'settings', 'capture-gain', '--capture-gain', '2.5']), 0)
        save.assert_called_once_with({**config, 'capture_gain': '2.5'})

    def test_manual_menu_prompts_for_value(self):
        config = {**state.defaults('native'), 'host': '192.0.2.44', 'installed': True}
        with patch.object(cli, 'load', return_value=config), patch.object(cli.ui, 'select', return_value='manual') as select, \
             patch.object(cli.ui, 'text', return_value='3.25') as entry, patch.object(runtime, 'save_capture_gain') as save:
            self.assertEqual(cli._main(['native', 'settings', 'capture-gain']), 0)
        self.assertEqual([name for name, _ in select.call_args.args[1]], ['Выкл.', '16×', 'Вручную'])
        self.assertTrue(entry.call_args.kwargs['validate']('3.25'))
        self.assertIsNot(entry.call_args.kwargs['validate']('65'), True)
        save.assert_called_once_with({**config, 'capture_gain': '3.25'})

    def test_failed_local_save_restores_exact_station_profile(self):
        config = {**state.defaults('native'), 'installed': True, 'capture_gain': '16'}
        original = json.dumps(profile(), indent=2).encode()
        with patch.object(runtime, 'Station') as station, patch.object(runtime, 'save', side_effect=OSError):
            station.return_value.run.return_value.stdout = original
            with self.assertRaises(OSError):
                runtime.save_capture_gain(config)
        write, rollback = station.return_value.put.call_args_list
        self.assertEqual(write.args[0], runtime.NATIVE + '/launch.bridge.json')
        self.assertIn(b'ALICE_CAPTURE_GAIN=16', write.args[1])
        self.assertEqual(rollback.args, (write.args[0], original))
