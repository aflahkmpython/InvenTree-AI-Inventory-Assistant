import { Box, Group, Paper, Text } from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import { useState } from 'react';

const HEIGHT = 200;
const MARGIN = { top: 18, right: 12, bottom: 24, left: 48 };
const LINE = 'var(--mantine-color-blue-filled)';
const GRID = 'var(--mantine-color-default-border)';
const MUTED = 'var(--mantine-color-dimmed)';
const DAY = 24 * 60 * 60 * 1000;

function addDays(date: string, days: number): string {
  return new Date(Date.parse(date) + days * DAY).toISOString().slice(0, 10);
}

/** Round up to a value which divides evenly into four. */
function niceMaximum(value: number): number {
  const magnitude = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 4, 8, 10].find((item) => item * magnitude >= value) ?? 10;
  return step * magnitude;
}

/**
 * The stock forecast: stock at the time of the analysis, less the average usage for each day.
 */
export function StockChart({
  start,
  horizon,
  stock,
  minimum,
  daily,
  orderBy,
  orderLabel,
  format
}: {
  start: string;
  horizon: number;
  stock: number;
  minimum: number;
  daily: number;
  orderBy: string | null;
  orderLabel: string;
  format: (value: number) => string;
}) {
  const { ref, width } = useElementSize();
  const [hovered, setHovered] = useState<number | null>(null);

  const stockOn = (day: number) => Math.max(stock - daily * day, 0);
  const maximum = niceMaximum(Math.max(stock, minimum, 1) * 1.05);
  const right = Math.max(width - MARGIN.right, MARGIN.left + 1);
  const bottom = HEIGHT - MARGIN.bottom;
  const x = (day: number) =>
    MARGIN.left + (day / horizon) * (right - MARGIN.left);
  const y = (value: number) =>
    bottom - (value / maximum) * (bottom - MARGIN.top);

  const emptyOn = daily > 0 ? Math.max(stock, 0) / daily : null;
  const runsOut = emptyOn !== null && emptyOn <= horizon;
  const days = runsOut ? [0, emptyOn, horizon] : [0, horizon];
  const path = days
    .map((day, i) => `${i ? 'L' : 'M'}${x(day)},${y(stockOn(day))}`)
    .join('');

  const orderDay = orderBy
    ? Math.round((Date.parse(orderBy) - Date.parse(start)) / DAY)
    : null;
  const showOrder = orderDay !== null && orderDay >= 0 && orderDay <= horizon;

  const summary = [
    `Stock is ${format(stock)} on ${start}, and forecast to be ${format(stockOn(horizon))} on ${addDays(start, horizon)}.`,
    runsOut && `It runs out on ${addDays(start, Math.floor(emptyOn))}.`,
    `The minimum is ${format(minimum)}.`
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <Box>
      <Group gap='lg' mb={4}>
        <LegendItem label='Forecast stock' color={LINE} />
        <LegendItem label='Minimum stock' color={MUTED} dashed />
      </Group>
      <Box ref={ref} pos='relative' h={HEIGHT}>
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            role='img'
            aria-label={summary}
            onPointerMove={(event) => {
              const offset =
                event.clientX -
                event.currentTarget.getBoundingClientRect().left;
              const day =
                ((offset - MARGIN.left) / (right - MARGIN.left)) * horizon;
              setHovered(Math.min(Math.max(Math.round(day), 0), horizon));
            }}
            onPointerLeave={() => setHovered(null)}
          >
            <title>{summary}</title>
            {[0, 0.25, 0.5, 0.75, 1].map((part) => (
              <g key={part}>
                <line
                  x1={MARGIN.left}
                  x2={right}
                  y1={y(part * maximum)}
                  y2={y(part * maximum)}
                  stroke={GRID}
                />
                <text
                  x={MARGIN.left - 6}
                  y={y(part * maximum) + 4}
                  textAnchor='end'
                  fontSize={11}
                  fill={MUTED}
                >
                  {format(part * maximum)}
                </text>
              </g>
            ))}
            {[0, 0.5, 1].map((part) => (
              <text
                key={part}
                x={x(part * horizon)}
                y={HEIGHT - 6}
                textAnchor={
                  part === 0 ? 'start' : part === 1 ? 'end' : 'middle'
                }
                fontSize={11}
                fill={MUTED}
              >
                {addDays(start, Math.round(part * horizon))}
              </text>
            ))}
            {showOrder && (
              <g>
                <line
                  x1={x(orderDay)}
                  x2={x(orderDay)}
                  y1={MARGIN.top}
                  y2={bottom}
                  stroke={MUTED}
                />
                <text
                  x={x(orderDay) + (orderDay > horizon / 2 ? -4 : 4)}
                  y={MARGIN.top - 6}
                  textAnchor={orderDay > horizon / 2 ? 'end' : 'start'}
                  fontSize={11}
                  fill='var(--mantine-color-text)'
                >
                  {orderLabel} {orderBy}
                </text>
              </g>
            )}
            <line
              x1={MARGIN.left}
              x2={right}
              y1={y(minimum)}
              y2={y(minimum)}
              stroke={MUTED}
              strokeWidth={1.5}
              strokeDasharray='5 4'
            />
            <path d={path} fill='none' stroke={LINE} strokeWidth={2} />
            {runsOut && (
              <circle
                cx={x(emptyOn)}
                cy={y(0)}
                r={4}
                fill={LINE}
                stroke='var(--mantine-color-body)'
                strokeWidth={2}
              />
            )}
            {hovered !== null && (
              <g pointerEvents='none'>
                <line
                  x1={x(hovered)}
                  x2={x(hovered)}
                  y1={MARGIN.top}
                  y2={bottom}
                  stroke={MUTED}
                  strokeWidth={0.5}
                />
                <circle
                  cx={x(hovered)}
                  cy={y(stockOn(hovered))}
                  r={5}
                  fill={LINE}
                  stroke='var(--mantine-color-body)'
                  strokeWidth={2}
                />
              </g>
            )}
          </svg>
        )}
        {hovered !== null && (
          <Paper
            withBorder
            shadow='sm'
            p={6}
            pos='absolute'
            top={MARGIN.top}
            style={{
              pointerEvents: 'none',
              ...(hovered > horizon / 2
                ? { right: width - x(hovered) + 10 }
                : { left: x(hovered) + 10 })
            }}
          >
            <Text size='xs' c='dimmed'>
              {addDays(start, hovered)}
            </Text>
            <Text size='xs' fw={600}>
              {format(stockOn(hovered))} in stock
            </Text>
          </Paper>
        )}
      </Box>
    </Box>
  );
}

function LegendItem({
  label,
  color,
  dashed
}: {
  label: string;
  color: string;
  dashed?: boolean;
}) {
  return (
    <Group gap={6}>
      <svg width={18} height={8} aria-hidden>
        <line
          x1={0}
          x2={18}
          y1={4}
          y2={4}
          stroke={color}
          strokeWidth={2}
          strokeDasharray={dashed ? '5 4' : undefined}
        />
      </svg>
      <Text size='xs' c='dimmed'>
        {label}
      </Text>
    </Group>
  );
}
