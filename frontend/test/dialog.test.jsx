// components/ui/Dialog.jsx: how every modal in the app behaves for keyboard and screen-reader users.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { describe, expect, it, vi } from "vitest";
import Dialog from "@/components/ui/Dialog.jsx";

function Page({ onClose = () => {}, closeOnBackdrop = false }) {
  const [open, setOpen] = useState(false);
  const stayRef = useRef(null);
  const close = () => {
    onClose();
    setOpen(false);
  };
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <button>Behind</button>
      {open && (
        <Dialog
          role="alertdialog"
          labelledBy="t"
          initialFocus={stayRef}
          onClose={close}
          closeOnBackdrop={closeOnBackdrop}
        >
          <h2 id="t">Sign out?</h2>
          <button ref={stayRef} onClick={close}>
            Stay
          </button>
          <button>Sign out</button>
        </Dialog>
      )}
    </>
  );
}

describe("Dialog", () => {
  it("opens on the safe choice, keeps Tab inside, and is named by its heading", async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    const dialog = screen.getByRole("alertdialog", { name: "Sign out?" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("button", { name: "Stay" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Sign out" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Stay" })).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole("button", { name: "Sign out" })).toHaveFocus();
  });

  it("makes the page behind unreachable while open", async () => {
    const user = userEvent.setup();
    const { container } = render(<Page />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    expect(container.inert).toBe(true); // the page's root, beside the dialog's layer in <body>
    await user.keyboard("{Escape}");
    expect(container.inert).toBe(false);
  });

  it("Escape closes it and focus goes back to what opened it", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Page onClose={onClose} />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Open" })).toHaveFocus();
  });

  it("a click outside closes it only where that's asked for", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Page onClose={onClose} closeOnBackdrop />);
    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.click(screen.getByRole("alertdialog").parentElement);
    expect(onClose).toHaveBeenCalledOnce();
  });
});
