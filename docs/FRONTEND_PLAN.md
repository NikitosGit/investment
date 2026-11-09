# План реализации frontend — «Учет инвестиций»

- **Версия:** 1.0
- **Дата:** 2026-10-30
- **Статус:** готов к исполнению
- **Стек:** Angular 20.3.34 (CLI/build 20.3.42) + PrimeNG 20.4.0 (MIT) + `@primeuix/themes` 2.0.0 + Chart.js 4.4.9, TypeScript 5.9.3, SCSS, Karma + Jasmine
- **Связанные документы:** [`PLAN.md`](../PLAN.md), [`BACKEND_PLAN.md`](BACKEND_PLAN.md), [`FRONTEND_HANDOFF.md`](FRONTEND_HANDOFF.md)

## Прогресс

| Этап | Содержание | Статус | Ревью |
|---|---|---|---|
| 0 | Каркас, shell, тема, routing, proxy, API/error/formatting foundation | [x] | [x] |
| 1 | Data layer + Dashboard | [x] | [x] |
| 2 | Portfolio + asset search/add + asset detail + operations CRUD | [x] | [x] |
| 3 | Income | [x] | [x] |
| 4 | Settings/system | [x] | [x] |
| 5 | UX polish, responsive, a11y, ru-RU, E2E | [x] | [x] |
| 6 | Production integration, final tests, docs | [x] | [x] |

## 1. Цель и границы

### 1.1. Цель

Собрать локальное Angular-приложение, которое закрывает пять экранов MVP:

1. Дашборд.
2. Портфель.
3. Карточка актива.
4. Доходы.
5. Настройки.

Frontend работает только с замороженным API `/api`, не обращается к MOEX и не дублирует бизнес-расчёты backend.

### 1.2. Входит

- [x] Просмотр итогов, позиций, графика стоимости и ближайших купонов.
- [x] Поиск бумаг в MOEX через backend и добавление актива.
- [x] Создание, редактирование и удаление операций BUY/SELL.
- [x] Карточка актива с позицией, операциями, доходами и историей цен.
- [x] Выплаченные и ожидаемые доходы, ручное добавление, подтверждение, редактирование, удаление.
- [x] Настройки: автообновление, период дашборда, refresh, backup, экспорт JSON/CSV, health.
- [x] Адаптивная светлая тема, русский интерфейс, доступность с клавиатуры.
- [x] Production-сборка, раздача через FastAPI, `start.ps1`.

### 1.3. Не входит

- Авторизация и многопользовательский режим.
- Несколько портфелей.
- Иностранные активы, валюта, крипта.
- Комиссии, налоги, реализованная прибыль, FIFO, XIRR, TWR.
- Ожидаемые дивиденды и прогнозы.
- Импорт брокерских отчётов.
- Мобильное приложение; только адаптивная вёрстка.
- Playwright E2E в MVP; ручной сценарий обязателен, автоматизация — позже.

## 2. Стек и проверенные решения

Проверено 2026-10-30 на локальной машине: smoke-тест подтвердил `ng build` и Karma/Chrome headless на Angular 20.3.34 + Node 24.22.

| Компонент | Решение | Проверка |
|---|---|---|
| Node.js | 24.x локально (проверено `v24.22.0`); для CI — Node 20/22/24 LTS | Node 24 входит в официальный диапазон Angular 20 |
| npm | 11.x | локально `11.19.1` |
| Angular | 20.3.34, standalone + signals | установлен `@angular/core` 20.3.34 |
| Angular CLI | 20.3.42 | установлен `@angular/cli` 20.3.42 |
| Builder | `@angular/build:application` | сгенерированный `angular.json` |
| Тесты | Karma + Jasmine через `@angular/build:karma`; Chrome/Edge headless | `ng test`; `CHROME_BIN` + `--browsers=ChromeHeadless` |
| TypeScript | 5.9.3 | точный пин в `package.json` |
| RxJS | 7.8.2 | точный пин в `package.json` |
| Zone.js | 0.15.1 | точный пин в `package.json` |
| PrimeNG | **20.4.0** (точный пин, MIT) | MIT-линия 19–21; поддерживает Angular 20 |
| PrimeUI themes | `@primeuix/themes` **2.0.0**, preset Aura | MIT-линия 2.x; 3.x — коммерческая |
| Angular CDK | 20.2.14 | опционально; совместим с Angular 20 |
| Chart.js | 4.4.9 через `p-chart` | `p-chart` в PrimeNG 20 не deprecated |
| Иконки | PrimeIcons 7.0.0 | точный пин; совместим с PrimeNG 20.4.0 |
| Стили | SCSS | scaffold |
| Формы | Reactive Forms | решение |
| Состояние | signals + сервисы, без NgRx | решение |
| Пакеты | npm, `package-lock.json` | scaffold |

> **Node:** Angular 20 официально поддерживает Node 20.19+/22.12+/24.x. Связка Node 24.22 + Angular 20.3.34 проверена локально (`ng build`, Karma/Chrome headless), `npm audit` — 0 vulnerabilities. Версию зафиксировать в `.nvmrc`/README.

### 2.1. Решение по PrimeNG: 20.4.0 (MIT)

PrimeNG **19–21** распространяются по MIT; версии **≥22** — коммерческая лицензия с license key. Проект пинует **PrimeNG 20.4.0** — текущую MIT-линию, которая поддерживает Angular 20 и не тянет security advisories устаревшей линии Angular. Темы: `@primeuix/themes` **2.x — MIT**, **3.x — коммерческая**; используется **2.0.0**.

- Версии пинуются точно, без `^`: `"primeng": "20.4.0"`, `"@primeuix/themes": "2.0.0"`.
- License key не нужен; поле `license` в `providePrimeNG` не передаётся.
- Переход на PrimeNG ≥22 / `@primeuix/themes` 3.x — отдельное решение с юридической проверкой, вне MVP.

```ts
import Aura from '@primeuix/themes/aura';
import { providePrimeNG } from 'primeng/config';

providePrimeNG({
  theme: {
    preset: Aura,
    options: { darkModeSelector: false }, // только светлая тема
  },
  ripple: true,
});
```

### 2.2. Chart в PrimeNG 20

В PrimeNG 20 компонент `p-chart` не deprecated: используем `ChartModule` из `primeng/chart` и Chart.js 4.4.9. При этом:

- оборачиваем его в собственный `ValueChartComponent`;
- не размазываем Chart.js по фичам;
- при будущем обновлении PrimeNG меняем только обёртку.

### 2.3. Тестовый раннер: Karma + Jasmine

Angular 20 CLI использует тестовый builder `@angular/build:karma`; `karma.conf.js` не генерируется. Jasmine и `tsconfig.spec.json` — тестовый раннер проекта; конфигурация живёт в target `test` в `angular.json`.

- `npm test` запускает `ng test` в watch-режиме.
- CI/локально без watch: `npm test -- --watch=false --browsers=ChromeHeadless` (эквивалент скрипта `npm run test:ci`).
- Headless-браузер задаётся через `CHROME_BIN`, например Edge:
  `$env:CHROME_BIN = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"`.
- Отдельный `karma.conf.js` и кастомный launcher не нужны: `ChromeHeadless` + `CHROME_BIN`, указывающий на Edge/Chrome.
- Отдельный CI-скрипт не нужен: эта же команда используется в CI.

## 3. Архитектура

```text
frontend/
├── angular.json
├── package.json
├── proxy.conf.json
├── public/
└── src/
    ├── main.ts
    ├── styles.scss
    └── app/
        ├── app.component.ts
        ├── app.config.ts
        ├── app.routes.ts
        ├── core/
        │   ├── api/
        │   │   ├── api-client.service.ts
        │   │   ├── api-error.ts
        │   │   ├── schema.ts          # generated by openapi-typescript
        │   │   └── models.ts          # aliases + client-only types
        │   ├── interceptors/
        │   │   └── api-error.interceptor.ts
        │   ├── formatting/
        │   │   ├── money.pipe.ts
        │   │   ├── price.pipe.ts
        │   │   ├── percent.pipe.ts
        │   │   ├── share.pipe.ts
        │   │   ├── date.pipe.ts
        │   │   └── number-input.ts
        │   └── services/
        │       ├── health.service.ts
        │       └── notification.service.ts
        ├── shared/
        │   └── ui/
        │       ├── page-header/
        │       ├── stat-card/
        │       ├── empty-state/
        │       ├── error-state/
        │       ├── loading-skeleton/
        │       ├── period-switcher/
        │       └── price-source-badge/
        ├── layout/
        │   ├── navigation.ts
        │   ├── shell/
        │   └── sidebar/
        └── features/
            ├── dashboard/
            ├── portfolio/
            ├── asset-detail/
            ├── income/
            ├── settings/
            └── not-found/
```

### 3.1. Правила слоёв

- [x] `core` не импортирует `features`.
- [x] `shared` не знает о бизнес-сервисах фич; принимает данные через `input()`.
- [x] `features` оркестрируют сервисы, состояние и UI.
- [x] `layout` содержит только оболочку и навигацию.
- [x] Компоненты standalone, без NgModule.
- [x] Все компоненты `ChangeDetectionStrategy.OnPush`.
- [x] Сервисы — `providedIn: 'root'`, кроме page-scoped state (если появится).
- [x] Никаких прямых `HttpClient` вызовов из компонентов: только через `core/services`.

### 3.2. API-клиент

