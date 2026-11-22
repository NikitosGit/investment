# Ревью этапа 3: API и CLI импорта брокерского отчёта

- **Ветка:** `feature/broker-import`
- **Коммиты:** `42d284e` (Stage 3: broker import API and CLI) → `0e3d5e0` (Stage 3: address review findings)
- **Дата ревью:** 2026-11-20 (re-review `0e3d5e0` — 2026-11-20)
- **Ревьюер:** независимый субагент (этап 3)
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md), §8, §9, §14
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущий этап:** [`BROKER_IMPORT_STAGE_2C.md`](BROKER_IMPORT_STAGE_2C.md) — PASS
- **Scope:** `backend/app/api/routes/imports.py`, `backend/app/schemas/broker_import.py`,
  `backend/app/scripts/import_broker_report.py`, `backend/app/services/broker_import_asset_map.py`,
  `backend/app/services/broker_import_upload.py`, `backend/app/services/broker_import_commit.py`,
  изменения `api/router.py`, `core/errors.py`, `tests/conftest.py`, `test_openapi_contract.py`,
  `backend/tests/test_broker_import_api.py`, `test_import_broker_report_cli.py`

## Вердикт

**PASS** — после re-review `0e3d5e0` Critical и Required не осталось: R1 закрыт
(невалидный `asset_map` → 400, несуществующий id → 400, `OverflowError`/`RecursionError`
больше не выходят из endpoint). API-контракт, гейты, hash-защита, лимиты загрузки,
отсутствие обхода сервиса, CLI и scope коммита — в порядке. Остались только Optional/Nit,
не блокирующие этап 4.

Историческая оценка первичного ревью `42d284e`: **PASS WITH FIXES**, один Required (R1).

## Проверки

| Проверка | Результат |
|---|---|
| `pytest tests/test_broker_import_api.py tests/test_import_broker_report_cli.py tests/test_openapi_contract.py -q -o addopts=""` | **34 passed** (18 + 7 + 9), 34.5 s |
| Весь backend `pytest -q -o addopts=""` | **703 passed**, 1 warning, 327 s |
| `ruff check app tests` / `ruff format --check` | All checks passed / 162 files already formatted |
| Мутация: убрать проверки размера в `_read_upload` (`file.size` + `read(MAX+1)`) | 1 failed (`test_preview_rejects_file_over_20_mb`) |
| Мутация: отключить проверку `expected_sha256` | 1 failed (`test_commit_with_mismatched_sha256_is_rejected`) |
| Проба: `asset_map={"SBERP": 10**100}` через `commit_import` | `OverflowError: Python int too large to convert to SQLite INTEGER` |
| Проба: `parse_asset_map("["*3000 + "]"*3000)` | `RecursionError: maximum recursion depth exceeded` |
| Проба: путь API `/commit` с этим map | исключение выходит из endpoint (в проде — 500, см. R1) |
| Scope | 11 файлов: 9 backend + прогресс + OpenAPI-тест; нет frontend/миграций/PII/реального отчёта/`docs/reviews/*` |

Реальный отчёт не использовался: фикстура `tbank_2025_sanitized.xlsx`, MOEX подменён fake-клиентом,
сеть не вызывается, БД — временная из `conftest` (`DATABASE_URL` с `tmp`-каталогом). Запись в
рабочую БД не производилась.

## Повторное ревью `0e3d5e0`

Проверены только исправления R1/Optional из этого отчёта и их влияние на контракт.

| Проверка re-review | Результат |
|---|---|
| `pytest tests/test_broker_import_api.py tests/test_import_broker_report_cli.py tests/test_openapi_contract.py -q -o addopts=""` | **57 passed**, 41 s |
| Весь backend `pytest -q -o addopts=""` | **726 passed**, 1 warning |
| `ruff check app tests` / `ruff format --check` | All checks passed / 163 files formatted |
| R1: `{"SBERP": 10**100}` (API и `commit_import`) | 400 `IMPORT_ASSET_MAP_INVALID`, без записи |
| R1: глубокий JSON `"["*3000` | 400 `IMPORT_ASSET_MAP_INVALID` (`RecursionError` пойман) |
| R1: несуществующий id `999999` (preview/commit/CLI) | 400 `IMPORT_ASSET_UNRESOLVED`, без записи |
| R1: bool/float/str/0/-1/дубли/код 65/1001 записей | 400, parametrized-тесты |
| Optional: ZIP > 200 МБ / > 10 000 частей | 413 `IMPORT_FILE_TOO_LARGE` (monkeypatch-тесты обоих лимитов) |
| Optional: CLI `--expected-sha256` mismatch/match | 409/exit 1 и exit 2 соответственно |
| Optional: CLI отсутствующий файл | basename в stderr, полного пути нет |
| Scope | 10 файлов: 6 backend + 3 теста + прогресс; нет frontend/миграций/PII/реального отчёта |

