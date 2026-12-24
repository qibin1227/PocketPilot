from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

from PIL import Image

from .config import DROP_DIR, USER_HOME, load_config

SKIP_DIR_NAMES = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".idea", ".vscode",
    "appdata", ".minecraft", ".tlauncher", ".gradle", ".android", ".cache",
    "$recycle.bin", "system volume information", "programdata",
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".py", ".js", ".ts", ".jsx", ".tsx", ".json", ".csv",
    ".html", ".css", ".java", ".c", ".cpp", ".h", ".sql", ".yaml", ".yml", ".log", ".ini", ".xml",
}


def _discover_onedrive_dirs() -> list[Path]:
    found: list[Path] = []
    try:
        for p in sorted(USER_HOME.iterdir()):
            if p.is_dir() and p.name.lower().startswith("onedrive"):
                found.append(p)
    except OSError:
        pass
    return found


def get_search_roots() -> list[Path]:
    candidates = [
        *_discover_onedrive_dirs(),
        USER_HOME / "Downloads",
        USER_HOME / "Desktop",
        USER_HOME / "Documents",
        USER_HOME / "Pictures",
        USER_HOME / "Videos",
    ]
    roots: list[Path] = []
    seen: set[str] = set()
    for p in candidates:
        if p.exists() and p.is_dir():
            key = str(p.resolve()).lower()
            if key not in seen:
                seen.add(key)
                roots.append(p.resolve())
    return roots


def is_safe_path(path_str: str) -> Path:
    """Resolve and ensure the path sits strictly inside the user's home directory."""
    p = Path(path_str).expanduser().resolve()
    home = USER_HOME.resolve()
    try:
        p.relative_to(home)
    except ValueError as exc:
        raise PermissionError("Access is restricted to files inside your user folder.") from exc
    # Never allow reading PocketPilot's own config/secrets via file API
    if "pocketpilot" in str(p).lower() and p.name.lower() in ("config.json", "pocketpilot.db"):
        raise PermissionError("Access to internal PocketPilot config is blocked.")
    return p


def get_quick_folders() -> list[dict[str, str]]:
    cfg = load_config()
    drop = Path(cfg.get("drop_dir", str(DROP_DIR)))
    try:
        drop.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    onedrives = _discover_onedrive_dirs()
    primary_od = onedrives[0] if onedrives else None
    desktop_dir = (primary_od / "Desktop") if (primary_od and (primary_od / "Desktop").exists()) else (USER_HOME / "Desktop")
    docs_dir = (primary_od / "Documents") if (primary_od and (primary_od / "Documents").exists()) else (USER_HOME / "Documents")
    pics_dir = (primary_od / "Pictures") if (primary_od and (primary_od / "Pictures").exists()) else (USER_HOME / "Pictures")
    folders: list[tuple[str, Path]] = [("📥 Phone Drop", drop)]
    if primary_od:
        folders.append(("☁️ OneDrive", primary_od))
    folders.extend([
        ("⬇️ Downloads", USER_HOME / "Downloads"),
        ("🖥️ Desktop", desktop_dir),
        ("📄 Documents", docs_dir),
        ("🖼️ Pictures", pics_dir),
    ])
    out = []
    seen: set[str] = set()
    for label, p in folders:
        if p.exists():
            resolved = str(p.resolve())
            if resolved.lower() not in seen:
                seen.add(resolved.lower())
                out.append({"label": label, "path": resolved})
    return out