- [x] `ApiClient` инкапсулирует `HttpClient`, base URL `/api`, query params и типизацию.
- [x] Никаких `any` в публичных методах; типы — из `schema.ts`.
- [x] Ошибки нормализуются в `ApiError`.
- [x] Для скачивания файлов — отдельный метод с `observe: 'response'`, `responseType: 'blob'`.
- [x] Для отмены устаревших запросов (period switch) — `switchMap`/`AbortSignal`, чтобы не перезаписывать свежие данные старым ответом.

### 3.3. Модели

- [x] Сгенерировать `schema.ts` из OpenAPI.
- [x] В `models.ts` сделать удобные алиасы:

```ts
import type { components } from './schema';

export type Health = components['schemas']['HealthResponse'];
export type Portfolio = components['schemas']['PortfolioResponse'];
export type Asset = components['schemas']['AssetDetail'];
export type AssetListItem = components['schemas']['AssetListItem'];
export type Position = components['schemas']['PositionItem'];
export type Operation = components['schemas']['OperationResponse'];
export type Income = components['schemas']['IncomeItem'];
export type Dashboard = components['schemas']['DashboardResponse'];
export type Settings = components['schemas']['SettingsResponse'];
export type Quote = components['schemas']['QuoteItem'];
```

- [x] Не редактировать `schema.ts` вручную.
- [x] Для ошибки добавить клиентский тип, потому что error envelope не входит в OpenAPI:

```ts
export interface ApiErrorBody {
  error: {
    code: string;
    message: string;
    details: Record<string, unknown>;
  };
}
```

## 4. Интеграция с API

### 4.1. Базовые правила

- [x] Base URL в dev — `/api` через proxy; в prod — same origin.
- [x] Строковые деньги не парсить для расчётов; форматировать через `Intl.NumberFormat`.
- [x] Даты `YYYY-MM-DD` не пропускать через `new Date()` без необходимости.
- [x] Периоды дашборда и истории передавать на server-side query, не фильтровать массив на клиенте.
- [x] Не считать `market_value`, `invested`, `share`, `expected_coupons`, `income_paid_total` на клиенте.
- [x] Не считать `price_rub` для облигации на клиенте; показывать `price_rub` из ответа.
- [x] Списки не пагинировать; API не поддерживает pagination.
- [x] Все запросы типизировать; response mapping не должен менять деньги/даты.

### 4.2. Сервисы и endpoint'ы

| Сервис | Методы API |
|---|---|
| `HealthService` | `GET /api/health` |
| `PortfolioService` | `GET /api/portfolio`, `PATCH /api/portfolio` |
| `AssetsService` | `GET /api/assets`, `GET /api/assets/search`, `POST /api/assets`, `GET /api/assets/{asset_id}`, `POST /api/assets/{asset_id}/refresh`, `DELETE /api/assets/{asset_id}` |
| `OperationsService` | `GET /api/operations`, `POST /api/operations`, `PATCH /api/operations/{operation_id}`, `DELETE /api/operations/{operation_id}` |
| `PositionsService` | `GET /api/positions` |
| `IncomeService` | `GET /api/income`, `POST /api/income`, `PATCH /api/income/{income_id}`, `POST /api/income/{income_id}/mark-paid`, `DELETE /api/income/{income_id}` |
| `DashboardService` | `GET /api/dashboard`, `GET /api/snapshots` |
| `QuotesService` | `GET /api/quotes/{asset_id}/history`, `POST /api/quotes/refresh`, `POST /api/quotes/manual` |
| `SettingsService` | `GET /api/settings`, `PATCH /api/settings` |
| `SystemService` | `POST /api/backup`, `GET /api/export` |

### 4.3. Обработка ошибок

- [x] `api-error.interceptor.ts` ловит `HttpErrorResponse`.
- [x] Если тело соответствует `ApiErrorBody`, создать `ApiError` с `status`, `code`, `message`, `details`.
- [x] Если сеть недоступна — клиентский код `NETWORK_ERROR` (не backend-код), сообщение «Нет связи с backend».
- [x] Если тело не JSON — `UNKNOWN_ERROR`.
- [x] Не показывать stack trace и сырой JSON пользователю.
- [x] Для `422` разобрать `details.errors[]` и подсветить поля формы.
- [x] Для `409` показывать `message` и, где есть, `details.available`.
- [x] Для blob-запросов экспорта ошибка приходит как `Blob`; в сервисе/interceptor прочитать его как текст и попытаться распарсить envelope, иначе показать общий текст.

```ts
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}
```

### 4.4. Паттерн состояния страницы

```ts
readonly data = signal<Dashboard | null>(null);
readonly loading = signal(false);
readonly error = signal<ApiError | null>(null);

async load(period: Period): Promise<void> {
  this.loading.set(true);
  this.error.set(null);
  try {
    this.data.set(await firstValueFrom(this.dashboard.get(period)));
  } catch (error) {
    this.error.set(toApiError(error));
  } finally {
    this.loading.set(false);
  }
}
```

- [x] Signals для данных, загрузки и ошибки.
- [x] `computed` — только для UI-производных (пусто/не пусто, фильтр по типу, флаг «есть partial»).
- [x] Мутации: сервис → toast → reload затронутого экрана.
- [x] Не держать глобальный store; каждый экран загружает нужные данные.
- [x] После создания операции/дохода перезагружать позиции, дашборд и карточку актива при возврате.
- [x] Для period switch использовать `switchMap` или проверку sequence id, чтобы late response не перетёр свежий.

## 5. Маршрутизация

| Путь | Компонент | Загрузка | Заголовок |
|---|---|---|---|
| `/dashboard` | `DashboardPage` | lazy `loadComponent` | Дашборд |
| `/portfolio` | `PortfolioPage` | lazy `loadComponent` | Портфель |
| `/assets/:id` | `AssetDetailPage` | lazy `loadComponent` | Карточка актива |
| `/income` | `IncomePage` | lazy `loadComponent` | Доходы |
| `/settings` | `SettingsPage` | lazy `loadComponent` | Настройки |
| `''` | redirect → `/dashboard` | — | — |
| `**` | `NotFoundPage` | lazy `loadComponent` | Страница не найдена |

```ts
export const routes: Routes = [
  {
    path: '',
    component: ShellComponent,
    children: [
      { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
      {
        path: 'dashboard',
        title: 'Дашборд',
        loadComponent: () =>
          import('./features/dashboard/dashboard-page').then((m) => m.DashboardPage),
      },
      {
        path: 'portfolio',
        title: 'Портфель',
        loadComponent: () =>
          import('./features/portfolio/portfolio-page').then((m) => m.PortfolioPage),
      },
      {
        path: 'assets/:id',
        title: 'Карточка актива',
        loadComponent: () =>
          import('./features/asset-detail/asset-detail-page').then((m) => m.AssetDetailPage),
      },
      {
        path: 'income',
        title: 'Доходы',
        loadComponent: () =>
          import('./features/income/income-page').then((m) => m.IncomePage),
      },
      {
        path: 'settings',
        title: 'Настройки',
        loadComponent: () =>
          import('./features/settings/settings-page').then((m) => m.SettingsPage),
      },
      {
        path: '**',
        title: 'Страница не найдена',
        loadComponent: () =>
          import('./features/not-found/not-found-page').then((m) => m.NotFoundPage),
      },
    ],
  },
];
```

- [x] `provideRouter(routes, withComponentInputBinding())`.
- [x] `:id` читать через `input()`/`ActivatedRoute`; при смене id перезагружать данные.
- [x] Навигация в sidebar: Дашборд, Портфель, Доходы, Настройки.
- [x] Активная ссылка — `routerLinkActive`.
- [x] На мобильном — выпадающее меню/навигация (slide-down), без постоянного sidebar.

## 6. Ошибки, загрузка, пустые состояния, уведомления

### 6.1. Стратегия

| Ситуация | UI |
|---|---|
| Первичная загрузка | Skeleton/ProgressSpinner в области контента; не блокировать весь layout |
| Ошибка загрузки | Inline `ErrorState` с сообщением и кнопкой «Повторить» |
| Пустой список | `EmptyState` с CTA (например, «Добавить актив») |
| Мутация успешна | Toast success + reload |
| Мутация отклонена | Toast error с `message`; для 422 — inline ошибки полей |
| Долгая операция (refresh) | Loading на кнопке, disable, текст «Обновляем…» |
| 409 refresh | Информационный toast «Обновление уже выполняется» |
| Нет сети | ErrorState/Toast «Нет связи с backend» |

### 6.2. Toast

- [x] Подключить `MessageService` и `<p-toast>` в shell.
- [x] Success — коротко, без технических деталей.
- [x] Error — `error.message`; при наличии `details` — не показывать весь объект, только понятные поля.
- [x] Не показывать toast на каждый HTTP-запрос; только на действия пользователя.

### 6.3. Подтверждения

- [x] `ConfirmationService` + `<p-confirmdialog>`.
- [x] Подтверждать: удаление операции, удаление дохода, удаление актива, подтверждение выплаты купона.
- [x] В тексте удаления операции предупреждать: «Если после удаления история станет некорректной, backend отклонит операцию».
- [x] В тексте удаления актива: «Удалить можно только актив без операций и выплаченных доходов».

## 7. Dev proxy и production

### 7.1. Dev

`proxy.conf.json`:

```json
{
  "/api": {
    "target": "http://127.0.0.1:8000",
    "secure": false,
    "changeOrigin": true,
    "logLevel": "info"
  }
}
```

`angular.json`:

