/** An option's name, with a line of detail under it when there is one. */
export function OptionText({ name, detail }: { name: string; detail: string | null }) {
  return (
    <span className="min-w-0 flex-1 break-words">
      <span className="block text-sm font-medium text-foreground">{name}</span>
      {detail && <span className="block text-[13px] text-muted-foreground">{detail}</span>}
    </span>
  );
}
