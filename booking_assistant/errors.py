"""Errors the agents can explain to the person."""


class RuleError(Exception):
    """A booking rule said no (slot full, no such lesson, ...). The message is safe to show the model."""