```json
{
  "serve": {
    "options": {
      "proxyConfig": "proxy.conf.json"
    }
  }
}
```

- [x] `npm start` → `http://localhost:4200`.
- [x] Frontend обращается к `/api/...`, proxy уходит на `127.0.0.1:8000`.
- [x] CORS в dev не обязателен при proxy, но backend уже разрешает `localhost:4200` и `127.0.0.1:4200`.

### 7.2. Production

- [x] `ng build` с production-конфигурацией.
- [x] Output: repo-root `dist/browser` (`D:\Work\ai test\dist\browser`); в `angular.json` задать `"outputPath": { "base": "../dist" }` (без этого Angular 20 положит сборку в `frontend/dist/<project>/browser`).
- [x] FastAPI раздаёт статику после API-роутов.
- [x] SPA fallback: неизвестные не-API пути возвращают `index.html`.
- [x] `/api/*`, `/docs`, `/openapi.json` не должны попадать в fallback.
- [x] Хэшированные assets кэшировать надолго; `index.html` — no-cache.

Вариант реализации (Stage 6):

```python
# backend/app/main.py — только статика, API-контракт не меняется
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse

DIST_DIR = (Path(__file__).resolve().parents[2] / "dist" / "browser").resolve()

if DIST_DIR.is_dir():
    # 1. Сначала API и docs (они уже добавлены выше).
    # 2. Затем catch-all для SPA, но не для /api, /docs и /openapi.json.
    @application.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404)
        if full_path in {"docs", "openapi.json"} or full_path.startswith("docs/"):
            raise HTTPException(status_code=404)

        candidate = (DIST_DIR / full_path).resolve()
        if candidate.is_file() and candidate.is_relative_to(DIST_DIR):
            return FileResponse(candidate)
        return FileResponse(DIST_DIR / "index.html")
```

Если используется `StaticFiles`, нужен subclass с fallback на `index.html` для 404, иначе deep links (`/assets/1`) получат JSON 404. В любом варианте проверить:

- [x] `/` → SPA.
- [x] `/dashboard` → SPA.
- [x] `/assets/1` → SPA.
- [x] `/api/health` → JSON.
- [x] `/docs` → Swagger.
- [x] `/openapi.json` → OpenAPI.

### 7.3. `start.ps1`

Скрипт в корне репозитория:

- [x] Проверяет наличие `uv`; если нет — использует `python -m uv`.
- [x] Выполняет `alembic upgrade head` в `backend`.
- [x] Если нет `dist/browser/index.html` или передан `-Build` — выполняет `npm ci` (если нужно) и `npm run build` в `frontend`.
- [x] Запускает `uvicorn app.main:app --host 127.0.0.1 --port 8000`.
- [x] Опционально открывает `http://127.0.0.1:8000`.
- [x] Понятно сообщает, если Node/npm не установлены.

```powershell
param([switch]$Build)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$uvCommand = Get-Command uv -ErrorAction SilentlyContinue
if ($uvCommand) {
    $uvExe = 'uv'
    $uvArgs = @()
} else {
    $uvExe = 'python'
    $uvArgs = @('-m', 'uv')
}

Push-Location (Join-Path $root 'backend')
& $uvExe @uvArgs run alembic upgrade head
Pop-Location

$distIndex = Join-Path $root 'dist\browser\index.html'
if ($Build -or -not (Test-Path $distIndex)) {
    Push-Location (Join-Path $root 'frontend')
    npm ci
    npm run build
    Pop-Location
}

Push-Location (Join-Path $root 'backend')
& $uvExe @uvArgs run uvicorn app.main:app --host 127.0.0.1 --port 8000
Pop-Location
```

Скрипт — ориентир; при реализации проверить splatting `@uvArgs` в PowerShell 5.1/7 и не запускать `npm ci` при каждом старте без необходимости.

## 8. Этапы

### [x] Этап 0. Каркас, shell, тема, routing, proxy, API foundation

**Цель:** приложение запускается, выглядит как светлая русская оболочка, ходит в `/api/health` через proxy, имеет типы, форматтеры и базовые UI-компоненты.

**Deliverables**

- [x] Создан `frontend/` через Angular CLI 20.3.42: standalone, routing, SCSS, npm.
- [x] В `package.json` добавлен скрипт `"api:types": "openapi-typescript http://127.0.0.1:8000/openapi.json -o src/app/core/api/schema.ts"`; тесты запускаются командой `npm test -- --watch=false --browsers=ChromeHeadless`.
- [x] Зафиксированы точные версии: Angular `20.3.34`, Angular CLI/build `20.3.42`, `@angular/cdk` `20.2.14`, PrimeNG `20.4.0`, `@primeuix/themes` `2.0.0`, PrimeIcons `7.0.0`, Chart.js `4.4.9`, TypeScript `5.9.3`, RxJS `7.8.2`, Zone.js `0.15.1`, Karma + Jasmine (`@angular/build:karma`).
- [x] PrimeNG 20.4.0 (MIT) установлен без license key; `providePrimeNG` без поля `license`.
- [x] Настроены `providePrimeNG` Aura light, `provideHttpClient`, `provideRouter`, `MessageService`, `ConfirmationService`.
- [x] Использовать kebab-case селекторы PrimeNG 20 (`p-select`, `p-table`, `p-dialog`); CamelCase-варианты не использовать.
- [x] Глобальные стили: Aura preset из `@primeuix/themes`, PrimeIcons, reset, типографика, layout-токены, светлая тема.
- [x] Shell: sticky topbar, desktop sidebar, responsive mobile navigation, router-outlet, toast, confirm dialog.
- [x] Маршруты из §5 с lazy `loadComponent`.
- [x] `proxy.conf.json` и `angular.json` serve options; production output — repo-root `dist/browser` (`outputPath.base = "../dist"`).
- [x] `core/api`: `ApiClient`, `ApiError`, `api-error.interceptor`.
- [x] `schema.ts` сгенерирован; `models.ts` с алиасами.
- [x] Форматтеры/пайпы: money, price, percent, share, date-time; unit-тесты.
- [x] Shared UI: page-header, stat-card, empty-state, error-state, loading-skeleton, period-switcher, price-source-badge.
- [x] `README.md` frontend: установка, запуск, тесты, генерация типов.

**Files/areas**

```text
frontend/angular.json
frontend/package.json
frontend/proxy.conf.json
frontend/src/styles.scss
frontend/src/app/app.config.ts
frontend/src/app/app.routes.ts
frontend/src/app/layout/**
frontend/src/app/core/api/**
frontend/src/app/core/formatting/**
frontend/src/app/shared/ui/**
```

**API endpoints:** `GET /api/health` (проверка proxy).

**Acceptance criteria**

- [x] `npm ci` устанавливает зависимости с чистого `package-lock.json`.
- [x] `npm start` открывает `http://localhost:4200`, shell отображается без ошибок в консоли.
- [x] Переходы по всем маршрутам работают, активный пункт подсвечен.
- [x] `GET /api/health` через proxy возвращает `status=ok`.
- [x] Тема светлая, Aura, русские подписи, нет тёмного режима.
- [x] `npm run build` проходит.
- [x] `npm test -- --watch=false --browsers=ChromeHeadless` проходит (shell + pipes); `CHROME_BIN` указывает на Edge/Chrome.
- [x] Нет `any` в API-клиенте, нет бизнес-расчётов.

**Tests**

- [x] Unit: `MoneyPipe`, `PricePipe`, `PercentPipe`, `SharePipe`, `DatePipe`.
- [x] Unit: `ApiError` mapping для envelope, network error, unknown error.
- [x] Component: `ShellComponent` рендерит навигацию и router-outlet, мобильный toggle.
- [x] Smoke: `App` создаётся; `HttpTestingController` не имеет неожиданных запросов.

**Review checkpoint**

- [x] Ревью архитектуры: слои, standalone, OnPush, отсутствие NgModule.
- [x] Ревью темы: Aura, 16px base, контраст, отсутствие тёмной темы.
- [x] Ревью версий: PrimeNG 20.4.0 и `@primeuix/themes` 2.0.0 запинены (MIT), license key отсутствует.
- [x] Ревью тестового раннера: Karma + Jasmine через `@angular/build:karma` (без `karma.conf.js`), `npm test -- --watch=false --browsers=ChromeHeadless`.
- [x] Ревью API-клиента: типы, ошибки, отсутствие бизнес-логики.

**Review findings / status:** **PASS** — независимое ревью после миграции на Angular **20.3.34** + PrimeNG **20.4.0** (MIT) / `@primeuix/themes` **2.0.0**: **0 Critical, 0 Required**. Закрыты находки: **R1** — `aria-current="page"` и активный раздел выводятся из `activeSection`, `/assets/:id` относится к «Портфелю»; **R2** — smoke-тест `AppComponent` с реальными маршрутами, `provideHttpClientTesting()` и `http.verify()`; **R3** — production output repo-root `dist/browser`; **R4** — sidebar и мобильное меню используют единый active-state без дублирования; **R5** — обоснование MIT-линии PrimeNG 20 / themes 2.0.0 зафиксировано, license key не требуется. Финально: **70 Karma-тестов** (64 базовых + 6 edge-case тестов `navigation.ts`) в Chrome headless (Edge через `CHROME_BIN`), `npm run build`, `npm audit --omit=dev` — **0 vulnerabilities**. `GET /api/health` через dev-proxy вернул `200`/`status=ok`; shell и все маршруты отрисованы в headless-браузере. Визуальные pixel-проверки 360/768/1280 и полный a11y-аудит осознанно отложены до Stage 5; non-blocking nits: сгенерированный `schema.ts` содержит повреждённую кодировку комментариев backend (на типы не влияет), базовые стили Aura 16px требуют визуальной проверки на малых экранах.

