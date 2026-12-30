import json,os,signal,subprocess,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import MagicMock,patch
from alisa_cli import accounts,autostart,dependencies,doctor,login_browser,mac_browser,runtime,ssh_setup,state,ui,vpn


class MacBrowserTests(unittest.TestCase):
    def setUp(self):
        mac_browser._processes.clear()
        self.addCleanup(mac_browser._processes.clear)

    def test_browser_discovery_prefers_override_then_app_bundles_then_path(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            override=root/'custom-chrome';override.write_text('#!/bin/sh\n');override.chmod(0o755)
            with patch.dict(os.environ,{'ALISA_BROWSER':str(override)}):
                self.assertEqual(mac_browser.browser(),override)

            app=root/'Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
            app.parent.mkdir(parents=True);app.write_text('#!/bin/sh\n');app.chmod(0o755)
            with patch.dict(os.environ,{'ALISA_BROWSER':''}),\
                 patch.object(mac_browser.Path,'home',return_value=root),\
                 patch.object(mac_browser.shutil,'which',return_value=None):
                # Force /Applications miss when Chrome happens to be installed on the test host.
                real_is_file=Path.is_file
                def only_temp_apps(path):
                    if str(path).startswith('/Applications/'):return False
                    return real_is_file(path)
                with patch.object(Path,'is_file',only_temp_apps):
                    self.assertEqual(mac_browser.browser(),app)

            with patch.dict(os.environ,{'ALISA_BROWSER':''}),\
                 patch.object(Path,'is_file',return_value=False),\
                 patch.object(mac_browser.shutil,'which',side_effect=lambda name:'/opt/homebrew/bin/chromium' if name=='chromium' else None):
                self.assertEqual(mac_browser.browser(),Path('/opt/homebrew/bin/chromium'))

            with patch.dict(os.environ,{'ALISA_BROWSER':''}),\
                 patch.object(Path,'is_file',return_value=False),\
                 patch.object(mac_browser.shutil,'which',return_value=None):
                self.assertIsNone(mac_browser.browser())

    def test_browser_user_agent_formats_chrome_and_edge_without_headless_token(self):
        chrome=subprocess.CompletedProcess([],0,stdout='Google Chrome 147.0.7727.56\n',stderr='')
        with patch.object(mac_browser.subprocess,'run',return_value=chrome):
            ua=mac_browser.browser_user_agent(Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))
        self.assertIn('Macintosh; Intel Mac OS X 10_15_7',ua)
        self.assertIn('Chrome/147.0.0.0',ua)
        self.assertNotIn('Headless',ua)
        self.assertNotIn('Edg/',ua)

        edge=subprocess.CompletedProcess([],0,stdout='Microsoft Edge 135.0.3179.54\n',stderr='')
        with patch.object(mac_browser.subprocess,'run',return_value=edge):
            ua=mac_browser.browser_user_agent(Path('/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'))
        self.assertIn('Chrome/135.0.0.0',ua)
        self.assertTrue(ua.endswith('Edg/135.0.0.0'))

    def test_profile_pid_matches_only_owned_browser_main_process(self):
        with tempfile.TemporaryDirectory() as folder:
            profile=Path(folder).resolve()/'profile with spaces'
            profile.mkdir()
            (profile/'SingletonLock').symlink_to('mac-host-4242')

            good=f'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir={profile} --no-first-run'
            with patch.object(mac_browser,'_command_for_pid',return_value=good):
                self.assertEqual(mac_browser.profile_pid(profile),4242)

            helper=good+' --type=renderer'
            with patch.object(mac_browser,'_command_for_pid',return_value=helper):
                self.assertIsNone(mac_browser.profile_pid(profile))

            other_profile='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/Users/me/Library/Application Support/Google/Chrome'
            with patch.object(mac_browser,'_command_for_pid',return_value=other_profile):
                self.assertIsNone(mac_browser.profile_pid(profile))

            unrelated=f'/usr/bin/python3 helper.py --user-data-dir={profile}'
            with patch.object(mac_browser,'_command_for_pid',return_value=unrelated):
                self.assertIsNone(mac_browser.profile_pid(profile))

    def test_close_profile_signals_only_owned_pid(self):
        with patch.object(mac_browser,'profile_pid',side_effect=[5150,None]),\
             patch.object(mac_browser.os,'kill') as kill,\
             patch.object(mac_browser.time,'sleep'):
            mac_browser.close_profile(Path('/tmp/alisa-dedicated-profile'))
        kill.assert_called_once_with(5150,signal.SIGTERM)

    def test_open_window_has_no_debugging_or_automation_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            profile=Path(folder)/'browser-profile'
            chrome=Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
            with patch.object(mac_browser,'profile_pid',return_value=None),\
                 patch.object(mac_browser,'browser',return_value=chrome),\
                 patch.object(mac_browser,'browser_user_agent',return_value='Mozilla/5.0 Chrome/147.0.0.0'),\
                 patch.object(mac_browser.time,'sleep'),\
                 patch.object(mac_browser.subprocess,'Popen') as launch:
                launch.return_value.pid=9001
                launch.return_value.poll.return_value=None
                pid=mac_browser.open_window(profile,'socks5://127.0.0.1:32123')
            self.assertEqual(pid,9001)
            self.assertEqual(profile.stat().st_mode&0o777,0o700)
            argv=launch.call_args.args[0]
            self.assertFalse(any('remote-debugging' in arg or 'enable-automation' in arg or 'disable-web-security' in arg for arg in argv))
            self.assertIn('--proxy-server=socks5://127.0.0.1:32123',argv)
            self.assertIn('--user-agent=Mozilla/5.0 Chrome/147.0.0.0',argv)
            self.assertEqual(argv[-1],'https://chatgpt.com/auth/login')

    def test_pipe_cdp_round_trip_ignores_async_events_and_surfaces_safe_errors(self):
        cr_in_r,cr_in_w=os.pipe()
        cr_out_r,cr_out_w=os.pipe()
        cdp=mac_browser.PipeCDP(cr_in_w,cr_out_r)
        self.addCleanup(cdp.close)

        def fake_browser():
            try:
                buf=b''
                for reply in (
                    {'method':'Target.targetCreated','params':{}},
                    {'id':1,'result':{'targetInfos':[{'type':'page','url':'https://chatgpt.com/','targetId':'t1'}]}},
                    {'id':2,'error':{'code':-32000,'message':'sensitive-internal-detail'}},
                ):
                    if 'id' in reply:
                        while b'\0' not in buf:
                            chunk=os.read(cr_in_r,4096)
                            if not chunk:return
                            buf+=chunk
                        _,buf=buf.split(b'\0',1)
                    os.write(cr_out_w,json.dumps(reply).encode('utf-8')+b'\0')
            finally:
                os.close(cr_in_r);os.close(cr_out_w)

        worker=threading.Thread(target=fake_browser,daemon=True)
        worker.start()
        result=cdp.call('Target.getTargets')
        self.assertEqual(result['targetInfos'][0]['targetId'],'t1')
        with self.assertRaisesRegex(RuntimeError,'отдельную сессию') as caught:
            cdp.call('Runtime.evaluate')
        self.assertNotIn('sensitive-internal-detail',str(caught.exception))
        worker.join(timeout=3)

    @unittest.skipIf(os.name=='nt','POSIX pipe fd trampoline')
    def test_pipe_exec_trampoline_maps_pipes_to_fds_3_and_4(self):
        cr_in_r,cr_in_w=os.pipe()
        cr_out_r,cr_out_w=os.pipe()
        probe='import os; data=os.read(3,32); os.write(4,b"echo:"+data)'
        try:
            proc=subprocess.Popen(
                mac_browser._pipe_command(cr_in_r,cr_out_w,[sys.executable,'-c',probe]),
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                pass_fds=(cr_in_r,cr_out_w),
            )
        finally:
            os.close(cr_in_r);os.close(cr_out_w)
        try:
            os.write(cr_in_w,b'ping')
            reply=os.read(cr_out_r,32)
            _,err=proc.communicate(timeout=5)
            self.assertEqual(proc.returncode,0,err.decode(errors='replace'))
            self.assertEqual(reply,b'echo:ping')
        finally:
            os.close(cr_in_w);os.close(cr_out_r)

    def test_import_session_writes_private_verified_session_and_strips_headless_ua(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);profile=root/'profile';profile.mkdir();dest=root/'session.json'
            fake_proc=MagicMock()
            fake_proc.poll.side_effect=[None,None,0]
            fake_proc.wait.return_value=0

            replies={
                'Target.getTargets':{'targetInfos':[{'type':'page','url':'https://chatgpt.com/','targetId':'page-1'}]},
                'Target.attachToTarget':{'sessionId':'sid-1'},
                'Network.getCookies':{'cookies':[
                    {'name':'__Secure-next-auth.session-token.0','value':'chunk0','domain':'.chatgpt.com','path':'/'},
                    {'name':'__Secure-next-auth.session-token.1','value':'chunk1','domain':'.chatgpt.com','path':'/'},
                    {'name':'oai-did','value':'did-1','domain':'.chatgpt.com','path':'/'},
                    {'name':'unrelated','value':'drop-me','domain':'.chatgpt.com','path':'/'},
                ]},
                'Browser.close':{},
            }
            eval_calls=[]
            def fake_call(self_cdp,method,params=None,session=None,timeout=20):
                if method=='Runtime.evaluate':
                    eval_calls.append(params['expression'])
                    if 'navigator.userAgent' in params['expression']:
                        return {'result':{'value':'Mozilla/5.0 HeadlessChrome/147.0.0.0 Safari/537.36'}}
                    return {'result':{'value':{'accessToken':'tok-synthetic','expires':'2026-12-31T00:00:00Z','account':{'id':'acct-1'}}}}
                return replies[method]

            with patch.object(mac_browser,'profile_pid',return_value=None),\
                 patch.object(mac_browser,'browser',return_value=Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')),\
                 patch.object(mac_browser,'browser_user_agent',return_value='Mozilla/5.0 Chrome/147.0.0.0'),\
                 patch.object(mac_browser.subprocess,'Popen',return_value=fake_proc) as launch,\
                 patch.object(mac_browser.PipeCDP,'call',fake_call):
                mac_browser.import_session(profile,dest,proxy='socks5://127.0.0.1:18081')

            argv=launch.call_args.args[0]
            self.assertIn('--headless=new',argv)
            self.assertIn('--remote-debugging-pipe',argv)
            self.assertIn('--proxy-server=socks5://127.0.0.1:18081',argv)
            self.assertEqual(dest.stat().st_mode&0o777,0o600)
            saved=json.loads(dest.read_text(encoding='utf-8'))
            self.assertEqual(saved['access_token'],'tok-synthetic')
            self.assertEqual(saved['account_id'],'acct-1')
            self.assertEqual(saved['cookies'],{
                '__Secure-next-auth.session-token.0':'chunk0',
                '__Secure-next-auth.session-token.1':'chunk1',
                'oai-did':'did-1',
            })
            self.assertNotIn('HeadlessChrome/',saved['user_agent'])
            self.assertIn('Chrome/147.0.0.0',saved['user_agent'])

    def test_session_cookies_rejects_broken_chunks_and_prefers_canonical_domain(self):
        cookies=[
            {'name':'__Secure-next-auth.session-token.0','value':'host0','domain':'chatgpt.com','path':'/'},
            {'name':'__Secure-next-auth.session-token.0','value':'dot0','domain':'.chatgpt.com','path':'/'},
            {'name':'__Secure-next-auth.session-token.1','value':'dot1','domain':'.chatgpt.com','path':'/'},
        ]
        selected=login_browser.session_cookies(cookies)
        self.assertEqual(selected['__Secure-next-auth.session-token.0'],'dot0')
        self.assertEqual(selected['__Secure-next-auth.session-token.1'],'dot1')

        broken=[
            {'name':'__Secure-next-auth.session-token.0','value':'dot0','domain':'.chatgpt.com','path':'/'},
            {'name':'__Secure-next-auth.session-token.2','value':'dot2','domain':'.chatgpt.com','path':'/'},
        ]
        with self.assertRaisesRegex(RuntimeError,'целостной'):
            login_browser.session_cookies(broken)


class MacIntegrationTests(unittest.TestCase):
    def _station_reply(self,saved_login=False):
        lines=[
            '0','armv7l','yandex,bergamot\x00',
            'a'*64+'  /system/vendor/quasar/maind',
            'b'*64+'  /system/vendor/quasar/libs/libyandex_evil.so',
            'Filesystem 1024-blocks Used Available Capacity Mounted on',
            '/dev/ubi1_0 89568 19408 65548 23% /bkupgrade',
            '/usr/bin/aplay','/usr/bin/base64','/usr/bin/sha256sum','/usr/bin/socat',
        ]
        if saved_login:lines.append('ALISA_NATIVE_LOGIN_SAVED=1')
        return '\n'.join(lines)+'\n'

    def test_doctor_on_darwin_checks_macos_browser_skips_when_saved_and_blocks_bridge(self):
        cfg=state.defaults('native');cfg['host']='192.0.2.10'
        with patch.object(doctor.sys,'platform','darwin'),\
             patch.object(doctor.Station,'text',return_value=self._station_reply(saved_login=False)),\
             patch.object(mac_browser,'missing',return_value=[]) as missing:
            report=doctor.inspect(cfg)
        self.assertTrue(report['ok']);self.assertEqual(report['host_missing'],[])
        missing.assert_called_once_with(require_browser=True)

        with patch.object(doctor.sys,'platform','darwin'),\
             patch.object(doctor.Station,'text',return_value=self._station_reply(saved_login=True)),\
             patch.object(mac_browser,'missing',return_value=[]) as missing:
            report=doctor.inspect(cfg)
        self.assertTrue(report['ok']);self.assertTrue(report['login_saved'])
        missing.assert_called_once_with(require_browser=False)

        bridge=state.defaults('bridge');bridge['host']='192.0.2.10'
        with patch.object(doctor.sys,'platform','darwin'),\
             patch.object(doctor.Station,'text',return_value=self._station_reply().replace('yandex,bergamot','yandex,station-mini2')),\
             patch.object(mac_browser,'missing',return_value=[]),\
             patch.object(doctor.shutil,'which',return_value='/usr/bin/x'):
            report=doctor.inspect(bridge)
        self.assertFalse(report['ok'])
        self.assertIn('macOS audio backend (следующий этап)',report['host_missing'])

    def test_dependencies_on_darwin_never_invokes_linux_package_manager(self):
        with patch.object(dependencies.sys,'platform','darwin'):
            self.assertEqual(dependencies.login_missing(),[])
            with patch.object(mac_browser,'missing',return_value=[]):
                dependencies.install('native')
            with patch.object(mac_browser,'missing',return_value=['Google Chrome или Chromium']):
                with self.assertRaisesRegex(RuntimeError,'Google Chrome'):
                    dependencies.install('native')

    def test_accounts_login_on_darwin_uses_mac_browser_and_cleans_up_profile(self):
        events=[]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cfg=state.defaults('native');cfg['host']='192.0.2.44'
            def fake_import(profile,candidate,proxy):
                events.append('mac_import')
                candidate.write_text('{"account_id":"acct"}')
            with patch.object(accounts.sys,'platform','darwin'),\
                 patch.object(accounts,'HOME',root),\
                 patch.object(accounts,'require_login_tools'),\
                 patch.object(accounts,'open_window',side_effect=lambda *a:events.append('open')),\
                 patch.object(accounts,'close_profile',side_effect=lambda *a:events.append('close')),\
                 patch.object(ui,'note'),\
                 patch.object(ui,'wait_until',side_effect=lambda *a:events.append('wait')),\
                 patch.object(mac_browser,'import_session',side_effect=fake_import),\
                 patch.object(accounts.subprocess,'run') as linux_run,\
                 patch.object(accounts,'install_session',side_effect=lambda *a:events.append('install')):
                accounts.login(cfg)
            self.assertEqual(events,['open','wait','close','mac_import','install','close'])
            linux_run.assert_not_called()

    def test_ssh_password_channel_works_on_darwin_with_short_socket_path(self):
        secret='macos-test-only-secret!'
        with patch.object(ssh_setup.sys,'platform','darwin'),\
             patch.object(ssh_setup.tempfile,'gettempdir',return_value='/var/folders/'+'x'*60):
            with ssh_setup.password_channel(secret) as env:
                sock_path=Path(env['ALISA_ASKPASS_SOCKET'])
                self.assertLess(len(str(sock_path)),104)
                self.assertEqual(sock_path.stat().st_mode&0o777,0o600)
                helper=Path(env['SSH_ASKPASS'])
                self.assertNotIn(secret,helper.read_text())
                res=subprocess.run([str(helper),'password:'],env=env,capture_output=True,check=True)
                self.assertEqual(res.stdout,secret.encode()+b'\n')
            self.assertFalse(helper.exists())

    def test_bridge_status_and_autostart_report_macos_correctly(self):
        bridge=state.defaults('bridge');bridge['host']='192.0.2.10';bridge['installed']=True
        with patch.object(runtime.sys,'platform','darwin'):
            reply=runtime.status(bridge)
        self.assertEqual(reply['phase'],'unsupported')
        self.assertIn('macOS',reply['error'])

        with patch.object(autostart.sys,'platform','darwin'):
            with self.assertRaisesRegex(RuntimeError,'macOS'):
                autostart.set_enabled(bridge,True)

    def test_vpn_configure_on_darwin_skips_linux_amd64_host_validation_binary(self):
        cfg=state.defaults('native');cfg['host']='192.0.2.10'
        selection={'servers':[{'server':'198.51.100.1','server_port':443}],'rejected':0,
                   'selected':{'_engine':'sing-box','type':'vless','server':'198.51.100.1','server_port':443,
                               'uuid':'00000000-0000-0000-0000-000000000000','tls':{'enabled':True,'server_name':'example.com'}},
                   'client':'standard'}
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            fake_arm=root/'assets/vpn/linux-armv7/sing-box';fake_arm.parent.mkdir(parents=True);fake_arm.write_bytes(b'arm-bin')
            fake_amd64=root/'assets/vpn/linux-amd64/sing-box';fake_amd64.parent.mkdir(parents=True);fake_amd64.write_bytes(b'elf-bin')
            (root/'station').mkdir();(root/'station/vpn.sh').write_text('#!/bin/sh\n')
            station=MagicMock()
            def fake_station_run(command,**kwargs):
                if command.startswith('sha256sum '):
                    return subprocess.CompletedProcess([],1,stdout=b'',stderr=b'')
                return subprocess.CompletedProcess([],0,stdout=b'',stderr=b'')
            station.run.side_effect=fake_station_run
            with patch.object(vpn.sys,'platform','darwin'),\
                 patch.object(vpn,'ROOT',root),patch.object(vpn,'HOME',root/'home'),\
                 patch.object(vpn,'Station',return_value=station),\
                 patch.object(vpn,'status',return_value={'agent_connected':False}),\
                 patch.object(vpn,'apply_settings'),patch.object(vpn,'save'),\
                 patch('alisa_cli.storage.report',return_value={'ok':True}),\
                 patch('alisa_cli.storage.require'),\
                 patch.object(vpn.subprocess,'run') as host_run:
                result=vpn.configure(cfg,'vless://00000000-0000-0000-0000-000000000000@198.51.100.1:443?security=tls&sni=example.com',selection=selection)
            host_run.assert_not_called()
            self.assertTrue(result['configured'])
            self.assertTrue(any('check -c ' in call.args[0] for call in station.run.call_args_list))


if __name__=='__main__':
    unittest.main()
