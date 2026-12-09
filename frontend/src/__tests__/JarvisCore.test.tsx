import { createRef } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { JarvisCore } from '../components/hud/JarvisCore';
import { ASSISTANT_STATES, type AssistantState } from '../types/hud';

const EXPECTED_STATUS_TAGS: Record<AssistantState, string> = {
  IDLE: 'IDLE // BREATHE',
  LISTENING: 'AUDIO // READY',
  THINKING: 'PROC // RINGS',
  SPEAKING: 'VOICE // ACTIVE',
  EXECUTING: 'EXEC // PROGRESS',
  ERROR: 'WARN // FAULT',
};

describe('JarvisCore', () => {
  it.each(ASSISTANT_STATES)('renders %s state with distinct HUD tag', (state) => {
    const onStateChange = vi.fn();
    const onToggleMic = vi.fn();

    render(
      <JarvisCore
        state={state}
        onStateChange={onStateChange}
        onToggleMic={onToggleMic}
        wsConnected={true}
      />
    );

    const core = screen.getByTestId('jarvis-core');
    expect(core).toHaveAttribute('data-state', state);
    expect(screen.getByText(EXPECTED_STATUS_TAGS[state])).toBeInTheDocument();
    expect(screen.getByText('LINK // ONLINE')).toBeInTheDocument();
  });

  it('displays live audio-reactive tags and draws FFT spectrum frames on Canvas', () => {
    const spectrumRef = createRef<number[]>() as { current: number[] };
    spectrumRef.current = new Array(32).fill(0.65);

    const mockCtx = {
      setTransform: vi.fn(),
      clearRect: vi.fn(),
      beginPath: vi.fn(),
      moveTo: vi.fn(),
      lineTo: vi.fn(),
      arc: vi.fn(),
      stroke: vi.fn(),
      fill: vi.fn(),
      strokeStyle: '',
      fillStyle: '',
      globalAlpha: 1,
      lineWidth: 1,
    };

    const getContextSpy = vi
      .spyOn(HTMLCanvasElement.prototype, 'getContext')
      .mockReturnValue(mockCtx as unknown as CanvasRenderingContext2D);

    const rafCallbacks: FrameRequestCallback[] = [];
    const rafSpy = vi
      .spyOn(window, 'requestAnimationFrame')
      .mockImplementation((cb) => {
        rafCallbacks.push(cb);
        return rafCallbacks.length;
      });
    const cancelSpy = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {});

    const { rerender, unmount } = render(
      <JarvisCore
        state="SPEAKING"
        onStateChange={vi.fn()}
        onToggleMic={vi.fn()}
        wsConnected={true}
        audioLevel={72}
        audioSpectrumRef={spectrumRef}
      />
    );

    expect(screen.getByText('FFT // VOCAL SYNC')).toBeInTheDocument();
    expect(screen.getByTestId('jarvis-core')).toHaveAttribute('data-audio-level', '72');

    // Execute one Canvas animation frame to verify radial FFT + glowing particles draw cleanly
    expect(rafCallbacks.length).toBeGreaterThan(0);
    rafCallbacks[0](performance.now());
    expect(mockCtx.clearRect).toHaveBeenCalled();
    expect(mockCtx.stroke).toHaveBeenCalled();
    expect(mockCtx.fill).toHaveBeenCalled();

    rerender(
      <JarvisCore
        state="LISTENING"
        onStateChange={vi.fn()}
        onToggleMic={vi.fn()}
        wsConnected={true}
        audioLevel={48}
        audioSpectrumRef={spectrumRef}
      />
    );
    expect(screen.getByText('MIC // WAVEFORM')).toBeInTheDocument();

    unmount();
    expect(cancelSpy).toHaveBeenCalled();
    getContextSpy.mockRestore();
    rafSpy.mockRestore();
    cancelSpy.mockRestore();
  });

  it('triggers state changes and microphone toggle callbacks', () => {
    const onStateChange = vi.fn();
    const onToggleMic = vi.fn();

    render(
      <JarvisCore
        state="IDLE"
        onStateChange={onStateChange}
        onToggleMic={onToggleMic}
        wsConnected={false}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Activate Microphone/i }));
    expect(onToggleMic).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'THINKING' }));
    expect(onStateChange).toHaveBeenCalledWith('THINKING');
  });
});
