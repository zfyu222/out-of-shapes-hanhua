"""Run the standard image workflow with more wrapping for narrow poster columns."""

from pathlib import Path
import sys


def main():
    tool_dir = Path(__file__).resolve().parents[3] / "Tools" / "image_text"
    sys.path.insert(0, str(tool_dir))
    import image_style
    import image_workflow
    import staged_patch

    original_wrap = image_style._wraps

    def wrap(text):
        # Annual forecast columns are tall and narrow, with up to 100 Chinese characters.
        return original_wrap(text, max_lines=16 if len(text) > 45 else 4)

    image_style._wraps = wrap
    if sys.argv[1:2] == ["build"]:
        image_workflow.main()
    elif sys.argv[1:2] == ["draw"]:
        staged_patch.main()
    else:
        raise SystemExit("Use the standard image workflow 'build' or staged_patch 'draw' arguments")


if __name__ == "__main__":
    main()
