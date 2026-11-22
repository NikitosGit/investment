# Ревью этапа 4: экран импорта брокерского отчёта

- **Ветка:** `feature/broker-import`
- **Коммиты:** `d392be2` (Stage 4: broker import UI) → `fadfbaf` (gate parser issues in commit) →
  `d104723` (Stage 4: address review findings) → `70ebb9a` (separate parser issue count) →
  `6f6c080` (use parser issue count)
- **Дата ревью:** 2026-11-20
- **Ревьюер:** независимый субагент (этап 4)
- **План:** [`BROKER_IMPORT_PLAN.md`](../BROKER_IMPORT_PLAN.md), §11, §14
- **Прогресс:** [`BROKER_IMPORT_PROGRESS.md`](../BROKER_IMPORT_PROGRESS.md)
- **Предыдущий этап:** [`BROKER_IMPORT_STAGE_3.md`](BROKER_IMPORT_STAGE_3.md) — PASS
- **Scope:** `frontend/src/app/features/import/`, `core/services/broker-import.service.ts`,
  `core/api/api-client.service.ts`, `models.ts`, `schema.ts`, `app.routes.ts`,
  `layout/navigation.ts`, sidebar/shell, specs, `docs/BROKER_IMPORT_PROGRESS.md`

## Вердикт

**PASS** — итог re-review `fadfbaf` + `d104723` + `70ebb9a` + `6f6c080`:
Critical нет, Required не осталось, R1–R5 закрыты. Поток `/import` собран целиком:
загрузка одного `.xlsx` ≤ 20 МБ, preview с карточками и вкладками, пагинация,
ручной маппинг с повторным preview, commit с SHA-256, результат и «импортировать
ещё». Контракт multipart совпадает с backend, `schema.ts` воспроизводится из
OpenAPI без ручных расхождений, навигация и типы в порядке. Гейты разведены:
parser issues → `allow_skips`, chain mismatch → `accept_mismatches`, OVERSOLD →
оба; общий `issues_error`/`can_commit` не изменены. 290 frontend и 732 backend
тестов, build и ruff зелёные.

## Проверки

| Проверка | Результат |
|---|---|
| `npm run test:ci` | **279 SUCCESS**, 13.9 s (Edge 157 headless: Chrome в окружении нет, задан `CHROME_BIN` на `msedge.exe`) |
| `npm run build` | Успешно, без предупреждений; lazy-chunk `import-page` 53.58 kB |
| `schema.ts` из OpenAPI | `app.openapi()` → `openapi-typescript 7.13.0` → diff с файлом: **0 строк** |
| Мутация: убрать `|| this.oversold()` из `requiresSkips` | **1 FAILED, 11 SUCCESS** (`requires both flags for an oversold sale`) |
| DOM-проба ARIA вкладок | tab id = `pn_id_1_tab_deals`; panel `aria-labelledby="import-tab-deals"` → узла нет; `aria-controls` = `pn_id_1_tabpanel_deals` → узла нет |
| Scope | 19 файлов: 17 frontend + progress; нет backend, миграций, PII, реального отчёта, чужих review |
| Backend | Не менялся; гейты сверены с `broker_import_commit.py`/`broker_import_preview.py` |

Реальный отчёт не использовался, запись в БД не производилась. Ошибки 400/409/413/422/502
проверены по коду и контракту этапа 3; отдельный backend-прогон для frontend-ревью не требуется.

## Re-review `fadfbaf` + `d104723`

Проверены только исправления по R1–R4 и Optional из этого отчёта, их влияние на
гейты и отсутствие регрессий в основном потоке.

