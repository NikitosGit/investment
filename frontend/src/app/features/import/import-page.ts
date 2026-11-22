import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  OnInit,
  ViewChild,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';
import { ButtonModule } from 'primeng/button';
import { CheckboxModule } from 'primeng/checkbox';
import { ProgressSpinnerModule } from 'primeng/progressspinner';
import { SelectModule } from 'primeng/select';
import { TableModule } from 'primeng/table';
import { TabsModule } from 'primeng/tabs';
import { TagModule } from 'primeng/tag';
import { finalize } from 'rxjs';

import { mapHttpError } from '../../core/api/api-error';
import type { ApiError } from '../../core/api/api-error';
import type {
  AssetListItem,
  AssetType,
  BrokerAdjustment,
  BrokerAdjustmentDirection,
  BrokerAdjustmentStatus,
  BrokerAsset,
  BrokerAssetMap,
  BrokerAssetResolution,
  BrokerChainRow,
  BrokerChainStatus,
  BrokerDeal,
  BrokerDealStatus,
  BrokerImportIssue,
  BrokerImportPreview,
  BrokerImportResult,
  BrokerImportSeverity,
  QuoteRefreshResponse,
} from '../../core/api/models';
import { DatePipe } from '../../core/formatting/date.pipe';
import { operationTypeLabel } from '../../core/formatting/labels';
import { MoneyPipe } from '../../core/formatting/money.pipe';
import { PricePipe } from '../../core/formatting/price.pipe';
import { AssetsService } from '../../core/services/assets.service';
import { BrokerImportService } from '../../core/services/broker-import.service';
import { NotificationService } from '../../core/services/notification.service';
import { QuotesService } from '../../core/services/quotes.service';
import { EmptyStateComponent } from '../../shared/ui/empty-state/empty-state.component';
import { ErrorStateComponent } from '../../shared/ui/error-state/error-state.component';
import { LoadingSkeletonComponent } from '../../shared/ui/loading-skeleton/loading-skeleton.component';
import { PageHeaderComponent } from '../../shared/ui/page-header/page-header.component';
import type { SelectOption } from '../../shared/ui/select-option';
import { StatCardComponent } from '../../shared/ui/stat-card/stat-card.component';

const MAX_FILE_BYTES = 20 * 1024 * 1024;
const XLSX_SUFFIX = '.xlsx';

type ImportTab = 'deals' | 'adjustments' | 'skipped' | 'chain' | 'assets' | 'issues';
type TagSeverity = 'success' | 'info' | 'warn' | 'danger' | 'secondary';

const IMPORT_TABS: readonly ImportTab[] = [
  'deals',
  'adjustments',
  'skipped',
  'chain',
  'assets',
  'issues',
];

/** Human-readable file size for the selected report (not a monetary value). */
export function importFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return '—';
  }

  const units = ['Б', 'КБ', 'МБ'];
  let value = bytes;
  let unitIndex = 0;

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  const formatter = new Intl.NumberFormat('ru-RU', {
    maximumFractionDigits: unitIndex === 0 ? 0 : 1,
  });

  return `${formatter.format(value)} ${units[unitIndex]}`;
}

export function brokerDealStatusLabel(status: BrokerDealStatus): string {
  switch (status) {
    case 'IMPORT':
      return 'К импорту';
    case 'DUPLICATE':
      return 'Дубль';
    case 'SKIPPED':
      return 'Пропущена';
    case 'ERROR':
      return 'Ошибка';
  }
}

export function brokerDealStatusSeverity(status: BrokerDealStatus): TagSeverity {
  switch (status) {
    case 'IMPORT':
      return 'success';
    case 'DUPLICATE':
      return 'info';
    case 'SKIPPED':
      return 'warn';
    case 'ERROR':
      return 'danger';
  }
}

export function brokerAdjustmentDirectionLabel(
  direction: BrokerAdjustmentDirection,
): string {
  return operationTypeLabel(direction === 'IN' ? 'ADJUST_IN' : 'ADJUST_OUT');
}