Заметки по реализации:

- PrimeNG **19–21 — MIT**, **22+ — коммерческая лицензия**; проект остаётся на MIT-линии 20.4.0. Angular 20.3.34 — текущая поддерживаемая линия; прежний scaffold на устаревшей линии имел security advisories, поэтому пересобран.
- Shell: sticky topbar + desktop sidebar (≥ 901 px), мобильное slide-down меню (hamburger, `aria-expanded`, Escape, закрытие при переходе в desktop). Активный раздел и `aria-current` выводятся из одного `activeSection` signal (router events); `/assets/:id` относится к «Портфелю».
- Добавлены регрессионные тесты: активная навигация `/assets/1` → `/portfolio`; smoke `AppComponent` с реальными маршрутами, `provideHttpClientTesting()` и проверкой `http.verify()`.
- `ApiClient.post` по умолчанию отправляет `{}` (не `null`); добавлен `SharePipe` для долей (`0.2789` → `27,89 %`); `DatePipe` нормализует ISO-дроби длиннее миллисекунд; `.p-confirmdialog` приведён к фактическому классу PrimeNG.
- Сгенерированный `schema.ts` содержит комментарии backend с нарушенной кодировкой исходников; на типы и работу приложения не влияет.

---

### [x] Этап 1. Data layer + Dashboard

**Цель:** дашборд показывает реальные данные seed: итоги, график, позиции, ближайшие купоны, partial/stale-состояния.

**Deliverables**

- [x] Типы и сервисы: Dashboard, Positions (для портфеля), Portfolio, Health.
- [x] `DashboardPage`: заголовок, 5 карточек, period switcher, график, таблица позиций, ближайшие купоны.
- [x] Карточки: стоимость, вложено, выплаченные дивиденды, выплаченные купоны, ожидаемые купоны.
- [x] Period switch: `1M`, `3M`, `1Y`, `ALL`; запрос `GET /api/dashboard?period=...`.
- [x] Переключатель периода меняет только текущий вид; сохранённый default `dashboard_period` редактируется на экране настроек.
- [x] Первичная загрузка — `GET /api/dashboard` без `period`: backend применит сохранённый `dashboard_period`, активная кнопка берётся из `response.period`.
- [x] Chart.js: две линии (market_value, invested), даты по X, tooltip ru-RU, легенда.
- [x] Таблица позиций: тикер, тип, количество, средняя, текущая цена, стоимость, доля; ссылка на карточку. Использовать `dashboard.positions`, без отдельного запроса.
- [x] Ближайшие купоны: дата, тикер, сумма, количество; ссылка в доходы.
- [x] Partial warning при `is_partial=true`; stale badge по `is_stale`/`price_source`.
- [x] Empty state для пустого портфеля; error state с retry; skeleton.
- [x] Chart wrapper `ValueChartComponent` в `shared/ui`, чтобы изолировать Chart.js; импортировать `ChartModule` из `primeng/chart`, типы — из `chart.js`.

**Files/areas**

```text
frontend/src/app/core/services/dashboard.service.ts
frontend/src/app/core/services/positions.service.ts
frontend/src/app/core/services/portfolio.service.ts
frontend/src/app/core/services/settings.service.ts
frontend/src/app/features/dashboard/**
frontend/src/app/shared/ui/stat-card/**
frontend/src/app/shared/ui/period-switcher/**
frontend/src/app/shared/ui/value-chart/**
```

**API endpoints**

- `GET /api/dashboard?period=1M|3M|1Y|ALL`
- `GET /api/portfolio`
- `GET /api/health` (для индикатора, опционально)

**Acceptance criteria**

- [x] С seed дашборд показывает `16242.00`, `15918.45`, `200.00`, `525.00`, `1575.00`.
- [x] Позиции: SBER 15 @110, ОФЗ 15 @95.123%, доли `0.2789`/`0.7211`.
- [x] Ближайшие купоны: 3 записи по `525.00`.
- [x] Переключение периода меняет `series` и не меняет `totals`.
- [x] При `is_partial=true` виден warning; при `is_stale=true` виден бейдж с датой.
- [x] Нет клиентского пересчёта итогов, долей, купонов.
- [x] Пустой портфель показывает EmptyState, ошибка — ErrorState с retry.

**Tests**

- [x] Unit: `DashboardService` формирует корректный URL с period; первичный запрос идёт без `period`.
- [x] Unit: mapping `Dashboard` не теряет строковые деньги и `is_partial`.
- [x] Component: карточки рендерят значения; period switch вызывает сервис с нужным периодом.
- [x] Component: partial warning и stale badge.
- [x] Component: empty/error/loading states.
- [x] Chart: замокать `ValueChartComponent` или canvas context; не требовать реального canvas HTML в Karma/headless-браузере.

**Review checkpoint**

- [x] Ревью контракта: поля совпадают с OpenAPI.
- [x] Ревью расчётов: на клиенте нет арифметики денег.
- [x] Ревью графика: данные не агрегируются/не интерполируются; series из API выводится точка-в-точку.
- [x] Ревью состояний: loading/empty/error/partial/stale.

**Review findings / status:** **PASS после исправлений** — 2026-11-01, ревью по skill `code-review-and-quality`. Исправлено в ходе ревью: (R1) `DashboardResponse.period` приходит строкой, `as Period` убран; добавлен runtime guard `toPeriod()` и fallback на предыдущий период + тесты на неизвестный период; (R2) удалён мёртвый `trackPosition`; (R3) из таблицы убран англоязычный бейдж `RUB`/`PERCENT` — цена уже подписана `₽`/`%`; (R4) график больше не сглаживается (`tension: 0`), данные не интерполируются; (R5) исправлена высота `p-chart` (canvas заполняет 320 px, а не 147 px) и переполнение подписей X на 360 px (`autoSkipPadding`, без принудительного `maxTicksLimit`). Добавлен регрессионный тест на late response: ответ устаревшего периода не перезаписывает свежий. Проверки: **95 Karma-тестов** в Chrome headless (Edge через `CHROME_BIN`), `npm run build`, живая проверка seeded API (`16242.00`/`15918.45`/`200.00`/`525.00`/`1575.00`, series 183 точки, SBER/ОФЗ, 3 купона, `is_stale=true` для обеих позиций). Headless-проверка 1280 px и 360 px: горизонтального скролла страницы нет, `scrollWidth=viewport`; консоль без ошибок и NG0100. Mutation-проверка: отключение sequence guard и отключение partial warning роняют по одному тесту. Осознанно отложено до Stage 5: caption/aria-label таблиц, клавиатурный focus в диалогах, полный a11y-аудит; горизонтальный скролл широкой таблицы позиций на узких экранах — намеренный.

---

### [x] Этап 2. Portfolio, asset search/add, asset detail, operations CRUD

**Цель:** можно добавить актив, открыть карточку, создать/изменить/удалить BUY/SELL, увидеть корректную позицию и обработать ошибки.

**Deliverables**

- [x] `PortfolioPage`: список позиций, фильтр «Все / Акции / Облигации», итоги, кнопка «Добавить актив».
- [x] Фильтр типа — клиентский по `asset.type`; данные не перезапрашиваются.
- [x] Диалог поиска MOEX: debounce 400 мс, запрос `GET /api/assets/search?q=`, результаты, кнопка «Добавить».
- [x] Добавление: `POST /api/assets` с `{secid, board}`; обработка `409 ASSET_ALREADY_EXISTS`, `502 MOEX_*`.
- [x] Сравнение результатов поиска с локальными активами по `secid + board`, чтобы показать «Уже добавлен».
- [x] `AssetDetailPage`: карточка актива, позиция, операции, доходы, история цен, кнопка refresh, удаление.
- [x] Позиция в карточке — из `GET /api/positions` по `asset.id`; если позиции нет — «Нет открытой позиции» и CTA «Добавить операцию».
- [x] История операций — `GET /api/operations?asset_id=`.
- [x] Доходы — `GET /api/income?asset_id=`; в карточке разделены на выплаченные и ожидаемые группировкой по `status` без пересчёта сумм.
- [x] График цены — `GET /api/quotes/{asset_id}/history?period=1Y`; реализована таблица истории с выбором периода; отдельный line-chart оставлен опциональным.
- [x] Диалог операции: create/edit, BUY/SELL, дата, количество, цена, note.
- [x] Для облигации — переключатель `RUB`/`PERCENT`; подпись текущего номинала.
- [x] Валидация формы: quantity integer > 0; price > 0, до 6 знаков; дата обязательна.
- [x] `PATCH` только изменённых полей; `DELETE` с подтверждением.
- [x] Обработка `409 INSUFFICIENT_QUANTITY` с `available`/`requested`; `400` — сообщение backend; `422` — поля.
- [x] `POST /api/assets/{asset_id}/refresh` — кнопка с loading; `502` — toast.
- [x] `DELETE /api/assets/{asset_id}` — confirm; `409 ASSET_IN_USE` — объяснение; `204` — возврат в портфель.
- [x] Не считать `price_rub`, среднюю и стоимость на клиенте; показывать ответы API.

**Files/areas**

