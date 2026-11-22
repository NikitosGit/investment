# Ревью этапа 2a: модель, миграция и транзакционная поддержка активов

- **Ветка:** `feature/broker-import`
- **Коммиты:** `dbd55ce` (Stage 2a) → `356a2db` (Stage 2a: address review findings)
- **Дата ревью:** 2026-11-18 (re-review `356a2db` — 2026-11-18)
- **Ревьюер:** независимый субагент (этап 2a)
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md), §5 (модель данных), §8 (backend-сервис), §10 (сброс базы)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Scope:** `backend/app/core/enums.py`, `backend/app/db/models/{__init__,operation,broker_alias}.py`, `backend/app/db/migrations/versions/4f6a9c1d2e3b_operation_import_fields_and_broker_.py`, `backend/app/schemas/operation.py`, `backend/app/scripts/reset_portfolio.py`, `backend/app/services/asset_service.py`, `backend/tests/{test_asset_transactions,test_migrations,test_models,test_reset_portfolio,test_operations_api}.py`, `docs/BROKER_IMPORT_PROGRESS.md`

## Вердикт

**PASS**

Critical нет, Required нет. Единственный Required первичного ревью (`commit=False` откатывал транзакцию вызывающего) закрыт в `356a2db`: `rollback()` выполняется только при `commit=True`, ошибка при `commit=False` пробрасывается без изменения сессии, логика вынесена в `_persist_new_asset`/`_apply_refresh`. Проверено тестами и независимым воспроизведением. Optional 1-7 закрыты, Optional 8 (`compare_server_default`) осознанно отложен и задокументирован. Новых замечаний уровня Required/Critical исправления не внесли.

Первичное ревью `dbd55ce` — `PASS WITH FIXES`: миграция корректна и обратима, backfill работает, SQLite batch не теряет CHECK-констрейнты и индексы, `server_default='MANUAL'` согласован с моделью, unique alias назван явно, `delete_asset` и `reset_portfolio` удаляют alias без обхода FK, схема API расширена только `source`, `external_id` наружу не отдаётся, коммит строго в scope 2a.

## Повторное ревью `356a2db`

Проверен только коммит исправлений (9 файлов: миграция, модели `operation`/`broker_alias`, `reset_portfolio.py`, `asset_service.py`, 3 тестовых файла, прогресс); поведение остального scope не менялось.

- **Required закрыт.** `backend/app/services/asset_service.py:138-145, 209-216`: `except Exception` вызывает `session.rollback()` только при `commit=True`; при `commit=False` сессия не трогается. Работа с БД вынесена в `_persist_new_asset` (`:247-254`) и `_apply_refresh` (`:257-271`) — оба только `flush`, без `commit`/`rollback`. Отказ от SAVEPOINT обоснован: в pysqlite legacy-режиме `RELEASE` внешнего savepoint коммитит данные (документированное ограничение SQLAlchemy для pysqlite), поэтому savepoint внутри сервиса не дал бы изоляции. Контракт «caller владеет транзакцией» теперь описан в docstring, включая судьбу частично сброшенных строк.
- **Независимое воспроизведение:** сценарий из первичного ревью (незакоммиченный `GAZP`, затем ошибка MOEX на `bondization` при `commit=False`) теперь оставляет `GAZP` в сессии; после `rollback()` вызывающего в БД 0 активов и 0 доходов. Для `commit=True` поведение прежнее: ошибка откатывает и актив, и график.
- **Тесты:** добавлены `test_create_failure_without_commit_preserves_caller_work` и `test_refresh_failure_without_commit_preserves_caller_work` (проверяют и сохранность работы вызывающего, и что после его rollback не осталось частичного актива/графика), позитивный `test_create_without_commit_can_be_committed_by_caller`, `test_delete_asset_removes_only_its_broker_aliases`, регрессия `external_id` в create/list/patch, усиленные проверки CHECK/unique/FK/index в `test_migrations.py`.
- **Миграция:** избыточный `ix_operation_external_id` убран из модели и миграции (unique-индекс остаётся), добавлен `ix_broker_asset_alias_asset_id` в модель, миграцию и downgrade. `alembic upgrade head` / `check` / `downgrade -1` / `upgrade head` проходят; в БД остаются `ix_operation_asset_date`, `ix_operation_portfolio_asset_date` и autoindex unique, у alias — `ix_broker_asset_alias_asset_id`.
- **Reset:** docstring модуля и `--help` явно требуют `alembic upgrade head`; поведение и backup не менялись.
- **Прогоны:** targeted (asset_transactions, migrations, models, reset, operations API) — 51 passed; весь backend — **625 passed**; `ruff check`/`ruff format --check` чисто; `alembic check` — «No new upgrade operations detected».
- **Границы:** в коммите нет реального отчёта/PII, import service, API импорта, frontend, фикстур и зависимостей.

