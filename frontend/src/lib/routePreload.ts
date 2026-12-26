/** Lazy route loaders + hover-intent chunk & API prefetching. */
import { lazy } from 'react';
import { prefetchUrl } from './cache';

const loaders = {
  home: () => import('../pages/HomePage').then((m) => ({ default: m.HomePage })),
  course: () => import('../pages/CourseEntryPage').then((m) => ({ default: m.CourseEntryPage })),
  practice: () => import('../pages/PracticePage').then((m) => ({ default: m.PracticePage })),
  paths: () => import('../pages/PathsPage').then((m) => ({ default: m.PathsPage })),
  pathDetail: () => import('../pages/PathDetailPage').then((m) => ({ default: m.PathDetailPage })),
  mistakes: () => import('../pages/MistakesPage').then((m) => ({ default: m.MistakesPage })),
  diagnostic: () => import('../pages/DiagnosticPage').then((m) => ({ default: m.DiagnosticPage })),
  catalog: () => import('../pages/CatalogPage').then((m) => ({ default: m.CatalogPage })),
  dashboard: () => import('../pages/DashboardPage').then((m) => ({ default: m.DashboardPage })),
};

export const LazyHomePage = lazy(loaders.home);
export const LazyCourseEntryPage = lazy(loaders.course);
export const LazyPracticePage = lazy(loaders.practice);
export const LazyPathsPage = lazy(loaders.paths);
export const LazyPathDetailPage = lazy(loaders.pathDetail);
export const LazyMistakesPage = lazy(loaders.mistakes);
export const LazyDiagnosticPage = lazy(loaders.diagnostic);
export const LazyCatalogPage = lazy(loaders.catalog);
export const LazyDashboardPage = lazy(loaders.dashboard);

const preloaded = new Set<string>();

function preloadChunk(key: keyof typeof loaders) {
  if (preloaded.has(key)) return;
  preloaded.add(key);
  loaders[key]().catch(() => preloaded.delete(key));
}

export function prefetchRoute(path: string, effectiveOffline = false): void {
  const pause = effectiveOffline ? 'true' : 'false';
  if (path === '/') {
    preloadChunk('home');
    prefetchUrl(`/api/home?pause_ai=${pause}`);
  } else if (path === '/paths') {
    preloadChunk('paths');
    prefetchUrl('/api/paths');
  } else if (path.startsWith('/paths/')) {
    preloadChunk('pathDetail');
    const pathId = path.slice('/paths/'.length).split('?')[0];
    if (pathId) prefetchUrl(`/api/paths/${encodeURIComponent(pathId)}?pause_ai=${pause}`);
  } else if (path === '/diagnostic') {
    preloadChunk('diagnostic');
    prefetchUrl('/api/diagnostic');
  } else if (path === '/mistakes') {
    preloadChunk('mistakes');
    prefetchUrl(`/api/mistakes?lang=&query=&only_available=false&pause_ai=${pause}&wrong_page=1&due_page=1`);
  } else if (path === '/catalog') {
    preloadChunk('catalog');
    prefetchUrl('/api/catalog?query=&lang=&state=all&local_only=false&page=1&page_size=12');
  } else if (path === '/dashboard') {
    preloadChunk('dashboard');
    prefetchUrl(`/api/dashboard?pause_ai=${pause}`);
  } else if (path.startsWith('/course/')) {
    preloadChunk('course');
    preloadChunk('practice');
    const lang = path.slice('/course/'.length).split('?')[0];
    if (lang) prefetchUrl(`/api/courses/${encodeURIComponent(lang)}/topics`, 60000);
  } else if (path.startsWith('/practice/')) {
    preloadChunk('practice');
  }
}
