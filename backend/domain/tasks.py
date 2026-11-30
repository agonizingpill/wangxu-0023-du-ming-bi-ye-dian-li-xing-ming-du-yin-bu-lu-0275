"""Run ranking only on a take bound to its active recording consent."""
from core.errors import DomainError
from domain.suggestion_work import rank


def run(conn, kind, payload):
    if kind == "suggest_pronunciation":
        return rank(conn, payload["ref"])
    raise DomainError(422, "Unknown graduation pronunciation task")
