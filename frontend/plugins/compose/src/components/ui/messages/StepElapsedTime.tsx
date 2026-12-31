import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

const CHECK_EVERY_MS = 10_000;
const MS_PER_MINUTE = 60_000;

/**
 * How long a step has been running, in whole minutes, beside its status. It starts counting when it
 * mounts and says nothing until a minute has passed, so a quick step stays quiet.
 */
export function StepElapsedTime() {
  const t = useTranslations("compose");
  const [startedAt] = useState(() => Date.now());
  const [minutes, setMinutes] = useState(0);

  useEffect(() => {
    const timer = setInterval(
      () => setMinutes(Math.floor((Date.now() - startedAt) / MS_PER_MINUTE)),
      CHECK_EVERY_MS,
    );
    return () => clearInterval(timer);
  }, [startedAt]);

  if (minutes < 1) return null;
  return <span className="whitespace-nowrap"> · {t("stepElapsed", { minutes })}</span>;
}
