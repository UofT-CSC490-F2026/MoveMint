import { createContext, useContext } from "react";

const Level = createContext(2);

/**
 * Sections are used on more than one page: on Help they sit right under the page title (h2), and in
 * Settings they sit inside a group (h3). Wrap a group in <HeadingLevel level={3}> and its sections follow.
 */
export function HeadingLevel({ level, children }) {
  return <Level.Provider value={level}>{children}</Level.Provider>;
}

/** A section heading at the surrounding level (h2 by default), or at `level` when given. */
export default function Heading({ level, className = "text-title font-bold", ...props }) {
  const around = useContext(Level);
  const Tag = `h${level ?? around}`;
  return <Tag className={className} {...props} />;
}
