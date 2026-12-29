import { useEffect } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CatalogResponse, Project } from '../../api/client';
import { StudioProvider, useStudio } from '../../state/StudioContext';
import type { Job } from '../../types/job.generated';
import type { Event } from '../../types/event.generated';
import type { Scene } from '../../types/storyboard.generated';
import { ProjectStudioView } from './ProjectStudioView';
import {
  createRouterState,
  installFetchMock,
  makeJob,
  makeProject,
  makeScene,
  makeStoryboard,
  MockWebSocket,
  SAMPLE_CAPTIONS,
} from './testFixtures';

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

function ActiveProjectHarness({
  project,
  events = [],
}: {
  project: Project;
  events?: Event[];
}) {
  const { state, dispatch } = useStudio();
  useEffect(() => {
    dispatch({ type: 'ACTIVE_PROJECT_SET', project });
  }, [dispatch, project]);
  useEffect(() => {
    for (const event of events) {
      dispatch({ type: 'EVENT_RECEIVED', event });
    }
  }, [dispatch, events]);
  return state.activeProject ? <ProjectStudioView /> : null;
}

interface SetupOptions {
  scenes?: Scene[];
  jobs?: Job[];
  events?: Event[];
  catalog?: CatalogResponse;
  patchError?: { status: number; body: unknown } | null;
  scriptImportError?: { status: number; body: unknown } | null;
}

async function setupStudio(options: SetupOptions = {}) {
  const scenes = options.scenes ?? [];
  const project = makeProject({
    storyboard: scenes.length > 0 ? makeStoryboard(scenes) : null,
  });
  const router = createRouterState({
    projects: [project],
    scenes,
    jobs: options.jobs ?? [],
    patchError: options.patchError ?? null,
    scriptImportError: options.scriptImportError ?? null,
    ...(options.catalog ? { catalog: options.catalog } : {}),
  });
  installFetchMock(router);
  const user = userEvent.setup();
  render(
    <StudioProvider>
      <ActiveProjectHarness project={project} events={options.events} />
    </StudioProvider>,
  );
  return { router, project, user };
}

