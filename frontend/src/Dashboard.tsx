import {
  checkPluginVersion,
  type InvenTreePluginContext,
  navigateToLink
} from '@inventreedb/ui';
import {
  Alert,
  Group,
  SimpleGrid,
  Skeleton,
  Stack,
  Text,
  UnstyledButton
} from '@mantine/core';

import { errorMessage, PAGE, useRuns } from './api';
import {
  ForecastingIsOff,
  PageLink,
  RunButton,
  RunProgress,
  RunStatus
} from './components';

function Count({
  context,
  label,
  filter,
  value
}: {
  context: InvenTreePluginContext;
  label: string;
  filter: string;
  value: number;
}) {
  return (
    <UnstyledButton
      onClick={(event) =>
        navigateToLink(`${PAGE}?${filter}=true`, context.navigate, event)
      }
    >
      <Text size='xl' fw={700} lh={1.1}>
        {value}
      </Text>
      <Text size='xs' c='dimmed'>
        {label}
      </Text>
    </UnstyledButton>
  );
}

function InventoryAssistant({ context }: { context: InvenTreePluginContext }) {
  const runs = useRuns(context);
  const { latest, completed } = runs;

  return (
    <Stack gap='xs'>
      <Group justify='space-between' wrap='nowrap'>
        <PageLink context={context} url={PAGE}>
          <Text fw={600} span>
            Inventory Assistant
          </Text>
        </PageLink>
        <RunButton context={context} disabled={runs.active && !runs.stalled} />
      </Group>
      {runs.error && (
        <Alert color='red' p='xs'>
          {errorMessage(runs.error)}
        </Alert>
      )}
      {runs.isLoading && <Skeleton height={60} />}
      {!runs.isLoading && !runs.error && !latest && (
        <Text size='sm' c='dimmed'>
          No analysis has been run yet.
        </Text>
      )}
      {latest && <RunStatus run={latest} />}
      {latest && latest.status !== 'completed' && (
        <RunProgress run={latest} stalled={runs.stalled} />
      )}
      {completed &&
        (completed.configuration.forecasting_enabled ? (
          <SimpleGrid cols={3}>
            <Count
              context={context}
              label='Need ordering'
              filter='needs_ordering'
              value={completed.summary.needs_ordering ?? 0}
            />
            <Count
              context={context}
              label='Need building'
              filter='needs_building'
              value={completed.summary.needs_building ?? 0}
            />
            <Count
              context={context}
              label='Stockout risk'
              filter='stockout_risk'
              value={completed.summary.stockout_risk ?? 0}
            />
          </SimpleGrid>
        ) : (
          <ForecastingIsOff context={context} />
        ))}
    </Stack>
  );
}

/** Called by InvenTree to render the dashboard item. */
export function renderDashboardItem(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  return <InventoryAssistant context={context} />;
}
