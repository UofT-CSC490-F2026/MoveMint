import { Link } from "react-router-dom";
import { HeadingLevel } from "@/components/ui/Heading.jsx";
import PageTitle from "@/components/ui/PageTitle.jsx";
import { jump, useCurrentGroup } from "@/components/settings/Group.jsx";

/**
 * Clinicians: the same groups, laid out like the other clinician pages (page header, cards, base text). The
 * shared setting sections inside step down to the clinician scale through .clinician-compact (index.css).
 */
export function ClinicianSettings({ groups }) {
  const [current, setCurrent] = useCurrentGroup(groups.map(({ id }) => id));
  return (
    <div className="flex flex-col gap-6 text-base">
      <header>
        <PageTitle id="group-top" tabIndex={-1} audience="clinician" className="scroll-mt-6">
          Settings
        </PageTitle>
        <p className="mt-1 max-w-3xl text-ink-soft">
          Where unwell alerts go, your details, how MoveMint looks, and signing out.
        </p>
      </header>

      <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[14rem_minmax(0,1fr)] lg:items-start">
        <nav
          aria-labelledby="contents-heading"
          className="rounded-xl border border-ink/15 bg-white/70 p-4 lg:sticky lg:top-6"
        >
          <h2 id="contents-heading" className="text-sm font-bold text-ink-soft">
            On this page
          </h2>
          <ul className="mt-2 flex flex-wrap gap-2 lg:flex-col lg:gap-1">
            {groups.map(({ id, title }) => {
              const here = id === current;
              return (
                <li key={id}>
                  <a
                    href={`#${id}`}
                    onClick={(event) => (setCurrent(id), jump(id)(event))}
                    aria-current={here ? "location" : undefined}
                    className={[
                      "flex min-h-11 items-center rounded-lg px-3 font-bold no-underline",
                      here ? "bg-mint-pale text-mint" : "text-ink hover:bg-ground-deep",
                    ].join(" ")}
                  >
                    {title}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="clinician-compact flex flex-col gap-6">
          {groups.map(({ id, title, body }) => (
            <section
              key={id}
              id={id}
              aria-labelledby={`group-${id}`}
              className="flex scroll-mt-6 flex-col gap-5 rounded-xl border border-ink/15 bg-white/70 p-5"
            >
              <h2 id={`group-${id}`} tabIndex={-1} className="scroll-mt-6 text-xl font-bold outline-none">
                {title}
              </h2>
              <div className="flex max-w-3xl flex-col gap-6">
                <HeadingLevel level={3}>{body}</HeadingLevel>
              </div>
            </section>
          ))}
          <Link to="/clinician/patients" className="self-start font-bold text-mint">
            Back to Patients
          </Link>
        </div>
      </div>
    </div>
  );
}
