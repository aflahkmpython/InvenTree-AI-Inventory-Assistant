import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { PurchasingReport } from './PurchasingReport';
import { ApiError, makeContext, renderWith, report } from './test/context';

const URL_ =
  '/plugin/ai-inventory-assistant/api/v1/analysis-runs/7/purchasing-report/';

function show(routes: Record<string, unknown>) {
  const { context, api } = makeContext(routes);
  renderWith(<PurchasingReport context={context} runId={7} />);
  return { context, api };
}

describe('Purchasing report', () => {
  afterEach(() => vi.useRealTimers());

  it('lists the parts to order by supplier, with totals', async () => {
    show({ 'analysis-runs/7/purchasing-report/': report() });

    const mouser = (await screen.findByText('Mouser')).closest(
      '.mantine-Paper-root'
    ) as HTMLElement;
    const rows = within(mouser).getAllByRole('row');
    // A header, and a row for each part
    expect(rows).toHaveLength(3);
    expect(within(rows[1]).getByText('Resistor')).toBeInTheDocument();
    expect(within(rows[1]).getByText('MOU-1')).toBeInTheDocument();
    expect(within(rows[1]).getByText('$0.10')).toBeInTheDocument();
    expect(within(rows[1]).getByText('2026-12-05')).toBeInTheDocument();
    // A part without a price, SKU or IPN
    expect(within(rows[2]).getByText('Capacitor')).toBeInTheDocument();
    expect(within(rows[2]).getAllByText('-')).toHaveLength(5);

    expect(within(mouser).getByText('Subtotal: $10.00')).toBeInTheDocument();
    expect(
      within(mouser).getByText(/Does not include 1 line without/)
    ).toBeInTheDocument();

    const none = (await screen.findByText('No supplier')).closest(
      '.mantine-Paper-root'
    ) as HTMLElement;
    expect(within(none).getByText('8 pcs')).toBeInTheDocument();
    expect(within(none).getByText('Subtotal: -')).toBeInTheDocument();

    expect(screen.getByText('Grand total: $10.00')).toBeInTheDocument();
    expect(
      screen.getByText(/Does not include 2 lines without/)
    ).toBeInTheDocument();
    expect(
      screen.getByText('A price could not be converted to USD')
    ).toBeInTheDocument();
  });

  it('links each part to its page', async () => {
    const { context } = show({
      'analysis-runs/7/purchasing-report/': report()
    });
    await userEvent.click(await screen.findByText('Resistor'));
    expect(context.navigate).toHaveBeenCalledWith('/part/1/');
  });

  it('says so if nothing needs ordering', async () => {
    show({
      'analysis-runs/7/purchasing-report/': report({
        suppliers: [],
        grand_total: {
          total: '0',
          lines_not_in_total: 0,
          currency_conversion_failed: false
        }
      })
    });
    expect(
      await screen.findByText('No parts need ordering.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Download CSV')).not.toBeInTheDocument();
  });

  it('shows why there is no report', async () => {
    show({
      'analysis-runs/7/purchasing-report/': () => {
        throw new ApiError(
          409,
          'Forecasting was not enabled for this analysis'
        );
      }
    });
    expect(
      await screen.findByText(
        'Forecasting was not enabled for this analysis',
        undefined,
        { timeout: 3000 }
      )
    ).toBeInTheDocument();
  });

  it('downloads the CSV with the name given by the server', async () => {
    const blob = new Blob(['supplier_id,supplier_name\n'], {
      type: 'text/csv'
    });
    const { api } = show({
      'analysis-runs/7/purchasing-report/': (
        params?: Record<string, unknown>
      ) =>
        params?.format === 'csv'
          ? {
              data: blob,
              headers: {
                'content-disposition':
                  'attachment; filename="purchasing-report-run-7-2026-12-01.csv"'
              }
            }
          : report()
    });
    const createObjectURL = vi.fn(() => 'blob:report');
    const revokeObjectURL = vi.fn();
    Object.assign(URL, { createObjectURL, revokeObjectURL });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    await userEvent.click(
      await screen.findByRole('button', { name: 'Download CSV' })
    );

    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(api.get).toHaveBeenCalledWith(URL_, {
      params: { format: 'csv' },
      responseType: 'blob'
    });
    expect(createObjectURL).toHaveBeenCalledWith(blob);
    const link = click.mock.contexts[0] as HTMLAnchorElement;
    expect(link.download).toBe('purchasing-report-run-7-2026-12-01.csv');
    expect(link.href).toBe('blob:report');
  });

  it('shows an error if the download fails', async () => {
    show({
      'analysis-runs/7/purchasing-report/': (
        params?: Record<string, unknown>
      ) => {
        if (params?.format === 'csv')
          throw new ApiError(403, 'Permission denied');
        return report();
      }
    });
    const { notifications } = await import('@mantine/notifications');
    const shown = vi.spyOn(notifications, 'show');

    await userEvent.click(
      await screen.findByRole('button', { name: 'Download CSV' })
    );
    await waitFor(() =>
      expect(shown).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'The report could not be downloaded',
          message: 'Permission denied'
        })
      )
    );
    expect(screen.getByRole('button', { name: 'Download CSV' })).toBeEnabled();
  });
});