def list_directory(path_str: str | None = None) -> dict[str, Any]:
    if not path_str:
        onedrives = _discover_onedrive_dirs()
        target = onedrives[0] if onedrives else (USER_HOME / "Documents")
        if not target.exists():
            target = USER_HOME
    else:
        target = is_safe_path(path_str)

    if not target.exists() or not target.is_dir():
        return {"ok": False, "error": "Folder not found."}

    items = []
    for entry in target.iterdir():
        name_low = entry.name.lower()
        if name_low in ("desktop.ini", "thumbs.db") or name_low.startswith(".849c9593"):
            continue
        try:
            st = entry.stat()
            items.append({
                "name": entry.name,
                "path": str(entry.resolve()),
                "is_dir": entry.is_dir(),
                "size_mb": round(st.st_size / (1024 * 1024), 2) if entry.is_file() else None,
                "size_bytes": st.st_size if entry.is_file() else 0,
                "ext": entry.suffix.lower() if entry.is_file() else "",
                "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                "mtime": st.st_mtime,
            })
        except OSError:
            continue

    items.sort(key=lambda x: (not x["is_dir"], -x["mtime"]))
    parent = str(target.parent) if target.resolve() != USER_HOME.resolve() else None
    return {
        "ok": True,
        "path": str(target.resolve()),
        "parent": parent,
        "items": items[:250],
    }


