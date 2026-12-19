"""Reproducible offline fixtures and a two-recording KeyRecs partition."""

from collections import defaultdict

from packages.behavioral_ai.features import WINDOW_SIZE, extract_windows
from packages.behavioral_ai.realtime.playback import synthetic_window
from packages.behavioral_ai.training.splits import split_sessions


def synthetic_inputs():
    """Use separate playback seeds for every recording, including unknowns."""
    sessions = {}
    train, dev, test = [], [], []

    def add(group, user, seed, offset):
        session_id = f"playback-{seed}"
        samples = synthetic_window(seed)
        for sample in samples:
            sample["dwell_ms"] += offset
            if sample["down_down_ms"] is not None:
                sample["down_down_ms"] += offset
        sessions[session_id] = {
            "schema_version": 1,
            "participant_id": user,
            "session_id": session_id,
            "samples": samples,
        }
        group.append(session_id)

    for index, user in enumerate(("a", "b")):
        start = index * 10
        offset = index * 8
        add(train, user, start, offset)
        add(train, user, start + 1, offset)
        add(dev, user, start + 2, offset)
        add(test, user, start + 3, offset)
    add(dev, "unknown-dev", 20, 4)
    add(test, "unknown-test", 21, 6)
    return sessions, split_sessions(
        sessions, train_ids=train, development_ids=dev, test_ids=test
    )


def keyrecs_split(sessions):
    """Keep entire recordings intact. Assign roles before computing scores."""
    recordings = defaultdict(list)
    for sid, session in sessions.items():
        recordings[session["participant_id"]].append(sid)

    train, dev, test = [], [], []
    for rank, user in enumerate(sorted(recordings), start=1):
        pair = sorted(recordings[user])
        if len(pair) != 2:
            raise ValueError("KeyRecs requires two recordings per participant.")
        holdout = dev if rank % 2 else test
        if rank % 5 == 0:
            holdout.extend(pair)
        else:
            train.append(pair[0])
            holdout.append(pair[1])
    return split_sessions(
        sessions, train_ids=train, development_ids=dev, test_ids=test
    )


def prepare_keyrecs(sessions):
    """Assign roles once, then exclude unusable recordings without re-ranking."""
    original = keyrecs_split(sessions)
    missing_profiles = set()
    excluded = {}
    groups = {}
    for role, ids in (
        ("train", original.train_ids),
        ("development", original.development_ids),
        ("test", original.test_ids),
    ):
        required = 2 if role == "train" else 1
        kept = []
        groups[f"{role}_ids"] = kept
        for sid in ids:
            session = sessions[sid]
            user = session["participant_id"]
            samples = session["samples"]
            usable = sum(1 for _ in extract_windows(samples))
            if user in missing_profiles:
                reason = "training_profile_unavailable"
            elif usable < required:
                if role == "train":
                    missing_profiles.add(user)
                reason = (
                    "too_few_samples" if len(samples) < required * WINDOW_SIZE
                    else "insufficient_transition_coverage"
                )
            else:
                kept.append(sid)
                continue
            excluded[sid] = {
                "role": role,
                "reason": reason,
                "sample_count": len(samples),
                "usable_windows": usable,
                "required_windows": required,
            }

    kept_sessions = {sid: s for sid, s in sessions.items() if sid not in excluded}
    split = split_sessions(kept_sessions, **groups)
    return kept_sessions, split, excluded
