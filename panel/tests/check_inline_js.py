"""Check the JavaScript shipped in the dependency-free single-file panel."""
from html.parser import HTMLParser
from pathlib import Path
import subprocess


class InlineScripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.capturing = False
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.capturing = (tag == "script" and not values.get("src")
                          and values.get("type", "") in ("", "text/javascript"))
        if self.capturing:
            self.scripts.append("")

    def handle_data(self, data):
        if self.capturing:
            self.scripts[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.capturing = False


def main():
    parser = InlineScripts()
    parser.feed((Path(__file__).resolve().parents[1] / "ui.html").read_text(encoding="utf-8"))
    if not parser.scripts:
        raise SystemExit("No inline application scripts found")
    for script in parser.scripts:
        subprocess.run(["node", "--check", "-"], input=script, text=True, check=True)
    print(f"Checked {len(parser.scripts)} inline scripts")


if __name__ == "__main__":
    main()