beforeEach(() => {
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ProjectStudioView — editor de guion, escenas y catálogo', () => {
  it('sin storyboard genera guion con instrucciones, estilo y duración objetivo', async () => {
    const { router, user } = await setupStudio();

    const generateButton = await screen.findByRole('button', { name: 'Generar guion' });
    await waitFor(() => expect(generateButton).toBeEnabled());
    expect(screen.getByRole('button', { name: 'Ejecutar flujo completo' })).toBeInTheDocument();

    await user.type(
      screen.getByLabelText('Instrucciones opcionales'),
      'Tono cercano y divulgativo',
    );
    await user.selectOptions(screen.getByLabelText('Estilo visual'), 'neobrutalism');
    const durationInput = screen.getByLabelText('Duración objetivo (segundos)');
    await user.clear(durationInput);
    await user.type(durationInput, '50');

    await user.click(generateButton);

    await waitFor(() => expect(router.scriptGenerateCalls).toHaveLength(1));
    expect(router.scriptGenerateCalls[0]).toEqual({
      projectId: 'proj-1',
      body: {
        instructions: 'Tono cercano y divulgativo',
        stylePack: 'neobrutalism',
        targetDurationSec: 50,
      },
    });
    expect(await screen.findByText('Generación de guion encolada.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generar guion' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Ejecutar flujo completo' })).toBeDisabled();
  });

  it('importa un guion manual pegado como JSON y muestra las escenas de inmediato', async () => {
    const { router, user } = await setupStudio();
    const importedScenes = [
      makeScene({ id: 'scene-1', order: 0, onScreenText: 'Escena importada 1' }),
      makeScene({
        id: 'scene-2',
        order: 1,
        onScreenText: 'Escena importada 2',
        narration: 'Narración importada dos',
      }),
    ];
    const storyboard = makeStoryboard(importedScenes, {
      id: 'storyboard-manual',
      title: 'Guion importado',
      topic: 'Tema importado',
    });
    const json = JSON.stringify(storyboard);

    expect(
      await screen.findByRole('heading', { name: 'Importar guion manual' }),
    ).toBeInTheDocument();
    const textarea = screen.getByLabelText('Guion manual (JSON)');
    fireEvent.change(textarea, { target: { value: json } });
    await user.click(screen.getByRole('button', { name: 'Importar guion' }));

    await waitFor(() => expect(router.scriptImportCalls).toHaveLength(1));
    expect(router.scriptImportCalls[0].projectId).toBe('proj-1');
    expect(router.scriptImportCalls[0].body).toEqual(storyboard);
    expect(router.scriptGenerateCalls).toHaveLength(0);

    const list = await screen.findByRole('list', { name: 'Lista de escenas' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Escena importada 1');
    expect(items[1]).toHaveTextContent('Escena importada 2');
    expect(screen.getByRole('button', { name: 'Guion (script)' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Voz (tts)' })).toBeEnabled();
    expect(
      screen.getByRole('button', { name: 'Flujo completo (full_pipeline)' }),
    ).toBeEnabled();
  });

  it('muestra error local ante un JSON inválido sin llamar a la API', async () => {
    const { router, user } = await setupStudio();

    const textarea = await screen.findByLabelText('Guion manual (JSON)');
    fireEvent.change(textarea, { target: { value: '{no es json' } });
    await user.click(screen.getByRole('button', { name: 'Importar guion' }));

    expect(await screen.findByText('JSON inválido')).toBeInTheDocument();
    expect(
      screen.getByText(/El texto no es un JSON válido/),
    ).toBeInTheDocument();
    expect(router.scriptImportCalls).toHaveLength(0);
    expect(screen.getByRole('button', { name: 'Generar guion' })).toBeInTheDocument();
  });

  it('muestra los errores 422 del backend al importar el guion', async () => {
    const { router, user } = await setupStudio({
      scriptImportError: {
        status: 422,
        body: {
          schema_version: '1.0.0',
          code: 'CATALOG_VALIDATION_ERROR',
          message: 'El storyboard no cumple el catálogo visual.',
          details: 'scenes[0].composition.template: plantilla inexistente',
        },
      },
    });
    const storyboard = makeStoryboard([makeScene({ id: 'scene-1', order: 0 })]);
    const textarea = await screen.findByLabelText('Guion manual (JSON)');
    fireEvent.change(textarea, { target: { value: JSON.stringify(storyboard) } });
    await user.click(screen.getByRole('button', { name: 'Importar guion' }));

    await waitFor(() => expect(router.scriptImportCalls).toHaveLength(1));
    expect(await screen.findByText('CATALOG_VALIDATION_ERROR')).toBeInTheDocument();
    expect(
      screen.getByText('HTTP 422 · El storyboard no cumple el catálogo visual.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('scenes[0].composition.template: plantilla inexistente'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'Lista de escenas' })).not.toBeInTheDocument();
  });

  it('muestra 422 VALIDATION_ERROR al importar un guion que no cumple el esquema', async () => {
    const { router, user } = await setupStudio({
      scriptImportError: {
        status: 422,
        body: {
          schema_version: '1.0.0',
          code: 'VALIDATION_ERROR',
          message: 'La solicitud no cumple el esquema esperado.',
          details: 'title: Field required',
        },
      },
    });
    const textarea = await screen.findByLabelText('Guion manual (JSON)');
    fireEvent.change(textarea, { target: { value: '{"schema_version":"1.0.0"}' } });
    await user.click(screen.getByRole('button', { name: 'Importar guion' }));

    await waitFor(() => expect(router.scriptImportCalls).toHaveLength(1));
    expect(
      await screen.findByText('No se pudo importar el guion (VALIDATION_ERROR)'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('La solicitud no cumple el esquema esperado.'),
    ).toBeInTheDocument();
  });

  it('sin storyboard encola full_pipeline por POST /jobs', async () => {
    const { router, user } = await setupStudio();

    await user.click(await screen.findByRole('button', { name: 'Ejecutar flujo completo' }));

    await waitFor(() => expect(router.createJobCalls).toHaveLength(1));
    expect(router.createJobCalls[0].body).toEqual({
      project_id: 'proj-1',
      type: 'full_pipeline',
      scene_ids: null,
    });
  });

  it('lista escenas ordenadas con badges, duración y acciones por fase bloqueadas al encolar', async () => {
    const scene2 = makeScene({
      id: 'scene-2',
      order: 1,
      onScreenText: 'Segunda escena',
      narration: 'Dos',
      durationSec: 7,
      actualDurationSec: 7.4,
      audio: {
        path: 'audio/scene-2.wav',
        sampleRate: 24000,
        durationSec: 7.4,
        contentHash: 'abcdef0123456789',
      },
      captions: SAMPLE_CAPTIONS,
    });
    const scene1 = makeScene({
      id: 'scene-1',
      order: 0,
      onScreenText: 'Primera escena',
      narration: 'Uno',
      durationSec: 5,
      actualDurationSec: null,
    });
    const { router, user } = await setupStudio({ scenes: [scene2, scene1] });

    const list = await screen.findByRole('list', { name: 'Lista de escenas' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('Escena 1');
    expect(items[0]).toHaveTextContent('Voz pendiente');
    expect(items[0]).toHaveTextContent('Subtítulos pendientes');
    expect(items[1]).toHaveTextContent('Escena 2');
    expect(items[1]).toHaveTextContent('Voz lista');
    expect(items[1]).toHaveTextContent('Subtítulos listos');
    expect(items[1]).toHaveTextContent('Duración planificada: 7 s');
    expect(items[1]).toHaveTextContent('Duración real: 7.4 s');

    for (const label of [
      'Guion (script)',
      'Voz (tts)',
      'Transcribir (transcribe)',
      'Render (render)',
      'Flujo completo (full_pipeline)',
    ]) {
      expect(screen.getByRole('button', { name: label })).toBeEnabled();
    }

    await user.click(screen.getByRole('button', { name: 'Voz (tts)' }));
    await waitFor(() => expect(router.createJobCalls).toHaveLength(1));
    expect(router.createJobCalls[0].body).toEqual({
      project_id: 'proj-1',
      type: 'tts',
      scene_ids: null,
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Voz (tts)' })).toBeDisabled();
    });
    expect(screen.getByRole('button', { name: 'Render (render)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Regenerar escena' })).toBeDisabled();
    expect(screen.getByText('Trabajo activo')).toBeInTheDocument();
  });

  it('bloquea las acciones si ya existe un trabajo running del proyecto', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const { user } = await setupStudio({
      scenes: [scene],
      jobs: [makeJob({ id: 'job-running', status: 'running', phase: 'tts', type: 'tts' })],
    });
    void user;

    await screen.findByRole('list', { name: 'Lista de escenas' });
    expect(screen.getByRole('button', { name: 'Guion (script)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Voz (tts)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Transcribir (transcribe)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Render (render)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Flujo completo (full_pipeline)' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Regenerar escena' })).toBeDisabled();
  });

  it('refleja en los botones de fase el % en vivo, el estado pendiente y el error reciente', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const runningTts = makeJob({
      id: 'job-tts',
      type: 'tts',
      status: 'running',
      phase: 'tts',
      progress: 0.2,
    });
    const pendingScript = makeJob({
      id: 'job-script',
      type: 'script',
      status: 'pending',
      phase: 'queued',
      progress: 0,
    });
    const failedRender = makeJob({
      id: 'job-render',
      type: 'render',
      status: 'failed',
      phase: 'render',
      progress: 1,
      error: {
        code: 'OOM_ERROR',
        message: 'Sin VRAM',
        phase: 'render',
        retriable: true,
      },
    });
    const progressEvent: Event = {
      schema_version: '1.0.0',
      event_id: 'evt-tts-progress',
      seq: 1,
      timestamp: '2026-12-28T10:00:00.000Z',
      type: 'job.progress',
      message: 'Sintetizando voz',
      job_id: 'job-tts',
      project_id: 'proj-1',
      phase: 'tts',
      progress: 0.6,
      scene_id: 'scene-1',
      payload: null,
    };

    await setupStudio({
      scenes: [scene],
      jobs: [runningTts, pendingScript, failedRender],
      events: [progressEvent],
    });

    const ttsButton = await screen.findByRole('button', { name: 'Voz (tts)' });
    await waitFor(() => expect(ttsButton).toHaveAttribute('data-state', 'running'));
    expect(ttsButton).toHaveAttribute('data-progress', '60');
    expect(ttsButton).toHaveTextContent('60%');

    const scriptButton = screen.getByRole('button', { name: 'Guion (script)' });
    expect(scriptButton).toHaveAttribute('data-state', 'pending');
    expect(scriptButton).toHaveTextContent('En cola');

    const renderButton = screen.getByRole('button', { name: 'Render (render)' });
    expect(renderButton).toHaveAttribute('data-state', 'error');
    expect(renderButton).toHaveTextContent('Error');
    expect(renderButton).toHaveAttribute('title', expect.stringContaining('OOM_ERROR'));

    const transcribeButton = screen.getByRole('button', {
      name: 'Transcribir (transcribe)',
    });
    expect(transcribeButton).toHaveAttribute('data-state', 'idle');
  });

  it('edita guion y composición en borrador en vivo y persiste solo la escena seleccionada con PATCH', async () => {
    const scene1 = makeScene({
      id: 'scene-1',
      order: 0,
      narration: 'Narración original',
      onScreenText: 'Texto original',
      durationSec: 5,
    });
    const scene2 = makeScene({
      id: 'scene-2',
      order: 1,
      narration: 'Otra escena intacta',
      onScreenText: 'Otra',
      durationSec: 6,
    });
    const { router, user } = await setupStudio({ scenes: [scene1, scene2] });

    const narration = await screen.findByLabelText('Narración (narration)');
    expect(narration).toHaveValue('Narración original');
    expect(screen.getByText(/invalidará la voz y los subtítulos/)).toBeInTheDocument();

    await user.clear(narration);
    await user.type(narration, 'Narración editada');
    await user.clear(screen.getByLabelText('Texto en pantalla (onScreenText)'));
    await user.type(screen.getByLabelText('Texto en pantalla (onScreenText)'), 'Texto editado');
    const duration = screen.getByLabelText('Duración planificada en segundos (durationSec)');
    await user.clear(duration);
    await user.type(duration, '8');

    // Indicador de cambios sin guardar en la lista y en el editor.
    const list = screen.getByRole('list', { name: 'Lista de escenas' });
    const itemsBeforeSave = within(list).getAllByRole('listitem');
    expect(within(itemsBeforeSave[0]).getByText('Cambios sin guardar')).toBeInTheDocument();
    expect(within(itemsBeforeSave[1]).queryByText('Cambios sin guardar')).not.toBeInTheDocument();
    expect(screen.getAllByText('Borrador sin guardar').length).toBeGreaterThan(0);

    await user.selectOptions(screen.getByLabelText('Style Pack (stylePack)'), 'neobrutalism');
    await user.selectOptions(screen.getByLabelText('Ángulo (angle)'), 'side');
    await user.selectOptions(screen.getByLabelText('Expresión (expression)'), 'surprised');
    await user.selectOptions(screen.getByLabelText('Pose (pose)'), 'point');
    await user.selectOptions(
      screen.getByLabelText('Variante del personaje (characterVariant)'),
      'hoodie',
    );
    await user.selectOptions(
      screen.getByLabelText('Color del personaje (characterColorToken)'),
      'accent',
    );

    await user.selectOptions(screen.getByLabelText('Prop en slot prop-right'), 'megaphone');
    await user.selectOptions(screen.getByLabelText('Variante de megaphone (prop-right)'), 'wave');
    await user.selectOptions(screen.getByLabelText('Ángulo de megaphone (prop-right)'), '3/4');
    await user.selectOptions(screen.getByLabelText('Color de megaphone (prop-right)'), 'primary');

    await user.click(screen.getByLabelText('Incluir tarjeta en la escena'));
    await user.selectOptions(screen.getByLabelText('Variante de tarjeta (card.variant)'), 'stat');
    await user.selectOptions(screen.getByLabelText('Color de tarjeta (card.color)'), 'highlight');
    await user.type(screen.getByLabelText('Titular de tarjeta (card.headline)'), 'Idea central');
    await user.type(screen.getByLabelText('Texto de tarjeta (card.body)'), 'Cuerpo de apoyo');
    await user.type(screen.getByLabelText('Etiqueta de tarjeta (card.badge)'), 'DATO');

    expect(router.patchCalls).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: 'Guardar cambios' }));

    await waitFor(() => expect(router.patchCalls).toHaveLength(1));
    const call = router.patchCalls[0];
    expect(call.projectId).toBe('proj-1');
    expect(call.sceneId).toBe('scene-1');
    expect(call.body).toMatchObject({
      narration: 'Narración editada',
      onScreenText: 'Texto editado',
      durationSec: 8,
      composition: {
        stylePack: 'neobrutalism',
        template: 'vertical-explainer',
        character: 'lumi',
        angle: 'side',
        expression: 'surprised',
        pose: 'point',
        characterVariant: 'hoodie',
        characterColorToken: 'accent',
        card: {
          id: 'headline-card',
          variant: 'stat',
          color: 'highlight',
          headline: 'Idea central',
          body: 'Cuerpo de apoyo',
          badge: 'DATO',
        },
      },
    });
    const sentProps = (
      call.body.composition as { props: Array<Record<string, unknown>> }
    ).props;
    expect(sentProps).toHaveLength(2);
    expect(sentProps).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          id: 'lightbulb',
          slot: 'prop-left',
          variant: 'classic',
          angle: 'front',
          color: 'highlight',
        }),
        expect.objectContaining({
          id: 'megaphone',
          slot: 'prop-right',
          variant: 'wave',
          angle: '3/4',
          color: 'primary',
        }),
      ]),
    );

    expect(router.scenes.find((scene) => scene.id === 'scene-2')?.narration).toBe(
      'Otra escena intacta',
    );
    expect(router.scenes.find((scene) => scene.id === 'scene-1')?.narration).toBe(
      'Narración editada',
    );
    expect(await screen.findByText('Cambios guardados correctamente.')).toBeInTheDocument();
    expect(screen.queryByText('Borrador sin guardar')).not.toBeInTheDocument();
    const itemsAfterSave = within(screen.getByRole('list', { name: 'Lista de escenas' })).getAllByRole(
      'listitem',
    );
    expect(within(itemsAfterSave[0]).queryByText('Cambios sin guardar')).not.toBeInTheDocument();
  });

  it('muestra claramente 422 CATALOG_VALIDATION_ERROR y conserva el borrador sin guardar', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0, narration: 'Narración original' });
    const { router, user } = await setupStudio({
      scenes: [scene],
      patchError: {
        status: 422,
        body: {
          schema_version: '1.0.0',
          code: 'CATALOG_VALIDATION_ERROR',
          message: 'Composición rechazada por el catálogo visual.',
          details: 'scene.composition.card.color: token de color inexistente',
        },
      },
    });

    const narration = await screen.findByLabelText('Narración (narration)');
    await user.clear(narration);
    await user.type(narration, 'Intento inválido');
    await user.click(screen.getByRole('button', { name: 'Guardar cambios' }));

    await waitFor(() => expect(router.patchCalls).toHaveLength(1));
    expect(await screen.findByText('CATALOG_VALIDATION_ERROR')).toBeInTheDocument();
    expect(
      screen.getByText('HTTP 422 · Composición rechazada por el catálogo visual.'),
    ).toBeInTheDocument();
    expect(
      screen.getByText('scene.composition.card.color: token de color inexistente'),
    ).toBeInTheDocument();
    expect(screen.getAllByText('Borrador sin guardar').length).toBeGreaterThan(0);
    expect(router.scenes[0].narration).toBe('Narración original');
  });

  it('ajusta la duración al audio con un clic cuando actualDurationSec supera durationSec', async () => {
    const scene = makeScene({
      id: 'scene-1',
      order: 0,
      durationSec: 5,
      actualDurationSec: 12.5,
    });
    const { user } = await setupStudio({ scenes: [scene] });

    await screen.findByLabelText('Duración planificada en segundos (durationSec)');
    expect(
      screen.getByText(/La duración real del audio \(12\.5 s\) supera la duración planificada/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Ajustar duración al audio' }));

    expect(
      screen.getByLabelText('Duración planificada en segundos (durationSec)'),
    ).toHaveValue(12.5);
    expect(screen.queryByText(/supera la duración planificada/)).not.toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'Lista de escenas' });
    expect(within(list).getByText('Cambios sin guardar')).toBeInTheDocument();
  });

  it('acota el ajuste de duración al audio al rango [1.0, 30.0]', async () => {
    const scene = makeScene({
      id: 'scene-1',
      order: 0,
      durationSec: 5,
      actualDurationSec: 42,
    });
    const { user } = await setupStudio({ scenes: [scene] });

    await screen.findByLabelText('Duración planificada en segundos (durationSec)');
    await user.click(screen.getByRole('button', { name: 'Ajustar duración al audio' }));

    expect(
      screen.getByLabelText('Duración planificada en segundos (durationSec)'),
    ).toHaveValue(30);
  });

  it('regenera la escena parcialmente con los pasos seleccionados', async () => {
    const scene = makeScene({ id: 'scene-1', order: 0 });
    const { router, user } = await setupStudio({ scenes: [scene] });

    const tts = await screen.findByLabelText('tts (voz)');
    const transcribe = screen.getByLabelText('transcribe (subtítulos)');
    const renderStep = screen.getByLabelText('render (video)');
    expect(tts).toBeChecked();
    expect(transcribe).toBeChecked();
    expect(renderStep).toBeChecked();

    await user.click(renderStep);
    expect(renderStep).not.toBeChecked();
    await user.click(screen.getByRole('button', { name: 'Regenerar escena' }));

    await waitFor(() => expect(router.regenerateCalls).toHaveLength(1));
    expect(router.regenerateCalls[0]).toEqual({
      projectId: 'proj-1',
      sceneId: 'scene-1',
      body: { steps: ['tts', 'transcribe'] },
    });
    expect(await screen.findByText('Regeneración de escena encolada.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Regenerar escena' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Voz (tts)' })).toBeDisabled();
  });
});
