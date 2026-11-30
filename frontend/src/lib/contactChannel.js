// @ts-check
/**
 * How the emergency contact is told when the patient asks for that (the backend's notify.contact_channel):
 * "email" when they have an email address, else "text" when texts are on (GET /api/me smsEnabled) and there
 * is a phone number, else null (they can't be told, so the app doesn't offer it).
 */
export function contactChannel(contact, smsEnabled = false) {
  if (!contact?.name) return null;
  if (contact.email) return "email";
  return smsEnabled && contact.phone ? "text" : null;
}
