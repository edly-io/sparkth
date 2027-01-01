import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";

const MS_PER_MINUTE = 60_000;

/**
 * How long a step has been running, in whole minutes, beside its status. It starts counting when it
 * mounts and says nothing until a minute has passed, so a quick step stays quiet.
 *
 * The count moves on each whole minute, and is recomputed at once when a hidden tab becomes visible,
 * because browsers delay timers in hidden tabs.
 */
export function StepElapsedTime() {
  const t = useTranslations("compose");
  const [startedAt] = useState(() => Date.now());
  const [minutes, setMinutes] = useState(0);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;

    const tick = () => {
      const elapsed = Date.now() - startedAt;
      setMinutes(Math.floor(elapsed / MS_PER_MINUTE));
      timer = setTimeout(tick, MS_PER_MINUTE - (elapsed % MS_PER_MINUTE));
    };
    const catchUpWhenVisible = () => {
      if (document.visibilityState !== "visible") return;
      clearTimeout(timer);
      tick();
    };

    timer = setTimeout(tick, MS_PER_MINUTE);
    document.addEventListener("visibilitychange", catchUpWhenVisible);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", catchUpWhenVisible);
    };
  }, [startedAt]);

  if (minutes < 1) return null;
  return <span className="whitespace-nowrap"> · {t("stepElapsed", { minutes })}</span>;
}
