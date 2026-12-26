export default function TagLoading() {
  return (
    <div className="mx-auto max-w-[68ch] animate-pulse space-y-4 py-8">
      <div className="h-8 w-40 rounded-sm bg-surface-2" />
      {[1, 2, 3, 4].map((i) => (
        <div key={i} className="h-20 rounded-md bg-surface-1" />
      ))}
    </div>
  );
}
