export default function ProfileLoading() {
  return (
    <div className="mx-auto max-w-6xl animate-pulse space-y-6">
      <div className="h-32 rounded-md bg-surface-1" />
      <div className="h-36 rounded-md bg-surface-1" />
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
        <div className="hidden h-64 rounded-md bg-surface-1 lg:block" />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-36 rounded-md bg-surface-1" />
          ))}
        </div>
      </div>
    </div>
  );
}
