import json,os,shlex,subprocess,sys,time
from .state import HOME,ROOT,load,save,write_private,command_file
from .ssh import Station,check_result
from .errors import PublicError
from .firmware import supports_lighting
NATIVE='/data/opt/alisa-standalone'
TOOLS='/data/opt/alisa-cli'

def bridge_env(config):
    env={**os.environ,'ALISA_BRIDGE_STATE':str(HOME/'bridge/runtime'),'ALICE_MICROPHONE_SOURCE':'vqe',
         'ALICE_LED_STYLE':config['led'],'ALICE_AUDIO_FOCUS_MODE':'native'}
    env.pop('ALISA_SSH_CONFIG',None)
    host,ssh_config=Station(config).configure_bridge()
    if ssh_config:env['ALISA_SSH_CONFIG']=ssh_config
    return env,host

def bridge_command(config,action,**kwargs):
    env,host=bridge_env(config)
    return subprocess.run([sys.executable,str(ROOT/'engines/bridge/bridge.py'),action,'--host',host],
                          env=env,timeout=65,capture_output=True,**kwargs)

def status(config):
    if config['mode']=='native':
        binary=shlex.quote(NATIVE+'/bin/alisa-standalone')
        # Check absence separately: an existing ELF can also exit 127 when
        # its loader or a shared library is unavailable. Keep that failure.
        missing=json.dumps({'phase':'stopped','agent_connected':False,'error':''})
        command=f"if [ ! -e {binary} ] && [ ! -L {binary} ]; then printf '%s\\n' {shlex.quote(missing)}; else {binary} status; fi"
        r=Station(config).run(command,check=False)
        if r.returncode==255:check_result(r)
        try:result=json.loads(r.stdout)
        except ValueError:
            check_result(r)
            raise PublicError('station_reply_invalid') from None
        if not isinstance(result,dict):raise PublicError('station_reply_invalid')
        # Startup transients arrive with exit code 2 while the monitor creates
        # the state directory. state_unavailable also survives as a sticky
        # last-call error with exit 0; only the failed reply is transient.
        transient=result.get('error')=='control_unavailable' or r.returncode==2 and result.get('error')=='state_unavailable'
        if transient:result={'phase':'stopped','agent_connected':False,'error':''}
        else:
            check_result(r)
            if not isinstance(result.get('phase'),str):raise PublicError('station_reply_invalid')
        return {'mode':'native',**result}
    if sys.platform!='linux':return {'mode':'bridge','phase':'unsupported','error':'Windows ещё не проверена'}
    r=bridge_command(config,'status')
    try:result=json.loads(r.stdout)
    except ValueError:result={'phase':'stopped'}
    if result.get('process_alive') is False and result.get('phase') in ('starting','running','stopping'):
        result['phase']='stopped'
    try:
        voice=json.loads((HOME/'bridge/runtime/voice.json').read_text(encoding='utf-8'))
        result['voice_active']=bool(result.get('native_alice_paused'))
        pid=int(voice.get('pid',0))
        owned=pid>0 and str(ROOT/'engines/bridge/voice.py').encode() in __import__('pathlib').Path(f'/proc/{pid}/cmdline').read_bytes()
        if owned and result.get('phase')=='running' and voice.get('error'):result['error']=voice['error']
    except (OSError,ValueError,TypeError):pass
    return {'mode':'bridge',**result}

def capture_report(current):
    audio=current.get('audio') or current.get('last_call',{})
    native=current.get('native',{})
    counts=('microphone_frames','microphone_nonzero','microphone_read_errors','muted_frames','sent','received','audible_blocks')
    report={key:audio[key] for key in counts if type(audio.get(key)) is int}
    report.update({key:audio[key] for key in ('microphone_bound','channel_open','open_cue_played') if type(audio.get(key)) is bool})
    report.update({key:native[key] for key in ('focus_ready','native_state','commands') if type(native.get(key)) is int})
    report['phase']=current['phase'] if current.get('phase') in ('idle','connecting','active','stopping','stopped') else 'unknown'
    source=current.get('open_source')
    if source in ('voice_command','control'):report['open_source']=source
    error=current.get('error')
    if error:
        known=('microphone_setup_failed','microphone_bind_failed','native_focus_not_ready','station_agent_unavailable')
        report['error']=error if error in known else 'other'
    return report

def native_environment(config):
    style=config['led'] if supports_lighting(config.get('model')) else 'off'
    lines=['export ALISA_LED_STYLE='+shlex.quote(style)]
    if config.get('model')=='bergamot':lines.append('export ALISA_MINI3_CLOCK_EYES=1')
    if config.get('model')=='cucumber':
        if config.get('midi_eyes',False):lines.append('export ALISA_MIDI_EYES=1')
        elif config.get('midi_matrix',False):lines.append('export ALISA_MIDI_MATRIX=1')
    if config.get('disable_stun',False):lines.append('export ALISA_DISABLE_STUN=1')
    if config['vpn'].get('enabled',False):
        lines+=['export ALISA_VPN_REQUIRED=1','export ALISA_PROXY_URL=socks5h://127.0.0.1:18081','export ALISA_ICE_BIND_ADDRESS=172.31.254.1','export LD_PRELOAD='+TOOLS+'/mark.so']
    return ('\n'.join(lines)+'\n').encode()

