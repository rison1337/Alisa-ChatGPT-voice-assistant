"""OpenAI Realtime settings and private key management for the native client."""
import contextlib
import json
import re
from pathlib import Path

from . import runtime, ui
from .ssh import Station
from .state import OPENAI_MODELS, save, validate

KEY = runtime.NATIVE + '/state/openai-api.key'
PROVIDERS = [('ChatGPT Voice', 'chatgpt'), ('OpenAI Realtime API', 'openai')]
BUSY = ('active', 'connecting', 'opening', 'starting', 'stopping')


def require_client(station):
    info = json.loads(station.text(runtime.NATIVE + '/bin/alisa-standalone info'))
    if info.get('openai_realtime_revision') != 1:
        raise RuntimeError('Для режима OpenAI API обновите компоненты колонки из этого форка.')


def require_idle(config):
    status = runtime.status(config)
    if status.get('phase') in BUSY:
        raise RuntimeError('Сначала закройте голосовой чат.')
    return status


def configure(config, provider, model=None):
    if config['mode'] != 'native':
        raise ValueError('OpenAI API доступен в нативном режиме.')
    candidate = {**config, 'native_provider': provider}
    if model is not None:
        if provider != 'openai' or model not in OPENAI_MODELS:
            raise ValueError('Выберите поддерживаемую модель OpenAI Realtime.')
        candidate['openai_model'] = model
    validate(candidate)
    if (provider == config.get('native_provider', 'chatgpt') and
            candidate.get('openai_model', OPENAI_MODELS[0]) == config.get('openai_model', OPENAI_MODELS[0])):
        return
    if config.get('installed'):
        station = Station(config)
        if provider == 'openai':
            require_client(station)
        current = require_idle(config)
        running = bool(current.get('agent_connected'))
        if running:
            runtime.stop(config)
        try:
            if running:
                runtime.start(candidate)
            else:
                station.put(runtime.NATIVE + '/runtime.env', runtime.native_environment(candidate))
            save(candidate)
        except BaseException:
            with contextlib.suppress(Exception):
                if running:
                    runtime.stop(candidate)
                    runtime.start(config)
                else:
                    station.put(runtime.NATIVE + '/runtime.env', runtime.native_environment(config))
            raise
    else:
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
