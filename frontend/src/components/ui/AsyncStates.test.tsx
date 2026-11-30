import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import {
  AsyncRegion,
  CardSkeleton,
  EmptyState,
  ErrorState,
  PreviewDataBanner,
  Skeleton,
  SlowState,
  TableSkeleton,
} from './AsyncStates';

/**
 * Stage 1 content spec §1 — the canonical async states.
 */
describe('AsyncStates', () => {
  it('draws the skeleton with fixed widths, so the layout never jumps', () => {
    const random = vi.spyOn(Math, 'random');
    random.mockReturnValueOnce(0.1).mockReturnValueOnce(0.9);
    const first = render(<Skeleton rows={3} />);
    const widths = Array.from(first.container.querySelectorAll('div[style]')).map((el) =>
      (el as HTMLElement).style.width,
    );
    first.unmount();

    const second = render(<Skeleton rows={3} />);
    const widthsAgain = Array.from(second.container.querySelectorAll('div[style]')).map((el) =>
      (el as HTMLElement).style.width,
    );

    expect(widths.length).toBe(3);
    expect(widthsAgain).toEqual(widths);
    random.mockRestore();
  });

  it('keeps the card and table skeletons the same shape as the finished content', () => {
    const { container: cards } = render(<CardSkeleton count={4} />);
    expect(cards.querySelectorAll('.glass-card').length).toBe(4);

    const { container: table } = render(<TableSkeleton rows={5} cols={9} />);
    expect(table.querySelectorAll('tbody tr').length).toBe(5);
    expect(table.querySelectorAll('thead th').length).toBe(9);
  });

  it('uses the full muted token for secondary text, so the contrast passes', () => {
    render(
      <EmptyState
        title="No runs yet."
        description="Describe your energy community to create the first one."
      />,
    );
    const description = screen.getByText(/Describe your energy community/);
    expect(description.className).toContain('text-text-muted');
    expect(description.className).not.toMatch(/muted\/\d+/);
  });

  it('renders only authored error copy — never a raw API message', () => {
    render(
      <ErrorState
        title="Could not load runs. The API is unreachable."
        reason="The simulation API did not answer."
        nextStep="Check that the API service is running, then retry."
      />,
    );
    expect(screen.getByText('Could not load runs. The API is unreachable.')).toBeInTheDocument();
    expect(screen.getByText('The simulation API did not answer.')).toBeInTheDocument();
    expect(screen.getByText(/Check that the API service is running/)).toBeInTheDocument();
    // no HTTP status, no stack trace, no "Unknown"
    expect(screen.queryByText(/Unknown/)).toBeNull();
    expect(screen.queryByText(/\b5\d\d\b/)).toBeNull();
  });

  it('shows the canonical slow sentence with a manual retry', () => {
    const onRetry = vi.fn();
    render(<SlowState onRetry={onRetry} />);
    expect(
      screen.getByText('Still loading — this is taking longer than expected.'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Retry/ }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('marks sample records with the canonical preview banner', () => {
    render(<PreviewDataBanner>Use the Run Center pages for live records.</PreviewDataBanner>);
    expect(
      screen.getByText(/Preview data — sample records shown for layout review\./),
    ).toBeInTheDocument();
    expect(screen.getByText(/Use the Run Center pages for live records\./)).toBeInTheDocument();
  });

  it('lets one region fail without touching the others', () => {
    render(
      <div>
        <AsyncRegion
          status="error"
          error={{ title: 'Could not load runs. The API is unreachable.' }}
          onRetry={() => {}}
          compactError
        >
          <span>queue content</span>
        </AsyncRegion>
        <AsyncRegion status="success">
          <span>summary content</span>
        </AsyncRegion>
      </div>,
    );
    expect(screen.getByText('Could not load runs. The API is unreachable.')).toBeInTheDocument();
    expect(screen.getByText('summary content')).toBeInTheDocument();
    expect(screen.queryByText('queue content')).toBeNull();
  });
});