def listening_preference(config):
    return b'1\n' if supports_lighting(config.get('model')) and config.get('listen_led',False) and config['led']!='off' else b'0\n'

def lighting_scope_preference(config):
    scope=config.get('led_scope','speaking')
    style=config['led'] if supports_lighting(config.get('model')) else 'off'
    return (scope+' '+style+'\n').encode()

def midi_display_preference(config):
    from .display import preference
    return (preference(config)+'\n').encode()

def midi_fire_preference(config):
    return b'1\n' if config.get('midi_fire',False) else b'0\n'

def idle_timeout_preference(config):
    return (str(config.get('idle_timeout_seconds',0))+'\n').encode()

def require_idle_timeout(station):
    try:info=json.loads(station.text(NATIVE+'/bin/alisa-standalone info'))
    except (ValueError,TypeError):info={}
    if not isinstance(info,dict) or info.get('idle_timeout_revision')!=1:
        raise RuntimeError('Для настройки автозавершения обновите нативный клиент через мастер установки.')

def save_capture_gain(config):
    if not config.get('installed'):
        save(config)
        return
    from contextlib import suppress
    from engines.native.tools.deploy import set_capture_gain
    station=Station(config)
    path=NATIVE+'/launch.bridge.json'
    previous=station.run('cat '+path).stdout
    profile=json.loads(previous)
    set_capture_gain(profile,config.get('model'),config['capture_gain'])
    data=json.dumps(profile).encode()
    try:
        if data!=previous:station.put(path,data)
        save(config)
    except BaseException:
        if data!=previous:
            with suppress(Exception):station.put(path,previous)
        raise

def apply_settings(config):
    s=Station(config);mode=config['mode'];base=NATIVE if mode=='native' else '/data/opt/alice-voice'
    if mode=='native' and config.get('idle_timeout_seconds',0):require_idle_timeout(s)
    s.put(base+'/commands.txt',command_file(config['phrases']))
    if mode=='native':
        vpn=config['vpn'].get('enabled',False)
        s.put(NATIVE+'/idle-timeout',idle_timeout_preference(config))
        s.put(NATIVE+'/runtime.env',native_environment(config))
        s.put(NATIVE+'/listen-led',listening_preference(config))
        s.put(NATIVE+'/led-scope',lighting_scope_preference(config))
        if config.get('model')=='bergamot':s.put(NATIVE+'/display-mode',(config.get('display','eyes')+'\n').encode())
        if config.get('model')=='cucumber':
            s.put(NATIVE+'/midi-display',midi_display_preference(config))
            s.put(NATIVE+'/midi-fire',midi_fire_preference(config))
        if vpn:
            s.run(TOOLS+'/vpn.sh guard')
            s.put(TOOLS+'/vpn-required',b'required\n')
        else:s.run('rm -f '+TOOLS+'/vpn-required')
    else:write_private(HOME/'bridge/runtime/preferences.json',{'led':config['led']})

