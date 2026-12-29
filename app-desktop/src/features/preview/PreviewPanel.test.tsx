import { useEffect } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Project } from '../../api/client';
import { StudioProvider, useStudio } from '../../state/StudioContext';
import type { Scene } from '../../types/storyboard.generated';
import { PreviewPanel } from './PreviewPanel';
import {
  createRouterState,
  installFetchMock,
  makeProject,
  makeScene,
  makeStoryboard,
  MockWebSocket,
} from '../editor/testFixtures';

const playerMock = vi.hoisted(() => ({
  seekTo: vi.fn(),
  pause: vi.fn(),
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  currentFrame: 0,
  lastProps: null as Record<string, unknown> | null,
}));

vi.mock('@remotion/player', async () => {
  const React = await import('react');
  return {
    Player: React.forwardRef((props: Record<string, unknown>, ref: React.ForwardedRef<unknown>) => {
      playerMock.lastProps = props;
      React.useImperativeHandle(ref, () => ({
        seekTo: playerMock.seekTo,
        pause: playerMock.pause,
        getCurrentFrame: () => playerMock.currentFrame,
        addEventListener: playerMock.addEventListener,
        removeEventListener: playerMock.removeEventListener,
      }));
      return React.createElement('div', {
        'data-testid': 'remotion-player',
        'data-duration': String(props.durationInFrames),
        'data-fps': String(props.fps),
        'data-loop': String(props.loop),
      });
    }),
  };
});

vi.mock('../../api/bridge', () => ({
  isTauri: () => false,
  getEngineConnection: async () => ({
    base_url: 'http://127.0.0.1:8765',
    ws_url: 'ws://127.0.0.1:8765/ws/events',
    token: 'test-session-token',
    port: 8765,
    status: 'ready',
    last_error: null,
  }),
}));

interface PreviewFixture {
  project: Project;
  scenes: Scene[];
  selectedSceneId: string | null;
  draftScene?: Scene | null;
}

function Harness({ project, scenes, selectedSceneId, draftScene = null }: PreviewFixture) {
  const { dispatch } = useStudio();
  useEffect(() => {
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
  }, [dispatch, project]);
  return (
    <PreviewPanel
      project={project}
      scenes={scenes}
      selectedSceneId={selectedSceneId}
      draftScene={draftScene}
    />
  );
}

async function setup(fixture: PreviewFixture) {
  const router = createRouterState({ projects: [fixture.project], scenes: fixture.scenes });
  installFetchMock(router);
  const utils = render(
    <StudioProvider>
      <Harness {...fixture} />
    </StudioProvider>,
  );
  await screen.findByTestId('remotion-player');
  return utils;
}

