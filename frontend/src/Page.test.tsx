import type { TableFilter } from '@inventreedb/ui';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { renderPage } from './Page';
import {
  makeContext,
  renderWith,
  report,
  result,
  run,
  runList
} from './test/context';

type TableProps = {
  url: string;
  columns: { accessor: string; hidden?: boolean }[];
  tableState: {
    filterSet: { activeFilters: (TableFilter & { displayValue?: string })[] };
  };
  props: {
    tableFilters: TableFilter[];
    onRowClick: (record: unknown) => void;
  };
};

function routes({
  suppliers = false,
  forecasting = true,
  assistant = false
} = {}) {
  const completed = run({
    configuration: { forecasting_enabled: forecasting }
  });
  return {
    'analysis-runs/': runList(completed),
    'status/': { can_view_suppliers: suppliers },
    'assistant/': assistant
      ? {
          enabled: true,
          ready: true,
          provider: 'Ollama',
          external: false,
          messages_remaining: 5,
          timeout: 60
        }
      : { enabled: false },
    'analysis-runs/7/purchasing-report/': report()
  };
}

/** Render the page, and return the properties of the last rendering of the results table. */
async function showPage(options?: Parameters<typeof routes>[0], search = '') {
  window.history.replaceState(
    null,
    '',
    `/web/plugin/ai-inventory-assistant/analysis${search}`
  );
  const { context, tables } = makeContext(routes(options));
  renderWith(renderPage(context));
  await screen.findByTestId('table');
  const table = () =>
    tables.renderTable.mock.lastCall?.[0] as unknown as TableProps;
  return { context, tables, table };
}

function filterNames(table: TableProps) {
  return table.tableState.filterSet.activeFilters.map(
    ({ name, value, displayValue }) => [name, value, displayValue]
  );
}

describe('Results table', () => {
  it('lists the results of the latest completed run', async () => {
    const { table } = await showPage();
    expect(table().url).toBe(
      '/plugin/ai-inventory-assistant/api/v1/analysis-runs/7/results/'
    );
  });

  it('offers the filters of the API', async () => {
    const { table } = await showPage();
    const filters = table().props.tableFilters;
    expect(filters.map((filter) => [filter.name, filter.type])).toEqual([
      ['needs_ordering', 'boolean'],
      ['needs_building', 'boolean'],
      ['stockout_risk', 'boolean'],
      ['supplier', 'api']
    ]);
  });

  it('only offers the supplier filter and columns to users who may view suppliers', async () => {
    const hidden = await showPage({ suppliers: false });
    const supplier = hidden
      .table()
      .props.tableFilters.find(({ name }) => name === 'supplier');
    expect(supplier?.active).toBe(false);
    const columns = hidden
      .table()
      .columns.filter(({ hidden }) => hidden)
      .map(({ accessor }) => accessor);
    expect(columns).toEqual(['suggested_supplier_name', 'total_price']);
  });

  it('offers the supplier filter and columns to users who may view suppliers', async () => {
    const { table } = await showPage({ suppliers: true });
    await waitFor(() =>
      expect(
        table().props.tableFilters.find(({ name }) => name === 'supplier')
          ?.active
      ).toBe(true)
    );
    expect(table().columns.filter(({ hidden }) => hidden)).toEqual([]);
  });

  it('applies the filters of a link, such as those of the dashboard', async () => {
    const { table } = await showPage(
      {},
      '?needs_ordering=true&stockout_risk=false&supplier=3'
    );
    await waitFor(() =>
      expect(filterNames(table())).toEqual([
        ['needs_ordering', 'true', 'Yes'],
        ['stockout_risk', 'false', 'No']
      ])
    );
  });

  it('does not replace the filters chosen on the page with those of a link', async () => {
    window.localStorage.setItem(
      'inventree-filterset-table-ai-inventory-results',
      JSON.stringify([
        { name: 'needs_building', value: 'true', displayValue: 'Yes' }
      ])
    );
    const page = await showPage();
    expect(filterNames(page.table())).toEqual([
      ['needs_building', 'true', 'Yes']
    ]);
  });

  it('has no filters without a link', async () => {
    const { table } = await showPage();
    expect(filterNames(table())).toEqual([]);
  });

  it('shows the forecast of a part when its row is selected', async () => {
    const { table } = await showPage();
    table().props.onRowClick(result({ part_name: 'Resistor' }));
    expect(await screen.findByRole('dialog')).toHaveTextContent('Resistor');
  });
});

describe('Page tabs', () => {
  it('shows the purchasing report to users who may view suppliers', async () => {
    await showPage({ suppliers: true });
    await userEvent.click(
      await screen.findByRole('tab', { name: 'Purchasing report' })
    );
    expect(await screen.findByText('Mouser')).toBeInTheDocument();
  });

  it('does not show the purchasing report to other users', async () => {
    await showPage({ suppliers: false });
    expect(
      screen.queryByRole('tab', { name: 'Purchasing report' })
    ).not.toBeInTheDocument();
  });

  it('does not show the purchasing report without forecasts', async () => {
    await showPage({ suppliers: true, forecasting: false });
    expect(await screen.findByText(/Forecasting was off/)).toBeInTheDocument();
    expect(
      screen.queryByRole('tab', { name: 'Purchasing report' })
    ).not.toBeInTheDocument();
  });

  it('only shows the assistant if it is enabled', async () => {
    await showPage({ assistant: false });
    expect(
      screen.queryByRole('tab', { name: 'Assistant' })
    ).not.toBeInTheDocument();
    await showPage({ assistant: true });
    expect(
      await screen.findByRole('tab', { name: 'Assistant' })
    ).toBeInTheDocument();
  });
});
