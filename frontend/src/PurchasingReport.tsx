import type { InvenTreePluginContext } from '@inventreedb/ui';
import {
  Alert,
  Button,
  Group,
  Paper,
  Skeleton,
  Stack,
  Table,
  Text
} from '@mantine/core';
import { IconDownload } from '@tabler/icons-react';
import { useState } from 'react';

import {
  downloadReport,
  errorMessage,
  type ReportTotal,
  useReport
} from './api';
import { formatPrice, formatQuantity, PartLink } from './components';

function Total({
  context,
  label,
  total,
  currency
}: {
  context: InvenTreePluginContext;
  label: string;
  total: ReportTotal;
  currency: string;
}) {
  const missing = total.lines_not_in_total;

  return (
    <Stack gap={0} align='flex-end'>
      <Text fw={600}>
        {label}: {formatPrice(context, total.total, currency)}
      </Text>
      {missing > 0 && (
        <Text size='xs' c='dimmed'>
          Does not include {missing} {missing === 1 ? 'line' : 'lines'} without
          a usable price
        </Text>
      )}
      {total.currency_conversion_failed && (
        <Text size='xs' c='dimmed'>
          A price could not be converted to {currency}
        </Text>
      )}
    </Stack>
  );
}

export function PurchasingReport({
  context,
  runId
}: {
  context: InvenTreePluginContext;
  runId: number;
}) {
  const [downloading, setDownloading] = useState(false);
  const { data: report, error } = useReport(context, runId);

  if (error) return <Alert color='red'>{errorMessage(error)}</Alert>;
  if (!report) return <Skeleton height={200} />;

  if (report.suppliers.length === 0) {
    return <Alert color='green'>No parts need ordering.</Alert>;
  }

  return (
    <Stack gap='md'>
      <Group justify='space-between'>
        <Button
          size='xs'
          variant='light'
          leftSection={<IconDownload size={16} />}
          loading={downloading}
          onClick={() => {
            setDownloading(true);
            downloadReport(context, runId).finally(() => setDownloading(false));
          }}
        >
          Download CSV
        </Button>
        <Total
          context={context}
          label='Grand total'
          total={report.grand_total}
          currency={report.currency}
        />
      </Group>
      {report.suppliers.map((supplier) => (
        <Paper withBorder p='sm' key={supplier.supplier_id ?? 'none'}>
          <Group justify='space-between' mb='xs' align='flex-start'>
            <Text fw={600}>{supplier.supplier_name}</Text>
            <Total
              context={context}
              label='Subtotal'
              total={supplier.subtotal}
              currency={report.currency}
            />
          </Group>
          <Table.ScrollContainer minWidth={700}>
            <Table striped>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Part</Table.Th>
                  <Table.Th>IPN</Table.Th>
                  <Table.Th>SKU</Table.Th>
                  <Table.Th ta='right'>Quantity</Table.Th>
                  <Table.Th ta='right'>Unit price</Table.Th>
                  <Table.Th ta='right'>Line total</Table.Th>
                  <Table.Th ta='right'>Order by</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {supplier.lines.map((line) => (
                  <Table.Tr key={line.part_id}>
                    <Table.Td>
                      <PartLink context={context} part={line} />
                    </Table.Td>
                    <Table.Td>{line.part_ipn || '-'}</Table.Td>
                    <Table.Td>{line.supplier_part_sku ?? '-'}</Table.Td>
                    <Table.Td ta='right'>
                      {formatQuantity(context, line.quantity, line.units)}
                    </Table.Td>
                    <Table.Td ta='right'>
                      {formatPrice(context, line.unit_price, line.currency)}
                    </Table.Td>
                    <Table.Td ta='right'>
                      {formatPrice(context, line.line_total, line.currency)}
                    </Table.Td>
                    <Table.Td ta='right'>{line.order_by_date ?? '-'}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Paper>
      ))}
    </Stack>
  );
}
