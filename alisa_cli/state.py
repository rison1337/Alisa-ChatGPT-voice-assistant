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
VOICES=('breeze','cove','ember','fathom','glimmer','juniper','maple','orbit','vale')
OPENAI_VOICES=('alloy','ash','ballad','coral','echo','sage','shimmer','verse','marin','cedar')
OPENAI_MODELS=('gpt-realtime-2.1-mini','gpt-realtime-2.1')
OPENAI_SEARCH_MODEL='gpt-6-luna'


def search_model(config):
    return config.get('openai_search_model',OPENAI_SEARCH_MODEL) if config.get('openai_web_search',True) else ''


def openai_model_id(value):
    return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',value) is not None

def uses_openai(config):
    return config.get('mode')=='native' and config.get('native_provider')=='openai'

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
        'vpn':{'enabled':False,'autostart':False,'required':False}}

def load(mode):
    p=HOME/mode/'config.json'
    if not p.exists():return defaults(mode)
    value=json.loads(p.read_text(encoding='utf-8'));value.setdefault('listen_led',False);value.setdefault('led_scope','speaking');validate(value);return value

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
    if value.get('native_provider','chatgpt') not in ('chatgpt','openai') or value.get('native_provider','chatgpt')=='openai' and value['mode']!='native':
        raise ValueError('Неизвестный голосовой сервис для выбранного режима')
    if not openai_model_id(value.get('openai_model',OPENAI_MODELS[0])):
        raise ValueError('Некорректный ID модели OpenAI Realtime')
    if not openai_model_id(value.get('openai_search_model',OPENAI_SEARCH_MODEL)):
        raise ValueError('Некорректный ID модели веб-поиска OpenAI')
    if type(value.get('openai_web_search',True)) is not bool:
        raise ValueError('Веб-поиск OpenAI должен быть включён или выключен')
    host=value.get('host','')
    if not isinstance(host,str) or not host or host.startswith('-') or re.search(r'\s|[\x00-\x1f]',host):raise ValueError('Некорректный SSH-адрес')
    if value.get('port') is not None and (not isinstance(value['port'],int) or not 1<=value['port']<=65535):raise ValueError('Некорректный SSH-порт')
    if value.get('user') and not re.fullmatch('[a-zA-Z0-9_-]+',value['user']):raise ValueError('Некорректный SSH-пользователь')
    if value.get('led') not in STYLES:raise ValueError('Неизвестный цвет/анимация')
    if value.get('led_scope','speaking') not in LED_SCOPES:raise ValueError('Неизвестный режим подсветки')
    if not isinstance(value.get('listen_led',False),bool):raise ValueError('Подсветка в паузах должна быть включена или выключена')
    if not isinstance(value.get('disable_stun',False),bool):raise ValueError('Отключение STUN должно быть включено или выключено')
    if not isinstance(value.get('midi_matrix',False),bool):raise ValueError('Матрица Миди должна быть включена или выключена')
    if not isinstance(value.get('midi_eyes',False),bool):raise ValueError('Глаза Миди должны быть включены или выключены')
    if not isinstance(value.get('midi_fire',False),bool):raise ValueError('Пламя Миди должно быть включено или выключено')
    if value.get('display','eyes') not in ('eyes','clock'):raise ValueError('Неизвестный режим дисплея')
    command_file(value['phrases'])