| Проверка re-review | Результат |
|---|---|
| `npm run test:ci` | **290 SUCCESS**, ~10 s (Edge 157 headless) |
| `npm run build` | Успешно, без предупреждений |
| `pytest tests/test_broker_import_commit.py tests/test_broker_import_api.py tests/test_openapi_contract.py` | **71 passed**, 19.0 s |
| Весь backend `pytest -q` | **732 passed**, 1 warning, 147 s |
| `ruff check app tests` / `ruff format --check` | All checks passed / 163 files formatted |
| `schema.ts` из OpenAPI после `parse_issues_error` | Полная регенерация → diff с файлом: **IDENTICAL** |
| Backend: parser issue, strict | 400 `IMPORT_HAS_ERRORS`, без записи; `allow_skips` импортирует валидные строки, считает skipped и warning; duplicate-only — no-op |
| `parse_issues_error` | Только `report.issues` с `severity=error`; fixture: `parse_issues_error=0` при `issues_error=33`; `issues_error`/`can_commit` не изменены |
| Chain-only mismatch | `parse_issues_error=0`, `requiresSkips=false`, `requiresMismatchAck=true`; `accept_mismatches` достаточно, `allow_skips` сам по себе — нет |
| Parser issue | `parse_issues_error>0`, требуется `allow_skips`, `requiresMismatchAck=false` |
| OVERSOLD | Требуются оба флага (тест `requires both flags for an oversold sale`) |
| DOM: ARIA вкладок | Все `aria-controls`/`aria-labelledby` разрешаются (тест `keeps tab aria references resolvable`); `p-tabpanels`/`p-tabpanel` |
| Stale commit | input `disabled`, ответ старого commit игнорируется по sequence + File |
| Scope | Backend counts/schema/тесты + frontend import-page/spec/schema + progress; нет миграций/PII/отчёта |

### R1 — закрыт по сути, но с регрессией (см. R5)

- **Backend:** `_parser_errors(report)` собирает `report.issues` с `severity=error`;
  strict `commit_import` → `400 IMPORT_HAS_ERRORS` с безопасными
  `section/row_number/code/message` (`broker_import_commit.py:89-132,227-253`).
  С `allow_skips=True` битые строки попадают в `skipped_deals` и `warnings`,
  валидные импортируются. Для отчёта из одних дублей — no-op до гейта.
  Покрыто сервисными и API-тестами; 400 без записи проверен.
- **Frontend:** `issuesError`, карточка «Ошибки разбора», `requiresSkips` и
  блокировка до `allow_skips` (`import-page.ts:277-335`, `html:244-250,680-735`).
  Сценарий «`issues_error>0, deals_error=0, chain_ok`» заблокирован и покрыт
  тестом `blocks commit and requires the skip flag for parse errors`.
- **Регрессия (была):** первая версия использовала весь `issues_error`, включая
  chain issues; закрыто в `70ebb9a`/`6f6c080` — см. R5.

### R2 — закрыт

- Чекбокс рендерится всегда (`html:690-710`), текст расширен на активы/MOEX;
  при 502 в alert есть подсказка включить флаг и «Обновить предпросмотр»
  (`html:750-770`). `canCommit` остаётся true после 502, повтор с `allowSkips`
  проходит; тест `offers the skip flag after a MOEX 502 and retries the commit`.
- `_ensure_bondization` по-прежнему игнорирует `allow_skips` (backend-долг этапа 5,
  не блокирует UI).

### R3 — закрыт

- Ручные `id`/`import-tab-*` убраны; контент в `p-tabpanels`/`p-tabpanel`
  (`html:262-662`), PrimeNG генерирует парные `id`/`aria-controls`/
  `aria-labelledby`. DOM-тест проверяет, что каждая ARIA-ссылка указывает на
  существующий узел. Проверено на 5 вкладках, включая lazy-панели.

### R4 — закрыт

- File input `[disabled]="committing()"` (`html:131`); commit захватывает
  `requestSequence` и `File`, ответ проверяется через `isCurrentCommit`
  (`import-page.ts:474-520`). Выбор нового файла очищает состояние и увеличивает
  sequence, поэтому старый результат/тост не показываются. Есть тест со
  `Subject`, проверяющий disabled input и отсутствие `result`/success-toast.
- Дополнительно `canPreview` учитывает `committing()`, `runPreview` не стартует
  во время commit.

### R5 — закрыт (`70ebb9a` + `6f6c080`)

- Backend: `BrokerImportCounts.parse_issues_error` считается только по
  `report.issues` с `severity=error` (`broker_import_preview.py:129-156`), поле
  отдано в `BrokerImportCountsOut`; `issues_error` и
  `can_commit = chain_ok and issues_error == 0` не изменены. Fixture:
  `parse_issues_error=0` при `issues_error=33`.
