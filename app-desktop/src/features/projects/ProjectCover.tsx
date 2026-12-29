import { editorial } from '../../../../render/src/remotion/styles/editorial';
import { neobrutalism } from '../../../../render/src/remotion/styles/neobrutalism';
import {
  tokensToCssVariables,
  type StylePackTokens,
} from '../../../../render/src/remotion/styles/tokens';
import type { Project, StudioApiClient } from '../../api/client';

const STYLE_PACKS: Record<string, StylePackTokens> = {
  editorial,
  neobrutalism,
};

export function resolveProjectStylePack(project: Project): StylePackTokens {
  const storyboard = project.storyboard;
  const stylePackId =
    storyboard?.stylePack ??
    storyboard?.scenes?.[0]?.composition?.stylePack ??
    'editorial';
  return STYLE_PACKS[stylePackId] ?? editorial;
}

export function firstSceneSummary(project: Project): string {
  const storyboard = project.storyboard;
  if (storyboard && storyboard.scenes.length > 0) {
    const firstScene = [...storyboard.scenes].sort((a, b) => a.order - b.order)[0];
    const summary = firstScene?.onScreenText?.trim() || firstScene?.narration?.trim();
    if (summary) return summary;
  }
  return project.topic;
}

export interface ProjectCoverProps {
  project: Project;
  client: StudioApiClient | null;
}

export function ProjectCover({ project, client }: ProjectCoverProps) {
  if (project.cover_image_path && client) {
    return (
      <img
        src={client.buildMediaUrl(project.id, project.cover_image_path)}
        alt={`Portada de ${project.title}`}
        className="h-full w-full object-cover"
        data-testid={`project-cover-image-${project.id}`}
      />
    );
  }

  const pack = resolveProjectStylePack(project);
  const summary = firstSceneSummary(project);

  return (
    <div
      data-testid={`project-cover-auto-${project.id}`}
      data-style-pack={pack.id}
      style={tokensToCssVariables(pack)}
      className="relative flex h-full w-full flex-col justify-between overflow-hidden p-4"
      aria-label={`Portada automática de ${project.title}`}
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-8 -top-10 h-28 w-28 rounded-full"
        style={{ backgroundColor: 'var(--color-primary)', opacity: 0.85 }}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-10 -left-6 h-24 w-24 rounded-full"
        style={{ backgroundColor: 'var(--color-highlight)', opacity: 0.9 }}
      />
      <div
        className="relative flex w-full flex-1 flex-col justify-between rounded-lg p-4"
        style={{
          backgroundColor: 'var(--color-surface)',
          color: 'var(--color-ink)',
          border: 'var(--border-card-width) solid var(--border-color)',
          boxShadow: 'var(--shadow-small)',
          fontFamily: 'var(--font-body)',
        }}
      >
        <span
          className="w-fit rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
          style={{
            backgroundColor: 'var(--color-highlight)',
            color: 'var(--color-ink)',
            border: 'var(--border-thin) solid var(--border-color)',
          }}
        >
          {pack.label}
        </span>
        <p
          className="mt-2 line-clamp-3 text-sm font-semibold leading-snug"
          style={{ fontFamily: 'var(--font-heading)' }}
          title={summary}
        >
          {summary}
        </p>
      </div>
    </div>
  );
}
