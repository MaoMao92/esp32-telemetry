"""粗略语法体检：括号/引号平衡 + 每行超过 21 个可见字符的屏幕文本检查"""
import re
import sys

path = sys.argv[1]
src = open(path, encoding="utf-8").read()

s = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
s = re.sub(r"//[^\n]*", "", s)
s = re.sub(r'"(?:\\.|[^"\\])*"', '""', s)
s = re.sub(r"'(?:\\.|[^'\\])*'", "''", s)

ok = True
for a, b in [("{", "}"), ("(", ")"), ("[", "]")]:
    ca, cb = s.count(a), s.count(b)
    print(f"{a}{b}: {ca} / {cb} {'OK' if ca == cb else 'MISMATCH'}")
    ok &= ca == cb

# 屏幕一行 6 像素宽字符，128px -> 21 个字符
long_lines = []
for m in re.finditer(r'^\s*(?:\w+\s*,\s*)*(\w+)?\[?[^\n]*$', src, re.M):
    pass
for line in src.splitlines():
    mm = re.match(r'\s*snprintf\(([^,]+),\s*[^,]+,\s*"([^"]*)"', line)
    if not mm:
        continue
    fmt = mm.group(2)
    # 用最坏情况的数字代入估算显示宽度
    worst = (fmt.replace("%.0f", "99999").replace("%.1f", "999.9")
                .replace("%.2f", "999.99").replace("%u", "99").replace("%s", "GEAR")
                .replace("%%", "%"))
    if len(worst) > 21:
        long_lines.append((mm.group(1).strip(), len(worst), worst))

print("超宽信息行:", long_lines if long_lines else "无")
print("总行数:", len(src.splitlines()))
sys.exit(0 if ok and not long_lines else 1)