```text
frontend/src/app/features/portfolio/**
frontend/src/app/features/asset-detail/**
frontend/src/app/core/services/assets.service.ts
frontend/src/app/core/services/operations.service.ts
frontend/src/app/core/services/positions.service.ts
frontend/src/app/core/services/income.service.ts
frontend/src/app/core/services/quotes.service.ts
frontend/src/app/core/formatting/labels.ts
frontend/src/app/core/formatting/date-input.ts
frontend/src/app/core/formatting/validators.ts
frontend/src/app/shared/ui/positions-table/**
frontend/src/app/shared/ui/select-option.ts
frontend/src/app/layout/shell/**        # существующий глобальный p-confirm-dialog
```

**API endpoints**

- `GET /api/assets`
- `GET /api/assets/search?q=`
- `POST /api/assets`
- `GET /api/assets/{asset_id}`
- `POST /api/assets/{asset_id}/refresh`
- `DELETE /api/assets/{asset_id}`
- `GET /api/operations?asset_id=`
- `POST/PATCH/DELETE /api/operations`
- `GET /api/positions`
- `GET /api/income?asset_id=`
- `GET /api/quotes/{asset_id}/history?period=`

**Acceptance criteria**

- [x] Портфель показывает SBER и ОФЗ, фильтр «Акции» оставляет SBER, «Облигации» — ОФЗ.
- [x] Поиск «SBER» (при сети) находит бумагу; повторное добавление даёт понятную ошибку.
- [x] Карточка SBER: 15 шт., средняя 110, стоимость 4530, операции 3.
- [x] Карточка ОФЗ: 15 шт., 95.123%, номинал 800, амортизация 200, операции 1.
- [x] Покупка 5 @300 обновляет позицию после reload; продажа 20 при остатке 15 показывает «Нельзя продать 20: доступно 15».
- [x] Операция облигации в PERCENT сохраняется; `price_rub` рассчитывает backend (payload покрыт unit-тестом).
- [x] Редактирование и удаление операции работают; удаление, ломающее историю, обрабатывает 409.
- [x] Удаление актива с операциями блокируется с понятным сообщением.
- [x] Нет клиентских расчётов денег.

**Tests**

- [x] Unit: `AssetsService.search` URL, `OperationsService` payload для BUY/SELL и bond PERCENT.
- [x] Unit: маппинг `INSUFFICIENT_QUANTITY` в `ApiError` с `available`.
- [x] Unit: `positiveInteger`/`positiveDecimal` валидаторы, нормализация десятичных, ISO-даты.
- [x] Component: фильтр портфеля, empty/error/loading, добавление актива.
- [x] Component: форма операции — обязательные поля, quantity/price, переключатель PERCENT для облигации, PATCH только изменённых полей.
- [x] Component: 409 oversell показывает сообщение и не закрывает диалог.
- [x] Component: confirm удаления; 204 закрывает/навигирует; 409 остаётся.
- [x] Component: asset detail загружает asset/positions/operations/income/quotes.
- [x] Component: shared `PositionsTableComponent` и поиск с debounce/повторным открытием.

**Review checkpoint**

- [x] Ревью форм: Reactive Forms, валидаторы, ошибки полей.
- [x] Ревью операций: нет клиентской нормализации цены; payload соответствует API.
- [x] Ревью destructive actions: confirm, обработка 409, reload.
- [x] Ревью MOEX-зависимых сценариев: offline/502, retry, отсутствие бесконечных повторов.

**Review findings / status:** **PASS после исправлений** — 2026-11-01, ревью по skill `code-review-and-quality`. Исправлено в ходе ревью: (R1) таблица позиций дублировалась на дашборде и в портфеле — вынесена в `shared/ui/positions-table` с едиными форматированием и `data-position-link`; (R2) при повторном открытии поиска старый запрос мог перезаписать результаты — добавлен `reset$` + `switchMap`-отмена; (R3) сравнение «уже добавлен» шло только по `secid` — теперь по `secid + board`; (R4) ответы `reloadDetails`/`refresh`/`delete` могли примениться после смены `assetId` — добавлены sequence/id-guards; (R5) датапикер автоматически раскрывался при открытии диалога — `showOnFocus=false`; (R6) цена в edit-форме показывалась как `100.000000` — строковая нормализация без арифметики (`trimDecimalZeros`), PATCH не отправляет неизменившиеся поля; (R7) иконочные кнопки операций получили доступные `ariaLabel`; (R8) таблицы обрезались на 1280 px — `size="small"` + shared-таблица; (R9) empty state дашборда различает пустой портфель и отсутствие открытых позиций при наличии активов. Проверки: **161 Karma-тест** в Chrome headless (Edge через `CHROME_BIN`), `npm run build`, live-проверка 1280/360 px (`scrollWidth=viewport`, консоль без ошибок/NG0100): портфель SBER/ОФЗ, фильтры, карточки SBER и ОФЗ, операции/доходы/история цен, поиск SBER с бейджем «Уже добавлен», oversell 20 → 409 с сообщением и открытым диалогом, edit-форма с prefill. Backend MOEX ISS fix выполнен (commit `2834062`); после перезапуска backend live-добавление GAZP через `/api/assets` подтверждено (`201`, lot_size=10), затем актив удалён (`204`), seed-данные восстановлены. `TQOB` поддержан; `SU26238RMFS4` мигрирует `TQCB→TQOB`, цена обновляется с MOEX. Mutation-проверка: отключение фильтра портфеля и PATCH-only роняют тесты. Осознанно отложено до Stage 5: полный a11y-аудит, focus первого невалидного поля, caption/aria-label таблиц; отдельный график истории цен не добавлялся (таблица уже закрывает потребность).

---

### [x] Этап 3. Income

**Цель:** экран доходов с вкладками, фильтрами, ручным добавлением, подтверждением купона, редактированием и удалением.

**Deliverables**

- [x] `IncomePage` с вкладками «Выплаченные» / «Ожидаемые купоны».
- [x] Запрос `GET /api/income?status=PAID|EXPECTED`; смена вкладки меняет `status`.
- [x] Фильтры: `kind` (DIVIDEND/COUPON), `asset_id`, `from`, `to`; кнопка «Сбросить».
- [x] Таблица: дата выплаты, тикер, тип, статус, количество, сумма за единицу, итог, источник, overdue.
- [x] Карточка итогов: дивиденды, купоны, ожидаемые купоны; подпись «По всему портфелю».
- [x] Диалог ручного дохода: kind, asset, amount_total, pay_date, quantity (optional), amount_per_unit (optional), record_date (optional), note.
- [x] `POST /api/income`; всегда PAID; после успеха — reload и toast.
- [x] Редактирование PAID: amount_total, quantity, pay_date, note; total авторитетен.
- [x] Подтверждение EXPECTED: диалог с prefill `amount_total` и `pay_date`; `POST /mark-paid`.
- [x] Обработка `409 INCOME_ALREADY_PAID`; reload.
- [x] Редактирование EXPECTED: только note/record_date; не показывать редактирование суммы/даты, если backend их запрещает.
- [x] Удаление дохода с confirm; EXPECTED — предупреждение, что MOEX может синхронизировать снова.
- [x] Overdue badge для `is_overdue=true`.
- [x] Кнопка «Обновить дивиденды» → `POST /api/income/dividends/sync`; после успеха reload и переход на вкладку PAID.
- [x] Колонка «Дата реестра» в таблице доходов.
- [x] EmptyState для каждой вкладки; ErrorState с retry.

**Files/areas**

```text
frontend/src/app/features/income/**
frontend/src/app/core/services/income.service.ts
frontend/src/app/core/services/assets.service.ts
frontend/src/app/shared/ui/stat-card/**
```

**API endpoints**

- `GET /api/income?status=&kind=&asset_id=&from=&to=`
- `POST /api/income`
- `PATCH /api/income/{income_id}`
- `POST /api/income/{income_id}/mark-paid`
- `POST /api/income/dividends/sync?asset_id=`
- `DELETE /api/income/{income_id}`
- `GET /api/assets` (для select)

**Acceptance criteria**

- [x] Вкладка PAID показывает дивиденд `200.00` и купон `525.00`.
- [x] Вкладка EXPECTED показывает 3 купона по `525.00`, итог `1575.00` (seed-данные; live-БД разошлась после MOEX-синхронизации).
- [x] Фильтр по облигации/типу работает; totals не меняются и подписаны как портфельные.
- [x] Ручной дивиденд `150.00` появляется в PAID.
- [x] Mark-paid переводит EXPECTED в PAID; повторный вызов показывает 409.
- [x] Редактирование суммы PAID обновляет `amount_per_unit`.
- [x] Удаление работает; overdue отображается.
- [x] Кнопка «Обновить дивиденды» загружает выплаты и показывает сводку/ошибки провайдера.
- [x] Нет клиентского расчёта суммы купона или дивиденда.

**Tests**

- [x] Unit: `IncomeService.list` формирует query params; mark-paid payload.
- [x] Unit: обработка `INCOME_ALREADY_PAID`.
- [x] Component: переключение вкладок и фильтры.
- [x] Component: форма ручного дохода (обязательные поля).
- [x] Component: mark-paid prefill и успешный reload.
- [x] Component: overdue badge; totals label.

**Review checkpoint**

- [x] Ревью семантики PAID/EXPECTED: total авторитетен, expected нельзя редактировать как paid.
- [x] Ревью filters/totals: totals портфельные, не фильтрованные.
- [x] Ревью ошибок 409/422.
- [x] Ревью UX подтверждения выплаты.

