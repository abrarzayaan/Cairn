export default function GraphLoading() {
  return (
    <div className="mx-auto max-w-6xl animate-pulse space-y-4">
      <div className="h-8 w-56 rounded-sm bg-surface-2" />
      <div className="h-12 rounded-md bg-surface-1" />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_290px]">
        <div className="h-[420px] rounded-md bg-surface-1 sm:h-[540px]" />
        <div className="h-64 rounded-md bg-surface-1" />
      </div>
    </div>
  );
}
