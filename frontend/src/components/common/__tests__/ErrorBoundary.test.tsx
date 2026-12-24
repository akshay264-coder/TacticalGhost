import React, { useState } from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ErrorBoundary } from '../ErrorBoundary';

function BoomChild({ shouldThrow }: { shouldThrow: boolean }) {
  if (shouldThrow) {
    throw new Error('Test render explosion');
  }
  return <div>Recovered view content</div>;
}

function Harness() {
  const [boom, setBoom] = useState(true);
  return (
    <ErrorBoundary onReset={() => setBoom(false)} title="Module Crash">
      <BoomChild shouldThrow={boom} />
    </ErrorBoundary>
  );
}

describe('ErrorBoundary', () => {
  it('catches child errors, shows fallback UI, and recovers on Reset View', () => {
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      render(<Harness />);
      expect(screen.getByText('Module Crash')).toBeInTheDocument();
      expect(screen.getByText('Test render explosion')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Reset View/i }));
      expect(screen.getByText('Recovered view content')).toBeInTheDocument();
    } finally {
      errSpy.mockRestore();
    }
  });
});