- Frontend: `parseIssuesError` заменил `issuesError` в `requiresSkips`, тексте
  блокировки, карточке «Ошибки разбора» и в зелёном баннере
  (`import-page.ts:277-291,319-323`; `html:245-250,681-684,731`). `schema.ts`
  перегенерирован (+2 строки) и побайтово совпадает с OpenAPI.
- Матрица гейтов проверена тестами: parser issue → только `allow_skips`;
  chain-only `MISMATCH` → только `accept_mismatches` (с `allow_skips` кнопка
  остаётся disabled); OVERSOLD → оба; duplicate-only → без флагов.
- Backend: `test_chain_only_mismatch_does_not_count_as_parser_error`,
  `test_preview_exposes_parser_issue_count`; frontend:
  `requires only mismatch acknowledgement for a chain-only MISMATCH`.

### Optional — что закрыто

Закрыты: очистка `assetMap` при новом файле/сбросе и текст `code → asset`;
фильтр маппинга по типу (STOCK для TQBR, BOND для TQCB/TQOB) с подсказкой;
retry `assets.list` через `assetsError`; авто-refresh preview после 409; фокус
на заголовке результата и alert ошибки; duplicates-only не требует флагов;
тесты 20 МБ, 413, 422, 502/retry, ARIA, stale commit.

Остались необязательные: тест на фильтр типов/`clearMapping`; неиспользуемый
CSS `.import__tabpanel`; `setTimeout` для фокуса/409 без проверки destroy
(безопасно из-за `takeUntilDestroyed`); в `ISSUE_ERROR_PREVIEW` `issues_error=2`
при одном issue в списке.

## Critical

Нет.

## Required

### R1. UI игнорирует ошибки разбора (`issues_error`) и `can_commit` — можно импортировать отчёт с молча потерянной сделкой — ✅ закрыт в `d104723`/`fadfbaf` (см. R5)

- **Где:** `import-page.ts:267-310` (`requiresSkips`, `blockingReason`, `canCommit`),
  `import-page.html:710-715` («Расхождений нет — можно импортировать»).
- **Что происходит:** `blockingReason` учитывает только `deals_error`, `OVERSOLD`,
  unresolved-активы и расхождения цепочки. `preview.counts.issues_error` и
  `preview.can_commit` не читаются нигде (в шаблоне их тоже нет). Backend считает
  `can_commit = chain_ok and issues_error == 0` (`broker_import_preview.py:158-160`).
- **Воспроизводимая комбинация:** парсер 1.1 при ошибке строки (`ROW_INVALID`,
  нет номера/даты/цены/количества) **не создаёт deal**, а только issue с severity
  error (`tbank.py:372-465`). Итог: `deals_error = 0`, `deals_import > 0`,
  `issues_error > 0`, `can_commit = false`. При этом цепочка может быть `OK`
  (если у бумаги нет строки 3.1 либо расхождение не диагностируется), UI пишет
  «Расхождений нет — можно импортировать» и разрешает commit. `commit_import`
  тоже не проверяет `issues_error` (`broker_import_commit.py:83-121`), поэтому
  импорт пройдёт — без потерянной сделки и без предупреждения в панели
  подтверждения (там показываются только `deals_skipped/duplicate/error`).
  `BALANCE_IDENTITY_MISSING` в 3.1 даёт тот же эффект.
- **Тест это закрепляет:** `import-page.spec.ts:446-475` использует preview с
  `can_commit: false` и `issues_error: 1`, затем ожидает `canCommit() === true`.
- **Почему Required:** финансовая потеря данных + ложное утверждение «расхождений
  нет». Пользователь не обязан открывать вкладку «Проблемы».
- **Исправление:** блокировать комбинацию
  `!preview.can_commit && !requiresSkips() && !requiresMismatchAck()` с текстом
  «В отчёте есть ошибки разбора — проверьте вкладку «Проблемы»», показать
  `issues_error` в панели подтверждения. Нельзя блокировать по `can_commit`
  безусловно: он также `false` для штатных `allow_skips`/`accept_mismatches`-сценариев.
  Добавить тест на «issues_error > 0, chain OK, deals_error 0».

