import {
  ApiEndpoints,
  apiUrl,
  checkPluginVersion,
  type InvenTreePluginContext,
  InvenTreeTable,
  ModelType,
  type TableColumn,
  type TableFilter,
  useTable
} from '@inventreedb/ui';
import {
  Alert,
  Drawer,
  Group,
  Paper,
  Skeleton,
  Stack,
  Tabs,
  Text,
  Title
} from '@mantine/core';
import {
  IconListDetails,
  IconMessageCircle,
  IconShoppingCart
} from '@tabler/icons-react';
import { useEffect, useMemo, useState } from 'react';
import { Assistant } from './Assistant';
import {
  API,
  errorMessage,
  type Result,
  type Run,
  useAssistantStatus,
  useCanViewSuppliers,
  useChat,
  useRuns
} from './api';
import {
  ForecastingIsOff,
  formatPrice,
  formatQuantity,
  PartLink,
  Recommendation,
  RunButton,
  RunProgress,
  RunStatus
} from './components';
import { PartForecast } from './PartForecast';
import { PurchasingReport } from './PurchasingReport';

function ResultsTable({
  context,
  run,
  showSuppliers
}: {
  context: InvenTreePluginContext;
  run: Run;
  showSuppliers: boolean;
}) {
  const [selected, setSelected] = useState<Result | null>(null);
  // The query string of a link to this page, e.g. "?needs_ordering=true"
  const [query] = useState(() => new URLSearchParams(window.location.search));
  // Filters are remembered per table name: a link must not replace the filters
  // which the user has chosen on the page itself.
  const tableName =
    query.size > 0 ? 'ai-inventory-results-link' : 'ai-inventory-results';
  const table = useTable(tableName, {
    idAccessor: 'part_id',
    initialFilters: []
  });

  const columns = useMemo<TableColumn<Result>[]>(
    () => [
      {
        accessor: 'part_name',
        title: 'Part',
        sortable: true,
        switchable: false,
        render: (result) => <PartLink context={context} part={result} />
      },
      { accessor: 'part_ipn', title: 'IPN' },
      {
        accessor: 'in_stock',
        title: 'In stock',
        sortable: true,
        render: (result) =>
          formatQuantity(context, result.in_stock, result.units)
      },
      {
        accessor: 'minimum_stock',
        title: 'Minimum',
        sortable: true,
        render: (result) =>
          formatQuantity(context, result.minimum_stock, result.units)
      },
      {
        accessor: 'average_daily_usage',
        title: 'Daily usage',
        sortable: true,
        render: (result) => formatQuantity(context, result.average_daily_usage)
      },
      {
        accessor: 'days_until_stockout',
        title: 'Days until stockout',
        sortable: true,
        render: (result) => (
          <Text
            size='sm'
            fw={result.stockout_risk ? 700 : undefined}
            c={result.stockout_risk ? 'red' : undefined}
          >
            {formatQuantity(context, result.days_until_stockout)}
          </Text>
        )
      },
      {
        accessor: 'recommended_order_quantity',
        title: 'Recommendation',
        sortable: true,
        render: (result) => <Recommendation context={context} result={result} />
      },
      {
        accessor: 'order_by_date',
        title: 'Order or build by',
        sortable: true,
        render: (result) => result.order_by_date ?? '-'
      },
      {
        accessor: 'suggested_supplier_name',
        title: 'Suggested supplier',
        hidden: !showSuppliers,
        render: (result) => result.suggested_supplier_name ?? '-'
      },
      {
        accessor: 'total_price',
        title: 'Total price',
        hidden: !showSuppliers,
        render: (result) =>
          formatPrice(context, result.total_price, result.currency)
      }
    ],
    [context, showSuppliers]
  );

  const filters = useMemo<TableFilter[]>(
    () => [
      {
        name: 'needs_ordering',
        label: 'Needs ordering',
        description: 'Parts which should be purchased now',
        type: 'boolean'
      },
      {
        name: 'needs_building',
        label: 'Needs building',
        description: 'Parts which should be built now',
        type: 'boolean'
      },
      {
        name: 'stockout_risk',
        label: 'Stockout risk',
        description: 'Parts which are forecast to run out',
        type: 'boolean'
      },
      {
        name: 'supplier',
        label: 'Supplier',
        description: 'Suggested supplier',
        type: 'api',
        active: showSuppliers,
        apiUrl: apiUrl(ApiEndpoints.company_list),
        apiFilter: { is_supplier: true },
        model: ModelType.company,
        modelRenderer: (company: { name: string }) => company.name
      }
    ],
    [showSuppliers]
  );

  // InvenTree does not pass URL parameters to tables inside plugins, so they
  // are turned into normal table filters, which the user can see and remove.
  const { setActiveFilters } = table.filterSet;

  useEffect(() => {
    if (query.size > 0) {
      setActiveFilters(
        filters
          .filter(({ name, type }) => type === 'boolean' && query.has(name))
          .map((filter) => {
            const value = query.get(filter.name) === 'true';
            return {
              ...filter,
              value: String(value),
              displayValue: value ? 'Yes' : 'No'
            };
          })
      );
    }
  }, [query, filters, setActiveFilters]);

  return (
    <>
      <InvenTreeTable
        url={`${API}/analysis-runs/${run.id}/results/`}
        tableState={table}
        columns={columns}
        context={context}
        props={{
          enableSearch: true,
          enableFilters: true,
          enablePagination: true,
          enableDownload: false,
          enableColumnCaching: false,
          tableFilters: filters,
          noRecordsText: 'No parts found',
          onRowClick: (result: Result) => setSelected(result)
        }}
      />
      <Drawer
        opened={selected !== null}
        onClose={() => setSelected(null)}
        position='right'
        size='lg'
        title={<Text fw={600}>{selected?.part_name}</Text>}
      >
        {selected && (
          <PartForecast
            context={context}
            run={run}
            result={selected}
            showSuppliers={showSuppliers}
          />
        )}
      </Drawer>
    </>
  );
}

