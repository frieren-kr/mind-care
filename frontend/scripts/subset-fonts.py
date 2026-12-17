"""웹용 글꼴 줄이기: 한글 2,350자(KS X 1001) + 영문·숫자·자주 쓰는 기호만 남긴 woff2를 만든다.

휴대폰 앱(Expo Go·네이티브)은 woff2를 못 읽어서 원본 otf/ttf를 그대로 쓰고, 웹만 이 파일을 쓴다
(src/constants/font-assets.web.ts). 2,350자에 없는 드문 글자는 그 글자만 기기 기본 글꼴로 보인다.

탭 아이콘 글꼴(Material Symbols, 944KB)도 앱에서 쓰는 아이콘만 남긴다. 아이콘 이름은 src의
`android: '이름'` / `web: '이름'`을 찾아 모으므로, 아이콘을 새로 쓰면 이 스크립트를 다시 돌리면 된다.
웹 빌드에서 원본 대신 이 파일을 쓰도록 metro.config.js가 바꿔 끼운다.

실행 (frontend/ 에서, fonttools·brotli 필요):
    pip install fonttools brotli
    python scripts/subset-fonts.py
"""
import json
import re
from pathlib import Path

from fontTools import subset

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets" / "fonts"
OUT = SRC / "web"

# (원본, 결과 이름)
FONTS = [
    ("Pretendard-Regular.otf", "Pretendard-Regular.woff2"),
    ("Pretendard-SemiBold.otf", "Pretendard-SemiBold.woff2"),
    ("Pretendard-Bold.otf", "Pretendard-Bold.woff2"),
    ("NanumMyeongjo-Bold.ttf", "NanumMyeongjo-Bold.woff2"),
]


def hangul_2350() -> str:
    """KS X 1001 완성형 한글 2,350자 (EUC-KR 0xB0A1~0xC8FE)."""
    chars = []
    for lead in range(0xB0, 0xC9):
        for trail in range(0xA1, 0xFF):
            try:
                chars.append(bytes([lead, trail]).decode("euc-kr"))
            except UnicodeDecodeError:
                pass
    return "".join(chars)


def charset() -> str:
    text = hangul_2350()
    text += "".join(chr(c) for c in range(0x20, 0x7F))  # 영문·숫자·기본 기호
    text += "".join(chr(c) for c in range(0x3131, 0x3164))  # 한글 자모 (ㄱ~ㅣ)
    # 앱·AI 답변에 자주 나오는 기호: 따옴표·말줄임·가운뎃점·화살표·체크·도형·단위 등
    text += "·‘’“”…–—•◦※→←↑↓▾▴▲▼‹›«»✓✔○●◎□■△☆★「」『』〈〉《》【】℃㎎㎏㎖㎝㎞％～×÷±≤≥①②③④⑤⑥⑦⑧⑨⑩°²³½µ€₩"
    text += "\u00a0\u2060"  # 줄바꿈 없는 공백, 한글 어절 줄바꿈용 WORD JOINER
    return text


ICON_FONT = ROOT / "node_modules/@expo-google-fonts/material-symbols/400Regular/MaterialSymbols_400Regular.ttf"
ICON_CODES = ROOT / "node_modules/expo-symbols/build/android/symbols.json"
ICON_OUT = OUT / "MaterialSymbols-subset.woff2"


def used_icons() -> dict[str, int]:
    """src에서 쓰는 Material Symbols 이름 → 코드 포인트 (expo-symbols가 웹에서 이 글자로 그린다)."""
    codes = json.loads(ICON_CODES.read_text(encoding="utf-8"))
    names = set()
    for path in (ROOT / "src").rglob("*.ts*"):
        names |= set(re.findall(r"(?:android|web): '([a-z0-9_]+)'", path.read_text(encoding="utf-8")))
    return {n: codes[n] for n in sorted(names) if n in codes}


def subset_icons() -> None:
    icons = used_icons()
    options = subset.Options()
    options.flavor = "woff2"
    options.notdef_outline = True
    font = subset.load_font(str(ICON_FONT), options)
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=list(icons.values()))
    subsetter.subset(font)
    subset.save_font(font, str(ICON_OUT), options)
    print(f"{ICON_OUT.name}: {ICON_FONT.stat().st_size / 1024:.0f}KB → {ICON_OUT.stat().st_size / 1024:.1f}KB "
          f"(아이콘 {len(icons)}개: {', '.join(icons)})")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    text = charset()
    for src, dst in FONTS:
        options = subset.Options()
        options.flavor = "woff2"
        options.layout_features = ["*"]  # 커닝 등은 남긴다
        options.name_IDs = ["*"]
        options.notdef_outline = True
        font = subset.load_font(str(SRC / src), options)
        subsetter = subset.Subsetter(options)
        subsetter.populate(text=text)
        subsetter.subset(font)
        subset.save_font(font, str(OUT / dst), options)
        before, after = (SRC / src).stat().st_size, (OUT / dst).stat().st_size
        print(f"{dst}: {before / 1024 / 1024:.1f}MB → {after / 1024:.0f}KB")
    subset_icons()


if __name__ == "__main__":
    main()
