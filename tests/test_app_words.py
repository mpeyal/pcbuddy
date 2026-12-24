"""Installing, the Dock and closing apps by voice, without a model (src/freefall/app_words.py)."""

import pytest

from freefall import app_words, instant
from freefall.audio.intent import command
from freefall.safety.gate import system_asks, user_said_quit
from freefall.server.dispatch import RECOVERY_HINTS
from freefall.server.session import Session

SAID = [
    ("Install ParrotReady.", "install ParrotReady"),
    ("install parrot ready from downloads", "install parrot ready"),
    ("Install the app I just downloaded.", "install"),
    ("install the dmg", "install"),
    ("install the D.M.G. file", "install"),
    ("install the setup file", "install"),
    ("set up the Duolingo app", "install Duolingo"),
    ("set up Google Drive from the dmg", "install Google Drive"),
    ("Add Safari to the dock.", "dock add Safari"),
    ("pin Microsoft Word to the dock", "dock add Microsoft Word"),
    ("Pin Safari to the duck", "dock add Safari"),
    ("keep Notes in the dock", "dock add Notes"),
    ("Remove Maps from the dock", "dock remove Maps"),
    ("unpin Contacts from my dock", "dock remove Contacts"),
    ("take Photos off the dock", "dock remove Photos"),
    ("quit Grammarly Desktop from the menu bar", "quit Grammarly Desktop"),
    ("close OneDrive from the tray", "quit OneDrive"),
    ("quit Music from the dock", "quit Music"),
    ("Eject all setup files.", "eject all"),
    ("eject all the set up files", "eject all"),
    ("eject all unnecessary files", "eject all"),
    ("eject all the unnecessary setup files from my desktop", "eject all"),
    ("Eject the setup disks", "eject all"),
    ("eject all files", "eject all"),
    ("Inject all setup files.", "eject all"),
    ("eject all DMG files", "eject all"),
    ("close all setup files", "eject all"),
    ("Eject ParrotReady.", "eject ParrotReady"),
    ("eject the Duolingo setup disk", "eject Duolingo"),
    ("Close all the apps.", "quit all"),
    ("quit every app", "quit all"),
    ("close all open apps on my Mac", "quit all"),
]


@pytest.mark.parametrize(("said", "want"), SAID)
def test_understood_without_a_model(said, want):
    assert instant.match(said, platform="macos") == instant.Intent("open", text=f"system {want}")
    assert command(said) and instant.match(said, platform="windows") is None
    # The user asked for exactly this: no second question.
    if system_asks(f"system {want}"):
        assert user_said_quit(f"system {want}", said)


@pytest.mark.parametrize(
    "said",
    ["set up a meeting", "install updates", "install the update", "install python", "install numpy with pip", "install the printer", "set up my printer",
     "add a title to the doc", "add Safari and Firefox to the dock", "put it in the dock", "remove the last slide", "close all windows", "close all tabs",
     "install it", "install Zoom and open it", "eject the USB drive", "eject all disks", "eject everything", "eject it", "delete all setup files", "close all files", "eject my external drive", "close everything", "add Sam to the group", "How do I install Zoom?", "I will install the washing machine tomorrow"],
)
def test_left_to_the_model(said):
    assert app_words.match(said) is None and app_words.opens(said) is None


def test_open_from_the_dock_is_open():
    assert instant.match("Open Firefox from dock.", platform="macos") == instant.Intent("open", text="Firefox")
    assert instant.match("launch Notes from the dock", platform="macos") == instant.Intent("open", text="Notes")
    assert instant.match("open the dock settings", platform="macos") == instant.Intent("open", text="system dock settings")


def test_a_model_may_install_or_close_all_only_when_the_user_said_so():
    assert system_asks("system install Zoom") == "installs zoom on this Mac" and system_asks("system install") and system_asks("system quit all") == "closes every app"
    assert user_said_quit("system install ParrotReady", "please install parrot ready and open it")
    assert user_said_quit("system quit all", "Close everything which apps are on.")
    for name, task in [
        ("system install Zoom", "open Zoom"),
        ("system install Zoom", "install Skype"),
        ("system install Zoom", "do not install Zoom"),
        ("system install Zoom", "find out how to install Zoom"),
        ("system install", "read this page"),
        ("system quit all", "close Safari"),
        ("system quit all", "close all windows"),
        ("system quit all", "close all apps except Word"),
        ("system quit all", "summarise all the apps"),
    ]:
        assert not user_said_quit(name, task), (name, task)


def test_every_error_has_its_words():
    errors = {k for k in Session.INSTANT_ERRORS if k.startswith("setup_")} | {"no_disk", "no_disks", "disk_in_use", "some_open", "not_in_dock", "dock_failed", "no_setup"}
    assert len(errors) == 15 and all(RECOVERY_HINTS.get(k) for k in errors)
    assert {"no_disk", "no_setup", "setup_by_hand", "setup_installer", "dock_failed"} <= Session.BY_HAND
    # What Apple's check refuses is never tried another way.
    assert not {"setup_untrusted", "setup_other", "setup_blocked"} & Session.BY_HAND