## Проверено

### 1. Миграция `4f6a9c1d2e3b`

- `upgrade` с ревизией `690d3381668c`: `operation.external_id VARCHAR(128) NULL`, `operation.source VARCHAR(10) NOT NULL DEFAULT 'MANUAL'`, unique `uq_operation_external_id`, индекс `ix_operation_external_id`, таблица `broker_asset_alias` с PK, unique(`broker`,`code`) и FK `asset_id → asset.id ON DELETE CASCADE` (`fk_broker_asset_alias_asset_id_asset`).
- Backfill: вставленная до миграции операция получает `source='MANUAL'`, `external_id IS NULL`. Проверено и тестом, и вручную на временной БД.
- SQLite batch: после `batch_alter_table` сохранены обе CHECK-констрейнта (`ck_operation_quantity_positive`, `ck_operation_price_positive`), FKs и старые индексы (`ix_operation_asset_date`, `ix_operation_portfolio_asset_date`); данные строк не потеряны. `batch_op` корректно переносит таблицу, `AUTOINCREMENT` не используется.
- `downgrade -1`: таблица alias удалена, `source`/`external_id`, unique и индекс удалены, CHECK и старые индексы сохранились; повторный `upgrade head` проходит, строка операции и `source='MANUAL'` на месте.
- `alembic heads` → `4f6a9c1d2e3b (head)`; `alembic check` → «No new upgrade operations detected» на временной БД.
- `server_default='MANUAL'` в миграции и `server_default=OperationSource.MANUAL.value` в модели рендерятся одинаково (`DEFAULT 'MANUAL'`), nullable/unique/index соответствуют §5. Enum `operationsource` — `native_enum=False`, length 10, как `db_enum`; `MANUAL`/`BROKER` укладываются.
- Unique alias назван явно и одинаково в модели и миграции: `uq_broker_asset_alias_broker_code`; FK-имя в миграции — `op.f(...)`, совпадает с naming convention модели.

### 2. `commit=False` в `asset_service`

- `create_from_moex` (`backend/app/services/asset_service.py:94-145`) и `refresh_asset` (`:196-224`): при `commit=True` — прежнее поведение (`commit` + `refresh`); при `commit=False` — только `flush`, без `commit`/`refresh`. Скрытых commit в `bondization_service.sync_bondization` (только `flush`) и `portfolio_service.ensure_default_portfolio(commit=False)` (только `flush`) нет.
- Тесты реально проверяют транзакционность, а не только возвращаемый объект: второе соединение не видит строку до commit (`test_asset_transactions.py:38-61`), rollback убирает актив, `bond_amortization` и `income` (`:90-117`), rollback после `refresh_asset(commit=False)` возвращает старые `name`/`lot_size` (`:120-146`).
- Мутационная проверка: замена `if commit: session.commit()` на безусловный `commit` роняет `test_create_without_commit_is_only_flushed` и `test_create_bond_without_commit_keeps_schedule_in_transaction` — тесты не тавтологичны.
- **Required 1 (первичное ревью):** на исключении оба метода вызывали `session.rollback()` независимо от `commit`. Закрыт в `356a2db` — см. «Повторное ревью».