beforeEach(() => {
  playerMock.seekTo.mockClear();
  playerMock.pause.mockClear();
  playerMock.addEventListener.mockClear();
  playerMock.removeEventListener.mockClear();
  playerMock.currentFrame = 0;
  playerMock.lastProps = null;
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('PreviewPanel — Remotion Player en vivo', () => {
  it('muestra la insignia "Borrador sin guardar" solo cuando hay un borrador local', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, narration: 'Original', durationSec: 2 });
    const draft = makeScene({ id: 'scene-1', order: 0, narration: 'Editado', durationSec: 2 });
    const project = makeProject({ storyboard: makeStoryboard([scene1]) });

    const { unmount } = await setup({
      project,
      scenes: [scene1],
      selectedSceneId: 'scene-1',
      draftScene: draft,
    });
    expect(screen.getByText('Borrador sin guardar')).toBeInTheDocument();
    // El borrador se aplica sobre el storyboard renderizado.
    const storyboard = playerMock.lastProps?.inputProps as {
      storyboard: { scenes: Array<{ narration: string }> };
    };
    expect(storyboard.storyboard.scenes[0].narration).toBe('Editado');
    unmount();

    await setup({ project, scenes: [scene1], selectedSceneId: 'scene-1', draftScene: null });
    expect(screen.queryByText('Borrador sin guardar')).not.toBeInTheDocument();
  });

  it('calcula la duración total exacta (suma de fotogramas redondeados) y pasa el fps', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, durationSec: 2 });
    const scene2 = makeScene({ id: 'scene-2', order: 1, durationSec: 3 });
    const project = makeProject({ storyboard: makeStoryboard([scene1, scene2]) });

    await setup({ project, scenes: [scene1, scene2], selectedSceneId: 'scene-1' });

    const player = screen.getByTestId('remotion-player');
    expect(player).toHaveAttribute('data-duration', '150'); // 2*30 + 3*30
    expect(player).toHaveAttribute('data-fps', '30');
    expect(playerMock.lastProps?.durationInFrames).toBe(150);
    expect(playerMock.lastProps?.fps).toBe(30);
    expect(screen.getByText('150 fotogramas · 30 fps')).toBeInTheDocument();
  });

  it('en modo "Solo escena actual" limita la duración a la escena y permite bucle', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, durationSec: 2 });
    const scene2 = makeScene({ id: 'scene-2', order: 1, durationSec: 3 });
    const project = makeProject({ storyboard: makeStoryboard([scene1, scene2]) });

    const user = userEvent.setup();
    await setup({ project, scenes: [scene1, scene2], selectedSceneId: 'scene-2' });

    await user.click(screen.getByRole('button', { name: 'Solo escena actual' }));
    await waitFor(() =>
      expect(screen.getByTestId('remotion-player')).toHaveAttribute('data-duration', '90'),
    );
    expect(screen.getByText('Escena 2 · 90 fotogramas')).toBeInTheDocument();

    const loop = screen.getByRole('checkbox', { name: 'Bucle' });
    await user.click(loop);
    await waitFor(() =>
      expect(screen.getByTestId('remotion-player')).toHaveAttribute('data-loop', 'true'),
    );
  });

  it('salta automáticamente al inicio de la escena al seleccionarla', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, durationSec: 2 });
    const scene2 = makeScene({ id: 'scene-2', order: 1, durationSec: 3 });
    const project = makeProject({ storyboard: makeStoryboard([scene1, scene2]) });

    const { rerender } = await setup({
      project,
      scenes: [scene1, scene2],
      selectedSceneId: 'scene-1',
    });
    playerMock.seekTo.mockClear();

    rerender(
      <StudioProvider>
        <Harness
          project={project}
          scenes={[scene1, scene2]}
          selectedSceneId="scene-2"
          draftScene={null}
        />
      </StudioProvider>,
    );

    await waitFor(() => expect(playerMock.seekTo).toHaveBeenCalledWith(60));
  });

  it('expande el Player en un modal manteniendo modo, borrador, audio y fotograma', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, durationSec: 2 });
    const scene2 = makeScene({ id: 'scene-2', order: 1, durationSec: 3, narration: 'Original' });
    const draft = makeScene({ id: 'scene-2', order: 1, durationSec: 3, narration: 'Borrador' });
    const project = makeProject({ storyboard: makeStoryboard([scene1, scene2]) });

    const user = userEvent.setup();
    await setup({
      project,
      scenes: [scene1, scene2],
      selectedSceneId: 'scene-2',
      draftScene: draft,
    });

    playerMock.currentFrame = 42;
    playerMock.seekTo.mockClear();
    await user.click(screen.getByRole('button', { name: 'Expandir' }));

    const dialog = await screen.findByRole('dialog', { name: 'Vista previa expandida' });
    const expandedPlayer = within(dialog).getByTestId('remotion-player');
    expect(expandedPlayer).toHaveAttribute('data-duration', '150');
    expect(expandedPlayer.parentElement?.className).not.toMatch(/transition-|animate-/);
    expect(screen.getByText(/Fotograma actual: 42 \/ 150/)).toBeInTheDocument();
    await waitFor(() => expect(playerMock.seekTo).toHaveBeenCalledWith(42));

    const inputProps = playerMock.lastProps?.inputProps as {
      storyboard: { scenes: Array<{ narration: string }> };
      enableAudio: boolean;
    };
    expect(inputProps.storyboard.scenes[1].narration).toBe('Borrador');
    expect(inputProps.enableAudio).toBe(false);

    await user.click(within(dialog).getByRole('checkbox', { name: 'Audio' }));
    await waitFor(() => {
      const updated = playerMock.lastProps?.inputProps as { enableAudio: boolean };
      expect(updated.enableAudio).toBe(true);
    });
    expect(screen.getByText(/Audio activado/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: 'Solo escena actual' }));
    await waitFor(() =>
      expect(within(dialog).getByTestId('remotion-player')).toHaveAttribute('data-duration', '90'),
    );

    await user.click(within(dialog).getByRole('button', { name: 'Cerrar' }));
    expect(screen.queryByRole('dialog', { name: 'Vista previa expandida' })).not.toBeInTheDocument();
  });

  it('solo ofrece la pestaña "MP4 Final" cuando existe output_video_path', async () => {
    const scene1 = makeScene({ id: 'scene-1', order: 0, durationSec: 2 });
    const withoutOutput = makeProject({ storyboard: makeStoryboard([scene1]) });
    const first = await setup({
      project: withoutOutput,
      scenes: [scene1],
      selectedSceneId: 'scene-1',
    });
    expect(screen.queryByRole('tab', { name: 'MP4 Final' })).not.toBeInTheDocument();
    first.unmount();

    const withOutput = makeProject({
      storyboard: makeStoryboard([scene1]),
      output_video_path: 'output/video.mp4',
    });
    await setup({
      project: withOutput,
      scenes: [scene1],
      selectedSceneId: 'scene-1',
    });
    expect(screen.getByRole('tab', { name: 'MP4 Final' })).toBeInTheDocument();
  });
});
