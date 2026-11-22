# Ревью этапа 2b: резолв активов и read-only preview

- **Ветка:** `feature/broker-import`
- **Коммиты:** `410959f` (первичная реализация) → `19ec456` (Stage 2b: address review findings)
- **Дата ревью:** 2026-11-18 (re-review `19ec456` — 2026-11-18)
- **Ревьюер:** независимый субагент (этап 2b)
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md), §5-§9, §14
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущий этап:** [`BROKER_IMPORT_STAGE_2A.md`](BROKER_IMPORT_STAGE_2A.md) — PASS
- **Scope re-review:** `backend/app/services/broker_import_{models,resolver,chain,preview,service}.py`, `backend/tests/test_broker_import_preview.py`, `docs/BROKER_IMPORT_PROGRESS.md`

## Вердикт

**PASS**

Critical и Required не осталось. Первичное ревью `410959f` было `FAIL` (1 Critical + 5 Required); в `19ec456` все они закрыты и проверены независимо. Ключевой сценарий теперь работает: при импортированной цепочке 2024 отчёт 2025 даёт **160 importable, 0 error**, OZON/OZONOLD — `CORPORATE_ACTION`/warning с `requires_confirmation`, `can_commit=True`; на пустой БД — 159 importable, ENPG `ERROR` по причине отсутствия входящего остатка, `can_commit=False`. Остались только Optional/Nit, не блокирующие этап 3.

## Повторное ревью `19ec456`

Проверены только исправления и их влияние на контракт; поведение вне scope 2b не менялось. Коммит: 7 файлов — 4 новых модуля, фасад, тесты, прогресс; без commit/API/frontend/миграций/PII.

### C1. `OZONold → OZON` — закрыт

- **Где:** `broker_import_chain.py:56-62` (`report_closing = incoming + credited - debited`, `non_deal_net`), `:112-135` (`BALANCE_INCONSISTENT` для каждой строки 3.1), `:268-287` (`CORPORATE_ACTION`/warning), `broker_import_preview.py:57,143-145` (`requires_confirmation`).
- **Проверка на фикстуре (пустая БД):** OZON — `CORPORATE_ACTION`/warning (`incoming=0, credited=2, debited=0, deals_net=0, non_deal_net=2`, `report_closing=2`); OZONOLD — `MISSING_IN_DB` (нет входящего остатка), `non_deal_net=-2`. `chain_ok=False`, `can_commit=False`, `requires_confirmation=True`; `MISMATCH` для OZON больше нет.
- **Независимый прогон с синтетически засеянной цепочкой 2024** (позиции по всем входящим остаткам 3.1, включая ENPG=5 и OZONOLD=2): статусы 41 строки — **36 OK, 3 UNSUPPORTED (NVTK/SBRB/TMOS), 2 CORPORATE_ACTION (OZON, OZONOLD)**; 160 importable, 0 error, `chain_ok=True`, `can_commit=True`, `requires_confirmation=True`; `CHAIN_MISMATCH` отсутствует. Это подтверждает, что реальный импорт 2025 больше не блокируется корпоративным действием.
- `BALANCE_INCONSISTENT` срабатывает на несходящейся строке 3.1 и даёт error; в фикстуре все 42 строки 3.1 сходятся, ложных срабатываний нет.
- **Остаточное условие для этапа 3:** `can_commit=True` при `requires_confirmation=True` — это «нет блокирующих ошибок», а не «можно коммитить без подтверждения». Commit API обязан требовать явный ack (см. Optional 5).

### R1. Oversold на уровне сделки — закрыт

- **Где:** `broker_import_chain.py:341-379` — симуляция по `(trade_date, trade_time, row_number)`; продажа сверх доступного получает `DealStatus.ERROR`, `reason` и `INSUFFICIENT_QUANTITY` с `requested`/`available`; `broker_import_preview.py:135` считает `deals_importable` только по `IMPORT`.
- **Проверка:** реальный oversell (БД 10 шт., отчёт: входящий 10, `SELL 15`) — сделка `ERROR`, `deals_importable=0`, `deals_error=1`, цепочка `OVERSOLD`/error, `can_commit=False` (`test_oversell_with_matching_opening_is_deal_error`). На фикстуре: **159 importable, 7 skipped, 1 error (ENPG)**; сумма сходится с 167, ни одна error-сделка не входит в importable.
- `deals_import` оставлен как property-alias к `deals_importable`, чтобы не ломать будущий API.

### R2. Приоритет `MISSING_IN_DB` — закрыт

