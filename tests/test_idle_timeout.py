"""Post-install idle timeout, compatibility, persistence and reversible edits."""
import copy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from alisa_cli import cli,idle_timeout,menus,runtime,state,ui

def config(mode='native'):
    value=state.defaults(mode);value.update(host='192.0.2.44',installed=True,model='bergamot');return value

class IdleTimeout(unittest.TestCase):
    def test_default_legacy_config_and_profile_isolation(self):
        value=config();value.pop('idle_timeout_seconds')
        with tempfile.TemporaryDirectory() as folder:
            for profile,seconds in [('one',120),('two',37)]:
                with patch.object(state,'HOME',Path(folder)/profile):
                    state.save(value);self.assertEqual(state.load('native')['idle_timeout_seconds'],0)
                    state.save({**value,'idle_timeout_seconds':seconds})
            for profile,seconds in [('one',120),('two',37)]:
                with patch.object(state,'HOME',Path(folder)/profile):
                    self.assertEqual(state.load('native')['idle_timeout_seconds'],seconds)
        self.assertEqual(state.defaults('native')['idle_timeout_seconds'],0)

    def test_validation(self):
        for seconds in (0,10,37,120,3600):state.validate({**config(),'idle_timeout_seconds':seconds})
        for seconds in (True,False,120.0,'120',None,-1,1,9,3601):
            with self.subTest(seconds=seconds),self.assertRaises(ValueError):
                state.validate({**config(),'idle_timeout_seconds':seconds})
        for text in ('10','37','120','3600'):self.assertIs(idle_timeout.validate_seconds(text),True)
        for text in ('0','9','3601','120.0','-1','true','１２０','1'*5000):
            self.assertIsNot(idle_timeout.validate_seconds(text),True)

    def test_native_menu_shows_effective_setting(self):
        value=config()
        self.assertIn(('Автозавершение: выключено',('settings','idle-timeout')),menus.entries('native','settings',value))
        value['idle_timeout_seconds']=37
        self.assertIn(('Автозавершение: 37 с',('settings','idle-timeout')),menus.entries('native','settings',value))
        self.assertFalse(any(target==('settings','idle-timeout') for _,target in menus.entries('bridge','settings',value)))

    def test_enable_suggests_120_or_current_custom_value(self):
        for current,default in ((0,'120'),(37,'37')):
            with patch.object(ui,'select',return_value=True),patch.object(ui,'text',return_value='45') as text:
                self.assertEqual(idle_timeout.choose({**config(),'idle_timeout_seconds':current}),45)
            self.assertEqual(text.call_args.args[1],default)

    def test_disable_and_cancel_do_not_prompt_or_mutate(self):
        value=config();value['idle_timeout_seconds']=37;before=copy.deepcopy(value)
        with patch.object(ui,'select',return_value=False),patch.object(ui,'text') as text:
            self.assertEqual(idle_timeout.choose(value),0)
        text.assert_not_called()
        with patch.object(ui,'select',return_value=True),patch.object(ui,'text',side_effect=ui.Back):
            with self.assertRaises(ui.Back):idle_timeout.choose(value)
        self.assertEqual(value,before)

    def test_cli_changes_only_timeout_and_saves(self):
        value=config()
        with patch.object(cli,'load',return_value=value),patch.object(idle_timeout,'choose',return_value=37),\
             patch.object(runtime,'update_preferences') as update,patch.object(cli,'save') as save,patch.object(ui,'note'):
            self.assertEqual(cli.main(['native','settings','idle-timeout']),0)
        self.assertEqual(value['idle_timeout_seconds'],37);save.assert_called_once_with(value)
        self.assertEqual(update.call_args.args[1]['idle_timeout_seconds'],0)

    def test_unchanged_value_does_not_save_or_contact_station(self):
        value=config();value['idle_timeout_seconds']=120
        with patch.object(cli,'save') as save,patch.object(runtime,'update_preferences') as update,patch.object(ui,'note'):
            cli.save_preferences(value,copy.deepcopy(value))
        save.assert_not_called();update.assert_not_called()

    def test_apply_is_one_atomic_file_without_restarting_audio(self):
        value=config();old=copy.deepcopy(value);value['idle_timeout_seconds']=120
        with patch.object(runtime,'Station') as station,patch.object(runtime,'start') as start,\
             patch.object(runtime,'stop') as stop,patch.object(runtime,'native_action') as action:
            station.return_value.text.return_value='{"idle_timeout_revision":1}'
            runtime.update_preferences(value,old)
        station.return_value.put.assert_called_once_with(runtime.NATIVE+'/idle-timeout',b'120\n')
        start.assert_not_called();stop.assert_not_called();action.assert_not_called()

    def test_failed_apply_restores_file_and_config_and_does_not_save(self):
        value=config();old=copy.deepcopy(value)
        with patch.object(cli,'load',return_value=value),patch.object(idle_timeout,'choose',return_value=120),\
             patch.object(runtime,'Station') as station,patch.object(cli,'save') as save,patch.object(ui,'note'):
            station.return_value.text.return_value='{"idle_timeout_revision":1}'
            station.return_value.put.side_effect=[RuntimeError('write_failed'),None]
            self.assertEqual(cli.main(['native','settings','idle-timeout']),1)
        self.assertEqual(value,old);save.assert_not_called()
        self.assertEqual(station.return_value.put.call_args.args,(runtime.NATIVE+'/idle-timeout',b'0\n'))

    def test_old_or_invalid_client_requires_update_without_writing(self):
        value=config();old=copy.deepcopy(value);value['idle_timeout_seconds']=120
        for info in ('{}','not-json','[]','{"idle_timeout_revision":0}'):
            with self.subTest(info=info),patch.object(runtime,'Station') as station:
                station.return_value.text.return_value=info
                with self.assertRaisesRegex(RuntimeError,'обновите нативный клиент'):runtime.update_preferences(value,old)
                station.return_value.put.assert_not_called()

    def test_local_save_failure_also_restores_remote_setting(self):
        value=config();old=copy.deepcopy(value)
        with patch.object(cli,'load',return_value=value),patch.object(idle_timeout,'choose',return_value=120),\
             patch.object(runtime,'update_preferences') as update,patch.object(cli,'save',side_effect=OSError('save_failed')),patch.object(ui,'note'):
            self.assertEqual(cli.main(['native','settings','idle-timeout']),1)
        self.assertEqual(value,old);self.assertEqual(update.call_count,2)
        self.assertEqual(update.call_args.args[0]['idle_timeout_seconds'],0)

    def test_cancelled_cli_dialog_never_applies_or_saves(self):
        value=config();old=copy.deepcopy(value)
        with patch.object(cli,'load',return_value=value),patch.object(idle_timeout,'choose',side_effect=ui.Back),\
             patch.object(runtime,'update_preferences') as update,patch.object(cli,'save') as save:
            self.assertEqual(cli.main(['native','settings','idle-timeout']),0)
        self.assertEqual(value,old);update.assert_not_called();save.assert_not_called()

    def test_apply_settings_persists_disabled_and_enabled_values(self):
        for seconds in (0,37):
            with patch.object(runtime,'Station') as station:
                station.return_value.text.return_value='{"idle_timeout_revision":1}'
                runtime.apply_settings({**config(),'idle_timeout_seconds':seconds})
            self.assertIn(((runtime.NATIVE+'/idle-timeout',(str(seconds)+'\n').encode()),{}),
                          [(c.args,c.kwargs) for c in station.return_value.put.call_args_list])

    def test_installer_never_opens_timeout_dialog(self):
        value=config()
        with patch.object(cli,'yes',return_value=False),patch.object(ui,'select',return_value='keep'),\
             patch.object(cli,'settings'),patch.object(ui,'note'),patch.object(idle_timeout,'choose') as choose:
            cli.installation_options(value,{'country':'DE'})
        choose.assert_not_called();self.assertEqual(value['idle_timeout_seconds'],0)

    def test_bridge_rejects_timeout_operation(self):
        with patch.object(cli,'MODES',('native','bridge')),patch.object(cli,'load',return_value=config('bridge')),patch.object(idle_timeout,'choose') as choose,patch.object(ui,'note'):
            self.assertEqual(cli.main(['bridge','settings','idle-timeout']),1)
        choose.assert_not_called()
