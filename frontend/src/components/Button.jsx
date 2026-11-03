import { forwardRef } from "react";
import { Link } from "react-router-dom";

const VARIANTS = {
  // the one primary action on a screen
  primary: "bg-mint text-ground hover:bg-mint-deep active:bg-mint-deep",
  secondary: "bg-ground text-ink border-4 border-ink hover:bg-ground-deep",
  danger: "bg-vermilion text-white hover:brightness-90",
};

const SIZES = {
  hero: "min-h-24 px-8 text-title gap-5",
  large: "min-h-16 px-7 text-lead gap-3",
};

/** Large, labelled button. Renders a router Link when `to` is given. Forwards its ref (for focus). */
const Button = forwardRef(function Button(
  { variant = "primary", size = "large", to, className = "", children, ...props },
  ref,
) {
  const classes = [
    "inline-flex items-center justify-center rounded-control font-bold no-underline transition-[background-color] duration-150",
    "disabled:cursor-not-allowed disabled:opacity-60",
    VARIANTS[variant],
    SIZES[size],
    className,
  ].join(" ");
  if (to) {
    return (
      <Link ref={ref} to={to} className={classes} {...props}>
        {children}
      </Link>
    );
  }
  return (
    <button ref={ref} type="button" className={classes} {...props}>
      {children}
    </button>
  );
});

export default Button;
