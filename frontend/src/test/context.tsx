import type { InvenTreePluginContext } from '@inventreedb/ui';
import { MantineProvider } from '@mantine/core';
import { QueryClient } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import type { ReactNode } from 'react';
import { vi } from 'vitest';

import type { Report, Result, Run } from '../api';

const API = '/plugin/ai-inventory-assistant/api/v1/';

/** A response, or a function of the request which returns one. A thrown error is an API error. */
type Route =
  | unknown
  | ((params: Record<string, unknown> | undefined, body?: unknown) => unknown);

export class ApiError extends Error {
  response: { status: number; data: { detail: string } };

  constructor(status: number, detail: string) {
    super(`Request failed with status code ${status}`);
    this.response = { status, data: { detail } };
  }
}

/**
 * The plugin context which InvenTree provides, with an API which answers from `routes`.
 * Routes are keyed by the path below the plugin API, e.g. 'analysis-runs/'.
 */
export function makeContext(
  routes: Record<string, Route>,
  overrides: Partial<InvenTreePluginContext> = {}
) {
  const respond = (
    method: string,
    url: string,
    params?: Record<string, unknown>,
    body?: unknown
  ) => {
    const path = url.replace(API, '');
    const key = method === 'get' ? path : `${method} ${path}`;
    if (!(key in routes)) {
      return Promise.reject(new ApiError(404, `No route for ${key}`));
    }
    try {
      const route = routes[key];
      const data =
        typeof route === 'function'
          ? route(params, body)
          : structuredClone(route);
      return Promise.resolve(data).then((value) =>
        value &&
        typeof value === 'object' &&
        'data' in value &&
        'headers' in value
          ? value
          : { data: value, headers: {} }
      );
    } catch (error) {
      return Promise.reject(error);
    }
  };

  const api = {
    get: vi.fn((url: string, config?: { params?: Record<string, unknown> }) =>
      respond('get', url, config?.params)
    ),
    post: vi.fn((url: string, body?: unknown) =>
      respond('post', url, undefined, body)
    )
  };
  const tables = {
    renderTable: vi.fn((_props: unknown) => <div data-testid='table' />)
  };

  const context = {
    api,
    queryClient: new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } }
    }),
    user: {
      userId: () => 1,
      isSuperuser: () => false
    },
    locale: 'en',
    navigate: vi.fn(),
    version: { inventree: '1.7.7' },
    tables,
    ...overrides
  } as unknown as InvenTreePluginContext;

  return { context, api, tables };
}

export function renderWith(node: ReactNode) {
  return render(<MantineProvider>{node}</MantineProvider>);
}

export function run(overrides: Partial<Run> = {}): Run {
  return {
    id: 7,
    status: 'completed',
    scheduled: false,
    created_at: '2026-12-01T08:00:00Z',
    completed_at: '2026-12-01T08:01:00Z',
    configuration: { forecasting_enabled: true, horizon_days: 30 },
    summary: {
      parts_analysed: 120,
      low_stock: 4,
      stockout_risk: 3,
      needs_ordering: 5,
      needs_building: 2
    },
    error_message: '',
    ...overrides
  };
}

export function runList(...runs: Run[]) {
  return { count: runs.length, results: runs };
}

export function result(overrides: Partial<Result> = {}): Result {
  return {
    part_id: 1,
    part_name: 'Resistor',
    part_ipn: 'R-1',
    units: '',
    in_stock: '10',
    minimum_stock: '5',
    low_stock: false,
    incoming_quantity: '0',
    incoming_build_quantity: null,
    average_daily_usage: '1',
    projected_stock: '-20',
    days_until_stockout: 10,
    stockout_risk: true,
    recommended_order_quantity: '39',
    order_by_date: '2026-12-05',
    needs_ordering: true,
    needs_building: false,
    recommended_action: 'purchase',
    suggested_supplier_id: null,
    suggested_supplier_name: null,
    suggested_supplier_part_sku: null,
    unit_price: null,
    total_price: null,
    currency: null,
    currency_conversion_failed: null,
    ...overrides
  };
}

export function report(overrides: Partial<Report> = {}): Report {
  return {
    run_id: 7,
    run_date: '2026-12-01',
    currency: 'USD',
    suppliers: [
      {
        supplier_id: 3,
        supplier_name: 'Mouser',
        lines: [
          {
            part_id: 1,
            part_name: 'Resistor',
            part_ipn: 'R-1',
            supplier_part_sku: 'MOU-1',
            quantity: '100',
            units: '',
            unit_price: '0.1',
            line_total: '10',
            currency: 'USD',
            order_by_date: '2026-12-05'
          },
          {
            part_id: 2,
            part_name: 'Capacitor',
            part_ipn: '',
            supplier_part_sku: null,
            quantity: '50',
            units: '',
            unit_price: null,
            line_total: null,
            currency: null,
            order_by_date: null
          }
        ],
        subtotal: {
          total: '10',
          lines_not_in_total: 1,
          currency_conversion_failed: false
        }
      },
      {
        supplier_id: null,
        supplier_name: 'No supplier',
        lines: [
          {
            part_id: 4,
            part_name: 'Bracket',
            part_ipn: 'B-4',
            supplier_part_sku: null,
            quantity: '8',
            units: 'pcs',
            unit_price: null,
            line_total: null,
            currency: null,
            order_by_date: null
          }
        ],
        subtotal: {
          total: null,
          lines_not_in_total: 1,
          currency_conversion_failed: false
        }
      }
    ],
    grand_total: {
      total: '10',
      lines_not_in_total: 2,
      currency_conversion_failed: true
    },
    ...overrides
  };
}
