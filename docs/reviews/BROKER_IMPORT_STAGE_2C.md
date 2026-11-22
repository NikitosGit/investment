# Ревью этапа 2c: commit service и инвалидация snapshots

- **Ветка:** `feature/broker-import`
- **Коммиты:** `0cb7138` (Stage 2c: broker import commit service) → `a70c13e` (Stage 2c: address review findings)
- **Дата ревью:** 2026-11-18 (re-review `a70c13e` — 2026-11-18)
- **Ревьюер:** независимый субагент (этап 2c)
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md), §5, §7, §8, §14
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущий этап:** [`BROKER_IMPORT_STAGE_2B.md`](BROKER_IMPORT_STAGE_2B.md) — PASS
- **Scope:** `backend/app/services/broker_import_commit.py`, изменения `broker_import_{models,preview,resolver,service}.py`, `operation_service.normalize_price`, `snapshot_service.invalidate_from`, `backend/app/core/errors.py`, `backend/tests/test_broker_import_commit.py`, `docs/BROKER_IMPORT_PROGRESS.md`

## Вердикт

**PASS**

Первичное ревью `0cb7138` было `FAIL` (1 Critical + 2 Required по трём пунктам); в `a70c13e` все
они закрыты и проверены независимо, включая мутационные проверки новых тестов. Critical и Required
не осталось; замечания уровня Optional/Nit не блокируют этап 3.

Первичная оценка (для истории): транзакционная часть, гейты по сделкам, резолв активов и snapshots
были сделаны правильно — одна транзакция на данные, `commit=False` для активов/графика, реальный
rollback, `OVERSOLD` нельзя провести одним `accept_mismatches`, повторный импорт чистого отчёта —
no-op. Блокировали: запись данных чужой строки при дубле номера сделки, утечка текста исключений в
API-ошибки и «no-op», который на отчёте с корпоративным действием превращался в `409`; плюс
непокрытые инварианты (валидация истории, bondization, порядок вставки).

## Повторное ревью `a70c13e`

Проверены только исправления и их влияние на контракт. Коммит: 6 файлов — `broker_import_commit.py`,
`broker_import_models.py` (`alias_code`), `broker_import_resolver.py` (hashed alias), `snapshot_service.py`
(`portfolio_id`), тесты, прогресс. Нет API/CLI/frontend/миграций/PII.

| Проверка re-review | Результат |
|---|---|
| `pytest tests/test_broker_import_commit.py tests/test_broker_import_preview.py -q -o addopts=""` | 52 passed (23 + 29) |
| Весь backend `pytest -q -o addopts=""` | **677 passed**, 1 warning (135 s) |
| `ruff check app tests` / `ruff format --check` | All checks passed / 156 files already formatted |
| Мутация: вернуть сопоставление по `trade_number` вместо `row_number` | 1 failed (`test_duplicate_trade_number_imports_the_valid_row`) |
| Мутация: убрать `validate_operation_sequence` | 1 failed (`test_invalid_existing_history_rolls_back_the_import`) |
| Мутация: убрать `_ensure_bondization` | 2 failed (refresh + amortization) |
| Мутация: убрать `trade_time` из сортировки | 1 failed (`test_operations_are_inserted_in_trade_time_order`) |
| Мутация: отключить `OVERSOLD`-ветку | 1 failed (oversold test) |
| Мутация: отключить `allow_skips` при сбое MOEX | 1 failed (`test_allow_skips_survives_moex_failure_for_one_new_asset`) |
| Проба: повторный commit corporate action без флагов | no-op (0 импортировано, `quotes_refresh_required=False`), исключения нет |
| Проба: дубль номера + `allow_skips=True` | импортирована строка 10: 3 шт. × 100 ₽, `broker:tbank:1` |

### C1. Дубль номера сделки — закрыт

- **Где:** `broker_import_commit.py:122` — `parsed_by_row_number = {deal.row_number: deal ...}`;
  `:483-484` — выборка по `row_number` + сверка `parsed.trade_number != preview_deal.trade_number`
  с безопасным `IMPORT_CONFLICT` (`code`/`row` в деталях, без текста исключения).
