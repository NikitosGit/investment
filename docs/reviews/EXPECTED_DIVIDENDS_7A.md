# Ревью Phase 7A: ручные ожидаемые дивиденды

- **Ветка:** `feature/expected-dividends`
- **Коммиты:** `8458ebb` Phase 7A: expected dividends backend;
  `9f9660f` Phase 7A: address review findings;
  `7861952` Phase 7A: fix dividend year overlap
- **Дата:** 2026-11-29 (финальное ре-ревью `7861952`)
- **Ревьюер:** независимый субагент
- **Прогресс:** [`EXPECTED_DIVIDENDS_PROGRESS.md`](../EXPECTED_DIVIDENDS_PROGRESS.md)
- **Scope:** `income_service.py`, `income_rules.py`, `income_overlap.py`,
  `dividend_service.py`, `dashboard_service.py`, схемы, маршрут, тесты,
  README/progress.

## Вердикт (ре-ревью `7861952`)

**PASS.** Все Critical и Required закрыты. C1, C2, R1 исправлены в `9f9660f`;
R2 (кросс-годовой PAID) исправлен в `7861952` — `dividend_years` учитывает
`record_date`, `pay_date` и год ключа, поэтому выплата января 2027 за реестр
декабря 2026 блокирует прогнозы обоих годов, а `totals()` использует то же
множество и не считает дважды.

Проверки: targeted **35 passed**, полный backend **823 passed** (6:06),
`ruff check`/`format --check` чисто (169 файлов), `alembic check` — «No new
upgrade operations detected». Закрытие C1/C2/R1 подтверждено тестами `9f9660f`,
R2 — тестом `test_cross_year_paid_dividend_blocks_both_years`.

## Ре-ревью `9f9660f` / `7861952`

| Замечание | Статус | Доказательство |
|---|---|---|
| **C1.** PATCH/`mark-paid` уводят `pay_date` из года ключа | ✅ закрыт | `income_rules.py:82-101,145` + `mark_paid` (`income_service.py:516-517`); чужая дата → 400. Тесты `test_patch_cannot_move_pay_date_to_another_key_year`, `test_mark_paid_rejects_pay_date_outside_the_key_year`; дата в том же году — 200. |
| **C2.** `mark-paid` дивиденда берёт текущее количество | ✅ закрыт | `expected_quantity` (`income_service.py:575-585`) использует `record_date`, купоны — `current_quantity`; `record_date` добавлен в bulk. Тест: 20 акций на реестре, продажа позже → `quantity=20`, `amount_total=600.00`. |
| **R1.** PAID после прогноза оставляет EXPECTED и двойной счёт | ✅ закрыт | `create_manual` (`income_service.py:260-262`), `mark_paid` (`:539-545`), `dividend_service.sync_dividends` (`:95-112`) удаляют прогноз; `_expected_sum` (`:639-668`) дополнительно исключает пару. 4 теста, включая TradeAlmanac и дашборд. |
| Пустой `items` | ✅ закрыт | `income_service.py:287-293` → 400; `test_empty_items_are_rejected`. |
| Повторный bulk затирал поля | ✅ закрыт | обновляются только переданные `pay_date`/`record_date`/`note` (`:414-419`); тест `test_repeated_bulk_keeps_fields_that_were_not_sent`. |
| Тесты qty=0/overdue/dashboard | ✅ закрыт | `test_expected_dividend_with_zero_quantity`, `test_overdue_expected_dividend_stays_in_totals`, dashboard-проверки в нескольких тестах. |
| **R2.** Кросс-годовой PAID | ✅ закрыт в `7861952` | `dividend_years` (`income_overlap.py:41-56`) собирает годы `pay_date`, `record_date` и ключа. Тест `test_cross_year_paid_dividend_blocks_both_years`: PAID record 2026-12-20 / pay 2027-01-10 → bulk 2026 и 2027 дают `created=0, skipped=1`, новых строк нет, `expected_dividends=0.00`, `dividends_paid=600.00`. |

## Required (ре-ревью)

Открытых Required нет.

### R2. Год выплаты не учитывался, если задан год реестра — ✅ закрыт

Исходный дефект (`9f9660f`): `income_year` возвращал `(record_date or pay_date).year`,
поэтому PAID с `record_date=2026-12-20`, `pay_date=2027-01-10` имел годы `{2026}`;
bulk за **2027** не видел выплату и создавал прогноз (`created=1`), итоги давали
`dividends_paid=600.00` и `expected_dividends=600.00`.

**Исправление `7861952`:** `dividend_years` добавляет `pay_date.year` **и**
`record_date.year` (если задан), плюс год ключа. `upsert`, `_expected_sum`,
`create_manual`, `mark_paid` и `dividend_service.sync_dividends` используют эту
функцию, поэтому оба года блокируются/исключаются согласованно. Тест проверяет
оба bulk-запроса, отсутствие новых строк и отсутствие двойного счёта в
income/dashboard. Поведение консервативное: выплата блокирует оба года — это
осознанный trade-off против двойного счёта.

