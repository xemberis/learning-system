/** Layout-matched shimmer skeletons to eliminate blank loading flashes. */

export function HomeSkeleton() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div className="space-y-2">
          <div className="skeleton-bar h-6 w-48 rounded-lg" />
          <div className="skeleton-bar h-4 w-72 rounded-md" />
        </div>
        <div className="skeleton-bar h-9 w-32 rounded-xl" />
      </div>
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="skeleton-bar h-56 rounded-2xl lg:col-span-7" />
        <div className="grid grid-cols-2 gap-3 lg:col-span-5">
          <div className="skeleton-bar h-[106px] rounded-2xl" />
          <div className="skeleton-bar h-[106px] rounded-2xl" />
          <div className="skeleton-bar h-[106px] rounded-2xl" />
          <div className="skeleton-bar h-[106px] rounded-2xl" />
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="skeleton-bar h-32 rounded-2xl" />
        ))}
      </div>
    </div>
  );
}

export function DiagnosticSkeleton() {
  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <div className="space-y-2">
        <div className="skeleton-bar h-7 w-40 rounded-lg" />
        <div className="skeleton-bar h-4 w-80 rounded-md" />
      </div>
      <div className="skeleton-bar h-14 rounded-2xl" />
      <div className="skeleton-bar h-72 rounded-2xl" />
    </div>
  );
}

export function PracticeSkeleton() {
  return (
    <div className="space-y-3">
      <div className="skeleton-bar h-11 rounded-2xl" />
      <div className="grid gap-3 lg:grid-cols-12">
        <div className="skeleton-bar h-[calc(100vh-140px)] min-h-[500px] rounded-2xl lg:col-span-5" />
        <div className="space-y-3 lg:col-span-7">
          <div className="skeleton-bar h-[340px] rounded-2xl" />
          <div className="skeleton-bar h-[220px] rounded-2xl" />
        </div>
      </div>
    </div>
  );
}

export function DashboardSkeleton() {
  return (
    <div className="space-y-5">
      <div className="skeleton-bar h-8 w-44 rounded-lg" />
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="skeleton-bar h-24 rounded-2xl" />
        ))}
      </div>
      <div className="skeleton-bar h-10 w-80 rounded-xl" />
      <div className="skeleton-bar h-56 rounded-2xl" />
    </div>
  );
}

export function CardsSkeleton() {
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="skeleton-bar h-7 w-44 rounded-lg" />
        <div className="skeleton-bar h-4 w-72 rounded-md" />
      </div>
      <div className="skeleton-bar h-12 rounded-2xl" />
      <div className="grid gap-3 md:grid-cols-2">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="skeleton-bar h-36 rounded-2xl" />
        ))}
      </div>
    </div>
  );
}