def search_files(query: str, ext_filter: str = "", max_results: int = 15) -> list[dict[str, Any]]:
    """Fast fuzzy keyword file search across user's study, Downloads, Desktop, Documents, Pictures."""
    q = query.strip().lower()
    # Expand letter+digit combos like "fyp1" -> "fyp 1" while also preserving exact tokens
    expanded = re.sub(r"([a-z])(\d)", r"\1 \2", q)
    raw_tokens = [t for t in re.split(r"[\s_\-\.\/\\]+", expanded) if t]
    # Keep single digits (like '1' in 'fyp 1') and 2+ char words
    tokens = [t for t in raw_tokens if len(t) > 1 or t.isdigit()]
    if not tokens and not ext_filter:
        return []
    ext = ext_filter.strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext

    matches: list[tuple[float, dict[str, Any]]] = []
    visited: set[str] = set()

    for root in get_search_roots():
        for dirpath, dirnames, filenames in os.walk(root):
            # Prune noisy / huge dev directories in-place
            dirnames[:] = [
                d for d in dirnames
                if d.lower() not in SKIP_DIR_NAMES and not d.startswith(".")
            ]
            dir_low = dirpath.lower()
            for fname in filenames:
                f_low = fname.lower()
                if f_low in ("desktop.ini", "thumbs.db"):
                    continue
                if ext and not f_low.endswith(ext):
                    continue

                full_str = os.path.join(dirpath, fname)
                norm = full_str.lower()
                if norm in visited:
                    continue

                # Score filename + parent folder match (boundary-aware for short numbers like '1' vs '2')
                score = 0.0
                f_words = set(re.split(r"[\s_\-\.]+", re.sub(r"([a-z])(\d)", r"\1 \2", f_low)))
                d_words = set(re.split(r"[\s_\-\.\\/]+", re.sub(r"([a-z])(\d)", r"\1 \2", dir_low)))
                if q and q in f_low:
                    score += 100.0
                matched_tokens = 0
                for tok in tokens:
                    if tok.isdigit():
                        if tok in f_words:
                            score += 40.0
                            matched_tokens += 1
                        elif tok in d_words:
                            score += 22.0
                            matched_tokens += 1
                    else:
                        if tok in f_words:
                            score += 32.0
                            matched_tokens += 1
                        elif tok in f_low:
                            score += 24.0
                            matched_tokens += 1
                        elif tok in dir_low:
                            score += 12.0
                            matched_tokens += 1
                if tokens and matched_tokens < max(1, (len(tokens) + 1) // 2):
                    continue
                if tokens and matched_tokens == len(tokens):
                    score += 45.0
                # Slight boost for document types (PDF, DOCX, PPTX) and Documents/OneDrive folders
                if f_low.endswith((".pdf", ".docx", ".pptx", ".xlsx")):
                    score += 6.0
                if "onedrive" in dir_low or "documents" in dir_low:
                    score += 12.0

                visited.add(norm)
                try:
                    st = os.stat(full_str)
                    # Mild recency boost
                    recency_days = max(0.0, (time.time() - st.st_mtime) / 86400.0)
                    score += max(0.0, 15.0 - min(15.0, recency_days / 30.0))
                    matches.append((
                        score,
                        {
                            "name": fname,
                            "path": full_str,
                            "folder": Path(dirpath).name,
                            "ext": Path(fname).suffix.lower(),
                            "size_mb": round(st.st_size / (1024 * 1024), 2),
                            "size_bytes": st.st_size,
                            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                        },
                    ))
                except OSError:
                    continue

    matches.sort(key=lambda pair: pair[0], reverse=True)
    return [m[1] for m in matches[:max_results]]


def resolve_file_query(query_or_path: str) -> Path | None:
    """Resolve either an exact path or a fuzzy search query into the best matching local file."""
    raw = query_or_path.strip().strip('"').strip("'")
    if not raw:
        return None
    try:
        candidate = Path(raw).expanduser()
        if candidate.exists() and candidate.is_file():
            return is_safe_path(str(candidate))
    except Exception:
        pass
    hits = search_files(raw, max_results=3)
    if hits:
        return is_safe_path(hits[0]["path"])
    return None


def read_document_text(query_or_path: str, max_chars: int = 12000) -> dict[str, Any]:
    """Extract clean readable text from local PDF, DOCX, PPTX, or text/code files."""
    target = resolve_file_query(query_or_path)
    if not target:
        return {"ok": False, "error": f"Could not find a file matching '{query_or_path}'."}

    ext = target.suffix.lower()
    text_parts: list[str] = []
    meta: dict[str, Any] = {"name": target.name, "path": str(target), "ext": ext}

    try:
        if ext == ".pdf":
            try:
                from pypdf import PdfReader
            except ImportError:
                return {"ok": False, "error": "PDF reader ('pypdf') is not installed. Install the 'files' module in PC Hub."}
            reader = PdfReader(str(target))
            meta["pages"] = len(reader.pages)
            for idx, page in enumerate(reader.pages, start=1):
                chunk = (page.extract_text() or "").strip()
                if chunk:
                    text_parts.append(f"--- Page {idx} ---\n{chunk}")
                if sum(len(p) for p in text_parts) >= max_chars:
                    break

        elif ext == ".docx":
            import docx
            doc = docx.Document(str(target))
            for para in doc.paragraphs:
                if para.text.strip():
                    text_parts.append(para.text.strip())
            for table in doc.tables:
                for row in table.rows:
                    row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                    if row_txt:
                        text_parts.append(row_txt)

        elif ext == ".pptx":
            from pptx import Presentation
            prs = Presentation(str(target))
            meta["slides"] = len(prs.slides)
            for idx, slide in enumerate(prs.slides, start=1):
                slide_lines = []
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text.strip():
                        slide_lines.append(shape.text.strip())
                if slide_lines:
                    text_parts.append(f"--- Slide {idx} ---\n" + "\n".join(slide_lines))

        elif ext in TEXT_EXTENSIONS:
            text_parts.append(target.read_text(encoding="utf-8", errors="ignore")[:max_chars])

        else:
            return {"ok": False, "error": f"Unsupported document type '{ext}' for text reading. Supported: PDF, DOCX, PPTX, TXT/MD/code."}

        full_text = "\n\n".join(text_parts)
        truncated = len(full_text) > max_chars
        return {
            "ok": True,
            "meta": meta,
            "text": full_text[:max_chars],
            "truncated": truncated,
            "char_count": len(full_text),
        }
    except Exception as exc:
        return {"ok": False, "error": f"Failed to read '{target.name}': {exc}"}


# ---------- Offline PDF Tools ----------

def _clean_output_pdf_path(output_name: str, default_prefix: str) -> Path:
    cfg = load_config()
    out_dir = Path(cfg.get("drop_dir", str(DROP_DIR)))
    out_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[<>:"/\\|?*]+', "_", (output_name or "").strip())
    if not name:
        name = f"{default_prefix}_{time.strftime('%Y%m%d_%H%M%S')}.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return out_dir / name


def merge_pdfs(file_paths: list[str], output_name: str = "") -> dict[str, Any]:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        return {"ok": False, "error": "PDF module ('pypdf') is not installed. Install the 'files' module in PC Hub."}
    if len(file_paths) < 2:
        return {"ok": False, "error": "Select at least 2 PDF files to merge."}
    writer = PdfWriter()
    used = []
    for raw in file_paths:
        p = is_safe_path(raw)
        if not p.exists() or p.suffix.lower() != ".pdf":
            return {"ok": False, "error": f"Not a valid PDF: {raw}"}
        reader = PdfReader(str(p))
        for page in reader.pages:
            writer.add_page(page)
        used.append(p.name)

    out_path = _clean_output_pdf_path(output_name, "Merged")
    with open(out_path, "wb") as f:
        writer.write(f)
    return {
        "ok": True,
        "output_path": str(out_path),
        "output_name": out_path.name,
        "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
        "pages": len(writer.pages),
        "merged_files": used,
    }


def images_to_pdf(file_paths: list[str], output_name: str = "") -> dict[str, Any]:
    if not file_paths:
        return {"ok": False, "error": "No image files provided."}
    imgs: list[Image.Image] = []
    used = []
    for raw in file_paths:
        p = is_safe_path(raw)
        if not p.exists():
            continue
        im = Image.open(p)
        if im.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            if im.mode == "P":
                im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1] if "A" in im.mode else None)
            im = bg
        else:
            im = im.convert("RGB")
        # Cap giant phone camera shots cleanly so PDF isn't 50 MB
        if max(im.size) > 2200:
            im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
        imgs.append(im)
        used.append(p.name)

    if not imgs:
        return {"ok": False, "error": "No valid images could be loaded."}

    out_path = _clean_output_pdf_path(output_name, "ScanPDF")
    first, rest = imgs[0], imgs[1:]
    first.save(str(out_path), "PDF", resolution=150.0, save_all=True, append_images=rest)
    for im in imgs:
        im.close()
    return {
        "ok": True,
        "output_path": str(out_path),
        "output_name": out_path.name,
        "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
        "pages": len(used),
        "images": used,
    }


