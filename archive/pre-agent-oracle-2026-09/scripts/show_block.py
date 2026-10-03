import io, sys, re
p = r"C:\Users\HP PC\Documents\ORACLE\tmp_main_block.txt"
s = io.open(p, encoding="utf-8").read()
start = int(sys.argv[1]) if len(sys.argv) > 1 else 0
n = int(sys.argv[2]) if len(sys.argv) > 2 else 3200
seg = s[start:start + n]
# newline before each div/section for readability
seg = re.sub(r"(<summary>|<div class=\"fr-flag|<div class=\"fr-answer\"|<div class=\"fr-rawstats-row\">|<div class=\"fr-sample\"|<div class=\"stake-note\"|<div class=\"da-note\"|<div class=\"filler-note\"|<div class=\"gate-note\"|<details)", r"\n\1", seg)
print(seg)
