import json,shutil,subprocess,sys
from .ssh import Station
from .firmware import MAIND,VQE,BUILDS,ARCHITECTURES,WARNING,classify
from .dependencies import login_missing
from .runtime import NATIVE

def windows_chromium():
    if sys.platform!='win32':return None
    from .windows import browser
    return browser()

def inspect(config):
    s=Station(config)
    script='id -u; uname -m; cat /proc/device-tree/compatible; printf "\\n"; sha256sum /system/vendor/quasar/maind /system/vendor/quasar/libs/libyandex_evil.so; df -Pk /data; for x in aplay base64 sha256sum ip; do command -v "$x" || true; done; command -v socat || command -v /data/opt/entware/bin/socat || true; printf "ALISA_FIRMWARE_VERSION="; head -c 256 /system/vendor/quasar/version_full 2>/dev/null || true'
    native=config['mode']=='native'
    if native:
        session=f'{NATIVE}/state/web-session.json'
        script+=f'; printf "\\n"; if [ -f {session} ] && [ -r {session} ] && [ -s {session} ]; then printf "ALISA_NATIVE_LOGIN_SAVED=1\\n"; fi'
    lines=s.text(script).replace('\x00',' ').splitlines()
    if len(lines)<3:raise RuntimeError('Колонка вернула неполный ответ SSH. Повторите проверку подключения.')
    root=lines[0].strip()=='0'
    device_tree=lines[2]
    hashes={line.split()[-1]:line.split()[0] for line in lines if len(line.split())==2 and len(line.split()[0])==64}
    pair=(hashes.get('/system/vendor/quasar/maind'),hashes.get('/system/vendor/quasar/libs/libyandex_evil.so'))
    firmware=classify(device_tree,pair)
    model=firmware['model'];compatible=model is not None
    mode_supported=compatible and (native or model in ('lite2','mini2'))
    saved_login=native and 'ALISA_NATIVE_LOGIN_SAVED=1' in lines
    if sys.platform=='win32':
        from .windows import missing as windows_missing
        missing=windows_missing()
    elif sys.platform=='darwin':
        from .mac_browser import missing as mac_missing
        missing=mac_missing(require_browser=not saved_login)
    else:
        missing=['ssh'] if not shutil.which('ssh') else []
        if not saved_login:
            if not shutil.which('chromium'):missing.append('chromium')
            missing+=login_missing()
    if not native:
        for tool in ['pactl','pacat','paplay']:
            if not shutil.which(tool):missing.append(tool)
        if sys.platform!='linux':
            platform_name='macOS' if sys.platform=='darwin' else 'Windows'
            missing.append(f'{platform_name} audio backend (следующий этап)')
        if not missing:
            if subprocess.run(['pactl','info'],capture_output=True).returncode:missing.append('работающий PipeWire/PulseAudio')
    available=None
    for line in lines:
        fields=line.split()
        if len(fields)>=6 and fields[1].isdigit() and fields[3].isdigit():
            try:available=int(fields[3])
            except ValueError:pass
    needed=['aplay','base64','sha256sum']+(['socat'] if config['mode']=='bridge' else [])
    missing_remote=[name for name in needed if not any(x.endswith('/'+name) for x in lines)]
    version=next((line.partition('=')[2].strip() for line in lines if line.startswith('ALISA_FIRMWARE_VERSION=')),None)
    return {'ssh':True,'root':root,'plum':compatible,'mode_supported':mode_supported,**firmware,'architecture':lines[1].strip(),
        'firmware_version':version or None,'firmware_sha256':{'maind':pair[0],'vqe':pair[1]},
        **({'login_saved':saved_login} if native else {}),
        'free_data_kib':available,'host_missing':missing,'station_missing':missing_remote,
        'ok':root and compatible and mode_supported and firmware['firmware_files_present'] and lines[1].strip() in ARCHITECTURES and available is not None and available>12000 and not missing and not missing_remote}

def require(config,report=None,warn=True):
    report=report if report is not None else inspect(config)
    reasons=[]
    if not report['root']:reasons.append('нужны права root по SSH')
    if not report['plum']:reasons.append('устройство не распознано как Станция Лайт 1, Лайт 2, Мини 2, Мини 3, Станция 2 или экспериментальная Станция Миди')
    if report['plum'] and report.get('mode_supported') is False:reasons.append('эта модель пока поддерживается только в нативном режиме; мост доступен для Лайт 2 и Мини 2')
    if not report.get('firmware_files_present',report['firmware_abi_supported']):reasons.append('не удалось прочитать maind и библиотеку VQE')
    if report.get('architecture', 'aarch64') not in ARCHITECTURES:reasons.append('архитектура колонки не поддерживается')
    if report['free_data_kib'] is None or report['free_data_kib']<=12000:reasons.append('на колонке нужно больше 12 МиБ свободного места')
    if report['host_missing']:reasons.append('на компьютере не хватает: '+', '.join(report['host_missing']))
    if report['station_missing']:reasons.append('на колонке не хватает: '+', '.join(report['station_missing']))
    if not report['ok'] and not reasons:reasons.append('не пройдена обязательная проверка компонентов')
    if len(reasons)==1 and report['host_missing'] and set(report['host_missing'])<= {'Xvfb','xauth'}:
        # Keep the new dependency diagnosis visible through the updater's
        # fixed public-error channel, before it stops or replaces anything.
        from .errors import PublicError
        raise PublicError('login_display_missing')
    if reasons:raise RuntimeError('Установка остановлена: '+('; '.join(reasons))+'.')
    if warn and not report['firmware_abi_supported']:
        from . import ui
        ui.note(WARNING,'yellow')
    return report