### 3. `delete_asset`

- `backend/app/services/asset_service.py:227-249`: alias удаляется явным `delete(BrokerAssetAlias).where(asset_id == ...)` до `session.delete(asset)`; FK не ломается даже при выключенном `PRAGMA foreign_keys`, «чужие» активы не затрагиваются (условие по `asset_id`).
- Порядок alias → income → quote → bond_amortization → asset корректен; проверка `_has_references` (операции/выплаченные доходы) по-прежнему блокирует удаление используемого актива.
- Тест `test_delete_asset_removes_only_its_broker_aliases` создаёт два актива с alias, удаляет один и проверяет, что чужой актив и его alias на месте (`356a2db`).

### 4. `reset_portfolio` без inspector-shim

- `backend/app/scripts/reset_portfolio.py:36-44, 86-91`: `BrokerAssetAlias` включён в `DATA_MODELS` последним среди детей, `asset` удаляется после него — FK-порядок соблюдён. Raw SQL и `inspect(get_bind())` удалены, workaround'ов не осталось.
- Backup создаётся до первой мутации по bind сессии (`:68`), удаления и настройки коммитятся одной транзакцией, ошибка → rollback (`:70-76`); тесты на backup-failure и сбой удаления проходят.
- Повторный запуск: `second.deleted == dict.fromkeys(first.deleted, 0)`, alias и asset = 0 (`test_reset_portfolio.py:182-213`). Портфель и пользовательские настройки сохраняются.
- Требование мигрированной схемы появилось закономерно (таблицы больше не опциональны). Пользовательский путь закрыт: `SQLAlchemyError` в CLI даёт сообщение «база недоступна или не мигрирована… alembic upgrade head» (`:153-159`), backup при этом остаётся, данные не меняются. В `356a2db` предусловие добавлено в docstring модуля (`:11-14`) и в `--help` (`:121-125`); `docs/README.md` по-прежнему без раздела про reset — перенесено в этап 5.

### 5. Схема API

- `OperationResponse.source: OperationSource` (`backend/app/schemas/operation.py:47-74`) заполняется в единственном конструкторе `from_operation`; ответы create/list/patch идут через него (`backend/app/api/routes/operations.py:33,56,68`). Поле аддитивное, существующие поля не менялись, сериализуется как `"MANUAL"` (проверено `test_operations_api.py:110`).
- `external_id` в схемах и роутерах отсутствует (grep по `app/`), в JSON/CSV export не попадает: `export_json` использует `OperationResponse`, CSV — явный список колонок (`backup_service.py:398-424`). Утечки нет.
- `POST/PATCH` принимают прежние `OperationCreateIn`/`OperationUpdateIn`; `source` клиентом не управляется — правильно.

### 6. Тесты

- Модель (`test_models.py:199-275`): default `MANUAL`, round-trip `BROKER`, несколько NULL в unique, конфликт duplicate `external_id`, unique alias по (`broker`,`code`) с разными брокерами. Не тавтологичны, проверяют БД через `IntegrityError`.
- Миграция (`test_migrations.py:98-128`): legacy-схема → данные → upgrade → backfill → downgrade → upgrade; проверяет и колонки, и таблицу, и сохранность строки. Мутация (удаление `server_default`) роняет тест — проверка настоящая.
- Транзакционность: см. §2, мутация «всегда commit» ловится.
- Reset: alias реально создаётся в фикстуре (`test_reset_portfolio.py:73`), counts включают alias, проверяется удаление и повторный запуск. Зависимости от порядка тестов нет: `_reset_database` пересоздаёт схему перед каждым тестом, respx-моки локальны, `fixed_today` — через monkeypatch.
- Пробелы первичного ревью (Optional 2-5) закрыты в `356a2db`: позитивный путь `commit=False` + caller commit, сохранность alias другого актива, регрессия на отсутствие `external_id`, ассерты CHECK/unique/FK/index после batch-миграции.

