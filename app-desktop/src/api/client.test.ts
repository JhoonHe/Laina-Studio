import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Storyboard } from '../types/storyboard.generated';
import { StudioApiClient } from './client';
import { ApiClientError } from './errors';

const BASE_URL = 'http://127.0.0.1:8765';
const TOKEN = 'tok en?x';
const SAMPLE_STORYBOARD = {
  schema_version: '1.0.0',
  id: 'storyboard-test',
} as unknown as Storyboard;

function createClient(): StudioApiClient {
  return new StudioApiClient({ baseUrl: BASE_URL, token: TOKEN });
}

interface MockResponse {
  status: number;
  body?: unknown;
}

function jsonResponse(status: number, body?: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    text: async () => (body === undefined ? '' : JSON.stringify(body)),
  } as unknown as Response;
}

function stubFetch(response: MockResponse | (() => MockResponse)) {
  const fn = vi.fn(
    async (_input: RequestInfo | URL, _init?: RequestInit): Promise<Response> => {
      const r = typeof response === 'function' ? response() : response;
      return jsonResponse(r.status, r.body);
    },
  );
  vi.stubGlobal('fetch', fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('StudioApiClient', () => {
  it('envía Authorization Bearer y Content-Type en createProject', async () => {
    const fetchMock = stubFetch({ status: 201, body: {} });
    const client = createClient();
    const body = {
      topic: 'Un tema de prueba',
      title: null,
      targetDurationSec: 45,
      fps: 30 as const,
    };
    await client.createProject(body);

    const [, init] = fetchMock.mock.calls[0];
    const headers = init?.headers as Headers;
    expect(headers.get('Authorization')).toBe(`Bearer ${TOKEN}`);
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(init?.body).toBe(JSON.stringify(body));
  });

  const endpointCases: Array<{
    name: string;
    call: (c: StudioApiClient) => Promise<unknown>;
    method: string;
    path: string;
  }> = [
    { name: 'getHealth', call: (c) => c.getHealth(), method: 'GET', path: '/health' },
    { name: 'postShutdown', call: (c) => c.postShutdown(), method: 'POST', path: '/shutdown' },
    { name: 'getCatalog', call: (c) => c.getCatalog(), method: 'GET', path: '/catalog' },
    { name: 'listProjects', call: (c) => c.listProjects(), method: 'GET', path: '/projects' },
    {
      name: 'createProject',
      call: (c) =>
        c.createProject({
          topic: 'Un tema de prueba',
          title: null,
          targetDurationSec: 45,
          fps: 30,
        }),
      method: 'POST',
      path: '/projects',
    },
    { name: 'getProject', call: (c) => c.getProject('p1'), method: 'GET', path: '/projects/p1' },
    {
      name: 'updateProject',
      call: (c) => c.updateProject('p1', { title: 'Nuevo título' }),
      method: 'PATCH',
      path: '/projects/p1',
    },
    {
      name: 'uploadProjectCover',
      call: (c) => c.uploadProjectCover('p1', new Blob(['png'], { type: 'image/png' })),
      method: 'POST',
      path: '/projects/p1/cover',
    },
    {
      name: 'deleteProjectCover',
      call: (c) => c.deleteProjectCover('p1'),
      method: 'DELETE',
      path: '/projects/p1/cover',
    },
    {
      name: 'generateProjectScript',
      call: (c) => c.generateProjectScript('p1'),
      method: 'POST',
      path: '/projects/p1/script:generate',
    },
    {
      name: 'importProjectScript',
      call: (c) => c.importProjectScript('p1', SAMPLE_STORYBOARD),
      method: 'POST',
      path: '/projects/p1/script:import',
    },
    {
      name: 'listProjectScenes',
      call: (c) => c.listProjectScenes('p1'),
      method: 'GET',
      path: '/projects/p1/scenes',
    },
    {
      name: 'updateScene',
      call: (c) => c.updateScene('p1', 's1', { narration: 'Hola mundo' }),
      method: 'PATCH',
      path: '/projects/p1/scenes/s1',
    },
    {
      name: 'regenerateScene',
      call: (c) => c.regenerateScene('p1', 's1'),
      method: 'POST',
      path: '/projects/p1/scenes/s1/regenerate',
    },
    { name: 'listJobs', call: (c) => c.listJobs(), method: 'GET', path: '/jobs' },
    {
      name: 'createJob',
      call: (c) => c.createJob({ project_id: 'p1', type: 'full_pipeline', scene_ids: null }),
      method: 'POST',
      path: '/jobs',
    },
    { name: 'getJob', call: (c) => c.getJob('j1'), method: 'GET', path: '/jobs/j1' },
    {
      name: 'cancelJob',
      call: (c) => c.cancelJob('j1'),
      method: 'POST',
      path: '/jobs/j1/cancel',
    },
    {
      name: 'retryJob',
      call: (c) => c.retryJob('j1'),
      method: 'POST',
      path: '/jobs/j1/retry',
    },
  ];

  it.each(endpointCases)('$name → $method $path', async ({ call, method, path }) => {
    const fetchMock = stubFetch({ status: 200, body: {} });
    const client = createClient();
    await call(client);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE_URL}${path}`);
    expect(init?.method ?? 'GET').toBe(method);
  });

  it('importProjectScript envía el storyboard como JSON con Bearer', async () => {
    const fetchMock = stubFetch({ status: 200, body: {} });
    const client = createClient();
    await client.importProjectScript('p1', SAMPLE_STORYBOARD);

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE_URL}/projects/p1/script:import`);
    expect(init?.method).toBe('POST');
    expect(init?.body).toBe(JSON.stringify(SAMPLE_STORYBOARD));
    const headers = init?.headers as Headers;
    expect(headers.get('Authorization')).toBe(`Bearer ${TOKEN}`);
    expect(headers.get('Content-Type')).toBe('application/json');
  });

  it('deleteProject maneja 204 sin cuerpo', async () => {
    const fetchMock = stubFetch({ status: 204 });
    const client = createClient();
    await expect(client.deleteProject('p1')).resolves.toBeUndefined();

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE_URL}/projects/p1`);
    expect(init?.method).toBe('DELETE');
  });

  it('listJobs añade query params project_id y status', async () => {
    const fetchMock = stubFetch({ status: 200, body: { schema_version: '1.0.0', items: [] } });
    const client = createClient();
    await client.listJobs({ project_id: 'p1', status: 'running' });

    const [url] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE_URL}/jobs?project_id=p1&status=running`);
  });

  it('traduce ErrorResponse a ApiClientError', async () => {
    stubFetch({
      status: 404,
      body: {
        schema_version: '1.0.0',
        code: 'NOT_FOUND',
        message: 'Proyecto no encontrado',
        details: 'detalle técnico',
      },
    });
    const client = createClient();

    const error = await client.getProject('missing').catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiClientError);
    const apiError = error as ApiClientError;
    expect(apiError.status).toBe(404);
    expect(apiError.code).toBe('NOT_FOUND');
    expect(apiError.message).toBe('Proyecto no encontrado');
    expect(apiError.details).toBe('detalle técnico');
  });

  it('usa un mensaje por defecto cuando el cuerpo no es un ErrorResponse', async () => {
    stubFetch({ status: 500, body: 'fallo interno' });
    const client = createClient();

    const error = await client.getHealth().catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiClientError);
    const apiError = error as ApiClientError;
    expect(apiError.status).toBe(500);
    expect(apiError.code).toBe('HTTP_ERROR');
    expect(apiError.message).toBe('fallo interno');
  });

  it('uploadProjectCover envía la imagen con su Content-Type y Bearer', async () => {
    const fetchMock = stubFetch({ status: 200, body: {} });
    const client = createClient();
    const image = new Blob(['png-bytes'], { type: 'image/png' });
    await client.uploadProjectCover('p1', image);

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`${BASE_URL}/projects/p1/cover`);
    expect(init?.method).toBe('POST');
    expect(init?.body).toBe(image);
    const headers = init?.headers as Headers;
    expect(headers.get('Authorization')).toBe(`Bearer ${TOKEN}`);
    expect(headers.get('Content-Type')).toBe('image/png');
  });

  it('buildMediaUrl sirve también la portada relativa del workspace', () => {
    const client = createClient();
    const url = client.buildMediaUrl('p1', 'cover.png');

    expect(url).toBe(
      `${BASE_URL}/projects/p1/media?path=${encodeURIComponent(
        'cover.png',
      )}&token=${encodeURIComponent(TOKEN)}`,
    );
  });

  it('buildMediaUrl codifica path y token', () => {
    const client = createClient();
    const url = client.buildMediaUrl('p1', 'audio/escena-01.wav');

    expect(url).toBe(
      `${BASE_URL}/projects/p1/media?path=${encodeURIComponent(
        'audio/escena-01.wav',
      )}&token=${encodeURIComponent(TOKEN)}`,
    );
  });
});