- **Проверка:** проба из первичного ревью (row 10: 3 × 100 ₽ `IMPORT`, row 11: 7 × 999 ₽ `ERROR`)
  теперь пишет 3 × 100 ₽; регрессия `test_duplicate_trade_number_imports_the_valid_row` падает при
  возврате старого сопоставления. Второй `ParsedDeal` с тем же `trade_number`, но другим
  `row_number`, больше не может подменить данные.

### R1. Утечка внутренних сообщений — закрыта

- `commit.py:181-189` — `IMPORT_CONFLICT` («конфликт данных», `details={"error_type": ...}`) +
  `logger.exception`; `:375-386` — MOEX («MOEX недоступен для кода X», `code`/`board`/`error_type`);
  `:448-456` — bondization («MOEX недоступен для графика облигации», `asset_id`/`secid`/`error_type`).
- Валидация истории: `:144-165` — `AppError` от `position_service` переводится в `IMPORT_CONFLICT`
  с `asset_id`, `reason=<code>` и только полями `available`/`requested`/`trade_date`; текст
  исключения не покидает сервис (в лог — только код).
- **Проверка:** `test_internal_exception_text_is_not_leaked` (искусственный `IntegrityError` с
  `INSERT ... 'secret'` и transport-URL) утверждает, что в `message`/`details` нет `INSERT`,
  `connection`, `http://`, `secret`; тест rollback-а MOEX проверяет `details` без текста ошибки.

### R2. No-op до chain-гейтов — закрыт

- `commit.py:84-120` — `_raise_deal_errors` (deal-level `ERROR`) → расчёт `importable` → no-op
  (`duplicate_deals>0`) → только затем `_raise_chain_blocks`; `quotes_refresh_required=False` в
  no-op, `bool(operations)` в обычном пути (`:202`, `:649`).
- **Проверка:** `test_repeated_commit_with_corporate_action_is_noop` (1-й импорт 1, 2-й без флагов —
  no-op, `requires_confirmation=True` сохраняется в результате) и проба re-review. Гейты по
  сделкам оставлены до no-op осознанно: отчёт с проблемной строкой по-прежнему сообщает о ней.

### R3. Покрытие инвариантов — закрыт

- `test_invalid_existing_history_rolls_back_the_import` — MANUAL-продажа 5 шт. без покупки, импорт
  падает в `IMPORT_CONFLICT`, в БД остаётся только MANUAL-операция, alias не создан (мутация
  подтверждает).
- `test_existing_bond_schedule_is_refreshed_before_percent_pricing` — один вызов `bondization` на
  asset при двух сделках, PERCENT 50 % → 500 ₽ и 25 % → 250 ₽;
  `test_bond_schedule_with_amortizations_is_still_refreshed` — график с амортизацией всё равно
  обновляется (мутация убирает оба теста).
- `test_operations_are_inserted_in_trade_time_order` — SELL 11:00 и BUY 09:00 в один день
  вставляются в порядке времени, replay истории проходит (мутация ломает тест).

## Проверки

Проверки первичного ревью `0cb7138` (для истории):

| Проверка | Результат |
|---|---|
| `pytest tests/test_broker_import_commit.py tests/test_broker_import_preview.py -q -o addopts=""` | 43 passed (14 + 29) |
| Весь backend `pytest -q -o addopts=""` | **668 passed**, 1 warning (134 s) |
| `ruff check app tests` / `ruff format --check` | All checks passed / 156 files already formatted |
| Мутация: убран `session.rollback()` в `except AppError` | 1 failed (`test_failed_asset_in_the_middle_rolls_everything_back`) — rollback реальный |
| Мутация: убрано обновление `alias.asset_id` | 1 failed (`test_manual_mapping_overrides_existing_alias`) |
| Мутация: отключена ветка `OVERSOLD` в `_raise_if_blocked` | **14 passed** — ветка мертва и не покрыта |
| Мутация: сортировка без `trade_time` | **14 passed** — порядок вставки не покрыт |
| Мутация: удалён вызов `position_service.validate_operation_sequence` | **14 passed** — валидация истории не покрыта |
| Мутация: удалён вызов `_ensure_bondization` | **14 passed** — bondization не покрыта |
| Проба: повторный commit отчёта с corporate action | 1-й импорт 1; 2-й no-op (0/1); 3-й без `accept_mismatches` → `IMPORT_CHAIN_MISMATCH` |
| Проба: два `ParsedDeal` с `trade_number="1"` (3 шт. × 100, затем 7 шт. × 999), `allow_skips=True` | в БД **7 шт. × 999.00** с `external_id=broker:tbank:1` вместо строки 10 (3 × 100) |
| Scope | 10 файлов: 8 backend + тесты + прогресс; нет API/CLI/frontend/миграций/PII/фикстур/`docs/reviews/*` |