### R2. `allow_skips` недоступен для 502/MOEX — документированный путь восстановления заблокирован — ✅ закрыт в `d104723`

- **Где:** `import-page.html:671-688` (чекбокс рендерится только при
  `requiresSkips()`), `import-page.ts:267-269`.
- **Что происходит:** `_resolve_assets` при сбое `create_from_moex` для
  `WILL_CREATE`-актива возвращает 502, **если `allow_skips` не передан**, и
  пропускает актив, если передан (`broker_import_commit.py:302-361`). Preview не
  может предсказать сетевой сбой, поэтому `deals_error/OVERSOLD` = 0 и чекбокса
  нет. После 502 пользователь не может включить `allow_skips` и повторяет тот же
  502 до восстановления MOEX.
- **Почему Required:** backend специально поддерживает этот флаг для 502, а UI
  делает его недостижимым; для отчёта без ошибочных строк это единственный путь
  «импортировать остальное».
- **Исправление:** показывать чекбокс всегда (текст «Пропускать проблемные сделки
  и активы, которые не удалось создать») либо предлагать его в состоянии ошибки
  502. Учесть, что `_ensure_bondization` (`:399-431`) игнорирует `allow_skips` —
  это отдельный backend-долг этапа 5.

### R3. Сломанные ARIA-связи вкладок: `aria-labelledby` и `aria-controls` указывают на несуществующие id — ✅ закрыт в `d104723`

- **Где:** `import-page.html:244-259`.
- **Что происходит:** у `<p-tab id="import-tab-deals">` PrimeNG перезаписывает
  `id` собственным computed-значением (`Tab.id = ${tabs.id}_tab_${value}`), а
  `id` не является input. DOM-проба: реальный id — `pn_id_1_tab_deals`, панель
  ссылается на `import-tab-deals`; такого узла нет. Дополнительно `aria-controls`
  каждого таба указывает на `pn_id_1_tabpanel_deals`, но `p-tabpanel` не
  используется и такого узла тоже нет. Скринридер не получает имя панели и
  связь tab → panel.
- **Почему Required:** это не стилистика, а фактически неработающий ARIA-контракт
  таб-виджета; требование a11y этапа 4.
- **Исправление:** обернуть контент в `<p-tabpanels><p-tabpanel value="...">`
  (PrimeNG сам свяжет id) или, как минимум, задать панели `aria-label` и убрать
  фиктивные `id`/`aria-labelledby`. Добавить DOM-тест на существование узла,
  на который ссылается `aria-labelledby`.

### R4. Выбор нового файла во время commit: результат старого файла показывается как результат нового — ✅ закрыт в `d104723`

- **Где:** `import-page.html:125-132` (input не блокируется), `import-page.ts:329-363`
  (`onFileSelected` сбрасывает `result`/`preview` и увеличивает `requestSequence`),
  `import-page.ts:458-495` (ответ commit не проверяет sequence и всегда пишет `result`).
- **Сценарий:** commit идёт (может длиться секунды из-за MOEX), пользователь
  выбирает другой `.xlsx`. `onFileSelected` очищает состояние, затем приходит
  успешный ответ commit → `result.set(...)`, тост «Импорт завершён» и панель
  результата **предыдущего** файла, тогда как `selectedFile` — новый. Пользователь
  может решить, что новый файл импортирован.
- **Почему Required:** нарушена целостность состояния экрана и доверие к
  результату; исправление маленькое.
- **Исправление:** `[disabled]="committing() || previewLoading()"` на file input и
  фиксировать sequence/File на момент commit, игнорируя устаревший ответ; либо
  блокировать `onFileSelected`, пока `committing()`.

### R5. `requiresSkips` учитывает ошибки сверки остатков — chain-mismatch требует лишний `allow_skips` и называется «ошибкой разбора» — ✅ закрыт в `70ebb9a` + `6f6c080`

- **Где:** `import-page.ts:277` (`issuesError`), `:285-291` (`requiresSkips`),
  `:319-323` (текст блокировки), `import-page.html:690-710` (чекбокс и «флажок
  обязателен»).
