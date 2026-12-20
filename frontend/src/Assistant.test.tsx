import type { InvenTreePluginContext } from '@inventreedb/ui';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { Assistant } from './Assistant';
import { type AssistantStatus, type Source, useChat } from './api';
import { ApiError, makeContext, renderWith } from './test/context';

const CHAT = '/plugin/ai-inventory-assistant/api/v1/assistant/chat/';

const READY: AssistantStatus = {
  enabled: true,
  ready: true,
  problem: null,
  provider: 'Ollama',
  external: false,
  messages_remaining: 5,
  timeout: 60
};

const ORDER: Source = {
  tool: 'get_parts_to_order',
  label: 'Parts to order',
  arguments: { days_ahead: 7 },
  data: {
    run: { id: 7, date: '2026-12-01' },
    total: 2,
    parts: [
      {
        part_id: 1,
        part_name: 'Resistor',
        in_stock: '10',
        recommended_quantity: '39'
      },
      {
        part_id: 2,
        part_name: 'Capacitor',
        in_stock: '0',
        recommended_quantity: '50'
      }
    ]
  },
  error: null,
  parts_named: 1
};

function reply(answer: string, sources: Source[] = [ORDER], withheld = false) {
  return {
    answer,
    withheld,
    sources,
    provider: 'Ollama',
    messages_remaining: 4
  };
}

function Chat({
  context,
  status
}: {
  context: InvenTreePluginContext;
  status: AssistantStatus;
}) {
  const chat = useChat(context, status.timeout);
  return <Assistant context={context} status={status} chat={chat} />;
}

/** Render the assistant, which answers with the given replies in turn. */
function show(replies: unknown[], status: AssistantStatus = READY) {
  const answers = [...replies];
  const { context, api } = makeContext({
    'post assistant/chat/': () => {
      const next = answers.shift();
      if (next instanceof Error) throw next;
      return next;
    }
  });
  renderWith(<Chat context={context} status={status} />);
  return {
    context,
    api,
    sent: () => api.post.mock.calls.map((call) => call[1])
  };
}

async function ask(question: string) {
  const input = screen.getByRole('textbox', { name: 'Question' });
  await userEvent.type(input, `${question}{Enter}`);
}