### R1 — закрыт

- `broker_import_asset_map.py:29-34` — лимиты `10_000` символов, `1_000` записей, код `64`,
  id `1..2_147_483_647`; `:75-93` — размер и `json.loads` с `object_pairs_hook`; ловятся
  `_DuplicateKey`, `JSONDecodeError`, `RecursionError`, `ValueError`, `TypeError`,
  `OverflowError`; `:132-144` — bool/float/str/диапазон; `:126-127` — дубли после uppercase.
- `validate_asset_map_ids` (`:153-174`) проверяет существование через `select(Asset.id)` до
  построения preview/commit; роуты вызывают её до `_read_upload`/`_parse_report`
  (`imports.py:64,93`), CLI — в `_preview` (`import_broker_report.py:215-217`), `commit_import`
  переиспользует ту же функцию. Огромный id до `session.get`/SQLAlchemy больше не доходит.
- Все ошибки — `400 IMPORT_ASSET_MAP_INVALID` / `400 IMPORT_ASSET_UNRESOLVED` с безопасными
  деталями (`reason` — только имя класса, код усечён до 64), без traceback/путей/SQL.

### Optional — что закрыто

Закрыты: ZIP-лимиты 200 МБ/10 000 частей до `openpyxl` и общий
`broker_import_upload.py`; лимиты 20 МБ/`.xlsx` больше не дублируются; CLI
`--expected-sha256`; basename в `OSError`; `deepcopy` `ParsedReport`; тесты на пустой файл,
413 для commit/CLI, ZIP-лимиты, CLI error/sha/path, несуществующий id и огромный id в сервисе.

Остались (не блокируют):

1. **Нет теста именно на лимит 10 000 символов.** Набор 1001 записи занимает ~9 901 символ,
   поэтому проверяется лимит записей, а ветка `len(raw) > MAX_ASSET_MAP_CHARS` не исполняется;
   добавить payload > 10 КБ.
2. **Коды 422 по-прежнему расходятся с планом §9**: наружу идут `SHEET_NOT_FOUND`/
   `SECTION_NOT_FOUND`/`HEADER_NOT_FOUND`/`PERIOD_NOT_FOUND`/`ROW_INVALID` (`imports.py:174-184`),
   в `ErrorCode` их нет; `FILE_INVALID` переименован в `IMPORT_FILE_INVALID`. Унифицировать или
   задокументировать для этапа 4.
3. **CLI `_fail` отдаёт `error.details` без фильтра** (`import_broker_report.py:111-114`), в отличие
   от API (`imports.py:180-184`); для `PERIOD_NOT_FOUND` в `details` может попасть `text` строки.
   Не PII, но стоит выровнять. Невалидный UTF-8 в файле `asset_map` даёт общий
   `INTERNAL_ERROR`/exit 1, а не `IMPORT_ASSET_MAP_INVALID`.
4. **ZIP-лимит не закрывает XML entity expansion** (billion laughs внутри одного member):
   `uncompressed` ограничен 200 МБ, но разворачивание сущностей при разборе XML — отдельный
   вектор; при необходимости использовать defusedxml/лимит сущностей.
5. **`validate_asset_map_ids` без `session.no_autoflush`** (`asset_map.py:165`) — при вызове из
   сервиса с незакоммиченными активами preview может сделать autoflush; в API/CLI сессия свежая,
   поэтому сейчас не проявляется.
6. **Дублирование валидации в commit:** роут валидирует map, затем `commit_import` валидирует
   повторно (два `SELECT` на запрос); можно принять как защиту для прямых вызовов сервиса.

## Что проверено

### 1. API-контракт

- `preview` — multipart `file` + опциональный `asset_map`, read-only, возвращает `sha256`,
  период, брокер, счётчики, сделки, активы, цепочку, issues, `chain_ok/can_commit/
  requires_confirmation` (`imports.py:47-68`, `broker_import.py:236-273`). Состав ответа
  совпадает с `BrokerImportPreview` сервиса 2b/2c; лишних/потерянных полей нет.