- **Что происходит:** `issues_error` — это **все** issue с `severity=error`,
  включая chain issues: `_chain_issues` кладёт `severity=row.severity`
  (`broker_import_preview.py:252-278`), а `MISMATCH`/`MISSING_IN_DB`/`EXTRA_IN_DB`/
  `OVERSOLD` всегда `error` (`broker_import_chain.py:203-266`). Новый
  `requiresSkips` = `issuesError() > 0`, поэтому **любое** расхождение остатков
  без единой битой строки и без deal errors требует `allow_skips`.
- **Проба:** preview только с `CHAIN_MISMATCH` (`deals_error=0`, `issues_error=1`,
  `chain_ok=false`, `can_commit=false`) даёт
  `requiresSkips=true`, `blockingReason="В отчёте есть ошибки разбора — включите
  пропуск проблемных строк…"`, чекбокс помечен обязательным.
- **Почему Required:** backend для такого отчёта требует только
  `accept_mismatches` (`_raise_chain_blocks`), а `allow_skips` не нужен. UI
  заставляет пользователя подтвердить пропуск, которого нет, и неверно называет
  расхождение остатков ошибкой разбора. Это регрессия основного сценария
  (приёмка §14.3/§14.5), появившаяся в исправлении R1.
- **Исправление:** считать «parser issues» как error-issues вне chain-кодов, например
  `issues.some(i => i.severity === 'error' && !i.code.startsWith('CHAIN_'))`
  (deal errors уже покрыты `deals_error`), либо отдавать с backend отдельное поле
  `parser_errors`. Использовать его в `requiresSkips` и в тексте блокировки;
  добавить тест «только `CHAIN_MISMATCH` → `requiresSkips=false`,
  `requiresMismatchAck=true`».

## Optional

Закрыты в `d104723`: 1, 2, 4, 5, 6, 7, 8, 9, 10 (для фильтра типов и
`clearMapping` отдельных тестов нет). Остались: 3 (MOEX-поиск при маппинге) и
11 (точки входа из «Портфеля»/«Настроек»). Ниже — исходный список `d392be2`.

1. **Маппинг не фильтруется по типу/площадке** (`import-page.ts:316-321`,
   `import-page.html:493-504`): облигационный код можно привязать к акции, и
   backend это примет (проверяется только существование id). Стоит фильтровать
   опции по `type`/`board` или предупреждать о несовпадении.
2. **`assetMap` живёт дольше файла:** `reset()` и `onFileSelected` его не чистят
   (`import-page.ts:329-363,533-546`), а для уже сопоставленных кодов пары не
   видны — только счётчик `appliedMappings`. Новый отчёт молча переиспользует
   старые привязки. Показывать список code → asset или очищать карту при смене
   файла (переиспользование в цепочке лет при этом осознанно подтверждать).
3. **Маппинг только по локальным активам** (`import-page.ts:548-560`): план §11.3
   говорит «поиск по локальным активам/MOEX». `AssetsService.search/create` есть,
   но не используются; если нужной бумаги нет локально, экран — тупик. Добавить
   поиск/создание или ссылку на нужный экран.
4. **Сбой `assets.list()`** даёт только toast, select остаётся пустым, retry нет —
   маппинг невозможен до перезагрузки страницы.
5. **После 409 commit** старый preview остаётся, кнопки «обновить предпросмотр»
   нет; заголовок `commitErrorTitle` для 409 всегда «расхождения», хотя 409
   бывает и при hash mismatch/истории (`import-page.ts:583-594`).
6. **Избыточный гейт для отчёта из одних дублей:** backend возвращает успешный
   no-op до проверок цепочки (`broker_import_commit.py:95-109`), а UI требует
   `accept_mismatches`/`allow_skips`, если в preview есть расхождения.
7. **Фокус после commit** не переносится на заголовок результата; секция с
   кнопкой исчезает, фокус уходит в body. `aria-live` есть, но фокус-менеджмент
   стоит добавить.
8. **Отклонённый файл не сбрасывает предыдущий выбор** (`import-page.ts:339-350`):
   после «слишком большой»/неверного расширения остаются старый файл и preview,
   хотя пользователь выбирал другой файл.
