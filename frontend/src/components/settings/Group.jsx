// Settings' layout: titled groups, and the list of them that follows where you are on the page.
import { useEffect, useState } from "react";
import { HeadingLevel } from "@/components/ui/Heading.jsx";

/** The group being read: the last one whose top has scrolled past the top third of the window. */
export function useCurrentGroup(ids) {
  const [current, setCurrent] = useState(ids[0]);
  const key = ids.join(" ");
  useEffect(() => {
    let frame = 0;
    const check = () => {
      frame = 0;
      const line = window.innerHeight / 3;
      let found = ids[0];
      for (const id of ids) {
        const top = document.getElementById(id)?.getBoundingClientRect().top;
        if (top !== undefined && top <= line) found = id;
      }
      // At the very bottom, the last group can't scroll up far enough, so count it as current.
      if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) found = ids.at(-1);
      setCurrent(found);
    };
    const onScroll = () => (frame ||= requestAnimationFrame(check));
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return [current, setCurrent];
}

/** Scroll to a group (or any section with that id) and, for a group, move focus to its heading. */
export function goTo(id) {
  const heading = document.getElementById(`group-${id}`);
  (heading ?? document.getElementById(id))?.scrollIntoView?.({ block: "start" });
  if (heading?.hasAttribute("tabindex")) heading.focus({ preventScroll: true });
}

export const jump = (id) => (event) => {
  event.preventDefault();
  goTo(id);
};

/**
 * The list of groups, as large links: at the top on narrow screens, a sticky column on wide ones, marking the
 * group being read. Real links, so they also work opened in a new tab.
 */
export function Contents({ groups }) {
  const [current, setCurrent] = useCurrentGroup(groups.map(({ id }) => id));
  return (
    <nav
      aria-labelledby="contents-heading"
      className={[
        "rounded-control border-4 border-ink/15 p-6",
        "lg:sticky lg:top-6 lg:max-h-[calc(100dvh-3rem)] lg:overflow-y-auto lg:border-0 lg:p-0",
      ].join(" ")}
    >
      <h2 id="contents-heading" className="text-lead font-bold">
        On this page
      </h2>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-1">
        {groups.map(({ id, title }) => {
          const here = id === current;
          return (
            <li key={id}>
              <a
                href={`#${id}`}
                onClick={(event) => (setCurrent(id), jump(id)(event))}
                aria-current={here ? "location" : undefined}
                className={[
                  "flex min-h-16 items-center rounded-control border-4 px-5 text-lead font-bold text-ink no-underline",
                  here ? "lg:border-mint lg:bg-mint-pale" : "",
                  "border-ink bg-ground hover:bg-ground-deep",
                ].join(" ")}
              >
                {title}
              </a>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** One group of settings. Its sections' headings become h3, under the group's h2. */
export function Group({ id, title, children }) {
  return (
    <section id={id} aria-labelledby={`group-${id}`} className="flex flex-col gap-10 border-t-4 border-mint pt-8">
      <h2
        id={`group-${id}`}
        tabIndex={-1}
        className="scroll-mt-6 text-[2.5rem] leading-tight font-bold tracking-[-0.01em] outline-none"
      >
        {title}
      </h2>
      <div className="flex flex-col gap-10">
        <HeadingLevel level={3}>{children}</HeadingLevel>
      </div>
      {/* Wide screens keep the list in view, so this is only for narrower ones. */}
      <a
        href="#top"
        onClick={jump("top")}
        className="inline-flex min-h-14 items-center self-start text-lead font-bold text-ink underline underline-offset-4 lg:hidden"
      >
        Back to the top
      </a>
    </section>
  );
}