## Проверено

### 1. Транзакция

- `broker_import_commit.py:123-164`: активы (`create_from_moex(..., commit=False)`), операции и alias
  пишутся в одну транзакцию; единственный `session.commit()` — `:153` после `flush` и валидации.
  Скрытых `commit`/`refresh` в сервисе нет (`session.refresh` встречается только в `asset_service`
  при `commit=True`, что здесь не используется).
- `commit=False` корректно входит в транзакцию: активированный в 2a контракт соблюдён, при ошибке
  вызывающего откатывается всё (активы + операции + alias), тест `:533-553` и мутация подтверждают.
- Rollback при любой ошибке: `except AppError` → `rollback` + re-raise; `except Exception` → `rollback`
  + `IMPORT_CONFLICT`. Альтернативная ветка «no-op» (`:96-117`) ничего не пишет.
- Частичных записей нет: `position_service.validate_operation_sequence` вызывается после `flush`
  по каждому затронутому `asset_id` ровно один раз (`:140-141`), ошибка откатывает весь импорт.

### 2. Гейты

- `allow_skips` управляет только deal-level `ERROR` (`:90-92`, `:214-231`); без него —
  `IMPORT_HAS_ERRORS` (400) со списком `row/trade_number/code/reason`.
- `accept_mismatches` управляет блокирующими расхождениями цепочки (`MISSING_IN_DB`, `MISMATCH`,
  `EXTRA_IN_DB`, `OVERSOLD`, `:233-241`) и подтверждаемыми (`CORPORATE_ACTION`, `UNSUPPORTED`,
  `:250-257`). Это соответствует §7 «блок или явное подтверждение».
- `OVERSOLD` нельзя обойти одним `accept_mismatches`: сделка остаётся `ERROR`, поэтому нужен
  `allow_skips` (проверено `test_oversold_requires_skips_not_only_accept_mismatches`). Второй файл
  гейта — отдельная ветка `:242-248` — недостижима (см. Optional 2).
- `NO_DEALS` (400), `HAS_ERRORS` (400), `CHAIN_MISMATCH` (409), `ASSET_UNRESOLVED` (400/502),
  `MOEX_REQUIRED` (502) понятны и содержат бизнес-данные (row/code/board/chain), не внутренности.
  Исключение — `IMPORT_CONFLICT` (Required 1).

### 3. Резолв

- Приоритет в preview: `asset_map` → alias → local `secid`/`isin` → `WILL_CREATE`
  (`resolver.py:203-215`, `:288-300`); commit переиспользует решение preview через `deal.asset_id`
  и создаёт актив только для `WILL_CREATE` (`commit.py:296-337`).
- Кэш по `(code, board)` (`:289-294`), поэтому один MOEX-вызов и один актив на ключ; при смене
  площадки ключ другой, но актив находится тем же `_find_local`/preview и оба ключа ведут на один id.
- Ручной alias перезаписывается (`:530-533`, тест `:448-469`).
- `resolve_manual` (`resolver.py:155-195`) закрывает ISIN-подобные коды без 3.1/4.1: ручной map →
  `EXISTING`, сохранённый alias → `ALIAS`, без `WILL_CREATE` (неизвестный ISIN — не `secid`). Логично.
- Облигации: для существующей облигации без графика `_ensure_bondization` тянет расписание
  (`:364-406`); для созданной через MOEX график уже синхронизирован в `create_from_moex`
  (`elif ... and asset.id not in created_ids`). Без клиента импорт продолжается — номинал
  `initial_face_value_kopecks` достаточен для `%` (обосновано в docstring).
- Замечание по «нет ли пропуска амортизации» — Optional 1.

### 4. Операции

- `normalize_price` стал публичным (`operation_service.py:267`), все старые вызовы переведены
  (`:88`, `:165`, `:170`), приватный алиас `_normalize_price` сохранён (`:345-347`); поведение не
  изменилось, весь suite зелёный.
- `source=OperationSource.BROKER`, `external_id` из `external_id_for`, `portfolio_id` — default
  портфель (`commit.py:459-472`); `note` обрезается до 500 (`:489-492`).
