import contextlib,hashlib,json,os,secrets,shutil,signal,socket,subprocess,sys,time
from pathlib import Path
from .state import HOME,ROOT,write_private
from .ssh import Station,check_result
from .errors import PublicError
from .runtime import NATIVE,TOOLS,stop,status,bridge_env
from .login_browser import close_profile,open_window,SignInWatcher
from .dependencies import require_login_tools
from . import ui

REFRESH_ERRORS={
    'login_required':'ChatGPT не вернул токен входа. Повторите вход в браузере.',
    'session_refresh_upstream_401':'ChatGPT отклонил сессию (HTTP 401). Повторите вход в браузере.',
    'session_refresh_html_403':'При проверке входа получен HTML с HTTP 403. Проверьте подключение колонки к ChatGPT.',
    'session_refresh_browser_challenge_403':'ChatGPT запросил браузерную проверку (HTTP 403). Проверьте подключение колонки и повторите вход.',
    'session_refresh_upstream_403':'ChatGPT отклонил запрос проверки входа (HTTP 403). Проверьте подключение колонки к ChatGPT.',
    'session_refresh_upstream_429':'ChatGPT ограничил частоту запросов (HTTP 429). Повторите вход позже.',
    'https_transport_5':'Колонка не смогла определить адрес прокси.',
    'https_transport_6':'Колонка не смогла определить адрес ChatGPT через DNS.',
    'https_transport_7':'Колонка не смогла установить сетевое соединение для проверки входа.',
    'https_transport_28':'Истекло время ожидания HTTPS-запроса с колонки.',
    'https_transport_35':'С колонки не удалось установить TLS-соединение для проверки входа.',
    'https_transport_60':'На колонке не прошла проверка TLS-сертификата. Проверьте дату и сертификаты колонки.',
    'https_transport_77':'На колонке недоступен файл доверенных TLS-сертификатов.',
}

def refresh_error_message(result):
    if result.returncode in (126,127):
        return 'session_refresh_client_unavailable. Не удалось запустить клиент проверки входа на колонке.'
    try:
        data=json.loads(result.stdout) if result.stdout and len(result.stdout)<=4096 else None
    except (ValueError,RecursionError):
        data=None
    if isinstance(data,dict) and data.get('ok') is False:
        code=data.get('error')
        if isinstance(code,str) and code in REFRESH_ERRORS:
            return f'{code}. {REFRESH_ERRORS[code]}'
    return 'session_refresh_failed. Колонка не вернула известный код проверки входа.'

def archive_settings(station):
    raw=station.run('cat '+NATIVE+'/state/settings.json',check=False)
    if raw.returncode:return
    settings=json.loads(raw.stdout);stamp=str(time.time_ns())
    station.put(NATIVE+'/state/account-history/'+stamp+'.json',raw.stdout)
    fresh={'version':1,'voice':settings.get('voice','cove'),'selected':'','previous':'','chats':[]}
    if 'profiles' in settings:
        if 'next_profile_id' in settings:
            fresh['next_profile_id']=settings['next_profile_id']
        fresh['active_profile']=settings.get('active_profile','default')
        fresh['profiles']={
            key:dict(profile,selected='',previous='',chats=[])
            for key,profile in settings['profiles'].items()
        }
    station.put(NATIVE+'/state/settings.json',json.dumps(fresh).encode())

def verify_session(station,candidate):
    remote='/tmp/alisa-auth-check-'+secrets.token_hex(16)
    staged=remote+'/web-session.json'
    prefix='Новый вход не подтверждён на колонке, прежняя сессия сохранена. '
    try:
        station.put(staged,candidate)
        refreshed=station.run(TOOLS+'/native-call.sh refresh '+remote,check=False)
        if refreshed.returncode==-1:raise PublicError('ssh_unreachable')
        if refreshed.returncode==255:check_result(refreshed)
        if refreshed.returncode:raise RuntimeError(prefix+refresh_error_message(refreshed))
        return station.run('cat '+staged).stdout
    except subprocess.TimeoutExpired:
        error=PublicError('ssh_timeout')
        raise RuntimeError(f'{prefix}{error.code}. {error}') from None
    except PublicError as error:
        raise RuntimeError(f'{prefix}{error.code}. {error}') from None
    finally:
        # A dropped SSH connection must not mask the verification result.
        with contextlib.suppress(Exception):
            station.run('if [ -d '+remote+' ]; then rm -f '+staged+' '+staged+'.new && rmdir '+remote+'; fi',check=False,timeout=8)

