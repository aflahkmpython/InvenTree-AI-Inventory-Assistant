import {
  getDetailUrl,
  type InvenTreePluginContext,
  ModelType
} from '@inventreedb/ui';
import {
  Alert,
  Badge,
  Group,
  Paper,
  SimpleGrid,
  Stack,
  Text
} from '@mantine/core';

import type { Result, Run } from './api';
import {
  ForecastingIsOff,
  formatPrice,
  formatQuantity,
  PageLink,
  Recommendation
} from './components';
import { StockChart } from './StockChart';

function Detail({
  label,
  children
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <Stack gap={0}>
      <Text size='xs' c='dimmed'>
        {label}
      </Text>
      <Text size='sm' component='div'>
        {children}
      </Text>
    </Stack>
  );
}

/** The forecast, recommendation and suggested supplier of a part. */
export function PartForecast({
  context,
  run,
  result,
  showSuppliers
}: {
  context: InvenTreePluginContext;
  run: Run;
  result: Result;
  showSuppliers: boolean;
}) {
  const quantity = (value: string | number | null) =>
    formatQuantity(context, value, result.units);
  const build = result.recommended_action === 'build';
  const daily = Number(result.average_daily_usage ?? 0);

  return (
    <Stack gap='md'>
      {!run.configuration.forecasting_enabled && (
        <ForecastingIsOff context={context} />
      )}
      <Group gap='xs'>
        {result.stockout_risk && <Badge color='red'>Stockout risk</Badge>}
        {result.low_stock && <Badge color='yellow'>Low stock</Badge>}
        {result.recommended_action && (
          <Recommendation context={context} result={result} />
        )}
        {run.configuration.forecasting_enabled &&
          !result.recommended_action && (
            <Badge color='green'>Nothing to order</Badge>
          )}
      </Group>

      <SimpleGrid cols={{ base: 2, sm: 4 }} spacing='md'>
        <Detail label='In stock'>{quantity(result.in_stock)}</Detail>
        <Detail label='Minimum stock'>{quantity(result.minimum_stock)}</Detail>
        <Detail label='On order'>{quantity(result.incoming_quantity)}</Detail>
        {result.incoming_build_quantity !== null && (
          <Detail label='Being built'>
            {quantity(result.incoming_build_quantity)}
          </Detail>
        )}
        {result.average_daily_usage !== null && (
          <>
            <Detail label='Average daily usage'>{quantity(daily)}</Detail>
            <Detail label='Runs out in'>
              {result.days_until_stockout === null
                ? 'No recorded usage'
                : `${formatQuantity(context, result.days_until_stockout)} days`}
            </Detail>
            <Detail label={build ? 'Build by' : 'Order by'}>
              {result.order_by_date ?? '-'}
            </Detail>
          </>
        )}
      </SimpleGrid>

      {result.average_daily_usage !== null && (
        <Stack gap={4}>
          <StockChart
            start={(run.completed_at ?? run.created_at).slice(0, 10)}
            horizon={run.configuration.horizon_days ?? 30}
            stock={Number(result.in_stock)}
            minimum={Number(result.minimum_stock)}
            daily={daily}
            orderBy={result.order_by_date}
            orderLabel={build ? 'Build by' : 'Order by'}
            format={(value) => formatQuantity(context, value)}
          />
          <Text size='xs' c='dimmed'>
            The forecast does not include stock which is on order or being
            built. The recommendation does.
          </Text>
        </Stack>
      )}

      {showSuppliers && result.recommended_action === 'purchase' && (
        <Supplier context={context} result={result} />
      )}
    </Stack>
  );
}

function Supplier({
  context,
  result
}: {
  context: InvenTreePluginContext;
  result: Result;
}) {
  if (result.suggested_supplier_id === null) {
    return (
      <Alert color='yellow' p='xs' title='No suggested supplier'>
        This part has no active supplier parts.
      </Alert>
    );
  }
  const price = (value: string | null) =>
    formatPrice(context, value, result.currency);

  return (
    <Paper withBorder p='sm'>
      <Text fw={600} size='sm' mb='xs'>
        Suggested supplier
      </Text>
      <SimpleGrid cols={{ base: 2, sm: 4 }} spacing='md'>
        <Detail label='Supplier'>
          <PageLink
            context={context}
            url={getDetailUrl(ModelType.company, result.suggested_supplier_id)}
          >
            {result.suggested_supplier_name}
          </PageLink>
        </Detail>
        <Detail label='SKU'>{result.suggested_supplier_part_sku}</Detail>
        <Detail label='Unit price'>{price(result.unit_price)}</Detail>
        <Detail label='Total price'>{price(result.total_price)}</Detail>
      </SimpleGrid>
      {result.currency_conversion_failed && (
        <Text size='xs' c='dimmed' mt='xs'>
          The price of a supplier could not be converted to the default
          currency, so this may not be the cheapest.
        </Text>
      )}
    </Paper>
  );
}
