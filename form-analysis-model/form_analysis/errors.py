"""Domain errors safe to display at the feedback boundary."""


class FeedbackError(RuntimeError):
    """A configuration, API or response failure suitable for display without secrets."""