- `commit` — `file`, `asset_map`, `allow_skips`, `accept_mismatches`, `expected_sha256`
  (`imports.py:71-108`), передаёт всё в `commit_import`; сам не делает `commit`/`rollback` —
  транзакцией владеет сервис 2c. Гейты `allow_skips`/`accept_mismatches` не дублируются в роуте.
- `expected_sha256` сравнивается с SHA-256 сырых байтов **до** парсинга и записи
  (`imports.py:90-99`); несовпадение → `409 IMPORT_CONFLICT`, в `details` только две хэш-строки.
  Ошибка не приводит к записи (тест + counts).
- OpenAPI: пути, `multipart/form-data`, ровно ожидаемые поля и `required=["file"]`
  (`test_openapi_contract.py:194-221`); деньги/цены `BrokerDealOut` — строки
  (`test_openapi_contract.py:80`); существующие схемы не ослаблены, `set(paths)` обновлён.
- `sha256` в preview считается по тем же байтам, что и hash в commit; значения совпадают в тестах.

### 2. Ошибки

- `BrokerReportError` переводится в `AppError` с безопасным сообщением; `details` фильтруются
  по белому списку `row/section/code/sheet/columns/available` (`imports.py:171-190`), поэтому
  `text`, `reason`, пути и текст исключений наружу не попадают. `FILE_INVALID` → 400;
  row-level коды → 422; прочие → 400.
- Непредвиденный сбой парсера → `400 IMPORT_FILE_INVALID` с `error_type`, полный traceback только
  в лог (`imports.py:157-168`). Общий обработчик приложения не отдаёт внутренности.
- `MAX_UPLOAD_BYTES` проверяется по `file.size` и повторно по фактически прочитанным байтам
  (`imports.py:126-132`) — до `load_workbook`; 413 `IMPORT_FILE_TOO_LARGE`, 400
  `IMPORT_FILE_INVALID` для пустого/битого/запароленного файла.
- 409 (chain mismatch, hash mismatch), 413, 422, 400 проверены реальными запросами; stack trace
  в теле нет. `IMPORT_CONFLICT`/MOEX-ошибки сервиса 2c уже безопасны.

### 3. Загрузка

- Обход по расширению невозможен: проверяется суффикс `.xlsx` (регистронезависимо) и затем
  содержимое реально парсится; `Content-Type` не является основанием для доверия.
- Запароленный OLE2-контейнер и мусорные байты дают 400 без `BadZipFile`/traceback в ответе;
  пустой xlsx без разделов → 422. Имя файла в ошибке — только для диагностики.
- Лимит 20 МБ — по сжатому файлу; см. Optional 1 про распакованный размер/zip bomb и про то, что
  multipart успевает спулить тело до проверки в роуте.

### 4. Деньги, даты, Pydantic, OpenAPI

- `Decimal` → строки: деньги `0.01` (2 знака), цены `0.000001` (6), через существующие
  `format_money`/`format_price`; `float` на границе нет.
- `date`/`time` остаются нативными типами Pydantic v2; `OperationType`, `PriceType`,
  `DealStatus`, `AssetResolution`, `ChainStatus`, `Severity` — StrEnum, сериализуются строками.
- `ApiModel` (`from_attributes=True`) переиспользован; схемы только читают dataclass-контракт
  сервиса, ORM наружу не течёт. Существующие схемы/маршруты не изменены, полный suite зелёный.

### 5. CLI

- По умолчанию preview (`args.commit` выключен, `--preview/--commit` взаимоисключающие);
  preview использует `SessionLocal`, но сервис read-only; commit создаёт `MoexClient` и закрывает
  его в `finally`, сессия — в `with` (`import_broker_report.py:172-216`).
- Exit codes: 0 — preview готов/commit успешен, 2 — preview не готов или нет новых сделок,
  1 — ошибка файла/отчёта/БД. `--json` пишет результат в stdout, ошибки — в stderr; человеческий
  вывод содержит только счётчики, период, SHA и issues.
- `--asset-map` принимает inline JSON и файл; валидация общая с API. Тесты используют временную БД
  из `conftest`, не рабочую; commit-тест проверяет `client.closed` и фактические строки в БД.
- Пути/PII: см. Optional 4 (сообщения `OSError` содержат путь).

### 6. Тесты