**Review findings / status:** **PASS после исправлений** — 2026-11-01, ревью по skill `code-review-and-quality`. Исправлено в ходе ревью: (R1) таблица доходов получила доступное имя через `aria-labelledby` (`pt.table`); (O1) смена/сброс фильтров сбрасывает данные, поэтому ошибка запроса показывает ErrorState, а не старые строки; (O2) `retry()` перезагружает список активов и доходы, предупреждение по активам не дублируется; (O3) специальная обработка 409 только для `INCOME_ALREADY_PAID`, остальные 409 остаются в диалоге как `serverError`; (O4) общий `applyServerFieldErrors` вынесен в `shared/forms` и используется в operation/income/mark-paid диалогах, построение asset options — в `features/income/income-options.ts`; (N1) постоянный `role="tabpanel"` существует во всех состояниях, `aria-controls` не висит; (N2) guard повторного delete и блокировка кнопок на время удаления; (N4) добавлены тесты на портфельные totals под фильтрами, reload после edit, 400 при edit PAID и generic 409 в mark-paid. Проверки: **207 Karma-тестов** в Chrome headless (Edge через `CHROME_BIN`), `npm run build`; live read-only проверка `/income`: PAID `200.00`/`525.00`, портфельные totals, вкладки, фильтры, empty/error, диалоги, confirm удаления и `aria-labelledby` таблицы, консоль без ошибок. Данные: live-БД после MOEX-синхронизации содержит 13 EXPECTED-купонов и total `6885.00` вместо seed `3`/`1575.00` — это дрейф данных, не дефект UI; в тестах используются seed-значения. Осознанно отложено до Stage 5: полный a11y/keyboard/responsive-аудит и живые мутации create/edit/delete/mark-paid (покрыты unit-тестами).

---

### [x] Этап 4. Settings/system

**Цель:** экран настроек и системных операций: health, refresh, настройки, backup, экспорт.

**Deliverables**

- [x] `SettingsPage`: health card (status, version, database, moex, last refresh).
- [x] Кнопка «Обновить котировки» → `POST /api/quotes/refresh`; loading, disable, результат `updated/failed/errors`.
- [x] После refresh — reload health, dashboard, positions.
- [x] Обработка `409 REFRESH_IN_PROGRESS` и частичных ошибок `errors[]`.
- [x] Переключатель `quote_refresh_enabled`; `PATCH /api/settings`; при `400` — revert + объяснение master-switch.
- [x] Select `dashboard_period` (`1M/3M/1Y/ALL`); `PATCH /api/settings`; helper text, что это default для дашборда.
- [x] Кнопка «Создать backup» → `POST /api/backup`; показать `path`, `size_bytes`, `created_at`; пояснить, что файл не скачивается по HTTP.
- [x] Кнопки «Экспорт JSON» и «Экспорт CSV» → `GET /api/export?format=...`; blob + filename из `Content-Disposition`.
- [x] Fallback имени файла, если заголовок недоступен.
- [x] Empty/error/loading для системных карточек.
- [x] Никаких секретов/ключей на экране.

**Files/areas**

```text
frontend/src/app/features/settings/**
frontend/src/app/core/services/health.service.ts
frontend/src/app/core/services/quotes.service.ts
frontend/src/app/core/services/settings.service.ts
frontend/src/app/core/services/system.service.ts
```

**API endpoints**

- `GET /api/health`
- `POST /api/quotes/refresh`
- `GET/PATCH /api/settings`
- `POST /api/backup`
- `GET /api/export?format=json|csv`

**Acceptance criteria**

- [x] Health показывает `status=ok`, `version=0.1.0`, `database=ok`; `moex` — `unknown`/`ok`/`error` в зависимости от последнего refresh (в offline seed обычно `unknown` или `error`).
- [x] Refresh с сетью обновляет статус; без сети показывает ошибку/частичный результат, не падает.
- [x] Повторный refresh во время выполнения показывает 409-сообщение.
- [x] Переключение `dashboard_period` сохраняется и влияет на дашборд без query.
- [x] При env-master-switch `false` включение auto-refresh показывает 400 и возвращает switch.
- [x] Backup показывает путь/размер/время.
- [x] JSON и CSV скачиваются с правильными именами; CSV — ZIP.
- [x] Нет попытки скачать backup по HTTP.

**Tests**

- [x] Unit: `SettingsService.patch` отправляет только изменённые поля.
- [x] Unit: `SystemService.export` читает `Content-Disposition`.
- [x] Component: master-switch 400 → revert + toast.
- [x] Component: refresh 409 и частичные errors.
- [x] Component: backup result отображается.
- [x] Component: export создаёт blob и ссылку (mock `URL.createObjectURL`).

**Review checkpoint**

- [x] Ревью master-switch семантики.
- [x] Ревью скачивания: blob, filename, revoke, ошибки.
- [x] Ревью длительных операций: loading, disable, отсутствие параллельных refresh.
- [x] Ревью безопасности: нет ключей/путей, кроме backup path.

**Review findings / status:** **PASS после исправлений** — 2026-11-02, ревью по skill `code-review-and-quality`. Исправлено в ходе ревью: (R1) в `400` master-switch убран дубль сообщения backend — остался один текст с пояснением; (O1/O3) добавлен `backupError` + inline-сообщение в карточке backup, очистка прошлого результата при старте и ошибке, retry доступен; (O2) добавлены DOM-тесты клика по toggle и смены select; (O5) `refreshResult` очищается при старте refresh и при `409 REFRESH_IN_PROGRESS`; убран `for` у label периода (связь через `aria-labelledby`); warning-цвета переведены на токены (`color-mix` с `--app-warning`). Проверки: **231 Karma-тест** в Chrome headless (Edge через `CHROME_BIN`), `npm run build`; live read-only `/settings`: health `ok/0.1.0/database ok/moex ok`, settings `quote_refresh_enabled=true/1Y`, backup `200` с path/size/time, export JSON/ZIP с правильными `Content-Disposition`, backup по HTTP не отдаётся, 360/1280 без горизонтального скролла. Ограничения: live refresh/409/400 master-switch не запускались (покрыты unit-тестами); `aria-describedby` для helper text и nested live-region — Stage 5.

---

### [x] Этап 5. UX polish, responsive, accessibility, ru-RU, E2E

**Цель:** приложение удобно на телефоне и десктопе, доступно с клавиатуры, полностью на русском, со всеми состояниями.

**Deliverables**

- [x] Адаптивность: 360px, 768px, 1280px+; sidebar → мобильное меню/навигация; таблицы скроллятся/переносятся.
- [x] Карточки дашборда в сетке; график не ломает layout; длинные тикеры не переполняют.
- [x] Все формы: labels, `aria-describedby`, inline errors, focus на первом невалидном поле.
- [x] Диалоги: focus trap, Esc, возврат фокуса, `aria-modal`.
- [x] Таблицы: caption/aria-label, сортировка доступна с клавиатуры.
- [x] Контраст текста/бейджей; не полагаться только на цвет для stale/overdue.
- [x] Русская локаль PrimeNG (datepicker, table, confirm) и `LOCALE_ID='ru-RU'`.
- [x] Единые форматы денег/процентов/дат; склонения «купон/купона/купонов» (если нужно).
- [x] Empty/error/loading на всех экранах; retry.
- [x] Тосты и подтверждения не перекрывают контент на мобильном.
- [x] Ручной E2E-сценарий:
  - [x] seed;
  - [x] дашборд — сверить суммы;
  - [x] портфель — фильтр, карточка SBER/ОФЗ;
  - [x] операция BUY/SELL, oversell 409;
  - [x] доходы — mark-paid, ручной дивиденд;
  - [x] настройки — refresh (если сеть), backup, экспорт;
  - [x] перезагрузка страницы — данные сохранились.
- [x] Проверка консоли: нет ошибок, нет NG0100/ExpressionChanged.
- [x] Проверка клавиатуры: Tab/Shift+Tab, Enter, Esc.

**Files/areas**

```text
frontend/src/styles.scss
frontend/src/app/layout/**
frontend/src/app/shared/ui/**
frontend/src/app/features/**
```

**API endpoints:** без новых; используются все предыдущие.

**Acceptance criteria**

- [x] Нет горизонтального скролла на 360px, кроме таблиц с явным scroll.
- [x] Все интерактивные элементы доступны с клавиатуры.
- [x] Все пользовательские тексты на русском.
- [x] Все состояния (loading/empty/error/partial/stale/overdue) видны и понятны.
- [x] Ручной E2E-сценарий проходит на seed.
- [x] `npm run build` и `npm test -- --watch=false --browsers=ChromeHeadless` зелёные.

**Tests**

- [x] Component: состояния loading/empty/error для ключевых экранов.
- [x] Component: клавиатурный сценарий диалога (Esc/focus).
- [x] Unit: локальные форматтеры/склонения.
- [x] Ручной E2E по чек-листу выше.
- [ ] Опционально: Playwright smoke — позже, не блокер MVP.

**Review checkpoint**

- [x] Ревью a11y: labels, focus, contrast, keyboard.
- [x] Ревью responsive: 360/768/1280.
- [x] Ревью локали: все строки, форматы, PrimeNG locale.
- [x] Ревью состояний: нет «пустого экрана» без explanation.

