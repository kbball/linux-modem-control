import dataclasses

from linux_modem_control.settings import Service, Settings
from linux_modem_control.ui import specs


def test_every_field_is_a_real_setting_of_the_right_type():
    s = Settings()
    names = {f.name for f in dataclasses.fields(s)}
    for g in specs.ALL_GROUPS:
        for f in g.fields:
            assert f.attr in names, f.attr
            cur = getattr(s, f.attr)
            if f.kind == "switch":
                assert isinstance(cur, bool)
            elif f.kind == "int":
                assert isinstance(cur, int) and not isinstance(cur, bool) and f.lo <= cur <= f.hi, f.attr
            elif f.kind == "float":
                assert isinstance(cur, float) and f.lo <= cur <= f.hi, f.attr
            elif f.kind == "choice":
                assert cur in [v for _, v in f.choices], f.attr   # the default is offered
                assert len({v for _, v in f.choices}) == len(f.choices)
            elif f.kind == "text":
                assert isinstance(cur, str)
            else:
                raise AssertionError(f.kind)


def test_enum_choices_cover_every_member():
    for g in specs.ALL_GROUPS:
        for f in g.fields:
            cur = getattr(Settings(), f.attr)
            if f.kind == "choice" and hasattr(type(cur), "__members__"):
                assert {v for _, v in f.choices} == set(type(cur))


def test_sidebar_covers_every_service_once():
    keys = [k for _, ks in specs.SIDEBAR for k in ks]
    assert {s.value for s in Service} <= set(keys) and len(keys) == len(set(keys))
    assert set(specs.GROUPS) == set(Service)


def test_validators_are_used_for_station_fields():
    pat = specs.PAT_GROUPS[0].fields
    assert pat[0].validate("W1AW") and not pat[0].validate("x y")
    assert pat[1].validate("FN31pr") and not pat[1].validate("zz")
