"""Self-service actions available without an active software entitlement."""

RESTRICTED_MEMBERSHIP_ACTIONS = frozenset(
    {
        "state",
        "accept",
        "transfer",
        "exit",
        "phone",
        "request-activation",
        "resume-invitation",
        "cancel-invitation",
    }
)
