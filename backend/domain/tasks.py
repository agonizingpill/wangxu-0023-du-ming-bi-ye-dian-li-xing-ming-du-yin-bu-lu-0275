"""Run ranking only on a take bound to its active recording consent."""
from core.errors import DomainError
from domain import origin_provenance
from domain.suggestion_work import rank


def run(conn, kind, payload):
    if kind == "suggest_pronunciation":
        return rank(conn, payload["ref"])
    if kind == "scan_origin":
        return origin_provenance.scan_ceremony(conn, payload["ceremony"])
    raise DomainError(422, "Unknown graduation pronunciation task")
