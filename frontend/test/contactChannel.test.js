// How a fall or unwell alert reaches the emergency contact. It must match the backend's
// notify.contact_channel, or the app offers an alert the server can't send (or hides one it can).
import { describe, expect, it } from "vitest";
import { contactChannel } from "@/lib/contactChannel.js";

describe("contactChannel", () => {
  it("is email whenever the contact has an email address", () => {
    expect(contactChannel({ name: "Daniel", email: "d@example.com" })).toBe("email");
    expect(contactChannel({ name: "Daniel", email: "d@example.com", phone: "4165550100" }, true)).toBe("email");
  });

  it("is text only when texts are on and there is a phone number", () => {
    expect(contactChannel({ name: "Daniel", phone: "4165550100" }, true)).toBe("text");
    expect(contactChannel({ name: "Daniel", phone: "4165550100" }, false)).toBeNull();
    expect(contactChannel({ name: "Daniel", phone: "4165550100" })).toBeNull(); // texts are off by default
    expect(contactChannel({ name: "Daniel" }, true)).toBeNull();
  });

  it("is null when there is no contact, or the contact has no name", () => {
    expect(contactChannel(null)).toBeNull();
    expect(contactChannel(undefined, true)).toBeNull();
    expect(contactChannel({ email: "d@example.com" })).toBeNull();
    expect(contactChannel({ name: "", email: "d@example.com" })).toBeNull();
  });
});
