export default function BookLoading() {
  return (
    <div className="mx-auto max-w-4xl animate-pulse space-y-6">
      <div className="h-32 rounded-md bg-surface-1" />
      <div className="space-y-2.5">
        {[1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="h-14 rounded-md bg-surface-1" />
        ))}
      </div>
    </div>
  );
}
