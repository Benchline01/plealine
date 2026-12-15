"""Who spoke when, from speaker embeddings of short windows of a recording.

Steps (all pure functions, so they are tested without any model):
1. `make_windows`   cut every speech segment into ~2 s windows with 1 s hop
2. (engine)         embed each window with ECAPA (a 192-number voice fingerprint)
3. `cluster`        group windows by voice: agglomerative clustering on cosine distance,
                    then fold tiny clusters (under ~2.5 s of speech) into their nearest neighbour
4. `name_clusters`  match each cluster to an enrolled voice, or call it "Speaker 1", "Speaker 2"...
5. `relabel_words`  give each word the speaker of the nearest window and split segments where
                    the speaker changes
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from sklearn.cluster import AgglomerativeClustering


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class RawSegment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)


@dataclass
class Window:
    seg_index: int
    start: float
    end: float

    @property
    def mid(self) -> float:
        return (self.start + self.end) / 2


def make_windows(segments: list[RawSegment], size: float = 2.0, hop: float = 1.0,
                 min_len: float = 0.6) -> list[Window]:
    windows: list[Window] = []
    for i, seg in enumerate(segments):
        length = seg.end - seg.start
        if length < min_len:
            continue
        if length <= size:
            windows.append(Window(i, seg.start, seg.end))
            continue
        t = seg.start
        while t + size <= seg.end + 1e-6:
            windows.append(Window(i, t, t + size))
            t += hop
        if windows[-1].end < seg.end - 0.05:  # cover the tail
            windows.append(Window(i, max(seg.start, seg.end - size), seg.end))
    return windows


def _unit(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def _speech_seconds(intervals: list[tuple[float, float]]) -> float:
    """Length of the union of possibly overlapping intervals."""
    total, cur_s, cur_e = 0.0, None, None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def cluster(embeddings: np.ndarray, intervals: list[tuple[float, float]], threshold: float = 0.55,
            min_cluster_seconds: float = 2.5, max_speakers: int = 12) -> np.ndarray:
    """Labels 0..k-1 for each window. `threshold` is the cosine SIMILARITY above which two
    windows count as the same voice. A voice heard for less than `min_cluster_seconds` in total
    (often a window straddling a change of speaker) is folded into the nearest real voice."""
    n = len(embeddings)
    if n == 0:
        return np.zeros(0, dtype=int)
    if n == 1:
        return np.zeros(1, dtype=int)
    emb = _unit(np.asarray(embeddings, dtype=np.float64))
    labels = AgglomerativeClustering(n_clusters=None, metric="cosine", linkage="average",
                                     distance_threshold=1.0 - threshold).fit_predict(emb)
    # Too many clusters: re-cluster to the cap.
    if len(set(labels)) > max_speakers:
        labels = AgglomerativeClustering(n_clusters=max_speakers, metric="cosine", linkage="average").fit_predict(emb)
    # Fold clusters with very little speech into the closest real cluster.
    while True:
        ids = sorted(set(labels))
        secs = {c: _speech_seconds([iv for iv, lab in zip(intervals, labels) if lab == c]) for c in ids}
        small = [c for c in ids if secs[c] < min_cluster_seconds]
        big = [c for c in ids if secs[c] >= min_cluster_seconds]
        if not small or not big:
            break
        c = min(small, key=lambda x: secs[x])
        centroid = _unit(emb[labels == c].mean(axis=0))
        target = max(big, key=lambda b: float(centroid @ _unit(emb[labels == b].mean(axis=0))))
        labels[labels == c] = target
    # Renumber in order of first appearance.
    order: dict[int, int] = {}
    for lab in labels:
        order.setdefault(int(lab), len(order))
    return np.array([order[int(lab)] for lab in labels])


def name_clusters(embeddings: np.ndarray, labels: np.ndarray, known: list[dict],
                  match_threshold: float = 0.5) -> dict[int, dict]:
    """Map cluster -> {"name", "speaker_id", "known"}. Each enrolled voice names at most one cluster."""
    emb = _unit(np.asarray(embeddings, dtype=np.float64))
    clusters = sorted(set(int(x) for x in labels))
    centroids = {c: _unit(emb[labels == c].mean(axis=0)) for c in clusters}
    pairs = []
    for k in known:
        ref = _unit(np.asarray(k["embedding"], dtype=np.float64))
        for c in clusters:
            pairs.append((float(centroids[c] @ ref), c, k))
    pairs.sort(key=lambda p: -p[0])
    names: dict[int, dict] = {}
    used: set[str] = set()
    for score, c, k in pairs:
        if score < match_threshold:
            break
        if c in names or k["id"] in used:
            continue
        names[c] = {"name": k["name"], "speaker_id": k["id"], "known": True, "score": round(score, 3)}
        used.add(k["id"])
    n = 0
    for c in clusters:
        if c not in names:
            n += 1
            names[c] = {"name": f"Speaker {n}", "speaker_id": None, "known": False}
    return names


def relabel_words(segments: list[RawSegment], windows: list[Window], labels: np.ndarray
                  ) -> list[tuple[int, float, float, str]]:
    """Split segments at speaker changes. Returns (label, start, end, text) turns."""
    by_seg: dict[int, list[tuple[float, int]]] = {}
    for w, lab in zip(windows, labels):
        by_seg.setdefault(w.seg_index, []).append((w.mid, int(lab)))
    all_mids = sorted((w.mid, int(lab)) for w, lab in zip(windows, labels))

    def label_at(seg_index: int, t: float) -> int:
        pool = by_seg.get(seg_index) or all_mids
        return min(pool, key=lambda p: abs(p[0] - t))[1]

    turns: list[tuple[int, float, float, str]] = []
    for i, seg in enumerate(segments):
        words = seg.words or [Word(seg.start, seg.end, seg.text)]
        for word in words:
            lab = label_at(i, (word.start + word.end) / 2) if all_mids else 0
            text = word.text if seg.words else seg.text
            if turns and turns[-1][0] == lab and word.start - turns[-1][2] < 1.5:
                prev = turns[-1]
                turns[-1] = (lab, prev[1], word.end, (prev[3] + ("" if text.startswith(" ") else " ") + text))
            else:
                turns.append((lab, word.start, word.end, text))
    return [(lab, s, e, " ".join(t.split())) for lab, s, e, t in turns if t.strip()]
