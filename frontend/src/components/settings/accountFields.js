// Checks and messages the account sections share.
import { ApiError } from "@/api/index.js";
import { AuthFailure } from "@/auth/providers.js";

export const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const SIX_DIGITS = /^\d{6}$/;

export const message = (failure) =>
  failure instanceof AuthFailure || failure instanceof ApiError
    ? failure.message
    : "Something went wrong. Please try again.";