- PERCENT/RUB: `normalize_price` вызывается с `parsed.price_currency`, тест на существующую
  облигацию проверяет `price_micro/input_price_micro/input_price_type/face_value_kopecks`.
- Сортировка `(date, time, row)` реализована (`:419-426`), но не покрыта тестом (Required 3).
- Валидация истории — по каждому активу один раз, но не покрыта (Required 3).

### 5. Идемпотентность

- Повторный commit чистого отчёта — no-op: `duplicate_deals>0`, `imported_deals=0`, 0 новых
  активов/alias (`test_repeated_commit_is_a_noop`).
- `external_id` перепроверяется и перед вставкой (`:476-486`), дубли не вставляются; гонка ловится
  unique-констрейнтом и превращается в `IMPORT_CONFLICT` (сообщение — Required 1).
- Alias идемпотентны: `saved` считает только новые/изменённые записи (`:524-535`).

### 6. Snapshots

- `invalidate_from` (`snapshot_service.py:103-115`): `DELETE ... snapshot_date >= start` + `flush`,
  транзакцией владеет вызывающий; удаляется ровно от первой импортированной сделки
  (`commit.py:149-152, 166`), более ранние snapshots сохраняются (тест `:559-584`).
- Пересчёт сегодняшнего snapshot — `compute_and_store(session)` без даты (`:552`).
- Ошибка snapshot не откатывает импорт: оба шага в отдельных `try`, `rollback` + `logger.exception`
  (`:541-556`, тест `:587-600`). Импорт уже закоммичен до этого — данные не теряются.
- `invalidate_from` не фильтрует по `portfolio_id` (Optional 4), при одном портфеле эквивалентно.

### 7. Тесты

14 тестов, не тавтологичны: проверяют реальные записи/счётчики в БД, коды ошибок, отсутствие
частичных вставок. Реальный rollback подтверждён мутацией. Не покрыты: см. Required 3.

### 8. Коммит

Только scope 2c: `errors.py` (6 кодов), commit-слой, минимальные правки preview/resolver/фасада,
`normalize_price`, `invalidate_from`, тесты, прогресс. Нет API/CLI/frontend/миграций, нет реального
отчёта/PII/фикстур и чужих review-файлов (`docs/reviews/*` в коммит не входят, изменения
`STAGE_0/1` и untracked `2A/2B` — рабочее состояние, не часть `0cb7138`).

## Critical

### C1. При дубле номера сделки в файле импортируется строка, помеченная `ERROR` — ✅ закрыт в `a70c13e`

- **Где:** `backend/app/services/broker_import_commit.py:119-121` — `parsed_by_external_id` строится
  из **всех** `report.deals` по `external_id` (последний выигрывает); `:430` — выборка по
  `preview_deal.external_id`; `:452-472` — операция заполняется из найденного `ParsedDeal`.
- **Воспроизведено** (probe на синтетическом отчёте): два `ParsedDeal` с `trade_number="1"` —
  строка 10 (3 шт. × 100 ₽, `IMPORT`) и строка 11 (7 шт. × 999 ₽, `ERROR`/«Дублирующийся номер
  сделки»). `build_preview` показывает ожидаемое `[(10, IMPORT, 3), (11, ERROR, 7)]`, но
  `commit_import(..., allow_skips=True, accept_mismatches=True)` пишет в БД **7 шт. × 999.00**
  (`price_micro=999000000`) с `external_id=broker:tbank:1`: пользователь подтверждает пропуск
  ошибочной строки, а в портфель попадают именно её цена/количество. Молчаливая порча данных,
  позиция и cost basis становятся неверными.
- **Причина:** preview различает строки по `row_number`, а commit сопоставляет по
  `external_id`; при дубле номера две разные строки дают один ключ, и dict оставляет последнюю
  (ошибочную) строку.
- **Исправление:** сопоставлять `BrokerDealPreview` → `ParsedDeal` по `row_number` (он есть у
  `ParsedDeal`), а не по `external_id`; при построении карты падать в `IMPORT_CONFLICT`, если
  найденный `ParsedDeal` не совпадает по `row_number`/`trade_number`. Добавить регрессию:
  дубль номера + `allow_skips=True` → импортируется строка с `row_number=10`, количество 3,
  цена 100.

