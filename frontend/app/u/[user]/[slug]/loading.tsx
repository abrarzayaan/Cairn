export default function NoteLoading() {
  return (
    <div className="mx-auto grid max-w-6xl animate-pulse grid-cols-1 gap-8 lg:grid-cols-[220px_minmax(0,1fr)_220px]">
      <div className="hidden h-72 rounded-md bg-surface-1 lg:block" />
      <div className="space-y-4">
        <div className="h-4 w-40 rounded-sm bg-surface-2" />
        <div className="h-9 w-3/4 rounded-sm bg-surface-2" />
        <div className="h-4 w-full rounded-sm bg-surface-1" />
        <div className="h-4 w-5/6 rounded-sm bg-surface-1" />
        <div className="h-40 w-full rounded-md bg-surface-1" />
      </div>
      <div className="hidden h-56 rounded-md bg-surface-1 lg:block" />
    </div>
  );
}
