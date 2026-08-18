export function gradeTone(grade: string) {
  if (grade === "A") return "border-accent/40 bg-accentSoft/70 text-accent";
  if (grade === "B") return "border-line bg-surface text-ink";
  if (grade === "C") return "border-line bg-canvas text-mist";
  if (grade === "D" || grade === "F") return "border-danger/40 bg-danger/10 text-danger";
  return "border-line bg-surface text-mist";
}

export function GradeBadge({
  label,
  grade,
  compact,
}: {
  label?: string;
  grade: string;
  compact?: boolean;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md border font-semibold ${gradeTone(grade)} ${
        compact ? "px-1.5 py-0 text-[11px]" : "px-2 py-0.5 text-xs"
      }`}
    >
      {label ? <span className="font-medium opacity-80">{label}</span> : null}
      {grade}
    </span>
  );
}
