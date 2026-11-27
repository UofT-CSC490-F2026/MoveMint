"""Recompute movement sidecars from silver, preserving frozen gold labels/splits."""

from form_analysis.movement_data import build, main

__all__ = ["build", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
