import {
  formatCurrencyValue,
  getBaseUrl,
  getDetailUrl,
  type InvenTreePluginContext,
  ModelType,
  navigateToLink
} from '@inventreedb/ui';
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Group,
  Progress,
  Stack,
  Text
} from '@mantine/core';
import { IconInfoCircle, IconPlayerPlay } from '@tabler/icons-react';

import { type Result, type Run, useStartRun } from './api';

/** The locale as used by the browser, which does not accept names such as 'zh_Hans'. */
function browserLocale(context: InvenTreePluginContext): string | undefined {
  try {
    return Intl.getCanonicalLocales(context.locale.replace('_', '-'))[0];
  } catch {
    return undefined;
  }
}

export function formatQuantity(
  context: InvenTreePluginContext,
  value: string | number | null | undefined,
  units?: string
): string {
  if (value === null || value === undefined) return '-';
  const text = Number(value).toLocaleString(browserLocale(context), {
    maximumFractionDigits: 3
  });
  return units ? `${text} ${units}` : text;
}

export function formatPrice(
  context: InvenTreePluginContext,
  value: string | null,
  currency: string | null
): string {
  if (value === null || currency === null) return '-';
  return String(
    formatCurrencyValue(value, {
      currency,
      minDigits: 2,
      digits: 6,
      locale: browserLocale(context)
    })
  );
}

/** A link to a page of InvenTree, which can also be opened in a new tab. */
export function PageLink({
  context,
  url,
  children
}: {
  context: InvenTreePluginContext;
  url: string;
  children: React.ReactNode;
}) {
  return (
    <Anchor
      size='sm'
      href={`/${getBaseUrl()}${url}`}
      onClick={(event) => {
        // Not also a click on the row of a table
        event.stopPropagation();
        navigateToLink(url, context.navigate, event);
      }}
    >
      {children}
    </Anchor>
  );
}

export function PartLink({
  context,
  part
}: {
  context: InvenTreePluginContext;
  part: { part_id: number; part_name: string };
}) {
  return (
    <PageLink
      context={context}
      url={getDetailUrl(ModelType.part, part.part_id)}
    >
      {part.part_name}
    </PageLink>
  );
}

const RUN_COLORS = {
  pending: 'gray',
  running: 'blue',
  completed: 'green',
  failed: 'red'
};

export function RunStatus({ run }: { run: Run }) {
  return (
    <Group gap='xs'>
      <Badge color={RUN_COLORS[run.status]}>{run.status}</Badge>
      <Text size='sm' c='dimmed'>
        {run.completed_at ?? run.created_at}
        {run.scheduled && ' (scheduled)'}
      </Text>
    </Group>
  );
}

export function RunButton({
  context,
  disabled
}: {
  context: InvenTreePluginContext;
  disabled: boolean;
}) {
  const start = useStartRun(context);

  return (
    <Button
      size='xs'
      leftSection={<IconPlayerPlay size={16} />}
      loading={start.isPending}
      disabled={disabled}
      onClick={() => start.mutate()}
    >
      Run analysis now
    </Button>
  );
}

/** The progress of a run, or the reason that it failed. */
export function RunProgress({ run, stalled }: { run: Run; stalled: boolean }) {
  if (run.status === 'failed') {
    return (
      <Alert color='red' p='xs' title='The latest analysis failed'>
        {run.error_message}
      </Alert>
    );
  }
  if (run.status === 'completed') return null;

  return (
    <Stack gap={4}>
      {/* InvenTree does not know how much of a task is complete */}
      <Progress value={100} animated aria-label='Analysis in progress' />
      <Text size='xs' c='dimmed'>
        {stalled
          ? 'This is taking longer than expected. Check that the InvenTree background worker is running.'
          : run.status === 'pending'
            ? 'Waiting for the background worker...'
            : 'Analysing parts...'}
      </Text>
    </Stack>
  );
}

export function ForecastingIsOff({
  context
}: {
  context: InvenTreePluginContext;
}) {
  return (
    <Alert color='yellow' p='xs' icon={<IconInfoCircle />}>
      Forecasting was off for this analysis, so there are no forecasts or
      recommendations.{' '}
      {context.user.isSuperuser()
        ? 'Turn on "Forecasting enabled" in the settings of this plugin, then run it again.'
        : 'An administrator can turn it on in the settings of this plugin.'}
    </Alert>
  );
}

/** What to do about a part, with an urgent color only if it is due now. */
export function Recommendation({
  context,
  result
}: {
  context: InvenTreePluginContext;
  result: Result;
}) {
  if (!result.recommended_action) {
    return (
      <Text size='sm' c='dimmed'>
        -
      </Text>
    );
  }
  const due = result.needs_ordering || result.needs_building;
  const action = result.recommended_action === 'build' ? 'Build' : 'Order';
  const quantity = formatQuantity(
    context,
    result.recommended_order_quantity,
    result.units
  );

  return (
    <Badge color={due ? 'orange' : 'gray'} tt='none'>
      {action} {quantity} {due ? 'now' : 'later'}
    </Badge>
  );
}
