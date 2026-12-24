"""
Deterministic Spatial Tactical Role Resolver (Phase 9).

Classifies every tracked player in a sequence from median (x, y) coordinates
relative to their team's own goal and facing direction, producing human-readable
TV-commentary labels (e.g. "Home Right-Back" / "RB", "Away Left Winger" / "LW")
without altering internal `player_id` keys used for tracking and SQLite storage.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union
import numpy as np

from app.core.pitch import PITCH_DIMS

PITCH_CENTER_Y = PITCH_DIMS.width / 2.0  # 34.0 m


def _extract_gk_set(
    goalkeeper_ids: Optional[Union[Iterable[str], Dict[str, Optional[str]]]]
) -> Set[str]:
    if goalkeeper_ids is None:
        return set()
    if isinstance(goalkeeper_ids, dict):
        return {str(v) for v in goalkeeper_ids.values() if v}
    return {str(v) for v in goalkeeper_ids if v}


def _classify_backline(
    players: List[Tuple[str, float, float]]
) -> List[Tuple[str, str, str]]:
    """
    Assigns roles inside the backline.
    Each item in `players` is (player_id, depth_from_own_goal, lat_signed).
    `lat_signed > 0` = team's Left; `lat_signed < 0` = team's Right.
    """
    wide_left = sorted([p for p in players if p[2] >= 12.0], key=lambda p: -p[2])
    wide_right = sorted([p for p in players if p[2] <= -12.0], key=lambda p: p[2])
    central = sorted([p for p in players if -12.0 < p[2] < 12.0], key=lambda p: -p[2])

    out: List[Tuple[str, str, str]] = []
    for pid, _, _ in wide_left:
        out.append((pid, "Left-Back", "LB"))
    for pid, _, _ in wide_right:
        out.append((pid, "Right-Back", "RB"))

    if len(central) == 1:
        out.append((central[0][0], "Central Defender", "CB"))
    elif len(central) == 2:
        out.append((central[0][0], "Left Center-Back", "LCB"))
        out.append((central[1][0], "Right Center-Back", "RCB"))
    elif len(central) >= 3:
        out.append((central[0][0], "Left Center-Back", "LCB"))
        for mid_p in central[1:-1]:
            out.append((mid_p[0], "Central Defender", "CB"))
        out.append((central[-1][0], "Right Center-Back", "RCB"))

    return out


def _classify_midfield(
    players: List[Tuple[str, float, float]],
    has_forwards: bool,
) -> List[Tuple[str, str, str]]:
    wide_left = sorted([p for p in players if p[2] >= 10.0], key=lambda p: -p[2])
    wide_right = sorted([p for p in players if p[2] <= -10.0], key=lambda p: p[2])
    central = sorted([p for p in players if -10.0 < p[2] < 10.0], key=lambda p: p[1])  # deepest first

    out: List[Tuple[str, str, str]] = []
    for pid, _, _ in wide_left:
        out.append((pid, "Left Midfielder", "LM"))
    for pid, _, _ in wide_right:
        out.append((pid, "Right Midfielder", "RM"))

    if len(central) == 1:
        role, code = ("Holding Midfielder", "DM") if has_forwards else ("Central Midfielder", "CM")
        out.append((central[0][0], role, code))
    elif len(central) == 2:
        out.append((central[0][0], "Holding Midfielder", "DM"))
        out.append((central[1][0], "Central Midfielder", "CM"))
    elif len(central) >= 3:
        out.append((central[0][0], "Holding Midfielder", "DM"))
        for mid_p in central[1:-1]:
            out.append((mid_p[0], "Central Midfielder", "CM"))
        out.append((central[-1][0], "Attacking Midfielder", "AM"))

    return out


def _classify_forwards(
    players: List[Tuple[str, float, float]]
) -> List[Tuple[str, str, str]]:
    wide_left = sorted([p for p in players if p[2] >= 11.0], key=lambda p: -p[2])
    wide_right = sorted([p for p in players if p[2] <= -11.0], key=lambda p: p[2])
    central = sorted([p for p in players if -11.0 < p[2] < 11.0], key=lambda p: -p[1])  # highest first

    out: List[Tuple[str, str, str]] = []
    for pid, _, _ in wide_left:
        out.append((pid, "Left Winger", "LW"))
    for pid, _, _ in wide_right:
        out.append((pid, "Right Winger", "RW"))

    if len(central) == 1:
        out.append((central[0][0], "Striker", "ST"))
    elif len(central) == 2:
        out.append((central[0][0], "Striker", "ST"))
        out.append((central[1][0], "Central Forward", "CF"))
    elif len(central) >= 3:
        out.append((central[0][0], "Striker", "ST"))
        for extra in central[1:]:
            out.append((extra[0], "Central Forward", "CF"))

    return out


def _disambiguate_team_roles(
    team: str,
    raw_roles: List[Tuple[str, str, str]],
    lat_map: Dict[str, float],
) -> Dict[str, Dict[str, str]]:
    """
    Guarantees zero duplicate `full_label` values within the same team by
    disambiguating via lateral side or ordinal number (never raw tracker IDs).
    """
    by_role: Dict[str, List[Tuple[str, str, str]]] = defaultdict(list)
    for item in raw_roles:
        by_role[item[1]].append(item)

    result: Dict[str, Dict[str, str]] = {}
    for role_name, group in by_role.items():
        if len(group) == 1:
            pid, role, code = group[0]
            result[pid] = {
                "role": role,
                "short_code": code,
                "full_label": f"{team} {role}",
                "possessive_label": f"{team}'s {role}",
            }
            continue

        # Sort left-to-right (descending lat_signed) for deterministic disambiguation
        sorted_grp = sorted(group, key=lambda item: -lat_map.get(item[0], 0.0))
        already_sided = role_name.startswith(("Left", "Right"))

        if len(sorted_grp) == 2 and not already_sided:
            for side_prefix, suffix_num, (pid, role, code) in zip(
                ("Left-Side ", "Right-Side "),
                ("1", "2"),
                sorted_grp,
            ):
                new_role = f"{side_prefix}{role}"
                new_code = f"{code}{suffix_num}"
                result[pid] = {
                    "role": new_role,
                    "short_code": new_code,
                    "full_label": f"{team} {new_role}",
                    "possessive_label": f"{team}'s {new_role}",
                }
        else:
            for idx, (pid, role, code) in enumerate(sorted_grp, start=1):
                new_role = f"{role} {idx}"
                new_code = f"{code}{idx}"
                result[pid] = {
                    "role": new_role,
                    "short_code": new_code,
                    "full_label": f"{team} {new_role}",
                    "possessive_label": f"{team}'s {new_role}",
                }

    return result


def assign_sequence_role_labels(
    frames: List[Dict[str, Any]],
    defending_team: str = "Home",
    defending_goal_x: float = 0.0,
    goalkeeper_ids: Optional[Union[Iterable[str], Dict[str, Optional[str]]]] = None,
) -> Dict[str, Dict[str, str]]:
    """
    Assigns deterministic spatial tactical role labels to every tracked player
    across `frames` based on median (x, y) relative to their own goal line.

    Returns a dict keyed by `player_id`:
      {
        "role": "Right-Back",
        "short_code": "RB",
        "full_label": "Home Right-Back",
        "possessive_label": "Home's Right-Back",
      }
    """
    if not frames:
        return {}

    gk_set = _extract_gk_set(goalkeeper_ids)
    attacking_team = "Away" if defending_team == "Home" else "Home"
    team_goal_x = {
        defending_team: float(defending_goal_x),
        attacking_team: float(PITCH_DIMS.length - float(defending_goal_x)),
    }

    all_labels: Dict[str, Dict[str, str]] = {}

    for team, team_key in (("Home", "home_players"), ("Away", "away_players")):
        own_gx = team_goal_x[team]
        xs_by_pid: Dict[str, List[float]] = defaultdict(list)
        ys_by_pid: Dict[str, List[float]] = defaultdict(list)

        for f in frames:
            for p in f.get(team_key, []):
                pid = p.get("player_id")
                px, py = p.get("x"), p.get("y")
                if pid is None or px is None or py is None:
                    continue
                if str(pid).startswith("Official") or str(p.get("team", "")) == "Official":
                    continue
                xs_by_pid[str(pid)].append(float(px))
                ys_by_pid[str(pid)].append(float(py))

        if not xs_by_pid:
            continue

        # Compute depth from own goal & signed lateral coordinate (+ = team's Left, - = team's Right)
        outfield: List[Tuple[str, float, float]] = []
        raw_roles: List[Tuple[str, str, str]] = []
        lat_map: Dict[str, float] = {}

        defending_left_goal = own_gx <= (PITCH_DIMS.length / 2.0)

        for pid in sorted(xs_by_pid.keys()):
            med_x = float(np.median(xs_by_pid[pid]))
            med_y = float(np.median(ys_by_pid[pid]))
            depth = abs(med_x - own_gx)
            lat_signed = (med_y - PITCH_CENTER_Y) if defending_left_goal else (PITCH_CENTER_Y - med_y)
            lat_map[pid] = lat_signed

            if pid in gk_set:
                raw_roles.append((pid, "Goalkeeper", "GK"))
            else:
                outfield.append((pid, depth, lat_signed))

        if outfield:
            outfield.sort(key=lambda item: (item[1], -item[2]))
            n = len(outfield)
            min_depth = outfield[0][1]

            # Deepest ~40% OR within 10m of deepest outfielder (avoiding capturing everyone on compact clips)
            within_10m = [p for p in outfield if p[1] <= min_depth + 10.0]
            if n <= 2:
                back_count = 1
            elif len(within_10m) < n:
                back_count = max(len(within_10m), int(round(n * 0.4)))
                back_count = min(back_count, max(1, n - 1))
            else:
                back_count = max(2 if n >= 4 else 1, int(round(n * 0.4)))
                back_count = min(back_count, max(1, n - 1))

            backline = outfield[:back_count]
            remaining = outfield[back_count:]

            raw_roles.extend(_classify_backline(backline))

            if remaining:
                if len(remaining) == 1:
                    if remaining[0][1] >= backline[-1][1] + 10.0:
                        raw_roles.extend(_classify_forwards(remaining))
                    else:
                        raw_roles.extend(_classify_midfield(remaining, has_forwards=False))
                else:
                    # Split remaining players into midfield vs forwards
                    rem_depths = [p[1] for p in remaining]
                    cut = float(np.percentile(rem_depths, 60))
                    midfield = [p for p in remaining if p[1] < cut]
                    forwards = [p for p in remaining if p[1] >= cut]
                    if not midfield:
                        midfield = remaining[:1]
                        forwards = remaining[1:]
                    elif not forwards:
                        forwards = remaining[-1:]
                        midfield = remaining[:-1]
                    raw_roles.extend(_classify_midfield(midfield, has_forwards=bool(forwards)))
                    raw_roles.extend(_classify_forwards(forwards))

        team_labels = _disambiguate_team_roles(team, raw_roles, lat_map)
        all_labels.update(team_labels)

    return all_labels
