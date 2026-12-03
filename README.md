<div align="center">

<img src="assets/banner.svg" alt="Schedule Bot" width="100%">

<br>

**Telegram-бот с расписанием занятий для студенческих групп.**
Пары на день и неделю, следующая пара, экзамены, уведомления об изменениях, виджет для iPhone и авто-оценка пар.

<br>

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![aiogram](https://img.shields.io/badge/aiogram-3.x-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-asyncpg-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![License](https://img.shields.io/badge/License-Apache_2.0-green?style=for-the-badge)

[Возможности](#-возможности) · [Демо](#-демонстрация) · [Быстрый старт](#-быстрый-старт) · [Команды](#-команды) · [Как это работает](#-как-это-работает) · [Структура](#-структура-проекта)

</div>

<br>

## ✨ Возможности

<table>
<tr>
<td width="50%" valign="top">

### 📅 Расписание
Любой день листается кнопками вперёд и назад. Время, предмет, преподаватель и аудитория на одном экране.

</td>
<td width="50%" valign="top">

### ⏭ Следующая пара
Команда `/n` показывает, что идёт сейчас, что дальше и сколько осталось до конца.

</td>
</tr>
<tr>
<td valign="top">

### 👥 Работает в группах
Ответы видны только тому, кто вызвал команду. Чат не засоряется.

</td>
<td valign="top">

### 🔔 Уведомления
Раз в сутки бот сверяет расписание и пишет в чат, если оно поменялось.

</td>
</tr>
<tr>
<td valign="top">

### 🎓 Экзамены
Ближайшие экзамены показываются прямо в расписании дня.

</td>
<td valign="top">

### 🧩 HTML-виджеты
Интерактивный виджет расписания в самом чате Telegram.

</td>
</tr>
<tr>
<td valign="top">

### 📱 Виджет для iPhone
Скрипт для [Scriptable](https://apps.apple.com/app/id1405459188) в двух стилях: яркие карточки и минимализм. Бот отправляет его файлом `.scriptable`.

</td>
<td valign="top">

### ⭐ Авто-оценка пар
Команда `/rate`. После каждой пары бот сам ставит оценку в журнале. Включается и выключается кнопкой.

</td>
</tr>
<tr>
<td colspan="2" valign="top">

### 🛠 Админ-панель
Статистика пользователей, выбор версии виджета, последние ошибки, проверка доступности чатов и рассылка.

</td>
</tr>
</table>

## 📸 Демонстрация

<div align="center">

| Расписание в боте | Админ-панель | Виджет на экране iPhone |
| :---: | :---: | :---: |
| <img src="assets/schedule-bot.webp" alt="schedule-bot" width="250"> | <img src="assets/admin-panel.webp" alt="admin-panel" width="250"> | <img src="assets/widget_preview.webp" alt="widget_preview" width="250"> |

</div>

## 🔐 Безопасность

> [!IMPORTANT]
> Пароль от журнала нужен только для входа на сайт. Бот хранит его в зашифрованном виде и не пишет в логи.

| | |
|---|---|
| 🔒 **Шифрование** | Пароли в базе только в виде Fernet, ключ лежит в `ENCRYPTION_KEY` |
| 🗑 **Сообщение с паролем** | Удаляется из чата сразу после отправки |
| ✅ **Согласие** | Перед подключением виджета и авто-оценки бот показывает, что именно он делает |
| ❌ **Удаление** | Пароль удаляется в любой момент: «Удалить мой пароль» или «Удалить пароль» в `/rate` |
| 🙈 **Логи** | Логины и пароли не попадают в логи, даже при включённом `JOURNAL_TRACE` |

## 🚀 Быстрый старт

### 1. Требования

- Python 3.10+
- PostgreSQL
- Токен бота от [@BotFather](https://t.me/BotFather)

### 2. Установка

<details open>
<summary><b>Linux / macOS</b></summary>

```bash
git clone <url-репозитория>
cd schedule_bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

</details>

<details>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
git clone <url-репозитория>
cd schedule_bot
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

</details>

### 3. Настройка

```bash
cp env.example .env
```

Сгенерируйте ключ шифрования и вставьте его в `ENCRYPTION_KEY`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

> [!TIP]
> Таблицы в базе создаются автоматически при первом запуске.

### 4. Запуск

```bash
set -a && source .env && set +a
python bot.py
```

## ⚙️ Переменные окружения

**Основные**

| Переменная | Обязательна | Описание |
|---|:---:|---|
| `BOT_TOKEN` | ✅ | Токен бота от BotFather |
| `DATABASE_URL` | ✅ | Строка подключения к PostgreSQL |
| `ENCRYPTION_KEY` | ✅ | Ключ Fernet для шифрования паролей |
| `ADMIN_IDS` | | Telegram ID администраторов через запятую |
| `JOURNAL_TRACE` | | `1` — логировать запросы к журналу (метод, путь, статус, время) |

**Виджет для iPhone**

| Переменная | Описание |
|---|---|
| `WIDGET_URL` | Адрес сервера виджета ([sqardey/widget](https://github.com/sqardey/widget)) |
| `WIDGET_PUBLIC_URL` | Публичный адрес сервера виджета, по умолчанию равен `WIDGET_URL` |
| `WIDGET_SECRET` | Секрет для связи бота с сервером виджета |

<details>
<summary><b>Авто-оценка пар</b> (все переменные необязательны)</summary>

<br>

| Переменная | По умолчанию | Описание |
|---|---|---|
| `RATE_COUNT_PATH` | `/api/dashboard/startup/lesson-evaluations` | Число пар, ожидающих оценки |
| `RATE_LIST_PATH` | `/api/dashboard/lesson-evaluations` | GET: список пар на оценку |
| `RATE_SEND_PATH` | `/api/dashboard/lesson-evaluations` | POST: отправка оценки |
| `RATE_LANG` | пусто | Значение заголовка `x-journal-lang`, если сайт без него не отвечает |
| `RATE_POLL` | `60` | Как часто спрашивать журнал после конца пары, секунд |
| `RATE_WINDOW` | `7200` | Сколько секунд после конца пары продолжать спрашивать |
| `RATE_DEBUG` | `1` | Подробный лог авто-оценки, кнопки «Лог» и «Запросы» у админов |

</details>

## 💬 Команды

| Команда | Описание |
|---|---|
| `/start` | Главный экран. Ссылка `?start=starosta` подключает группу, `?start=widget` открывает настройку виджета |
| `/s` | Расписание |
| `/n` | Следующая пара |
| `/widget` | Виджет для iPhone (только в личном чате) |
| `/rate` | Авто-оценка пар (только в личном чате) |
| `/admin` | Админ-панель (только для `ADMIN_IDS`) |

## 🧩 Как это работает

```mermaid
flowchart LR
    A[👤 Староста<br>подключает группу] --> B[🔑 Вход на сайт журнала]
    B --> C[(🗄 PostgreSQL<br>кэш расписания)]
    D[⏰ Раз в сутки] --> E[📥 Расписание<br>и экзамены групп]
    E --> C
    E --> F{Хэш<br>изменился?}
    F -- да --> G[🔔 Уведомление в чат]
    C --> H[⚡ Команды /s и /n<br>отвечают мгновенно]
```

1. Староста или любой студент группы подключает группу: бот входит на сайт журнала и запоминает доступ.
2. Раз в сутки бот забирает расписание текущей и следующей недели и экзамены каждой группы.
3. Данные кэшируются в PostgreSQL, поэтому команды отвечают мгновенно и не нагружают сайт.
4. Если у расписания изменился хэш, чатам с включёнными уведомлениями приходит сообщение.
5. Если вход перестал работать, например сменился пароль, бот предупреждает пользователя и просит подключить группу заново.

<details>
<summary><b>⭐ Как работает авто-оценка</b></summary>

<br>

```mermaid
flowchart LR
    A[/rate: вход и согласие/] --> B[📆 План на время<br>конца каждой пары]
    B --> C[🔍 Опрос журнала:<br>есть ли пары на оценку]
    C -- есть --> D[⭐ Отправка оценок]
    C -- нет --> E[💤 Повтор через RATE_POLL]
    E --> C
```

- Для каждого подключённого пользователя бот планирует проверку на время окончания пар.
- Опрос идёт в течение `RATE_WINDOW` секунд после конца пары.
- Оценки уходят обычными запросами к журналу, без браузера.
- У админов есть пробный режим: бот всё проверяет, но ничего не отправляет.

</details>

## 🗂 Структура проекта

```
schedule_bot/
├── bot.py                   # точка входа
├── requirements.txt
├── env.example
├── assets/                  # картинки для README
└── app/
    ├── main.py              # запуск, команды, роутеры
    ├── config.py            # настройки из окружения
    ├── db.py                # PostgreSQL: схема и запросы
    ├── journal.py           # клиент сайта журнала
    ├── sync.py              # загрузка, кэш и проверка расписания
    ├── autorate.py          # авто-оценка: план, опрос журнала, отправка
    ├── widget.py            # HTML-виджет расписания в Telegram
    ├── screens.py           # экраны: день, следующая пара, экзамены
    ├── render.py            # форматирование текста
    ├── ui.py, emojis.py     # отправка сообщений, кастомные эмодзи
    ├── timeutil.py          # время по Москве
    ├── logs.py              # логи и буфер ошибок
    └── handlers/
        ├── commands.py      # /start, /s, /n
        ├── login.py         # подключение группы
        ├── callbacks.py     # кнопки
        ├── iphone_widget.py # виджет для iPhone
        ├── rate.py          # /rate: авто-оценка
        └── admin.py         # админ-панель и рассылка
```

## 🛠 Стек

[![aiogram](https://img.shields.io/badge/aiogram_3-2CA5E0?style=flat-square&logo=telegram&logoColor=white)](https://docs.aiogram.dev/)
[![aiohttp](https://img.shields.io/badge/aiohttp-2C5BB4?style=flat-square&logo=aiohttp&logoColor=white)](https://docs.aiohttp.org/)
[![asyncpg](https://img.shields.io/badge/asyncpg-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://magicstack.github.io/asyncpg/)
[![cryptography](https://img.shields.io/badge/cryptography-3776AB?style=flat-square&logo=python&logoColor=white)](https://cryptography.io/)

## 📄 Лицензия

Проект распространяется под лицензией [Apache 2.0](LICENSE).