- **Где:** `broker_import_chain.py:211-243` — сверка входящего остатка выполняется до `OVERSOLD`; `_blocked_message:381-392` различает «нет входящего остатка в БД» и «недостаточно бумаг».
- **Проверка:** на пустой БД ENPG — `ERROR`/`INSUFFICIENT_QUANTITY` с причиной «Нет входящего остатка…», строка цепочки `MISSING_IN_DB`/error (`test_fixture_enpg_sale_is_blocked_by_missing_opening`). После засева 5 шт. на 2024-01-01 ENPG — `OK`, сделка `IMPORT`, входит в 160 (`test_fixture_corporate_action_with_prior_chain`). Ложного `OVERSOLD` на фикстуре больше нет.

### R3. Ложный `TRANSFER` — закрыт

- **Где:** `broker_import_chain.py:288-297` — агрегат по ISIN; ветка `TRANSFER` удалена из вердикта (`ChainStatus.TRANSFER` оставлен только как reserved-значение).
- **Проверка:** сценарий «два кода одного ISIN, расчёт 10 vs отчёт 5» даёт `BALANCE_INCONSISTENT`/error и `MISMATCH`/error, `TRANSFER` не выставляется, `can_commit=False` (`test_transfer_cannot_hide_a_real_shortfall`). Легитимный перевод внутри одного ISIN (incoming/debited одного кода = credited/outgoing другого) сходится и не создаёт ложного статуса.
- Регрессия `10 vs 5` из первичного ревью воспроизведена и больше не зелёная.

### R4. Контракт preview — закрыт

- `BrokerDealPreview` (`models.py:114-139`): добавлены `trade_time`, `isin`, `amount_no_akd`, `akd`, `amount_total`, `settlement_currency`; `BrokerAssetPreview:142-153` — `asset_id`; `BrokerImportPreview:200-217` — `broker_raw`, `report_date`, `requires_confirmation`.
- Тест `test_percent_price_and_amounts_are_preserved` проверяет PERCENT-цену, `amount_no_akd`/`amount_total`/`akd`, `isin`, `settlement_currency`; alias-тест проверяет `asset_id` у актива (`:698`). PERCENT-сделки и маппинг теперь отображаются без повторной bond-математики.

### R5. Тесты — закрыт

29 тестов (было 18). Добавлены/переписаны: OZON corporate action на пустой БД и с цепочкой, ENPG (MISSING vs OK), deal-level oversell, приоритет `MISSING_IN_DB`, `TRANSFER`-регрессия, `PRICE_TYPE_UNSUPPORTED` (PERCENT на TQBR), non-RUB settlement, unknown ISIN → `UNRESOLVED`, `SU262xx` → ISIN-маппинг, отсутствие строки 3.1, `sell before buy` по `trade_time`, `NO_DEALS`, `BALANCE_INCONSISTENT`, лимит `external_id`, read-only (`session.new/dirty`, `asdict(report)`).

### Optional из первичного ревью

Закрыты: модуль разбит на 4 слоя (252/450/402/274 строки + фасад 47); `external_id` ограничен 128 символами с hash-suffix; `NO_DEALS`; `trade_time` в симуляции; агрегация активов по `(code, board)`; кэш `opening_db` по `asset.id`; read-only-инварианты.

## Проверки (re-review)

| Проверка | Результат |
|---|---|
| `pytest tests/test_broker_import_preview.py -q -o addopts=""` | 29 passed |
| Весь backend `pytest -q -o addopts=""` | **654 passed**, 1 warning (135 s) |
| `ruff check` / `ruff format --check` (6 файлов) | All checks passed / 6 files already formatted |
| `git diff --check 410959f 19ec456` | чисто |
| Мутация: corporate-action branch отключена | 3 теста упали (ожидаемо), после восстановления 29 passed |
| Пустая БД, фикстура | 159 importable, 7 skipped, 1 error (ENPG); 41 строка: 5 OK / 32 MISSING / 3 UNSUPPORTED / 1 CORPORATE; 33 error + 13 warning; `can_commit=False`, `requires_confirmation=True` |
| Синтетическая цепочка 2024 | 160 importable, 0 error; 36 OK / 3 UNSUPPORTED / 2 CORPORATE; `can_commit=True`, `requires_confirmation=True`; OZON/OZONOLD warning, без `MISMATCH` |
| Read-only | 0 операций/активов/доходов/алиасов до и после; `session.new/dirty` пусты; `ParsedReport` не изменился; сеть запрещена |
| Scope | 7 файлов: 4 модуля + фасад + тесты + прогресс; нет API/commit/миграций/frontend/PII |

## Critical

Нет.

## Required

Нет. C1 и R1-R5 первичного ревью закрыты; новых Required не обнаружено.

