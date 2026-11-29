const CURRENCY_SYMBOLS: Record<string, string> = {
  RUB: '₽',
  USD: '$',
  EUR: '€',
};

const MONEY_FORMATTERS = new Map<string, Intl.NumberFormat>();
const COMPACT = new Intl.NumberFormat('ru-RU', {
  notation: 'compact',
  maximumFractionDigits: 1,
});

/** Tooltip/axis money formatting. Display only. */
export function formatChartMoney(value: number, currency = 'RUB'): string {
  let formatter = MONEY_FORMATTERS.get(currency);
  if (!formatter) {
    formatter = new Intl.NumberFormat('ru-RU', {
      style: 'currency',
      currency,
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    MONEY_FORMATTERS.set(currency, formatter);
  }

  return formatter.format(value);
}

/** Compact money label for a chart axis. */
export function formatCompactMoney(value: number, currency = 'RUB'): string {
  const symbol = CURRENCY_SYMBOLS[currency] ?? currency;
  return `${COMPACT.format(value)} ${symbol}`;
}
