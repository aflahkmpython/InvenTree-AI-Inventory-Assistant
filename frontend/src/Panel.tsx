import {
  checkPluginVersion,
  type InvenTreePluginContext
} from '@inventreedb/ui';
import { Alert, Group, Skeleton, Stack, Text } from '@mantine/core';

import { errorMessage, PAGE, useCanViewSuppliers, usePartResult } from './api';
import { PageLink } from './components';
import { PartForecast } from './PartForecast';

function PartPanel({
  context,
  partId
}: {
  context: InvenTreePluginContext;
  partId: number | string;
}) {
  const showSuppliers = useCanViewSuppliers(context);
  const query = usePartResult(context, partId);

  if (query.error) {
    return <Alert color='red'>{errorMessage(query.error)}</Alert>;
  }
  // Data of the previous part is kept while another is loaded
  if (!query.data || query.isPlaceholderData) return <Skeleton height={200} />;

  const { run, result } = query.data;

  return (
    <Stack gap='md'>
      <Group justify='space-between'>
        <Text size='sm' c='dimmed'>
          {run
            ? `Analysis of ${run.completed_at ?? run.created_at}`
            : 'This part has not been analysed yet. Inactive and virtual parts are not included in an analysis.'}
        </Text>
        <PageLink context={context} url={PAGE}>
          Open Inventory Assistant
        </PageLink>
      </Group>
      {run && result && (
        <PartForecast
          context={context}
          run={run}
          result={result}
          showSuppliers={showSuppliers}
        />
      )}
    </Stack>
  );
}

/** Called by InvenTree to render the panel of a part. */
export function renderPanel(context: InvenTreePluginContext) {
  checkPluginVersion(context);
  if (!context.id) return <Skeleton height={200} />;
  return <PartPanel context={context} partId={context.id} />;
}