| № | Замечание `410959f` | Статус после `19ec456` |
|---|---|---|
| C1 | OZON corporate action блокировал импорт | ✅ `CORPORATE_ACTION` warning + `requires_confirmation`; полная цепочка → `can_commit=True`, 160 importable |
| R1 | Oversold-сделка оставалась `IMPORT` | ✅ сделка `ERROR`/`INSUFFICIENT_QUANTITY`, `deals_importable` честный (159 на пустой БД) |
| R2 | Ложный `OVERSOLD` у ENPG | ✅ приоритет `MISSING_IN_DB`; ENPG ERROR на пустой БД, OK после цепочки |
| R3 | `TRANSFER` скрывал недостачу | ✅ ветка удалена, агрегат по ISIN; регрессия 10 vs 5 → `can_commit=False` |
| R4 | Не хватало полей контракта | ✅ `amount_total`/`akd`/`isin`/`settlement_currency`/`asset_id` |
| R5 | Не было тестов на ключевые ветки | ✅ 29 тестов, включая OZON/oversell/PRICE_TYPE/валюту/UNRESOLVED/closing |

## Optional (не блокируют этап 3)

1. **Регрессия `broker_key`.** Старый тест на «Тинькофф»/`Tinkoff`/`TCS` и слаг неизвестного брокера удалён; сейчас проверяется только `tbank` из фикстуры и длинное имя для лимита `external_id`. Вернуть тест на старый бренд и стабильность `external_id` между отчётами.
2. **`assets_total`/`WILL_CREATE` для заблокированных сделок.** На пустой БД ENPG — `ERROR`, но его актив в `assets` остаётся `WILL_CREATE` (30 из 33). Commit создаст актив только для importable-сделок, поэтому «Активы» обещает лишний актив. Пометить активы, у которых нет importable-сделок, или считать `assets_total` по importable.
3. **`deals_net`/`computed_closing` включают продажу, помеченную `ERROR`.** Oversold-сделка остаётся в `bucket.deals_net` (она была добавлена до `_simulate`), поэтому строка `OVERSOLD` показывает расчёт с её участием. Не ошибка gate, но стоит либо исключать её, либо явно документировать.
4. **`requires_confirmation` и `can_commit`.** `can_commit=True` при corporate action/UNSUPPORTED; этап 3 обязан требовать ack. Зафиксировать это в контракте commit (`acknowledged`/`force`) и в API-схеме, иначе флаг легко проигнорировать.
5. **`TRANSFER` reserved, но `_CHAIN_ISSUE_CODES` не содержит маппинга** (`broker_import_preview.py:48-55`). Значение не эмитится, но при будущем использовании даст `KeyError`; удалить enum или добавить код/issue.
6. **3.1 с пустыми `credited`/`debited`.** Если старый отчёт не заполняет движения, сделки будут выглядеть как `non_deal_net` → `CORPORATE_ACTION`/warning (не ошибка, но лишнее подтверждение). Можно fallback на `outgoing - incoming` при нулевых движениях.
7. **`test_fixture_chain_statuses` не фиксирует раскладку 5/32/3/1** (только наличие статусов); добавить счётчики, чтобы регрессия opening-логики ловилась точнее.

## Nit

1. `PreviewIssueCode.CHAIN_TRANSFER` удалён, а `ChainStatus.TRANSFER` оставлен — асимметрия; либо удалить оба, либо добавить issue-код.
2. `BrokerImportCounts.deals_import` — property, а не поле: `dataclasses.asdict`/Pydantic не сериализуют alias; для API лучше явно использовать `deals_importable` и не обещать обратную совместимость.
3. Финальная ветка `if computed_closing != bucket.report_closing` (`chain.py:288-297`) после сверки opening и identity математически недостижима; оставить как defensive — допустимо, но стоит комментарий.
4. `_MAX_BROKER_SLUG = 32` и hash-suffix меняют `external_id` для очень длинных имён по сравнению с первичной реализацией; для T-Bank неактуально, но зафиксировать в docs, если появятся другие брокеры.

## Итог для этапа 3

Этап 2b принят. Контракт пригоден для API/commit: `deals_importable` + `deals_error`, `CORPORATE_ACTION` + `requires_confirmation`, `BrokerDealPreview.amount_total/akd/isin`, `BrokerAssetPreview.asset_id`. При реализации commit: требовать явный ack при `requires_confirmation`, не считать `can_commit` единственным разрешением, создавать активы только для importable-сделок и не включать `ERROR`-сделки в операции. `sha256`/лимиты файла остаются на уровне API этапа 3.
