"""Keep the panel's AirPlay 2 model and independent RAOP model across upstream layouts."""

from pathlib import Path
import sys


root = Path(sys.argv[1])
raop_model = sys.argv[2] or "ShairportSync"
if raop_model not in {
    "ShairportSync", "AirPort10,115", "AudioAccessory5,1",
    "AudioAccessory1,2", "AudioAccessory6,1", "AppleTV6,2",
}:
    raise SystemExit(f"Unsupported RAOP_AM_MODEL: {raop_model}")


def replace(path, old, new, expected):
    source = path.read_text()
    count = source.count(old)
    if count != expected:
        raise SystemExit(f"{path}: expected {expected} model patch targets, got {count}")
    path.write_text(source.replace(old, new))


replace(
    root / "shairport.c",
    '\n  config.model = strdup("ShairportSync");',
    '\n  const char *sps_model = getenv("SPS_MODEL");\n'
    '  config.model = strdup((sps_model && *sps_model) ? sps_model : "ShairportSync");',
    1,
)

# Newer upstream shares config.model between AirPlay 2 and RAOP, whereas the
# original panel changed only AirPlay 2 unless RAOP_AM_MODEL was set at build time.
for relative_path in ("bonjour_strings.c", "mdns/mdns_services.c"):
    path = root / relative_path
    if path.is_file():
        replace(path, '"am=%s", config.model', f'"am=%s", "{raop_model}"', 2)
        break
else:
    replace(root / "mdns.h", "am=ShairportSync", f"am={raop_model}", 2)