**Review findings / status:** **PASS после исправлений** — 2026-11-02, ревью по skill `code-review-and-quality`. Исправлено: skip-link с `preventDefault()` и фокусом на `main`; возврат фокуса после мобильной навигации и удаления операции/актива; усилены focus-тесты (мутация `restoreFocus → no-op` снова red); `aria-controls` мобильного меню только при открытом состоянии; `FIELD_IDS` только для фокусируемых полей; все таблицы получили доступные имена; график — `aria-label`; `aria-invalid`/`aria-describedby`; фокус первого невалидного поля; focus trap/Esc/return focus; skip-link; toast offset; русские статусы («Сервер», «руб.»); empty state карточки актива. E2E на изолированной БД: seed/dashboard/portfolio/карточки/операции BUY+delete/oversell 409/доходы mark-paid/настройки refresh+period+backup+export/reload persistence — **PASS**; найден и исправлен баг: `p-select` в форме ручного дохода сбрасывал форму из-за effect `resetForm()` на каждом re-run; добавлены guard/`untracked` и regression-тесты, live create/delete дохода проверены. Проверки: **256 Karma-тестов**, `npm run build`; live 360/768/1280 без page horizontal scroll, console 0 errors/NG0100; Tab/Shift+Tab/Esc в диалоге и mobile menu, skip-link, focus trap. Отложено/не проверено: реальные скринридеры, W3C validator, Firefox/Safari, инструментальный contrast; pre-existing `aria-controls` неактивной вкладки `/income` — Optional; Playwright не добавлялся (не блокер MVP).

---

### [x] Этап 6. Production integration, final tests, docs

**Цель:** одной командой запускается production-приложение: FastAPI отдаёт API и собранный Angular, deep links работают.

**Deliverables**

- [x] `ng build` production → repo-root `dist/browser/index.html` (`D:\Work\ai test\dist\browser`); в `angular.json` задать `"outputPath": { "base": "../dist" }` (по умолчанию Angular 20 кладёт сборку в `frontend/dist/<project>/browser`).
- [x] Проверить размеры бандлов; при необходимости поднять budget или разделить чанки.
- [x] FastAPI static serving + SPA fallback (см. §7.2), без изменений API-контракта.
- [x] Проверить порядок routes: API/docs/openapi не перехватываются SPA.
- [x] `start.ps1` в корне: миграции, сборка при необходимости, запуск.
- [x] `.gitignore`: `frontend/node_modules`, `dist`, `.angular`, локальные env-файлы.
- [x] `frontend/README.md`: запуск, тесты, генерация типов, production.
- [x] Обновить `docs/FRONTEND_PLAN.md`: отметить этапы, добавить review findings.
- [x] Обновить `docs/FRONTEND_HANDOFF.md`, если фактический контракт/команды уточнились.
- [x] Финальный прогон:
  - [x] `npm ci`;
  - [x] `npm run build`;
  - [x] `npm test -- --watch=false --browsers=ChromeHeadless`;
  - [x] backend `pytest` (не менять тесты);
  - [x] contract smoke: health, positions, dashboard, income, settings, backup, export.
- [x] Финальное ревью по skill `code-review-and-quality`.

**Files/areas**

```text
start.ps1
backend/app/main.py            # только static/SPA
frontend/angular.json
frontend/README.md
docs/FRONTEND_PLAN.md
docs/FRONTEND_HANDOFF.md
.gitignore
```

**API endpoints:** все; production smoke.

**Acceptance criteria**

- [x] `.\start.ps1` поднимает приложение на `http://127.0.0.1:8000`.
- [x] `/` и `/dashboard` отдают SPA.
- [x] `/assets/1` (deep link) отдаёт SPA, не 404.
- [x] `/api/health` отдаёт JSON.
- [x] `/docs` и `/openapi.json` работают.
- [x] Скачивание JSON/CSV работает в production (same origin).
- [x] `npm ci && npm run build && npm test -- --watch=false --browsers=ChromeHeadless` проходят с чистой установки (Angular 20.3.34, CLI/build 20.3.42, Karma + Jasmine через `@angular/build:karma`).
- [x] Нет CORS-ошибок в production.
- [x] README описывает запуск, сборку, тесты, seed, troubleshooting.

**Tests**

- [x] `npm ci` с нуля.
- [x] `npm run build`.
- [x] `npm test -- --watch=false --browsers=ChromeHeadless`.
- [x] Backend pytest (регресс).
- [x] Contract smoke через `curl`/`Invoke-RestMethod`.
- [x] Ручной smoke production: dashboard, portfolio, asset detail, income, settings, downloads, deep link, reload.

**Review checkpoint**

- [x] Ревью production routing: API/docs не сломаны.
- [x] Ревью static cache: hashed assets vs index.html.
- [x] Ревью `start.ps1`: uv fallback, ошибки, повторный запуск.
- [x] Ревью DoD и документации.
- [x] Финальный verdict.

**Review findings / status:** **PASS после исправлений** — 2026-11-02, ревью по skill `code-review-and-quality`. Исправлено: **R1** — `GET /%00` больше не даёт 500, а возвращает 404 JSON `NOT_FOUND`; **R2** — `immutable` выдаётся только для content-hashed assets (Angular `-XXXXXXXX.ext`), `favicon.ico`/public-файлы — `max-age=3600`, `index.html` — `no-cache`; **R3** — README приведён к фактам: `npm audit --omit=dev` — 0, полный audit — 24 moderate в dev-инструментах (high/critical 0), PrimeNG 20.x/21.x — MIT, 22+ — коммерческая; **O1** — поддержан `HEAD` для SPA/static; **O2** — `start.ps1` открывает браузер после health-poll и корректно читает `ExitCode` на PowerShell 5.1. Проверки: **497 backend pytest**, **256 Karma**, чистый `npm ci`, build в repo-root `dist/browser`; static/contract smoke: `/`, `/dashboard`, `/assets/1` — SPA, `/api/health`, `/docs`, `/openapi.json`, hashed cache `immutable`, favicon `3600`, index `no-cache`, deep-link reload; downloads JSON/CSV ZIP с `Content-Disposition`; production smoke через `start.ps1` на 8000 с temp DB; headless UI всех 5 экранов, console/CORS/NG0100 — 0; live 8000/4200 восстановлены. Live-БД: логическое содержимое не изменилось (SQL dump hash совпал), физический файл перезаписан WAL checkpoint/startup refresh — ожидаемо. Остаточные: 24 moderate audit в dev-зависимостях (high/critical 0), нет корневого README, Pester для `start.ps1` не добавлен, PS7 не проверялся, startup refresh пишет котировки при рестарте.

## 9. Тестовая стратегия

### 9.1. Unit

- [x] Сервисы: корректные URL/params, mapping response, ошибки.
- [x] `ApiError`/interceptor: envelope, network, unknown, 422 details.
- [x] Папы/форматтеры: деньги, цены, проценты, даты, локаль.
- [x] Утилиты: парсинг `Content-Disposition`, fallback filename.
- [x] Валидаторы форм: quantity/price/date.

### 9.2. Component

- [x] Dashboard: карточки, period switch, partial/stale, empty/error.
- [x] Portfolio: фильтр, поиск/добавление, 409 duplicate.
- [x] Asset detail: загрузка, операция, oversell, delete.
- [x] Income: вкладки, фильтры, mark-paid, 409, overdue.
- [x] Settings: master-switch 400, refresh 409, backup, export.
- [x] Shell: навигация, мобильное меню, toast/confirm.

### 9.3. Contract / integration

- [x] `openapi-typescript` генерирует типы без ошибок.
- [x] Contract smoke против seeded backend:
  - [x] `GET /api/health` 200;
  - [x] `GET /api/positions` содержит SBER/ОФЗ;
  - [x] `GET /api/dashboard?period=1Y` totals;
  - [x] `GET /api/income?status=PAID|EXPECTED`;
  - [x] `GET /api/settings`;
  - [x] `POST /api/backup`;
  - [x] `GET /api/export?format=json|csv`.
- [x] Проверить строковые деньги в ответах (не number).

### 9.4. Build / CI

- [x] `npm ci`.
- [x] `npm run build`.
- [x] `npm test -- --watch=false --browsers=ChromeHeadless` (Karma + Jasmine через `@angular/build:karma`, Chrome/Edge headless).
- [x] Backend `pytest` как регресс.
- [x] CI не требует MOEX; seed и mock.

### 9.5. E2E

- [x] Ручной сценарий из Stage 5 обязателен.
- [ ] Playwright — опционально после MVP; не блокирует Definition of Done.

## 10. Definition of Done

- [x] Все этапы 0–6 отмечены `[x]`.
- [x] Все stage-level review checkpoints пройдены, findings закрыты или осознанно отложены.
- [x] `npm ci` с чистой установки.
- [x] `npm run build` без ошибок.
- [x] `npm test -- --watch=false --browsers=ChromeHeadless` зелёный (Karma + Jasmine через `@angular/build:karma`; `CHROME_BIN` указывает на Edge/Chrome).
- [x] Backend contract smoke на seeded БД.
- [x] Экраны работают на 360px, 768px, 1280px+.
- [x] Empty/error/loading/partial/stale/overdue состояния реализованы.
- [x] Русский интерфейс и `ru-RU` форматы.
- [x] Нет `parseFloat`/клиентских денежных расчётов.
- [x] `is_stale`, `price_source`, `is_partial` отображаются по правилам handoff.
- [x] Ошибки `409/400/422/502` обработаны.
- [x] Скачивание JSON/CSV работает, filename из `Content-Disposition`.
- [x] Production: `start.ps1`, FastAPI static + SPA fallback, deep links.
- [x] README frontend и handoff актуальны.
- [x] Финальное ревью PASS.