def install_session(config,candidate,destination):
    station=Station(config);raw=candidate.read_bytes();new=json.loads(raw)
    verified=verify_session(station,raw)
    previous=station.run('cat '+NATIVE+'/state/web-session.json',check=False)
    old=json.loads(previous.stdout) if previous.returncode==0 else {}
    was_running=status(config).get('agent_connected',False)
    if was_running:stop(config)
    if old.get('account_id')!=new.get('account_id'):archive_settings(station)
    station.put(NATIVE+'/state/web-session.json',verified)
    write_private(destination,verified)
    if was_running:
        from .runtime import start
        start(config)

def login(config,change=False):
    require_login_tools()
    native=config['mode']=='native';folder=HOME/config['mode']
    profile=folder/'browser-profile' if native else HOME/'bridge/runtime/browser-profile'
    destination=folder/'session.json';folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    canonical=profile
    if change:profile=folder/('login-profile-'+str(time.time_ns()))
    candidate=folder/('.login-candidate-'+str(time.time_ns())+'.json')
    tunnel=None;proxy=None;bridge_was_running=False
    if native and config['vpn'].get('enabled'):
        station=Station(config)
        if station.run(TOOLS+'/vpn.sh status',check=False).returncode:raise RuntimeError('Для входа сначала запустите VLESS')
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        tunnel=station.forward_local(port)
        proxy='socks5://127.0.0.1:'+str(port)
        time.sleep(.5)
        if tunnel.poll() is not None:raise RuntimeError('Не удалось открыть локальный канал входа через VLESS')
    try:
        if not native:
            bridge_was_running=status(config).get('phase')=='running'
            if bridge_was_running:stop(config)
        ui.note('Войдите в ChatGPT в обычном окне Chromium. Сессия сохранится автоматически; пароль вводится только на сайте.')
        open_window(profile,proxy)
        ui.wait_until('Войдите в нужный аккаунт в открытом окне браузера.',SignInWatcher(profile,require_page=not native))
        close_profile(profile)
        ui.note('Проверяю вход и сохраняю сессию…')
        argv=[sys.executable,str(ROOT/'engines/native/tools/import_web_session.py'),'--profile',str(profile),'--out',str(candidate)]
        environment=None
        if not native:
            argv=[sys.executable,str(ROOT/'engines/bridge/browser_login.py'),'--profile',str(profile)]
            environment,_=bridge_env(config)
        if proxy:argv+=['--proxy',proxy]
        if native and sys.platform=='win32':
            from .win_browser import import_session
            import_session(profile,candidate,proxy)
        else:
            result=subprocess.run(argv,capture_output=True,timeout=120,**({'env':environment} if environment is not None else {}))
            if result.returncode:raise RuntimeError('Вход ещё не подтверждён. Убедитесь, что ChatGPT открыт после входа, и повторите. Прежняя сессия сохранена.')
        if native:install_session(config,candidate,destination)
        if change:
            close_profile(canonical)
            if canonical.exists():
                archive=folder/'account-history'/('browser-'+str(time.time_ns()))
                archive.parent.mkdir(parents=True,exist_ok=True,mode=0o700);canonical.rename(archive)
            profile.rename(canonical)
        ui.note('Вход сохранён. Проверку голоса можно запустить через verify.','green')
    finally:
        candidate.unlink(missing_ok=True)
        if native and sys.platform=='win32' and not tunnel:
            close_profile(profile)
        if tunnel:
            try:close_profile(profile)
            finally:
                tunnel.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):tunnel.wait(timeout=5)
        if bridge_was_running:
            close_profile(profile)
            from .runtime import start
            start(config)

def logout(config):
    native=config['mode']=='native'
    if native:
        station=Station(config);was_running=status(config).get('agent_connected',False)
        if was_running:stop(config)
        archive_settings(station)
        station.run('rm -f '+NATIVE+'/state/web-session.json '+NATIVE+'/state/web-session.json.new')
        if was_running:
            from .runtime import start
            start(config)
    else:stop(config)
    profile=HOME/config['mode']/'browser-profile' if native else HOME/'bridge/runtime/browser-profile'
    close_profile(profile)
    if profile.exists():shutil.rmtree(profile)
    (HOME/config['mode']/'session.json').unlink(missing_ok=True)
    if not native:
        conversation=HOME/'bridge/runtime/conversation.json'
        if conversation.exists():
            archive=HOME/'bridge/account-history'/str(time.time_ns())
            archive.mkdir(parents=True,exist_ok=True,mode=0o700)
            shutil.move(str(conversation),archive/'conversation.json')
    print('Вход на этом устройстве удалён. Указатели прежних чатов сохранены отдельно.')
