"""
FastAPI Routes for Match Sequences and Tracking data.
Supports multi-match sequence resolution across Metrica Sample Game 1, Game 2,
and ready user-uploaded videos (`vid_{job_id}`).
"""

import os
from typing import Dict, List, Any, Optional, Tuple
from fastapi import APIRouter, HTTPException
from app.core.dataloader import MatchDataManager, get_match_data_manager
from app.modules.video_ingestion.video_store import default_video_store

router = APIRouter(prefix="/sequences", tags=["Sequences"])

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "metrica_sample")
MATCH_IDS = ("metrica_game_1", "metrica_game_2")
data_managers: Dict[str, MatchDataManager] = {
    match_id: get_match_data_manager(DATA_DIR, match_id=match_id)
    for match_id in MATCH_IDS
}
# Backward-compatible default manager export (metrica_game_1)
data_manager = data_managers["metrica_game_1"]


# Optional in-memory cache for video sequence metadata (always evicted on re-analyze)
_video_sequence_cache: Dict[str, Any] = {}


def evict_sequence_cache(sequence_id: str) -> None:
    """Evicts any cached tracking or metadata entries for `sequence_id`."""
    _video_sequence_cache.pop(sequence_id, None)


def get_sequence_and_manager(sequence_id: str) -> Tuple[Dict[str, Any], Any]:
    """
    Resolves a curated sequence ID across all registered MatchDataManagers
    and ready uploaded video jobs (`vid_{job_id}`).
    Raises HTTP 404 if the sequence is not found in any match or video upload.
    """
    if sequence_id.startswith("vid_"):
        video_resolved = default_video_store.get_sequence_and_manager(sequence_id)
        if video_resolved:
            return video_resolved
        raise HTTPException(status_code=404, detail=f"Sequence {sequence_id} not found")

    for manager in data_managers.values():
        seqs = manager.get_curated_sequences()
        match_seq = next((s for s in seqs if s["sequence_id"] == sequence_id), None)
        if match_seq:
            return match_seq, manager
    raise HTTPException(status_code=404, detail=f"Sequence {sequence_id} not found")


@router.get("", response_model=List[Dict[str, Any]])
def list_sequences(match_id: Optional[str] = None):
    """
    Returns the curated list of rich tactical sequences across all matches
    plus ready uploaded video sequences (`vid_{job_id}`), optionally filtered by match_id.
    """
    if match_id is not None:
        if match_id.startswith("video_"):
            job_id = match_id[6:]
            resolved = default_video_store.get_sequence_and_manager(f"vid_{job_id}")
            if not resolved:
                raise HTTPException(status_code=404, detail=f"Match {match_id} not found")
            return [resolved[0]]
        manager = data_managers.get(match_id)
        if not manager:
            raise HTTPException(status_code=404, detail=f"Match {match_id} not found")
        return manager.get_curated_sequences()

    all_sequences: List[Dict[str, Any]] = []
    for manager in data_managers.values():
        all_sequences.extend(manager.get_curated_sequences())
    all_sequences.extend(default_video_store.list_ready_sequences())
    return all_sequences


@router.get("/{sequence_id}")
def get_sequence_details(sequence_id: str):
    """
    Returns metadata for a specific tactical sequence.
    """
    match_seq, _ = get_sequence_and_manager(sequence_id)
    return match_seq


@router.get("/{sequence_id}/tracking")
def get_sequence_tracking_data(
    sequence_id: str,
    fps: float = 25.0
):
    """
    Loads full synchronized frame tracking, ball coordinates, and events for the sequence.
    """
    match_seq, manager = get_sequence_and_manager(sequence_id)

    tracking_data = manager.get_sequence_tracking(
        start_frame=match_seq["start_frame"],
        end_frame=match_seq["end_frame"],
        fps=float(fps)
    )
    return {
        "sequence": match_seq,
        "tracking": tracking_data
    }
