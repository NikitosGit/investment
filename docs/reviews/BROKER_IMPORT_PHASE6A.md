# Ревью Phase 6a: adjustment-операции

- **Ветка:** `feature/broker-import`
- **Коммиты:** `8b85b35` Phase 6a: adjustment operations; `c6f9791` Phase 6a:
  address review findings
- **Дата:** 2026-11-22 (ре-ревью `c6f9791` — 2026-11-22)
- **Ревьюер:** независимый субагент
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md) (§5, §7, §18)
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Scope:** `OperationType.ADJUST_IN/ADJUST_OUT`, `position_service.apply_operation`,
  manual CRUD restriction, `schemas/operation.py`, `test_position_service.py`,
  `test_operations_api.py`

## Вердикт

**PASS. Critical и Required нет — R1, R2 и Optional 1 закрыты в `c6f9791`.**
Phase 6a готова к merge.

Семантика cost basis реализована корректно и соответствует §18: adjustment меняет
только количество, полное закрытие обнуляет cost/face basis, средняя цена
пересчитывается, BUY/SELL не затронуты. Граница manual CRUD закрыта на трёх
уровнях (схема, сервис, replay), DELETE adjustment теперь тоже 400.
`alembic check` подтверждает отсутствие миграции.

## Ре-ревью `c6f9791`

| Замечание | Статус | Доказательство |
|---|---|---|
| **R1.** Face basis не проверялся (тавтология) | ✅ закрыт | Оба теста переведены на облигацию с номиналом 1000 ₽: частичный ADJUST_OUT 4/10 → qty 6, cost 100 000, `avg_face_value` 166 667 (1 000 000 / 6); полный → `(0, 0, 0)`, `avg_face_value is None`. Предусловие `before.avg_face_value == 100_000` больше не вакуумное. |
| **R2.** Нет SELL после adjustment | ✅ закрыт | BUY 10@100 → ADJUST_IN 5 → SELL 5: cost **66 667** (`round(100000·5/15)`). BUY 10@100 → ADJUST_OUT 5 → SELL 2: cost **60 000** (`round(100000·2/5)`). Обе цифры совпали с ожидаемыми. |
| **Optional 1.** DELETE adjustment | ✅ закрыт | `delete_operation` → `_ensure_deletable`: ADJUST_* → 400 `BAD_REQUEST`, `details.type`, строка остаётся; политика совпадает с PATCH. Новый API-тест. |
| Прогоны | ✅ | targeted **45 passed**; весь backend **769 passed** (171 с); `ruff check`/`format --check` зелёные; `alembic check` чист. |
| Scope коммита | ✅ | 4 файла: `operation_service.py`, два теста, progress. Импортной сверки, frontend, PII нет. |

Проверка арифметики независимая: 100 000 коп. / 15 × 5 = 33 333 (half-up) →
66 667 остаток; 100 000 / 5 × 2 = 40 000 → 60 000 остаток. Оба теста упадут, если
release-логика начнёт брать неверную базу.

## Проверено

| Проверка | Результат |
|---|---|
| `pytest tests/test_position_service.py tests/test_operations_api.py` | 41 passed в `8b85b35` → **45 passed** в `c6f9791` |
| весь backend `pytest` | **765 passed** в `8b85b35` → **769 passed** (171 с) в `c6f9791` |
| `ruff check app tests` | All checks passed |
| `ruff format --check app tests` | 164 files already formatted |
| `alembic check` | «No new upgrade operations detected» |
| `len("ADJUST_OUT")` | 10, ровно в `VARCHAR(10)` |
| OpenAPI `ManualOperationType` | `enum: ["BUY","SELL"]` |
| OpenAPI `OperationType` (response) | `enum: ["BUY","SELL","ADJUST_IN","ADJUST_OUT"]` |
| POST `type=ADJUST_IN/ADJUST_OUT` | 400 `BAD_REQUEST`, `details.type`, строка не создана |
| PATCH BUY → `ADJUST_OUT` | 400, тип остался BUY |
| PATCH импортированной adjustment → BUY | 400 (проверено пробой) |
| PATCH импортированной adjustment (`note`) | 400 |
| DELETE adjustment без зависимостей | до `c6f9791` — 204; после — **400** (Optional 1 закрыт) |
| DELETE ADJUST_IN, финансирующей SELL | до `c6f9791` — 409 `INSUFFICIENT_QUANTITY`; после — 400 от `_ensure_deletable` (guard срабатывает первым) |
| BUY 10@100 → ADJUST_OUT 10 → BUY 10@100 | cost 100 000 коп. — basis сброшен, не «прилип» |
| replay BUY+ADJUST_IN+ADJUST_OUT | 12 шт., cost 100 000, avg 83 333 333 — арифметика верна |
| Коммит: 8 файлов | только 6a; импортной сверки, frontend, PII и XLSX нет |
| `git ls-files '*.xlsx'` | только санитизированная фикстура |

## Critical

Нет.

## Required

Закрыты в `c6f9791` (см. ре-ревью выше). Ниже — исходные формулировки.

