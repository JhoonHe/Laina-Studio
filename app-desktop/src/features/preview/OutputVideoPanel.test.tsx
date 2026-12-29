import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Project } from '../../api/client';
import { StudioProvider } from '../../state/StudioContext';
import { OutputVideoPanel } from './OutputVideoPanel';
import {
  createRouterState,
  installFetchMock,
  makeProject,
  makeStoryboard,
  makeScene,
  MockWebSocket,
} from '../editor/testFixtures';

const hoisted = vi.hoisted(() => ({
  invokeMock: vi.fn(),
}));

vi.mock('@tauri-apps/api/core', () => ({
  invoke: hoisted.invokeMock,
}));

vi.mock('../../api/bridge', () => ({
  isTauri: () => true,
  getEngineConnection: async () => ({
    base_url: 'http://127.0.0.1:8765',
    ws_url: 'ws://127.0.0.1:8765/ws/events',
    token: 'test-session-token',
    port: 8765,
    status: 'ready',
    last_error: null,
  }),
}));

async function setup(project: Project) {
  const router = createRouterState({ projects: [project] });
  installFetchMock(router);
  const user = userEvent.setup();
  render(
    <StudioProvider>
      <OutputVideoPanel project={project} />
    </StudioProvider>,
  );
  return { user };
}

beforeEach(() => {
  hoisted.invokeMock.mockReset();
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('OutputVideoPanel — MP4 Final', () => {
  it('muestra un mensaje cuando aún no hay MP4 final', () => {
    const project = makeProject({ storyboard: null, output_video_path: null });
    render(
      <StudioProvider>
        <OutputVideoPanel project={project} />
      </StudioProvider>,
    );
    expect(screen.getByText(/Aún no hay un MP4 final/)).toBeInTheDocument();
    expect(screen.queryByTestId('output-video')).not.toBeInTheDocument();
  });

  it('reproduce el MP4 con URL de streaming (path + token) y caché por updated_at', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const project = makeProject({
      storyboard: makeStoryboard([scene]),
      output_video_path: 'output/video.mp4',
      updated_at: '2026-12-27T08:00:00.000Z',
    });

    await setup(project);

    const video = await screen.findByTestId('output-video');
    expect(video).toBeInTheDocument();
    const src = video.getAttribute('src') ?? '';
    expect(src).toContain('/projects/proj-1/media');
    expect(src).toContain('path=output%2Fvideo.mp4');
    expect(src).toContain('token=test-session-token');
    expect(src).toContain('v=2026-12-27T08%3A00%3A00.000Z');
  });

  it('expande el reproductor MP4 en un modal con el mismo streaming', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const project = makeProject({
      storyboard: makeStoryboard([scene]),
      output_video_path: 'output/video.mp4',
      updated_at: '2026-12-27T08:00:00.000Z',
    });

    const { user } = await setup(project);
    const inlineVideo = await screen.findByTestId('output-video');
    const expectedSrc = inlineVideo.getAttribute('src');

    await user.click(screen.getByRole('button', { name: 'Expandir' }));

    const dialog = await screen.findByRole('dialog', { name: 'MP4 Final ampliado' });
    const expandedVideo = within(dialog).getByTestId('output-video');
    expect(expandedVideo.getAttribute('src')).toBe(expectedSrc);

    await user.click(within(dialog).getByRole('button', { name: 'Cerrar' }));
    expect(screen.queryByRole('dialog', { name: 'MP4 Final ampliado' })).not.toBeInTheDocument();
    expect(screen.getByTestId('output-video')).toBeInTheDocument();
  });

  it('abre el Explorador vía reveal_project_output con el path relativo', async () => {
    hoisted.invokeMock.mockResolvedValue(undefined);
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const project = makeProject({
      storyboard: makeStoryboard([scene]),
      output_video_path: 'output/video.mp4',
    });

    const { user } = await setup(project);
    await screen.findByTestId('output-video');

    await user.click(screen.getByRole('button', { name: 'Abrir en Explorador' }));

    await waitFor(() => expect(hoisted.invokeMock).toHaveBeenCalledTimes(1));
    expect(hoisted.invokeMock).toHaveBeenCalledWith('reveal_project_output', {
      projectId: 'proj-1',
      relativePath: 'output/video.mp4',
    });
  });
});