def update_preferences(config,previous):
    """Apply only changed preferences; never restart audio or a conversation."""
    phrases=config['phrases']!=previous['phrases'];led=config['led']!=previous['led']
    listening=config.get('listen_led',False)!=previous.get('listen_led',False)
    scope=config.get('led_scope','speaking')!=previous.get('led_scope','speaking')
    timeout=config['mode']=='native' and config.get('idle_timeout_seconds',0)!=previous.get('idle_timeout_seconds',0)
    display=config['mode']=='native' and config.get('model')=='bergamot' and config.get('display','eyes')!=previous.get('display','eyes')
    midi=config['mode']=='native' and config.get('model')=='cucumber'
    midi_display=midi and midi_display_preference(config)!=midi_display_preference(previous)
    midi_fire=midi and midi_fire_preference(config)!=midi_fire_preference(previous)
    if not config.get('installed') or not (phrases or led or listening or scope or display or midi_display or midi_fire or timeout):return
    native=config['mode']=='native';station=Station(config)
    if timeout:require_idle_timeout(station)
    current=status(config) if native and led else {}
    live=bool(current.get('pid') or current.get('agent_connected'))
    if live and 'led_style' not in current:
        raise RuntimeError('Для смены подсветки без перезапуска обновите нативный клиент через мастер установки.')
    base=NATIVE if native else '/data/opt/alice-voice'
    try:
        if timeout:station.put(NATIVE+'/idle-timeout',idle_timeout_preference(config))
        if display:station.put(NATIVE+'/display-mode',(config.get('display','eyes')+'\n').encode())
        if midi_display:station.put(NATIVE+'/midi-display',midi_display_preference(config))
        if midi_fire:station.put(NATIVE+'/midi-fire',midi_fire_preference(config))
        if phrases:station.put(base+'/commands.txt',command_file(config['phrases']))
        if native and (led or listening):station.put(NATIVE+'/listen-led',listening_preference(config))
        if native and (led or scope):station.put(NATIVE+'/led-scope',lighting_scope_preference(config))
        if led and native:
            station.put(NATIVE+'/runtime.env',native_environment(config))
            if live:native_action(config,'led',config['led'])
        elif led:write_private(HOME/'bridge/runtime/preferences.json',{'led':config['led']})
    except BaseException:
        # Restore this small preference transaction without restarting audio.
        import contextlib
        with contextlib.suppress(Exception):
            if timeout:station.put(NATIVE+'/idle-timeout',idle_timeout_preference(previous))
        with contextlib.suppress(Exception):
            if midi_display:station.put(NATIVE+'/midi-display',midi_display_preference(previous))
        with contextlib.suppress(Exception):
            if midi_fire:station.put(NATIVE+'/midi-fire',midi_fire_preference(previous))
        with contextlib.suppress(Exception):
            if native and (led or scope):station.put(NATIVE+'/led-scope',lighting_scope_preference(previous))
        with contextlib.suppress(Exception):
            if native and (led or listening):station.put(NATIVE+'/listen-led',listening_preference(previous))
        with contextlib.suppress(Exception):
            if display:station.put(NATIVE+'/display-mode',(previous.get('display','eyes')+'\n').encode())
        with contextlib.suppress(Exception):
            if phrases:station.put(base+'/commands.txt',command_file(previous['phrases']))
        with contextlib.suppress(Exception):
            if led and native:
                station.put(NATIVE+'/runtime.env',native_environment(previous))
                if live:native_action(config,'led',previous['led'])
        raise

def stop(config):
    if config['mode']=='native':Station(config).run(NATIVE+'/run.sh stop')
    else:
        r=bridge_command(config,'stop')
        if r.returncode:raise RuntimeError('Мост не остановился; проверьте диагностику')

def start(config,foreground=False):
    if not config.get('installed'):raise RuntimeError('Сначала выполните install для выбранного режима')
    s=Station(config)
    if config['mode']=='native':
        # Refuse to steal another owner's profile, including the former public bridge.
        active=s.text('for p in $(pidof quasar_launcher2 2>/dev/null || true); do tr "\\000" " " < /proc/$p/cmdline; done')
        if '/data/opt/alice-voice/' in active:raise RuntimeError('Сначала остановите мост: alisa bridge stop')
        if config.get('disable_stun',False):
            info=json.loads(s.text(NATIVE+'/bin/alisa-standalone info'))
            if info.get('ice_stun_toggle_revision')!=1:
                raise RuntimeError('Для отключения STUN нужен пересобранный клиент. Обновите комплект перед запуском.')
        if config['vpn'].get('enabled'):
            if s.run(TOOLS+'/vpn.sh status',check=False).returncode:raise RuntimeError('VLESS выключен. Запустите alisa native vpn start; прямое подключение запрещено.')
        apply_settings(config);s.run(NATIVE+'/run.sh start')
        for _ in range(80):
            result=status(config)
            if result.get('agent_connected'):return result
            time.sleep(.5)
        raise RuntimeError('Нативный режим не запустился; штатная Алиса должна восстановиться автоматически')
    if sys.platform!='linux':raise RuntimeError('Браузерный мост Windows — следующий этап, текущая версия работает в Linux')
    if s.run('test -f /tmp/alisa-standalone/monitor.pid',check=False).returncode==0:
        raise RuntimeError('Сначала остановите нативный режим: alisa native stop')
    apply_settings(config);env,host=bridge_env(config)
    argv=[sys.executable,str(ROOT/'engines/bridge/bridge.py'),'start','--host',host]
    if foreground:
        code=subprocess.run(argv,env=env).returncode
        if code:raise RuntimeError('Браузерный мост завершился с ошибкой')
        return {'exit_code':code}
    (HOME/'bridge').mkdir(parents=True,exist_ok=True,mode=0o700)
    with (HOME/'bridge/runtime.log').open('ab') as log:
        subprocess.Popen(argv,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    for _ in range(80):
        result=status(config)
        if result.get('phase')=='running':return result
        time.sleep(.5)
    raise RuntimeError('Мост не подтвердил запуск. Смотрите alisa bridge status')

def native_action(config,action,argument=None):
    command=NATIVE+'/bin/alisa-standalone '+shlex.quote(action)+' '+shlex.quote(NATIVE+'/state')
    if argument is not None:command+=' '+shlex.quote(argument)
    r=Station(config).run(command,check=False)
    try:result=json.loads(r.stdout)
    except ValueError:raise RuntimeError('Нативный клиент не отвечает') from None
    if r.returncode:raise RuntimeError(result.get('error','Ошибка нативного клиента'))
    return result