9. **Preview и commit могут идти одновременно:** `canPreview` не учитывает
   `committing()`, кнопка «Проверить отчёт» доступна во время commit.
10. **Пробелы в тестах:** нет кейсов на лимит 20 МБ, заголовки 413/422/502,
    блокировку по `issues_error` при `chain_ok`, ARIA-id вкладок, `clearMapping`,
    смену файла во время commit.
11. **Нет точек входа из «Портфеля» и «Настроек»**, обещанных планом §11; сейчас
    доступ только через sidebar/mobile. Решение допустимое, но его стоит
    зафиксировать в плане/доке.

## Nit

1. В progress-таблице было «278 passed» при фактических 279 (исправлено при
   обновлении прогресса).
2. Ошибка preview показывается и в `app-error-state`, и тостом с тем же текстом
   (`import-page.ts:397-410`). Дубля тостов нет, но два одинаковых сообщения.
3. `retryPreview()` — pass-through к `previewReport()` (`import-page.ts:414-416`);
   можно инлайнить.
4. `MAX_FILE_BYTES = 20 МБ` продублирован на клиенте и backend; для клиентского
   guard это нормально, но значения должны меняться вместе.
5. Вкладка «Пропущено» показывает `SKIPPED + ERROR` (`import-page.ts:255-257`), а
   карточка «Пропуски» — только `deals_skipped`; разница объяснена заголовком, но
   может путать.

## Что проверено

Раздел описывает исходный коммит `d392be2`; актуальное состояние исправлений —
в разделе «Re-review» выше.

### 1. Поток `/import`

- Один файл, проверка расширения и размера до отправки (`import-page.ts:339-350`),
  сброс состояния при выборе, guard от устаревших preview-ответов через
  `requestSequence` и `takeUntilDestroyed` (`:365-412`).
- Preview: карточки, брокер/период/SHA, 5 вкладок, пагинация 10/25/50,
  empty-state на каждой вкладке, skeleton при первом preview, overlay при
  повторном (`import-page.html:178-180,647-652`).
- Маппинг: выбор только `UNRESOLVED`, кнопки «Применить»/«Очистить», повторный
  preview с картой, затем commit с той же картой (`import-page.ts:424-456`).
- Commit: `expectedSha256: preview.sha256` (`:475`), результат, «Открыть
  портфель», «Обновить котировки», «Импортировать ещё отчёт» (`html:75-97`).
  Файл сохраняется при ошибках preview/commit (`spec:496-537`).
- Найденные дефекты — R1–R4.

### 2. Гейты

- `allow_skips` = `deals_error > 0 || OVERSOLD`; `accept_mismatches` =
  `requires_confirmation || !chain_ok || OVERSOLD` (`import-page.ts:264-277`).
  OVERSOLD требует оба флага — совпадает с `_raise_chain_blocks`
  (`broker_import_commit.py:238-274`), покрыто тестом и мутацией.
- `requires_confirmation` (CORPORATE_ACTION/UNSUPPORTED) закрыт `accept_mismatches`.
- `blockingReason` не даёт commit при нуле сделок, отсутствии новых сделок,
  unresolved-активах и неподтверждённых флагах.
- Не покрыты: ошибки разбора без deal (`can_commit=false`) — R1; 502/MOEX — R2.

### 3. Маппинг и цепочка

- Карта `Record<string, number>` уходит JSON в `asset_map`, значения — id из
  `assets.list()`, то есть существующие локальные активы; несуществующие id UI
  не генерирует. Backend повторно валидирует id и вернёт 400 при удалении актива.
- Повторный preview действительно применяет карту: `preview(file, assetMap)` и
  backend `build_preview(asset_map=...)`; тест проверяет второй вызов с `{ENPG:5}`
  и статус `ALIAS`.
- Ограничения — Optional 1–4.

### 4. Ошибки

- Все ответы проходят через `mapHttpError`, показывается только `error.message`;
  `details`/trace в DOM не попадают (`api-error.ts:99-130`,
  `import-page.ts:397-410,489-493`). Для 400/409/413/422/502 backend отдаёт
  безопасные сообщения (этап 3), для сети — «Нет связи с сервером».
