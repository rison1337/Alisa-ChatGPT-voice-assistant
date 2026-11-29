"""OpenAI Realtime settings and private key management for the native client."""
import json
import re
from pathlib import Path

from . import runtime, ui
from .ssh import Station
from .state import OPENAI_MODELS, OPENAI_SEARCH_MODEL, save, validate

KEY = runtime.NATIVE + '/state/openai-api.key'
PROVIDERS = [('ChatGPT Voice', 'chatgpt'), ('OpenAI Realtime API', 'openai')]
BUSY = ('active', 'connecting', 'opening', 'starting', 'stopping')


def check_client(info):
    if info.get('openai_realtime_revision') != 1 or info.get('openai_web_search_revision') != 2:
        raise RuntimeError('Для режима OpenAI API обновите компоненты колонки.')


def require_client(station):
    check_client(json.loads(station.text(runtime.NATIVE + '/bin/alisa-standalone info')))


def require_idle(config):
    status = runtime.status(config)
    if status.get('phase') in BUSY:
        raise RuntimeError('Сначала закройте голосовой чат.')
    return status


def configure(config, provider, model=None, *, web_search=None, search_model=None):
    if config['mode'] != 'native':
        raise ValueError('OpenAI API доступен в нативном режиме.')
    candidate = {**config, 'native_provider': provider}
    options = {'openai_model': model, 'openai_web_search': web_search,
               'openai_search_model': search_model}
    chosen = {key:value for key,value in options.items() if value is not None}
    if chosen and provider != 'openai':
        raise ValueError('Настройки API доступны только для OpenAI Realtime.')
    candidate.update(chosen)
    validate(candidate)
    defaults = {'native_provider':'chatgpt', 'openai_model':OPENAI_MODELS[0],
                'openai_web_search':True, 'openai_search_model':OPENAI_SEARCH_MODEL}
    changed = any(config.get(key,default)!=candidate.get(key,default) for key,default in defaults.items())
    if config.get('installed'):
        station = Station(config)
        if provider == 'openai':
            require_client(station)
        current = runtime.status(config)
        running = bool(current.get('agent_connected'))
        if not changed and (not running or runtime.native_profile_matches(candidate,current)):
            return
        if current.get('phase') in BUSY:
            raise RuntimeError('Сначала закройте голосовой чат.')
        env_path = runtime.NATIVE + '/runtime.env'
        prior_env = station.run('cat '+env_path,check=False)
        starting = False
        try:
            if running:
                runtime.stop(config)
                starting = True
                runtime.start(candidate)
            else:
                station.put(env_path, runtime.native_environment(candidate))
            save(candidate)
        except BaseException:
            try:
                if starting:
                    runtime.stop(candidate)
                if prior_env.returncode == 0:
                    station.put(env_path, prior_env.stdout)
                else:
                    station.run('rm -f '+env_path)
                if running:
                    station.run(runtime.NATIVE+'/run.sh start')
            except Exception as rollback_error:
                raise RuntimeError('Не удалось восстановить прежние настройки на колонке после ошибки запуска.') from rollback_error
            raise
    elif changed:
        save(candidate)
    config.update(candidate)


def login(config, key_file=None):
    if key_file is None:
        key = ui.secret('Ключ проекта OpenAI API')
    else:
        with Path(key_file).expanduser().open('rb') as stream:
            raw = stream.read(1025)
        if len(raw) > 1024:
            raise ValueError('Файл должен содержать один ключ OpenAI API.')
        try:
            key = raw.decode('ascii')
        except UnicodeDecodeError:
            raise ValueError('Файл должен содержать один ключ OpenAI API.') from None
    key = key.strip()
    if not re.fullmatch(r'sk-[A-Za-z0-9_-]{13,509}', key):
        raise ValueError('Укажите один ключ OpenAI API формата sk-…')

    station = Station(config)
    require_client(station)
    require_idle(config)
    station.put(KEY, (key + '\n').encode('ascii'), 0o600)
    ui.note('Ключ сохранён на колонке. Проверить доступ к модели и звук можно через verify.', 'green')


def logout(config):
    require_idle(config)
    Station(config).run('rm -f ' + KEY + ' ' + KEY + '.new')
    ui.note('Ключ OpenAI API удалён с колонки. Контекст разговоров сохранён.', 'green')