export function brokerAdjustmentStatusLabel(status: BrokerAdjustmentStatus): string {
  switch (status) {
    case 'PLANNED':
      return 'К импорту';
    case 'ALREADY_APPLIED':
      return 'Уже применена';
    case 'UNRESOLVED':
      return 'Не сопоставлена';
    case 'SKIPPED':
      return 'Пропущена';
    case 'ERROR':
      return 'Ошибка';
  }
}

export function brokerAdjustmentStatusSeverity(status: BrokerAdjustmentStatus): TagSeverity {
  switch (status) {
    case 'PLANNED':
      return 'success';
    case 'ALREADY_APPLIED':
      return 'info';
    case 'SKIPPED':
      return 'warn';
    case 'UNRESOLVED':
    case 'ERROR':
      return 'danger';
  }
}

export function brokerAssetStatusLabel(status: BrokerAssetResolution): string {
  switch (status) {
    case 'EXISTING':
      return 'Есть в базе';
    case 'ALIAS':
      return 'По алиасу';
    case 'WILL_CREATE':
      return 'Будет создан';
    case 'UNRESOLVED':
      return 'Не сопоставлен';
    case 'UNSUPPORTED':
      return 'Не поддерживается';
  }
}

export function brokerAssetStatusSeverity(status: BrokerAssetResolution): TagSeverity {
  switch (status) {
    case 'EXISTING':
      return 'success';
    case 'ALIAS':
      return 'info';
    case 'WILL_CREATE':
      return 'info';
    case 'UNRESOLVED':
      return 'danger';
    case 'UNSUPPORTED':
      return 'secondary';
  }
}

export function brokerChainStatusLabel(status: BrokerChainStatus): string {
  switch (status) {
    case 'OK':
      return 'Сходится';
    case 'MISMATCH':
      return 'Расхождение';
    case 'MISSING_IN_DB':
      return 'Нет в базе';
    case 'EXTRA_IN_DB':
      return 'Лишнее в базе';
    case 'OVERSOLD':
      return 'Продажа в минус';
    case 'UNSUPPORTED':
      return 'Не поддерживается';
    case 'CORPORATE_ACTION':
      return 'Корпоративное действие';
    case 'ADJUSTMENT_UNRESOLVED':
      return 'Корректировка без актива';
    case 'TRANSFER':
      return 'Перевод';
  }
}

export function brokerChainStatusSeverity(status: BrokerChainStatus): TagSeverity {
  switch (status) {
    case 'OK':
      return 'success';
    case 'CORPORATE_ACTION':
    case 'UNSUPPORTED':
    case 'ADJUSTMENT_UNRESOLVED':
      return 'warn';
    case 'TRANSFER':
      return 'info';
    default:
      return 'danger';
  }
}

export function brokerSeverityLabel(severity: BrokerImportSeverity): string {
  return severity === 'error' ? 'Ошибка' : 'Предупреждение';
}

export function brokerSeverityTag(severity: BrokerImportSeverity): TagSeverity {
  return severity === 'error' ? 'danger' : 'warn';
}

