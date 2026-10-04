import io, sys

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
print("TOTAL LEN", len(s))
print("fr blocks:", s.count('<details class="fr">'))
print("fr-raw-details:", s.count("fr-raw-details"))
print("fr-all:", s.count("fr-all"))

parts = s.split('<details class="fr">')
print("parts:", len(parts))
idx = int(sys.argv[1]) if len(sys.argv) > 1 else 1
blk = parts[idx]
out = r"C:\Users\HP PC\Documents\ORACLE\tmp_fr_sample.txt"
io.open(out, "w", encoding="utf-8").write(blk[:20000])
print("wrote block", idx, "len", len(blk), "->", out)