## Optional

- **O1. `record_date` в будущем учитывает будущие операции.** `expected_quantity`
  не ограничивает дату сегодняшним днём (`income_service.py:583-584`): при
  `record_date=31.12` запланированная покупка 01.12 уже увеличивает прогноз
  (probe: 20+5 → 25 шт., 750 ₽). Это отличается от правила «будущие сделки не
  влияют до наступления»; либо ограничить `min(record_date, today)`, либо явно
  задокументировать.
- **O2. PATCH PAID-строки всё ещё можно увести в другой год.** Проверка года
  стоит только в `apply_expected_changes`; `apply_paid_changes` не вызывает
  `ensure_expected_pay_date_year`. Для PAID-ручного дивиденда с ключом это даёт
  PATCH 2027 → 200. Дубликата нет, но ключ и дата снова расходятся; лучше
  проверять и для PAID при наличии ключа.
- **O3. Политика «любой PAID за год».** По-прежнему один фактический дивиденд в
  июле блокирует годовой прогноз; для нескольких выплат в году нужен ключ по
  `record_date` или override. Продуктовое решение, не блокер.
- **O4. Диапазон года 2000…today+2.** Прогноз за 2000 год навсегда остаётся в
  all-time `expected_dividends`; стоит сузить или исключать прошлые годы.
- **O5. Портфель/гонка.** `paid_rows` в `upsert` и `remove_expected_dividends` не
  фильтруют `portfolio_id` (сейчас портфель один); при гонке двух bulk на новый
  ключ `IntegrityError` даст 500 вместо 409.
- **O6. `record_date` не валидируется по году/диапазону.** Можно передать дату
  другого года; количество тогда считается на неё, а год ключа остаётся прежним.
  Стоит ограничить или задокументировать.

## Nit

- N1. `is_manual_expected_dividend` не проверяет `status`; безопасно только из-за
  текущего места вызова.
- N2. `201` возвращается и при update-only/skip-all; `warnings` — свободный текст
  без `asset_id`/кода.
- N3. Имена `expected_coupons_kopecks` vs `dividends_expected_kopecks`
  несогласованы.

## Исходное ревью `8458ebb` (история)

Вердикт первого прохода: **request changes**, 2 Critical, 1 Required, 6 Optional,
4 Nit. Ниже — исходные формулировки; все три блокера закрыты в `9f9660f`.

- **C1.** PATCH `pay_date` уводил дату в другой год, оставляя год в `external_id`;
  повторный bulk создавал вторую EXPECTED-строку и двойной счёт. ✅
- **C2.** `mark-paid` дивиденда брал текущее количество вместо количества на
  `record_date`; продажа после реестра обнуляла выплату (probe: 0 вместо 600 ₽). ✅
- **R1.** PAID-дивиденд после прогноза оставлял старый EXPECTED в
  `expected_dividends`; bulk сообщал `skipped`, но строка оставалась. ✅

Остальные Optional первого прохода: пустой `items` → 400 (✅), повторный bulk не
затирает поля (✅), тесты qty=0/overdue/dashboard (✅), year range (O4), портфель/
гонка (O5), политика PAID (O3).

## Ответы по чек-листу (итог)

| # | Проверка | Результат |
|---|---|---|
| 1 | Bulk: год/дата, STOCK, дубли, >0, 404/400, транзакция | ✅ |
| 2 | Upsert, ключ, created/updated/skipped, PAID, идемпотентность | ✅; R2 закрыт |
| 3 | `amount_per_unit × quantity`, изменение позиции, overdue, qty=0 | ✅; будущий `record_date` — O1 |
| 4 | Итоги income/dashboard, старые поля | ✅; R2 закрыт, двойного счёта нет |
| 5 | PATCH: поля, год/external_id | ✅ для EXPECTED; PAID — O2 |
| 6 | PAID-политика | ✅ оба года record/pay/key; несколько выплат — O3 |
| 7 | Тесты | ✅ targeted 35, новые сценарии не тавтологичны |
| 8 | OpenAPI/деньги строками, совместимость | ✅ `record_date` в схеме, `expected_dividends` — string |
| 9 | Scope коммита | ✅ backend/docs/tests; frontend, миграций, PII нет |

## Проверки

| Проверка | Результат |
|---|---|
| `pytest tests/test_expected_dividends.py` | 35 passed |
| полный `pytest` | 823 passed in 366.63s |
| `ruff check .` / `ruff format --check .` | чисто, 169 файлов |
| `alembic check` | «No new upgrade operations detected» |
| пробники C1/C2/R1/R2 | исходные дефекты воспроизведены; временные файлы удалены |
| `git status` после ревью | только docs-изменения ревью |
