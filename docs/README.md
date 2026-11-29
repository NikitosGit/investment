# Учет инвестиций — обзор проекта

Локальное веб-приложение для учёта одного инвестиционного портфеля: акции и
облигации РФ, операции покупки/продажи, текущая стоимость, купоны, дивиденды,
дашборд, резервные копии и экспорт.

Проект рассчитан на одного пользователя и запуск на локальной машине. Данные
хранятся в SQLite, наружу приложение не публикуется. Валюта портфеля — только
RUB.

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, SQLite.
- **Frontend:** Angular 20, PrimeNG, Chart.js.
- **Внешние данные:** MOEX ISS для поиска, котировок и купонов; TradeAlmanac для
  выплаченных дивидендов.
- **Документ обновлён:** 2026-11-29.

## Содержание

1. [Возможности](#возможности)
2. [Архитектура](#архитектура)
3. [Структура репозитория](#структура-репозитория)
4. [Быстрый запуск](#быстрый-запуск)
5. [Конфигурация](#конфигурация)
6. [Правила расчётов](#правила-расчётов)
7. [Доходы и дивиденды](#доходы-и-дивиденды)
8. [Модель данных](#модель-данных)
9. [API](#api)
10. [Тестирование](#тестирование)
11. [Документация](#документация)
12. [Ограничения](#ограничения)

## Возможности

### Портфель и активы

- Один портфель «Мой портфель», создаётся автоматически.
- Поиск акций и облигаций через MOEX ISS.
- Поддерживаемые площадки: `TQBR` (акции), `TQCB` (корпоративные облигации),
  `TQOB` (ОФЗ).
- Карточка актива: тикер, ISIN, тип, площадка, номинал, текущая позиция,
  операции и доходы.

### Операции и позиции

- Покупка и продажа с датой, количеством и ценой.
- Для облигаций цена вводится в процентах от номинала или в рублях.
- Позиция не хранится: количество, средняя цена и стоимость восстанавливаются
  replay-ем операций.
- Запрещена продажа больше доступного остатка.
- Поддержан учёт амортизации облигаций и исторического номинала на дату сделки.

### Импорт брокерских отчётов

- Импорт истории сделок `BUY/SELL` из XLSX-отчёта Т-Банка (раздел 1.1).
- Preview без записи в БД: сделки, дубли, пропуски, сопоставление активов и
  сверка остатков 3.1 по ISIN.
- Ручной маппинг неизвестных тикеров по локальным активам с сохранением
  алиасов; поиск MOEX в маппинге — после merge.
- Импорт цепочкой от года открытия счёта; идемпотентность по номеру сделки.
  Реальный импорт 2022–2026 выполнен 2026-11-22: 477 операций, фонды остаются
  вне приложения, котировки ожидают `quotes/refresh`.
- Экран `/import` доступен из sidebar, «Портфеля» и «Настроек»; есть CLI и API
  `POST /api/imports/broker/preview|commit`.
- Фонды `TQTF`/ПАИ/ETF/БПИФ пропускаются без FUND-типа; РЕПО/внебиржевые/СПБ
  импортируются как обычные `BUY/SELL` при резолве кода/ISIN.
- Корпоративные действия, сплиты, конвертации и переводы закрываются
  `ADJUST_IN/ADJUST_OUT` из 3.1 и меняют только количество, не cost basis.
  `income` при импорте не меняется.
- `allow_skips` пропускает также parser/deal-ошибки, ошибки корректировок,
  сбои MOEX/bondization и неразрешённые коды.
- Серверные лимиты XLSX: 20 МБ upload, 200 МБ ZIP, 10k строк, 256 колонок,
  20k merged-диапазонов, 5M merged-клеток, 32 МБ XML.
  Подробнее — [`BROKER_IMPORT.md`](BROKER_IMPORT.md).

### Котировки

- Текущая цена и история цен из MOEX ISS.
- Автоматическое обновление при старте и раз в день после закрытия торгов.
- Ручная кнопка обновления и ручные котировки.
- Если MOEX недоступен, приложение продолжает работать на последних сохранённых
  данных.

### Доходы

- Ожидаемые купоны облигаций из графика MOEX.
- Подтверждение фактической выплаты купона с редактируемой суммой.
- Ручное добавление фактических дивидендов и купонов.
- Ручные ожидаемые дивиденды на год: одна запись на акцию и год, количество
  восстанавливается на дату реестра.
- Автозагрузка выплаченных дивидендов из TradeAlmanac.
- Количество бумаг для дивиденда определяется на дату закрытия реестра, а не по
  текущей позиции.
- Итоги по портфелю: выплаченные дивиденды, выплаченные купоны, ожидаемые
  купоны и ожидаемые дивиденды.

### Дашборд и история

- Карточки: стоимость портфеля, вложенные средства, выплаченный доход,
  ожидаемые купоны и ожидаемые дивиденды.
- График стоимости за `1M`, `3M`, `1Y`, `ALL`.
- Stacked bar «Дивиденды и купоны по годам» с режимами «Все/Выплаченные/
  Ожидаемые»; год — по дате выплаты.
- Таблица открытых позиций и ближайшие купоны.
- Ежедневные snapshots для истории и диагностики.

### Эксплуатация

- Swagger UI `/docs` и OpenAPI `/openapi.json`.
- Health-check `/api/health` со статусом БД и MOEX.
- Резервная копия SQLite через `POST /api/backup`.
- Экспорт JSON или ZIP с CSV (`positions.csv`, `operations.csv`, `income.csv`).
- Настройки периода дашборда и автоматического обновления котировок.

## Архитектура

```text
┌──────────────────────────────────────────┐
│ Браузер                                  │
│ Angular 20 + PrimeNG + Chart.js          │
└────────────────────┬─────────────────────┘
                     │ REST /api
┌────────────────────▼─────────────────────┐
│ FastAPI                                  │
│  ├── API routes                          │
│  ├── services (portfolio, positions,     │
│  │   quotes, income, dividends, dashboard)│
│  ├── SQLAlchemy 2 + Alembic              │
│  └── providers                           │
│      ├── MOEX ISS (httpx)                │
│      ├── TradeAlmanac (официальный       │
│      │   Python-пакет tradealmanac)      │
│      └── Broker XLSX (Т-Банк, openpyxl)  │
└────────────────────┬─────────────────────┘
                     │
                ┌────▼────┐
                │ SQLite  │
                └─────────┘
```

Frontend не обращается к внешним API напрямую и не содержит бизнес-расчётов:
он только отображает данные и отправляет команды в `/api`.

## Структура репозитория

```text
.
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routes и зависимости
│   │   ├── core/         # конфигурация, ошибки, деньги, время
│   │   ├── db/           # SQLAlchemy-модели и миграции
│   │   ├── jobs/         # планировщик и ежедневный refresh
│   │   ├── providers/    # MOEX ISS, TradeAlmanac и парсер брокерских XLSX
│   │   ├── schemas/      # Pydantic-контракты API
│   │   ├── scripts/      # seed, backup, импорт отчёта, сброс базы
│   │   └── services/     # бизнес-логика
│   ├── data/             # SQLite и резервные копии (gitignored)
│   ├── tests/            # pytest + respx
│   ├── .env.example
│   └── pyproject.toml
├── frontend/
│   └── src/app/
│       ├── core/         # API-клиент, модели, форматирование
│       ├── features/     # dashboard, portfolio, asset, income, import, settings
│       ├── layout/       # shell и навигация
│       └── shared/       # общие UI-компоненты
├── docs/                 # планы, прогресс, handoff и этот обзор
├── dist/                 # production-сборка frontend (gitignored)
├── start.ps1             # сборка и запуск на одном порту
├── verify.ps1            # ruff, pytest, frontend tests и build
└── PLAN.md               # исходный план продукта
```

## Быстрый запуск

### Вариант 1. Одна команда

Из корня репозитория:

```powershell
.\start.ps1
```

Скрипт:

1. применяет миграции Alembic;
2. при необходимости собирает frontend;
3. запускает uvicorn на `http://127.0.0.1:8000`;
4. открывает браузер после успешного health-check.

Полезные параметры:

```powershell
.\start.ps1 -Build          # принудительно пересобрать frontend
.\start.ps1 -Port 8010      # другой порт
.\start.ps1 -NoBrowser      # не открывать браузер
```

### Вариант 2. Backend и frontend отдельно

Backend:

```powershell
cd backend
python -m uv sync
Copy-Item .env.example .env
# укажите TRADEALMANAC_API_KEY в .env
python -m uv run alembic upgrade head
python -m uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Frontend:

```powershell
cd frontend
npm ci
npm start
```

Приложение: <http://localhost:4200>. Dev-сервер проксирует `/api` на
`http://127.0.0.1:8000`.

### Демо-данные

Seed создаёт портфель, SBER, ОФЗ 26238, операции, котировки, доходы и snapshot
без обращений к сети:

```powershell
cd backend
python -m uv run alembic upgrade head
python -m uv run python -m app.scripts.seed_demo
```

Повторный запуск идемпотентен.

## Конфигурация

Настройки читаются из переменных окружения и `backend/.env`. Шаблон —
[`backend/.env.example`](../backend/.env.example). `.env` в git не попадает.

Ключевые переменные:

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `DATABASE_URL` | URL SQLite-базы | `sqlite:///./data/investments.db` |
| `DATA_DIR` | Каталог данных | `./data` |
| `BACKUP_DIR` | Каталог резервных копий | `./data/backups` |
| `MOEX_BASE_URL` | Базовый URL MOEX ISS | `https://iss.moex.com/iss` |
| `MOEX_TIMEOUT_SECONDS` | Таймаут MOEX | `10` |
| `MOEX_RETRIES` | Повторы MOEX | `3` |
| `TRADEALMANAC_BASE_URL` | Базовый URL TradeAlmanac | `https://tradealmanac.com/api/public/v1` |
| `TRADEALMANAC_API_KEY` | Ключ TradeAlmanac для дивидендов | — |
| `TRADEALMANAC_TIMEOUT_SECONDS` | Таймаут TradeAlmanac | `10` |
| `TRADEALMANAC_RETRIES` | Повторы TradeAlmanac | `2` |
| `QUOTE_REFRESH_ENABLED` | Master switch автообновления котировок | `true` |
| `QUOTE_REFRESH_HOUR` / `_MINUTE` | Время ежедневного refresh | `19:05` |
| `TIMEZONE` | Таймзона дат и расписания | `Europe/Moscow` |

## Правила расчётов

- Деньги хранятся в копейках, цены — в миллионных долях рубля; `float` не
  используется.
- Средняя цена покупки — средневзвешенная.
- При продаже средняя цена не меняется, списывается пропорциональная часть
  себестоимости и номинала.
- Стоимость акции: `количество × последняя цена`.
- Стоимость облигации: `количество × номинал × цена% / 100`.
- Номинал облигации уменьшается по графику амортизации MOEX.
- Комиссии, налоги и НДФЛ не учитываются; суммы дохода — gross.
- Реализованная прибыль, FIFO, XIRR и TWR не рассчитываются.

## Доходы и дивиденды

### Купоны

- Ожидаемые купоны создаются из `bondization` MOEX.
- Сумма ожидаемого купона рассчитывается от текущего количества бумаг.
- Пользователь подтверждает выплату через `mark-paid`, после чего сумма и
  количество сохраняются как фактические.

### Дивиденды

С 2026 года публичный MOEX ISS больше не отдаёт дивиденды без подписки:
`/iss/securities/{secid}/dividends.json` возвращает карточку бумаги без таблицы
`dividends`. Поэтому выплаченные дивиденды загружаются из TradeAlmanac через
официальную библиотеку `tradealmanac`.

Правила:

- берутся только события со статусом `paid`;
- количество бумаг восстанавливается replay-ем операций **на дату закрытия
  реестра** (`record_date`);
- сумма = количество × дивиденд на одну бумагу;
- `payment_date` используется как дата выплаты, если он есть; иначе дата
  выплаты равна дате реестра;
- повторная синхронизация идемпотентна;
- ручные дивиденды за ту же дату не перезаписываются и не дублируются.

Запуск:

- в UI: кнопка **«Обновить дивиденды»** на странице «Доходы»;
- через API: `POST /api/income/dividends/sync` или
  `POST /api/income/dividends/sync?asset_id=1`.

Без `TRADEALMANAC_API_KEY` endpoint отвечает
`503 DIVIDEND_SOURCE_NOT_CONFIGURED`.

### Ожидаемые (ручные) дивиденды

Прогноз задаётся на год одним bulk-запросом. Для каждой акции хранится одна
запись `EXPECTED / DIVIDEND / MANUAL` с ключом
`manual:expected-dividend:{asset_id}:{year}`; сумма на единицу задаётся в рублях
(до 6 знаков), дата выплаты по умолчанию — 31 декабря года, дата реестра — по
умолчанию дата выплаты. Итог считается от количества на дату реестра:
`amount_per_unit × quantity`. Если дивиденд за этот год уже выплачен (`PAID`),
прогноз удаляется и не перезаписывается, а причина возвращается в `warnings`.
Повторный запрос обновляет существующую запись. Год закреплён в ключе: PATCH
`pay_date` и `mark-paid` не могут увести дату в другой год.

```http
POST /api/income/expected-dividends
{"year": 2026, "items": [{"asset_id": 2, "amount_per_unit": "30.42"}]}
```

Подробный сценарий, расчёт количества на дату реестра и ограничения —
[`EXPECTED_DIVIDENDS.md`](EXPECTED_DIVIDENDS.md).

## Модель данных

| Таблица | Назначение |
|---|---|
| `portfolio` | Единственный портфель |
| `asset` | Акции и облигации, площадка, номинал, лот |
| `operation` | Покупки и продажи |
| `income` | Ожидаемые купоны и фактические дивиденды/купоны |
| `quote` | Кэш дневных котировок |
| `bond_amortization` | График амортизации облигаций |
| `portfolio_snapshot` | Ежедневная стоимость и доход |
| `broker_asset_alias` | Соответствие кода брокера и локального актива |
| `app_setting` | Настройки обновления и дашборда |

Позиции и итоги не дублируются в отдельных таблицах: они рассчитываются из
операций, котировок и доходов.

## API

Основные группы:

| Группа | Префикс |
|---|---|
| Health | `GET /api/health` |
| Портфель | `GET/PATCH /api/portfolio` |
| Активы | `GET/POST /api/assets`, `GET /api/assets/search`, `POST /api/assets/{id}/refresh` |
| Операции | `GET/POST /api/operations`, `PATCH/DELETE /api/operations/{id}` |
| Позиции | `GET /api/positions` |
| Доходы | `GET/POST /api/income`, `PATCH/DELETE /api/income/{id}`, `POST /api/income/{id}/mark-paid`, `POST /api/income/dividends/sync`, `POST /api/income/expected-dividends` |
| Котировки | `GET /api/quotes/{id}/history`, `POST /api/quotes/refresh`, `POST /api/quotes/manual` |
| Дашборд | `GET /api/dashboard`, `GET /api/dashboard/income-by-year?mode=all\|paid\|expected`, `GET /api/snapshots` |
| Настройки | `GET/PATCH /api/settings` |
| Импорт отчётов | `POST /api/imports/broker/preview`, `POST /api/imports/broker/commit` |
| Backup/export | `POST /api/backup`, `GET /api/export?format=json\|csv` |

Полные контракты:

- Swagger UI: <http://127.0.0.1:8000/docs>
- OpenAPI JSON: <http://127.0.0.1:8000/openapi.json>
- Frontend-типы генерируются через `npm run api:types`.

## Тестирование

Backend:

```powershell
cd backend
python -m uv run pytest
python -m uv run ruff check .
python -m uv run ruff format --check .
```

Frontend:

```powershell
cd frontend
$env:CHROME_BIN = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
npm run test:ci
npm run build
```

Тесты backend не ходят в реальную сеть: MOEX и TradeAlmanac-клиенты замоканы,
парсинг проверяется на обезличенных фикстурах. Frontend-тесты используют
`HttpTestingController`. Текущее состояние: **851 backend**, **327 frontend**;
`ruff` и `npm run build` чистые.

Все проверки одной командой из корня репозитория:

```powershell
.\verify.ps1                 # backend + frontend
.\verify.ps1 -BackendOnly    # ruff + pytest
.\verify.ps1 -FrontendOnly   # test:ci + build
```

`verify.ps1` сам подбирает `CHROME_BIN` (Edge/Chrome), не трогает реальную БД
и не коммитит изменения. Для быстрой проверки без тестов/сборки есть
`-SkipTests` и `-SkipBuild`.

## Документация

| Документ | О чём |
|---|---|
| [`PLAN.md`](../PLAN.md) | Исходный продуктовый план и границы MVP |
| [`BROKER_IMPORT.md`](BROKER_IMPORT.md) | Импорт сделок из отчёта Т-Банка: UI, API, CLI, ограничения |
| [`BROKER_IMPORT_PLAN.md`](BROKER_IMPORT_PLAN.md) | План и принятые решения по импорту брокерских отчётов |
| [`BROKER_IMPORT_PROGRESS.md`](BROKER_IMPORT_PROGRESS.md) | Прогресс импорта, review-отчёты и известные долги |
| [`EXPECTED_DIVIDENDS.md`](EXPECTED_DIVIDENDS.md) | Ручные ожидаемые дивиденды: UI, API, расчёт и ограничения |
| [`EXPECTED_DIVIDENDS_PROGRESS.md`](EXPECTED_DIVIDENDS_PROGRESS.md) | Ожидаемые дивиденды Phase 7A/7B: контракт, review, проверки |
| [`INCOME_BY_YEAR_CHART.md`](INCOME_BY_YEAR_CHART.md) | График дивидендов и купонов по годам: режимы, расчёт, API |
| [`INCOME_BY_YEAR_8A.md`](reviews/INCOME_BY_YEAR_8A.md) | Review Phase 8A: доходы по годам, правила года и двойного счёта |
| [`INCOME_BY_YEAR_8B.md`](reviews/INCOME_BY_YEAR_8B.md) | Review Phase 8B: frontend-график доходов по годам, режимы и a11y |
| [`BROKER_IMPORT_FINAL.md`](reviews/BROKER_IMPORT_FINAL.md) | Финальный review фичи и закрытие Required |
| [`BROKER_IMPORT_PHASE6*.md`](reviews/BROKER_IMPORT_PHASE6A.md) | Review Phase 6a/6b/UI/6c: adjustments, РЕПО/СПБ, фонды, реальный импорт |
| [`BACKEND_PLAN.md`](BACKEND_PLAN.md) | Детальный backend-план, модели, API, расчёты |
| [`BACKEND_PROGRESS.md`](BACKEND_PROGRESS.md) | История выполнения backend и результаты ревью |
| [`FRONTEND_PLAN.md`](FRONTEND_PLAN.md) | План и чек-листы frontend |
| [`FRONTEND_HANDOFF.md`](FRONTEND_HANDOFF.md) | Контракт API для frontend с примерами |
| [`backend/README.md`](../backend/README.md) | Запуск, конфигурация и endpoint-ы backend |
| [`frontend/README.md`](../frontend/README.md) | Экраны, dev-запуск, тесты и сборка frontend |

## Ограничения

- Один пользователь, один портфель, без авторизации.
- Только RUB; иностранные активы и валюты не поддерживаются.
- Дробные количества не поддерживаются.
- Комиссии, налоги и корпоративные действия (кроме амортизации облигаций) не
  учитываются. Дивидендные прогнозы задаются вручную на год, без автозагрузки
  будущих выплат.
- История графика начинается с первой доступной операции/котировки.
- Для дивидендов нужен ключ TradeAlmanac; лимиты провайдера — 60 запросов в
  минуту и 1000 в сутки на ключ.
- Импорт отчётов поддерживает только Т-Банк и XLSX: фонды, доходы и раздел 2 не
  импортируются; РЕПО/СПБ идут как обычные `BUY/SELL`, корпоративные действия
  закрываются quantity-only `ADJUST_IN/OUT`; `income` не меняется; отката
  импорта нет, нужен backup. Один файл за раз, цепочка — от года открытия
  счёта. Маппинг — только локальные активы; лимиты XLSX — в
  [`BROKER_IMPORT.md`](BROKER_IMPORT.md).
- Приложение слушает только `127.0.0.1` и не предназначено для публикации в
  интернет без добавления авторизации.