describe('Assistant chat', () => {
  it('answers a question, and shows the data which was used', async () => {
    const { api } = show([reply('Order 39 of Resistor.')]);
    await ask('What should I order?');

    const log = screen.getByRole('log', { name: 'Conversation' });
    expect(
      await within(log).findByText('Order 39 of Resistor.')
    ).toBeInTheDocument();
    expect(within(log).getByText('What should I order?')).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith(
      CHAT,
      { messages: [{ role: 'user', content: 'What should I order?' }] },
      { timeout: 70000 }
    );

    // The source, with the parts which the answer leaves out
    expect(
      screen.getByText(
        'Parts to order (days ahead: 7, run 7 of 2026-12-01, 2 found)'
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText('The answer names 1 of these 2 parts')
    ).toBeInTheDocument();
    await userEvent.click(screen.getByText(/^Parts to order/));
    const table = await screen.findByRole('table');
    expect(within(table).getByText('Recommended quantity')).toBeInTheDocument();
    expect(within(table).getByText('Capacitor')).toBeInTheDocument();
    // The input is cleared for the next question
    expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('');
  });

  it('sends the earlier questions and answers, but not those which were withheld', async () => {
    const { sent } = show([
      reply('First answer.'),
      reply('Not shown.', [], true),
      reply('Third answer.')
    ]);
    await ask('First?');
    await screen.findByText('First answer.');
    await ask('Second?');
    await screen.findByText('Not shown.');
    await ask('Third?');
    await screen.findByText('Third answer.');

    expect(sent()[2]).toEqual({
      messages: [
        { role: 'user', content: 'First?' },
        { role: 'assistant', content: 'First answer.' },
        { role: 'user', content: 'Third?' }
      ]
    });
  });

  it('only sends the last five answers', async () => {
    const { sent } = show(
      Array.from({ length: 7 }, (_, index) => reply(`Answer ${index}.`))
    );
    for (let index = 0; index < 7; index++) {
      await ask(`Question ${index}?`);
      await screen.findByText(`Answer ${index}.`);
    }
    const last = sent()[6] as { messages: { content: string }[] };
    expect(last.messages).toHaveLength(11);
    expect(last.messages[0].content).toBe('Question 1?');
  });

  it('shows the answer as text, so that it cannot add links or markup', async () => {
    show([
      reply(
        '<a href="https://example.com">Click</a> <img src=x onerror=alert(1)>'
      )
    ]);
    await ask('Hi');
    expect(
      await screen.findByText(
        '<a href="https://example.com">Click</a> <img src=x onerror=alert(1)>'
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('link', { name: 'Click' })
    ).not.toBeInTheDocument();
    expect(document.querySelector('img')).toBeNull();
  });

  it('shows why there is no answer', async () => {
    show([
      new ApiError(429, 'You have reached the limit of 50 questions per day')
    ]);
    await ask('Hi');
    expect(await screen.findByText('No answer')).toBeInTheDocument();
    expect(
      screen.getByText('You have reached the limit of 50 questions per day')
    ).toBeInTheDocument();
  });

  it('marks a tool which found no data', async () => {
    show([
      reply('There is no data.', [
        {
          ...ORDER,
          data: null,
          error: 'There is no data: no analysis has been completed yet'
        }
      ])
    ]);
    await ask('What should I order?');
    expect(await screen.findByText('No data')).toBeInTheDocument();
  });

  it('marks an answer which used no data', async () => {
    show([reply('Hello.', [])]);
    await ask('Hi');
    expect(
      await screen.findByText('No inventory data was used for this answer')
    ).toBeInTheDocument();
  });

  it('asks an example question', async () => {
    const { sent } = show([reply('Resistor runs out first.')]);
    await userEvent.click(
      screen.getByRole('button', { name: 'Which parts will run out first?' })
    );
    expect(
      await screen.findByText('Resistor runs out first.')
    ).toBeInTheDocument();
    expect(sent()[0]).toEqual({
      messages: [{ role: 'user', content: 'Which parts will run out first?' }]
    });
    // The examples are only shown for a new conversation
    expect(
      screen.queryByRole('button', { name: 'Which parts will run out first?' })
    ).not.toBeInTheDocument();
  });

  it('does not send an empty question, or a new line', async () => {
    const { api } = show([reply('Answer.')]);
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled();
    await ask('   ');
    expect(api.post).not.toHaveBeenCalled();
    const input = screen.getByRole('textbox', { name: 'Question' });
    await userEvent.clear(input);
    await userEvent.type(input, 'Line one{Shift>}{Enter}{/Shift}line two');
    expect(input).toHaveValue('Line one\nline two');
    expect(api.post).not.toHaveBeenCalled();
  });

  it('starts a new conversation', async () => {
    const { sent } = show([reply('First answer.'), reply('Second answer.')]);
    await ask('First?');
    await screen.findByText('First answer.');
    await userEvent.click(
      screen.getByRole('button', { name: 'New conversation' })
    );
    expect(screen.queryByText('First answer.')).not.toBeInTheDocument();

    await ask('Second?');
    await screen.findByText('Second answer.');
    expect(sent()[1]).toEqual({
      messages: [{ role: 'user', content: 'Second?' }]
    });
  });

  it('waits for an answer before the next question', async () => {
    let answer: (value: unknown) => void = () => {};
    const { context, api } = makeContext({
      'post assistant/chat/': () =>
        new Promise((resolve) => {
          answer = resolve;
        })
    });
    renderWith(<Chat context={context} status={READY} />);

    await ask('First?');
    expect(
      await screen.findByText('Looking at the inventory data...')
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Question' })).toHaveValue('');
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Question' }),
      'Second?{Enter}'
    );
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled();
    expect(api.post).toHaveBeenCalledTimes(1);

    answer({ data: reply('Done.'), headers: {} });
    expect(await screen.findByText('Done.')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
    );
  });

  it('cannot be used once the daily limit is reached', async () => {
    show([], { ...READY, messages_remaining: 0 });
    expect(
      screen.getByText('You have reached the limit of questions for today')
    ).toBeInTheDocument();
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Question' }),
      'Hi'
    );
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled();
    for (const button of screen.getAllByRole('button', { name: /\?$/ })) {
      expect(button).toBeDisabled();
    }
  });

  it('says where questions are sent', async () => {
    show([], { ...READY, provider: 'Anthropic', external: true });
    expect(screen.getByText(/are sent to Anthropic/)).toBeInTheDocument();
  });

  it('explains why it is not ready', () => {
    show([], {
      ...READY,
      ready: false,
      problem: 'The OpenAI API key has not been entered in the plugin settings'
    });
    expect(
      screen.getByText(
        /The OpenAI API key has not been entered in the plugin settings/
      )
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('textbox', { name: 'Question' })
    ).not.toBeInTheDocument();
  });
});
