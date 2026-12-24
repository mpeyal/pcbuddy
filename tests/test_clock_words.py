from datetime import datetime

import pytest

from freefall import instant
from freefall.audio.intent import command
from freefall.clock_words import length, match

MORNING, EVENING = datetime(2026, 12, 22, 5, 20), datetime(2026, 12, 22, 21, 0)


@pytest.mark.parametrize(
    "said, name",
    [
        ("Set an alarm for 7 am.", "alarm 07:00"), ("set alarm at 7:30 p.m.", "alarm 19:30"), ("Set an alarm for 6.45 am", "alarm 06:45"),
        ("set an alarm for 730 am", "alarm 07:30"), ("Set the alarm to seven thirty am", "alarm 07:30"), ("set an alarm for half past six in the morning", "alarm 06:30"),
        ("Set an alarm for quarter to eight pm", "alarm 19:45"), ("set an alarm for noon", "alarm 12:00"), ("Set an alarm for midnight.", "alarm 00:00"),
        ("Set an alarm for 12 am", "alarm 00:00"), ("set an alarm for 12:15 pm", "alarm 12:15"), ("Set an alarm for 18:20", "alarm 18:20"),
        ("Wake me up at 6 30.", "alarm 06:30"), ("wake me at seven", "alarm 07:00"), ("Set an alarm for ten tonight", "alarm 22:00"),
        ("set a 7 am alarm", "alarm 07:00"), ("Set an alarm for seven o'clock", "alarm 07:00"), ("set an alarm for 10 at night", "alarm 22:00"),
        ("Turn off the alarm.", "alarm off"), ("Turn the alarm off", "alarm off"), ("turn off the 7 am alarm", "alarm 07:00 off"), ("Turn on my alarm for 6:30 am", "alarm 06:30 on"),
        ("turn off the 7:15 alarm", "alarm 07:15? off"), ("Turn off all alarms.", "alarm all off"), ("Turn off all my alarms", "alarm all off"), ("Cancel the alarm", "alarm off"),
        ("Delete the 7 am alarm", "alarm 07:00 delete"), ("delete the alarm", "alarm delete"),
        ("Set a timer for 10 minutes.", "timer 0:10:00"), ("start a timer for an hour and a half", "timer 1:30:00"), ("Set a five minute timer", "timer 0:05:00"),
        ("10-minute timer", "timer 0:10:00"), ("Timer 90 seconds", "timer 0:01:30"), ("set a timer for 1 hour and 20 minutes", "timer 1:20:00"),
        ("set timer for half an hour", "timer 0:30:00"), ("Set a timer for twenty five minutes", "timer 0:25:00"), ("Set a timer for two and a half minutes", "timer 0:02:30"),
        ("Remind me in ten minutes.", "timer 0:10:00"), ("Pause the timer", "timer pause"), ("Resume timer", "timer resume"), ("Cancel the timer.", "timer cancel"), ("stop the timer", "timer pause"),
        ("Start the stopwatch.", "stopwatch start"), ("start stop watch", "stopwatch start"), ("Stop the stopwatch", "stopwatch stop"), ("Turn off the stopwatch", "stopwatch stop"),
        ("stop the timer sound", "ring stop"), ("Stop the alarm sound.", "ring stop"), ("stop ringing", "ring stop"), ("Stop the sound", "ring stop"), ("stop that noise", "ring stop"),
        ("turn off the timer sound", "ring stop"), ("turn off the ringing", "ring stop"), ("silence the timer", "ring stop"), ("dismiss the alarm", "ring stop"),
        ("Open Alarm.", "alarm show"), ("open Stopwatch.", "stopwatch show"), ("Open the top watch.", "stopwatch show"), ("start the top watch", "stopwatch start"),
        ("open the alarm clock", "alarm show"), ("show me my alarms", "alarm show"), ("Show all the alarms", "alarm show"), ("go to the timers page", "timer show"), ("open timer", "timer show"),
        ("open the countdown", "timer show"), ("open the stop watch in the clock app", "stopwatch show"), ("launch the stopwatch app", "stopwatch show"), ("Open world clock", "worldclock show"),
        ("turn the stopwatch on", "stopwatch start"), ("Reset the stopwatch.", "stopwatch reset"), ("Pause stopwatch", "stopwatch stop"), ("Lap.", "stopwatch lap"),
    ],
)  # fmt: skip
def test_clock_requests(said, name):
    assert match(said, MORNING) == "system " + name
    assert command(said), said


@pytest.mark.parametrize(
    "said",
    [
        "Set an alarm for 7 am every weekday", "set an alarm for 7 am called gym", "Set an alarm for 25:00", "set an alarm", "set a timer", "Set a timer for ages",
        "remind me in ten minutes to call mum", "remind me to buy milk", "The alarm was loud", "What is a timer?", "search for alarm clocks", "set an alarm for tomorrow at 8 am",
        "Delete all alarms", "turn off the sound", "stop the ring tone app", "what is that noise?", "stop the sound recording", "open the alarm settings", "open the clock", "show me how to set an alarm", "open the alarm and call Sam", "turn off the fire alarm", "stop the oven timer", "set a timer for 30 hours", "Take a lap around the park",
    ],
)  # fmt: skip
def test_what_needs_more_than_a_time_is_the_models(said):
    assert match(said, MORNING) is None


def test_without_am_or_pm_it_is_the_next_one():
    assert match("set an alarm for 7", MORNING) == "system alarm 07:00" and match("set an alarm for 5", MORNING) == "system alarm 17:00"
    assert match("set an alarm for 7", EVENING) == "system alarm 07:00" and match("set an alarm for 10:30", EVENING) == "system alarm 22:30"


def test_tomorrow_only_when_the_next_one_is_tomorrow():
    assert match("set an alarm for tomorrow at 8 am", EVENING) == "system alarm 08:00" == match("set an alarm for 8 tomorrow morning", EVENING)
    assert match("set an alarm for 4 am tomorrow", MORNING) == "system alarm 04:00" and match("set an alarm for 9 pm tomorrow", MORNING) is None


def test_lengths():
    assert [length(t) for t in ("1 minute", "a minute", "45 seconds", "3 hours", "one hour 5 minutes 10 seconds", "quarter of an hour")] == [60, 60, 45, 10800, 3910, 900]
    assert [length(t) for t in ("", "minutes", "10", "5 minutes 2 hours", "10 minutes for pasta")] == [None] * 5


def test_they_run_without_a_model_on_the_mac_only():
    found = instant.match("Set a timer for 10 minutes", platform="macos")
    assert found and (found.kind, found.text) == ("open", "system timer 0:10:00")
    assert instant.match("Set a timer for 10 minutes", platform="windows") is None
