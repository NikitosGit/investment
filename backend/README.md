# Учет инвестиций — backend

Локальный REST API для учета одного инвестиционного портфеля: акции и облигации
РФ, операции покупки/продажи, средневзвешенная цена, котировки MOEX ISS, купоны,
амортизация, дивиденды, импорт брокерских отчётов, дашборд, резервные копии и
экспорт.

- Python 3.12, FastAPI, SQLAlchemy 2 (sync), SQLite (WAL), Alembic, Pydantic v2.
- MOEX ISS через `httpx`, дивиденды TradeAlmanac через официальный пакет `tradealmanac`,
  повторы `tenacity`, планировщик `APScheduler`.
- Импорт XLSX Т-Банка: `openpyxl` + `python-multipart` для multipart-загрузки.
- Деньги хранятся в копейках, цены — в миллионных долях рубля, без `float`.
- Swagger UI: `/docs`, OpenAPI JSON: `/openapi.json`.
- Спецификация: [`../docs/BACKEND_PLAN.md`](../docs/BACKEND_PLAN.md).

## Требования

- Python 3.12
- [uv](https://docs.astral.sh/uv/)

## Установка и запуск

```bash
cd backend
uv sync
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
uv run alembic upgrade head   # создать/обновить схему БД
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Проверка и документация:

```bash
curl http://127.0.0.1:8000/api/health
# Swagger UI: http://127.0.0.1:8000/docs
# OpenAPI:    http://127.0.0.1:8000/openapi.json
```

При первом обращении приложение создает единственный портфель «Мой портфель».
Каталоги `data/` и `data/backups/` создаются автоматически.

## Конфигурация

Настройки читаются из переменных окружения и файла `.env` в каталоге запуска.
Шаблон — [`.env.example`](.env.example).

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `APP_ENV` | Окружение: `local`, `test`, `prod` | `local` |
| `APP_VERSION` | Версия приложения в API и health | `0.1.0` |
| `DATABASE_URL` | URL SQLite-базы | `sqlite:///./data/investments.db` |
| `DATA_DIR` | Каталог данных | `./data` |
| `BACKUP_DIR` | Каталог резервных копий | `./data/backups` |
| `MOEX_BASE_URL` | Базовый URL MOEX ISS | `https://iss.moex.com/iss` |
| `MOEX_TIMEOUT_SECONDS` | Таймаут запроса к MOEX, сек | `10` |
| `MOEX_RETRIES` | Число повторов при сбое MOEX | `3` |
| `MOEX_USER_AGENT` | User-Agent для MOEX | `investment-tracker/0.1` |
| `MOEX_CA_BUNDLE` | Дополнительный корневой CA для TLS MOEX (Russian Trusted Root CA); относительный путь — от `backend/` | `certs/russian_trusted_root_ca.pem` |
| `TRADEALMANAC_BASE_URL` | Базовый URL публичного API TradeAlmanac | `https://tradealmanac.com/api/public/v1` |
| `TRADEALMANAC_API_KEY` | API-ключ TradeAlmanac для дивидендов | — |
| `TRADEALMANAC_TIMEOUT_SECONDS` | Таймаут запроса к TradeAlmanac, сек | `10` |
| `TRADEALMANAC_RETRIES` | Число повторов при сбое TradeAlmanac | `2` |
| `QUOTE_REFRESH_ENABLED` | Master switch автоматического обновления котировок | `true` |
| `QUOTE_REFRESH_HOUR` | Час ежедневного обновления (локальная таймзона) | `19` |
| `QUOTE_REFRESH_MINUTE` | Минута ежедневного обновления | `5` |
| `TIMEZONE` | Таймзона дат и расписания | `Europe/Moscow` |
| `CORS_ORIGINS` | Разрешенные origin через запятую | `http://localhost:4200,http://127.0.0.1:4200` |
| `LOG_LEVEL` | Уровень логирования | `INFO` |

### Автоматическое обновление котировок

`QUOTE_REFRESH_ENABLED` — настройка развертывания с приоритетом:

- `false` — планировщик не создается, автоматические обновления выключены;
  `PATCH /api/settings` с `quote_refresh_enabled=true` вернет `400`.
- `true` — планировщик работает, а сохраненная в БД настройка
  `quote_refresh_enabled` (по умолчанию `true`) включает или выключает плановые
  запуски.

Ручной `POST /api/quotes/refresh` не зависит от этих флагов. Последний refresh
виден в `GET /api/health` (`moex`: `ok`/`error`/`unknown`).

## Демо-данные

```bash
uv run python -m app.scripts.seed_demo
```

Seed не обращается к сети и создает:

- портфель «Мой портфель»;
- SBER: 2 покупки и 1 продажа (15 шт., средняя 110.00);
- ОФЗ 26238: покупка 15 шт. по 95.123%, амортизация 200.00 на единицу;
- 54 ручные котировки: 27 дат × 2 инструмента (еженедельно за полгода и на сегодня);
- фактический дивиденд 200.00, фактический купон 525.00 и 3 ожидаемых купона;
- snapshot портфеля на текущую дату.

Повторный запуск идемпотентен: версия и дата-якорь хранятся в `app_setting`
(`demo_seed_version`, `demo_seed_anchor`), поэтому данные не дублируются и не
сдвигаются по датам. Прерванный запуск можно безопасно повторить.

## Endpoint-ы

- Служебные: `GET /api/health`, `GET /docs`, `GET /openapi.json`.
- Портфель: `GET/PATCH /api/portfolio`.
- Активы: `GET/POST /api/assets`, `GET /api/assets/search?q=`,
  `GET /api/assets/{asset_id}`, `POST /api/assets/{asset_id}/refresh`,
  `DELETE /api/assets/{asset_id}`.
- Операции: `GET/POST /api/operations`, `PATCH/DELETE /api/operations/{operation_id}`.
- Позиции: `GET /api/positions`.
- Доходы: `GET/POST /api/income`, `PATCH/DELETE /api/income/{income_id}`,
  `POST /api/income/{income_id}/mark-paid`,
  `POST /api/income/dividends/sync?asset_id=`,
  `POST /api/income/expected-dividends`.
  Ожидаемые дивиденды задаются bulk-запросом на год: одна запись
  `EXPECTED/DIVIDEND/MANUAL` на акцию, ключ
  `manual:expected-dividend:{asset_id}:{year}`, количество — на дату реестра
  (`record_date`, по умолчанию дата выплаты), а уже выплаченный дивиденд за
  этот год удаляет прогноз и попадает в `skipped` + `warnings`. Год ключа
  нельзя обойти через PATCH `pay_date`/`mark-paid` (другой год → `400`).
  Итог `expected_dividends` отдаётся в income/dashboard totals и не входит в
  `income_paid`/`dividends_paid`. Подробности —
  [`../docs/EXPECTED_DIVIDENDS.md`](../docs/EXPECTED_DIVIDENDS.md) и
  [`../docs/EXPECTED_DIVIDENDS_PROGRESS.md`](../docs/EXPECTED_DIVIDENDS_PROGRESS.md).
  Синхронизация дивидендов использует официальную библиотеку `tradealmanac`
  (метод `dividends_by_ticker`) и считает количество бумаг на дату закрытия
  реестра; ручные дивиденды за ту же дату не перезаписываются. Для работы
  нужен `TRADEALMANAC_API_KEY`. Без ключа endpoint вернет 503
  `DIVIDEND_SOURCE_NOT_CONFIGURED`.
- Котировки: `GET /api/quotes/{asset_id}/history?period=`,
  `POST /api/quotes/refresh`, `POST /api/quotes/manual`.
- Дашборд и история: `GET /api/dashboard?period=1M|3M|1Y|ALL`,
  `GET /api/dashboard/income-by-year?mode=all|paid|expected`,
  `GET /api/snapshots?period=`.
  Доходы по годам: `paid` берёт сохранённые суммы фактических выплат, `expected`
  пересчитывает прогноз по текущему количеству (дивиденд — на дату реестра,
  если она задана), `all` складывает оба режима. Год — календарный год даты
  выплаты, возвращаются только годы с положительной суммой по возрастанию;
  прогноз дивиденда, заменённый фактической выплатой, не дублируется.
  Валюта ответа — валюта портфеля.
- Настройки: `GET/PATCH /api/settings`.
- Импорт отчётов: `POST /api/imports/broker/preview`,
  `POST /api/imports/broker/commit` (multipart; подробности ниже).
- Backup и экспорт: `POST /api/backup`, `GET /api/export?format=json|csv`.

Формат ошибок единый: `{"error": {"code", "message", "details"}}`, деньги и
цены в ответах — строки (`"1234.56"`, `"110.000000"`).

## Импорт брокерского отчёта

Пользовательский сценарий, ограничения и типовые расхождения описаны в
[`../docs/BROKER_IMPORT.md`](../docs/BROKER_IMPORT.md). Точки входа UI: sidebar,
ссылка «Импорт отчёта» в «Портфеле» и карточка в «Настройках». Реальный импорт
2022–2026 выполнен 2026-11-22: **477 операций**, 37 активов, 36 алиасов,
финальные позиции по не-фондам сходятся, `income=0`. Кратко для backend:

### API

```text
POST /api/imports/broker/preview
  multipart: file, asset_map?
POST /api/imports/broker/commit
  multipart: file, asset_map?, allow_skips=false,
             accept_mismatches=false, expected_sha256?
```

- Preview read-only: парсит XLSX, строит план сделок и корректировок, резолвит
  активы, сверяет остатки 3.1 по ISIN и возвращает `sha256`, счётчики, сделки,
  активы, `adjustments`, цепочку, issues,
  `chain_ok`/`can_commit`/`requires_confirmation`.
- Commit проверяет `expected_sha256`, заново строит preview и пишет всё одной
  транзакцией через `commit_import`. Повторный импорт — идемпотентный no-op.
- `asset_map` — JSON `{"CODE": asset_id}` до 10 КБ/1000 записей; проверяется до
  чтения файла. `allow_skips` пропускает parser/deal-ошибки, ошибки
  корректировок, `UNRESOLVED`, отсутствие MOEX-клиента, сбой создания актива и
  сбой bondization: затронутые сделки не импортируются, причина попадает в
  `warnings`. `accept_mismatches` подтверждает расхождения цепочки и фондовые
  `UNSUPPORTED`. `OVERSOLD` требует оба флага.
- **Adjustments:** расхождения 3.1 закрываются `ADJUST_IN/ADJUST_OUT`
  (`price_micro=1`, `trade_date=period_from` для IN и `period_to` для OUT).
  Меняется только количество, cost/face basis не пересчитывается; полное
  закрытие обнуляет базис. Идемпотентность —
  `broker:adjust:{broker}:{period_to}:{isin}:{direction}`.
- **Фонды** (`TQTF`/ПАИ/ETF/БПИФ) — `SKIPPED`, без актива и FUND-типа.
  **РЕПО/ВНБ/СПБ/SPBRU** импортируются как обычные `BUY/SELL`, если код/ISIN
  резолвится; площадка создания берётся из актива/MOEX, исходная — в `note` +
  `VENUE_MAPPED`.
- **`income` не меняется:** раздел 2 не читается, bondization вызывается с
  `include_coupons=False`; создаются/обновляются только амортизации, не купоны.
- Загрузка: только `.xlsx`, до 20 МБ; ZIP проверяется до `openpyxl` (до 200 МБ
  распакованных, не более 10 000 частей). Дополнительно: лист ≤ 10 000 строк и
  256 колонок, merged ≤ 20 000 диапазонов и 5 000 000 клеток, XML листа ≤ 32 МБ;
  иначе безопасная ошибка без обхода клеток. Ошибки — `400/409/413/422/502` с
  кодами `IMPORT_*`; parser-коды `SHEET_NOT_FOUND`/`SECTION_NOT_FOUND`/
  `HEADER_NOT_FOUND`/`PERIOD_NOT_FOUND`/`ROW_INVALID` отдаются как `422`,
  `SHEET_TOO_LARGE` — как `400`.

### CLI

```bash
uv run python -m app.scripts.import_broker_report <file> --preview
uv run python -m app.scripts.import_broker_report <file> --commit \
  --asset-map '{"NVTK": 12}' --allow-skips --accept-mismatches \
  --expected-sha256 <hex> --json
```

Режим по умолчанию — preview. Exit codes: `0` — готово/успех (есть сделки или
корректировки), `2` — preview не готов или писать нечего, `1` — ошибка.
`--json` печатает машиночитаемый результат, ошибки идут в stderr.

### Сброс базы

```bash
uv run alembic upgrade head
uv run python -m app.scripts.reset_portfolio --yes
```

Скрипт всегда создаёт backup через `backup_service`, затем удаляет `operation`,
`income`, `quote`, `bond_amortization`, `portfolio_snapshot`,
`broker_asset_alias` и `asset`; портфель и пользовательские настройки
сохраняются. Без `--yes` данные не удаляются. Требуется мигрированная схема.

### Ограничения импорта

- Только Т-Банк, XLSX, один файл за раз; раздел 1.1 — источник сделок,
  3.1/4.1 — для сверки и маппинга.
- Не импортируются раздел 2 (купоны/дивиденды), 1.2/1.3, фонды
  (`TQTF`/ПАИ/ETF/БПИФ), комиссии и НКД. Фонды не получают FUND-тип; их остатки
  в 3.1 остаются `UNSUPPORTED`. Импорт не создаёт и не обновляет `income`.
- РЕПО/ВНБ/СПБ/`SPBRU` — обычные `BUY/SELL` при резолве кода/ISIN, не отдельный
  тип операции. Корпоративные действия/сплиты/переводы закрываются
  `ADJUST_IN/OUT` и меняют только количество, не cost basis.
- Маппинг неизвестных кодов — только по локальным активам; MOEX-поиск/создание
  из маппинга — после merge.
- Нет отката партии: идемпотентность по `external_id`, для пересбора — backup и
  `reset_portfolio`.
- Входящие остатки автоматически не создаются; цепочка начинается с года
  открытия счёта.
- После импорта котировки нужно догрузить отдельно: `POST /api/quotes/refresh`.

## Backup и экспорт

```bash
uv run python -m app.scripts.backup
```

или `POST /api/backup`. Резервная копия создается через SQLite backup API
(WAL-safe), поэтому файл `.db` в `data/backups/` — канонический и пригодный для
восстановления. Источник открывается read-only и проверяется на наличие схемы.
Backup-файлы не отдаются по HTTP; API возвращает только путь.

`GET /api/export?format=json` — человекочитаемая API-проекция (портфель, активы,
операции, доходы, котировки, амортизация, snapshots, настройки). Это не
lossless-формат восстановления. `format=csv` возвращает ZIP с `positions.csv`,
`operations.csv` и `income.csv` (UTF-8 BOM, CRLF, защита от формул).

## Тесты, линтер, покрытие

```bash
uv run pytest
uv run pytest --cov=app --cov-report=term-missing
uv run ruff check .
uv run ruff format --check .
```

Тесты не используют сеть: ответы MOEX подменяются `respx` и фикстурами,
брокерский парсер проверяется на обезличенном XLSX. Текущее состояние:
**851 passed**. Если
`uv` не в `PATH`, используйте `python -m uv run ...` для любой команды. Все
проверки (ruff, pytest, frontend tests/build) запускаются из корня через
`.\verify.ps1`.

## Передача frontend

- Base URL: `http://127.0.0.1:8000/api`.
- Swagger UI: `http://127.0.0.1:8000/docs`.
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`.
- CORS: `http://localhost:4200` (и `127.0.0.1:4200`) по умолчанию.
- Авторизации нет; сервис рассчитан на локальный запуск (`127.0.0.1`).
- Все деньги/цены — строки; даты — `YYYY-MM-DD`; ошибки — `error.code`.
- Демо-данные позволяют разрабатывать UI без MOEX.

Пример генерации TypeScript-типов:

```bash
npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/app/api/schema.ts
```

## Диагностика

- **`uv` не найден в PATH** — запускайте команды через `python -m uv ...`.
- **Таблицы не созданы / health предупреждает о БД** — выполните
  `uv run alembic upgrade head`.
- **MOEX недоступен** — приложение продолжает работать на кэше котировок;
  `GET /api/health` покажет `moex=error` или `unknown`, плановый/ручной refresh
  можно повторить позже. Демо-данные работают полностью офлайн.
- **MOEX возвращает `CERTIFICATE_VERIFY_FAILED` (self-signed certificate in
  certificate chain), хотя сеть доступна** — `iss.moex.com` использует цепочку
  `Russian Trusted Root CA` → `Russian Trusted Sub CA`, которой нет ни в
  `certifi`, ни в Windows trust store. Не отключайте проверку TLS
  (`verify=False`, `curl -k`, `NODE_TLS_REJECT_UNAUTHORIZED=0`): корневой
  сертификат уже лежит в [`certs/russian_trusted_root_ca.pem`](certs/russian_trusted_root_ca.pem)
  и подключается настройкой `MOEX_CA_BUNDLE` поверх `certifi`. Если файла нет,
  клиент не падает и использует только `certifi`.
  Проверить, что контекст собирается:
  `uv run python -c "from app.core.config import Settings; from app.providers.moex.client import build_ssl_context; print(build_ssl_context(Settings().moex_ca_bundle) is not None)"`.
  Обновление: скачайте официальный PEM
  `https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt`, замените
  файл, сверьте отпечаток SHA-256
  `D2:6D:2D:02:31:B7:C3:9F:92:CC:73:85:12:BA:54:10:35:19:E4:40:5D:68:B5:BD:70:3E:97:88:CA:8E:CF:31`
  и перезапустите приложение. Подробности — в [`certs/README.md`](certs/README.md).
- **Сбросить демо-базу** — остановите сервер, при необходимости сохраните копию,
  удалите `data/investments.db` (и `-wal`/`-shm`, если есть), затем выполните
  `uv run alembic upgrade head` и `uv run python -m app.scripts.seed_demo`.
  В PowerShell: `Remove-Item data/investments.db*`.
- **Сбросить данные портфеля перед импортом отчёта** — используйте
  `uv run python -m app.scripts.reset_portfolio --yes`: он создаст backup и
  сохранит портфель/настройки. Не удаляйте БД вручную, если нужна история
  импорта.

## Статус реализации

| Этап | Статус |
|---|---|
| 0. Каркас, конфигурация, логирование, health | ✅ готово |
| 1. Модели, миграции | ✅ готово |
| 2. MOEX client | ✅ готово |
| 3. Активы | ✅ готово |
| 4. Операции и позиции | ✅ готово |
| 5. Доходы | ✅ готово |
| 6. Котировки и планировщик | ✅ готово |
| 7. Дашборд и snapshots | ✅ готово |
| 8. Настройки, backup, export | ✅ готово |
| 9. Тесты, OpenAPI, README, seed demo | ✅ готово |
| 10. Импорт брокерских отчётов | ✅ готово |
| 11. Phase 6: adjustments, РЕПО/СПБ, фонды | ✅ готово |
| 12. Phase 7: ручные ожидаемые дивиденды | ✅ готово (7A backend + 7B UI) |
| 13. Phase 8: доходы по годам (stacked bar) | ✅ готово (8A backend + 8B UI) |
