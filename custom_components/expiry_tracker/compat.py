"""Match the schema engine used by the running Home Assistant release."""

from typing import TYPE_CHECKING

from homeassistant.helpers import config_validation as cv

# During the transition both engines can be installed. Importing Probatio
# successfully does not imply that Core accepts its schema markers.
if TYPE_CHECKING or type(cv.PLATFORM_SCHEMA).__module__.startswith("probatio"):
    import probatio as vol
else:
    import voluptuous as vol

__all__ = ["vol"]
