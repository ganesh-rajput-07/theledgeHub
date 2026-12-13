"""Build the customer PDFs in demo/ from the HTML sources here, using Google Chrome.

Usage: backend/.venv/bin/python demo/source/build_pdfs.py
(Any Python works; with PyMuPDF installed, as in backend/.venv, the screenshots are also compressed
so the PDFs stay small enough to email.)
"""

import shutil
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
OUTPUTS = {
    "overview.html": SOURCE.parent / "KnowledgeHub-AI-Overview.pdf",
    "deck.html": SOURCE.parent / "KnowledgeHub-AI-Demo.pdf",
}
CHROME_CANDIDATES = [
    "google-chrome", "chromium", "chromium-browser", "chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_chrome() -> str:
    for name in CHROME_CANDIDATES:
        found = shutil.which(name) or (name if Path(name).is_file() else None)
        if found:
            return found
    sys.exit("Google Chrome not found. Install it, or add it to PATH.")


def compress(pdf: Path) -> None:
    try:
        import pymupdf
    except ImportError:
        print("  PyMuPDF not installed: PDF left uncompressed")
        return
    doc = pymupdf.open(pdf)
    doc.rewrite_images(dpi_threshold=170, dpi_target=150, quality=82, lossy=True, lossless=True)
    tmp = pdf.with_suffix(".tmp.pdf")
    doc.save(tmp, garbage=4, deflate=True)
    doc.close()
    tmp.replace(pdf)


def main() -> None:
    chrome = find_chrome()
    for html, pdf in OUTPUTS.items():
        result = subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer", "--allow-file-access-from-files",
             "--virtual-time-budget=10000", f"--print-to-pdf={pdf}", (SOURCE / html).as_uri()],
            capture_output=True, text=True,
        )
        if result.returncode != 0 or not pdf.exists():
            sys.exit(f"Chrome failed on {html}:\n{result.stderr}")
        compress(pdf)
        print(f"Built {pdf.relative_to(SOURCE.parent.parent)} ({pdf.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
