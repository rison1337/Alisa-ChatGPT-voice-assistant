# Alisa Voice 0.3.12

- При ошибке проверки нового входа нативный мастер показывает код и пояснение для известных сбоев HTTP, TLS и SSH. Прежняя сессия сохраняется. В сообщении достаточно скопировать код ошибки. Токены, cookies и ответы сервера из него исключены. [Issue #25](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/issues/25) · [Issue #29](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/issues/29)
- На Мини 3 анимированные глаза работают, когда штатный кадр часов содержит сегмент `DEGREE`. При выходе из анимации часы восстанавливают этот сегмент. Автор проверил это на Bergamot EVT1 с прошивкой `0.8.1.3.3142798692.20250611.factory-8`. [PR #34 от pober](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/pull/34)
- На заводской Мини 3 с указанной в документации прошивкой можно вручную включить резервный запуск без немедленного ответа на запрос аудиофокуса. Если прошивка позднее отказывает в фокусе, GPT останавливает сеанс и освобождает звук. [PR #35 от pober](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/pull/35) · [Условия включения](factory-compatibility.md)
- `alisa native status capture` показывает способ открытия разговора, состояние аудиофокуса и счётчики микрофона. Отчёт предназначен для сравнения голосового запуска с запуском через CLI. [Issue #27](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/issues/27) · [Issue #28](https://github.com/rison1337/Alisa-ChatGPT-voice-assistant/issues/28)

## Обновление

Закройте голосовой чат и запустите `alisa update` в Linux или `alisa.cmd update` в Windows. Можно также принять предложение об обновлении при запуске CLI. Установленные компоненты на колонке обновляются по SSH с сохранением входа, чатов и настроек. [Подробности обновления и отката](updates.md)
