"""Historia zmian z CHANGELOG.md dla publikacji.

  python changelog.py notes <wersja>          → opis wydania (zmiany tej wersji + instrukcja instalacji)
  python changelog.py readme <plik README>    → podmienia blok CHANGELOG:START/END (ostatnie wpisy)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
README_ENTRIES = 6
PUBLIC = "https://github.com/levelupstudioPL/performance-app-public"


def entries() -> list[tuple[str, str]]:
    text = CHANGELOG.read_text(encoding="utf-8")
    parts = re.split(r"^## ", text, flags=re.M)[1:]
    out = []
    for p in parts:
        head, _, body = p.partition("\n")
        out.append((head.strip(), body.strip()))
    return out


def section(version: str) -> str:
    for head, body in entries():
        if head.split(" ")[0] == version:
            return body
    raise SystemExit(f"CHANGELOG.md nie ma wpisu dla wersji {version} — dopisz go przed publikacją")


def notes(version: str) -> str:
    return f"""## Co nowego w {version}

{section(version)}

---

**Windows**: `PerfoDaily-Setup-{version}.exe` → uruchom, Dalej → Dalej. Po instalacji otworzy się przeglądarka z kreatorem konta administratora. Instalator nie jest podpisany certyfikatem — SmartScreen: „Więcej informacji” → „Uruchom mimo to”. Zainstalowany serwer aktualizuje się sam (od 0.4.9).

**macOS**: `PerfoDaily-{version}-mac-arm64.dmg` (Apple Silicon) lub `-mac-x64.dmg` (Intel) → przeciągnij obie aplikacje do Applications, uruchom „Perfo Daily Server” (prawy klik → Otwórz przy ostrzeżeniu Gatekeepera), potem „Perfo Daily”.

Pełna historia zmian: [CHANGELOG.md]({PUBLIC}/blob/main/CHANGELOG.md)
"""


def readme_block() -> str:
    lines = ["<!-- CHANGELOG:START — ten blok podmienia automatycznie workflow publikacji; nie edytuj ręcznie -->",
             "## Historia zmian", ""]
    for head, body in entries()[:README_ENTRIES]:
        lines += [f"### {head}", "", body, ""]
    lines += [f"Starsze wersje: [CHANGELOG.md]({PUBLIC}/blob/main/CHANGELOG.md)", "<!-- CHANGELOG:END -->"]
    return "\n".join(lines)


def update_readme(path: str) -> bool:
    p = Path(path)
    src = p.read_text(encoding="utf-8")
    block = readme_block()
    if "<!-- CHANGELOG:START" in src:
        new = re.sub(r"<!-- CHANGELOG:START.*?<!-- CHANGELOG:END -->", lambda _: block, src, flags=re.S)
    elif "<!-- DOWNLOADS:END -->" in src:   # pierwszy raz: zaraz pod blokiem pobierania
        new = src.replace("<!-- DOWNLOADS:END -->", "<!-- DOWNLOADS:END -->\n\n" + block, 1)
    else:
        new = src.rstrip() + "\n\n" + block + "\n"
    if new != src:
        p.write_text(new, encoding="utf-8")
        return True
    return False


if __name__ == "__main__":
    cmd, arg = sys.argv[1], sys.argv[2]
    if cmd == "notes":
        sys.stdout.reconfigure(encoding="utf-8")
        print(notes(arg))
    elif cmd == "readme":
        print("README zmieniony" if update_readme(arg) else "README bez zmian")
    else:
        raise SystemExit(f"nieznana komenda {cmd}")
