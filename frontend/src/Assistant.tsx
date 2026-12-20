import type { InvenTreePluginContext } from '@inventreedb/ui';
import {
  Accordion,
  Alert,
  Badge,
  Button,
  Code,
  Group,
  Loader,
  Paper,
  ScrollArea,
  Stack,
  Table,
  Text,
  Textarea
} from '@mantine/core';
import { IconInfoCircle, IconSend, IconTrash } from '@tabler/icons-react';
import { useEffect, useRef, useState } from 'react';

import type { AssistantStatus, Chat, ChatMessage, Source } from './api';
import { PartLink } from './components';

const EXAMPLES = [
  'What should I order this week?',
  'Which parts will run out first?',
  'Which parts are low on stock?',
  'What did the latest analysis find?'
];
const MAX_LENGTH = 2000;
const CAUTION =
  'The assistant can only read data. Its answers may contain mistakes, so check the data below each answer.';

/** Show a name such as 'days_until_stockout' as text. */
function title(name: string): string {
  const text = name.replaceAll('_', ' ').replace('ipn', 'IPN');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function show(value: unknown): string {
  if (value === null || value === undefined) return '-';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return String(value);
}

/** The data which the assistant received, exactly as it was sent to the model. */
function SourceData({
  context,
  source
}: {
  context: InvenTreePluginContext;
  source: Source;
}) {
  if (source.error !== null || source.data === null) {
    return <Text size='sm'>{source.error}</Text>;
  }
  const { parts, ...other } = source.data;
  const columns = [
    ...new Set((parts ?? []).flatMap((part) => Object.keys(part)))
  ].filter((column) => column !== 'part_id');

  return (
    <Stack gap='xs'>
      {parts && parts.length > 0 && (
        <ScrollArea>
          <Table striped fz='xs' style={{ whiteSpace: 'nowrap' }}>
            <Table.Thead>
              <Table.Tr>
                {columns.map((column) => (
                  <Table.Th key={column}>{title(column)}</Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {parts.map((part) => (
                <Table.Tr key={String(part.part_id)}>
                  {columns.map((column) => (
                    <Table.Td key={column}>
                      {column === 'part_name' ? (
                        <PartLink
                          context={context}
                          part={part as { part_id: number; part_name: string }}
                        />
                      ) : (
                        show(part[column])
                      )}
                    </Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      )}
      <Code block fz='xs'>
        {JSON.stringify(other, null, 1)
          .replace(/[{}[\]",]/g, '')
          .replace(/^\s*\n/gm, '')
          .trimEnd()}
      </Code>
    </Stack>
  );
}

function describe({ label, arguments: values, data }: Source): string {
  const details = Object.entries(values).map(
    ([name, value]) => `${title(name).toLowerCase()}: ${value}`
  );
  if (data?.run) details.push(`run ${data.run.id} of ${data.run.date}`);
  if (data?.total !== undefined) details.push(`${data.total} found`);
  return details.length > 0 ? `${label} (${details.join(', ')})` : label;
}

/** A note if the answer does not name all parts, as models may leave some of them out. */
function leftOut({ data, parts_named: named }: Source): string | null {
  const total = data?.total ?? 0;
  // Nothing is left out of an answer such as a total price, which names no parts
  return named && named < total
    ? `The answer names ${named} of these ${total} parts`
    : null;
}

function Sources({
  context,
  sources
}: {
  context: InvenTreePluginContext;
  sources: Source[];
}) {
  if (sources.length === 0) {
    return (
      <Badge color='yellow' variant='light' tt='none'>
        No inventory data was used for this answer
      </Badge>
    );
  }
  return (
    <Stack gap={4}>
      <Text size='xs' c='dimmed'>
        Data used for this answer:
      </Text>
      <Accordion variant='contained' multiple chevronPosition='left'>
        {sources.map((source, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: the list does not change
          <Accordion.Item key={index} value={String(index)}>
            <Accordion.Control>
              <Group gap='xs'>
                <Text size='xs'>{describe(source)}</Text>
                {(source.error !== null || leftOut(source)) && (
                  <Badge size='xs' color='yellow' tt='none'>
                    {source.error !== null ? 'No data' : leftOut(source)}
                  </Badge>
                )}
              </Group>
            </Accordion.Control>
            <Accordion.Panel>
              <SourceData context={context} source={source} />
            </Accordion.Panel>
          </Accordion.Item>
        ))}
      </Accordion>
    </Stack>
  );
}

function Message({
  context,
  message
}: {
  context: InvenTreePluginContext;
  message: ChatMessage;
}) {
  if (message.role === 'error') {
    return (
      <Alert color='red' p='xs' title='No answer'>
        {message.content}
      </Alert>
    );
  }
  if (message.role === 'user') {
    return (
      <Paper
        p='sm'
        maw='80%'
        bg='var(--mantine-primary-color-light)'
        style={{ alignSelf: 'flex-end' }}
      >
        <Text size='sm' style={{ whiteSpace: 'pre-wrap' }}>
          {message.content}
        </Text>
      </Paper>
    );
  }
  return (
    <Paper p='sm' withBorder>
      <Stack gap='sm'>
        {/* Only ever shown as text, so that a model cannot add links or images */}
        <Text
          size='sm'
          c={message.withheld ? 'dimmed' : undefined}
          style={{ whiteSpace: 'pre-wrap' }}
        >
          {message.answer}
        </Text>
        <Sources context={context} sources={message.sources} />
      </Stack>
    </Paper>
  );
}

function PrivacyNotice({ status }: { status: AssistantStatus }) {
  if (status.external) {
    return (
      <Alert color='yellow' p='xs' icon={<IconInfoCircle />}>
        Your questions, and the inventory data needed to answer them, are sent
        to {status.provider}. {CAUTION}
      </Alert>
    );
  }
  return (
    <Text size='xs' c='dimmed'>
      Questions and data are only sent to the {status.provider} server of this
      InvenTree installation. {CAUTION}
    </Text>
  );
}

export function Assistant({
  context,
  status,
  chat
}: {
  context: InvenTreePluginContext;
  status: AssistantStatus;
  chat: Chat;
}) {
  const [question, setQuestion] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const { messages, isPending } = chat;
  const remaining = status.messages_remaining ?? 0;
  const disabled = isPending || remaining <= 0;

  // biome-ignore lint/correctness/useExhaustiveDependencies: scrolls to each new message
  useEffect(() => {
    if (messages.length > 0) end.current?.scrollIntoView({ block: 'nearest' });
  }, [messages.length, isPending]);

  if (!status.ready) {
    return (
      <Alert color='yellow' icon={<IconInfoCircle />}>
        The assistant is not ready. {status.problem}.
      </Alert>
    );
  }

  const ask = (text: string) => {
    if (disabled || !text.trim()) return;
    chat.ask(text.trim());
    setQuestion('');
  };

  return (
    <Stack gap='md'>
      <PrivacyNotice status={status} />
      {messages.length === 0 && (
        <Group gap='xs'>
          {EXAMPLES.map((example) => (
            <Button
              key={example}
              size='xs'
              variant='light'
              disabled={disabled}
              onClick={() => ask(example)}
            >
              {example}
            </Button>
          ))}
        </Group>
      )}
      <Stack gap='sm' role='log' aria-label='Conversation'>
        {messages.map((message, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: messages are only added
          <Message key={index} context={context} message={message} />
        ))}
        {isPending && (
          <Group gap='xs'>
            <Loader size='xs' />
            <Text size='sm' c='dimmed'>
              Looking at the inventory data...
            </Text>
          </Group>
        )}
        <div ref={end} />
      </Stack>
      <Textarea
        aria-label='Question'
        placeholder='Ask about stock, forecasts or purchasing'
        autosize
        minRows={2}
        maxRows={6}
        maxLength={MAX_LENGTH}
        value={question}
        onChange={(event) => setQuestion(event.currentTarget.value)}
        onKeyDown={(event) => {
          // Enter also completes a word of an input method, e.g. for Chinese
          if (
            event.key === 'Enter' &&
            !event.shiftKey &&
            !event.nativeEvent.isComposing
          ) {
            event.preventDefault();
            ask(question);
          }
        }}
      />
      <Group justify='space-between'>
        <Text size='xs' c='dimmed'>
          {remaining > 0
            ? `${remaining} questions left today`
            : 'You have reached the limit of questions for today'}
        </Text>
        <Group gap='xs'>
          {messages.length > 0 && (
            <Button
              size='xs'
              variant='default'
              leftSection={<IconTrash size={16} />}
              disabled={isPending}
              onClick={chat.clear}
            >
              New conversation
            </Button>
          )}
          <Button
            size='xs'
            leftSection={<IconSend size={16} />}
            disabled={disabled || !question.trim()}
            onClick={() => ask(question)}
          >
            Ask
          </Button>
        </Group>
      </Group>
    </Stack>
  );
}
