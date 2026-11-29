import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  computed,
  effect,
  inject,
  model,
  output,
  signal,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { DialogModule } from 'primeng/dialog';
import { InputTextModule } from 'primeng/inputtext';
import { MessageModule } from 'primeng/message';
import { ProgressSpinnerModule } from 'primeng/progressspinner';
import { SelectModule } from 'primeng/select';
import { TableModule } from 'primeng/table';
import { catchError, finalize, forkJoin, of } from 'rxjs';

import { mapHttpError } from '../../../core/api/api-error';
import type {
  AssetListItem,
  ExpectedDividendItemIn,
  ExpectedDividendsResponse,
  IncomeItem,
  PositionListResponse,
} from '../../../core/api/models';
import { trimDecimalZeros } from '../../../core/formatting/validators';
import { AssetsService } from '../../../core/services/assets.service';
import { IncomeService } from '../../../core/services/income.service';
import { NotificationService } from '../../../core/services/notification.service';
import { PositionsService } from '../../../core/services/positions.service';
import { rememberActiveElement, restoreFocus } from '../../../shared/a11y/focus';
import type { SelectOption } from '../../../shared/ui/select-option';

interface ExpectedDividendRow {
  asset: AssetListItem;
  quantity: number | null;
  enabled: boolean;
}

interface BuiltRows {
  rows: ExpectedDividendRow[];
  amounts: ReadonlyMap<number, string>;
}

const MIN_YEAR = 2000;
const AMOUNT_PATTERN = /^\d+(?:\.\d{1,6})?$/;