- Не тавтологичны: проверяют точные счётчики фикстуры (167/159/7/1), статусы цепочки OZON,
  реальные строки операций/активов/алиасов, отсутствие частичных записей, коды и `details` ошибок.
- Реально проверяются 409 (два сценария), 413, 422, 400, asset_map (7 невалидных вариантов +
  alias/existing), SHA mismatch без записи, CLI (preview/commit/map-file/exit codes).
- Мутации размера и hash-проверки падают, как ожидается. Кэш парсинга не скрывает поломку
  парсера в целом (у парсера свои тесты, а 422-тест проходит реальный workbook через endpoint),
  но happy-path API/CLI подменяют `parse_tbank_report` — см. Optional 6.

### 7. Коммит

Только scope 3: четыре новых backend-модуля, роутер, `ErrorCode` (`IMPORT_FILE_INVALID`,
`IMPORT_FILE_TOO_LARGE`), conftest, API/CLI/OpenAPI-тесты, прогресс. Нет frontend, миграций,
реального отчёта, PII, чужих `docs/reviews/*`. Единственное пограничное — в прогресс заодно
попал re-review 2c (docs-only, Nit 7).

### 8. `conftest.py`

- `_reset_database` и временный `DATABASE_URL` не изменены; session-scoped `broker_report`
  не трогает БД и только кэширует разбор фикстуры. Изоляция сохранена, полный suite (703) зелёный.
- Риск: `ParsedReport` не frozen (`models.py:171`), объект общий для сессии; сейчас сервис его не
  мутирует, но будущая мутация протечёт между тестами (Optional 7).

## Critical

Нет.

## Required

### R1. Некорректный `asset_map` может дать необработанный 500 вместо 400 — ✅ закрыт в `0e3d5e0`

- **Где:** `backend/app/services/broker_import_asset_map.py:27-35` — ловится только
  `json.JSONDecodeError`; `:53-67` — принимается любое положительное целое без верхней границы.
  Дальше `broker_import_commit.py:82` вызывает `_validate_asset_map`, а `:229` делает
  `session.get(Asset, asset_id)`.
- **Воспроизведено (1):** `commit_import(..., asset_map={"SBERP": 10**100})` →
  `OverflowError: Python int too large to convert to SQLite INTEGER`. `_validate_asset_map`
  вызывается **до** `try` (try начинается на `:124`), исключение выходит из сервиса и из
  endpoint; в проде общий handler отдаёт 500 `INTERNAL_ERROR` вместо 400. Через API это
  доступно из формы `asset_map`, через CLI — `INTERNAL_ERROR`/exit 1.
- **Воспроизведено (2):** `parse_asset_map("[" * 3000 + "]" * 3000)` →
  `RecursionError: maximum recursion depth exceeded` (JSON глубже лимита рекурсии Python).
  `preview` (`imports.py:64`) и `commit` (`:104`) вызывают его вне `try` → 500.
- **Почему это Required:** нарушен контракт «невалидный `asset_map` → 400» и требование
  безопасных ошибок; вход полностью контролируется клиентом. Путь «валидный, но несуществующий
  id» реализован (`IMPORT_ASSET_UNRESOLVED`, 400), но не покрыт тестом.
- **Исправление:** ограничить id диапазоном SQLite INTEGER (`1..2**63-1`) в `parse_asset_map`
  (общая точка API/CLI) и/или обернуть `_validate_asset_map`/`json.loads` в `AppError`
  (`BAD_REQUEST`/`IMPORT_ASSET_UNRESOLVED`, 400), ловить `RecursionError`/`ValueError`.
  Добавить регрессии: огромный int → 400 без записи; глубокий JSON → 400; несуществующий id → 400.

## Optional

Закрыты в `0e3d5e0`: ZIP-лимиты 200 МБ/10 000 частей, общий upload-модуль, CLI
`--expected-sha256`, basename в `OSError`, `deepcopy` `ParsedReport`, тесты на пустой файл,
413 commit/CLI, ZIP-лимиты, CLI error/sha/path, несуществующий id и огромный id. Ниже —
исторический список первичного ревью; актуальные остатки — в разделе «Повторное ревью».

1. **Zip bomb / распакованный размер.** Лимит 20 МБ (`imports.py:32,126-132`) ограничивает только
   сжатый файл; `grid.py:74-78` открывает `load_workbook(read_only=False)`, а `:55-63` разворачивает
   все merged ranges в память. 20 МБ xlsx может распаковаться в сотни МБ/ГБ и уронить процесс.
   Стоит проверять суммарный uncompressed size/число членов zip и/или ограничить строки/колонки.
   Отдельно: multipart тело спуливается до входа в endpoint, поэтому 413 не защищает диск.