1. **R1. Проверка сброса face basis тавтологична.** ✅ **Закрыт.**
   `test_adjust_out_to_zero_resets_cost_and_face_basis` использует акцию без
   номинала, поэтому `face_basis_kopecks == 0` и `avg_face_value_kopecks is None`
   выполняются независимо от того, есть ли в `ADJUST_OUT` ветка `return 0, 0, 0`.
   Заявленное в прогрессе «полный ADJUST_OUT сбрасывает оба basis» face basis
   фактически не проверяет. Нужен тест на облигации с
   `face_value_kopecks != None` (образец — `test_position_face_basis.py`):
   частичный ADJUST_OUT сохраняет face basis (средний номинал на единицу растёт),
   полный — обнуляет. Код при этом корректен, правится только тест.

2. **R2. Нет теста на SELL после adjustment.** ✅ **Закрыт.**
   ADJUST_IN/OUT меняют тот же `quantity`, от которого `_sale_cost_kopecks` берёт
   пропорцию, но ни один тест не продаёт после adjustment. Это главная точка
   стыка «adjustment ≠ поломка SELL». Нужен один сценарий:
   BUY 10×100 → ADJUST_IN 5 → SELL 5 ⇒ cost 66 667 коп. (списание
   `round(100000·5/15)`), и симметрично SELL после ADJUST_OUT. Без него будущий
   рефакторинг release-логики пройдёт незамеченным.

## Optional

1. **DELETE adjustment разрешён, PATCH — нет.** ✅ **Закрыт в `c6f9791`:**
   `_ensure_deletable` возвращает 400 для ADJUST_*, политика совпадает с PATCH;
   восстановление — повторным импортом. Исходная формулировка: политика
   противоречива — импортную adjustment нельзя даже переименовать в `note`, но
   можно удалить (204), стерев доказательство сверки 3.1.
2. **Frontend-контракт отстал от enum.** `frontend/.../schema.ts` всё ещё
   `OperationType: "BUY" | "SELL"`, `OPERATION_TYPE_LABELS` — `Record` из двух
   ключей. Реально создавать ADJUST пока некому, поэтому UI не сломан; но до
   того как 6b начнёт писать adjustment, нужно перегенерировать схему и добавить
   подписи, иначе `operationTypeLabel` вернёт `undefined`, а бейдж унаследует
   стиль «Продажа».
3. **Сентинел `price_micro=1` протекает в контракт.** В ответе/CSV/UI
   adjustment показывается как `price_rub="0.000001"`; новый тест это
   фиксирует. Для операций без цены лучше отдавать `null`/опускать поле и
   скрывать колонку в UI, иначе пользователь увидит фиктивную цену.
4. **Порядок в пределах одного дня.** Replay сортирует `(trade_date, id)`, а
   импорт дописывает adjustment после сделок. ADJUST_IN, датированная тем же
   днём, что и SELL (корпоративное действие до продажи), может дать ложный
   `INSUFFICIENT_QUANTITY`. В 6b нужен детерминированный порядок для adjustment
   (позиция вставки или ключ sequence/time).
5. **Дублирование guard и сообщения; непоследовательный код ошибки.** Строка
   «Корректировки создаются только импортом…» продублирована в
   `schemas/operation.py` и `operation_service.py`; `type="adjust_in"` даёт 422
   с утечкой `Input should be <OperationType.BUY: 'BUY'>` вместо 400. Стоит
   вынести фабрику ошибки и нормализовать регистр (или осознанно принять 422).
   Там же: oversell ADJUST_OUT отдаёт «Нельзя продать N…», хотя продажи нет —
   для adjustment нужен нейтральный текст.
6. **Частичный ADJUST_OUT на облигации поднимает средний номинал на единицу.**
   Для сверки количеств это последовательно, но для амортизации/частичного
   погашения может понадобиться отдельная семантика. Подтвердить в 6b.
7. **`_ensure_manual_type` вызывается до `get_asset`.** Несуществующий актив +
   ADJUST → 400 вместо 404. Мелочь, но порядок проверок стоит поменять.

## Nit

1. Докстринг модели `Operation` — «A buy or sell operation» — устарел.
2. `ADJUST_OUT` занимает ровно 10 символов при `VARCHAR(10)`: запаса нет, любое
   более длинное значение потребует миграции/переименования. Сейчас корректно.
3. `else`-ветка `apply_operation` неявно означает SELL; явная проверка `SELL` +
   ошибка на неизвестный тип была бы устойчивее (сейчас недостижимо: `SAEnum`
   отклоняет неизвестные значения при загрузке).
4. `test_imported_adjustment_cannot_be_edited` проверяет только `note`; стоит
   добавить PATCH `type=BUY` для adjustment (сейчас 400, проверено пробой).

## Что вне scope / следующие подэтапы

- Импортная сверка 3.1 и создание adjustment в commit — 6b.
- Frontend: regenerate OpenAPI-схемы, подписи и фильтры для ADJUST — 6b.
- Политика DELETE для broker-строк: закрыта для ADJUST_* (Optional 1); для
  импортированных BUY/SELL остаётся прежнее поведение — решить в 6b.
