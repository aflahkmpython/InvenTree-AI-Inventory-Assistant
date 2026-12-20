import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { renderDashboardItem } from './Dashboard';
import {
  ApiError,
  makeContext,
  renderWith,
  run,
  runList
} from './test/context';

const PAGE = '/plugin/ai-inventory-assistant/analysis';

/** The API, with the given latest run and latest completed run. */
function runs(latest?: ReturnType<typeof run>, completed = latest) {
  return {
    'analysis-runs/': (params?: Record<string, unknown>) =>
      params?.status === 'completed'
        ? runList(...(completed ? [completed] : []))
        : runList(...(latest ? [latest] : []))
  };
}

describe('Dashboard item', () => {
  it('shows the counts of the latest completed run', async () => {
    const { context } = makeContext(runs(run()));
    renderWith(renderDashboardItem(context));

    for (const [label, value] of [
      ['Need ordering', '5'],
      ['Need building', '2'],
      ['Stockout risk', '3']
    ]) {
      const button = (await screen.findByText(label)).closest('button');
      expect(button).not.toBeNull();
      expect(
        within(button as HTMLElement).getByText(value)
      ).toBeInTheDocument();
    }
    expect(screen.getByText('completed')).toBeInTheDocument();
  });

  it('opens the page with the filter of a count', async () => {
    const { context } = makeContext(runs(run()));
    renderWith(renderDashboardItem(context));

    await userEvent.click(await screen.findByText('Need ordering'));
    expect(context.navigate).toHaveBeenCalledWith(
      `${PAGE}?needs_ordering=true`
    );
    await userEvent.click(screen.getByText('Stockout risk'));
    expect(context.navigate).toHaveBeenCalledWith(`${PAGE}?stockout_risk=true`);
  });

  it('says so if no analysis has been run', async () => {
    const { context } = makeContext(runs());
    renderWith(renderDashboardItem(context));
    expect(
      await screen.findByText('No analysis has been run yet.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Need ordering')).not.toBeInTheDocument();
  });

  it('explains that forecasting was off', async () => {
    const { context } = makeContext(
      runs(run({ configuration: { forecasting_enabled: false } }))
    );
    renderWith(renderDashboardItem(context));
    expect(await screen.findByText(/Forecasting was off/)).toBeInTheDocument();
    expect(
      screen.getByText(/An administrator can turn it on/)
    ).toBeInTheDocument();
    expect(screen.queryByText('Need ordering')).not.toBeInTheDocument();
  });

  it('shows a run in progress, and the results of the previous one', async () => {
    const { context } = makeContext(
      runs(run({ id: 8, status: 'running', completed_at: null }), run())
    );
    renderWith(renderDashboardItem(context));

    expect(await screen.findByText('Analysing parts...')).toBeInTheDocument();
    expect(await screen.findByText('Need ordering')).toBeInTheDocument();
    // Another run cannot be started meanwhile
    expect(
      screen.getByRole('button', { name: 'Run analysis now' })
    ).toBeDisabled();
  });

  it('shows why the latest run failed', async () => {
    const { context } = makeContext(
      runs(
        run({
          id: 8,
          status: 'failed',
          error_message: 'The analysis could not be started'
        }),
        run()
      )
    );
    renderWith(renderDashboardItem(context));
    expect(
      await screen.findByText('The latest analysis failed')
    ).toBeInTheDocument();
    expect(
      screen.getByText('The analysis could not be started')
    ).toBeInTheDocument();
  });

  it('starts a run', async () => {
    const { context, api } = makeContext({
      ...runs(run()),
      'post analysis-runs/': run({ id: 8 })
    });
    renderWith(renderDashboardItem(context));

    const button = await screen.findByRole('button', {
      name: 'Run analysis now'
    });
    await waitFor(() => expect(button).toBeEnabled());
    await userEvent.click(button);
    expect(api.post).toHaveBeenCalledWith(
      '/plugin/ai-inventory-assistant/api/v1/analysis-runs/',
      {}
    );
    // The runs are fetched again
    await waitFor(() =>
      expect(
        api.get.mock.calls.filter(([url]) => url.endsWith('analysis-runs/'))
          .length
      ).toBeGreaterThan(2)
    );
  });

  it('shows an error of the API', async () => {
    const { context } = makeContext({
      'analysis-runs/': () => {
        throw new ApiError(
          403,
          'You do not have permission to perform this action.'
        );
      }
    });
    renderWith(renderDashboardItem(context));
    expect(
      await screen.findByText(
        'You do not have permission to perform this action.',
        undefined,
        { timeout: 3000 }
      )
    ).toBeInTheDocument();
  });
});