## 11. Риски и решения

| Риск | Влияние | Решение |
|---|---|---|
| PrimeNG 20.4.0 — MIT-линия (19–21) | Обновление на 22+ требует коммерческой лицензии; `@primeuix/themes` 3.x — тоже коммерческая | Пин `20.4.0` и `@primeuix/themes` `2.0.0` (MIT); апгрейд на 22+/themes 3.x — отдельное решение с юридической проверкой, вне MVP |
| Устаревшая линия Angular (security advisories) | Известные уязвимости в старом стеке | Scaffold пересобран на Angular 20.3.34 / CLI/build 20.3.42 — текущей поддерживаемой линии; версии запинены, `npm audit` — 0 vulnerabilities |
| Aura 16px base | Верстка, рассчитанная на 14px, поедет | Проверить на Stage 0; при необходимости свои токены |
| Версия Node локально vs CI | Расхождение окружений | Angular 20 официально поддерживает Node 20.19+/22.12+/24.x; локально проверено (Node 24.22 + Angular 20.3.34), версию фиксировать в `.nvmrc`/README |
| Деньги строками | Случайный `parseFloat` и ошибки округления | Запрет арифметики; форматтеры; code review; тесты |
| Клиентские расчёты | Расхождение с backend | Все суммы/доли/купоны — только из API |
| CORS/proxy | 403/network в dev | Proxy `/api`; CORS уже настроен; prod same origin |
| Объём графика | 365+ точек/год, ALL — больше | Chart.js decimation/`spanGaps`, не агрегировать деньги; проверить 1Y/ALL |
| MOEX недоступен | Поиск/добавление/refresh падают | Seed для demo; 502 handling; retry вручную |
| Долгий refresh | UI «зависает» | Loading, disable, 409, не запускать параллельно |
| Нет pagination | Большие списки | Для MVP объёмы малы; quote history ограничить периодом |
| Master-switch не виден в GET | Пользователь не понимает 400 | Объяснение в UI; revert switch; help text |
| Backend static serving | Можно сломать `/api`/`/docs` | Монтировать после API; smoke на все пути |
| Часовые пояса | Даты сдвигаются | Даты `YYYY-MM-DD` не парсить в Date; timestamps форматировать с TZ |

### 11.1. Принятые решения

- [x] Angular 20.3.34 (CLI/build 20.3.42) standalone + signals; TypeScript 5.9.3, RxJS 7.8.2, Zone.js 0.15.1; без NgRx.
- [x] PrimeNG 20.4.0 (MIT) + `@primeuix/themes` 2.0.0 (MIT), Aura light; license key не требуется (22+/themes 3.x — коммерческие, вне MVP).
- [x] Chart.js 4.4.9 через PrimeNG `p-chart`, изолированно.
- [x] Деньги/цены — строки; форматирование `Intl.NumberFormat('ru-RU')`.
- [x] Периоды — server-side query; клиент не фильтрует series.
- [x] Ошибки — единый `ApiError`; тосты для действий, inline для загрузки.
- [x] Production — FastAPI same origin, SPA fallback, `start.ps1`.

## 12. Журнал изменений и ревью

### 12.1. Changelog

| Дата | Этап | Изменение | Автор |
|---|---|---|---|
| 2026-10-30 | — | Создан план (первоначальная версия стека) | — |
| 2026-10-30 | — | API сверен с OpenAPI и temp seeded-ответами | — |
| 2026-10-30 | — | Стек скорректирован и верифицирован: Angular **20.3.34** (CLI/build **20.3.42**), PrimeNG **20.4.0** (MIT) + `@primeuix/themes` **2.0.0** (MIT, Aura), PrimeIcons 7.0.0, Chart.js 4.4.9, TypeScript 5.9.3, RxJS 7.8.2, Zone.js 0.15.1, builder `@angular/build:application`, Karma + Jasmine (`@angular/build:karma`), Node 24.22; `npm audit` — 0 vulnerabilities. Заменяет все прежние записи о стеке | — |
| 2026-10-30 | 0 | Этап 0 завершён и прошёл независимое ревью (**PASS**): Angular 20.3.34 + PrimeNG 20.4.0 (MIT) shell, тема, routing, proxy, API/error/formatting foundation; 70 Karma-тестов, `npm run build`, `npm audit --omit=dev` — 0 vulnerabilities | — |
| 2026-11-01 | 1 | Этап 1 завершён и прошёл ревью (**PASS после исправлений**): сервисы Dashboard/Positions/Portfolio/Settings, дашборд с 5 карточками, графиком, позициями и купонами; runtime guard периода, исправлены высота/подписи графика; 95 Karma-тестов, `npm run build`, живая проверка seeded API и 360/1280 px | — |
| 2026-11-01 | 2 | Этап 2 завершён и прошёл ревью (**PASS после исправлений**): портфель с фильтром и поиском MOEX, карточка актива, операции BUY/SELL, доходы и история цен; shared-таблица позиций, guards от stale-ответов, 161 Karma-тест, build, live 1280/360, oversell 409, поиск SBER и edit-prefill | — |
| 2026-11-01 | 3 | Этап 3 завершён и прошёл ревью (PASS после исправлений): доходы PAID/EXPECTED, серверные фильтры, портфельные totals, ручной доход, edit PAID/EXPECTED, mark-paid + 409, delete confirm; 207 Karma-тестов, build, live /income | — |
| 2026-11-01 | backend | Исправлен MOEX ISS: `/securities/{secid}.json` теперь `description`+`boards`; LOTSIZE из board-endpoint, INITIALFACEVALUE/FACEVALUE и amortdate; live add/delete GAZP проверены, 478 backend tests | — |
| 2026-11-02 | 4 | Этап 4 завершён и прошёл ревью (PASS после исправлений): health/refresh, настройки с revert 400, backup, экспорт JSON/CSV; 231 Karma-тест, build, live read-only /settings, backup/export | — |
| 2026-11-02 | 5 | Этап 5 завершён и прошёл ревью (PASS после исправлений): responsive 360/768/1280, skip-link, focus trap/return, доступные имена таблиц/графика, ru-RU, E2E на изолированной БД; исправлен reset p-select в форме дохода; 256 Karma-тестов, build | — |
| 2026-11-02 | 6 | Этап 6 завершён и прошёл ревью (PASS после исправлений): production build, FastAPI static/SPA fallback, cache policy, start.ps1, README/gitignore; 497 backend + 256 frontend тестов, contract/production smoke, deep links/downloads | — |
| 2026-11-06 | backend | Поддержан TQOB: board migration TQCB→TQOB при refresh, quote refresh использует актуальный board; SU26238RMFS4 цена 51.6% MOEX вместо stale 97.6%; 509 backend tests | — |

### 12.2. Результаты ревью

Заполняется после каждого stage review.

| Этап | Дата | Вердикт | Находки | Статус |
|---|---|---|---|---|
| 0 | 2026-10-30 | PASS | 0 Critical / 0 Required; R1–R5 исправлены; визуальные pixel-check и a11y-аудит отложены до Stage 5 | [x] |
| 1 | 2026-11-01 | PASS после исправлений | 0 Critical; R1–R5 исправлены (guard периода, мёртвый код, англоязычный бейдж, интерполяция/высота/подписи графика); добавлены тесты late response и unknown period | [x] |
| 2 | 2026-11-01 | PASS после исправлений | 0 Critical; R1–R9 исправлены (shared-таблица, отмена поиска, secid+board, stale guards, datepicker, trim цены, ariaLabel, ширина таблиц, empty state); backend MOEX ISS fix выполнен и live-проверен; `TQOB` поддержан, live-цена ОФЗ исправлена | [x] |
| 3 | 2026-11-01 | PASS после исправлений | 0 Critical/Required после фиксов; R1 + O1–O4 + N1/N2/N4 закрыты; live read-only /income; данные live-БД разошлись с seed из-за MOEX-синхронизации | [x] |
| 4 | 2026-11-02 | PASS после исправлений | 0 Critical/Required после фиксов; R1 + O1–O3/O5 + Nit закрыты; live read-only health/settings/backup/export; refresh/409/400 покрыты unit-тестами | [x] |
| 5 | 2026-11-02 | PASS после исправлений | 0 Critical/Required после фиксов; R1–R3 + O1/N1 закрыты, E2E-дефект p-select reset исправлен; 256 тестов, build, live 360/768/1280, Tab/Shift+Tab/Esc; screen reader/validator отложены | [x] |
| 6 | 2026-11-02 | PASS после исправлений | 0 Critical/Required после фиксов; R1–R3/O1/O2 + start.ps1 exit code закрыты; production smoke on 8000, contract/downloads/deep links, live DB logical content unchanged; 24 moderate dev audit остаётся | [x] |

### 12.3. Шаблон записи ревью

```text
Этап:
Дата:
Ревьюер:
Вердикт: PASS / PASS WITH FIXES / FAIL

Critical:
- ...

Required:
- ...

Optional:
- ...

Отложено осознанно:
- ...

Проверки:
- npm run build: ...
- npm test -- --watch=false --browsers=ChromeHeadless: ...
- ручной E2E: ...
```

---

**Итог:** этапы 0–6 завершены и прошли ревью; приложение запускается одной командой, работает на seeded-данных без сети, корректно обрабатывает ошибки API и отдаёт production-сборку через FastAPI.