/** Broker-report import: upload, preview, manual mapping, commit and result. */
@Component({
  selector: 'app-import-page',
  standalone: true,
  imports: [
    FormsModule,
    RouterLink,
    ButtonModule,
    CheckboxModule,
    ProgressSpinnerModule,
    SelectModule,
    TableModule,
    TabsModule,
    TagModule,
    DatePipe,
    MoneyPipe,
    PricePipe,
    PageHeaderComponent,
    StatCardComponent,
    EmptyStateComponent,
    ErrorStateComponent,
    LoadingSkeletonComponent,
  ],
  templateUrl: './import-page.html',
  styleUrl: './import-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ImportPage implements OnInit {
  private readonly brokerImport = inject(BrokerImportService);
  private readonly assetsService = inject(AssetsService);
  private readonly quotesService = inject(QuotesService);
  private readonly notifications = inject(NotificationService);
  private readonly router = inject(Router);
  private readonly destroyRef = inject(DestroyRef);

  readonly selectedFile = signal<File | null>(null);
  readonly preview = signal<BrokerImportPreview | null>(null);
  readonly previewLoading = signal(false);
  readonly previewError = signal<ApiError | null>(null);

  readonly committing = signal(false);
  readonly commitError = signal<ApiError | null>(null);
  readonly result = signal<BrokerImportResult | null>(null);

  readonly activeTab = signal<ImportTab>('deals');
  readonly allowSkips = signal(false);
  readonly acceptMismatches = signal(false);

  readonly assetMap = signal<BrokerAssetMap>({});
  readonly mappingSelection = signal<Record<string, number | null>>({});
  readonly assets = signal<AssetListItem[]>([]);
  readonly assetsError = signal(false);

  readonly refreshingQuotes = signal(false);
  readonly quotesResult = signal<QuoteRefreshResponse | null>(null);

  readonly maxFileBytes = MAX_FILE_BYTES;
  readonly operationTypeLabel = operationTypeLabel;
  readonly dealStatusLabel = brokerDealStatusLabel;
  readonly dealStatusSeverity = brokerDealStatusSeverity;
  readonly adjustmentDirectionLabel = brokerAdjustmentDirectionLabel;
  readonly adjustmentStatusLabel = brokerAdjustmentStatusLabel;
  readonly adjustmentStatusSeverity = brokerAdjustmentStatusSeverity;
  readonly assetStatusLabel = brokerAssetStatusLabel;
  readonly assetStatusSeverity = brokerAssetStatusSeverity;
  readonly chainStatusLabel = brokerChainStatusLabel;
  readonly chainStatusSeverity = brokerChainStatusSeverity;
  readonly severityLabel = brokerSeverityLabel;
  readonly severityTag = brokerSeverityTag;

  private requestSequence = 0;

  @ViewChild('resultTitle')
  private readonly resultTitle?: ElementRef<HTMLElement>;

  @ViewChild('commitAlert')
  private readonly commitAlert?: ElementRef<HTMLElement>;

  readonly fileName = computed(() => this.selectedFile()?.name ?? '');
  readonly fileSize = computed(() => importFileSize(this.selectedFile()?.size ?? 0));
  readonly canPreview = computed(
    () => this.selectedFile() !== null && !this.previewLoading() && !this.committing(),
  );

  readonly deals = computed<BrokerDeal[]>(() => this.preview()?.deals ?? []);
  readonly skippedDeals = computed<BrokerDeal[]>(() =>
    this.deals().filter((deal) => deal.status === 'SKIPPED' || deal.status === 'ERROR'),
  );
  readonly adjustments = computed<BrokerAdjustment[]>(() => this.preview()?.adjustments ?? []);
  readonly plannedAdjustments = computed(() =>
    this.adjustments().filter((item) => item.status === 'PLANNED'),
  );
  readonly hasPlannedAdjustments = computed(() => this.plannedAdjustments().length > 0);
  readonly adjustmentOnly = computed(() => {
    const preview = this.preview();
    return (
      preview !== null &&
      preview.counts.deals_import === 0 &&
      this.plannedAdjustments().length > 0
    );
  });
  readonly chain = computed<BrokerChainRow[]>(() => this.preview()?.chain ?? []);
  readonly issues = computed<BrokerImportIssue[]>(() => this.preview()?.issues ?? []);
  readonly unresolvedAssets = computed(() =>
    (this.preview()?.assets ?? []).filter((asset) => asset.status === 'UNRESOLVED'),
  );

  readonly parseIssuesError = computed(
    () => this.preview()?.counts.parse_issues_error ?? 0,
  );
  readonly duplicatesOnly = computed(() => {
    const counts = this.preview()?.counts;
    return (
      counts !== undefined &&
      counts.deals_import === 0 &&
      counts.deals_duplicate > 0 &&
      this.plannedAdjustments().length === 0
    );
  });
  readonly oversold = computed(() =>
    this.chain().some((row) => row.status === 'OVERSOLD'),
  );
  readonly requiresSkips = computed(
    () =>
      !this.duplicatesOnly() &&
      ((this.preview()?.counts.deals_error ?? 0) > 0 ||
        (this.preview()?.counts.adjustments_error ?? 0) > 0 ||
        this.parseIssuesError() > 0 ||
        this.oversold()),
  );
  readonly requiresMismatchAck = computed(() => {
    const preview = this.preview();
    if (!preview || this.duplicatesOnly()) {
      return false;
    }

    return preview.requires_confirmation || !preview.chain_ok || this.oversold();
  });

  readonly blockingReason = computed(() => {
    const preview = this.preview();
    if (!preview) {
      return '';
    }

    if (preview.counts.deals_total === 0 && preview.counts.adjustments_total === 0) {
      return 'В отчёте нет сделок или корректировок для импорта';
    }

    if (
      preview.counts.deals_import === 0 &&
      preview.counts.deals_duplicate === 0 &&
      preview.counts.adjustments_total === 0
    ) {
      return 'Нет новых сделок или корректировок для импорта';
    }

    if (this.unresolvedAssets().length > 0) {
      return 'Сопоставьте все неизвестные активы, чтобы продолжить';
    }

    if (this.requiresSkips() && !this.allowSkips()) {
      const dealErrors = preview.counts.deals_error;
      const adjustmentErrors = preview.counts.adjustments_error;

      if (this.parseIssuesError() > 0) {
        return 'В отчёте есть ошибки разбора — включите пропуск проблемных строк и проверьте вкладку «Проблемы»';
      }

      if (adjustmentErrors > 0 && dealErrors === 0 && !this.oversold()) {
        return 'Разрешите пропуск проблемных корректировок — проверьте вкладку «Корректировки»';
      }

      if (dealErrors > 0 && adjustmentErrors === 0) {
        return 'Разрешите пропуск проблемных сделок';
      }

      return 'Разрешите пропуск проблемных сделок и корректировок';
    }

    if (this.requiresMismatchAck() && !this.acceptMismatches()) {
      return 'Подтвердите расхождения цепочки остатков';
    }

    if (
      !preview.can_commit &&
      !this.duplicatesOnly() &&
      !this.requiresSkips() &&
      !this.requiresMismatchAck()
    ) {
      return 'В отчёте есть ошибки — проверьте вкладку «Проблемы»';
    }

    return '';
  });

  readonly canCommit = computed(
    () =>
      this.preview() !== null &&
      !this.committing() &&
      this.blockingReason() === '' &&
      (this.preview()?.can_commit === true ||
        this.allowSkips() ||
        this.acceptMismatches() ||
        this.duplicatesOnly()),
  );

  readonly hasPendingMapping = computed(() =>
    Object.values(this.mappingSelection()).some((assetId) => assetId !== null),
  );

  readonly appliedMappings = computed(() => Object.keys(this.assetMap()).length);
  readonly appliedMappingText = computed(() =>
    Object.entries(this.assetMap())
      .map(([code, assetId]) => {
        const asset = this.assets().find((item) => item.id === assetId);
        return `${code} → ${asset?.secid ?? `#${assetId}`}`;
      })
      .join(', '),
  );

  ngOnInit(): void {
    this.loadAssets();
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    // Let the user pick the same file again after a validation or server error.
    input.value = '';

    if (!file) {
      return;
    }

    if (!file.name.toLowerCase().endsWith(XLSX_SUFFIX)) {
      this.clearReportState();
      this.notifications.error('Поддерживаются только файлы .xlsx', 'Неверный формат файла');
      return;
    }

    if (file.size > MAX_FILE_BYTES) {
      this.clearReportState();
      this.notifications.error(
        'Файл отчёта больше 20 МБ. Уменьшите его и попробуйте снова.',
        'Файл слишком большой',
      );
      return;
    }

    this.clearReportState();
    this.selectedFile.set(file);
  }

  previewReport(): void {
    this.runPreview(false);
  }

  retryPreview(): void {
    this.previewReport();
  }

  onTabChange(value: string | number | undefined): void {
    if (isImportTab(value)) {
      this.activeTab.set(value);
    }
  }

  onMappingChange(code: string, assetId: number | null): void {
    this.mappingSelection.update((current) => ({ ...current, [code]: assetId }));
  }

  mappingOptionsFor(asset: BrokerAsset): SelectOption<number>[] {
    const expected = expectedAssetType(asset.board);
    const items = expected
      ? this.assets().filter((item) => item.type === expected)
      : this.assets();

    return items.map((item) => ({
      value: item.id,
      label: `${item.secid} — ${item.name}`,
    }));
  }

  mappingTypeHint(asset: BrokerAsset): string {
    switch (expectedAssetType(asset.board)) {
      case 'BOND':
        return 'Показаны только облигации';
      case 'STOCK':
        return 'Показаны только акции';
      default:
        return 'Показаны все локальные активы';
    }
  }

  applyMapping(): void {
    const selection = this.mappingSelection();
    const next: BrokerAssetMap = { ...this.assetMap() };
    let changed = false;

    for (const [code, assetId] of Object.entries(selection)) {
      if (assetId !== null && next[code] !== assetId) {
        next[code] = assetId;
        changed = true;
      }
    }

    if (!changed) {
      return;
    }

    this.assetMap.set(next);
    this.previewReport();
  }

  clearMapping(): void {
    if (Object.keys(this.assetMap()).length === 0) {
      return;
    }

    this.assetMap.set({});
    this.mappingSelection.set({});
    this.previewReport();
  }

  commit(): void {
    const file = this.selectedFile();
    const preview = this.preview();

    if (!file || !preview || !this.canCommit()) {
      return;
    }

    const sequence = this.requestSequence;
    this.committing.set(true);
    this.commitError.set(null);
    this.result.set(null);

    this.brokerImport
      .commit(file, {
        assetMap: this.assetMap(),
        allowSkips: this.allowSkips(),
        acceptMismatches: this.acceptMismatches(),
        expectedSha256: preview.sha256,
      })
      .pipe(
        finalize(() => this.committing.set(false)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (result) => {
          if (!this.isCurrentCommit(sequence, file)) {
            return;
          }

          this.result.set(result);
          this.notifications.success(importResultSummary(result), 'Импорт завершён');
          this.focusAfterRender(this.resultTitle);
        },
        error: (error: unknown) => {
          if (!this.isCurrentCommit(sequence, file)) {
            return;
          }

          const apiError = mapHttpError(error);
          this.commitError.set(apiError);
          this.notifications.error(apiError, commitErrorTitle(apiError));
          this.focusAfterRender(this.commitAlert);

          // The preview may be stale after a conflict: refresh it in place.
          if (apiError.status === 409) {
            setTimeout(() => this.runPreview(true), 0);
          }
        },
      });
  }

  refreshQuotes(): void {
    if (this.refreshingQuotes()) {
      return;
    }

    this.refreshingQuotes.set(true);
    this.quotesResult.set(null);

    this.quotesService
      .refreshAll()
      .pipe(
        finalize(() => this.refreshingQuotes.set(false)),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (result) => {
          this.quotesResult.set(result);
          if (result.failed > 0 || result.errors.length > 0) {
            this.notifications.warn(
              `Обновлено: ${result.updated}, с ошибками: ${result.failed}.`,
              'Котировки обновлены не полностью',
            );
          } else {
            this.notifications.success(`Котировки обновлены: ${result.updated}.`);
          }
        },
        error: (error: unknown) => {
          this.notifications.error(mapHttpError(error), 'Не удалось обновить котировки');
        },
      });
  }

  openPortfolio(): void {
    void this.router.navigate(['/portfolio']);
  }

  reset(): void {
    this.clearReportState();
    this.quotesResult.set(null);
  }

  loadAssets(): void {
    this.assetsError.set(false);

    this.assetsService
      .list()
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (response) => {
          this.assets.set(response.items);
          this.assetsError.set(false);
        },
        error: () => {
          this.assetsError.set(true);
          this.notifications.warn(
            'Не удалось загрузить локальные активы. Ручной маппинг временно недоступен.',
          );
        },
      });
  }

  private runPreview(preserveCommitError: boolean): void {
    const file = this.selectedFile();
    if (!file || this.previewLoading() || this.committing()) {
      return;
    }

    const sequence = ++this.requestSequence;
    this.previewLoading.set(true);
    this.previewError.set(null);
    if (!preserveCommitError) {
      this.commitError.set(null);
    }

    this.brokerImport
      .preview(file, this.assetMap())
      .pipe(
        finalize(() => {
          if (sequence === this.requestSequence) {
            this.previewLoading.set(false);
          }
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (preview) => {
          if (sequence !== this.requestSequence) {
            return;
          }

          this.preview.set(preview);
          this.seedMappingSelection(preview);
          this.allowSkips.set(false);
          this.acceptMismatches.set(false);
        },
        error: (error: unknown) => {
          if (sequence !== this.requestSequence) {
            return;
          }

          const apiError = mapHttpError(error);
          if (this.preview()) {
            this.notifications.error(apiError, 'Не удалось обновить предпросмотр');
            return;
          }

          this.previewError.set(apiError);
          this.notifications.error(apiError, 'Не удалось проверить отчёт');
        },
      });
  }

  private isCurrentCommit(sequence: number, file: File): boolean {
    return sequence === this.requestSequence && this.selectedFile() === file;
  }

  private focusAfterRender(target?: ElementRef<HTMLElement>): void {
    if (!target) {
      return;
    }

    setTimeout(() => target.nativeElement.focus(), 0);
  }

  private clearReportState(): void {
    this.selectedFile.set(null);
    this.preview.set(null);
    this.previewError.set(null);
    this.commitError.set(null);
    this.result.set(null);
    this.assetMap.set({});
    this.mappingSelection.set({});
    this.allowSkips.set(false);
    this.acceptMismatches.set(false);
    this.activeTab.set('deals');
    this.requestSequence += 1;
    this.previewLoading.set(false);
  }

  private seedMappingSelection(preview: BrokerImportPreview): void {
    const current = this.mappingSelection();
    const assetMap = this.assetMap();
    const next: Record<string, number | null> = {};

    for (const asset of preview.assets) {
      if (asset.status !== 'UNRESOLVED') {
        continue;
      }

      next[asset.code] = current[asset.code] ?? assetMap[asset.code] ?? null;
    }

    this.mappingSelection.set(next);
  }
}

