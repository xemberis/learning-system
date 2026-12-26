import { Suspense } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppProvider } from './context/AppContext';
import { AppShell } from './components/AppShell';
import {
  CardsSkeleton,
  DashboardSkeleton,
  DiagnosticSkeleton,
  HomeSkeleton,
  PracticeSkeleton,
} from './components/Skeleton';
import {
  LazyCatalogPage,
  LazyCourseEntryPage,
  LazyDashboardPage,
  LazyDiagnosticPage,
  LazyHomePage,
  LazyMistakesPage,
  LazyPathDetailPage,
  LazyPathsPage,
  LazyPracticePage,
} from './lib/routePreload';

export default function App() {
  return (
    <BrowserRouter>
      <AppProvider>
        <AppShell>
          <Routes>
            <Route
              path="/"
              element={
                <Suspense fallback={<HomeSkeleton />}>
                  <LazyHomePage />
                </Suspense>
              }
            />
            <Route
              path="/course/:lang"
              element={
                <Suspense fallback={<PracticeSkeleton />}>
                  <LazyCourseEntryPage />
                </Suspense>
              }
            />
            <Route
              path="/practice/:lang/*"
              element={
                <Suspense fallback={<PracticeSkeleton />}>
                  <LazyPracticePage />
                </Suspense>
              }
            />
            <Route
              path="/paths"
              element={
                <Suspense fallback={<CardsSkeleton />}>
                  <LazyPathsPage />
                </Suspense>
              }
            />
            <Route
              path="/paths/:pathId"
              element={
                <Suspense fallback={<CardsSkeleton />}>
                  <LazyPathDetailPage />
                </Suspense>
              }
            />
            <Route
              path="/mistakes"
              element={
                <Suspense fallback={<CardsSkeleton />}>
                  <LazyMistakesPage />
                </Suspense>
              }
            />
            <Route
              path="/diagnostic"
              element={
                <Suspense fallback={<DiagnosticSkeleton />}>
                  <LazyDiagnosticPage />
                </Suspense>
              }
            />
            <Route
              path="/catalog"
              element={
                <Suspense fallback={<CardsSkeleton />}>
                  <LazyCatalogPage />
                </Suspense>
              }
            />
            <Route
              path="/dashboard"
              element={
                <Suspense fallback={<DashboardSkeleton />}>
                  <LazyDashboardPage />
                </Suspense>
              }
            />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AppShell>
      </AppProvider>
    </BrowserRouter>
  );
}