def compress_pdf(file_path: str, output_name: str = "") -> dict[str, Any]:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        return {"ok": False, "error": "PDF module ('pypdf') is not installed. Install the 'files' module in PC Hub."}
    p = is_safe_path(file_path)
    if not p.exists() or p.suffix.lower() != ".pdf":
        return {"ok": False, "error": "Target is not a valid PDF file."}
    orig_size = p.stat().st_size
    reader = PdfReader(str(p))
    writer = PdfWriter()
    for page in reader.pages:
        try:
            page.compress_content_streams()
        except Exception:
            pass
        writer.add_page(page)
    if reader.metadata:
        writer.add_metadata(reader.metadata)
    out_path = _clean_output_pdf_path(output_name or f"{p.stem}_compressed.pdf", "Compressed")
    with open(out_path, "wb") as f:
        writer.write(f)
    new_size = out_path.stat().st_size
    saved_pct = round(max(0.0, (1.0 - new_size / max(1, orig_size)) * 100.0), 1)
    return {
        "ok": True,
        "output_path": str(out_path),
        "output_name": out_path.name,
        "orig_mb": round(orig_size / (1024 * 1024), 2),
        "new_mb": round(new_size / (1024 * 1024), 2),
        "saved_pct": saved_pct,
    }


def recent_drop_images(minutes: int = 120) -> list[str]:
    cfg = load_config()
    drop = Path(cfg.get("drop_dir", str(DROP_DIR)))
    if not drop.exists():
        return []
    cutoff = time.time() - minutes * 60
    imgs = [
        p for p in drop.iterdir()
        if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and p.stat().st_mtime >= cutoff
    ]
    imgs.sort(key=lambda p: p.stat().st_mtime)
    return [str(p) for p in imgs]
