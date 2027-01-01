from sparkth.lib.frontend import get_plugin_display_info
from sparkth.lib.plugins import get_plugin_loader
from sparkth.plugins.storyboard.plugin import StoryboardPlugin


def test_the_plugin_is_named_storyboard() -> None:
    assert StoryboardPlugin().name == "storyboard"


def test_the_plugin_declares_display_info() -> None:
    plugin = StoryboardPlugin()  # noqa: F841 - keeps the weakly-keyed hook entries alive

    display = get_plugin_display_info("storyboard")
    assert display is not None
    assert display.display_name == "Storyboards"
    assert display.description == "Build courses from approved storyboards"


def test_the_plugin_is_loaded_by_the_loader() -> None:
    loaded_names = [name for name, _ in get_plugin_loader().get_loaded_plugins()]

    assert "storyboard" in loaded_names