### 7. Границы коммита

- `git show --stat dbd55ce`: ровно 14 файлов scope 2a — enums, модели, миграция, схема, reset, asset_service, 5 тестовых файлов, прогресс. Нет парсера, import service, API импорта, frontend, фикстуры, реального отчёта, `.env`, зависимостей.
- Реальный отчёт `broker-report-2025-01-01-2025-12-31.xlsx` лежит в рабочем каталоге, но не отслеживается и игнорируется (`.gitignore:29 *.xlsx`); в коммит не попал. PII в диффе нет.
- `git diff --check` по коммиту чист; `ruff check` — «All checks passed», `ruff format --check` — 149 files already formatted; весь backend suite — **622 passed** (253 s). Заявленные в прогрессе числа подтверждены.

### 8. Коммит исправлений `356a2db`

- `git show --stat 356a2db`: 9 файлов — миграция `4f6a9c1d2e3b`, модели `operation`/`broker_alias`, `reset_portfolio.py`, `asset_service.py`, `test_asset_transactions.py`, `test_migrations.py`, `test_operations_api.py`, прогресс. Нет реального отчёта/PII, парсера, import service, API импорта, frontend, фикстур, зависимостей.
- `git diff --check` чист; targeted 51 passed; весь backend — **625 passed**; `ruff` чисто; `alembic upgrade head` / `check` / `downgrade -1` / `upgrade head` проходят.
- Поведение `commit=True` не изменилось (ошибка по-прежнему откатывает актив и график), reset по-прежнему создаёт backup до удаления и требует `--yes`.

## Critical

Нет.

## Required

Нет. Единственный Required первичного ревью закрыт в `356a2db`.

1. ~~**`asset_service.py:135-145` и `:206-224` — `commit=False` на ошибке откатывал транзакцию вызывающего.**~~ **Закрыто.**
   Было: `except Exception` безусловно вызывал `session.rollback()`, поэтому незакоммиченная работа вызывающего исчезала, а последующий `commit()` мог зафиксировать только новые строки. Стало: `rollback()` только при `commit=True`; при `commit=False` исключение пробрасывается без изменения сессии, работа с БД вынесена в `_persist_new_asset`/`_apply_refresh`. Покрыто тестами на `create_from_moex` и `refresh_asset`, воспроизведение из ревью проходит.

## Optional (статус после `356a2db`)

| № | Замечание | Статус |
|---|---|---|
| 1 | Избыточный `ix_operation_external_id` при unique | ✅ убран из модели, миграции и downgrade; unique-индекс остаётся |
| 2 | Нет регрессии на отсутствие `external_id` в API | ✅ create/list/patch |
| 3 | Тест миграции не фиксирует CHECK/unique/FK/index | ✅ ассерты после upgrade и downgrade, включая отсутствие `ix_operation_external_id` |
| 4 | Нет позитивного теста `commit=False` + caller commit | ✅ `test_create_without_commit_can_be_committed_by_caller` |
| 5 | Не проверено сохранение alias другого актива | ✅ `test_delete_asset_removes_only_its_broker_aliases` |
| 6 | Предусловие мигрированной схемы у reset | ✅ docstring + `--help`; раздел в `docs/README.md` — этап 5 |
| 7 | Нет индекса `broker_asset_alias.asset_id` | ✅ модель + миграция + downgrade + ассерт в тесте миграции |
| 8 | `compare_server_default` не включён | ⏸ осознанно отложен до этапа 5, зафиксировано в прогрессе |

**Optional 8 (отложено).** `backend/app/db/migrations/env.py` — `compare_server_default` не включён.
   `alembic check` проверяет типы и наличие объектов, но не согласованность `server_default`; согласованность `DEFAULT 'MANUAL'` держится на ручной проверке. Включать `compare_server_default=True` в этапе 2a не обязательно: это изменит поведение autogenerate для всех таблиц. Кандидат на этап 5 (интеграция/документация), чтобы не смешивать с import service.