- 409 при commit проверен тестом: файл остаётся, inline-alert + один toast,
  `result` не выставляется. 413/422 имеют отдельные заголовки, но не покрыты
  тестами.
- Утечки stack trace, путей и SQL нет.

### 5. API-клиент

- `postForm` не задаёт `Content-Type`, FormData отдаётся браузеру
  (`api-client.service.ts:35-43`), тест проверяет отсутствие заголовка.
- Поля commit: `file`, `asset_map`, `allow_skips`, `accept_mismatches`,
  `expected_sha256` — совпадают с `imports.py:71-110`; preview — `file` +
  `asset_map`. Флаги всегда отправляются явными `"true"/"false"`.
- `expected_sha256` берётся из preview того же File; при смене файла preview
  сбрасывается, поэтому hash не расходится.

### 6. Типы

- `models.ts:59-73` — только алиасы сгенерированных схем, без `any`; деньги/цены
  строками. `schema.ts` — чистые добавления (392 строки, 0 удалений), полностью
  воспроизводится из `app.openapi()`. `OperationResponse.source` —
  сгенерированное поле, фикстуры трёх specs дополнены. `strict: true` и
  `strictTemplates` проходят сборку.

### 7. UI/UX

- Деньги — `MoneyPipe`, цены — `PricePipe`, даты — `DatePipe`; `null` → «—».
  Счётчики/остатки — целые числа из API, арифметики на клиенте нет.
- 360 px: карточки в одну колонку, кнопки на всю ширину, defs в одну колонку,
  таблицы горизонтально скроллятся (`min-width` + `scrollable`), SHA переносится.
  1280 px: grid `auto-fit`, панели не растягиваются некорректно.
- Empty-state и loading есть на всех этапах; результат и предупреждения видны.

### 8. A11y

- `label for` у файла и чекбоксов, `aria-describedby` у подсказки, `ariaLabel` у
  селектов, `aria-live`/`role=status` для загрузки и результата, `scope="col"` и
  `aria-labelledby` у таблиц. Клавиатурная навигация вкладок — на PrimeNG.
- Сломаны id-связи вкладок — R3; фокус после commit — Optional 7.

### 9. Навигация

- `/import` — lazy-маршрут с title (`app.routes.ts:35-40`), пункт в
  `NAV_ITEMS` (`navigation.ts:15`), active-state по `/import` и `/import/`
  (`:49-51`), общий sidebar и мобильное меню; тесты навигации, shell и реальный
  переход на `/import` добавлены.

### 10. Тесты и сборка

- 12 кейсов экрана: старт, выбор файла, preview, вкладки, маппинг, гейты,
  OVERSOLD, ошибки preview/commit, пустой preview, котировки, размер файла.
  Тесты не тавтологичны: проверяют аргументы сервиса, тексты, состояние и
  сохранение файла; мутация oversold-гейта падает.
- 279 passed, build без предупреждений. Пробелы — Optional 10; тест R1
  закрепляет дефект и должен быть изменён вместе с исправлением.

### 11. Коммит

- Только scope 4: `features/import` (3 файла + spec), сервис/типы/API-клиент,
  маршрут, навигация, shell/specs, progress. Нет backend, миграций, `.xlsx`,
  PII, реального отчёта и чужих `docs/reviews/*`. Сообщение коммита содержит
  тело. Обновление статуса этапа 3 в progress — docs-only, допустимо.

## Итог

**PASS.** Все Required (R1–R5) закрыты. Parser issues блокируются strict-commit'ом
(400 `IMPORT_HAS_ERRORS`) и UI; chain-only mismatch требует только
`accept_mismatches`, parser issues — только `allow_skips`, OVERSOLD — оба;
`issues_error`/`can_commit` сохранены, `schema.ts` воспроизводится из OpenAPI.
`allow_skips` доступен для 502/MOEX, ARIA вкладок валидна, stale commit
игнорируется. Проверки: frontend **290**, backend **732**, targeted 71, build и
`ruff` зелёные. Остались Optional/Nit и backend-долг этапа 5
(`_ensure_bondization` игнорирует `allow_skips`).
