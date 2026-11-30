// @ts-check
// An emailed invite opens /join#invite=ABCD2345. The code is after "#", so it never reaches the server or
// its logs, and opening the link only fills in the Join form: nothing is redeemed until the person
// finishes joining. The code is moved out of the address straight away (so it isn't left in the
// browser's history on a shared computer) into this tab's sessionStorage, where it waits while they
// sign in, if they already have an account.
const KEY = "movemint.invite";
const PATTERN = /(?:^#|&)invite=([A-Za-z0-9-]{4,16})(?:&|$)/;

function fromAddress() {
  const match = window.location.hash.match(PATTERN);
  return match ? match[1].replace(/-/g, "").toUpperCase() : null;
}

function saved() {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Is there an invite waiting, in the address or from earlier in this tab? (No side effects.) */
export function hasInvite() {
  return Boolean(fromAddress() || saved());
}

/** The invite code, taken out of the address if it's there. null when there's none. */
export function takeInvite() {
  const code = fromAddress();
  if (code) {
    try {
      sessionStorage.setItem(KEY, code);
    } catch {
      // storage unavailable: it still works for this page
    }
    const { pathname, search } = window.location;
    window.history.replaceState(window.history.state, "", pathname + search);
    return code;
  }
  return saved();
}

/** Joined, or the invite can't be used: stop offering it. */
export function forgetInvite() {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
}
