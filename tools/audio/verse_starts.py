"""Débuts de vers dans chaque fichier de chapitre, à partir de la transcription de chaque chapitre.

Chaque mot du texte est relié à un mot entendu par Whisper (y compris un mot mal reconnu mais à sa place dans
l'alignement) ; le début d'un vers est posé au point le plus calme d'une fenêtre étroite (0,15 s avant, 0,05 s après)
autour du début du premier mot du vers. Une fenêtre large (« point le plus calme entre deux vers ») tombe à
l'intérieur des mots chez un récitant qui ne marque pas de pause : mesuré sur Ibn ʿĀshir par al-Faḍlī, 82 % de vers
justes aux deux bouts contre 33 % avec l'ancienne méthode (contrôle par Whisper du début et de la fin de chaque vers).

usage : verse_starts.py --texts texts.json --corpus CLE --chapters chapitres.json --transcripts DOSSIER
                        --audio-dir DOSSIER --prefix PREFIXE --out verse_map.json [--keep-first verse_map_existant.json]

Le premier vers de chaque chapitre (qui peut suivre un titre annoncé) est repris de --keep-first s'il est donné,
sinon posé de la même façon. Les vers sans texte (clôture) sont repris de --keep-first.
Sortie au format de cut.py : {"n": [{"verse": v, "start": s}, …]}.
"""
import argparse
import json

import numpy as np
from rapidfuzz.distance import Levenshtein
from rapidfuzz.process import cdist

import align as A
from common import FRAME, SR, envelope, load_audio, norm


def dp(a_words, t_words):
    """Alignement global ; renvoie tous les couples de la diagonale (mot entendu, mot du texte)."""
    m, n = len(a_words), len(t_words)
    sim = cdist([w[0] for w in a_words], t_words, scorer=Levenshtein.normalized_similarity, dtype=np.float32)
    score = (sim - A.SIM_OFFSET) * 2
    H = np.zeros((m + 1, n + 1), dtype=np.float32)
    P = np.zeros((m + 1, n + 1), dtype=np.int8)
    H[0, :] = -A.GAP_TEXT * np.arange(n + 1); P[0, 1:] = 2
    H[:, 0] = -A.GAP_ASR * np.arange(m + 1); P[1:, 0] = 1
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            d = H[i - 1, j - 1] + score[i - 1, j - 1]; u = H[i - 1, j] - A.GAP_ASR; l = H[i, j - 1] - A.GAP_TEXT
            if d >= u and d >= l: H[i, j], P[i, j] = d, 0
            elif u >= l: H[i, j], P[i, j] = u, 1
            else: H[i, j], P[i, j] = l, 2
    i, j, pairs = m, n, {}
    while i > 0 or j > 0:
        mv = P[i, j]
        if i > 0 and j > 0 and mv == 0:
            pairs[j - 1] = i - 1; i, j = i - 1, j - 1
        elif i > 0 and (mv == 1 or j == 0): i -= 1
        else: j -= 1
    return pairs


def quietest(env, lo, hi):
    a, b = int(lo * SR / FRAME), int(hi * SR / FRAME)
    if b <= a:
        return (lo + hi) / 2
    seg = env[a : b + 1]
    sm = np.convolve(seg, np.ones(5) / 5, mode="same") if len(seg) >= 5 else seg
    return (a + int(np.argmin(sm)) + 0.5) * FRAME / SR


def main():
    p = argparse.ArgumentParser()
    for k in ("--texts", "--corpus", "--chapters", "--transcripts", "--audio-dir", "--prefix", "--out"):
        p.add_argument(k, required=True)
    p.add_argument("--keep-first")
    a = p.parse_args()
    texts = json.load(open(a.texts, encoding="utf-8"))[a.corpus]
    keep = json.load(open(a.keep_first)) if a.keep_first else {}
    out = {}
    for c in json.load(open(a.chapters)):
        n = c["n"]
        tr = json.load(open(f"{a.transcripts}/{a.prefix}-{n:02d}.json"))
        aw = A.asr_words(tr)
        vs = [v for v in texts if c["first"] <= v["n"] <= c["last"]]
        tw, owner = [], []
        for k, v in enumerate(vs):
            for w in (norm(v["h1"]) + " " + norm(v["h2"])).split():
                tw.append(w); owner.append(k)
        owner = np.array(owner)
        t2a = dp(aw, tw)
        linked = sorted(t2a)

        def t_start(j):
            if j in t2a:
                return aw[t2a[j]][1]
            nxt = next((q for q in linked if q > j), None)
            prv = next((q for q in reversed(linked) if q < j), None)
            if prv is not None and nxt is not None:
                return aw[t2a[prv]][2] + (aw[t2a[nxt]][1] - aw[t2a[prv]][2]) * (j - prv) / (nxt - prv)
            return aw[t2a[nxt]][1] if nxt is not None else aw[t2a[prv]][2]

        env = envelope(load_audio(f"{a.audio_dir}/{a.prefix}-{n:02d}.mp3"))
        dur = tr["duration"]
        old = keep.get(str(n), [])
        starts = []
        for k in range(len(vs)):
            s_first = t_start(int(np.argmax(owner == k)))
            if k == 0 and old:
                starts.append(old[0]["start"])
            else:
                starts.append(round(quietest(env, max(0.0, s_first - 0.15), min(dur, s_first + 0.05)), 2))
        entries = [{"verse": v["n"], "start": s} for v, s in zip(vs, starts)]
        entries += [e for e in old if e["verse"] > c["last"] or e.get("extra")][: max(0, len(old) - len(entries))]
        assert all(y["start"] > x["start"] + 0.5 for x, y in zip(entries, entries[1:])), (n, entries)
        out[str(n)] = entries
        print(f"ch{n:>2} : {len(entries)} vers, {len(t2a)}/{len(tw)} mots du texte reliés")
    json.dump(out, open(a.out, "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
