# Установка macOS (нативный режим)

На macOS поддерживается **нативный режим** (голосовой клиент работает на колонке; после настройки компьютер не нужен). Браузерный мост (`bridge`) остаётся только для Linux.

## Требования

- macOS с Python 3.10+ (`python3 --version`). Сторонние пакеты `pip` и `venv` не нужны: библиотеки терминального интерфейса входят в репозиторий.
- Встроенный OpenSSH (`ssh`, `ssh-keygen`, `ssh-keyscan`).
- Один из Chromium-браузеров для однократного входа в ChatGPT: **Google Chrome**, **Chromium**, **Brave Browser** или **Microsoft Edge** (в `/Applications`, `~/Applications` или в `PATH`; путь можно переопределить через `ALISA_BROWSER`).
- Колонка поддерживаемой модели с уже работающими root и SSH в локальной сети.

## Запуск из репозитория

```bash
git clone https://github.com/rison1337/Alisa-ChatGPT-voice-assistant.git
cd Alisa-ChatGPT-voice-assistant
python3 alisa.py
```

Можно запускать и отдельные команды CLI, например:

```bash
python3 alisa.py native doctor
python3 alisa.py native login
python3 alisa.py native status
```

Настройки, SSH-ключ и отдельный профиль браузера хранятся в `~/.local/state/alisa-voice` с приватными правами (`0700`/`0600`).

## Как работает вход в ChatGPT на macOS

1. CLI открывает обычное окно браузера с выделенным `--user-data-dir` **без** флагов отладки и автоматизации. Ваш обычный профиль Chrome/Edge не затрагивается.
2. После входа в аккаунт CLI автоматически определяет появление cookie сессии, корректно закрывает только выделенное окно и на несколько секунд запускает headless-проверку через приватные анонимные каналы (`--remote-debugging-pipe`, без открытия TCP-порта).
3. Извлечённая сессия сначала проверяется на самой колонке через `native-call.sh refresh` и только после успешного подтверждения заменяет сохранённый вход.
4. При обновлении или переустановке нативного режима, если вход уже сохранён на колонке, браузер не требуется.

## Ограничения

- **Браузерный мост (`bridge`)** на macOS не поддерживается (требует Linux PipeWire/PulseAudio).
- **Автообновление приложения (`alisa update`)** и отдельный архив релиза для macOS пока не собираются; для обновления достаточно `git pull` и пункта «Обновить компоненты колонки» в меню.
- **VLESS / Hysteria 2 / TUIC** настраиваются и проверяются ядром `sing-box` / `xray` непосредственно на колонке (локальный Linux-бинарник из `assets/vpn/linux-amd64/` на macOS не запускается).

## Границы проверки

- Реализован и проверен набор модульных тестов (`tests/test_macos_native.py`, 15 тестов): поиск браузера, генерация User-Agent, изоляция выделенного профиля (`_matches_profile_command`, `profile_pid`, `close_profile`), реальный POSIX-тест `_pipe_command`, `PipeCDP`, `session_cookies`, `import_session`, `doctor`, `dependencies`, `ssh_setup`, `accounts` и `vpn`; также без регрессий пройдены смежные наборы (`test_login_browser`, `test_doctor_models`, `test_dependencies`, `test_ssh_setup`, `test_updates`).
- Вживую на macOS arm64 проверены:
  - `python3 alisa.py native doctor` и `python3 alisa.py native status` против реальной Яндекс Станции Мини 3 (`bergamot`, прошивка `.117`) по SSH;
  - запуск реального Google Chrome (`--headless=new --remote-debugging-pipe` через `_pipe_command`) с выполнением `Browser.getVersion`, `Target.getTargets` и корректным завершением через `Browser.close` (код выхода `0`);
  - read-only чтение `Default/Cookies` через `sqlite3` (`?mode=ro`) во время работы Google Chrome на macOS.
- Не проходили отдельный живой прогон на macOS: полный интерактивный цикл первичного входа в аккаунт ChatGPT (`native login` → `open_window` → `import_session` → `native-call.sh refresh`), другие браузеры (Chromium, Brave, Edge) и вход через VLESS-туннель (покрыты модульными тестами).
