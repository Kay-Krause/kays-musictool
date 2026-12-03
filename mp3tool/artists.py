"""Interpreten vereinheitlichen: ähnliche Schreibweisen finden und auf eine Schreibweise bringen."""
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from mutagen.id3 import ID3, TPE1, TPE2, ID3NoHeaderError
from mutagen.mp4 import MP4

from .dedupe import norm
from .library import RENAME_MAP, load_map, read_info, read_many, save_map, target_path
from .tools import iter_audio, make_writable, unique_path


def _lev(a: str, b: str, limit: int) -> int:
    """Editierdistanz (mit Vertauschung benachbarter Zeichen), bricht ab, sobald sie > limit ist."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            best = min(best, cur[j])
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _compact(name: str) -> str:
    return norm(name).replace(" ", "")


def _tokens(name: str) -> str:
    return " ".join(sorted(norm(name.replace(",", " ")).split()))


DIFF_FILE = "interpreten_verschieden.json"


def load_different(lib: Path) -> set:
    """Paare, die der Nutzer als verschiedene Interpreten markiert hat (normalisiert)."""
    d = load_map(lib, DIFF_FILE)
    return {frozenset(p) for p in d.get("paare", []) if len(p) == 2}


def add_different(lib: Path, pairs):
    known = load_different(lib)
    for a, b in pairs:
        ca, cb = _compact(a), _compact(b)
        if ca and cb and ca != cb:
            known.add(frozenset((ca, cb)))
    save_map(lib, DIFF_FILE, {"paare": sorted(sorted(p) for p in known)})
    return len(known)


def clear_different(lib: Path):
    try:
        (Path(lib) / DIFF_FILE).unlink()
    except OSError:
        pass


def find_clusters(lib: Path, log, progress):
    """Ergebnis: Liste {ziel, varianten: [(Schreibweise, Anzahl)], sicher: bool}."""
    files = list(iter_audio(lib))
    infos = read_many(lib, files, progress)
    count = Counter()
    albums = defaultdict(set)     # Interpret -> eigene Alben (keine Sampler)
    titles = defaultdict(set)     # Interpret -> Titel
    for t in infos:
        for a in {t.artist, t.albumartist}:
            if a:
                a = a.strip()
                count[a] += 1
                if t.title:
                    titles[a].add(norm(t.title))
                own = not t.albumartist or (t.artist or "").strip() == t.albumartist.strip()
                if t.album and own:
                    albums[a].add(norm(t.album))
    different = load_different(lib)
    names = list(count)
    log(f"{len(names)} verschiedene Interpreten-Schreibweisen gefunden – suche Ähnlichkeiten …")

    parent = {n: n for n in names}
    sure_pair = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b, sure):
        if frozenset((_compact(a), _compact(b))) in different:
            return
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
        sure_pair[frozenset((a, b))] = sure

    # 1. gleich nach Normalisierung (Groß/Klein, Akzente, &/and, The, Satzzeichen, Leerzeichen, „Ocean, Billy“)
    by = defaultdict(list)
    for n in names:
        by[_compact(n)].append(n)
        by["T:" + _tokens(n)].append(n)
    for group in by.values():
        for other in group[1:]:
            union(group[0], other, True)
    # 2. Tippfehler: kleine Editierdistanz bei ähnlich langen Namen
    comp = {n: _compact(n) for n in names}
    buckets = defaultdict(list)
    for n, c in comp.items():
        if len(c) >= 4:
            buckets[c[:1]].append(n)
            buckets["#" + c[-1:]].append(n)      # auch Tippfehler im ersten Buchstaben finden
    seen = set()
    for bucket in buckets.values():
        bucket.sort(key=lambda n: len(comp[n]))
        for i, a in enumerate(bucket):
            ca = comp[a]
            for b in bucket[i + 1:]:
                cb = comp[b]
                if len(cb) - len(ca) > 2:
                    break
                if (a, b) in seen or ca == cb:
                    continue
                seen.add((a, b))
                L = min(len(ca), len(cb))
                limit = 1 if L < 10 else 2
                d = _lev(ca, cb, limit + 1)
                if d > limit and not (d == limit + 1 and L >= 12):
                    continue
                # Ähnliche Namen sind oft verschiedene Interpreten (Sade/Slade, Toto/Koto, Helge/Helen Schneider).
                # Ohne Beleg nur bei langen Namen mit genau einem Tippfehler vorschlagen; sonst nur, wenn
                # beide Schreibweisen ein gemeinsames Album oder einen gemeinsamen Titel haben.
                proof = bool((albums[a] & albums[b]) - {""} or (titles[a] & titles[b]) - {""})
                if d == 1 and L >= 8 and ca[0] == cb[0]:
                    union(a, b, sure=True)
                elif proof:
                    union(a, b, sure=False)
        progress(1, 1)

    groups = defaultdict(list)
    for n in names:
        groups[find(n)].append(n)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        # Ziel: häufigste Schreibweise; bei Gleichstand ohne Sonderzeichen, dann die längere („Madonna“, „The Beatles“)
        members.sort(key=lambda n: (-count[n], any(ch in n for ch in "'´`_") , -len(n), n))
        sure = all(sure_pair.get(frozenset((a, b)), True)
                   for i, a in enumerate(members) for b in members[i + 1:]
                   if frozenset((a, b)) in sure_pair)
        tie = count[members[0]] == count[members[1]]
        out.append({"ziel": members[0], "varianten": [(m, count[m]) for m in members], "sicher": sure,
                    "gleichstand": tie})
    out.sort(key=lambda c: c["ziel"].lower())
    log(f"{len(out)} Interpreten mit mehreren Schreibweisen gefunden.")
    return out


def _write_artist(path: Path, mapping: dict) -> bool:
    """Ersetzt Interpret/Album-Interpret, wenn sie in mapping stehen. True, wenn geändert."""
    changed = False
    make_writable(path)
    ext = path.suffix.lower()
    if ext == ".mp3":
        try:
            t = ID3(path)
        except ID3NoHeaderError:
            return False
        for frame_id, cls in (("TPE1", TPE1), ("TPE2", TPE2)):
            fr = t.getall(frame_id)
            if fr:
                vals = [mapping.get(str(v).strip(), str(v)) for v in fr[0].text]
                if vals != [str(v) for v in fr[0].text]:
                    t.setall(frame_id, [cls(encoding=3, text=vals)])
                    changed = True
        if changed:
            t.save(path, v2_version=3)
    elif ext in (".m4a", ".aac"):
        f = MP4(path)
        if f.tags is None:
            return False
        for k in ("\xa9ART", "aART"):
            if k in f.tags:
                vals = [mapping.get(str(v).strip(), str(v)) for v in f.tags[k]]
                if vals != [str(v) for v in f.tags[k]]:
                    f.tags[k] = vals
                    changed = True
        if changed:
            f.save()
    return changed


def apply(lib: Path, clusters, log, progress):
    """clusters: Liste {ziel, varianten}. Schreibt die Tags um und sortiert die Dateien in den Ordner des Ziels."""
    lib = Path(lib)
    mapping = {}
    for c in clusters:
        for name, _n in c["varianten"]:
            if name != c["ziel"]:
                mapping[name] = c["ziel"]
    if not mapping:
        return {"dateien": 0, "moves": {}}
    files = list(iter_audio(lib))
    infos = read_many(lib, files)
    todo = [t for t in infos if (t.artist or "").strip() in mapping or (t.albumartist or "").strip() in mapping]
    rename = load_map(lib, RENAME_MAP)
    moves = {}
    n = 0
    for i, t in enumerate(todo, 1):
        try:
            if _write_artist(t.path, mapping):
                n += 1
                dst = target_path(lib, read_info(t.path))
                if dst != t.path:
                    dst = unique_path(dst)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(t.path), str(dst))
                    rename[str(t.path)] = str(dst)
                    moves[str(t.path)] = str(dst)
                    _cleanup_dirs(t.path.parent, lib)
        except Exception as e:
            log(f"{t.path.name}: {e}")
        progress(i, len(todo))
    save_map(lib, RENAME_MAP, rename)
    log(f"Interpreten vereinheitlicht: {n} Dateien angepasst.")
    return {"dateien": n, "moves": moves}


def _cleanup_dirs(d: Path, lib: Path):
    for _ in range(2):
        if d == lib:
            return
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent
