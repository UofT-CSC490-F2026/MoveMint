"""Persist which captured sessions precede a participant's reference reset."""

import json
from pathlib import Path

from data_pipeline.adapters.frontend import ID_PATTERN


class ReferenceStore:
    """Keep recordings intact; omit pre-reset sessions from future processing runs."""

    def __init__(self, path: Path):
        self.path = path
        self.excluded = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(self.excluded, dict) or any(
            not isinstance(participant, str) or not ID_PATTERN.fullmatch(participant)
            or not isinstance(sessions, list)
            or any(not isinstance(session, str) or not ID_PATTERN.fullmatch(session) for session in sessions)
            for participant, sessions in self.excluded.items()
        ):
            raise ValueError(f"{path}: invalid reference reset state")

    def session_paths(self, landing: Path, participant: str) -> list[str]:
        excluded = set(self.excluded.get(participant, []))
        return [str(path) for path in sorted((landing / participant).glob("*.json"))
                if path.stem not in excluded]

    def reset(self, landing: Path, participant: str) -> int:
        if not isinstance(participant, str) or not ID_PATTERN.fullmatch(participant):
            raise ValueError("Provide a valid participant ID, as entered in the capture form")
        sessions = {path.stem for path in (landing / participant).glob("*.json")}
        updated = {**self.excluded, participant: sorted(sessions | set(self.excluded.get(participant, [])))}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)
        self.excluded = updated
        return len(sessions)
