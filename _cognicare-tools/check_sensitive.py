"""Block commits that would publish private information (this repo is public).

Runs automatically before every commit (see install_hook below), or by hand:
    python _cognicare-tools/check_sensitive.py          # check what is staged
    python _cognicare-tools/check_sensitive.py --all    # check every tracked file

Flags: local computer paths (Windows user folders, AppData), keys/tokens/passwords, private keys,
email addresses other than the public contact address, files over 50 MB, photos with
GPS/EXIF data, and slicer/PDF/zip files that embed local paths.
To commit anyway (after checking a flag is a false alarm): git commit --no-verify
"""
import io
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip() or ".")
PUBLIC_EMAILS = {"t.a.prova@gmail.com"}            # already published on the site
MAX_BYTES = 50_000_000
TEXT_EXT = {".py", ".js", ".mjs", ".html", ".htm", ".css", ".json", ".md", ".txt", ".bat", ".sh", ".yml", ".yaml",
            ".svg", ".xml", ".csv", ".ini", ".cfg", ".toml", ".env", ""}

PATTERNS = [
    ("local path", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+|[\\/]AppData[\\/]|TANVIR[~]1|/Users/[A-Za-z]|/home/[a-z]")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}")),
    ("API key", re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|xox[abp]-[A-Za-z0-9-]{10,})")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("secret assignment", re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*['\"][^'\"\s]{6,}['\"]")),
]
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def scan_text(text):
    hits = [(name, m.group(0)) for name, rx in PATTERNS for m in rx.finditer(text)]
    hits += [("email", e) for e in EMAIL.findall(text)
             if e.lower() not in PUBLIC_EMAILS and not e.lower().endswith(("@example.com", "@users.noreply.github.com"))
             and not re.search(r"@\d+x\.|\.(png|jpe?g|webp|svg)$", e.lower())]     # srcset-style "img@2x.png"
    return hits


def scan_file(path):
    p = ROOT / path
    if not p.is_file():
        return []
    issues = []
    size = p.stat().st_size
    if size > MAX_BYTES:
        issues.append(f"file is {size / 1e6:.0f} MB (GitHub warns above 50 MB, rejects above 100 MB)")
    ext = p.suffix.lower()
    data = p.read_bytes() if size < 60_000_000 else b""
    if ext in TEXT_EXT or p.name.startswith("."):
        issues += [f"{k}: {v[:80]}" for k, v in scan_text(data.decode("utf-8", "ignore"))]
    elif ext in {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic"}:
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            ex = im.getexif()
            if len(ex) and ex.get_ifd(0x8825):
                issues.append("photo contains GPS location (EXIF)")
            elif set(ex) - {0x0112}:                # the rotation flag alone is harmless
                issues.append("photo contains EXIF data (camera/owner info): re-save without it")
            for k, v in im.info.items():
                if isinstance(v, (str, bytes)):
                    issues += [f"image text '{k}' {n}: {s[:60]}" for n, s in scan_text(v.decode("utf-8", "ignore") if isinstance(v, bytes) else v)]
        except Exception:
            pass
    elif ext in {".3mf", ".zip", ".docx", ".xlsx", ".pptx", ".odt"} and data:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():
                    if n.lower().endswith((".xml", ".config", ".json", ".model", ".rels", ".txt")) and z.getinfo(n).file_size < 40_000_000:
                        found = scan_text(z.read(n).decode("utf-8", "ignore"))
                        if found:
                            issues.append(f"inside {n}: {found[0][0]}: {found[0][1][:70]}")
                            break
        except zipfile.BadZipFile:
            pass
    elif ext == ".pdf" and data:
        try:
            import pymupdf
            meta = " ".join(str(v) for v in pymupdf.open(stream=data, filetype="pdf").metadata.values() if v)
            issues += [f"PDF metadata {k}: {v[:60]}" for k, v in scan_text(meta)]
        except Exception:
            pass
    return issues


def main():
    if "--all" in sys.argv:
        files = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=ROOT).stdout.splitlines()
    else:
        files = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
                               capture_output=True, text=True, cwd=ROOT).stdout.splitlines()
    bad = {f: i for f in files if (i := scan_file(f))}
    if not bad:
        print(f"privacy check: {len(files)} file(s) OK")
        return 0
    print("\nPRIVACY CHECK FAILED: this repo is public. Review before committing:\n")
    for f, issues in bad.items():
        print(f"  {f}")
        for i in issues[:4]:
            print(f"      - {i}")
    print("\nFix or unstage these files. If a flag is a false alarm: git commit --no-verify\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