## Required

Все три Required первичного ревью закрыты в `a70c13e` (детали и мутации — в разделе
«Повторное ревью»). Новых Required нет.

### R1. `IMPORT_CONFLICT` (и ошибки MOEX/bondization) отдают клиенту сырой текст исключения — ✅ закрыт

- **Где:** `broker_import_commit.py:157-164` — `f"Не удалось импортировать отчёт: {error}"`;
  `:326-331` — `f"MOEX не вернул данные для {code} ({board}): {error}"`;
  `:400-406` — `f"Не удалось загрузить график облигации ...: {error}"`.
- `error_payload` (`core/errors.py:57-64`) отдаёт `message` и `details` в API как есть. При
  `IntegrityError`/`ProgrammingError` в текст попадут SQL-оператор и параметры (в т.ч. `note` из
  отчёта), при ошибке MOEX — текст транспорта. Это противоречит §9 (структурные понятные ошибки)
  и требованию «не leakить внутренности».
- **Исправление:** пользователю — общее сообщение («Не удалось импортировать отчёт: конфликт
  данных», «MOEX недоступен для кода X»), `details` — только бизнес-поля (`code`, `board`,
  `row`, `error_type`); полный текст — в `logger.exception`. Добавить тест на `details`/`message`
  при искусственном `IntegrityError`.

### R2. Повторный commit отчёта с `CORPORATE_ACTION`/`UNSUPPORTED` — не no-op, а `409` — ✅ закрыт

- **Где:** `broker_import_commit.py:86-96` — гейты `_raise_if_blocked` выполняются **до** проверки
  «импортировать нечего».
- **Воспроизведено:** отчёт с corporate action (opening 5, `credited=4`, сделка 2 шт.):
  1-й commit с `accept_mismatches=True` → 1 операция; 2-й → no-op (0/1, как заявлено); 3-й с
  дефолтными флагами → `IMPORT_CHAIN_MISMATCH` («Импорт требует подтверждения расхождений»),
  хотя вставлять нечего. На реальном отчёте 2025 (OZON `CORPORATE_ACTION`) повторная загрузка
  того же файла без повторного ack даёт 409 — это ломает §14 п.4 («0 новых операций») и обещание
  «повторный commit — успешный no-op» из прогресса.
- **Исправление:** вычислять `importable`/`duplicate_deals` и возвращать no-op **до** гейтов
  цепочки (гейты по сделкам оставить: `IMPORT_HAS_ERRORS` при `allow_skips=False` осмыслен и для
  полностью дублирующего отчёта). Добавить тест: corporate action → commit → commit повторно без
  флагов → `imported_deals=0`, без исключения.

### R3. Тесты не покрывают три заявленных инварианта (подтверждено мутациями) — ✅ закрыт

- **Где:** `backend/tests/test_broker_import_commit.py`.
- Мутация «удалить `position_service.validate_operation_sequence`» → **14 passed**: валидация
  истории (п.4 требований, §8) не проверяется, нет теста на rollback при
  `INSUFFICIENT_QUANTITY` для уже существующей истории (например, MANUAL-продажа 5 шт., затем
  импорт SELL, уводящий историю в минус).
- Мутация «удалить `_ensure_bondization`» → **14 passed**: `FakeMoexClient.bondization_calls`
  нигде не проверяется, ветка загрузки графика существующей облигации не исполняется; нет теста
  на PERCENT для облигации, созданной через MOEX (номинал из `SecurityInfo`).
- Мутация «сортировка без `trade_time`» → **14 passed**: порядок вставки `(date, time, row)` не
  проверяется, хотя от него зависит replay `validate_operation_sequence` (он сортирует по
  `(trade_date, id)`).
- **Исправление:** три теста: (1) импорт SELL поверх MANUAL-истории → `INSUFFICIENT_QUANTITY`,
  0 новых операций; (2) существующая облигация без графика и клиент → `bondization_calls` содержит
  `secid`, PERCENT нормализуется по номиналу; (3) в один день `SELL` с `trade_time` раньше `BUY`
  при достаточном входящем остатке → операции вставлены в порядке `(time)`, валидация проходит.

## Optional (не блокируют этап 3)

