/** Layout-matched shimmer skeletons to eliminate blank loading flashes. */

export function HomeSkeleton() {
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4 border-b border-[#102821]/8 pb-4">
        <div className="flex items-center gap-3">
          <div className="skeleton-bar h-6 w-28 rounded-lg" />
          <div className="skeleton-bar h-4 w-44 rounded-md" />
        </div>
        <div className="skeleton-bar h-8 w-28 rounded-lg" />
      </div>
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="skeleton-bar h-52 rounded-xl lg:col-span-8" />
        <div className="skeleton-bar h-52 rounded-xl lg:col-span-4" />
      </div>
      <div className="space-y-3">
        <div className="skeleton-bar h-4 w-28 rounded-md" />
        <div className="grid gap-3 md:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="skeleton-bar h-28 rounded-xl" />
          ))}
        </div>
      </div>
      <div className="space-y-3">
        <div className="skeleton-bar h-4 w-28 rounded-md" />
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton-bar h-16 rounded-xl" />
          ))}
        </div>
      </div>
    </div>
  );
}

export function DiagnosticSkeleton() {
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <div className="space-y-2 border-b border-[#102821]/8 pb-4">
        <div className="skeleton-bar h-7 w-36 rounded-lg" />
        <div className="skeleton-bar h-4 w-80 rounded-md" />
      </div>
      <div className="skeleton-bar h-20 rounded-xl" />
      <div className="skeleton-bar h-72 rounded-xl" />
    </div>
  );
}

export function PracticeSkeleton() {
  return (
    <div className="space-y-3">
      <div className="skeleton-bar h-11 rounded-xl" />
      <div className="grid gap-3 lg:grid-cols-12">
        <div className="skeleton-bar h-[calc(100vh-140px)] min-h-[500px] rounded-xl lg:col-span-5" />
        <div className="space-y-3 lg:col-span-7">
          <div className="skeleton-bar h-[340px] rounded-xl" />
          <div className="skeleton-bar h-[220px] rounded-xl" />
        </div>
      </div>
    </div>
  );
}

export function DashboardSkeleton() {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#102821]/8 pb-4">
        <div className="space-y-2">
          <div className="skeleton-bar h-6 w-28 rounded-lg" />
          <div className="skeleton-bar h-4 w-56 rounded-md" />
        </div>
        <div className="skeleton-bar h-9 w-72 rounded-xl" />
      </div>
      <div className="skeleton-bar h-20 rounded-xl" />
      <div className="skeleton-bar h-52 rounded-xl" />
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="skeleton-bar h-52 rounded-xl lg:col-span-7" />
        <div className="skeleton-bar h-52 rounded-xl lg:col-span-5" />
      </div>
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
      <div className="skeleton-bar h-12 rounded-xl" />
      <div className="grid gap-3 md:grid-cols-2">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="skeleton-bar h-36 rounded-xl" />
        ))}
      </div>
    </div>
  );
}
