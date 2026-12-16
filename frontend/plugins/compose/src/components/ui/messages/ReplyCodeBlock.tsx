import type { ComponentProps } from "react";
import type { ExtraProps } from "react-markdown";

const PROPOSED_CALL_LANGUAGE = "language-proposed-call";

/**
 * A code block of a reply.
 *
 * A block tagged as a proposed call is collapsed under the name of its tool, which follows the
 * tag. Any other block is shown as it is.
 */
export function ReplyCodeBlock({ node, children, ...props }: ComponentProps<"pre"> & ExtraProps) {
  const code = node?.children[0];
  const classNames = code?.type === "element" ? code.properties.className : undefined;
  if (
    code?.type !== "element" ||
    !Array.isArray(classNames) ||
    !classNames.includes(PROPOSED_CALL_LANGUAGE)
  ) {
    return <pre {...props}>{children}</pre>;
  }
  return (
    <details className="group my-3 overflow-hidden rounded-md border border-neutral-200 dark:border-neutral-700">
      <summary className="cursor-pointer bg-neutral-100 px-3 py-1.5 font-mono text-xs font-semibold text-neutral-700 group-open:border-b group-open:border-neutral-200 dark:bg-neutral-800 dark:text-neutral-200 dark:group-open:border-neutral-700">
        {code.data?.meta}
      </summary>
      <pre
        {...props}
        className="m-0 bg-neutral-50 px-3 py-2 text-sm whitespace-pre-wrap break-all dark:bg-neutral-900"
      >
        {children}
      </pre>
    </details>
  );
}
