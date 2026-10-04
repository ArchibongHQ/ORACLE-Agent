import io, re

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
s = io.open(SRC, encoding="utf-8", errors="replace").read()
blocks = re.split(r'<details class="fr" id="fxr-', s)

# main block of fixture 1 - strip embedded JSON for readability
b = blocks[1]
b = re.sub(r'(<pre class="fr-extra-pre">)(.*?)(</pre>)', r'\1[JSON OMITTED]\3', b, flags=re.S)
b = re.sub(r"(<script type=\"application/json\".*?)(</script>)", r"[RAWDATA OMITTED]\2", b, flags=re.S)
b = re.sub(r"<div class=\"fr-market-row\">.*?</div>", "", b)
io.open(r"C:\Users\HP PC\Documents\ORACLE\tmp_main_block.txt", "w", encoding="utf-8").write(b)
print("len", len(b))
