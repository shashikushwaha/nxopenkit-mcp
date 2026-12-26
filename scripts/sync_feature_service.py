"""Copy the feature dispatcher into the self-contained NX Play Journal file."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "src" / "nxopenkit_mcp" / "resources"
JOURNAL = RESOURCES / "interactive_nxopenkit.py"
BEGIN = "# BEGIN GENERATED FEATURE SERVICE"
END = "# END GENERATED FEATURE SERVICE"


def service_block():
    source = (RESOURCES / "feature_service.py").read_text(encoding="utf-8")
    return source[source.index("class FeatureSpec:"):].rstrip()


def main():
    journal = JOURNAL.read_text(encoding="utf-8")
    before, remainder = journal.split(BEGIN, 1)
    _, after = remainder.split(END, 1)
    JOURNAL.write_text(
        before + BEGIN + "\n" + service_block() + "\n" + END + after,
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