2. **Коды ошибок 422 расходятся с планом §9.** Вместо `IMPORT_SECTION_MISSING`/`IMPORT_ROW_INVALID`
   наружу идут `SHEET_NOT_FOUND`/`SECTION_NOT_FOUND`/`HEADER_NOT_FOUND`/`PERIOD_NOT_FOUND`/
   `ROW_INVALID` (`imports.py:174-184`); в `ErrorCode` из них нет ни одного, а `FILE_INVALID`
   переименован в `IMPORT_FILE_INVALID`. Для этапа 4 лучше унифицировать или явно задокументировать.
3. **Валидация `asset_map` после парсинга.** `preview` парсит файл (дорого) и только потом
   разбирает `asset_map` (`imports.py:62-64`); CLI делает наоборот (`import_broker_report.py:91-93`).
   Стоит валидировать опции до `_parse_report`, чтобы невалидный map не стоил 28 с.
4. **CLI печатает путь и сырые parser-details.** `OSError` → `f"...: {error}"` содержит полный путь
   (`import_broker_report.py:103-109,143-147`); `_fail` отдаёт `error.details` без фильтра
   (`:280-295`), тогда как API фильтрует (`imports.py:180-184`). Для CLI это не критично
   (путь ввёл сам пользователь), но стоит выровнять с API.
5. **У CLI нет `--expected-sha256`.** Preview и commit — разные запуски; файл между ними можно
   заменить, защиты как в API нет. Добавить флаг, если CLI будет использоваться для реального импорта.
6. **Пробелы в тестах.** Нет API/CLI-тестов на пустой файл, 413 для commit, 20 МБ для CLI,
   валидный-но-несуществующий `asset_id` (400), commit без флагов (exit 1), read-only для CLI.
   Главное: happy-path API/CLI подменяют `parse_tbank_report` (`test_broker_import_api.py:77-82`,
   `test_import_broker_report_cli.py:64-73`), поэтому связка «байты → парсер» проверяется только
   422-тестом; достаточно одного маленького реального workbook в happy-path.
7. **Session-scoped `broker_report` и мутабельность.** `ParsedReport` не frozen; кэш общий на сессию.
   Сейчас безопасно, но лучше frozen/`deepcopy`, иначе будущая мутация скроет ошибку в другом тесте.
8. **Дублирование лимитов.** `MAX_UPLOAD_BYTES`/`_XLSX_SUFFIX` продублированы в API и CLI
   (`imports.py:32-33`, `import_broker_report.py:41-42`) — разъедутся при изменении.

## Nit

1. ~~`parse_asset_map` молча перезаписывает код при регистровом дубле~~ — закрыто в `0e3d5e0`
   (`normalize_asset_map` отклоняет дубли после uppercase).
2. `imports.py:179` — `str(error.code) in _ROW_LEVEL_CODES` (строки против StrEnum); работает,
   но лучше сравнивать enum-члены.
3. `--preview` сохраняется в `args.preview` и нигде не читается (`import_broker_report.py:52-56,96`);
   поведение по умолчанию неявное — использовать флаг или закомментировать.
4. `test_broker_import_api.py:169` — `severity in {"warning","error"}` почти тавтологично;
   точные счётчики уже проверены выше, можно проверять конкретный issue.
5. Коммит `42d284e` без тела; по политике проекта стоит перечислять, что вошло (API/CLI/лимиты).
6. В прогресс вместе со stage 3 попал re-review 2c (docs-only); лучше отдельным docs-коммитом.

## Итог

Контракт этапа 3 соответствует сервису 2c: preview строго read-only, commit идёт только через
`commit_import` с одной транзакцией, hash проверяется до записи, лимиты 20 МБ/200 МБ и число
частей ZIP — до `openpyxl`, `asset_map` валидируется до парсинга и SQLAlchemy, ошибки не содержат
внутренностей, CLI по умолчанию preview и корректно закрывает client/session. R1 закрыт в
`0e3d5e0`; Critical/Required не осталось. Тесты targeted 57, весь backend 726, ruff чисто.
Этап готов для frontend; остатки — только Optional/Nit (тест лимита 10 КБ, коды 422 vs план §9,
CLI-details, XML entity expansion).
