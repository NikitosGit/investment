# Прогресс: импорт истории сделок из брокерского отчёта

- **План:** [`BROKER_IMPORT_PLAN.md`](BROKER_IMPORT_PLAN.md)
- **Ветка:** `feature/broker-import`
- **Начало:** 2026-11-17
- **Правило:** после каждого этапа — независимый code review; замечания возвращаются на доработку до PASS.

## Сводка этапов

| Этап | Статус | Review | Коммит | Заметки |
|---|---|---|---|---|
| 0. Безопасность, фикстура, зависимости, reset | ✅ выполнен | PASS | — | Фикстура 658×88, reset с backup |
| 1. Парсер 1.1/3.1/4.1 | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_STAGE_1.md) | `52c9d37` | 167 сделок, 42 остатка, 43 актива, 73 теста; Required, совместимость и лимиты закрыты |
| 2. Модель, миграция, import service | ✅ выполнен | [2a: PASS](reviews/BROKER_IMPORT_STAGE_2A.md); [2b: PASS](reviews/BROKER_IMPORT_STAGE_2B.md); [2c: PASS](reviews/BROKER_IMPORT_STAGE_2C.md) | `dbd55ce` → `356a2db` → `410959f` → `19ec456` → `0cb7138` → `a70c13e` | Миграция `4f6a9c1d2e3b`; 2b — read-only preview; 2c — commit service и snapshots; 677 passed |
| 3. API, CLI, OpenAPI | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_STAGE_3.md) | `42d284e` → `0e3d5e0` | Preview/commit + CLI; R1 и ключевые Optional закрыты; 726 passed |
| 4. Frontend `/import` | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_STAGE_4.md) | `d392be2` → `fadfbaf` → `d104723` → `70ebb9a` → `6f6c080` | Экран, preview/commit, маппинг; frontend 290, backend 732; R1–R5 закрыты |
| 5a. Интеграция и приёмка | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_STAGE_5A.md) | `6a2a03b` | Приёмка цепочки 2025: 160/7, 36 OK / 3 UNSUPPORTED / 2 CORPORATE_ACTION; 737 passed; Critical/Required нет |
| 5b. Документация, verify, чистка | ✅ выполнен | docs-only | `01a81ad` | `BROKER_IMPORT.md`, README, `verify.ps1`, review-файлы; код фичи не менялся |
| Финальный review | ✅ PASS | [FINAL](reviews/BROKER_IMPORT_FINAL.md) | `01a81ad` → `32abd26` → `576457f` → `fb14e8b` → `45836a0` | Critical/Required нет; R1–R5 закрыты; 744/292 зелёные |
| 6a. Adjustment-операции | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_PHASE6A.md) | `8b85b35` → `c6f9791` | ADJUST_IN/OUT, cost/face basis, DELETE guard; 769 passed |
| 6b. Сверка с 3.1 | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_PHASE6B.md) | `544aff8` → `c0674ee` | R1–R5 закрыты; 780 passed, `alembic check` чист; Optional не блокируют |
| 6b UI. Корректировки в UI | ✅ выполнен | [PASS](reviews/BROKER_IMPORT_PHASE6B_UI.md) | `9d3edb0` → `1b623f2` | Счётчики/вкладка, read-only ADJUST; frontend 297 |
| Phase 6 final | ✅ PASS | [FINAL](reviews/BROKER_IMPORT_PHASE6_FINAL.md) | `1fbfabf` → `0c0f7f4` + `e799f46` | 4 Required закрыты: A2 `None` strict, full-history с MoexNotFound/MoexParseError, контракт `closed`/`final_quantity`; backend 788, frontend 298, schema diff 0 |
| Реальный импорт 2022–2026 | ✅ выполнен 2026-11-22 | — | — | 477 операций, 37 активов, 36 alias; 0 diff по не-фондам; backup integrity ok |

## Журнал

### Этап 0. Безопасность, фикстура, зависимости, reset

- [x] `.gitignore` для брокерских отчётов
- [x] Обезличенная фикстура `backend/tests/fixtures/broker/tbank_2025_sanitized.xlsx`
- [x] `openpyxl`, `python-multipart` в зависимостях
- [x] `app/scripts/reset_portfolio.py` с backup и `--yes`
- [x] Тесты reset
- [x] `ruff`, `pytest`
- [x] Code review — [PASS](reviews/BROKER_IMPORT_STAGE_0.md)
- [x] Замечания исправлены (`*.xlsx` в `.gitignore`, проверки фикстуры/PII, backup по bind сессии, тест rollback)

