
import pathlib
html = open(r"C:i_worker\_html_content.txt", encoding="utf-8").read()
pathlib.Path(r"C:i_worker\cloud\staff-daily-all.html").write_text(html, encoding="utf-8")
print("written", len(html))
