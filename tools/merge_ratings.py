"""Chrome에서 읽은 'ID:별점:후기수,...' 글을 data/ratings.json에 합친다.  python -m tools.merge_ratings 파일..."""
import json, sys
from pathlib import Path
out = Path(__file__).resolve().parents[1] / "data" / "ratings.json"
data = json.loads(out.read_text()) if out.exists() else {}
for f in sys.argv[1:]:
    for item in Path(f).read_text().replace("\n", ",").split(","):
        if item.strip():
            kid, rating, reviews = item.strip().split(":")
            data[kid] = {"rating": None if rating == "-" else float(rating), "reviews": int(reviews)}
out.write_text(json.dumps(data, ensure_ascii=False, indent=1))
print(f"{len(data)}곳 · 통과 {sum(1 for v in data.values() if (v['rating'] or 0) >= 2.5 and v['reviews'] >= 3)}곳")
