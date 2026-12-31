"""WebRTC between a browser and a game container. Only used when TURN_URL is set.

The picture, the sound and the input then travel on their own way, directly if both networks allow
it and through the TURN server if not, and only the signaling goes through the portal. So proxy.py
cannot filter a guest's input there. What a guest may do is settled before that: Selkies takes a page's role
and controller from its first signaling message, and this module writes them into it. Selkies then
refuses all other input, and drops the connection as soon as the portal closes the signaling.
"""

import hashlib
import ipaddress
import json
import re

# Under /play/<slug>/. Both are the same to Selkies.
SIGNALING = {"api/ws", "api/webrtc/signaling"}
# What a guest's page may tell about itself. The rest is about who it is, or about the host's screen.
ABOUT = ("client_tab_id", "cc_start_kbps", "fullcolor_codecs", "tenbit_codecs")
# What browsers call themselves instead of telling their address in the home network.
HIDDEN = re.compile(r"(?<![\w.-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.local(?![\w.-])", re.I)


def home_address(client: str | None) -> str | None:
    """The address of a player in the same private network as the server."""
    try:
        address = ipaddress.ip_address(client or "")
    except ValueError:
        return None
    address = getattr(address, "ipv4_mapped", None) or address
    usable = address.version == 4 and not (address.is_global or address.is_loopback or address.is_unspecified or address.is_multicast)
    return str(address) if usable else None


def reveal(message: str, address: str | None) -> str:
    """Puts the player's address in the place of the hidden one.

    Selkies looks such names up by multicast, which does not leave Docker's network. The container
    could then never reach a player at home, whose stream would take the TURN server on the internet.
    """
    return HIDDEN.sub(address, message) if address and ".local" in message else message


def ice_config(servers: list[dict]) -> str:
    """The file that Selkies reads its STUN and TURN servers from, and hands to browsers."""
    return json.dumps(
        {"lifetimeDuration": "86400s", "iceServers": servers, "blockStatus": "NOT_BLOCKED", "iceTransportPolicy": "all"}
    )


class GuestSignaling:
    """Goes over what one guest's page sends. Slot 0 is a spectator's."""

    def __init__(self, slot: int):
        self.slot = slot
        self.introduced = False

    def _hello(self, message: str) -> str | None:
        kind, _, text = message.removeprefix("HELLO ").partition(" ")
        try:
            said = json.loads(text)
        except ValueError:
            return None
        if kind != "client" or not isinstance(said, dict):
            return None
        hello = {key: said[key] for key in ABOUT if key in said} | {
            "client_type": "viewer",
            "client_slot": self.slot or -1,
            "client_strict_viewer": self.slot == 0,
            "display_id": "primary",
        }
        if isinstance(key := said.get("resume_key"), str):
            # A page can go on with a connection that was cut, but not with the one of another seat.
            hello["resume_key"] = hashlib.sha256(f"{self.slot}/{key}".encode()).hexdigest()[:32]
        return "HELLO client " + json.dumps(hello)

    def allow(self, message: str) -> str | None:
        """What to pass on, if anything."""
        if not self.introduced:
            hello = self._hello(message) if message.startswith("HELLO ") else None
            self.introduced = hello is not None
            return hello
        word, _, rest = message.partition(" ")
        if word == "SESSION":
            return message if rest == "server" else None
        # Everything else is "<peer> {...}": the two ends agreeing on a connection.
        return message if rest.startswith("{") else None
