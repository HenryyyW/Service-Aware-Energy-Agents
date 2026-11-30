import { describe, expect, it } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ToastProvider } from './Toast';
import { useToast } from '../../hooks/useToast';

/**
 * Two regions on the same page can fail in the same tick (the Run Center
 * loads its summary and its queue independently). Each region raises the same
 * error copy, so the operator must see ONE toast, not two stacked copies of
 * the same sentence.
 */
function DoubleFailure() {
  const { addToast } = useToast();
  return (
    <button
      type="button"
      onClick={() => {
        addToast({ type: 'error', title: 'Could not load runs.', duration: 6000 });
        addToast({ type: 'error', title: 'Could not load runs.', duration: 6000 });
      }}
    >
      fail twice
    </button>
  );
}

function DistinctFailures() {
  const { addToast } = useToast();
  return (
    <button
      type="button"
      onClick={() => {
        addToast({ type: 'error', title: 'Could not load runs.', duration: 6000 });
        addToast({ type: 'error', title: 'Could not load the report.', duration: 6000 });
      }}
    >
      fail differently
    </button>
  );
}

describe('ToastProvider', () => {
  it('raises one toast when the same error is raised twice in the same tick', () => {
    render(
      <ToastProvider>
        <DoubleFailure />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'fail twice' }));

    expect(screen.getAllByText('Could not load runs.')).toHaveLength(1);
  });

  it('keeps distinct error messages side by side', () => {
    render(
      <ToastProvider>
        <DistinctFailures />
      </ToastProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'fail differently' }));

    expect(screen.getAllByText('Could not load runs.')).toHaveLength(1);
    expect(screen.getAllByText('Could not load the report.')).toHaveLength(1);
  });
});
