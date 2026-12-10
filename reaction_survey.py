#!/usr/bin/env python3
"""Read-only survey of one creator's folder in the reaction library: what is there, and what looks wrong.

  python reaction_survey.py --root "\\\\nas\\media\\reaction" --creator "Some Creator"
  python reaction_survey.py --root "\\\\nas\\media\\reaction" --creator "Some Creator" --out survey.tsv

It only lists folders and reads file sizes. It never renames, moves or deletes; the report is for you to act on.
Sections:
  folders        every creator folder whose name matches (so "SomeCreator" next to "Some Creator" shows up)
  per show       files, size, how many follow the library naming ("Show - S01E08.ext")
  unfinished     .part / .ytdl files, and video files under --min-mb (a cut-off download)
  duplicates     the same season and episode twice in one show (ranges count for each episode they cover)
  naming         video files that do not follow the library naming (reaction_rename.py --tidy handles most)
  loose files    video files directly in the creator folder, outside any show
  not video      other files (subtitles, images, text, audio)
  empty          folders with nothing in them
--out writes every file as a TSV line: section, size in bytes, path.
"""
import argparse
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import reaction_rename as rr  # noqa: E402

UNFINISHED = {".part", ".ytdl", ".tmp"}
EPISODE = re.compile(r" - S(\d{2})E(\d{2})(?:-E?(\d{2}))?")

BYTES_PER_GB = 2**30
BYTES_PER_MB = 2**20
DEFAULT_MIN_MB = 20      # a video file smaller than this counts as unfinished (a cut-off download)
DEFAULT_LIMIT = 40       # lines printed per section; the TSV has all

# shows[show] is a list [files, bytes, conventional]; these name its places
FILES, BYTES, CONVENTIONAL = 0, 1, 2

# The report's sections after "per show", in the order they are printed
SECTIONS = ("unfinished", "duplicates", "naming", "loose files", "not video", "empty")


def size_text(size):
    """A size in bytes as GB with one decimal from 1 GB up, else as whole MB."""
    if size >= BYTES_PER_GB:
        return f"{size / BYTES_PER_GB:.1f} GB"
    return f"{size / BYTES_PER_MB:.0f} MB"


def file_size(file):
    """The file's size in bytes, or 0 when it cannot be read."""
    try:
        return file.stat().st_size
    except OSError:
        return 0


def by_path(entry):
    """Sort key for a (size, path) finding: the path, ignoring case."""
    return str(entry[1]).lower()


def add_duplicates(episodes, findings):
    """Every file of an episode that more than one file covers goes into findings["duplicates"], once."""
    for (_show, _season, _episode), files in sorted(episodes.items()):
        if len({path for _, path in files}) > 1:
            for entry in files:
                if entry not in findings["duplicates"]:
                    findings["duplicates"].append(entry)


def survey(root, creator, min_mb=DEFAULT_MIN_MB, other_names=()):
    """(folders, shows, findings): findings = {section: [(size, path)]}, shows = {show: [files, bytes, conventional]}."""
    folders = rr.creator_folders(root, [creator, *other_names])
    shows = defaultdict(lambda: [0, 0, 0])
    findings = defaultdict(list)
    episodes = defaultdict(list)                           # (show key, season, episode) -> [(size, path)], across the folders

    for folder in folders:
        for dirpath, dirnames, filenames in os.walk(folder):
            here = Path(dirpath)
            if not dirnames and not filenames:
                findings["empty"].append((0, here))
            relative = here.relative_to(folder)
            show = relative.parts[0] if relative.parts else "(creator folder)"
            for name in filenames:
                file = here / name
                size = file_size(file)
                suffix = file.suffix.lower()
                is_video = suffix in rr.VIDEO
                shows[show][FILES] += 1
                shows[show][BYTES] += size

                if suffix in UNFINISHED:
                    findings["unfinished"].append((size, file))
                    continue
                if not is_video:
                    findings["not video"].append((size, file))
                    continue
                if size < min_mb * BYTES_PER_MB:
                    findings["unfinished"].append((size, file))
                if not relative.parts:
                    findings["loose files"].append((size, file))
                    continue

                match = EPISODE.search(file.stem)
                in_movies = "movies" in (part.lower() for part in relative.parts)
                if match:
                    shows[show][CONVENTIONAL] += 1
                    season, first = int(match[1]), int(match[2])
                    last = int(match[3] or match[2])       # "S01E03-04" covers episodes 3 and 4
                    for episode in range(first, last + 1):
                        episodes[(rr.key(show), season, episode)].append((size, file))
                elif not in_movies:                        # movie folders keep their titles
                    findings["naming"].append((size, file))

    add_duplicates(episodes, findings)
    return folders, shows, findings


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True, help="library root (only read)")
    parser.add_argument("--creator", required=True, help="the creator folder; spelling, spaces and case don't matter")
    parser.add_argument("--creator-folder", action="append", default=[], metavar="NAME",
                        help="another spelling of the folder that differs by a letter (repeatable)")
    parser.add_argument("--min-mb", type=int, default=DEFAULT_MIN_MB,
                        help=f"a video file smaller than this counts as unfinished (default {DEFAULT_MIN_MB})")
    parser.add_argument("--out", help="write every finding as TSV: section, bytes, path")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT,
                        help=f"lines printed per section (default {DEFAULT_LIMIT}; the TSV has all)")
    args = parser.parse_args()

    folders, shows, findings = survey(args.root, args.creator, args.min_mb, args.creator_folder)
    if not folders:
        names = sorted(entry.name for entry in Path(args.root).iterdir() if entry.is_dir())
        sys.exit(f"no folder matching {args.creator!r} under {args.root}. Folders there: {', '.join(names)}")

    # ---- the creator's folders ----
    print("folders:")
    for folder in folders:
        print(f"   {folder}")
    if len(folders) > 1:
        print("   !! more than one folder for this creator: they should be merged into one")

    # ---- per show ----
    total_files = sum(counts[FILES] for counts in shows.values())
    total_size = sum(counts[BYTES] for counts in shows.values())
    print(f"\nper show ({total_files} files, {size_text(total_size)}):")
    for show in sorted(shows, key=str.lower):
        files, size, conventional = shows[show]
        print(f"   {show}: {files} files, {size_text(size)}, {conventional} in library naming")

    # ---- each finding section, cut to --limit lines ----
    for section in SECTIONS:
        entries = sorted(findings.get(section, []), key=by_path)
        section_size = f" ({size_text(sum(size for size, _ in entries))})" if entries else ""
        print(f"\n{section}: {len(entries)}{section_size}")
        for size, path in entries[:args.limit]:
            print(f"   {size_text(size):>8}  {path}")
        if len(entries) > args.limit:
            print(f"   ... {len(entries) - args.limit} more (see --out)")

    # ---- every finding, uncut, as TSV ----
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="") as fh:
            for section, entries in findings.items():
                for size, path in sorted(entries, key=by_path):
                    fh.write(f"{section}\t{size}\t{path}\n")
        print(f"\nevery finding -> {args.out}")


if __name__ == "__main__":
    main()
