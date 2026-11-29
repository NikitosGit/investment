# Review Phase 8A: доходы по годам

- **Ветка:** `feature/income-by-year-chart`
- **Коммиты:** `606902c` «Phase 8A: income by year aggregation»,
  `23310d7` «Phase 8A: address review findings»
- **Дата:** 2026-11-29
- **Ревьюер:** независимый субагент
- **Контекст:** [`EXPECTED_DIVIDENDS_FINAL.md`](EXPECTED_DIVIDENDS_FINAL.md),
  [`EXPECTED_DIVIDENDS_PROGRESS.md`](../EXPECTED_DIVIDENDS_PROGRESS.md)

## Вердикт

**PASS.** Critical и Required закрыты в `23310d7`. R1 (общий
`iter_expected_amounts`) и R2 (кросс-годовые тесты + непустой
`mode=expected`) проверены повторно: поведение не изменилось, дубль удалён,
тесты не тавтологичны. Полный backend — **851 passed**, `ruff` и
`alembic check` чистые. Замечания ниже — Optional/Nit, merge не блокируют.

## Проверки (выполнены ревьюером)

| Проверка | Результат |
|---|---|
| targeted (`test_dashboard_service/api`, `test_income_service`, `test_openapi_contract`, `test_acceptance`) | **66 passed** |
| полный `pytest -q` из `backend/` | **851 passed** (совпадает с README) |
| `ruff check .` / `ruff format --check .` | чисто, 171 файл |
| `alembic check` | «No new upgrade operations detected» |
| probe «PAID янв-2026 / реестр дек-2025 + прогноз 2025» | `all` = 2026/20 000, `expected` = `[]` — двойного счёта нет |
| probe «PAID июль + прогноз декабрь одного года» | `all` = 10 000 — прогноз подавлен (осознанное ограничение, O1) |
| `git show --stat 606902c 23310d7` | только backend + tests + docs; frontend/PII/миграций нет |

## Ответы по чек-листу

| # | Проверка | Результат |
|---|---|---|
| 1 | `mode=all\|paid\|expected`, год по `pay_date`, сортировка, только положительные годы, money strings, currency | ✅ `sorted(buckets.items())`, фильтр `> 0`, `format_money` (2 знака), `currency` портфеля; enum в OpenAPI |
| 2 | PAID = `amount_total`; coupon = текущее кол-во; dividend = кол-во на `record_date`; `all` без double-count; пропуск прогноза при PAID; границы года | ✅ значения из общего `iter_expected_amounts`, подавление через `dividend_years`; кросс-год покрыт тестами |
| 3 | `portfolio.id`/fallback 1, отсутствие портфеля, валюта | ✅ `get_portfolio` без создания; пустая БД → `RUB`/`[]`; тест считает `Portfolio == 0` |
| 4 | Кэш количеств, N+1 | ✅ кэш `(asset_id, record_date)` внутри генератора, подтверждён spy-тестом; 2–3 запроса на вызов (O5) |
| 5 | Тесты не тавтологичны: paid/expected/all, `record_date`, нули, пустая БД, OpenAPI | ✅ мутации ловятся (снять skip → появится 2025; current qty → 0; убрать кэш → spy-тест; обратная сортировка → fail) |
| 6 | Совместимость `/api/dashboard`, OpenAPI | ✅ `get_dashboard` не тронут, изменения только аддитивные |
| 7 | Scope коммитов | ✅ только backend/docs/tests, без frontend и PII |

## Повторное ревью `23310d7`: Required закрыты

| # | Замечание | Статус | Доказательство |
|---|---|---|---|
| **R1** | Дубль логики прогноза в `income_by_year` и `_expected_sum` | ✅ закрыт | `income_service.iter_expected_amounts(session, portfolio_id, kind=)` — единственное место подавления `dividend_years` и кэша количеств; `_expected_sum` = `sum(...)` по генератору, `income_by_year` итерирует его же. Копия и импорт `dividend_years` из `dashboard_service` удалены; spy-тест `test_iter_expected_amounts_caches_quantity_by_asset_and_date` фиксирует один replay на пару. `totals` не изменился (`test_totals_sums_paid_and_expected` зелёный). |
| **R2** | Нет тестов кросс-годовой отмены и непустого `expected` | ✅ закрыт | `test_income_by_year_cross_year_paid_suppresses_previous_year_forecasts` (PAID `2026-01-10`/`record_date=2025-12-15`, прогнозы 2025 с ключом и без) → `all` = `[(2026, 20 000)]`, `expected` = `[]`; HTTP-дубли `test_income_by_year_cross_year_forecast_is_not_double_counted` и `test_income_by_year_expected_mode_returns_forecasts` (`525.00`). Удаление skip или кэша роняет тесты. |

Поведение после рефактора идентично `606902c`; снижение числа запросов в
`all` не достигнуто, но и регрессии нет (O7).

## Optional

- **O1.** Подавление прогноза по году, а не по конкретной выплате: два реальных
  дивиденда одного актива в одном году (PAID июль + прогноз декабрь) дают в
  `all` только факт — недобор, не двойной счёт. Унаследовано из 7A, но на
  графике становится заметным; описать в README/`EXPECTED_DIVIDENDS.md` или
  сравнивать `record_date`/год из ключа точнее.
- **O2.** Ветка `BAD_REQUEST` для невалидного `mode` в сервисе недостижима через
  HTTP: enum в query даёт `422 VALIDATION_ERROR`. Оставить одну форму ошибки
  (либо убрать сервисную проверку, либо принимать `str` и валидировать вручную).
- **O3.** `currency` берётся из портфеля, а суммы всегда RUB-копейки без
  конвертации и без проверки `Income.currency`. При текущем ограничении «только
  RUB» безопасно, но стоит либо проверять валюту строк, либо явно
  задокументировать в контракте endpoint-а (docstring уже оговаривает).
- **O4.** `quantity_on` переигрывает операции на каждую уникальную пару
  «актив + `record_date`»: для портфеля с многолетними прогнозами это
  O(активы × годы) запросов на один вызов графика. При необходимости — один
  проход по операциям актива с ответами на все даты.
- **O5.** В `mode=all` PAID-строки читаются дважды: для столбцов купонов/дивидендов
  и ещё раз внутри `iter_expected_amounts` (только дивиденды для подавления).
  Можно передавать готовый `paid_years_by_asset` параметром или объединить
  запросы; на объёмах одного портфеля это несущественно.
- **O6.** `FRONTEND_HANDOFF.md` не содержит контракта нового endpoint-а; для
  8B понадобится пример ответа и семантика режимов.

## Nit

- **N1.** `buckets: dict[int, list[int]]` с позициями `[dividends, coupons]` и
  `_add_year_amount` читаются хуже, чем аккумулятор с именованными полями.
- **N2.** `_add_year_amount` молча относит любой не-`DIVIDEND` kind к купонам;
  явный `match`/`raise` переживёт третий вид дохода.
- **N3.** Тест `test_income_by_year_supports_paid_and_expected_modes` сравнивает
  `paid.years` с `all.years` — верно только пока прогнозов нет; название
  обещает больше, чем проверяет.

## Merge

**Можно merge.** Critical и Required нет, 851 backend passed, `ruff` чистый,
`alembic check` без миграций, `/api/dashboard` не изменён. Optional/Nit можно
закрывать после merge.