**Review 2026-11-17:** первичное ревью `f34d68e` — `PASS WITH FIXES`. Critical нет; реальный отчёт/PII в коммит не попали. Required: расширить `.gitignore` до `*.xlsx` с отрицанием фикстур; усилить `test_broker_fixture.py` (колонки/разделы/счётчики 1.1 и проверка `docProps/app.xml` на `Company`/`Manager`). Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_0.md`](reviews/BROKER_IMPORT_STAGE_0.md).

**Re-review `a457320` (2026-11-17):** `PASS`. Все Required закрыты и проверены: `git check-ignore` для `report.xlsx`/`broker_report_2025.xlsx`/`Т-Банк отчёт 2025.xlsx` (фикстура не игнорируется), 658×88 + 8083 merged + разделы + 167 сделок/164-3/площадки/33 бумаги/суммы, PII в `app.xml` и всех `xl/**` XML, единственная строка `Инвестор:` — A5-плейсхолдер, backup по `session.get_bind()`, тест rollback. Прогоны: targeted 14 passed, весь backend suite 550 passed, `ruff` чисто. Остались Optional: raw SQL `broker_asset_alias` до этапа 2, обновление alias-тестов после миграции, сузить catch `AppError`, литеральная фамилия в тест-маркере, нет описания санитизации.

### Этап 1. Парсер

- [x] Контракт `ParsedReport` и модели
- [x] `XlsxGrid` с merged-ячейками
- [x] Парсер 1.1
- [x] Парсер 3.1/4.1
- [x] Счётчики 1.2/1.3/2 без импорта (1.2/1.3 — предупреждение)
- [x] Golden-тесты на фикстуре
- [x] `ruff`, `pytest`
- [x] Code review — [PASS](reviews/BROKER_IMPORT_STAGE_1.md)
- [x] Замечания исправлены

Пакет `backend/app/providers/broker/`: `models.py` (контракт), `errors.py`, `grid.py`,
`headers.py` (канонические заголовки и алиасы), `tbank.py`.
Тесты: `backend/tests/test_broker_parser.py` — 73 passed. Фактические числа фикстуры:
167 сделок (164/3), площадки `TQBR 133 / TQOB 26 / TQTF 6 / TQCB 1 / None 1`, 33
комбинации code+board, сумма `290938.83`, количество `10182`, 1.2 — 6, 1.3 — 0,
раздел 2 — 266 операций. В 3.1 **42** строки остатков (в задаче ожидалось 43),
в 4.1 **43** строки активов (ожидалось 49; в диапазоне также 3 футера и 3
повторных заголовка). Ошибки строк собираются в `issues` с кодом `ROW_INVALID`,
`TQTF` и РЕПО не отбрасываются на этапе парсера.

**Review 2026-11-17 (`8aef777`):** `PASS WITH FIXES`. Critical нет; контракт для этапа 2 пригоден, на фикстуре парсер даёт 167 сделок (164/3), 42 остатка, 43 актива, сумму `290938.83`, количество `10182`, площадки `TQBR 133 / TQOB 26 / TQTF 6 / TQCB 1 / None 1`, валюты `RUB 140 / PERCENT 27`; `trade_number` уникален 167/167. Отклонения от плана подтверждены по xlsx: 3.1 = 492–534 минус футер 513 → 42; 4.1 = 549–597 минус 3 футера (557/575/594) и 3 повторных заголовка (558/576/595) → 43. Сделка с `board=None` — строка 38 (`ВНБ`, `RFP`, ISIN `RU000A0DKVS5`) — сохранена. `ruff` чисто, 571 backend-тест зелёный. Required: (1) `_parse_decimal` пропускает `NaN` → `decimal.InvalidOperation` роняет весь разбор; (2) `_parse_broker` молча возвращает «Т-Банк» для неизвестного брокера; (3) комиссии не читаются, `note` всегда `None` (план §6.1); (4) «Валюта расчетов» игнорируется, суммы всегда RUB; (5) в 3.1 не обязательны заголовки `Код актива`/`ISIN` → сверка цепочки может молча деградировать; (6) `_count_rows` падает `HEADER_NOT_FOUND` на игнорируемом разделе 1.2/1.3 без таблицы. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_1.md`](reviews/BROKER_IMPORT_STAGE_1.md).

**Исправления по review:** закрыты все 6 Required: `NaN`/`Infinity`/пустые/битые числа → `ROW_INVALID` без падения; неизвестный брокер сохраняется как в отчёте + warning `BROKER_UNKNOWN`; комиссии брокера/биржи/клиринга читаются в `ParsedCommission` и попадают в `note` (≤ 500); добавлена `settlement_currency` с warning для не-RUB; в 3.1 обязательны заголовки и значения `Код актива`/`ISIN`, пустые движения = 0; пустая таблица 1.2/1.3/2 → 0 + `SECTION_EMPTY`. Из Optional: `headers.py` с нормализацией и алиасами, типизированные `ReportCounts`/`IssueCode`/`Section`, `trade_time: datetime.time | None`, расширенные обязательные заголовки 1.1 и тесты на `ВНБ/RFP`, PERCENT, дубли ISIN и пустые движения.

**Re-review `0026a1a` (2026-11-17):** `PASS`. Все 6 Required закрыты и проверены: `NaN`/`Infinity`/`abc` в цене и сумме → `ROW_INVALID` (14 кейсов), неизвестный брокер → исходное имя + `BROKER_UNKNOWN` без подмены на «Т-Банк», комиссии трёх видов в `ParsedCommission` + `note` (166/167 сделок, max 100), `settlement_currency` + warning для не-RUB, обязательные заголовки `Код актива`/`ISIN` в 3.1 и пустые движения = 0, пустые 1.2/1.3 → `SECTION_EMPTY` без падения. Фикстура не изменилась: 167/42/43, сумма `290938.83`, одна warning `UNEXECUTED_DEALS`. Прогоны: parser+fixture 56 passed (50 + 6), весь backend 600 passed, `ruff` чисто. Остались Optional: вернуть маркер `тинькофф` для старых отчётов цепочки; не делать ISIN в строке 3.1 обязательным (сохранять строку с `isin=None` + issue); битая комиссия/время не должны отбрасывать сделку; `Гербовый сбор` не читается (в фикстуре пуст); лимит 500 в `note` без префикса; нулевые комиссии в `commissions`; `report.broker` для неизвестного брокера — юридическая строка. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_1.md`](reviews/BROKER_IMPORT_STAGE_1.md).

**Совместимость цепочки (`Stage 1: parser compatibility polish`):** добавлены старые бренды Тинькофф (`Тинькофф`, `Тинькофф Банк`, `Tinkoff`, `TCS`) с границами токенов и поле `broker_raw` с исходной юридической строкой; в 3.1 строка с пустым кодом или ISIN сохраняется с `BALANCE_IDENTITY_MISSING` (пропускается только строка без обоих); битые комиссия и время дают warning (`COMMISSION_INVALID`/`TRADE_TIME_INVALID`) и не теряют сделку; `workbook.close()` вызывается в `finally`; `note` обрезается по границе слова и заканчивается `…`.

**Re-review `52c9d37` (2026-11-17):** `PASS`. Проверен только коммит совместимости: бренды `Тинькофф`/`Tinkoff`/`TCS` нормализуются без ложных срабатываний (`Небанк ТБанковский`/`BCS`/`ТКС` → `BROKER_UNKNOWN`), `broker_raw` сохраняет исходную строку; 3.1 с пустым code или ISIN сохраняется с `BALANCE_IDENTITY_MISSING`, без обоих — пропуск; битые комиссия/время дают warning и не теряют сделку; `workbook.close()` в `finally`; `note` 501 → 500 с `…`. Фикстура: 167/42/43, сумма `290938.83`, одна warning `UNEXECUTED_DEALS`, 166 `note` (max 100). Прогоны: parser+fixture 67 passed (61 + 6), весь backend 611 passed, `ruff` чисто. Остались Optional: `Гербовый сбор` не читается (в фикстуре пуст), нулевые комиссии в `commissions`, `report.broker`/`broker_raw` для неизвестного брокера — юридическая строка, `code=""` у частичной идентичности 3.1, внутренние `code`/`isin` в сообщении, `_parse_time` без миллисекунд, приватный `_truncate_note` в тесте; из старого — 4.1 обязателен, `code` без uppercase, два helper'а, offline-тест. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_1.md`](reviews/BROKER_IMPORT_STAGE_1.md).

**Лимиты и PII (`Stage 5: harden parser input limits`):** PII-литерал убран из HEAD — проверка идёт по SHA-256 токенов всех `xl/**` и `docProps/*` XML (включая `sharedStrings.xml` при наличии и `app.xml` Company/Manager); исходное значение в репозитории не хранится. `XlsxGrid` до `load_workbook` проверяет `dimension` каждого листа (≤ 10 000 строк, ≤ 256 колонок) и потоково считает merged-диапазоны (≤ 20 000 диапазонов, ≤ 5 000 000 клеток, XML ≤ 32 МБ); после загрузки те же лимиты проверяются по реальным `max_row`/`max_column` и площади merged до построения индекса. Ошибки `SHEET_TOO_LARGE` без путей и stack trace. Тесты: forged `A1:XFD1048576`, лист с реальной 300-й колонкой при лживом `dimension`, огромный `A1:ZZ100000`, нормальная фикстура.

**Пустые строки (`Stage 5: ignore empty report rows`):** футеры с числовым итогом (`1 из 13.0`) распознаются как футеры, а строки без ключевых ячеек 1.1 (номер/дата/вид/код/количество/цена/сумма) и без имени/кода/ISIN/чисел в 3.1/4.1 пропускаются без issue; частично заполненные строки по-прежнему валидируются. Проверка на локальных реальных отчётах (не коммитятся): 2022 — 0 issues (43 сделки), 2023 — 0 (46), 2024 — 0 (130), 2025 — 1 warning `UNEXECUTED_DEALS` (167), 2026 — 0 (175). Фикстура 2025: 167 сделок, 1 warning.

### Этап 2. Модель и импорт

**2a. Модель, миграция, транзакционная поддержка — выполнено, PASS**

- [x] `OperationSource {MANUAL, BROKER}`, `operation.external_id` (unique `uq_operation_external_id`) и `operation.source`
- [x] Модель и таблица `broker_asset_alias`: unique(`broker`, `code`), FK `asset.id` `ON DELETE CASCADE`, индекс `asset_id`, `created_at`
- [x] Миграция `4f6a9c1d2e3b` после `690d3381668c`: SQLite batch-операции, `server_default='MANUAL'` для существующих строк
- [x] `asset_service.create_from_moex` / `refresh_asset` с keyword-only `commit: bool = True`; при `commit=False` только `flush` + bond-график, без rollback/commit вызывающего
- [x] `delete_asset` удаляет alias только своего актива; reset больше не использует inspector-shim и удаляет alias моделью
- [x] `OperationResponse.source`; `external_id` наружу не отдаётся (регрессия в API-тестах)
- [x] Тесты: модель, миграция с backfill и CHECK/unique/FK/index, `commit=False` + caller commit/rollback, ошибка без rollback, refresh, reset alias
- [x] `alembic upgrade head` / `downgrade -1` / `upgrade head` / `alembic check` на временной БД
- [x] `ruff check`, `ruff format --check`, весь backend `pytest` — 625 passed
- [x] Review 2a — [PASS WITH FIXES](reviews/BROKER_IMPORT_STAGE_2A.md)
- [x] Required и Optional review 2a исправлены (`Stage 2a: address review findings`)
- [x] Re-review 2a — [PASS](reviews/BROKER_IMPORT_STAGE_2A.md)

**Review 2026-11-18 (`dbd55ce`):** `PASS WITH FIXES`. Critical нет; миграция проверена на временной БД: upgrade/backfill (`source='MANUAL'`), `downgrade -1`/`upgrade head`, CHECK-констрейнты и старые индексы сохраняются после SQLite batch, FK alias `ON DELETE CASCADE`, `alembic check` — «No new upgrade operations detected». `server_default='MANUAL'` совпадает с моделью, unique alias назван явно (`uq_broker_asset_alias_broker_code`), `external_id` наружу не отдаётся, reset удаляет alias моделью без shim, коммит строго в scope 2a (реальный отчёт не отслеживается). Мутационные проверки: безусловный `commit` и удаление `server_default` роняют тесты. Прогоны: 622 passed, `ruff` чисто.
Required (1): `asset_service.py:135-145, 206-224` — при `commit=False` исключение вызывает `session.rollback()` и откатывает незакоммиченную работу вызывающего (воспроизведено: ранее созданный `GAZP` исчезает после ошибки `bondization`); откатывать только при `commit=True` либо использовать SAVEPOINT, добавить тест. Optional: избыточный `ix_operation_external_id` при unique, нет регрессии на отсутствие `external_id` в API, тест миграции не фиксирует CHECK/unique/index, нет позитивного теста «caller commit после `commit=False`», не проверено сохранение alias другого актива, предусловие мигрированной схемы у reset не задокументировано, нет индекса `broker_asset_alias.asset_id`, `compare_server_default` не включён. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_2A.md`](reviews/BROKER_IMPORT_STAGE_2A.md).

**Исправления по review 2a (`Stage 2a: address review findings`):** `rollback()` теперь выполняется только при `commit=True`; при `commit=False` исключение пробрасывается, сессия и незакоммиченная работа вызывающего сохраняются (тесты: caller `GAZP` выживает после ошибки `create_from_moex`/`refresh_asset`, затем caller делает rollback; позитивный путь `commit=False` → caller `commit` → строка видна другому соединению). SAVEPOINT не использован: при pysqlite legacy-транзакциях `RELEASE` внешнего savepoint коммитит данные. Из Optional: убран избыточный `ix_operation_external_id`, добавлен `ix_broker_asset_alias_asset_id`, тест миграции проверяет CHECK/unique/FK/index после batch, добавлена регрессия «`external_id` не отдаётся» в create/list/patch, `delete_asset` проверен на сохранение alias другого актива, docstring и `--help` reset требуют мигрированную схему. Прогоны: 625 passed, `ruff` чисто, `alembic check` чист. Не сделано: `compare_server_default=True` (Optional 8) — вне scope 2a, кандидат на этап 5.

**Re-review `356a2db` (2026-11-18):** `PASS`. Required закрыт и проверен независимо: при `commit=False` ошибка MOEX на `bondization` больше не откатывает незакоммиченный `GAZP` вызывающего (при `commit=True` откат актива и графика сохранён); логика вынесена в `_persist_new_asset`/`_apply_refresh` без скрытых commit/rollback, отказ от SAVEPOINT обоснован pysqlite legacy `RELEASE`. Закрыты Optional 1-7: нет `ix_operation_external_id` в модели/миграции/БД, есть `ix_broker_asset_alias_asset_id`, тест миграции фиксирует CHECK/unique/FK/index после upgrade и downgrade, `external_id` не отдаётся в create/list/patch, alias чужого актива сохраняется, docstring и `--help` reset документируют `alembic upgrade head`. Optional 8 (`compare_server_default`) осознанно отложен до этапа 5. Прогоны re-review: targeted 51 passed, весь backend 625 passed, `ruff` чисто, `alembic upgrade head`/`check`/`downgrade -1`/`upgrade head` — без ошибок. Новых Required/Critical нет. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_2A.md`](reviews/BROKER_IMPORT_STAGE_2A.md).

**2b. Резолв активов и preview — выполнено, PASS**

- [x] Резолв активов и alias (read-only)
- [x] Preview service: `broker_import_models/resolver/chain/preview.py`, фасад `broker_import_service.py`
- [x] Opening/closing проверки цепочки по ISIN + corporate actions
- [x] Идемпотентность в preview: дубли в файле/БД, потенциальный MANUAL-дубль
- [x] Тесты сервиса (`test_broker_import_preview.py`, 29 тестов)
- [x] `ruff check`, `ruff format --check`, весь backend `pytest`
- [x] Code review — [PASS](reviews/BROKER_IMPORT_STAGE_2B.md) (первичный FAIL закрыт в `19ec456`)
- [x] Замечания исправлены (C1, R1-R5)
- [x] Commit service, инвалидация snapshots — этап 2c

Контракт для API этапа 3: `BrokerImportIssue`, `BrokerDealPreview`, `BrokerAssetPreview`,
`BrokerChainRow`, `BrokerImportCounts`, `BrokerImportPreview`; enum'ы `DealStatus`,
`AssetResolution`, `ChainStatus`, `PreviewIssueCode`. Модуль разбит на слои:
`broker_import_models.py` (контракт), `broker_import_resolver.py` (коды/активы/сделки),
`broker_import_chain.py` (остатки и oversell), `broker_import_preview.py` (оркестрация),
`broker_import_service.py` — фасад. `build_preview` работает под `Session.no_autoflush`,
не пишет в БД, не ходит в MOEX и не использует `float`.

Классификация на обезличенной фикстуре 2025: 167 сделок, **159 к импорту**, 7
пропусков (6 `TQTF` + 1 РЕПО `RFP`), 1 `ERROR` (`ENPG`: продажа без входящего
остатка в БД), 0 дублей, 33 актива (30 `WILL_CREATE`, 3 `UNSUPPORTED`). Цепочка:
41 строка по ISIN — 5 `OK`, 32 `MISSING_IN_DB`, 3 `UNSUPPORTED` (NVTK/РЕПО,
SBRB и TMOS/TQTF), 1 `CORPORATE_ACTION` warning (OZON: credited 2, debited 0,
deals 0). `OVERSOLD` на пустой БД больше не выставляется: приоритет у
`MISSING_IN_DB`; `chain_ok=False`, `can_commit=False`, `requires_confirmation=True`;
`issues` — 33 error и 13 warning. `TMOS`/`TMOS@` агрегируются в одну строку;
`SU262xx` не считаются ISIN, если 3.1/4.1 маппят их на другой ISIN. Preview не
меняет операции, активы, доходы и алиасы (проверяются `session.new/dirty`,
`dataclasses.asdict(report)` и запрет сети). Прогоны: targeted 29 passed, весь
backend **654 passed**, `ruff check`/`ruff format --check` чисто (155 файлов).

**Review 2026-11-18 (`410959f`):** `FAIL — CHANGES REQUIRED`. Critical (1): `OZONold → OZON` (разные ISIN) даёт два `MISMATCH`/error и навсегда `can_commit=False` даже при импортированной цепочке 2024 — реальный импорт 2025 заблокирован; §7 плана требует для корпоративных действий warning, а 3.1 уже содержит `credited`/`debited` как evidence. Required (5): (1) oversold-сделка остаётся `IMPORT` и входит в `deals_import` при `can_commit=False` — нет deal-level статуса/issue; (2) `OVERSOLD` проверяется раньше входящего остатка, поэтому `ENPG` на пустой БД диагностирован как oversell, хотя причина — `MISSING_IN_DB` (после засева 5 шт. на 2024-06-01 строка становится `OK`); (3) `TRANSFER` по любому bucket с двумя кодами скрывает недостачу (`can_commit=True` при расчёте 10 vs отчёт 5); (4) контракт не отдаёт `amount_total`/`akd`, `asset_id`/`isin` — PERCENT-сделки и маппинг активов не отобразить; (5) тесты не проверяют заявленный `MISMATCH` OZON, статус oversold-сделки, `PRICE_TYPE_UNSUPPORTED`, валюту расчётов, `UNRESOLVED` и синтетический closing-mismatch. Optional: размер файла 1026 строк, длина `external_id` > 128, пустой отчёт, `trade_time` в oversold, агрегация активов по коду, мёртвая ветка `UNRESOLVED`, кэш `opening_db`, read-only инварианты, контракт для API. Подтверждено: read-only (0 операций/активов/доходов/алиасов, сеть запрещена), 167/160/7, 41 строка цепочки (5 OK / 31 MISSING / 3 UNSUPPORTED / 1 OVERSOLD / 1 MISMATCH), дубли (БД/файл/MANUAL) и alias работают, коммит строго в scope 2b без PII. Прогоны ревью: targeted 18 passed, весь backend — 643 passed, `ruff` чисто. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_2B.md`](reviews/BROKER_IMPORT_STAGE_2B.md).

**Исправления по review 2b (`Stage 2b: address review findings`):** закрыты C1 и R1–R5. Corporate actions считаются по `credited`/`debited`: `report_closing = incoming + credited - debited`, проверка идентичности 3.1 даёт `BALANCE_INCONSISTENT`, `non_deal_net = credited - debited - deals_net`; при совпавшем opening и ненулевом `non_deal_net` — `CORPORATE_ACTION` warning и `requires_confirmation=True` (с предымпортированной цепочкой OZON/OZONOLD оба становятся warning, ENPG — `OK`). Oversold теперь на уровне сделки: симуляция по `(trade_date, trade_time, row_number)`, продажа сверх доступного получает `ERROR` и `INSUFFICIENT_QUANTITY`, не входит в `deals_importable`; при отсутствии входящего остатка сначала `MISSING_IN_DB`, а причина сделки — «нет входящего остатка в БД». Ложный `TRANSFER` убран: агрегат по ISIN либо сходится, либо это `MISMATCH`/error (регрессия на два кода с недостачей 5 шт. → `can_commit=False`). Контракт сделки дополнен `amount_no_akd`/`akd`/`amount_total`/`isin`/`settlement_currency`/`trade_time`, у актива появился `asset_id`. Пустой отчёт даёт `NO_DEALS`, `external_id` ограничен 128 символами с hash-suffix, активы агрегируются по `(code, board)`, `opening_db` кэшируется по `asset.id`; read-only тест проверяет `session.new/dirty` и неизменность `ParsedReport`. Прогоны после исправлений: targeted 29 passed, весь backend **654 passed**, `ruff` чисто (155 файлов).

**Re-review 2026-11-18 (`19ec456`):** `PASS`. C1 и R1-R5 закрыты и проверены независимо: на пустой фикстуре ENPG — `ERROR`/`INSUFFICIENT_QUANTITY` («нет входящего остатка») и строка `MISSING_IN_DB`, OZON — `CORPORATE_ACTION`/warning, OZONOLD — `MISSING_IN_DB`; 159 importable / 7 skipped / 1 error, `can_commit=False`, `requires_confirmation=True`. Синтетически засеянная цепочка 2024 (позиции по входящим остаткам 3.1): 160 importable, 0 error, 36 `OK` / 3 `UNSUPPORTED` / 2 `CORPORATE_ACTION`, `can_commit=True`, `requires_confirmation=True`, `CHAIN_MISMATCH` для OZON нет. Oversell на уровне сделки (`ERROR` + `INSUFFICIENT_QUANTITY`), приоритет `MISSING_IN_DB`, ложный `TRANSFER` убран (регрессия 10 vs 5 → `can_commit=False`), контракт дополнен `amount_total`/`akd`/`isin`/`settlement_currency`/`asset_id`, 29 тестов покрывают OZON/oversell/PRICE_TYPE/валюту/UNRESOLVED/closing; read-only и scope 2b подтверждены. Остались Optional: вернуть тест `broker_key` для «Тинькофф»/слага, `WILL_CREATE` у ENPG на пустой БД при единственной error-сделке, `deals_net` включает oversold-продажу, `can_commit` vs `requires_confirmation` должен gate-ить этап 3, `TRANSFER` без issue-кода. Мутация corporate-action branch роняет 3 теста; targeted 29 passed, весь backend **654 passed**, `ruff` чисто. Полный отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_2B.md`](reviews/BROKER_IMPORT_STAGE_2B.md).

**2c. Commit service — выполнено, PASS (re-review `a70c13e`)**

- [x] `commit_import` в фасаде + `BrokerImportResult`
- [x] `asset_map` в preview/resolver (код → asset_id) и `resolve_manual` для ISIN без 3.1/4.1
- [x] Резолв активов: map → alias → local → MOEX (создание и bondization с `commit=False`)
- [x] Upsert `broker_asset_alias` для importable-кодов, ручной маппинг перезаписывает alias
- [x] Операции `source=BROKER` с `external_id`, `note`, нормализация PERCENT через публичный `operation_service.normalize_price`
- [x] Одна транзакция, валидация `position_service` по каждому asset_id, rollback при ошибке
- [x] Идемпотентность по `external_id`, дубли не вставляются
- [x] `allow_skips` для deal-level `ERROR`; `accept_mismatches` для chain mismatch и corporate action; `OVERSOLD` требует `allow_skips`
- [x] Ошибки `IMPORT_NO_DEALS`, `IMPORT_HAS_ERRORS`, `IMPORT_CHAIN_MISMATCH`, `IMPORT_ASSET_UNRESOLVED`, `IMPORT_MOEX_REQUIRED`, `IMPORT_CONFLICT`
- [x] `snapshot_service.invalidate_from` + пересчёт сегодняшнего snapshot без отката импорта
- [x] Тесты `test_broker_import_commit.py` (14): strict, skips, accept, oversold, идемпотентность, asset_map, override alias, MOEX, PERCENT, rollback, snapshots, income, NO_DEALS
- [x] `ruff check`, `ruff format --check`, весь backend `pytest` — 668 passed
- [x] Code review 2c — [FAIL](reviews/BROKER_IMPORT_STAGE_2C.md) (1 Critical, 2 Required)
- [x] Замечания review 2c исправлены (C1, R1-R3, ключевые Optional) — `a70c13e`
- [x] Повторно: `ruff check`, `ruff format --check`, весь backend `pytest` — 677 passed
- [x] Re-review 2c — [PASS](reviews/BROKER_IMPORT_STAGE_2C.md)

Новый слой: `broker_import_commit.py` (`commit_import`), фасад экспортирует
`commit_import` и `BrokerImportResult`. Повторный commit — успешный no-op
(0 операций/алиасов), а не ошибка; `IMPORT_NO_DEALS` остаётся для отчёта без
importable-сделок. Инвалидация snapshots идёт отдельной транзакцией после
коммита импорта; ошибка snapshot только логируется. API/CLI/frontend не
затронуты.

**Review 2026-11-18 (`0cb7138`):** `FAIL — CHANGES REQUIRED`. Транзакция, гейты по
сделкам, резолв и snapshots в порядке: одна транзакция на данные, `commit=False` для
активов/графика, реальный rollback (мутация убирает `session.rollback()` → падает
`test_failed_asset_in_the_middle_rolls_everything_back`), `OVERSOLD` не проводится одним
`accept_mismatches`, повторный импорт чистого отчёта — no-op. Critical (1): при дубле номера
сделки в файле и `allow_skips=True` в БД пишутся данные **другой** (`ERROR`) строки —
`parsed_by_external_id` строится по `external_id` из всех `deals`, последний выигрывает
(воспроизведено: 7 шт. × 999 ₽ с `broker:tbank:1` вместо строки 10 3 шт. × 100 ₽); лечится
сопоставлением по `row_number`. Required (2): `IMPORT_CONFLICT`/MOEX-ошибки отдают клиенту
сырой текст исключения (`commit.py:157-164, 326-331, 400-406`); повторный commit отчёта с
`CORPORATE_ACTION` без повторного ack даёт `409` вместо no-op, потому что гейты выполняются до
проверки «импортировать нечего». Required (3): мутации показали, что не покрыты валидация
истории через `position_service`, `_ensure_bondization` и порядок `(date, time, row)`. Optional:
устаревший график облигации не обновляется (проверка только по coupon/amortization), мёртвая
ветка `OVERSOLD` в гейте, `allow_skips` не спасает от ошибки MOEX на `WILL_CREATE`, лишний
commit и отсутствие фильтра портфеля в `invalidate_from`, коллизии alias. Прогоны ревью:
targeted 43 passed (14 + 29), весь backend **668 passed**, `ruff check`/`format --check` чисто;
коммит строго в scope 2c, без API/CLI/frontend/миграций/PII и чужих review-файлов. Полный
отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_2C.md`](reviews/BROKER_IMPORT_STAGE_2C.md).

**Исправления по review 2c (`Stage 2c: address review findings`):** C1 закрыт —
`BrokerDealPreview` сопоставляется с `ParsedDeal` по `row_number`, а не по
`external_id`; при несовпадении trade_number — `IMPORT_CONFLICT`; регрессия на дубль
номера (3 × 100 ₽ vs 7 × 999 ₽) проверяет, что импортируется валидная строка. R1:
`IMPORT_CONFLICT` и ошибки MOEX/bondization отдают только безопасное сообщение и
`error_type`/`code`/`board`/`asset_id`, полный exception — в лог (тест с
`IntegrityError` и transport-текстом). R2: no-op для полностью дублирующего отчёта
считается до гейтов цепочки; повторный commit corporate action без флагов —
успешный no-op с `quotes_refresh_required=False`. R3: тесты на rollback при
невалидной существующей истории (`position_service`), обновление bondization
(включая амортизируемую облигацию, один вызов на asset) и порядок `(date, time,
row)`. Optional: `OVERSOLD`-ветка теперь достижима и требует `allow_skips`;
`allow_skips` пропускает сделки при сбое MOEX на `WILL_CREATE`; `invalidate_from`
фильтрует по `portfolio_id`, snapshot-обновление — один commit; длинные alias
усечены с hash; `quotes_refresh_required=False` в no-op; `asset_map` приводит
`asset_id` к int. Тесты `test_broker_import_commit.py` — 23 passed; весь backend
**677 passed**, `ruff` чисто.

**Re-review 2026-11-18 (`a70c13e`):** `PASS`. C1, R1-R3 закрыты и проверены независимо, включая
мутации новых тестов: возврат сопоставления по `trade_number` роняет
`test_duplicate_trade_number_imports_the_valid_row` (импортируется 3 × 100 ₽, а не 7 × 999 ₽);
удаление `validate_operation_sequence` — `test_invalid_existing_history_rolls_back_the_import`;
удаление `_ensure_bondization` — оба bond-теста (refresh + амортизация, один вызов на asset);
сортировка без `trade_time` — тест порядка; отключение `OVERSOLD`-ветки и `allow_skips` при сбое
MOEX — соответствующие тесты. Повторный commit corporate action без флагов — no-op с
`quotes_refresh_required=False`; текст `IntegrityError`/transport-URL не попадает в
`message`/`details`. Новых Critical/Required нет. Остались Optional: bondization теперь
обязательно тянется для каждой облигации при каждом импорте (N HTTP-вызовов в write-транзакции,
любая ошибка отменяет импорт), «все сделки пропущены из-за MOEX» даёт успех с 0 импортированных,
no-op с дублем номера требует тех же флагов, `except Exception` маскирует `AppError` под
транспортную ошибку MOEX, legacy-алиасы до `alias_code` не мигрируются. Прогоны: targeted 52
passed (23 + 29), весь backend **677 passed**, `ruff check`/`format --check` чисто; коммит строго
в scope 2c, без API/CLI/frontend/миграций/PII. Полный отчёт:
[`docs/reviews/BROKER_IMPORT_STAGE_2C.md`](reviews/BROKER_IMPORT_STAGE_2C.md).

### Этап 3. API и CLI

- [x] Schemas и endpoints preview/commit
- [x] Ошибки и лимиты загрузки
- [x] CLI импорта
- [x] OpenAPI-контракт
- [x] Тесты API/CLI
- [x] `ruff`, `pytest`
- [x] Code review — [PASS WITH FIXES](reviews/BROKER_IMPORT_STAGE_3.md)
- [x] Замечания исправлены (R1: невалидный `asset_map` → 400 вместо 500) — `0e3d5e0`
- [x] Re-review 3 — [PASS](reviews/BROKER_IMPORT_STAGE_3.md)

Новые файлы: `app/api/routes/imports.py`, `app/schemas/broker_import.py`,
`app/scripts/import_broker_report.py`, `app/services/broker_import_asset_map.py`,
`app/services/broker_import_upload.py`, `tests/test_broker_import_api.py`,
`tests/test_import_broker_report_cli.py`. Router подключён в `api/router.py`;
в `ErrorCode` добавлены `IMPORT_FILE_INVALID`/`IMPORT_FILE_TOO_LARGE`/
`IMPORT_ASSET_MAP_INVALID`.

Эндпоинты:

- `POST /api/imports/broker/preview` — multipart `file`, опциональный
  `asset_map`; read-only, возвращает `sha256`, период, счётчики, сделки, активы,
  цепочку, issues, `chain_ok`/`can_commit`/`requires_confirmation`.
- `POST /api/imports/broker/commit` — `file`, `asset_map`, `allow_skips`,
  `accept_mismatches`, `expected_sha256`; hash-проверка до записи, одна
  транзакция сервиса, MOEX через `request.app.state.moex`.

Загрузка: только `.xlsx`, ≤ 20 МБ (`413 IMPORT_FILE_TOO_LARGE`), пустой/битый/
запароленный файл → `400 IMPORT_FILE_INVALID` с безопасными деталями. После
проверки ZIP проверяются суммарный распакованный размер (≤ 200 МБ) и число
частей (≤ 10 000) — zip bomb отклоняется до `openpyxl`. Ошибки парсера:
`FILE_INVALID` → 400, `SHEET_NOT_FOUND`/`SECTION_NOT_FOUND`/
`HEADER_NOT_FOUND`/`PERIOD_NOT_FOUND`/`ROW_INVALID` → 422.

`asset_map` валидируется до чтения/парсинга файла: строка ≤ 10 КБ, ≤ 1000
записей, код ≤ 64 символов, id `1..2_147_483_647`, без bool/float/дублей;
невалидный payload → `400 IMPORT_ASSET_MAP_INVALID`, несуществующий актив →
`400 IMPORT_ASSET_UNRESOLVED`, без записи. Несовпадение `expected_sha256` →
`409 IMPORT_CONFLICT`. Деньги и цены в ответах — строки (`0.01`/`0.000001`),
даты — `date`.

CLI: `python -m app.scripts.import_broker_report <file> [--preview|--commit]
[--asset-map JSON_OR_PATH] [--allow-skips] [--accept-mismatches]
[--expected-sha256 HEX] [--json]`. По умолчанию preview; commit создаёт
`SessionLocal` и `MoexClient.from_settings`. Exit codes: 0 — успешный
preview/commit, 2 — preview не готов или нет новых сделок, 1 — ошибка.
`--json` печатает машиночитаемый результат, ошибки — в stderr; путь в `OSError`
сокращается до basename.

Тесты: API 33, CLI 15, обновлён OpenAPI-контракт (пути, multipart-поля, схемы,
строковые деньги). Фикстура парсится один раз на сессию (openpyxl тратит ~28 с
на 8k merged ranges), каждый тест получает `deepcopy` `ParsedReport`; реальные
битые файлы проходят через парсер. MOEX подменён fake-клиентом, сеть не
используется, БД — временная из `conftest`. Прогоны: targeted 57 passed, весь
backend **726 passed**, `ruff check`/`ruff format --check` чисто (163 файла).

**Review 2026-11-20 (`42d284e`):** `PASS WITH FIXES` (Critical нет, 1 Required).
API-контракт соответствует сервису 2c: preview read-only, commit только через
`commit_import` (роут не делает `commit`/`rollback`), `allow_skips`/`accept_mismatches`/
`asset_map`/`expected_sha256` доходят до сервиса, hash сверяется до парсинга и записи
(409 без записи), только `.xlsx` + 20 МБ до `openpyxl`, битый/запароленный/пустой файл →
400, отсутствие раздела → 422, деньги/цены строками, OpenAPI-контракт обновлён, существующие
схемы не сломаны. CLI: preview по умолчанию, `--commit`/`--json`, exit codes 0/2/1,
temp DB в тестах, client закрывается в `finally`, PII не печатает (путь в `OSError` —
Optional 4). Тесты не тавтологичны;
мутации проверки размера и hash роняют соответствующие тесты; полный backend **703 passed**,
`ruff` чисто. Required R1: `parse_asset_map` принимает любой положительный int и ловит только
`JSONDecodeError`; `{"SBERP": 10**100}` даёт `OverflowError` в `session.get` вне `try`
(`broker_import_commit.py:82,229`), глубокий JSON — `RecursionError`; в проде это 500 вместо
400. Optional: zip bomb/распакованный размер, коды 422 расходятся с планом §9, валидация
`asset_map` после парсинга, CLI печатает путь в `OSError`, нет `--expected-sha256`, пробелы
в тестах (empty/413 commit/CLI, несуществующий id), мутабельность session-scoped
`ParsedReport`, дублирование лимитов. Полный отчёт:
[`docs/reviews/BROKER_IMPORT_STAGE_3.md`](reviews/BROKER_IMPORT_STAGE_3.md).

**Исправления по review 3:** R1 закрыт в `parse_asset_map`/`normalize_asset_map`:
лимиты 10 КБ и 1000 записей, код ≤ 64, id `1..2_147_483_647`, bool/float/str и
дубли (включая регистровые) отклоняются, ловятся `JSONDecodeError`,
`RecursionError`, `ValueError`, `TypeError`, `OverflowError`; ошибка —
`400 IMPORT_ASSET_MAP_INVALID` с безопасными деталями. `asset_map` разбирается и
проверяется по БД до чтения/парсинга xlsx; `validate_asset_map_ids` используется
и роутами, и `commit_import`, поэтому огромный id больше не доходит до
`session.get` (`OverflowError` устранён). Несуществующий id → `400
IMPORT_ASSET_UNRESOLVED` без записи.

Ключевые Optional: ZIP проверяется до `openpyxl` (суммарный uncompressed ≤ 200 МБ,
частей ≤ 10 000, иначе 413) через общий `broker_import_upload`; лимиты 20 МБ и
`.xlsx` больше не дублируются в API/CLI; CLI получил `--expected-sha256`, не
печатает полный путь в `OSError` и не читает asset_map-файл без ограничения;
добавлены тесты на пустой файл, commit 413, zip bomb по каждому лимиту, CLI
error/sha/path, несуществующий id и огромный id в сервисе. Session-scoped
`ParsedReport` теперь выдаётся каждому тесту через `deepcopy`. Тесты: targeted
57 passed, весь backend **726 passed**, `ruff` чисто (163 файла).

**Re-review 2026-11-20 (`0e3d5e0`):** `PASS`. R1 закрыт и проверен: лимиты
`asset_map` (10 КБ, 1000 записей, код 64, id `1..2_147_483_647`, bool/float/str/
дубли/глубокий JSON → 400 `IMPORT_ASSET_MAP_INVALID`), проверка до
чтения/парсинга xlsx и до SQLAlchemy; несуществующий id → 400
`IMPORT_ASSET_UNRESOLVED` во всех трёх путях (API preview/commit, CLI,
`commit_import`); `OverflowError` больше не 500. Закрыты ZIP-лимиты (200 МБ /
10 000 частей → 413 до `openpyxl`), общий upload-модуль, CLI `--expected-sha256`,
basename в `OSError`, `deepcopy` `ParsedReport`, тесты empty/413/CLI/zip/
несуществующий id. Targeted **57 passed**, весь backend **726 passed**, `ruff`
чисто. Остались только Optional/Nit: нет теста именно 10 КБ-лимита, коды 422
расходятся с планом §9, CLI `_fail` отдаёт parser-details без фильтра, XML entity
expansion не ограничен отдельно. Полный отчёт:
[`docs/reviews/BROKER_IMPORT_STAGE_3.md`](reviews/BROKER_IMPORT_STAGE_3.md).

### Этап 4. Frontend

- [x] Сервис и типы
- [x] Экран `/import`
- [x] Загрузка, preview, mapping, commit, результат
- [x] Навигация
- [x] Specs
- [x] `npm run test:ci`, `npm run build`
- [x] Code review — [PASS](reviews/BROKER_IMPORT_STAGE_4.md)
- [x] Замечания исправлены (R1–R5)

Реализовано: `core/services/broker-import.service.ts` (`preview`/`commit` через
multipart, `asset_map` JSON, `allow_skips`/`accept_mismatches`/`expected_sha256`),
`ApiClient.postForm`, алиасы типов в `models.ts`, `schema.ts` перегенерирован из
OpenAPI без запуска сервера (только новые пути/схемы + отсутствовавший ранее
`OperationResponse.source`). Экран `features/import/` (OnPush + signals):
загрузка одного `.xlsx` до 20 МБ, карточки счётчиков, период и брокер, вкладки
«Сделки/Пропущено/Сверка остатков/Активы/Проблемы» с пагинацией, ручной маппинг
`UNRESOLVED` по локальным активам с повторным preview, гейты `allow_skips`
(ошибки/OVERSOLD) и `accept_mismatches` (расхождения цепочки), commit с SHA-256,
результат и обновление котировок. Маршрут `/import` (lazy, title «Импорт»),
пункт «Импорт» в sidebar и мобильном меню, `activeSectionForUrl('/import')`.
Деньги/цены — пайпами, даты — `DatePipe`, ошибки 400/409/413/422 — через
`NotificationService`/`ErrorState`, выбранный файл не теряется. Тесты: API-клиент
`postForm`, сервис (FormData/флаги/sha), экран (12 кейсов: initial, файл,
preview, вкладки, маппинг, флаги, OVERSOLD, ошибки, пустой preview, котировки),
навигация/shell. Прогоны: **279 passed**, `npm run build` без предупреждений.

**Review 2026-11-20 (`d392be2`):** `PASS WITH FIXES` (Critical нет, 4 Required).
Поток, контракт multipart (`file`/`asset_map`/`allow_skips`/`accept_mismatches`/
`expected_sha256`), SHA из preview, гейты OVERSOLD (оба флага), `requires_confirmation`,
маппинг только по локальным id, ошибки 400/409/413/422/502 без traceback,
навигация и типы — в порядке. `schema.ts` полностью воспроизводится из OpenAPI
(0 строк diff), 279 тестов, build. Required: R1 — UI не учитывает `issues_error`/
`can_commit`, поэтому при ошибке разбора строки 1.1 (deal не создаётся,
`deals_error = 0`) пишет «Расхождений нет» и импортирует отчёт без этой сделки;
R2 — `allow_skips` показывается только при `deals_error`/OVERSOLD, поэтому
502 при создании `WILL_CREATE`-актива на MOEX нельзя повторить с пропуском;
R3 — id вкладок PrimeNG перезаписывает `import-tab-*`, `aria-labelledby`/
`aria-controls` панели и табов ссылаются на несуществующие узлы; R4 — выбор
нового файла во время commit сбрасывает состояние, а ответ commit выставляет
результат предыдущего файла. Optional: фильтр маппинга по типу, очистка карты
между отчётами, MOEX-поиск при маппинге, retry для `assets.list`, обновление
preview после 409, фокус после commit, тесты 20 МБ/413/422/502/ARIA. Отчёт:
[`docs/reviews/BROKER_IMPORT_STAGE_4.md`](reviews/BROKER_IMPORT_STAGE_4.md).

**Backend-долг review 4 R1 (`Stage 4: gate parser issues in commit`):**
`commit_import` теперь проверяет ошибки разбора, которые не стали
`ParsedDeal` (`report.issues` с `severity=error`): strict commit возвращает
`IMPORT_HAS_ERRORS` (400) с безопасными `section`/`row_number`/`code`/`message`;
`allow_skips=True` импортирует валидные строки, учитывает битые в
`skipped_deals` и добавляет warning. Полностью дублированный отчёт остаётся
no-op до гейта parser issues (как для chain), но после deal-level `ERROR`.
Добавлены сервисные тесты (strict/allow_skips/no-op) и API-тест 400
`IMPORT_HAS_ERRORS` для synthetic parser issue. Прогоны: targeted 60 passed,
весь backend **730 passed**, `ruff` чисто.

**Backend-долг review 4 R5 (`Stage 4: separate parser issue count`):**
в `BrokerImportCounts` добавлено `parse_issues_error` — только error-issues из
`report.issues` (parser), без deal-plan и chain issues. Общий `issues_error`
и `can_commit = chain_ok and issues_error == 0` не менялись. Поле проброшено
в `BrokerImportCountsOut`/API preview. Тесты: parser issue → `parse_issues_error=1`,
chain-only `MISMATCH` → `parse_issues_error=0` при `issues_error>0`, strict
commit остаётся 400 `IMPORT_HAS_ERRORS`, `allow_skips` работает; API preview
отдаёт новый счётчик. Прогоны: targeted 91 passed, весь backend **732 passed**,
`ruff` чисто.

**Исправления review 4 (`Stage 4: address review findings`):** R1 закрыт —
`issuesError`/`counts.issues_error` учитывается в `requiresSkips`, панели
подтверждения и блокировке commit; при `issues_error>0, deals_error=0` кнопка
заблокирована до `allow_skips`, показывается карточка «Ошибки разбора» и
подсказка проверить вкладку «Проблемы». R2 — `allow_skips` теперь виден всегда
(«Пропускать проблемные сделки и активы»), после 502/MOEX можно включить флаг и
повторить без перезагрузки; для 502 добавлена подсказка. R3 — контент перенесён
в `p-tabpanels`/`p-tabpanel` (PrimeNG сам связывает `aria-controls`/
`aria-labelledby`), ручные `import-tab-*` убраны; DOM-тест проверяет, что все
ARIA-ссылки разрешаются. R4 — file input блокируется на время commit, commit
захватывает sequence+File и игнорирует устаревший ответ после выбора нового
файла. Optional: `assetMap` очищается при новом отчёте, показываются code → asset,
маппинг фильтруется по типу (акции/облигации), retry `assets.list`, авто-refresh
preview после 409, фокус на результате/ошибке commit, отчёт из одних дублей не
требует флагов. Тесты: +10 кейсов (R1, 502+retry, ARIA, stale commit, 20 МБ,
413, 422, retry assets, 409-refresh, duplicates-only). Прогоны: **289 passed**,
`npm run build` без предупреждений.

**Re-review 4 2026-11-20 (`fadfbaf` + `d104723`):** `PASS WITH FIXES` (Critical
нет, 1 Required R5). R1 закрыт по сути: strict backend отдаёт 400
`IMPORT_HAS_ERRORS` для parser issues без записи, `allow_skips` импортирует
валидные строки и считает битые, duplicate-only — no-op; UI блокирует commit,
показывает карточку «Ошибки разбора». R2 закрыт: чекбокс `allow_skips` виден
всегда, при 502 есть подсказка и повтор без перезагрузки. R3 закрыт:
`p-tabpanels`/`p-tabpanel`, DOM-тест подтверждает, что все ARIA-ссылки
разрешаются. R4 закрыт: input блокируется на время commit, устаревший ответ
игнорируется по sequence + File. Optional 1, 2, 4–10 закрыты. Открыт R5:
`requiresSkips` использует весь `issues_error`, включая chain issues, поэтому
отчёт только с `CHAIN_MISMATCH` (`deals_error=0`) требует `allow_skips` и
подписан «ошибками разбора», хотя backend требует только `accept_mismatches`.
Нужно считать parser issues вне `CHAIN_*` и добавить тест на chain-only mismatch.
Прогоны: frontend **289 passed**, build; backend targeted 60, весь **730 passed**,
`ruff` чисто. Отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_4.md`](reviews/BROKER_IMPORT_STAGE_4.md).

**Исправление review 4 R5 (`Stage 4: use parser issue count`):**
`schema.ts` перегенерирован из OpenAPI (`+2` строки: только
`BrokerImportCountsOut.parse_issues_error`). UI читает
`counts.parse_issues_error`: `requiresSkips` = parser issues + `deals_error` +
OVERSOLD, без chain issues; `accept_mismatches` — для `requires_confirmation`,
цепочки с severity error и CORPORATE_ACTION/UNSUPPORTED. Chain-only `MISMATCH`
(`parse_issues_error=0`) больше не требует `allow_skips`, а подпись «Ошибки
разбора» и карточка используют parser-счётчик. Тесты: parser issue → только
`allow_skips`; chain-only `MISMATCH` → только `accept_mismatches`; OVERSOLD → оба.
Прогоны: **290 passed**, `npm run build` без предупреждений.

**Re-review 5 2026-11-20 (`70ebb9a` + `6f6c080`):** `PASS`. R5 закрыт:
backend считает `counts.parse_issues_error` только по `report.issues` с
`severity=error` (fixture: `0` при `issues_error=33`), `issues_error` и
`can_commit` не изменены; `parse_issues_error` добавлен в API-схему. UI
использует его в `requiresSkips`, тексте блокировки, карточке и зелёном баннере;
`schema.ts` побайтово совпадает с OpenAPI. Матрица подтверждена тестами:
parser issue → `allow_skips` (без `accept_mismatches`), chain-only `MISMATCH` →
только `accept_mismatches`, OVERSOLD → оба, duplicate-only → без флагов.
Прогоны: frontend **290 passed**, build; backend targeted 71, весь **732 passed**,
`ruff` чисто. Required не осталось. Отчёт:
[`docs/reviews/BROKER_IMPORT_STAGE_4.md`](reviews/BROKER_IMPORT_STAGE_4.md).

**Финальный review, backend Required (`Stage 5: isolate income and skip import failures`):**
импорт больше не трогает `income`: `sync_bondization(include_coupons=False)` и
`create_from_moex`/`refresh_asset(sync_coupons=False)` синхронизируют только
амортизацию; обычное создание/refresh через API сохраняет купоны. Сбой MOEX на
графике существующей облигации, `UNRESOLVED` и отсутствие client у `WILL_CREATE`
при `allow_skips=True` пропускают только сделки этого актива с warning и
учитываются в `skipped_deals`; без флага — безопасные 400/502 без сырого текста.
Тесты: импорт облигации не меняет income, но пишет амортизацию; обычный
`create_from_moex` создаёт купоны; сбой bondization и unresolved с
`allow_skips` не ломают остальные сделки, без флага — безопасная ошибка.
Прогоны: targeted 67 passed, весь backend **744 passed**, `ruff` чисто.

### Этап 5. Интеграция и приёмка

#### 5a. Интеграционные и приёмочные тесты

- [x] Подготовка «предыдущего года» из 3.1 (39 активов, 33 `MANUAL` BUY на 2024-12-31)
- [x] Приёмка цепочки 2025 на обезличенной фикстуре
- [x] Preview: 160 к импорту, 7 пропусков, 0 ошибок, `can_commit=True`
- [x] Commit: 160 импортировано, 7 пропусков, 0 дублей; 193 операции в БД
- [x] Позиции на 2026-01-01 сверены с `outgoing` 3.1 (4 документированных расхождения)
- [x] Income не изменён, snapshots инвалидированы и пересчитаны
- [x] Повторный preview/commit — no-op, 0 новых операций
- [x] Пустая БД блокирует отчёт (`can_commit=False`, 32 `MISSING_IN_DB`)
- [x] API preview/commit/no-op на подготовленной цепочке
- [x] CLI preview/commit/no-op на подготовленной цепочке
- [x] `ruff check`, `ruff format --check`, весь backend `pytest` — 737 passed
- [x] Code review 5a — [PASS](reviews/BROKER_IMPORT_STAGE_5A.md)

Новый файл `backend/tests/test_broker_import_acceptance.py` (5 тестов):
сервисная приёмка 2025, API и CLI на одной подготовленной цепочке.
«Предыдущий год» моделируется по входящим остаткам 3.1: для каждого
поддерживаемого остатка создаётся актив и один `MANUAL` BUY от 2024-12-31
(100 ₽ для акций, 1000 ₽ и номинал 100000 копеек для облигаций). TQTF-фонды
(`TMOS`, `TMOS@`, `SBRB`) не засеваются; иностранный фонд `IE00BD3QHZ91`
без сделок 2025 переносится как существующая позиция. ENPG получает 5 шт.,
OZONold — 2 шт., OZON — 0.

Фактическая цепочка: 41 строка — **36 OK, 3 UNSUPPORTED (NVTK, SBRB, TMOS),
2 CORPORATE_ACTION (OZON, OZONOLD)**, `chain_ok=True`, `can_commit=True`,
`requires_confirmation=True`, 14 предупреждений и 0 ошибок. Commit с
`allow_skips=True, accept_mismatches=True` импортирует 160 сделок, пропускает
7 (6 TQTF + 1 РЕПО), не создаёт активов (все 30 кодов уже есть) и сохраняет
30 алиасов. Позиции на 2026-01-01 совпадают с `outgoing` для 37 из 41 ISIN;
расхождения только документированные: NVTK 20 → 17 (пропущен REPO на 3 шт.),
TMOS 10000 → 0 (TQTF), OZONold 0 → 2 и OZON 2 → 0 (корпоративное действие).
Повторный импорт — успешный no-op (0 новых операций, 160 дублей), API и CLI
ведут себя так же. Найденных багов нет; сервис, парсер и API не менялись.

**Review 5a 2026-11-21 (`6a2a03b`):** `PASS`. Critical и Required нет.
Независимо проверены фикстура и парсер: 167 сделок, 42 остатка, 41 уникальный
ISIN; подготовка — 39 активов и 33 `MANUAL` BUY (6 остатков с `incoming=0`, три
TQTF-кода исключены), ENPG 5, OZONold 2. Preview/commit: 160/7/0, 0 созданных
активов, 30 алиасов, 193 операции; цепочка 36 `OK` / 3 `UNSUPPORTED` /
2 `CORPORATE_ACTION`, 14 warning и 0 error. Позиции на 2026-01-01: точный diff
из четырёх ISIN (NVTK, TMOS, OZONold, OZON) — ожидаемые значения БД заданы
литералами, поэтому ошибка импорта не пройдёт; расхождения соответствуют §15.
Повторный commit — no-op 0/160/7, income не изменён, snapshots инвалидированы
и пересчитаны. Мутации отключения `_refresh_snapshots` и strict-подтверждения
роняют тесты. API/CLI идут через реальный multipart/`main` на временной БД;
парсер подменён только для скорости, реальный разбор участвует в сервисном
тесте; сеть не используется. `IE00BD3QHZ91` (50/50, без сделок) корректно
смоделирован как существующая позиция и баг не маскирует. Долг
`_ensure_bondization` (игнорирует `allow_skips`) на результаты 5a не влияет,
но остаётся непокрытым. Остались Optional: end-to-end «reset → год открытия»,
пустая БД + `allow_skips` → 409, проверка `status_code`, значения snapshots,
`today_local()` в тесте, пользовательская документация по корпоративным
действиям. Прогоны: acceptance 5 passed, весь backend 737, `ruff` чисто.
Отчёт: [`docs/reviews/BROKER_IMPORT_STAGE_5A.md`](reviews/BROKER_IMPORT_STAGE_5A.md).

#### 5b. Документация, `verify.ps1`, чистка

- [x] `docs/BROKER_IMPORT.md`: что импортируется и что нет, подготовка базы,
      цепочка, UI, API, CLI, типовые расхождения 2025, ошибки, ограничения, PII
- [x] `docs/README.md`: возможности, структура, API-таблица, docs-таблица,
      тесты, ограничения
- [x] `backend/README.md`: endpoints, CLI, reset, зависимости, ограничения
- [x] `frontend/README.md`: экран `/import`, поток, структура, тесты, ограничения
- [x] `docs/BROKER_IMPORT_PLAN.md`: статус «реализовано» и ссылки на progress
- [x] `verify.ps1`: ruff/format/pytest + frontend `test:ci`/build, авто-`CHROME_BIN`,
      `-BackendOnly`/`-FrontendOnly`/`-SkipBuild`/`-SkipTests`, fail fast
- [x] Проверка `verify.ps1`: `-Help`, `-BackendOnly` (ruff + 744 passed),
      `-FrontendOnly` (292 теста в Edge) и production build
- [x] `git status`: реальный отчёт и `~$*.xlsx` не отслеживаются, временных
      файлов нет; `.gitignore` дополнен `openapi.tmp.json`/`*.tmp`
- [x] Review-файлы этапов 0–5a зафиксированы в коммите
- [x] Итоговая сводка и известные Optional/долги ниже

Код фичи на 5b не менялся: только документация, `verify.ps1`, `.gitignore` и
фиксация review-файлов. Коммит — `Stage 5b: broker import docs and verification`.

#### Финальный независимый review (2026-11-21 `01a81ad` → re-review 2026-11-22 `45836a0`)

Полный отчёт: [`reviews/BROKER_IMPORT_FINAL.md`](reviews/BROKER_IMPORT_FINAL.md).
Первый вердикт — **PASS WITH FIXES**, Critical нет; re-review после
`32abd26`/`576457f`/`fb14e8b`/`45836a0` — **PASS**, Required 1–5 закрыты,
Critical/Required нет.

Первый прогон: backend **737 passed**, frontend **290 passed**. Повторный:
backend **744 passed**, frontend **292 passed**; `ruff check`/`format --check`
и production build зелёные; `schema.ts` побайтово воспроизводится из OpenAPI;
реальный отчёт не отслеживается; фикстура очищена от прямых идентификаторов;
миграция/backfill/downgrade, идемпотентность, rollback, oversold-гейт
(мутацией), лимиты XLSX, `allow_skips`, изоляция `income` и приёмка 2025
подтверждены.

Required до merge (на момент review; все закрыты — см. ниже):

1. **PII.** В `tests/test_broker_fixture.py:37-38` остался литерал с исходной
   фамилией инвестора (`ORIGINAL_INVESTOR_MARKERS`). Убрать из HEAD/истории и
   проверять отсутствие всех прямых идентификаторов, а не одну фамилию.
2. **Upload DoS.** `XlsxGrid` не ограничивает `max_row`/`max_column` и площадь
   merged-областей; XLSX 4.8 КБ с `XFD1048576` даёт 1 048 576 × 16 384 и
   обход ~17 млрд клеток. Добавить лимиты и тест.
3. **`allow_skips` + bondization.** Сбой MOEX на графике существующей
   облигации даёт 502 даже с `allow_skips=True`, а UI советует включить флаг и
   повторить. Либо пропускать/продолжать с замороженным номиналом, либо
   исправить UI/док; `UNRESOLVED` также всегда 400.
4. **Income scope.** `_ensure_bondization` через `sync_bondization` создаёт и
   обновляет ожидаемые купоны в `income`, хотя документация говорит «доходы не
   трогаем»; приёмка и `test_income_is_never_touched` используют
   `client=None`. Либо подавить синхронизацию купонов при импорте, либо
   задокументировать и покрыть тестом.
5. **План/доки.** §11 плана заявляет кнопку в «Портфеле», карточку в
   «Настройках» и MOEX-поиск при маппинге — реализованы только sidebar/мобменю
   и локальный поиск; план помечен «реализовано». Обновить план или
   реализовать.

**Re-review 2026-11-22:** Required 1–5 закрыты и проверены независимо:
PII-литерала в HEAD нет, тест сканирует `xl/**`/`docProps/*`/`sharedStrings`
по SHA-256; forged `XFD1048576`/огромный merge отклоняются без зависания;
`allow_skips` пропускает MOEX/bondization/`UNRESOLVED` с warning, без флага —
безопасные 400/502; импорт не меняет `income`, а обычные create/refresh
сохраняют купоны; точки входа `/import` есть в «Портфеле»/«Настройках».
Новых Critical/Required нет. Вердикт — **PASS**.

Optional/долги после merge перечислены в финальном отчёте (история git с
PII-литералом до публикации, N bondization, repair snapshots, reset→год
открытия E2E, значения snapshots, responsive/a11y, server-level body limit,
XML hardening, N+1, мёртвый код и уточнения доков).

**Frontend entry points (`Stage 5: add import entry points`, 2026-11-22):**
в «Портфеле» добавлена ссылка «Импорт отчёта» рядом с «Добавить актив», в
«Настройках» — карточка «Импорт истории сделок» со ссылкой «Перейти к импорту».
Обе точки входа — реальные `routerLink="/import"` с `aria-label`, доступны с
клавиатуры; sidebar и мобильное меню сохранены. Это закрывает UI-часть
Required 5 финального review. MOEX-поиск/создание при маппинге сознательно не
добавлялись — маппинг остаётся по локальным активам; план и `BROKER_IMPORT.md`
обновлены в этом docs-коммите. Тесты portfolio/settings проверяют карточку,
`href`, `aria-label` и tab-доступность. Прогоны: frontend **292 passed**,
`npm run build` без
предупреждений.

#### Закрытие Required финального review (2026-11-22)

| Required | Что сделано | Коммит |
|---|---|---|
| R1. PII-литерал | Фамилия убрана из HEAD; тест проверяет SHA-256 токенов `xl/**`/`docProps/*` и отсутствие прямых идентификаторов | `576457f` |
| R2. Лимиты XLSX | До `load_workbook` и после загрузки проверяются 10 000 строк, 256 колонок, 20 000 merged-диапазонов, 5 000 000 merged-клеток и XML ≤ 32 МБ; ошибка `SHEET_TOO_LARGE` без stack trace | `576457f` |
| R3. `allow_skips` | Флаг покрывает `UNRESOLVED`, отсутствие MOEX-клиента, сбой создания актива и сбой bondization; затронутые сделки пропускаются с warning, остальные импортируются | `fb14e8b` |
| R4. `income` | Импорт вызывает bondization с `include_coupons=False`; обычные create/refresh сохраняют купоны. Тесты: импорт не меняет income, но пишет амортизацию | `fb14e8b` |
| R5. План/доки | Добавлены реальные точки входа `routerLink="/import"` в «Портфеле» и «Настройках»; план/доки фиксируют локальный маппинг и MOEX-поиск после merge | `32abd26` + этот docs-коммит |

Финальный прогон после исправлений: backend **744 passed**, frontend **292
passed**, `ruff`/`format` и production build — чисто; `verify.ps1 -BackendOnly`
и `-FrontendOnly` завершились с кодом 0. Открытых Required нет.

## Итоговая сводка

| Этап | Итог | Review |
|---|---|---|
| 0. Безопасность, фикстура, reset | ✅ | PASS |
| 1. Парсер 1.1/3.1/4.1 | ✅ | PASS |
| 2a. Модель и миграция | ✅ | PASS |
| 2b. Preview и цепочка | ✅ | PASS |
| 2c. Commit service | ✅ | PASS |
| 3. API, CLI, OpenAPI | ✅ | PASS |
| 4. Frontend `/import` | ✅ | PASS |
| 5a. Интеграция и приёмка | ✅ | PASS |
| 5b. Документация и verify | ✅ | docs-only |
| Финальный review | ✅ | PASS (Required 1–5 закрыты) |

Финальные цифры: backend **744 passed**, frontend **292 passed**; `ruff check`,
`ruff format --check`, `npm run build` — чисто. На обезличенной фикстуре 2025:
167 сделок в отчёте, **160 импортировано**, 7 пропусков (6 `TQTF` + 1 РЕПО),
0 ошибок, 30 алиасов, 193 операции; цепочка **36 `OK` / 3 `UNSUPPORTED` /
2 `CORPORATE_ACTION`**; позиции совпадают с 3.1 для 37 из 41 ISIN, четыре
расхождения документированы (NVTK/РЕПО, TMOS/TQTF, OZON/OZONOLD).

**Итоговый статус фичи:** **PASS, готово к merge.** Critical/Required нет;
Required 1–5 закрыты (`32abd26`, `576457f`, `fb14e8b`), re-review `45836a0`
подтвердил 744/292 и зелёный build. Ниже остались только не блокирующие merge
Optional/долги.

Артефакты: [`BROKER_IMPORT.md`](BROKER_IMPORT.md), [`BROKER_IMPORT_PLAN.md`](BROKER_IMPORT_PLAN.md),
[`reviews/`](reviews/), `backend/tests/test_broker_import_acceptance.py`,
`backend/tests/fixtures/broker/tbank_2025_sanitized.xlsx`, `verify.ps1`.

## Известные Optional и долги

**Required финального review (закрыты):**

- R1 PII — литерал фамилии убран, PII-проверка переведена на SHA-256
  токенов (`576457f`).
- R2 лимиты XLSX — 10 000 строк, 256 колонок, 20 000 merged-диапазонов,
  5 000 000 merged-клеток, XML ≤ 32 МБ (`576457f`).
- R3 `allow_skips` — сбой MOEX/bondization и `UNRESOLVED` больше не блокируют
  весь импорт, затронутые сделки пропускаются с warning (`fb14e8b`).
- R4 `income` — импорт не создаёт/не обновляет купоны
  (`include_coupons=False`) (`fb14e8b`).
- R5 точки входа/маппинг — ссылка в «Портфеле», карточка в «Настройках»;
  локальный маппинг зафиксирован, MOEX-поиск — после merge (`32abd26` + docs).

**Optional/после merge (не блокируют):**

- HEAD без PII-литерала, но старые коммиты (`a457320`/`576457f`) всё ещё
  содержат его в истории; у ветки нет upstream. Перед публикацией/push
  переписать историю или осознанно принять остаточный риск.
- PII-проверка использует SHA-256 одной фамилии; для публичного репозитория
  это псевдонимизация (словарная атака), лучше структурная проверка.
- После поздних пропусков (bondization/актив) `chain_ok`/`requires_confirmation`
  в результате остаются из preview; добавить признак неполного импорта или
  пересчёт.
- N HTTP-вызовов bondization внутри write-транзакции; при плохой сети это
  latency/риск отказа. Нужна предзагрузка/кэш или вынос за транзакцию.
- Нет end-to-end теста «reset → импорт года открытия»: предыдущий год в 5a
  моделируется посевом из 3.1. Ограничение зафиксировано в
  [`BROKER_IMPORT.md`](BROKER_IMPORT.md).
- Snapshots проверяются по датам, а не по значениям; сбой `_refresh_snapshots`
  логируется, но повторный no-op импорт его не чинит.
- Дата-зависимые тесты: `today_local()` в `test_snapshots_*` и приёмке может
  совпасть с засеянной датой; нужны фиксированные часы.
- Server body limit: 20 МБ проверяются после multipart-разбора (Starlette может
  спулить файл на диск); XML entity expansion отдельно не ограничен
  (`defusedxml` не установлен).
- N+1 `session.get(Asset)` в `_build_operations`; при больших отчётах лучше
  заранее сложить активы в dict.
- MOEX-поиск/создание актива в маппинге не реализованы — после merge.
- Нет автоматизированной проверки responsive/a11y на 360/1280 px, клавиатуры и
  консоли; есть только DOM-тесты ARIA и скриншотов нет.
- `compare_server_default=True` для Alembic отложен с этапа 2a.
- Нет отката импорта и истории партий: идемпотентность + backup + reset.
- Корпоративные действия (OZON/OZONOLD) остаются неприменёнными — осознанное
  ограничение v1.
- `.gitignore` исключает весь каталог фикстур, а не точный файл; фикстура
  псевдонимизирована, а не синтетическая.
- Мёртвый/избыточный код: `ChainStatus.TRANSFER`, недостижимая closing-ветка,
  дубли счётчиков, `find_column`, `_normalize_price`.
- Документация: AKD виден в preview, но не пишется в `note`; не-RUB сделка —
  `SKIPPED`, а не просто warning.

Финальный независимый review всего этапа 5 выполнен 2026-11-21, re-review —
2026-11-22 ([`reviews/BROKER_IMPORT_FINAL.md`](reviews/BROKER_IMPORT_FINAL.md)):
**PASS**, Critical/Required нет, Required 1–5 закрыты. Открытых
Critical/Required по этапам 0–5b нет; остались только не блокирующие merge
Optional/долги выше.

### Phase 6. Расширение импорта

#### 6a. Adjustment-операции (выполнено)

- [x] `OperationType.ADJUST_IN` / `ADJUST_OUT` (9/10 символов, без миграции схемы)
- [x] `position_service`: adjustment меняет только количество; cost/face basis не трогается, полный ADJUST_OUT сбрасывает basis
- [x] `operation_service`: ручное создание/редактирование только BUY/SELL; adj-операции и их редактирование → 400
- [x] API-схема: create/update принимают только BUY/SELL (ADJUST_* → 400), response отдаёт все типы
- [x] `alembic check` — «No new upgrade operations detected» (SQLite enum = VARCHAR)
- [x] Тесты: ADJUST_IN/OUT, полный replay, oversell, API 400, response для импортированной adjustment
- [x] `ruff`, весь backend `pytest` — 765 passed
- [x] Review Phase 6a — [`reviews/BROKER_IMPORT_PHASE6A.md`](reviews/BROKER_IMPORT_PHASE6A.md):
      **PASS**, Critical/Required нет; R1 (face basis), R2 (SELL после adjustment) и
      Optional 1 (DELETE adjustment → 400) закрыты в `c6f9791`
- [x] Замечания review 6a исправлены — `Phase 6a: address review findings` (R1, R2, DELETE)
- [x] Повторно: `ruff`, `alembic check`, весь backend `pytest` — 769 passed
- [x] Импортная сверка 3.1 и frontend — 6b и 6b UI (PASS, см. ниже)

Семантика: `ADJUST_IN` увеличивает количество без изменения cost basis (средняя цена
размывается), `ADJUST_OUT` уменьшает количество без списания cost/face basis; при
полном закрытии оба basis обнуляются. `price_micro=1` удовлетворяет CHECK
`price_micro > 0`. Миграция не создавалась.

**Исправления по review 6a:** R1 — тест сброса face basis переведён на облигацию
с номиналом; добавлен частичный `ADJUST_OUT` (face basis сохраняется, средний
номинал растёт) и полный сброс cost/face в 0. R2 — добавлены SELL после
`ADJUST_IN` (cost 66 667 коп.) и после `ADJUST_OUT` (cost 60 000 коп.),
проверено точное пропорциональное списание. Optional 1 — DELETE adjustment через
API теперь 400 с `details.type`, строка остаётся; политика совпадает с PATCH.
Прогоны: targeted 53 passed, весь backend **769 passed**, `ruff` чисто,
`alembic check` — «No new upgrade operations detected».

#### 6b. Сверка с 3.1 и adjustment-операции (выполнено, review — PASS)

- [x] Фонды/ПИФ/ETF (`TQTF`, `ПАИ`, `ETF`, `БПИФ`, `фонд`) → `SKIPPED`, без актива и adjustment
- [x] REPO/ВНБ/пустая площадка/`PSSU`/`SPBRU` импортируются как `BUY/SELL`, если код/ISIN резолвится в акцию/облигацию
- [x] Площадка для нового актива берётся из локального актива/MOEX, исходная пишется в `note` + warning `VENUE_MAPPED`
- [x] `BrokerAdjustmentPreview` (`IN`/`OUT`, `PLANNED/UNRESOLVED/SKIPPED/ERROR`), preview-счётчики и API-схема
- [x] Adjustment из 3.1: `diff = report_outgoing - (opening_db + deals_net)`; opening mismatch и «сделка без строки 3.1» не маскируются
- [x] `chain.computed_closing` учитывает planned adjustments; corporate actions/сплиты/консолидации дают `OK` с reason «учтена корректировка»
- [x] Commit: `ADJUST_IN/OUT`, `trade_date=period_to`, `price_micro=1`, идемпотентный `external_id`, safe skip при `allow_skips`
- [x] `BrokerImportResult.adjustments_created/adjustments_skipped`, schema/API/CLI обновлены
- [x] Тесты: сплит, консолидация, adjustment без сделок, REPO/PSSU, фонд, opening mismatch, oversell, повторный no-op, income
- [x] `ruff`, `alembic check`, весь backend `pytest` — 776 passed
- [x] Frontend Phase 6b: adjustment UI — `9d3edb0`, frontend 296 passed
- [x] Review Phase 6b UI — PASS (R1 закрыт в `1b623f2`), [отчёт](reviews/BROKER_IMPORT_PHASE6B_UI.md)

Dry-run preview на реальных отчётах (пустая временная БД): 2022 — 43 сделки
(5 import / 38 skip, 0 error), `chain_ok=True`, adjustments 0; 2023 — 46
(30/16, 0), 1 `ADJUST_IN` (VKCO), `chain_ok=False` без цепочки 2022; 2024 — 130
(118/11, 1), 1 `ADJUST_OUT` (VTBR), venue-mapped NBIS/YDEX; 2025 — 167
(160/6, 1), 1 `ADJUST_IN` (OZON), venue-mapped NVTK; 2026 — 175 (167/7, 1),
0 adjustments, venue-mapped CHMF/IRAO/NLMK/TATNP/TRNFP. Фонды в 2022–2026:
FXUS/SBGB/SBRB/TMOS/LQDT. Без предыдущей цепочки 2023+ остаются
`MISSING_IN_DB`, поэтому `can_commit=False`; это ожидаемо.

**Review 6b 2026-11-22 (`544aff8`):** `CHANGES REQUIRED` — Critical нет,
Required 5. Проверены классификация (фонды не попадают в БД; REPO NVTK и
CHMF/IRAO/NLMK/TATNP/TRNFP импортируются, adjustments по ним нет), adjustments
(`diff` верный, opening mismatch/«сделка без 3.1» не маскируются, oversell
`ADJUST_OUT` ловится), commit (одна транзакция, rollback, snapshots, `income`),
preview/API и dry-run 2022–2026. Подтверждено: 2024 `NBIS` и 2026
`RU000A108L81` — продажи без входящего остатка только на пустой БД, в цепочке
импортируются; 2026 `T +36` появляется только при входящем остатке; `VTBR
-99980` — 2024, не 2026. Прогоны: targeted 122 passed, весь backend **776
passed**, `ruff` чисто, `alembic check` чист.

Required: (1) REPO/ВНБ с `board=None` и без локального актива — preview
`can_commit=True`, commit `400 IMPORT_ASSET_UNRESOLVED`; (2) повторный preview
заново планирует уже импортированные adjustments, из-за чего повторный commit
отчёта с фондами без флагов даёт `409` вместо no-op; (3) сплит/консолидация
перед продажей даёт ложный `OVERSOLD` и не создаёт adjustment (валидный отчёт
блокируется); (4) `UNRESOLVED` adjustment при `allow_skips` пропускается молча,
без warning, строка 3.1 помечается `OK`; (5) CLI не учитывает adjustments
(adjustment-only отчёт — exit 2, счётчики не печатаются). Полный отчёт:
[`reviews/BROKER_IMPORT_PHASE6B.md`](reviews/BROKER_IMPORT_PHASE6B.md).

**Исправления по review 6b (`Phase 6b: address review findings`):**
R1 — `board=None`/неподдерживаемая площадка при `WILL_CREATE` больше не блокируется
в commit: площадка берётся из `get_security_info(code)`, preview даёт `UNRESOLVED`
только без поддерживаемого типа. R2 — preview проверяет existing adjustment по
`external_id` (`ALREADY_APPLIED`), `adjustments_duplicate` в счётчиках; повторный
commit без флагов — успешный no-op. R3 — `ADJUST_IN` учитывается в симуляции до
сделок и датируется `period_from`, `ADJUST_OUT` — `period_to`; сплит перед продажей
больше не даёт ложный `OVERSOLD`. R4 — `UNRESOLVED` adjustment оставляет строку
`ADJUSTMENT_UNRESOLVED` warning, попадает в `adjustments_error`, при `allow_skips`
даёт warning в результате. R5 — CLI готов при `deals_importable` **или**
adjustments, печатает `Корректировки` и `adjustments_created/skipped`; preview
больше не ставит `NO_DEALS` при adjustment-only. Optional: adjustment-only активы
добавлены в `preview.assets`; счётчики `adjustments_duplicate/error` согласованы.

Dry-run с цепочкой, смоделированной из входящих остатков 3.1 (temp DB):

| Год | Сделки | Adjustments | can_commit |
|---|---|---|---|
| 2022 | 43 = 5/38, 0 err | 0 | да |
| 2023 | 46 = 30/16, 0 err | `VKCO IN 10`, `US5603172082 OUT 10` | да |
| 2024 | 130 = 119/11, 0 err | `VTBR OUT 99980` | да |
| 2025 | 167 = 161/6, 0 err | `OZON IN 2`, `OZONOLD OUT 2` | да |
| 2026 | 175 = 168/7, 0 err | `T IN 36` | да |

Прогоны: targeted 126 passed, весь backend **780 passed**, `ruff` чисто,
`alembic check` — «No new upgrade operations detected».

**Re-review 6b 2026-11-22 (`c0674ee`):** `PASS`. R1–R5 закрыты и проверены
независимо: REPO `NVTK` без локального актива создаётся через MOEX и
коммитится (preview `WILL_CREATE` → commit `1/1`); существующий adjustment
определяется по `external_id` как `ALREADY_APPLIED`, `adjustments_duplicate`
в счётчиках, повторный commit 2025 с фондами без флагов — no-op, не 409;
сплит 10→20 + SELL 15 импортируется, финал 5 (ложного `OVERSOLD` нет);
`UNRESOLVED` остаётся `ADJUSTMENT_UNRESOLVED`/warning, попадает в
`adjustments_error` и в warnings результата; CLI adjustment-only — exit 0 и
печатает счётчики. Фонды по-прежнему не создаются; `MISSING_IN_DB` на пустой
БД не маскируется (2023–2026 `can_commit=False`); dry-run 2022–2026 совпал с
таблицей выше; приёмка 2025 — 161 сделка + 2 adjustment, позиции сходятся с
3.1 для 40 из 41 ISIN (только `TMOS/TQTF`). Дополнительно commit каждого года
2022–2026 на цепочке из его 3.1 дал **ноль расхождений по не-фондам**
(расходятся только `IE00BD3QHZ91`, `TMOS/TMOS@`, `SBGB`, `LQDT`). Прогоны
ре-ревью: targeted **126 passed**, весь backend **780 passed**, `ruff`/`format`
зелёные, `alembic check` чист. Новых Critical/Required нет; остались Optional:
`BROKER_IMPORT.md`, доверие `ALREADY_APPLIED` только к `external_id`,
приблизительная дата `ADJUST_IN`/cost basis, частичный облигационный
adjustment и тестовые мелочи. Вердикт — **PASS**, 6b готова к merge.
Полный отчёт: [`reviews/BROKER_IMPORT_PHASE6B.md`](reviews/BROKER_IMPORT_PHASE6B.md).

**Frontend Phase 6b (`Phase 6b: adjustment UI`):** `schema.ts` перегенерирован
из OpenAPI (adjustment direction/status, `adjustments`, новые счётчики и
`adjustments_created/skipped`, `ADJUST_IN/OUT`, `ADJUSTMENT_UNRESOLVED`).
`models.ts` получил алиасы adjustments и `ManualOperationType`. На `/import`
добавлены карточки `adjustments_total/in/out/skipped/duplicate/error`, вкладка
«Корректировки» (ISIN/код/название, направление, количество, причина,
сопоставление, статус) с пояснением «меняет только количество, не стоимость»,
подсказка о planned adjustments в подтверждении и карточки
`adjustments_created/skipped` в результате. Adjustment-only отчёт коммитится
при `can_commit`; `adjustments_error` требует `allow_skips`, но не
`accept_mismatches`; chain mismatch по-прежнему требует только
`accept_mismatches`. В карточке актива `ADJUST_IN/OUT` подписаны
«Корректировка +/−», их строки read-only (без edit/delete), а цена
`price_micro=1` показывается как «—». Операционный диалог ограничен
`ManualOperationType` (`BUY/SELL`). Тесты: импорт (счётчики/вкладка/
adjustment-only/adjustment error), labels, read-only adjust rows. Прогоны:
frontend **296 passed**, `npm run build` без предупреждений.

**Review Phase 6b UI 2026-11-22 (`9d3edb0` → ре-ревью `1b623f2`):** первичный
вердикт `PASS WITH FIXES` — Critical нет, 1 Required; после `1b623f2` —
**PASS**, Required нет. Проверены счётчики и вкладка «Корректировки», гейты
(`adjustments_error` → `allow_skips`, chain-only → `accept_mismatches`,
OVERSOLD → оба), adjustment-only commit и результат `adjustments_created/
skipped`, `ADJUST_IN/OUT` в карточке актива (read-only, цена «—»),
`ManualOperationType`, побайтовое совпадение `schema.ts` с OpenAPI.
`UNRESOLVED` adjustment не упирается в маппинг: backend не добавляет такие
строки в `preview.assets`, поэтому `allow_skips` разблокирует commit. Прогоны:
frontend **297 passed**, build; мутации `requiresSkips`, `duplicatesOnly` и
`isAdjustment` дают падения. R1 (`duplicatesOnly` не учитывал PLANNED
adjustments) закрыт: сценарий «дубли + плановая корректировка» требует
`accept_mismatches`, commit без флага запрещён; добавлен тест. Закрыты
Optional 1–6 (нулевые карточки, texts, подсказки, числа тестов, «—»,
дублирование подписей); остались только `ADJUST_OUT` как `danger` и untracked
review-файлы. Полный отчёт:
[`reviews/BROKER_IMPORT_PHASE6B_UI.md`](reviews/BROKER_IMPORT_PHASE6B_UI.md).

**Исправления review Phase 6b UI (`Phase 6b: address UI review findings`):**
R1 закрыт: `duplicatesOnly` теперь учитывает `plannedAdjustments().length === 0`,
поэтому сценарий «все сделки — дубли + PLANNED adjustment + `requires_confirmation`»
показывает `accept_mismatches`, блокирует commit до подтверждения и отправляет
`acceptMismatches=true`; добавлен отдельный тест. Optional: блок карточек
adjustments скрывается при `adjustments_total=0`; убрана всегда-нулевая карточка
`adjustments_skipped` из preview (остаётся в результате); тексты
adjustment-only — «Импортировать изменения», «Корректировки записаны в портфель»,
уведомление «Создано корректировок: N»; подсказки `allow_skips` упоминают
корректировки и вкладку «Корректировки»; подписи направления сведены к
`operationTypeLabel`; числовые значения счётчиков и результата, а также «—» для
цены adjustment покрыты тестами. `ADJUST_OUT` остаётся danger-стилем. Прогоны:
frontend **297 passed**, `npm run build` без предупреждений.

## Phase 6: итог

**Review-статусы:** 6a — [PASS](reviews/BROKER_IMPORT_PHASE6A.md), 6b —
[PASS](reviews/BROKER_IMPORT_PHASE6B.md), 6b UI —
[PASS](reviews/BROKER_IMPORT_PHASE6B_UI.md). **Финальный review Phase 6 —
[PASS](reviews/BROKER_IMPORT_PHASE6_FINAL.md): Required нет; реальный импорт
выполнен 2026-11-22 (A2/B2 приняты, `allow_skips+accept_mismatches`
использовались).** История первичного `FAIL` сохранена ниже и снята в re-review
6c.

**Финальный dry-run полной цепочки 2022 → 2026 на временной БД:** позиции на
**2026-10-31** дают **0 расхождений по всем не-фондам**. Остались только
фонды `FXUS` 50 и `TMOS@` 10000 — ожидаемо. Приёмка 2025: **161 сделка + 2
adjustment**, позиции сходятся для 40 из 41 ISIN (только `TMOS/TQTF`).
Важно: этот dry-run выполнен с fake/local MOEX и проверяет только `outgoing`
2026-10-31. Отдельный full-history тест с реальными формами ошибок
(`MoexNotFound`/`MoexParseError`) покрывает A2; cost basis он по-прежнему не
проверяет.

| Год | Созданные корректировки |
|---|---|
| 2023 | `VKCO` +10; `US5603172082` −10 |
| 2024 | `VTBR` −99980 |
| 2025 | `OZON` +2; `OZONOLD` −2 |
| 2026 | `T` +36 |

`OZONOLD`/`US5603172082` закрываются этими `ADJUST_OUT`; `VTBR −99980`
относится к 2024. Финальные прогоны: backend **788 passed**, frontend **298
passed**, `ruff`/`format`/build и `alembic check` зелёные.

### Реальный импорт 2022–2026 (2026-11-22) — выполнен

- Backup reset: `backend/data/backups/investments-20261122-120209.db`
  (163 840 B, integrity ok).
- Дополнительный backup:
  `C:\Users\nikit\AppData\Local\Temp\opencode\investments-before-broker-import.db`
  (163 840 B).
- Live DB: 335 872 B, SHA `67F86CAF…DEA1F9E`, integrity ok.

| Год | Импортировано | Пропущено | Adjustments |
|---|---:|---:|---|
| 2022 | 2 | 41 | 0 |
| 2023 | 27 | 19 | `VKCO IN 10` |
| 2024 | 118 | 12 | `VTBR OUT 99980` |
| 2025 | 159 | 8 | `OZON IN 2` |
| 2026 | 167 | 8 | `T IN 36` |

Все пять импортов завершились с exit 0. Итог: **477 операций** (473 BUY,
3 `ADJUST_IN`, 1 `ADJUST_OUT`), **37 активов**, **36 алиасов**, 8 амортизаций,
1 snapshot, `income=0`, `quotes=0`.

Финальные позиции на **2026-10-31**: 0 расхождений по всем не-фондам; фонды
`FXUS` 50 и `TMOS@` 10000 ожидаемо отсутствуют. Повторный commit 2026 — no-op.
Котировки появятся после `quotes/refresh` при старте приложения; ожидаемые
купонные доходы при refresh — штатное поведение MOEX, не импорт раздела 2.
Cost basis `OZON`/`VKCO` после конвертаций приблизителен (B2).

### Первичный финальный review Phase 6 (2026-11-22, `8b2f6bd`) — исторический

Полный отчёт: [`reviews/BROKER_IMPORT_PHASE6_FINAL.md`](reviews/BROKER_IMPORT_PHASE6_FINAL.md).
Первый вердикт **FAIL** для реального импорта; Critical 2, Required 5.
Снят в re-review 6c ниже (A2/B2); сохранён для истории.

**Critical:**

1. Реальный MOEX не находит `US5603172082` (VK GDR, 2022) и `OZONOLD` (2023):
   `MoexNotFound`. Fallback создания актива из 4.1/строки сделки нет,
   `POST /api/assets` тоже идёт в MOEX, UI-маппинг показывает только
   `UNRESOLVED`. Strict import падает на 2022/2023; `allow_skips` теряет
   историю, а финальная сверка 2026 всё равно 0, потому что обе бумаги к 2026
   закрыты (`outgoing=0`). Dry-run с fake/local MOEX это не проверяет.
2. Cost basis конверсий: `OZON` после `ADJUST_IN 2` имеет cost 0; `VKCO`
   после `US→VKCO` занижен (~3 755,80 ₽ вместо ~7 045 ₽). Документация
   называет это quantity-only, но avg price/invested/график будут неверны;
   без reset/повторного импорта не исправить. Нужно продуктовое подтверждение
   или перенос basis.

**Required:** late deals 2026 (`2025-12-30`, 6 шт.) ломают повторный preview
(6 opening mismatch, `can_commit=False`); `build_adjustments` может
замаскировать identity-broken 3.1; финальная сверка не покрывает закрытые
позиции/годы/cost; документация overclaim «0/готово»; UI/API не даёт
fallback для `WILL_CREATE` при `MoexNotFound`.

**Можно после merge:** N bondization, repair snapshots, даты adjustments,
`ALREADY_APPLIED`-quantity, частичный bond adjustment, fund-детекция, REPO
cost basis, мёртвый код, server body limit/XML hardening, responsive/a11y,
`compare_server_default`.

### Итоговый статус Phase 6

**PASS — реальный импорт 2022–2026 выполнен.** A2/B2 приняты: closed
`MoexNotFound` пропускается; open старые бумаги пропускаются с
`allow_skips=True`; cost basis quantity-only. С `allow_skips+accept_mismatches`
импортированы 477 операций, финальные количества 2026 сходятся по не-фондам,
`income=0`, повторный commit no-op. Все 4 Required качества закрыты в
`0c0f7f4`/`e799f46`: frontend-контракт (`final_quantity`/`closed`), A2 `None`,
A2 full-history test, статус плана. Остаточные фонды: `FXUS` 50 и `TMOS@`
10000. Котировки ожидают `quotes/refresh`; `quotes=0` сейчас — нормальное
состояние после reset, не ошибка импорта.

### Phase 6c. Закрытые бумаги и chain-фиксы

**Выполнено (`Phase 6c: closed delisted positions and chain fixes`):**

- **A2:** `MoexNotFound` при **явном** итоговом остатке 3.1 = 0 пропускает
  сделки с warning `DELISTED_OR_FOREIGN_CLOSED` **без `allow_skips`**; если
  остаток > 0 — strict `IMPORT_ASSET_UNRESOLVED`, с флагом — skip+warning.
  Preview помечает такие активы `closed=True`/`final_quantity=0`; fallback-актив
  не создаётся. В первичном 6c `final_quantity is None` тоже пропускался — это
  было шире A2; исправлено в `0c0f7f4` (Required 2).
- **Chain:** закрытый ISIN без истории в БД (`opening_db=0`, `outgoing=0`, нет
  сделок) даёт `OK`/warning, не `MISSING_IN_DB`.
- **Late deals:** `opening_db` исключает операции текущего отчёта по `external_id`
  (deals и adjustments), поэтому повторный preview 2026 не даёт late-deal mismatch.
- **Identity 3.1:** при `incoming + credited - debited != outgoing` adjustment не
  создаётся, остаётся `BALANCE_INCONSISTENT` error.
- **Full-history тест:** `test_broker_import_full_chain.py` на локальных отчётах
  2022–2026 (skip, если каталога нет) проверяет количества по каждому году,
  `income=0`, повторный no-op. В первичном 6c он использовал `ReportMoexClient`,
  который резолвит **все** коды из 4.1, поэтому A2-путь с `MoexNotFound`/
  `MoexParseError` не был покрыт; сценарий добавлен в `0c0f7f4` (Required 3).
- **B2:** cost basis корректировок не переносим; avg/invested после конвертаций
  приблизительны — зафиксировано в `BROKER_IMPORT.md` и ограничениях.

**Dry-run полной цепочки (fake MOEX по 4.1, temp DB):** 2022 — 43 сделки
(5 import/38 skip), adjustments 0; 2023 — 46 (30/16), `VKCO IN 10` +
`US5603172082 OUT 10`; 2024 — 130 (119/11), `VTBR OUT 99980`; 2025 — 167
(161/6), `OZON IN 2` + `OZONOLD OUT 2`; 2026 — 175 (168/7), `T IN 36`.
Позиции на `period_to` совпадают с 3.1 для всех не-фондов; фонды `FXUS`/`TMOS`
остаются вне приложения; `income=0`; повторный commit 2026 — no-op.
Прогоны на `1fbfabf`: backend **786 passed**, frontend **297 passed**,
`ruff`/build/`alembic check` чисто; `schema.ts` отставал на 4 строки (исправлено
в `e799f46`).

### Первичный re-review Phase 6c (`1fbfabf`, 2026-11-22) — исторический

Полный отчёт: [`reviews/BROKER_IMPORT_PHASE6_FINAL.md`](reviews/BROKER_IMPORT_PHASE6_FINAL.md).
Вердикт **PASS WITH FIXES**, Critical нет; реальный импорт разрешён **условно**.
4 Required закрыты в следующем коммите.

- **A2 + real MOEX:** `US5603172082`/`OZONOLD`/`NBIS`/`NL0009805522` →
  `MoexNotFound`; `ENPG`/`RU000A108L81` → `MoexParseError`. С
  `allow_skips=True, accept_mismatches=True` импорт 2022→2026 проходит;
  финальные количества 2026 — только фонды `FXUS`/`TMOS@`; `income=0`;
  повторный commit 2026 — no-op. Повторный preview 2026 при пропущенной
  `RU000A108L81` — `can_commit=False` (MISSING), хотя commit no-op.
- **Ограничения:** `allow_skips` глобальный (пропускает не только VK GDR);
  промежуточные позиции 2022–2024 по пропущенным бумагам не сверяются;
  cost basis конверсий приблизителен (B2).
- **Required (все закрыты в `0c0f7f4`/`e799f46`):** (1) `schema.ts`/`models.ts`
  не знали `final_quantity`/`closed`; (2) `_resolve_assets` при
  `final_quantity is None` auto-skip шире A2; (3) full-history test не проверял
  A2 с `MoexNotFound`/`MoexParseError`; (4) верхняя строка плана была «готово к
  реальному импорту».
- **Разрешение:** запускать с флагами после backup, с проверкой warnings и
  финальной сверкой; не запускать, если нужен строгий/чистый repeat preview,
  промежуточная история или корректный cost basis.

### Phase 6c. Address final review findings — ✅ PASS

- **A2 `final_quantity is None`:** auto-skip только при явном `outgoing == 0`.
  Для `None` без `allow_skips` — безопасная `IMPORT_ASSET_UNRESOLVED`; с флагом
  — skip+warning. Открытые/неизвестные бумаги не маскируются; тест
  `test_unknown_final_quantity_is_not_auto_skipped`.
- **Full-history с реальными ошибками MOEX:** добавлен
  `ErroringReportMoexClient` (`MoexNotFound` для `US5603172082`/`OZONOLD`/
  `NBIS`/`NL0009805522`, `MoexParseError` для `ENPG`/`RU000A108L81`). Цепочка
  2022→2026 с `allow_skips=True, accept_mismatches=True`: closed skip+warning,
  финальные количества 2026 по не-фондам совпадают, фантомных позиций нет,
  `income=0`, повторный commit — no-op. Тест
  `test_full_chain_with_real_moex_error_shapes`; chain gate откладывается до
  резолва неизвестных финальных активов. Повторный preview 2026 при пропущенной
  `RU000A108L81` остаётся `can_commit=False` (MISSING), хотя commit no-op.
- **Frontend-контракт:** `schema.ts` перегенерирован из OpenAPI (diff **0**),
  `models.ts` знает `final_quantity`/`closed`, UI помечает закрытый актив и
  нулевой финальный остаток. Frontend **298 passed**, `npm run build` чистый.
- **Статус:** верхняя строка плана, README и progress — «условно готово к
  реальному импорту». `allow_skips` глобальный; промежуточная история
  пропущенных бумаг не сверяется; cost basis `OZON`/`VKCO` приблизителен (B2).
- **Итог:** Required нет, **PASS**. Backend **788 passed**, frontend **298**,
  `ruff`/build/`alembic check` чистые. Запуск с
  `allow_skips=True, accept_mismatches=True` разрешён после backup, проверки
  warnings и финальной сверки количеств; чистый repeat preview, промежуточная
  история и корректный cost basis не гарантируются.

