import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import type { ChartData, ChartOptions, TooltipItem } from 'chart.js';
import { ButtonModule } from 'primeng/button';
import { ChartModule } from 'primeng/chart';
import { MessageModule } from 'primeng/message';
import { ProgressSpinnerModule } from 'primeng/progressspinner';
import { SelectButtonModule } from 'primeng/selectbutton';
import { finalize } from 'rxjs';

import { mapHttpError } from '../../../core/api/api-error';
import type { ApiError } from '../../../core/api/api-error';
import type {
  IncomeByYearMode,
  IncomeByYearResponse,
} from '../../../core/api/models';
import {
  formatChartMoney,
  formatCompactMoney,
} from '../../../core/formatting/chart-format';
import { NotificationService } from '../../../core/services/notification.service';
import { DashboardService } from '../../../core/services/dashboard.service';
import { EmptyStateComponent } from '../empty-state/empty-state.component';
import { ErrorStateComponent } from '../error-state/error-state.component';
import type { SelectOption } from '../select-option';

const DIVIDEND_COLOR = '#0f766e';
const COUPON_COLOR = '#f59e0b';
const GRID_COLOR = '#e2e8f0';

const MODE_LABELS: Record<IncomeByYearMode, string> = {
  all: 'Все',
  paid: 'Выплаченные',
  expected: 'Ожидаемые',
};

const MODE_DESCRIPTIONS: Record<IncomeByYearMode, string> = {
  all: 'выплаченные и ожидаемые',
  paid: 'только выплаченные',
  expected: 'только ожидаемые',
};

/** Map API points to a stacked dividend/coupon bar chart. Display only. */
export function buildIncomeByYearChartData(
  data: IncomeByYearResponse | null,
): ChartData<'bar'> {
  const years = data?.years ?? [];

  return {
    labels: years.map((point) => String(point.year)),
    datasets: [
      {
        label: 'Дивиденды',
        data: years.map((point) => Number(point.dividends)),
        backgroundColor: DIVIDEND_COLOR,
        borderColor: DIVIDEND_COLOR,
        stack: 'income',
      },
      {
        label: 'Купоны',
        data: years.map((point) => Number(point.coupons)),
        backgroundColor: COUPON_COLOR,
        borderColor: COUPON_COLOR,
        stack: 'income',
      },
    ],
  };
}

/** Stacked-bar options with currency-aware tooltips and compact labels. */
export function buildIncomeByYearChartOptions(currency = 'RUB'): ChartOptions<'bar'> {
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: {
        position: 'bottom',
        labels: {
          usePointStyle: true,
          boxWidth: 8,
          padding: 16,
        },
      },
      tooltip: {
        mode: 'index',
        intersect: false,
        callbacks: {
          label: (context: TooltipItem<'bar'>) =>
            `${context.dataset.label ?? ''}: ${formatChartMoney(context.parsed.y, currency)}`,
          footer: (items) => {
            const total = items.reduce((sum, item) => sum + Number(item.parsed.y), 0);
            return `Итого: ${formatChartMoney(total, currency)}`;
          },
        },
      },
    },
    scales: {
      x: {
        stacked: true,
        grid: { display: false },
        ticks: {
          autoSkip: true,
          autoSkipPadding: 16,
          maxRotation: 0,
        },
      },
      y: {
        stacked: true,
        beginAtZero: true,
        grid: { color: GRID_COLOR },
        ticks: {
          callback: (value) => formatCompactMoney(Number(value), currency),
        },
      },
    },
  };
}

/** Screen-reader summary of the stacked income chart. */
export function buildIncomeByYearAriaLabel(
  data: IncomeByYearResponse | null,
  mode: IncomeByYearMode,
): string {
  if (!data || data.years.length === 0) {
    return `Дивиденды и купоны по годам (${MODE_DESCRIPTIONS[mode]}): нет данных`;
  }

  const first = data.years[0];
  const last = data.years[data.years.length - 1];
  const currency = data.currency;
  return (
    `Дивиденды и купоны по годам (${MODE_DESCRIPTIONS[mode]}) с ${first.year} по ${last.year}. ` +
    `Последний год ${last.year}: дивиденды ${formatChartMoney(Number(last.dividends), currency)}, ` +
    `купоны ${formatChartMoney(Number(last.coupons), currency)}, итого ${formatChartMoney(Number(last.total), currency)}.`
  );
}

/** Stacked bar chart of dividends and coupons grouped by pay year. */
@Component({
  selector: 'app-income-by-year-chart',
  standalone: true,
  imports: [
    FormsModule,
    ButtonModule,
    ChartModule,
    MessageModule,
    ProgressSpinnerModule,
    SelectButtonModule,
    EmptyStateComponent,
    ErrorStateComponent,
  ],
  templateUrl: './income-by-year-chart.component.html',
  styleUrl: './income-by-year-chart.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class IncomeByYearChartComponent implements OnInit {
  private static nextId = 0;

  private readonly dashboard = inject(DashboardService);
  private readonly notifications = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  readonly modeOptions: SelectOption<IncomeByYearMode>[] = (
    ['all', 'paid', 'expected'] as const
  ).map((value) => ({ value, label: MODE_LABELS[value] }));

  readonly requestedMode = signal<IncomeByYearMode>('all');
  readonly data = signal<IncomeByYearResponse | null>(null);
  readonly loading = signal(false);
  readonly error = signal<ApiError | null>(null);

  readonly displayedMode = computed(() => this.data()?.mode ?? this.requestedMode());
  readonly chartData = computed(() => buildIncomeByYearChartData(this.data()));
  readonly chartOptions = computed(() =>
    buildIncomeByYearChartOptions(this.data()?.currency ?? 'RUB'),
  );
  readonly chartAriaLabel = computed(() =>
    buildIncomeByYearAriaLabel(this.data(), this.displayedMode()),
  );
  readonly errorMessage = computed(() => this.error()?.message ?? '');
  readonly isEmpty = computed(() => (this.data()?.years.length ?? 0) === 0);
  readonly tableId = `income-by-year-table-${++IncomeByYearChartComponent.nextId}`;
  readonly modeLabel = computed(() => MODE_LABELS[this.displayedMode()]);

  private requestSequence = 0;

  ngOnInit(): void {
    this.load('all');
  }

  onModeChange(value: IncomeByYearMode | string | number | undefined): void {
    if (!isIncomeByYearMode(value) || value === this.requestedMode()) {
      return;
    }

    this.requestedMode.set(value);
    this.load(value);
  }

  retry(): void {
    this.load(this.requestedMode());
  }

  private load(mode: IncomeByYearMode): void {
    const sequence = ++this.requestSequence;
    this.loading.set(true);
    this.error.set(null);

    this.dashboard
      .getIncomeByYear(mode)
      .pipe(
        finalize(() => {
          if (sequence === this.requestSequence) {
            this.loading.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (response) => {
          if (sequence !== this.requestSequence) {
            return;
          }

          this.data.set(response);
        },
        error: (error: unknown) => {
          if (sequence !== this.requestSequence) {
            return;
          }

          const apiError = mapHttpError(error);
          if (this.data()) {
            this.error.set(apiError);
            this.notifications.error(apiError, 'Не удалось обновить доходы по годам');
            return;
          }

          this.error.set(apiError);
        },
      });
  }
}

function isIncomeByYearMode(value: unknown): value is IncomeByYearMode {
  return value === 'all' || value === 'paid' || value === 'expected';
}
