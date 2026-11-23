"""Post-install native session timeout; no microphone speech detector."""
from . import ui

def label(config):
    seconds=config.get('idle_timeout_seconds',0)
    return str(seconds)+' с' if seconds else 'выключено'

def validate_seconds(value):
    return True if value.isascii() and value.isdecimal() and len(value)<=4 and 10<=int(value)<=3600 else 'Введите целое число от 10 до 3600 секунд'

def choose(config):
    current=config.get('idle_timeout_seconds',0)
    enabled=ui.select('Автозавершение сеанса', [('Выключено',False),('Включено',True)],default=bool(current))
    if not enabled:return 0
    return int(ui.text('Время ожидания, секунд',str(current or 120),validate=validate_seconds))