### FYI для этапа 2b

При `commit=False` неудачная попытка оставляет в транзакции вызывающего уже сброшенные строки (актив, часть графика). Это задокументированный контракт: сервис не откатывает чужую транзакцию, решение за вызывающим. Import service должен либо откатывать всю транзакцию при ошибке строки, либо открывать собственный savepoint на уровне сервиса (с учётом pysqlite-ограничения `RELEASE`, из-за которого savepoint нельзя прятать внутрь `asset_service`). Стоит зафиксировать это в дизайне 2b и покрыть тестом «ошибка строки не оставляет частичный актив».

## Nit

1. `backend/app/db/models/operation.py:47` — `db_enum(OperationSource, length=10)` дублирует дефолт `length=10`; достаточно `db_enum(OperationSource)`.
2. `backend/tests/test_reset_portfolio.py:28` — `ALIAS_TABLE = "broker_asset_alias"` дублирует `BrokerAssetAlias.__tablename__`; можно брать из модели, чтобы переименование не разъехалось.
3. `backend/tests/test_asset_transactions.py:68` — `db_session.get(Asset, asset.id) is asset` проверяет identity map, а не БД; полезнее `asset.id is not None` + запрос по другому соединению (он уже есть ниже).
4. `backend/app/db/models/broker_alias.py:35` — `relationship()` без `back_populates`/`passive_deletes`; сейчас безопасно, т.к. удаление явное, но стоит либо добавить `passive_deletes=True`, либо не заводить relationship до реального использования.

## Проверки

| Проверка | Результат |
|---|---|
| `pytest` (весь backend, первичное ревью) | 622 passed, 1 warning (253 s) |
| `ruff check .` / `ruff format --check .` | чисто / 149 files already formatted |
| `alembic upgrade 690d3381668c → head` c legacy-строкой | `source='MANUAL'`, `external_id=NULL`, alias-таблица создана |
| `alembic downgrade -1` → `upgrade head` | колонки/unique/index/таблица удалены и восстановлены, строка и `source` сохранены |
| `alembic check` | No new upgrade operations detected |
| CHECK/индексы после batch | `ck_operation_quantity_positive`, `ck_operation_price_positive`, 2 старых индекса, FK `ON DELETE CASCADE` — на месте |
| Мутация: безусловный `commit` в `create_from_moex` | 2 теста упали (ожидаемо) |
| Мутация: безусловный `rollback` при ошибке (re-review) | `test_create_failure_without_commit_preserves_caller_work`, `test_refresh_failure_without_commit_preserves_caller_work` упали (ожидаемо) |
| Мутация: удалён `server_default` в миграции | `test_stage_2a_backfills_source_and_round_trips` упал (ожидаемо) |
| Изоляция тестов | `_reset_database` перед каждым тестом, respx/`fixed_today` локальны; порядок не важен |
| Re-review `356a2db`: targeted 5 файлов | 51 passed |
| Re-review `356a2db`: весь backend | 625 passed (285 s) |
| Re-review `356a2db`: `ruff` | check чисто, format 149 files already formatted |
| Re-review `356a2db`: `alembic upgrade/check/downgrade/upgrade` | без ошибок; в БД нет `ix_operation_external_id`, есть `ix_broker_asset_alias_asset_id` |
| Re-review `356a2db`: воспроизведение Required | при `commit=False` `GAZP` вызывающего сохраняется; при `commit=True` откат как раньше |

## Итог для этапа 2b

Этап 2a принят: модель, миграция, alias-таблица, backfill, reset и контракт `commit=False` готовы. Required нет, блокеров по схеме и API нет. Для 2b: держать в уме, что при `commit=False` частично сброшенные строки остаются в транзакции вызывающего (см. FYI), и не прятать savepoint внутрь `asset_service` из-за pysqlite legacy `RELEASE`. `compare_server_default` — этап 5.
