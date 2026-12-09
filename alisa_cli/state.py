from __future__ import annotations
import json,os,re,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE_HOME=Path(os.environ.get('ALISA_HOME',Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local'))/'AlisaVoice/state' if os.name=='nt' else Path.home()/'.local/state/alisa-voice'))
DEVICE=os.environ.get('ALISA_NATIVE_DEVICE','default')
if DEVICE!='default' and not re.fullmatch('[0-9a-f]{32}',DEVICE):raise ValueError('Некорректный профиль колонки')
HOME=BASE_HOME if DEVICE=='default' else BASE_HOME/'devices'/DEVICE
MODES=('native','bridge')
STYLES=('rainbow','red','blue','green','purple','white','pulse-red','pulse-blue','pulse-green','pulse-purple','pulse-white','off')
STYLE_NAMES={'rainbow':'Радуга','red':'Красный','blue':'Синий','green':'Зелёный','purple':'Фиолетовый','white':'Белый','off':'Выключена'}
LED_SCOPES=('speaking','active')
LED_SCOPE_NAMES={'speaking':'Только во время ответа','active':'Во время ответа и прослушивания'}
CAPTURE_GAIN_NAMES={'off':'Выкл.','16':'16×'}

def capture_gain_value(value):
    if not isinstance(value,str):raise ValueError('Усиление микрофона: выберите Выкл., 16× или укажите число от 0.015625 до 64')
    if value in ('auto','off'):return value
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?',value) or not 0.015625<=float(value)<=64:
        raise ValueError('Усиление микрофона: выберите Выкл., 16× или укажите число от 0.015625 до 64')
    return value

def capture_gain_label(config):
    value=config.get('capture_gain','auto')
    if value=='auto':value='16' if config.get('model') in ('yandexmidi','cucumber') else 'off'
    return 'Выкл.' if value in ('off','1') else '16×' if value=='16' else value+'×'
VOICE_NAMES={
    'fathom':'Arbor', 'breeze':'Breeze', 'cove':'Cove', 'ember':'Ember',
    'juniper':'Juniper', 'maple':'Maple', 'glimmer':'Sol', 'orbit':'Spruce', 'vale':'Vale',
    'viola':'Viola', 'rio':'Rio', 'aube':'Aube', 'rivage':'Rivage',
    'sonna':'Sonna', 'miko':'Miko', 'leher':'Leher', 'neer':'Neer',
    'himari':'Himari', 'rindo':'Rindō', 'haetsal':'Haetsal', 'hanul':'Hanul',
    'tinta':'Tinta', 'arrullo':'Arrullo', 'bubbie':'Bubbie',
}
DEFAULT_PHRASES={'open':'открой чат','close':'закрой чат','new':'создай новый чат','previous':'открой предыдущий чат'}

def write_private(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if os.name=='nt':
        from .windows import private_directory
        private_directory(path.parent)
    data=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode() if not isinstance(value,bytes) else value
    fd,name=tempfile.mkstemp(prefix='.'+path.name,dir=path.parent)
    try:
        if hasattr(os,'fchmod'):os.fchmod(fd,0o600)
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def defaults(mode):
    if mode not in MODES:raise ValueError('Выберите native или bridge')
    return {'version':1,'mode':mode,'host':'','user':'root','port':2222,'identity':None,
        'autostart':False,'led':'rainbow','led_scope':'speaking','listen_led':False,'disable_stun':False,'display':'eyes','phrases':dict(DEFAULT_PHRASES),'installed':False,
        'idle_timeout_seconds':0,'vpn':{'enabled':False,'autostart':False,'required':False}}

def load(mode):
    p=HOME/mode/'config.json'
    if not p.exists():return defaults(mode)
    value=json.loads(p.read_text(encoding='utf-8'));value.setdefault('listen_led',False);value.setdefault('led_scope','speaking');value.setdefault('idle_timeout_seconds',0);validate(value);return value

def save(value):
    validate(value);write_private(HOME/value['mode']/'config.json',value)

def normalize_phrase(value):
    value=value.lower().replace('ё','е')
    value=re.sub(r'[^a-zа-я0-9]+',' ',value).strip()
    if value.startswith('алиса '):value=value[6:]
    value=value.removesuffix(' пожалуйста').strip()
    if value=='алиса':raise ValueError('Укажите слова после обращения Алиса')
    if not value or len(value.encode())>200:raise ValueError('Фраза должна содержать от 1 до 200 байт текста')
    return value

def command_file(phrases):
    values={k:normalize_phrase(v) for k,v in phrases.items()}
    if len(set(values.values()))!=len(values):raise ValueError('Фразы действий должны отличаться')
    return ''.join(f'{number}\t{values[key]}\n' for key,number in [('open',1),('new',2),('close',3),('previous',4)]).encode()

def validate(value):
    if 'password' in value:raise ValueError('Пароль SSH не сохраняется в настройках')
    if value.get('ssh_auth') not in (None,'password','empty-password'):raise ValueError('Неизвестный способ входа SSH')
    if value.get('mode') not in MODES:raise ValueError('Неизвестный режим')
    host=value.get('host','')
    if not isinstance(host,str) or not host or host.startswith('-') or re.search(r'\s|[\x00-\x1f]',host):raise ValueError('Некорректный SSH-адрес')
    if value.get('port') is not None and (not isinstance(value['port'],int) or not 1<=value['port']<=65535):raise ValueError('Некорректный SSH-порт')
    if value.get('user') and not re.fullmatch('[a-zA-Z0-9_-]+',value['user']):raise ValueError('Некорректный SSH-пользователь')
    if value.get('led') not in STYLES:raise ValueError('Неизвестный цвет/анимация')
    timeout=value.get('idle_timeout_seconds',0)
    if type(timeout) is not int or (timeout!=0 and not 10<=timeout<=3600):
        raise ValueError('Автозавершение: 0 (выключено) или целое число от 10 до 3600 секунд')
    gain=value.get('capture_gain','auto')
    capture_gain_value(gain)
    if value.get('led_scope','speaking') not in LED_SCOPES:raise ValueError('Неизвестный режим подсветки')
    if not isinstance(value.get('listen_led',False),bool):raise ValueError('Подсветка в паузах должна быть включена или выключена')
    if not isinstance(value.get('disable_stun',False),bool):raise ValueError('Отключение STUN должно быть включено или выключено')
    if not isinstance(value.get('midi_matrix',False),bool):raise ValueError('Матрица Миди должна быть включена или выключена')
    if not isinstance(value.get('midi_eyes',False),bool):raise ValueError('Глаза Миди должны быть включены или выключены')
    if not isinstance(value.get('midi_fire',False),bool):raise ValueError('Пламя Миди должно быть включено или выключено')
    if value.get('display','eyes') not in ('eyes','clock'):raise ValueError('Неизвестный режим дисплея')
    command_file(value['phrases'])