function isImportTab(value: string | number | undefined): value is ImportTab {
  return typeof value === 'string' && (IMPORT_TABS as readonly string[]).includes(value);
}

function importResultSummary(result: BrokerImportResult): string {
  if (result.imported_deals === 0 && result.adjustments_created > 0) {
    return `Создано корректировок: ${result.adjustments_created}.`;
  }

  if (result.imported_deals > 0 && result.adjustments_created > 0) {
    return `Импортировано сделок: ${result.imported_deals}, создано корректировок: ${result.adjustments_created}.`;
  }

  return `Импортировано сделок: ${result.imported_deals}.`;
}

function expectedAssetType(board: string | null): AssetType | null {
  const normalized = (board ?? '').trim().toUpperCase();

  if (normalized.startsWith('TQCB') || normalized.startsWith('TQOB')) {
    return 'BOND';
  }

  if (normalized.startsWith('TQBR')) {
    return 'STOCK';
  }

  return null;
}

function commitErrorTitle(error: ApiError): string {
  switch (error.status) {
    case 409:
      return 'Импорт остановлен: конфликт данных';
    case 413:
      return 'Файл слишком большой';
    case 422:
      return 'Не удалось разобрать отчёт';
    case 502:
      return 'MOEX недоступен для актива';
    default:
      return 'Не удалось импортировать отчёт';
  }
}