/** Bulk dialog for manual expected dividends of stocks for one year. */
@Component({
  selector: 'app-expected-dividends-dialog',
  standalone: true,
  imports: [
    FormsModule,
    ButtonModule,
    CheckboxModule,
    DialogModule,
    InputTextModule,
    MessageModule,
    ProgressSpinnerModule,
    SelectModule,
    TableModule,
  ],
  templateUrl: './expected-dividends-dialog.component.html',
  styleUrl: './expected-dividends-dialog.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ExpectedDividendsDialogComponent {
  private readonly incomes = inject(IncomeService);
  private readonly assets = inject(AssetsService);
  private readonly positions = inject(PositionsService);
  private readonly notifications = inject(NotificationService);
  private readonly destroyRef = inject(DestroyRef);

  readonly visible = model(false);
  readonly saved = output<ExpectedDividendsResponse>();

  readonly year = signal(new Date().getFullYear());
  readonly yearOptions = signal<SelectOption<number>[]>([]);
  readonly rows = signal<ExpectedDividendRow[]>([]);
  readonly amounts = signal<ReadonlyMap<number, string>>(new Map());
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly loadError = signal<string | null>(null);
  readonly serverError = signal<string | null>(null);
  readonly validationError = signal<string | null>(null);
  readonly invalidIds = signal<ReadonlySet<number>>(new Set());

  readonly selectedRows = computed(() => this.rows().filter((row) => row.enabled));

  private loadSequence = 0;
  private isOpen = false;
  private returnFocusTo: HTMLElement | null = null;

  constructor() {
    effect(() => {
      const visible = this.visible();
      if (visible === this.isOpen) {
        return;
      }
      this.isOpen = visible;

      untracked(() => {
        if (visible) {
          this.returnFocusTo = rememberActiveElement();
          this.refreshYearOptions();
          this.year.set(new Date().getFullYear());
          this.load();
        } else {
          restoreFocus(this.returnFocusTo);
          this.returnFocusTo = null;
        }
      });
    });
  }

  onYearChange(value: number | null): void {
    if (value === null || value === this.year()) {
      return;
    }

    this.year.set(value);
    this.serverError.set(null);
    this.validationError.set(null);
    this.load();
  }

  onIncludeChange(assetId: number, enabled: boolean): void {
    this.setRowEnabled(assetId, enabled);
    this.serverError.set(null);
    if (!enabled) {
      this.clearInvalid(assetId);
      if (this.invalidIds().size === 0) {
        this.validationError.set(null);
      }
    }
  }

  onAmountChange(assetId: number, amount: string): void {
    this.amounts.update((amounts) => {
      const next = new Map(amounts);
      next.set(assetId, amount);
      return next;
    });
    this.clearInvalid(assetId);
    this.validationError.set(null);
    this.serverError.set(null);
  }

  amountFor(assetId: number): string {
    return this.amounts().get(assetId) ?? '';
  }

  retry(): void {
    this.load();
  }

  save(): void {
    if (this.saving() || this.loading()) {
      return;
    }

    const items: ExpectedDividendItemIn[] = [];
    const invalid = new Set<number>();
    this.validationError.set(null);

    for (const row of this.selectedRows()) {
      const amount = normalizeAmount(this.amountFor(row.asset.id));
      if (!isPositiveAmount(amount)) {
        invalid.add(row.asset.id);
        continue;
      }

      items.push({ asset_id: row.asset.id, amount_per_unit: amount });
    }

    this.invalidIds.set(invalid);

    if (invalid.size > 0) {
      this.validationError.set('Укажите сумму больше нуля, до 6 знаков после запятой.');
      this.focusInvalid(invalid);
      return;
    }

    if (items.length === 0) {
      this.notifications.info('Выберите хотя бы одну акцию и укажите сумму на акцию.');
      return;
    }

    this.saving.set(true);
    this.serverError.set(null);

    this.incomes
      .upsertExpectedDividends(this.year(), items)
      .pipe(
        finalize(() => this.saving.set(false)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (result) => {
          const savedCount = result.created + result.updated;

          if (savedCount > 0) {
            this.notifications.success(
              `Создано: ${result.created}, обновлено: ${result.updated}, пропущено: ${result.skipped}.`,
              'Ожидаемые дивиденды сохранены',
            );
          }

          if (result.skipped > 0 || result.warnings.length > 0) {
            const details =
              result.warnings.length > 0
                ? result.warnings.join(' ')
                : `Пропущено записей: ${result.skipped}.`;
            this.notifications.warn(details, 'Не все прогнозы сохранены');
          }

          this.saved.emit(result);
          this.visible.set(false);
        },
        error: (error: unknown) => {
          const apiError = mapHttpError(error);
          this.serverError.set(apiError.message);
          this.notifications.error(apiError, 'Не удалось сохранить ожидаемые дивиденды');
        },
      });
  }

  private load(): void {
    const sequence = ++this.loadSequence;
    const year = this.year();

    this.loading.set(true);
    this.loadError.set(null);
    this.serverError.set(null);
    this.validationError.set(null);
    this.invalidIds.set(new Set());

    forkJoin({
      assets: this.assets.list(),
      positions: this.positions
        .getPositions()
        .pipe(catchError(() => of(null as PositionListResponse | null))),
      incomes: this.incomes.list({
        status: 'EXPECTED',
        kind: 'DIVIDEND',
        from: `${year}-01-01`,
        to: `${year}-12-31`,
      }),
    })
      .pipe(
        finalize(() => {
          if (sequence === this.loadSequence) {
            this.loading.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: ({ assets, positions, incomes }) => {
          if (sequence !== this.loadSequence) {
            return;
          }

          const built = buildRows(assets.items, positions, incomes.items);
          this.rows.set(built.rows);
          this.amounts.set(built.amounts);
        },
        error: (error: unknown) => {
          if (sequence !== this.loadSequence) {
            return;
          }

          this.loadError.set(mapHttpError(error).message);
        },
      });
  }

  private refreshYearOptions(): void {
    const maxYear = new Date().getFullYear() + 2;
    this.yearOptions.set(
      Array.from({ length: maxYear - MIN_YEAR + 1 }, (_, index) => {
        const value = maxYear - index;
        return { value, label: String(value) };
      }),
    );
  }

  private focusInvalid(invalid: ReadonlySet<number>): void {
    const [first] = invalid;
    if (first === undefined) {
      return;
    }

    setTimeout(() => {
      document.getElementById(`expected-div-amount-${first}`)?.focus();
    }, 0);
  }

  private setRowEnabled(assetId: number, enabled: boolean): void {
    this.rows.update((rows) => {
      const row = rows.find((item) => item.asset.id === assetId);
      if (!row || row.enabled === enabled) {
        return rows;
      }

      row.enabled = enabled;
      return [...rows];
    });
  }

  private clearInvalid(assetId: number): void {
    if (!this.invalidIds().has(assetId)) {
      return;
    }

    const next = new Set(this.invalidIds());
    next.delete(assetId);
    this.invalidIds.set(next);
  }
}

function buildRows(
  assets: readonly AssetListItem[],
  positions: PositionListResponse | null,
  incomes: readonly IncomeItem[],
): BuiltRows {
  const quantities = new Map<number, number>(
    (positions?.items ?? []).map((position) => [position.asset.id, position.quantity]),
  );
  const existing = new Map<number, IncomeItem>();
  for (const income of incomes) {
    if (
      income.kind === 'DIVIDEND' &&
      income.status === 'EXPECTED' &&
      income.asset_id !== null &&
      !existing.has(income.asset_id)
    ) {
      existing.set(income.asset_id, income);
    }
  }

  const amounts = new Map<number, string>();
  const rows = assets
    .filter((asset) => asset.type === 'STOCK' && asset.is_active !== false)
    .sort((left, right) => left.secid.localeCompare(right.secid))
    .map((asset) => {
      const income = existing.get(asset.id);
      if (income) {
        amounts.set(asset.id, trimDecimalZeros(income.amount_per_unit ?? ''));
      }

      return {
        asset,
        quantity: quantities.get(asset.id) ?? null,
        enabled: income !== undefined,
      };
    });

  return { rows, amounts };
}

function normalizeAmount(value: string): string {
  return value.trim().replace(',', '.');
}

function isPositiveAmount(value: string): boolean {
  return AMOUNT_PATTERN.test(value) && /[1-9]/.test(value);
}
