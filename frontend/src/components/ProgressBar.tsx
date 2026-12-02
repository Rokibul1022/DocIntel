export function ProgressBar({ percent, label }: { percent: number; label: string }) {
  const running = percent < 100;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={percent}
      aria-valuemin={0}
      aria-valuemax={100}
      className="h-2 w-full overflow-hidden rounded-full bg-brand-100"
    >
      <div
        className={`relative h-full overflow-hidden rounded-full transition-all duration-700 ease-out ${
          running ? "bg-linear-to-r from-brand-500 to-busy" : "bg-good"
        }`}
        style={{ width: `${Math.max(percent, running ? 3 : 0)}%` }}
      >
        {running && (
          <span className="absolute inset-0 animate-shimmer bg-linear-to-r from-transparent via-white/60 to-transparent" />
        )}
      </div>
    </div>
  );
}
