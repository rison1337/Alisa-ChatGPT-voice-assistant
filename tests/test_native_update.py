"""An identical native bundle must not copy binaries or restart a live call."""
import hashlib,json,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from alisa_cli import install,state,storage

class NativeUpdate(unittest.TestCase):
 def test_identical_bundle_is_skipped_with_existing_runtime_alive(self):
  c=state.defaults('native');c.update(host='192.0.2.44',installed=True)
  files={'/data/opt/alisa-standalone/bin/alisa-standalone':b'same-binary'}
  sizes={p:(len(data),hashlib.sha256(data).hexdigest()) for p,data in files.items()}
  with tempfile.TemporaryDirectory() as folder,patch.object(install,'HOME',Path(folder)),patch.object(install,'require',return_value={}),patch.object(install,'Station') as station,patch.object(install,'native_files',return_value=files),patch.object(storage,'report',return_value={'enough':True}),patch.object(storage,'remote_sizes',return_value=sizes),patch.object(install,'status',return_value={'agent_connected':True,'led_style':c['led']}),patch.object(install,'stop') as stop,patch.object(install,'start') as start,patch.object(install,'apply_settings') as settings,patch.object(install,'save'):
   station.return_value.text.return_value='{"audio_pipeline_revision":5}'
   result=install.install(c,activate=False)
  station.return_value.put.assert_not_called()
  station.return_value.run.assert_called_once_with('cat '+install.NATIVE+'/runtime.env',check=False)
  stop.assert_not_called();start.assert_not_called();settings.assert_called_once_with(c)
  self.assertEqual(result['files_updated'],0);self.assertEqual(result['files_unchanged'],1);self.assertTrue(result['started'])
  self.assertIn('уже актуальны',result['message'])

 def test_openai_model_change_restarts_identical_bundle_and_recovers_failed_start(self):
  from alisa_cli.state import OPENAI_SEARCH_MODEL

  files={install.NATIVE+'/bin/alisa-standalone':b'same-binary'}
  sizes={path:(len(data),hashlib.sha256(data).hexdigest()) for path,data in files.items()}
  current={'phase':'idle','agent_connected':True,'provider':'openai',
           'model':'gpt-realtime-2.1-mini','search_model':OPENAI_SEARCH_MODEL}
  for failure in (None, RuntimeError('startup failed')):
   with self.subTest(failure=failure):
    config=state.defaults('native')
    config.update(host='192.0.2.44',installed=True,native_provider='openai',openai_model='gpt-realtime-2.1')
    with patch.object(install,'require',return_value={}),patch.object(install,'Station') as station, \
         patch.object(install,'native_files',return_value=files), \
         patch.object(storage,'report',return_value={'enough':True}), \
         patch.object(storage,'remote_sizes',return_value=sizes), \
         patch.object(install,'status',return_value=current),patch.object(install,'stop') as stop, \
         patch.object(install,'start',return_value={'phase':'idle'},side_effect=failure) as start, \
         patch.object(install,'apply_settings'),patch.object(install,'save') as save:
     station.return_value.text.return_value=json.dumps({'audio_pipeline_revision':5,
                                         'openai_realtime_revision':1,'openai_web_search_revision':2})
     station.return_value.run.return_value=subprocess.CompletedProcess([],0,b'previous profile',b'')
     if failure:
      with self.assertRaisesRegex(RuntimeError,'startup failed'):
       install.install(config)
      save.assert_not_called()
      station.return_value.put.assert_called_once_with(install.NATIVE+'/runtime.env',b'previous profile')
      self.assertEqual([call.args[0] for call in station.return_value.run.call_args_list],[
          'cat '+install.NATIVE+'/runtime.env',install.NATIVE+'/run.sh stop',install.NATIVE+'/run.sh start'])
     else:
      self.assertEqual(install.install(config),{'phase':'idle'})
      self.assertEqual(save.call_args.args[0]['openai_model'],'gpt-realtime-2.1')
      station.return_value.put.assert_not_called()
    stop.assert_called_once_with(config)
    self.assertEqual(start.call_args.args[0]['openai_model'],'gpt-realtime-2.1')
