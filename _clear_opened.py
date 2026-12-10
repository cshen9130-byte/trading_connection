path = r"C:\mom_trading\follow_opened.json"
open(path, "w", encoding="utf-8").write('{"positions": {}}\n')
print(open(path, encoding="utf-8").read().strip())