Закрыты в `a70c13e`: обновление устаревшего графика облигации, достижимая ветка `OVERSOLD` с точным
сообщением, `allow_skips` при сбое MOEX на `WILL_CREATE`, один commit и фильтр `portfolio_id` в
snapshots, hash-суффикс для длинных alias, `quotes_refresh_required=False` в no-op, приведение
`asset_map` к `int`.

Остались/новые:

1. **Bondization тянется для каждой облигации при каждом импорте.** `commit.py:426-456`: N
   последовательных HTTP-вызовов внутри write-транзакции, и любая ошибка отменяет весь импорт,
   даже когда график в БД уже полный. Это цена исправления устаревшего графика; смягчение —
   обновлять при `max(amortization_date) < period_to` (или пустом графике) и деградировать в
   warning, если график уже есть.
2. **Все сделки пропущены из-за MOEX при `allow_skips=True` → успех с 0 импортированных.**
   Проба: `imported_deals=0`, `skipped_deals=1`, исключения нет, хотя полностью «ошибочный» отчёт
   даёт `IMPORT_NO_DEALS`. Решить, нужен ли симметричный код.
3. **Повторный commit отчёта с дублем номера без флагов → `IMPORT_HAS_ERRORS`.** Deal-error гейт
   оставлен до no-op осознанно; с теми же флагами, что и первый импорт, повтор — no-op. Стоит
   зафиксировать в контракте этапа 3, что идемпотентный повтор требует тех же флагов.
4. **`except Exception` вокруг `create_from_moex`/`_ensure_bondization` глотает и `AppError`.**
   При `allow_skips=True` доменный конфликт (например, `ASSET_ALREADY_EXISTS` по ISIN) выглядит как
   «Актив X (TQBR) не создан», а ошибка БД в bondization — как «MOEX недоступен». Разделять
   `AppError` и транспортную ошибку.
5. **Legacy-алиасы.** Код, сохранённый до `alias_code` (обрезанный до 64 без hash), не мигрируется:
   новый расчёт даёт другой ключ и вторую запись alias. Для T-Bank неактуально.
6. **`invalidate_from(portfolio_id=...)` не покрыт прямым тестом** (только через commit); при
   одном портфеле фильтр и `None` эквивалентны.
7. **«Income не трогается» верно только для акций** (не исправлено): для облигации bondization
   создаёт coupon-`Income`; уточнить формулировку теста/прогресса.

## Nit

1. `_refresh_snapshots:602`: `portfolio_service.get_portfolio(session)` вызывается до `try` — сбой
   чтения выйдет наружу уже после успешного импорта; перенести внутрь `try`.
2. `OVERSOLD`-ветка: подветка `if not allow_skips` недостижима (deal-level `ERROR` раньше даёт
   `IMPORT_HAS_ERRORS`); оставить как defensive с комментарием или упростить.
3. `commit.py:544-547`: `note` режется жёстко по 500, тогда как парсер обрезает по границе слова
   с `…`; для консистентности лучше переиспользовать правило парсера.
4. `commit_import` коммитит и откатывает **всю** сессию вызывающего, включая его незакоммиченную
   работу; docstring об этом не предупреждает.
5. `_warnings:620`: сравнение `issue.severity == "warning"` со строковым литералом вместо
   `Severity`-константы — работает, но хрупко.
6. `test_allow_skips...:284`: `result.imported_deals == preview.counts.deals_importable` — частично
   тавтологично (оба считают `IMPORT`), ценность даёт проверка фактической строки в БД.
7. Коммит `Stage 2c: address review findings` без тела — по политике проекта стоит перечислять
   закрытые замечания.

## Итог

Этап 2c принят: C1, R1-R3 первичного ревью закрыты и проверены независимо (включая мутации новых
тестов), новых Critical/Required нет. Commit-слой готов для API этапа 3: одна транзакция, честный
rollback, гейты `allow_skips`/`accept_mismatches` (включая `OVERSOLD`), приоритет
`asset_map → alias → local → MOEX`, snapshots не влияют на импорт, повторный импорт — no-op,
сообщения об ошибках не содержат внутренностей. Открытые Optional/Nit — не блокирующие; главное из
них: стоимость и хрупкость обязательного refresh bondization при каждом импорте, два угла
идемпотентности (no-op требует тех же флагов; все сделки, пропущенные из-за MOEX, дают «успех» с
0 импортированных) и маскировка `AppError` под транспортную ошибку MOEX.
