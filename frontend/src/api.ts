import type { InvenTreePluginContext } from '@inventreedb/ui';
import { notifications } from '@mantine/notifications';
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient
} from '@tanstack/react-query';
import { useEffect, useState } from 'react';

export const API = '/plugin/ai-inventory-assistant/api/v1';
export const PAGE = '/plugin/ai-inventory-assistant/analysis';

const KEY = 'ai-inventory-assistant';
const POLL_INTERVAL = 2000;
// After this time another run may be started, as the worker may have stopped
const STALLED_AFTER = 5 * 60 * 1000;

// Quantities and prices are strings, so that no precision is lost
type Decimal = string | null;

export type Run = {
  id: number;
  status: 'pending' | 'running' | 'completed' | 'failed';
  scheduled: boolean;
  created_at: string;
  completed_at: string | null;
  configuration: { forecasting_enabled?: boolean; horizon_days?: number };
  summary: {
    parts_analysed?: number;
    low_stock?: number;
    stockout_risk?: number | null;
    needs_ordering?: number | null;
    needs_building?: number | null;
  };
  error_message: string;
};

export type Result = {
  part_id: number;
  part_name: string;
  part_ipn: string;
  units: string;
  in_stock: string;
  minimum_stock: string;
  low_stock: boolean;
  incoming_quantity: Decimal;
  incoming_build_quantity: Decimal;
  average_daily_usage: Decimal;
  projected_stock: Decimal;
  days_until_stockout: number | null;
  stockout_risk: boolean | null;
  recommended_order_quantity: Decimal;
  order_by_date: string | null;
  needs_ordering: boolean | null;
  needs_building: boolean | null;
  recommended_action: 'purchase' | 'build' | null;
  suggested_supplier_id: number | null;
  suggested_supplier_name: string | null;
  suggested_supplier_part_sku: string | null;
  unit_price: Decimal;
  total_price: Decimal;
  currency: string | null;
  currency_conversion_failed: boolean | null;
};

export type ReportTotal = {
  total: Decimal;
  lines_not_in_total: number;
  currency_conversion_failed: boolean;
};

export type ReportLine = {
  part_id: number;
  part_name: string;
  part_ipn: string;
  supplier_part_sku: string | null;
  quantity: string;
  units: string;
  unit_price: Decimal;
  line_total: Decimal;
  currency: string | null;
  order_by_date: string | null;
};

export type Report = {
  run_id: number;
  run_date: string;
  currency: string;
  suppliers: {
    supplier_id: number | null;
    supplier_name: string;
    lines: ReportLine[];
    subtotal: ReportTotal;
  }[];
  grand_total: ReportTotal;
};

export type PartResult = { run: Run | null; result: Result | null };

type RunList = { count: number; results: Run[] };

export function errorMessage(error: unknown): string {
  const { response, message } = error as {
    response?: { data?: { detail?: string } };
    message?: string;
  };
  return response?.data?.detail ?? message ?? 'The server could not be reached';
}

/** Fetch from the API of the plugin, sharing the cache of the InvenTree web interface. */
function useApi<T>(
  context: InvenTreePluginContext,
  path: string,
  options: {
    key?: unknown[];
    params?: Record<string, unknown>;
    enabled?: boolean;
    poll?: (data: T | undefined) => number | false;
  } = {}
) {
  return useQuery<T>(
    {
      queryKey: [KEY, path, options.params, ...(options.key ?? [])],
      queryFn: () =>
        context.api
          .get(`${API}/${path}`, { params: options.params })
          .then((response) => response.data),
      enabled: options.enabled ?? true,
      placeholderData: keepPreviousData,
      refetchOnMount: 'always',
      retry: 1,
      refetchInterval: options.poll
        ? (query) => options.poll?.(query.state.data as T | undefined) ?? false
        : false
    },
    context.queryClient
  );
}

/** Whether supplier data may be shown. The API withholds it in any case. */
export function useCanViewSuppliers(context: InvenTreePluginContext): boolean {
  const query = useApi<{ can_view_suppliers: boolean }>(context, 'status/');
  return query.data?.can_view_suppliers ?? false;
}

export function isActive(run?: Run): boolean {
  return run?.status === 'pending' || run?.status === 'running';
}

/**
 * The latest run and the latest completed run, which are refreshed while a run is active.
 */
export function useRuns(context: InvenTreePluginContext) {
  const latestQuery = useApi<RunList>(context, 'analysis-runs/', {
    params: { limit: 1 },
    poll: (data) => (isActive(data?.results[0]) ? POLL_INTERVAL : false)
  });
  const latest = latestQuery.data?.results[0];

  const completedQuery = useApi<RunList>(context, 'analysis-runs/', {
    params: { limit: 1, status: 'completed' },
    // Fetched again when the latest run changes, or finishes
    key: [latest?.id, latest?.status],
    enabled: latestQuery.isSuccess
  });

  // A run which does not finish must not prevent another from being started
  const active = isActive(latest);
  const activeId = active ? latest?.id : undefined;
  const [stalledId, setStalledId] = useState<number>();
  useEffect(() => {
    if (activeId === undefined) return;
    const timer = setTimeout(() => setStalledId(activeId), STALLED_AFTER);
    return () => clearTimeout(timer);
  }, [activeId]);

  return {
    latest,
    completed: completedQuery.data?.results[0],
    active,
    stalled: active && stalledId === activeId,
    isLoading: latestQuery.isLoading || completedQuery.isLoading,
    error: latestQuery.error ?? completedQuery.error
  };
}

export function useStartRun(context: InvenTreePluginContext) {
  const client = useQueryClient(context.queryClient);

  return useMutation(
    {
      mutationFn: () => context.api.post(`${API}/analysis-runs/`, {}),
      onError: (error) =>
        notifications.show({
          title: 'The analysis could not be started',
          message: errorMessage(error),
          color: 'red'
        }),
      onSettled: () => client.invalidateQueries({ queryKey: [KEY] })
    },
    context.queryClient
  );
}

export function usePartResult(
  context: InvenTreePluginContext,
  partId: number | string
) {
  return useApi<PartResult>(context, `parts/${partId}/latest-result/`);
}

export function useReport(context: InvenTreePluginContext, runId: number) {
  return useApi<Report>(context, `analysis-runs/${runId}/purchasing-report/`);
}

/** Download the purchasing report. A link would not use the login of the web interface. */
export async function downloadReport(
  context: InvenTreePluginContext,
  runId: number
) {
  try {
    const response = await context.api.get(
      `${API}/analysis-runs/${runId}/purchasing-report/`,
      { params: { format: 'csv' }, responseType: 'blob' }
    );
    const name = /filename="([^"]+)"/.exec(
      response.headers['content-disposition'] ?? ''
    );
    const url = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = name?.[1] ?? `purchasing-report-run-${runId}.csv`;
    link.click();
    // The download may not have started yet
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  } catch (error) {
    notifications.show({
      title: 'The report could not be downloaded',
      message: errorMessage(error),
      color: 'red'
    });
  }
}