function InventoryAssistantPage({
  context
}: {
  context: InvenTreePluginContext;
}) {
  const runs = useRuns(context);
  const showSuppliers = useCanViewSuppliers(context);
  const assistant = useAssistantStatus(context);
  const chat = useChat(context, assistant?.timeout);
  const { latest, completed } = runs;
  const forecasting = completed?.configuration.forecasting_enabled;

  return (
    <Stack gap='md'>
      <Paper p='md' shadow='xs'>
        <Stack gap='sm'>
          <Group justify='space-between'>
            <Stack gap={4}>
              <Title order={3}>AI Inventory Assistant</Title>
              {latest && <RunStatus run={latest} />}
            </Stack>
            <RunButton
              context={context}
              disabled={runs.active && !runs.stalled}
            />
          </Group>
          {latest && <RunProgress run={latest} stalled={runs.stalled} />}
          {latest && completed && latest.id !== completed.id && (
            <Text size='sm' c='dimmed'>
              Showing the results of {completed.completed_at}.
            </Text>
          )}
        </Stack>
      </Paper>
      {runs.error && <Alert color='red'>{errorMessage(runs.error)}</Alert>}
      {runs.isLoading && <Skeleton height={300} />}
      {!runs.isLoading && !runs.error && !completed && (
        <Alert color='blue'>
          There are no results yet. Select "Run analysis now" to analyse all
          parts.
        </Alert>
      )}
      {completed && !forecasting && <ForecastingIsOff context={context} />}
      {completed && (
        <Paper p='md' shadow='xs'>
          <Tabs defaultValue='results' keepMounted={false}>
            <Tabs.List mb='md'>
              <Tabs.Tab
                value='results'
                leftSection={<IconListDetails size={16} />}
              >
                Results
              </Tabs.Tab>
              {showSuppliers && forecasting && (
                <Tabs.Tab
                  value='report'
                  leftSection={<IconShoppingCart size={16} />}
                >
                  Purchasing report
                </Tabs.Tab>
              )}
              {assistant?.enabled && (
                <Tabs.Tab
                  value='assistant'
                  leftSection={<IconMessageCircle size={16} />}
                >
                  Assistant
                </Tabs.Tab>
              )}
            </Tabs.List>
            <Tabs.Panel value='results'>
              <ResultsTable
                context={context}
                run={completed}
                showSuppliers={showSuppliers}
              />
            </Tabs.Panel>
            {showSuppliers && forecasting && (
              <Tabs.Panel value='report'>
                <PurchasingReport context={context} runId={completed.id} />
              </Tabs.Panel>
            )}
            {assistant?.enabled && (
              <Tabs.Panel value='assistant'>
                <Assistant context={context} status={assistant} chat={chat} />
              </Tabs.Panel>
            )}
          </Tabs>
        </Paper>
      )}
    </Stack>
  );
}

/** Called by InvenTree to render the page. */
export function renderPage(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InventoryAssistantPage context={context} />;
}
