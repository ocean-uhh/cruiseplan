"""PANGAEA events: campaign label and positions from both pangaeapy layouts.

The events are the first three of doi:10.1594/PANGAEA.859930 (Maria S. Merian
cruise MSM21/1a, lowered ADCP), with the campaign as pangaeapy returns it.
"""

import inspect

import pytest
from pangaeapy.pandataset import PanCampaign, PanEvent

from cruiseplan.data.pangaea import PangaeaManager

DOI = "10.1594/PANGAEA.859930"
EVENTS = [
    ("MSM21/1a_195-1", 47.5465, -52.58467),
    ("MSM21/1a_196-2", 47.09983, -47.103),
    ("MSM21/1a_197-2", 47.094, -46.86383),
]


def _new(cls: type, **values: object) -> object:
    """An instance of a pangaeapy class: *values* by name, None for the rest.

    The constructors differ between versions (1.2.0 makes every argument
    required), so the arguments come from the installed version's signature.
    """
    names = [n for n in inspect.signature(cls.__init__).parameters if n != "self"]
    return cls(**{name: values.get(name) for name in names})


def _events() -> list[PanEvent]:
    campaign = _new(
        PanCampaign,
        name="MSM21/1a",
        start="2012-05-13T00:00:00",
        end="2012-06-06T00:00:00",
        startlocation="St. John's, Canada",
        endlocation="Reykjavik, Iceland",
        BSHID="20120285",
    )
    return [
        _new(PanEvent, label=label, latitude=lat, longitude=lon, campaign=campaign)
        for label, lat, lon in EVENTS
    ]


@pytest.mark.parametrize(
    "layout",
    [
        pytest.param(
            lambda events: {e.label: e for e in events}, id="dict (pangaeapy >= 1.1.1)"
        ),
        pytest.param(list, id="list (pangaeapy < 1.1.1)"),
    ],
)
def test_events_give_the_campaign_and_positions(tmp_path, layout):
    """The record is labelled with the campaign, not the dataset title."""
    record = PangaeaManager(cache_dir=str(tmp_path))._parse_events(
        layout(_events()), DOI
    )
    assert record == {
        "label": "MSM21/1a",
        "latitude": [lat for _, lat, _ in EVENTS],
        "longitude": [lon for _, _, lon in EVENTS],
        "doi": DOI,
    }
