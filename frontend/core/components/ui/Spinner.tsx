import { Loader2 } from "lucide-react";

const sizeClasses = {
  sm: "w-4 h-4",
  md: "h-6 w-6",
  lg: "h-10 w-10",
} as const;

interface SpinnerProps {
  size?: keyof typeof sizeClasses;
  className?: string;
}

export function Spinner({ size = "lg", className = "" }: SpinnerProps) {
  return <Loader2 className={`${sizeClasses[size]} animate-spin text-primary-500 ${className}`} />;
}

/** The spinner a page shows while it loads, centred with room above and below. */
export function PageSpinner() {
  return (
    <div className="flex justify-center py-24">
      <Spinner />
    </div>
  );
}

/** The spinner a part of a page shows while it loads, announced as `label`. */
export function SectionSpinner({ label }: { label: string }) {
  return (
    <div role="status" aria-label={label} className="flex justify-center py-8">
      <Spinner size="md" />
    </div>
  );
}
